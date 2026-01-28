"""
知识图谱自动化工作流
功能：
1. 使用docling识别文献（PDF）并转换为HTML
2. 清洗HTML：去除DOI之前的内容、去除参考文献后面的内容、删除空格
3. 使用智能体对文件进行实体识别
4. 将识别得到的实体和关系存入neo4j

每次处理时在O:\MyProject\Knowledges下创建以上传文件命名的文件夹
保存每一步的内容（html、markdown、json）
"""

import warnings
warnings.filterwarnings("ignore", category=UserWarning)

import os
import re
import json
import time
import shutil
import sys
import threading
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Optional

# 配置 Hugging Face 镜像源（解决国内网络访问问题）
os.environ['HF_ENDPOINT'] = 'https://hf-mirror.com'

# Docling相关
from docling.document_converter import DocumentConverter

# HTML处理相关
from bs4 import BeautifulSoup
import html2text

# LLM相关
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.output_parsers import JsonOutputParser
from pydantic import BaseModel, Field

# Neo4j相关
from py2neo import Graph, Node, Relationship

# 导入全局配置
import sys
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

try:
    from config import NEO4J_CONFIG, LLM_CONFIG, PROCESSING_CONFIG, get_path
    # 为了兼容性，创建 OUTPUT_CONFIG
    OUTPUT_CONFIG = {
        "base_dir": str(get_path("knowledges_dir"))
    }
except ImportError as e:
    print(f"警告: 无法导入全局配置 ({e})，使用默认配置")
    # 如果config.py不存在，使用默认配置
    NEO4J_CONFIG = {
        "uri": "bolt://localhost:7687",
        "user": "neo4j",
        "password": "test1234"
    }
    LLM_CONFIG = {
        "base_url": "https://zjlchat.vip.cpolar.cn/v1",
        "model": "qwen2.5:14b",
        "api_key": "EMPTY",
        "temperature": 0.1,
        "top_p": 0.8
    }
    OUTPUT_CONFIG = {
        "base_dir": str(Path(__file__).parent.parent / "Knowledges")
    }
    PROCESSING_CONFIG = {
        "chunk_size": 2000,
        "chunk_overlap": 200,
        "request_interval": 1
    }

# 导入症状向量化器（可选，失败不影响主流程）
try:
    from Construct.symptom_vectorizer import SymptomVectorizer
    SYMPTOM_VECTORIZER_AVAILABLE = True
except ImportError:
    SymptomVectorizer = None
    SYMPTOM_VECTORIZER_AVAILABLE = False
    print("提示: SymptomVectorizer 未安装，症状向量化功能将被跳过")


class LoadingAnimation:
    """加载动画类"""
    
    def __init__(self, message="正在处理"):
        self.message = message
        self.is_running = False
        self.thread = None
        self.frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
        self.current_frame = 0
    
    def _animate(self):
        """动画循环"""
        while self.is_running:
            frame = self.frames[self.current_frame % len(self.frames)]
            sys.stdout.write(f'\r  {frame} {self.message}...')
            sys.stdout.flush()
            self.current_frame += 1
            time.sleep(0.1)
    
    def start(self):
        """启动动画"""
        if not self.is_running:
            self.is_running = True
            self.thread = threading.Thread(target=self._animate, daemon=True)
            self.thread.start()
    
    def stop(self, final_message=None):
        """停止动画"""
        if self.is_running:
            self.is_running = False
            if self.thread:
                self.thread.join(timeout=0.5)
            sys.stdout.write('\r')  # 清除当前行
            if final_message:
                print(f"  ✓ {final_message}")
            sys.stdout.flush()
    
    def update_message(self, new_message):
        """更新消息内容"""
        self.message = new_message


class Entity(BaseModel):
    """实体定义"""
    name: str = Field(description="实体名称")
    entity_type: str = Field(description="实体类型：Disease/Symptom/Test/Treatment/Pathogen/RiskFactor/DifferentialDiagnosis")
    description: str = Field(description="实体描述")


class RelationshipModel(BaseModel):
    """关系定义"""
    source: str = Field(description="源实体名称")
    target: str = Field(description="目标实体名称")
    relation_type: str = Field(description="关系类型：HAS_SYMPTOM/DIAGNOSED_BY/TREATED_WITH/CAUSED_BY/HAS_RISK_FACTOR/DIFFERENTIAL_DIAGNOSIS")
    description: Optional[str] = Field(default="", description="关系描述")


class KnowledgeGraph(BaseModel):
    """知识图谱结构"""
    entities: List[Entity] = Field(description="实体列表")
    relationships: List[RelationshipModel] = Field(description="关系列表")


class KnowledgeWorkflow:
    """知识图谱构建自动化工作流"""
    
    # 类级别的DocumentConverter缓存（单例模式，避免重复初始化）
    _document_converter = None
    _converter_lock = threading.Lock()
    
    def __init__(self, 
                 neo4j_uri=None,
                 neo4j_user=None,
                 neo4j_password=None,
                 llm_base_url=None,
                 llm_model=None):
        """
        初始化工作流
        
        Args:
            neo4j_uri: Neo4j数据库地址（如果为None，使用config.py中的配置）
            neo4j_user: Neo4j用户名（如果为None，使用config.py中的配置）
            neo4j_password: Neo4j密码（如果为None，使用config.py中的配置）
            llm_base_url: LLM API地址（如果为None，使用config.py中的配置）
            llm_model: LLM模型名称（如果为None，使用config.py中的配置）
        """
        # 使用配置文件或传入的参数
        self.base_dir = Path(OUTPUT_CONFIG["base_dir"])
        self.base_dir.mkdir(exist_ok=True)
        
        # 配置LLM
        self.llm = ChatOpenAI(
            model=llm_model or LLM_CONFIG["model"],
            base_url=llm_base_url or LLM_CONFIG["base_url"],
            api_key=LLM_CONFIG.get("api_key", "EMPTY"),
            temperature=LLM_CONFIG.get("temperature", 0.1),
            top_p=LLM_CONFIG.get("top_p", 0.8)
        )
        
        # Neo4j配置
        self.neo4j_uri = neo4j_uri or NEO4J_CONFIG["uri"]
        self.neo4j_user = neo4j_user or NEO4J_CONFIG["user"]
        self.neo4j_password = neo4j_password or NEO4J_CONFIG["password"]
        
        # 处理配置
        self.chunk_size = PROCESSING_CONFIG.get("chunk_size", 2000)
        self.chunk_overlap = PROCESSING_CONFIG.get("chunk_overlap", 200)
        self.request_interval = PROCESSING_CONFIG.get("request_interval", 1)
        
        print("=" * 80)
        print("知识图谱自动化工作流已初始化")
        print("=" * 80)
        print(f"输出目录: {self.base_dir}")
        print(f"LLM模型: {llm_model}")
        print(f"Neo4j地址: {neo4j_uri}")
        print("=" * 80)
    
    @classmethod
    def _get_document_converter(cls):
        """
        获取DocumentConverter单例（线程安全）
        避免每次调用都重新初始化，大幅提升性能
        
        性能优化：
        - 首次初始化：约3-5秒（下载模型）
        - 后续调用：<0.1秒（使用缓存）
        """
        if cls._document_converter is None:
            with cls._converter_lock:
                # 双重检查锁定模式
                if cls._document_converter is None:
                    print("  • 正在初始化 DocumentConverter（首次加载需要几秒）...")
                    start_time = time.time()
                    cls._document_converter = DocumentConverter()
                    elapsed = time.time() - start_time
                    print(f"  ✓ DocumentConverter 初始化完成（耗时 {elapsed:.2f}秒）")
        return cls._document_converter
    
    def process_document(self, pdf_path: str) -> Optional[str]:
        """
        处理单个PDF文档的完整流程
        
        Args:
            pdf_path: PDF文件路径
            
        Returns:
            工作目录路径，失败返回None
        """
        pdf_path = Path(pdf_path)
        
        if not pdf_path.exists():
            print(f"错误：文件不存在 - {pdf_path}")
            return None
        
        # 创建工作目录（以文件名命名，去除扩展名）
        doc_name = pdf_path.stem
        work_dir = self.base_dir / doc_name
        work_dir.mkdir(exist_ok=True)
        
        print(f"\n{'='*80}")
        print(f"开始处理文档: {doc_name}")
        print(f"工作目录: {work_dir}")
        print(f"{'='*80}\n")
        
        try:
            # 步骤1: 使用docling扫描文献
            html_content = self._step1_docling_scan(pdf_path, work_dir)
            if not html_content:
                return None
            
            # 步骤2: 清洗HTML
            cleaned_html = self._step2_clean_html(html_content, work_dir)
            if not cleaned_html:
                return None
            
            # 步骤3: 转换为markdown
            markdown_content = self._step3_convert_to_markdown(cleaned_html, work_dir)
            if not markdown_content:
                return None
            
            # 步骤4: 实体识别和关系抽取
            knowledge_graph = self._step4_entity_extraction(markdown_content, work_dir)
            if not knowledge_graph:
                return None
            
            # 步骤5: 导入Neo4j
            success = self._step5_import_to_neo4j(knowledge_graph, work_dir)
            if not success:
                print("警告：Neo4j导入失败，但其他步骤已完成")
            
            # 步骤6: 向量化到Redis
            vectorize_success = self._step6_vectorize_to_redis(doc_name, work_dir)
            if not vectorize_success:
                print("警告：Redis向量化失败，但其他步骤已完成")
            
            # 步骤7: 症状向量化（自动触发，只向量化当前文档相关的症状）
            symptom_vectorize_success = self._step7_vectorize_symptoms(doc_name)
            if not symptom_vectorize_success:
                print("提示：症状向量化未执行，但不影响知识图谱的基本功能")
            
            print(f"\n{'='*80}")
            print(f"✓ 文档处理完成: {doc_name}")
            print(f"✓ 所有文件已保存到: {work_dir}")
            print(f"{'='*80}\n")
            
            return str(work_dir)
            
        except Exception as e:
            print(f"\n✗ 处理文档时发生错误: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def _step1_docling_scan(self, pdf_path: Path, work_dir: Path) -> Optional[str]:
        """
        步骤1: 使用docling扫描文献并转换为HTML
        
        性能优化：使用单例模式的DocumentConverter，避免重复初始化
        - 首次调用：需要加载模型（3-5秒）
        - 后续调用：直接使用缓存（<0.1秒）
        """
        print("【步骤1/7】使用docling扫描文献...")
        
        try:
            # 使用单例模式获取converter（大幅提升性能）
            converter = self._get_document_converter()
            
            print("  • 正在转换 PDF...")
            start_time = time.time()
            result = converter.convert(pdf_path)
            html_content = result.document.export_to_html()
            elapsed = time.time() - start_time
            
            # 保存原始HTML
            html_path = work_dir / "01_raw.html"
            with open(html_path, 'w', encoding='utf-8') as f:
                f.write(html_content)
            
            print(f"  ✓ PDF转换完成（耗时 {elapsed:.2f}秒）")
            print(f"  ✓ HTML已保存: {html_path.name}")
            print(f"  ✓ HTML大小: {len(html_content)} 字符\n")
            
            return html_content
            
        except Exception as e:
            print(f"  ✗ Docling扫描失败: {e}\n")
            import traceback
            traceback.print_exc()
            return None
    
    def _step2_clean_html(self, html_content: str, work_dir: Path) -> Optional[str]:
        """步骤2: 清洗HTML"""
        print("【步骤2/7】清洗HTML...")
        
        try:
            soup = BeautifulSoup(html_content, 'html.parser')
            
            # 2.1 删除DOI及之前的所有p标签（仅在前2000字符中查找DOI）
            # 首先获取文档前2000个字符的文本内容
            full_text = soup.get_text()
            first_2000_chars = full_text[:2000]
            
            # 检查前2000个字符中是否包含DOI
            if 'DOI:' in first_2000_chars or 'doi:' in first_2000_chars.lower():
                print(f"  • 在前2000个字符中检测到DOI，开始查找并删除...")
                all_p_tags = soup.find_all('p')
                doi_index = -1
                
                for i, p in enumerate(all_p_tags):
                    p_text = p.get_text()
                    if 'DOI:' in p_text or 'doi:' in p_text.lower():
                        doi_index = i
                        print(f"  • 找到DOI标签，位置: 第{i}个p标签")
                        break
                
                if doi_index >= 0:
                    for i in range(doi_index + 1):
                        all_p_tags[i].decompose()
                    print(f"  ✓ 已删除前 {doi_index + 1} 个p标签（DOI及之前的内容）")
                else:
                    print(f"  • DOI关键字存在但未在p标签中找到，跳过删除")
            else:
                print(f"  • 前2000个字符中未检测到DOI，跳过DOI删除步骤")
            
            # 2.2 删除参考文献及之后的所有内容（增强版）
            # 定义多种可能的参考文献关键词（包括中英文、繁体、各种变体）
            reference_keywords = [
                '参考文献', '参考资料', '参考文獻', '引用文献', '文献引用',
                'References', 'Reference', 'REFERENCES', 'REFERENCE',
                '參考文獻', '引用', '文献', '参考'
            ]
            
            reference_tag = None
            found_keyword = None
            
            # 在更多类型的标签中查找参考文献
            for tag in soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'div', 'section']):
                # 获取标签文本，去除所有空白字符
                clean_text = re.sub(r'\s+', '', tag.get_text())
                
                # 遍历所有可能的参考文献关键词
                for keyword in reference_keywords:
                    # 去除关键词中的空格进行匹配
                    keyword_no_space = re.sub(r'\s+', '', keyword)
                    
                    # 检查是否包含关键词（不区分大小写）
                    if keyword_no_space.lower() in clean_text.lower():
                        # 额外检查：确保是标题性质的内容（字符数较少）
                        # 避免误删正文中提到"参考某文献"的段落
                        if len(clean_text) <= 50:  # 参考文献标题通常很短
                            reference_tag = tag
                            found_keyword = keyword
                            print(f"  • 找到参考文献标签: {tag.name}, 关键词: '{found_keyword}', 内容: '{clean_text[:30]}'")
                            break
                
                if reference_tag:
                    break
            
            # 如果找到参考文献标签，删除它及其后面的所有内容
            if reference_tag:
                deleted_count = 0
                # 删除该标签之后的所有兄弟节点
                for sibling in list(reference_tag.next_siblings):
                    if hasattr(sibling, 'decompose'):
                        sibling.decompose()
                        deleted_count += 1
                # 删除参考文献标签本身
                reference_tag.decompose()
                deleted_count += 1
                print(f"  ✓ 已删除参考文献及之后的内容（共删除 {deleted_count} 个节点）")
            else:
                print(f"  • 未找到参考文献标记，尝试通过参考文献列表特征识别...")
                
                # 备用方案：通过参考文献列表的特征识别
                # 特征：连续出现多个以[数字]开头的段落
                all_remaining_tags = soup.find_all(['p', 'div'])
                reference_list_start = None
                
                for i, tag in enumerate(all_remaining_tags):
                    text = tag.get_text().strip()
                    # 检查是否以[1]、[2]等编号开头，或者1.、2.等格式
                    if re.match(r'^\[\d+\]', text) or re.match(r'^\d+\.', text):
                        # 检查后续是否有连续的编号（至少3个连续的才认为是参考文献列表）
                        consecutive_count = 1
                        for j in range(i + 1, min(i + 10, len(all_remaining_tags))):
                            next_text = all_remaining_tags[j].get_text().strip()
                            if re.match(r'^\[\d+\]', next_text) or re.match(r'^\d+\.', next_text):
                                consecutive_count += 1
                            else:
                                break
                        
                        if consecutive_count >= 3:  # 至少3个连续编号
                            reference_list_start = tag
                            print(f"  • 通过编号列表特征识别到参考文献（连续{consecutive_count}个编号）")
                            print(f"    起始内容: '{text[:50]}'")
                            break
                
                # 如果找到参考文献列表，删除从该位置开始的所有内容
                if reference_list_start:
                    deleted_count = 0
                    # 删除该标签及其后面的所有兄弟节点
                    for sibling in list(reference_list_start.next_siblings):
                        if hasattr(sibling, 'decompose'):
                            sibling.decompose()
                            deleted_count += 1
                    reference_list_start.decompose()
                    deleted_count += 1
                    print(f"  ✓ 已删除识别到的参考文献列表及之后内容（共删除 {deleted_count} 个节点）")
                else:
                    print(f"  • 未能识别参考文献区域，保留所有内容")
            
            # 2.3 删除所有table标签
            tables = soup.find_all('table')
            for table in tables:
                table.decompose()
            print(f"  ✓ 已删除 {len(tables)} 个table标签")
            
            # 2.4 去除所有p标签内部的空格、换行符以及[]符号及其内容
            p_tags = soup.find_all('p')
            for p in p_tags:
                text = p.get_text()
                text = re.sub(r'\[.*?\]', '', text)  # 去除[]及内容
                cleaned_text = re.sub(r'\s+', '', text)  # 去除空格和换行符
                p.string = cleaned_text
            
            print(f"  ✓ 已处理 {len(p_tags)} 个p标签，去除空格、换行符和[]符号")
            
            # 保存清洗后的HTML
            cleaned_html = str(soup)
            cleaned_html_path = work_dir / "02_cleaned.html"
            with open(cleaned_html_path, 'w', encoding='utf-8') as f:
                f.write(cleaned_html)
            
            print(f"  ✓ 清洗后的HTML已保存: {cleaned_html_path.name}\n")
            
            return cleaned_html
            
        except Exception as e:
            print(f"  ✗ HTML清洗失败: {e}\n")
            return None
    
    def _step3_convert_to_markdown(self, html_content: str, work_dir: Path) -> Optional[str]:
        """步骤3: 转换为markdown"""
        print("【步骤3/7】转换为markdown...")
        
        try:
            h = html2text.HTML2Text()
            h.ignore_links = False
            h.ignore_images = False
            h.body_width = 0  # 不限制宽度
            
            markdown_content = h.handle(html_content)
            
            # 保存markdown
            markdown_path = work_dir / "03_document.md"
            with open(markdown_path, 'w', encoding='utf-8') as f:
                f.write(markdown_content)
            
            print(f"  ✓ Markdown已生成并保存: {markdown_path.name}")
            print(f"  ✓ Markdown大小: {len(markdown_content)} 字符\n")
            
            return markdown_content
            
        except Exception as e:
            print(f"  ✗ Markdown转换失败: {e}\n")
            return None
    
    def _step4_entity_extraction(self, markdown_content: str, work_dir: Path, progress_callback=None) -> Optional[Dict]:
        """
        步骤4: 实体识别和关系抽取
        
        Args:
            markdown_content: markdown文本内容
            work_dir: 工作目录
            progress_callback: 进度回调函数，接收(progress, message, detail)三个参数
        """
        print("【步骤4/7】实体识别和关系抽取...")
        print("  （这可能需要几分钟，请耐心等待）\n")
        
        # 创建加载动画
        loading_animation = LoadingAnimation("正在进行实体识别")
        
        try:
            # 创建提取Prompt
            extraction_prompt = ChatPromptTemplate.from_messages([
                ("system", """你是一个专业的医学知识图谱构建专家。你的任务是从医学文本中提取结构化的实体和关系。

**实体类型定义：**
- Disease（疾病）：各种疾病名称，包括主要疾病和特殊类型
- Symptom（症状）：临床症状和体征，**必须提取所有提到的症状，即使是列举形式**
- Test（检查方法）：用于诊断疾病的检查方式，**包括实验室检查、影像学检查、临床评分和诊断工具**
  * **关键规则：检查方法名称必须是标准检查名称，不包含检查结果、判断标准或阳性/阴性描述**
  * **禁止提取检查结果作为检查方法名称**：
    * ❌ 错误："血乳酸升高"、"CK升高" → ✓ 正确："血乳酸检测"、"血清肌酸激酶（CK）检测"
    * ❌ 错误："LRINEC评分≥6分" → ✓ 正确："LRINEC评分"（判断标准放在description中）
    * ❌ 错误："手术探查阳性" → ✓ 正确："手术探查"
    * ❌ 错误："组织病理学提示NSTIs" → ✓ 正确："组织病理学检查"
    * ❌ 错误："软组织水肿、积气、积液等影像学表现" → ✓ 正确："CT扫描"或"MRI检查"（表现放在description中）
  * **description字段必须包含完整的检查信息**：
    * 对于实验室检查：检查的具体指标、正常值范围、异常值判断标准
      * 例如：血乳酸检测 → "检测血液中乳酸浓度，正常值<2.0mmol/L，升高（≥2.0mmol/L）提示组织缺氧或代谢异常"
      * 例如：血清肌酸激酶（CK）检测 → "检测血清中肌酸激酶水平，正常值：男性38-174 U/L，女性26-140 U/L，升高提示肌肉损伤"
    * 对于评分系统：评分项目、评分范围、判断标准
      * 例如：LRINEC评分 → "评分项目包括C反应蛋白(CRP)、白细胞计数(WBC)、血红蛋白(Hb)、血钠、肌酐、血糖，总分0-13分。≥6分提示高度怀疑坏死性软组织感染"
    * 对于影像学检查：检查方法、特征性表现
      * 例如：CT扫描 → "通过计算机断层扫描检查，可显示软组织水肿、积气、积液、筋膜增厚等特征性表现，有助于诊断NSTIs"
      * 例如：MRI检查 → "通过磁共振成像检查，可显示软组织炎症、坏死、积液等表现，对NSTIs诊断有重要价值"
    * 对于手术/操作检查：检查方法、判断标准
      * 例如：手术探查 → "通过手术直视检查，可判断组织坏死程度，手指试验阳性（手指可轻松分离筋膜）提示NSTIs"
      * 例如：组织病理学检查 → "通过组织活检和病理学分析，可观察组织坏死、炎症细胞浸润等表现，提示NSTIs"
- Treatment（治疗方法）：治疗手段和药物，**包括具体的药物名称和治疗措施**
- Pathogen（病原体）：致病微生物，**注意中英文缩写的统一**
- RiskFactor（风险因素）：**最关键！必须逐个提取，不能合并**
  * 看到并列词语（顿号、逗号）时，每个都要单独提取
  * 例如："高龄、酗酒、肥胖" → 提取3个RiskFactor实体
  * 保留原文的具体描述，如"高龄（年龄≥60岁）"
  * 绝对禁止合并为类别词，如不能将"糖尿病、慢性肝病"合并为"慢性疾病"
- DifferentialDiagnosis（鉴别诊断）：需要鉴别的其他疾病

**注意**：不要提取文献来源、作者姓名、单位名称等元信息，系统会自动处理这些信息。

**关系类型定义：**
- HAS_SYMPTOM：疾病→症状（重要！用于症状匹配诊断）
- DIAGNOSED_BY：疾病→检查方法（重要！用于检查推荐）
- TREATED_WITH：疾病→治疗方法
- CAUSED_BY：疾病→病原体
- HAS_RISK_FACTOR：疾病→风险因素（最重要！用于风险评估）
- DIFFERENTIAL_DIAGNOSIS：疾病→鉴别诊断

**注意**：SOURCE_FROM关系会由系统自动创建，不需要手动提取。

**别名处理（关键）：**
- 中文全称 = 英文全称 = 缩写 → 统一为中文全称
- **疾病实体合并规则：**
  * 同一疾病的中文名、英文名、缩写必须合并为一个实体
  * 例如："坏死性软组织感染" = "NSTIs" = "Necrotizing soft tissue infections" → 统一使用"坏死性软组织感染"
  * 在description字段必须注明："英文名：Necrotizing soft tissue infections，缩写：NSTIs"
- **识别方法：**
  * 如果文本中同时出现中文名和对应的英文名/缩写，识别为同一疾病
  * 注意括号内的英文名称，如"坏死性软组织感染(Necrotizing soft tissue infections, NSTIs)"
  * 注意"也称为"、"简称"等表述
- relationships中的source和target必须使用统一的中文全称

**提取策略（关键改进）：**
1. **第一遍阅读**：标记所有疾病名称和症状
2. **第二遍阅读**：逐句查找风险因素和检查方法，特别注意并列词语
   - **对于Test实体提取的严格要求**：
     a) **提取标准检查方法名称**：只提取检查方法本身，不包含结果、判断标准、阳性/阴性
       * 如果文中提到"血乳酸升高"，应该提取为"血乳酸检测"，"升高"是结果，放在description中
       * 如果文中提到"LRINEC评分≥6分"，应该提取为"LRINEC评分"，"≥6分"是判断标准，放在description中
     b) **统一检查方法命名**：
       * "血清肌酸激酶（CK）水平升高" → 提取为"血清肌酸激酶（CK）检测"
       * "CK升高" → 提取为"血清肌酸激酶（CK）检测"（如果上下文明确是CK）
       * "血培养" → 保持"血培养"
       * "组织病理学检查"、"组织病理学" → 统一为"组织病理学检查"
     c) **description字段必须详细**：
       * 必须包含检查的具体指标、正常值范围（如果有）、判断标准（如果有）
       * 必须说明检查的操作方法或检查目的
       * 如果文中提到检查结果或判断标准，必须放在description中，而不是实体名称中
3. **第三遍阅读**：建立实体间的关系，确保每个症状、风险因素、检查方法都有对应关系
4. **质量检查**：
   - RiskFactor数量是否与文中列举的一致？
   - 每个Symptom是否都有HAS_SYMPTOM关系？
   - 每个Test实体名称是否只包含检查方法名称，不包含结果或判断标准？
   - 每个Test是否都有DIAGNOSED_BY关系？
   - **每个Test的description字段是否包含具体的检查指标、正常值范围、判断标准？**
   - 检查方法名称是否有重复（如"LRINEC评分"和"LRINEC评分≥6分"应该合并为一个"LRINEC评分"）？

**输出要求：**
- 输出必须是有效的JSON格式
- 不要遗漏任何明确提到的实体
- 关系必须完整，不能有孤立的实体
"""),
                ("user", """请从以下医学文本中提取实体和关系：

{text}

请按照以下JSON格式输出：
{format_instructions}
""")
            ])
            
            # 创建输出解析器
            parser = JsonOutputParser(pydantic_object=KnowledgeGraph)
            
            # 创建抽取链
            extraction_chain = extraction_prompt | self.llm | parser
            
            # 文档分块
            text_splitter = RecursiveCharacterTextSplitter(
                chunk_size=self.chunk_size,
                chunk_overlap=self.chunk_overlap,
                separators=["\n## ", "\n### ", "\n", " ", ""]
            )
            
            chunks = text_splitter.split_text(markdown_content)
            print(f"  • 文档已分成 {len(chunks)} 个块\n")
            
            # 通知进度：开始处理文本块
            if progress_callback:
                progress_callback(25, f"文档已分成 {len(chunks)} 个块", "开始逐块抽取实体...")
            
            # 启动加载动画
            loading_animation.start()
            
            # 存储所有抽取结果
            all_entities = []
            all_relationships = []
            
            # 对每个块进行抽取
            for i, chunk in enumerate(chunks):
                # 暂停动画，显示当前进度
                loading_animation.stop()
                print(f"  [{i+1}/{len(chunks)}] 正在处理第 {i+1} 个文本块...")
                
                # 重新启动动画
                loading_animation.update_message(f"正在进行实体识别 ({i+1}/{len(chunks)})")
                loading_animation.start()
                
                # 计算当前进度（25%-75%之间）
                chunk_progress = 25 + int((i / len(chunks)) * 50)
                if progress_callback:
                    progress_callback(
                        chunk_progress,
                        f"正在抽取实体... ({i+1}/{len(chunks)})",
                        f"处理第 {i+1} 个文本块"
                    )
                
                try:
                    result = extraction_chain.invoke({
                        "text": chunk,
                        "format_instructions": parser.get_format_instructions()
                    })
                    
                    if 'entities' in result and result['entities'] is not None:
                        all_entities.extend(result['entities'])
                    
                    if 'relationships' in result and result['relationships'] is not None:
                        all_relationships.extend(result['relationships'])
                    
                    # 暂停动画，显示结果
                    loading_animation.stop()
                    print(f"       ✓ 提取了 {len(result.get('entities', []))} 个实体，{len(result.get('relationships', []))} 个关系")
                    
                    time.sleep(self.request_interval)  # 避免请求过快
                    
                except Exception as e:
                    loading_animation.stop()
                    print(f"       ✗ 处理出错: {str(e)}")
                    continue
            
            # 停止加载动画
            loading_animation.stop(f"实体识别完成！共提取 {len(all_entities)} 个实体，{len(all_relationships)} 个关系")
            print()
            
            # 通知进度：开始去重
            if progress_callback:
                progress_callback(76, "正在去重实体和关系...", f"原始数据：{len(all_entities)} 个实体")
            
            # 启动构建知识图谱的加载动画
            kg_animation = LoadingAnimation("正在构建知识图谱")
            kg_animation.start()
            
            # 实体去重（添加数据验证和检查方法名称标准化）
            unique_entities = {}
            invalid_entities = []
            # 实体名称映射表：记录标准化前后的名称映射（用于更新关系）
            entity_name_normalization_map = {}
            
            # 检查方法名称标准化函数：去除结果、判断标准等后缀
            def normalize_test_name(name: str) -> str:
                """标准化检查方法名称，去除结果、判断标准等后缀"""
                if not name:
                    return name
                
                original_name = name
                
                # 特殊处理：影像学表现 → 统一为"影像学检查"或根据上下文判断
                if '影像学表现' in name or ('水肿' in name and '积气' in name):
                    # 如果提到CT、MRI等，优先使用具体检查方法
                    if 'CT' in name or '计算机断层' in name:
                        return "CT扫描"
                    elif 'MRI' in name or '磁共振' in name:
                        return "MRI检查"
                    else:
                        return "影像学检查"
                
                # 去除常见的检查结果后缀（按顺序处理，避免重复匹配）
                patterns_to_remove = [
                    (r'≥\d+分$', ''),  # 如"LRINEC评分≥6分" → "LRINEC评分"
                    (r'阳性$', ''),  # 如"手术探查阳性" → "手术探查"
                    (r'阴性$', ''),  # 如"血培养阴性" → "血培养"
                    (r'提示.*$', ''),  # 如"组织病理学提示NSTIs" → "组织病理学"
                ]
                
                normalized = name
                for pattern, replacement in patterns_to_remove:
                    normalized = re.sub(pattern, replacement, normalized).strip()
                
                # 处理"升高"、"降低"等结果描述
                if normalized.endswith('升高'):
                    normalized = normalized[:-2].strip()
                    # 添加"检测"后缀
                    if not any(keyword in normalized for keyword in ['检测', '检查', '评分', '培养', '扫描', '超声']):
                        normalized = normalized + "检测"
                elif normalized.endswith('降低'):
                    normalized = normalized[:-2].strip()
                    if not any(keyword in normalized for keyword in ['检测', '检查', '评分', '培养', '扫描', '超声']):
                        normalized = normalized + "检测"
                
                # 标准化常见检查方法名称
                name_mappings = {
                    '血乳酸': '血乳酸检测',
                    'CK': '血清肌酸激酶（CK）检测',
                    '血清肌酸激酶（CK）水平': '血清肌酸激酶（CK）检测',
                    '血清肌酸激酶水平': '血清肌酸激酶（CK）检测',
                    'TM': '血栓调节蛋白（TM）检测',
                    '血栓调节蛋白（TM）': '血栓调节蛋白（TM）检测',
                    '组织病理学': '组织病理学检查',
                    '手术探查': '手术探查',
                    '器官损伤标志物': '器官损伤标志物检测',
                }
                
                # 检查是否有直接映射
                for key, value in name_mappings.items():
                    if key in normalized or normalized == key:
                        normalized = value
                        break
                
                # 如果标准化后名称不包含检查方法关键词，尝试添加
                if normalized and normalized not in ['组织病理学检查', '手术探查']:
                    if not any(keyword in normalized for keyword in ['检测', '检查', '评分', '培养', '扫描', '超声', 'MRI', 'CT', '探查']):
                        # 判断是否为检查方法
                        if any(keyword in normalized for keyword in ['血', '血清', '尿', '组织', '器官']):
                            normalized = normalized + "检测"
                        elif '评分' in original_name or '评分' in name:
                            normalized = normalized + "评分"
                
                return normalized
            
            for entity in all_entities:
                # 验证实体是否包含必需字段
                if not isinstance(entity, dict):
                    invalid_entities.append(("非字典类型", entity))
                    continue
                
                # 检查必需字段
                if 'name' not in entity or 'entity_type' not in entity:
                    invalid_entities.append(("缺少必需字段", entity))
                    continue
                
                # 检查字段值是否有效
                if not entity['name'] or not entity['entity_type']:
                    invalid_entities.append(("字段值为空", entity))
                    continue
                
                # 过滤掉LiteratureSource类型（文献来源由系统自动添加）
                if entity['entity_type'] == 'LiteratureSource':
                    continue
                
                # 对于Test类型，标准化检查方法名称
                original_entity_name = entity['name']
                entity_name = original_entity_name
                if entity['entity_type'] == 'Test':
                    normalized_name = normalize_test_name(entity_name)
                    if normalized_name != entity_name:
                        print(f"  • 标准化检查方法名称: '{entity_name}' → '{normalized_name}'")
                        # 记录名称映射（用于后续更新关系）
                        entity_name_normalization_map[entity_name] = normalized_name
                        entity['name'] = normalized_name
                        # 如果原名称包含结果信息，将其添加到description中
                        if not entity.get('description') and entity_name != normalized_name:
                            # 提取结果信息
                            result_info = entity_name.replace(normalized_name, '').strip()
                            if result_info:
                                entity['description'] = f"检查结果或判断标准：{result_info}。"
                        entity_name = normalized_name  # 更新entity_name为标准化后的名称
                
                key = (entity_name, entity['entity_type'])
                if key not in unique_entities:
                    unique_entities[key] = entity
                else:
                    # 保留描述更详细的版本
                    # 确保description是字符串类型，None转换为空字符串
                    current_desc = entity.get('description') or ''
                    existing_desc = unique_entities[key].get('description') or ''
                    # 转换为字符串，防止类型错误
                    if not isinstance(current_desc, str):
                        current_desc = str(current_desc) if current_desc else ''
                    if not isinstance(existing_desc, str):
                        existing_desc = str(existing_desc) if existing_desc else ''
                    # 如果当前描述更长，或者现有描述为空，则更新
                    if len(current_desc) > len(existing_desc) or (not existing_desc and current_desc):
                        unique_entities[key] = entity
                    # 如果两个描述都非空，合并描述（去重）
                    elif current_desc and existing_desc and current_desc != existing_desc:
                        # 简单合并：如果新描述包含更多信息，则使用新描述
                        if len(current_desc) > len(existing_desc):
                            unique_entities[key] = entity
            
            unique_entities_list = list(unique_entities.values())
            
            # 建立完整的实体名称映射表（包括标准化映射）
            # 映射：旧名称 -> 新名称（标准化后的名称）
            # entity_name_normalization_map 已经在实体处理时建立
            # 现在添加所有实体名称的自身映射
            complete_entity_name_mapping = entity_name_normalization_map.copy()
            for entity in unique_entities_list:
                entity_name = entity['name']
                if entity_name not in complete_entity_name_mapping:
                    complete_entity_name_mapping[entity_name] = entity_name  # 自身映射
            
            # 报告无效实体
            if invalid_entities:
                print(f"  ⚠ 发现 {len(invalid_entities)} 个无效实体已忽略")
                for reason, entity_data in invalid_entities[:3]:  # 只显示前3个
                    print(f"    - 原因: {reason}, 数据: {entity_data}")
            
            # 关系去重（添加数据验证和实体名称同步）
            unique_relationships = {}
            invalid_relationships = []
            
            # 获取所有实体名称（用于验证关系中的实体是否存在）
            valid_entity_names = set(entity['name'] for entity in unique_entities_list)
            
            for rel in all_relationships:
                # 验证关系是否包含必需字段
                if not isinstance(rel, dict):
                    invalid_relationships.append(("非字典类型", rel))
                    continue
                
                # 检查必需字段
                if 'source' not in rel or 'target' not in rel or 'relation_type' not in rel:
                    invalid_relationships.append(("缺少必需字段", rel))
                    continue
                
                # 检查字段值是否有效
                if not rel['source'] or not rel['target'] or not rel['relation_type']:
                    invalid_relationships.append(("字段值为空", rel))
                    continue
                
                # 过滤掉SOURCE_FROM关系（文献来源关系由系统自动添加）
                if rel['relation_type'] == 'SOURCE_FROM':
                    continue
                
                # 同步关系中的实体名称（如果实体名称被标准化了）
                original_source_name = rel['source']
                original_target_name = rel['target']
                
                # 使用映射表更新关系中的实体名称
                source_name = complete_entity_name_mapping.get(original_source_name, original_source_name)
                target_name = complete_entity_name_mapping.get(original_target_name, original_target_name)
                
                # 如果映射后的名称与原始名称不同，更新关系
                if source_name != original_source_name or target_name != original_target_name:
                    rel['source'] = source_name
                    rel['target'] = target_name
                    print(f"  • 更新关系中的实体名称: source '{original_source_name}' → '{source_name}', target '{original_target_name}' → '{target_name}'")
                
                # 检查source和target是否在有效实体列表中
                if source_name not in valid_entity_names:
                    print(f"  ⚠ 关系中的source实体 '{source_name}'（原始：'{original_source_name}'）不在实体列表中，跳过该关系")
                    continue
                
                if target_name not in valid_entity_names:
                    print(f"  ⚠ 关系中的target实体 '{target_name}'（原始：'{original_target_name}'）不在实体列表中，跳过该关系")
                    continue
                
                key = (rel['source'], rel['target'], rel['relation_type'])
                if key not in unique_relationships:
                    unique_relationships[key] = rel
                else:
                    # 如果关系已存在，保留描述更详细的关系
                    existing_rel = unique_relationships[key]
                    # 确保description是字符串类型，None转换为空字符串
                    current_desc = rel.get('description') or ''
                    existing_desc = existing_rel.get('description') or ''
                    # 转换为字符串，防止类型错误
                    if not isinstance(current_desc, str):
                        current_desc = str(current_desc) if current_desc else ''
                    if not isinstance(existing_desc, str):
                        existing_desc = str(existing_desc) if existing_desc else ''
                    if len(current_desc) > len(existing_desc):
                        unique_relationships[key] = rel
            
            unique_relationships_list = list(unique_relationships.values())
            
            # 报告无效关系
            if invalid_relationships:
                print(f"  ⚠ 发现 {len(invalid_relationships)} 个无效关系已忽略")
                for reason, rel_data in invalid_relationships[:3]:  # 只显示前3个
                    print(f"    - 原因: {reason}, 数据: {rel_data}")
            
            print(f"\n  ✓ 去重后: {len(unique_entities_list)} 个实体, {len(unique_relationships_list)} 个关系")
            
            # 统计各类实体数量
            entity_type_counts = {}
            for entity in unique_entities_list:
                entity_type = entity['entity_type']
                entity_type_counts[entity_type] = entity_type_counts.get(entity_type, 0) + 1
            
            print(f"\n  各类实体数量：")
            for entity_type, count in sorted(entity_type_counts.items()):
                print(f"    - {entity_type}: {count}")
            
            # 通知进度：保存结果
            if progress_callback:
                progress_callback(
                    90,
                    "正在保存结果...",
                    f"{len(unique_entities_list)} 个实体，{len(unique_relationships_list)} 个关系"
                )
            
            # 保存知识图谱JSON
            output_data = {
                "entities": unique_entities_list,
                "relationships": unique_relationships_list,
                "metadata": {
                    "extraction_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "entity_count": len(unique_entities_list),
                    "relationship_count": len(unique_relationships_list),
                    "entity_type_counts": entity_type_counts
                }
            }
            
            json_path = work_dir / "04_knowledge_graph.json"
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(output_data, f, ensure_ascii=False, indent=2)
            
            # 停止构建知识图谱动画
            kg_animation.stop(f"知识图谱构建完成！已保存至 {json_path.name}")
            print()
            
            return output_data
            
        except Exception as e:
            # 确保停止所有动画
            if 'loading_animation' in locals():
                loading_animation.stop()
            if 'kg_animation' in locals():
                kg_animation.stop()
            print(f"\n  ✗ 实体抽取失败: {e}\n")
            import traceback
            traceback.print_exc()
            return None
    
    def _step6_vectorize_to_redis(self, doc_name: str, work_dir: Path) -> bool:
        """
        步骤6: 向量化文档到Redis
        
        将markdown文档向量化并存储到Redis向量数据库，用于RAG检索
        同时创建统一的medical_docs索引，方便专家系统检索
        """
        print("【步骤6/7】向量化文档到Redis...")
        
        try:
            # 导入向量化工具
            from Construct.knowledge_rag_vectorizer import KnowledgeRAGVectorizer
            
            # 初始化向量化器
            print("  • 初始化向量化器...")
            vectorizer = KnowledgeRAGVectorizer()
            
            # 向量化markdown文档
            markdown_path = work_dir / "03_document.md"
            if not markdown_path.exists():
                print(f"  ⚠ Markdown文件不存在: {markdown_path}")
                return False
            
            # 读取markdown内容
            with open(markdown_path, 'r', encoding='utf-8') as f:
                markdown_content = f.read()
            
            from llama_index.core.node_parser import SentenceSplitter
            
            # 配置文本分割器
            print("  • 分割文档...")
            splitter = SentenceSplitter(
                chunk_size=1500,
                chunk_overlap=150,
                separator="\n\n## ",
                paragraph_separator="\n\n\n\n",
            )
            
            # 分割文档
            text_chunks = splitter.split_text(markdown_content)
            print(f"  ✓ 文档分割完成，共 {len(text_chunks)} 个文本块")
            
            # === 方案1：创建文档特定的kg_索引 ===
            kg_index_name = f"kg_{doc_name.replace(' ', '_').replace('-', '_')}"
            print(f"  • 创建索引: {kg_index_name}")
            vectorizer.create_index(kg_index_name)
            
            # === 方案2：同时添加到统一的medical_docs索引 ===
            # 这样专家系统可以直接使用medical_docs检索所有文档
            medical_docs_index = "medical_docs"
            print(f"  • 创建/更新统一索引: {medical_docs_index}")
            
            # 检查medical_docs索引是否存在
            try:
                existing_indexes = vectorizer.redis_client.execute_command("FT._LIST")
                # 兼容 decode_responses 的两种情况
                index_exists = False
                for idx in existing_indexes:
                    # idx 可能是 str 或 bytes
                    if isinstance(idx, bytes):
                        if idx == medical_docs_index.encode():
                            index_exists = True
                            break
                    elif isinstance(idx, str):
                        if idx == medical_docs_index:
                            index_exists = True
                            break
                
                if not index_exists:
                    vectorizer.create_index(medical_docs_index)
                    print(f"  ✓ 创建新索引: {medical_docs_index}")
                else:
                    print(f"  ✓ 索引已存在: {medical_docs_index}")
            except Exception as e:
                print(f"  ⚠ 检查索引失败: {e}")
                # 即使检查失败，也尝试创建索引（如果索引已存在，create_index 会处理）
                try:
                    vectorizer.create_index(medical_docs_index)
                    print(f"  ✓ 尝试创建索引: {medical_docs_index}")
                except Exception as create_err:
                    print(f"  ✗ 创建索引失败: {create_err}")
            
            # 存储到两个索引
            print("  • 正在向量化并存储...")
            import numpy as np
            import json
            
            stored_count = 0
            for i, chunk_text in enumerate(text_chunks):
                # 生成向量嵌入
                embedding = vectorizer.embed_model.get_text_embedding(chunk_text)
                
                # 准备元数据
                metadata = {
                    "chunk_id": f"chunk_{i}",
                    "source_document": doc_name,
                    "chunk_type": "markdown",
                    "text_length": len(chunk_text),
                    "chunk_index": i,
                    "total_chunks": len(text_chunks)
                }
                
                # 存储到kg_索引
                kg_redis_key = f"vec:{kg_index_name}:chunk_{i}"
                vectorizer.redis_client.hset(kg_redis_key, mapping={
                    "vector": np.array(embedding, dtype=np.float32).tobytes(),
                    "content": chunk_text,
                    "metadata": json.dumps(metadata, ensure_ascii=False),
                    "chunk_id": f"chunk_{i}",
                    "entity_type": "Document",
                    "source_document": doc_name
                })
                
                # 同时存储到medical_docs统一索引
                md_redis_key = f"vec:{medical_docs_index}:{doc_name}_chunk_{i}"
                vectorizer.redis_client.hset(md_redis_key, mapping={
                    "vector": np.array(embedding, dtype=np.float32).tobytes(),
                    "content": chunk_text,
                    "metadata": json.dumps(metadata, ensure_ascii=False),
                    "chunk_id": f"{doc_name}_chunk_{i}",
                    "entity_type": "Document",
                    "source_document": doc_name
                })
                
                stored_count += 1
                
                # 显示进度
                if stored_count % 20 == 0:
                    print(f"  • 已存储 {stored_count}/{len(text_chunks)} 个文本块")
            
            print(f"  ✓ 向量化完成！共存储 {stored_count} 个文本块")
            print(f"  ✓ 文档特定索引: {kg_index_name}")
            print(f"  ✓ 统一检索索引: {medical_docs_index}\n")
            
            return True
            
        except Exception as e:
            print(f"  ✗ 向量化失败: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def _step7_vectorize_symptoms(self, doc_name: str) -> bool:
        """
        步骤7: 症状向量化到Neo4j
        
        只向量化与当前文档相关的Symptom节点：
        - 通过 Disease->SOURCE_FROM->LiteratureSource 关系确定文档范围
        - 通过 Disease->HAS_SYMPTOM->Symptom 关系找到相关症状
        - 为这些症状创建向量索引，用于患者症状匹配
        
        Args:
            doc_name: 文档名称（用于限定向量化范围）
            
        Returns:
            是否成功
        """
        print("【步骤7/7】症状向量化到Neo4j...")
        
        # 检查SymptomVectorizer是否可用
        if not SYMPTOM_VECTORIZER_AVAILABLE:
            print("  ⚠ SymptomVectorizer 不可用，跳过症状向量化")
            print("  提示：这不影响知识图谱的基本功能\n")
            return False
        
        try:
            print("  • 初始化症状向量化器...")
            
            # 创建症状向量化器实例
            vectorizer = SymptomVectorizer(
                uri=self.neo4j_uri,
                user=self.neo4j_user,
                password=self.neo4j_password,
                model_path=str(get_path("m3e_model"))
            )
            
            # 使用统一的症状向量索引名（与MCP服务兼容）
            # MCP服务固定使用 "enhanced_symptom_vectors"，所以这里也使用相同的索引名
            index_name = "enhanced_symptom_vectors"
            
            print(f"  • 正在向量化知识图谱中的所有症状节点...")
            print(f"  • 索引名称: {index_name}（统一索引，供MCP服务使用）")
            print(f"  • 向量化策略: 重新向量化所有症状节点（确保数据完整性）")
            print(f"  • 触发原因: 文档 '{doc_name}' 已导入Neo4j")
            
            # 调用增强症状向量化
            # 注意：不传递document_name参数，让它向量化所有症状
            # 这样确保：1) MCP服务能检索到所有文档的症状；2) 不会遗漏其他文档的症状
            # 虽然会重新向量化所有症状，但确保了数据完整性
            vector_store = vectorizer.create_enhanced_symptom_vectors(
                index_name=index_name,
                document_name=None  # 不过滤文档，向量化所有症状节点
            )
            
            if vector_store:
                print(f"  ✓ 症状向量化完成！")
                print(f"  ✓ 索引名称: {index_name}")
                print(f"  ✓ 向量化范围: 所有症状节点（跨所有已导入的文档）")
                print(f"  ✓ MCP服务兼容: ✓ 可通过 symptom_search_analyze 工具检索症状\n")
                return True
            else:
                print(f"  ✗ 症状向量化失败：未能创建向量索引\n")
                return False
                
        except Exception as e:
            print(f"  ✗ 症状向量化失败: {e}")
            import traceback
            traceback.print_exc()
            print("  提示：症状向量化失败不影响知识图谱的其他功能\n")
            return False
    
    def _step5_import_to_neo4j(self, knowledge_graph: Dict, work_dir: Path) -> bool:
        """步骤5: 导入Neo4j"""
        print("【步骤5/7】导入Neo4j...")
        
        try:
            # 连接到Neo4j
            graph = Graph(self.neo4j_uri, auth=(self.neo4j_user, self.neo4j_password))
            print(f"  ✓ 已连接到Neo4j数据库")
            
            # 获取文档名称（从工作目录名称）
            document_name = work_dir.name
            print(f"  • 文档名称: {document_name}")
            
            # 创建节点映射
            node_map = {}
            
            # 1. 首先创建文献来源节点（基于文档名称，而非LLM抽取）
            # 先删除所有同名的旧节点（确保干净的状态）
            cleanup_query = """
            MATCH (n:LiteratureSource {name: $name})
            DETACH DELETE n
            """
            graph.run(cleanup_query, name=document_name)
            print(f"  • 已清理旧的文献来源节点（如果存在）")
            
            # 创建新的文献来源节点
            literature_node = Node(
                "LiteratureSource",
                name=document_name,
                description=f"医学文献：{document_name}",
                source_type="clinical_consensus",  # 可以根据文档类型调整
                import_date=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            )
            graph.create(literature_node)  # 使用create而不是merge，因为已经清理过了
            node_map[document_name] = literature_node
            print(f"  ✓ 已创建文献来源节点: {document_name}")
            
            # 2. 清理旧的实体节点（如果是重新构建）
            # 找出所有来自当前文档的实体，并删除它们
            cleanup_entities_query = """
            MATCH (e)-[:SOURCE_FROM]->(lit:LiteratureSource {name: $doc_name})
            DETACH DELETE e
            """
            try:
                graph.run(cleanup_entities_query, doc_name=document_name)
                print(f"  • 已清理来自当前文档的旧实体节点（如果存在）")
            except Exception as e:
                print(f"  • 清理旧实体时出错（可能是首次构建）: {e}")
            
            # 3. 创建实体节点
            entities = knowledge_graph['entities']
            print(f"  • 正在创建 {len(entities)} 个实体节点...")
            
            for entity in entities:
                # 过滤掉LiteratureSource类型（已经单独创建）
                if entity['entity_type'] == 'LiteratureSource':
                    continue
                    
                node = Node(
                    entity['entity_type'],
                    name=entity['name'],
                    description=entity.get('description', '')
                )
                graph.create(node)
                node_map[entity['name']] = node
            
            print(f"  ✓ 已创建 {len([e for e in entities if e['entity_type'] != 'LiteratureSource'])} 个实体节点")
            
            # 4. 只为Disease类型的实体创建到文献来源的关系
            print(f"  • 正在为Disease节点创建到文献来源的关系...")
            source_relations_count = 0
            for entity in entities:
                # 只有Disease类型才创建SOURCE_FROM关系
                if entity['entity_type'] == 'Disease':
                    entity_node = node_map.get(entity['name'])
                    if entity_node:
                        source_relation = Relationship(
                            entity_node,
                            "SOURCE_FROM",
                            literature_node,
                            description=f"该疾病来源于文献《{document_name}》"
                        )
                        graph.create(source_relation)
                        source_relations_count += 1
            
            print(f"  ✓ 已创建 {source_relations_count} 个Disease->LiteratureSource关系")
            
            # 5. 创建实体间的关系
            relationships = knowledge_graph['relationships']
            print(f"  • 正在创建 {len(relationships)} 个实体间关系...")
            
            created_relations = 0
            for rel in relationships:
                source_node = node_map.get(rel['source'])
                target_node = node_map.get(rel['target'])
                
                if source_node and target_node:
                    relationship = Relationship(
                        source_node,
                        rel['relation_type'],
                        target_node,
                        description=rel.get('description', '')
                    )
                    graph.create(relationship)
                    created_relations += 1
            
            print(f"  ✓ 已创建 {created_relations} 个实体间关系")
            print(f"\n  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
            print(f"  ✓ 知识图谱导入成功！")
            print(f"    - 文献来源: 1个")
            print(f"    - 实体节点: {len(entities)}个")
            print(f"    - 来源关系: {source_relations_count}个")
            print(f"    - 实体关系: {created_relations}个")
            print(f"  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n")
            
            return True
            
        except Exception as e:
            print(f"  ✗ Neo4j导入失败: {e}")
            print(f"  提示：请确保Neo4j服务已启动，且连接配置正确\n")
            import traceback
            traceback.print_exc()
            return False


def main():
    """主函数：演示如何使用工作流"""
    
    # 创建工作流实例（使用config.py中的配置）
    workflow = KnowledgeWorkflow()
    
    # 示例：处理一个PDF文档
    pdf_path = r"O:\MyProject\RAG\DB\uploads\坏死性软组织感染临床诊治急诊专家共识.pdf"
    
    result = workflow.process_document(pdf_path)
    
    if result:
        print(f"\n✓ 工作流执行成功！")
        print(f"✓ 结果保存在: {result}")
    else:
        print(f"\n✗ 工作流执行失败！")


if __name__ == "__main__":
    main()


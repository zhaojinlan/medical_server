"""
知识图谱管理服务 - REST API
提供医学知识图谱的构建与管理功能
包括：PDF上传、实体抽取、图谱构建、文档管理等

注意：MCP工具服务已分离至 MCP/mcp_server.py (端口8001)
本服务专注于REST API和前端交互 (端口8000)
"""

from fastapi import FastAPI, HTTPException, UploadFile, File, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse
# MCP相关导入已移除 - MCP服务由独立文件MCP/mcp_server.py提供
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from pathlib import Path
from neo4j import GraphDatabase
from datetime import datetime
from collections import defaultdict
import uvicorn
import sys
import os
import json
import uuid
import traceback
import asyncio

# 添加项目路径
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# 导入全局配置
from config import NEO4J_CONFIG, REDIS_CONFIG, get_path, PATHS

# 导入Construct相关模块
try:
    from Construct.knowledge_workflow import KnowledgeWorkflow
except ImportError:
    KnowledgeWorkflow = None
    print("警告：无法导入 KnowledgeWorkflow")

try:
    from Construct.symptom_vectorizer import SymptomVectorizer
except ImportError:
    SymptomVectorizer = None
    print("警告：无法导入 SymptomVectorizer")

try:
    from Construct.knowledge_rag_vectorizer import KnowledgeRAGVectorizer
except ImportError:
    KnowledgeRAGVectorizer = None
    print("警告：无法导入 KnowledgeRAGVectorizer")

try:
    from Construct.knowledge_data_manager import get_data_manager
    data_manager = get_data_manager(
        redis_host=REDIS_CONFIG['host'],
        redis_port=REDIS_CONFIG['port'],
        redis_password=REDIS_CONFIG['password'],
        neo4j_uri=NEO4J_CONFIG['uri'],
        neo4j_user=NEO4J_CONFIG['user'],
        neo4j_password=NEO4J_CONFIG['password']
    )
except ImportError as e:
    data_manager = None
    print(f"警告：无法导入数据管理器: {e}")

# 导入RAG工具
try:
    from RAG.tools.KGQuery import DiseaseRiskFactorQuery, SymptomDiseaseAnalyzer
except ImportError as e:
    print(f"警告：无法导入KGQuery工具: {e}")
    DiseaseRiskFactorQuery = None
    SymptomDiseaseAnalyzer = None

# Neo4j配置（支持环境变量覆盖）
NEO4J_URI = os.getenv("NEO4J_URI", NEO4J_CONFIG["uri"])
NEO4J_USER = os.getenv("NEO4J_USER", NEO4J_CONFIG["user"])
NEO4J_PASS = os.getenv("NEO4J_PASSWORD", NEO4J_CONFIG["password"])

# ============================================================================
# FastAPI 应用 - REST API部分
# ============================================================================

app = FastAPI(
    title="知识图谱管理服务", 
    description="医学知识图谱构建与管理REST API",
    version="2.0.0"
)

# 配置CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# PDF 处理进度跟踪
pdf_progress_store = defaultdict(dict)

class PDFProgressTracker:
    """PDF 处理进度跟踪器"""
    
    def __init__(self, task_id: str):
        self.task_id = task_id
        self.start_time = datetime.now()
        pdf_progress_store[task_id] = {
            "status": "processing",
            "progress": 0,
            "message": "正在准备处理...",
            "current_step": "",
            "start_time": self.start_time.isoformat()
        }
    
    def update(self, progress: int, message: str, current_step: str = ""):
        """更新进度"""
        pdf_progress_store[self.task_id].update({
            "status": "processing",
            "progress": min(progress, 100),
            "message": message,
            "current_step": current_step,
            "updated_at": datetime.now().isoformat()
        })
    
    def complete(self, message: str = "处理完成"):
        """标记为完成"""
        pdf_progress_store[self.task_id].update({
            "status": "completed",
            "progress": 100,
            "message": message,
            "completed_at": datetime.now().isoformat()
        })
    
    def error(self, message: str):
        """标记为失败"""
        pdf_progress_store[self.task_id].update({
            "status": "error",
            "message": message,
            "failed_at": datetime.now().isoformat()
        })
    
    @staticmethod
    def get_progress(task_id: str) -> Dict:
        """获取进度信息"""
        return pdf_progress_store.get(task_id, {})

# ============================================================================
# REST API 接口（知识图谱管理）
# ============================================================================

class ExtractEntitiesRequest(BaseModel):
    """实体抽取请求"""
    document_name: str

class BuildGraphRequest(BaseModel):
    """构建知识图谱请求"""
    document_name: str
    entities: List[Dict[str, Any]]
    relationships: List[Dict[str, Any]]

@app.get("/")
async def root():
    """根路径"""
    return {
        "service": "知识图谱管理服务", 
        "version": "2.0.0", 
        "rest_api": "/api/knowledge/*",
        "description": "医学知识图谱构建与管理API",
        "note": "MCP工具服务运行在独立端口8001"
    }

@app.get("/api/knowledge/list")
async def list_knowledge_documents():
    """列出所有已处理的文档"""
    try:
        knowledges_dir = get_path("knowledges_dir")
        if not knowledges_dir.exists():
            return {"documents": []}
        
        documents = []
        for dir_path in knowledges_dir.iterdir():
            if dir_path.is_dir():
                json_path = dir_path / "04_knowledge_graph.json"
                has_graph = json_path.exists()
                
                metadata = {}
                if has_graph:
                    try:
                        with open(json_path, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            metadata = data.get('metadata', {})
                    except:
                        pass
                
                documents.append({
                    "name": dir_path.name,
                    "path": str(dir_path),
                    "has_graph": has_graph,
                    "metadata": metadata
                })
        
        return {"documents": documents}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取文档列表失败: {str(e)}")

@app.get("/api/knowledge/load/{document_name}")
async def load_knowledge_document(document_name: str):
    """加载特定文档的知识图谱数据"""
    try:
        knowledges_dir = get_path("knowledges_dir")
        doc_path = knowledges_dir / document_name
        
        if not doc_path.exists():
            raise HTTPException(status_code=404, detail=f"文档不存在: {document_name}")
        
        # 读取HTML文件（如果存在）
        html_raw = None
        html_cleaned = None
        
        raw_html_path = doc_path / "01_raw.html"
        if raw_html_path.exists():
            with open(raw_html_path, 'r', encoding='utf-8') as f:
                html_raw = f.read()
        
        cleaned_html_path = doc_path / "02_cleaned.html"
        if cleaned_html_path.exists():
            with open(cleaned_html_path, 'r', encoding='utf-8') as f:
                html_cleaned = f.read()
        
        # 读取知识图谱JSON（如果存在）
        entities = []
        relationships = []
        has_knowledge_graph = False
        
        json_path = doc_path / "04_knowledge_graph.json"
        if json_path.exists():
            with open(json_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                entities = data.get("entities", [])
                relationships = data.get("relationships", [])
                has_knowledge_graph = True
        
        return {
            "document_name": document_name,
            "html_raw": html_raw,
            "html_cleaned": html_cleaned,
            "entities": entities,
            "relationships": relationships,
            "has_knowledge_graph": has_knowledge_graph
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"加载文档失败: {str(e)}")

@app.post("/api/knowledge/upload")
async def upload_knowledge_document(file: UploadFile = File(...)):
    """上传医学文献并进行初步处理（异步）"""
    try:
        if not file.filename.endswith('.pdf'):
            raise HTTPException(status_code=400, detail="只支持PDF文件")
        
        task_id = str(uuid.uuid4())
        doc_name = Path(file.filename).stem
        
        temp_dir = Path("temp_uploads")
        temp_dir.mkdir(exist_ok=True)
        temp_pdf_path = temp_dir / f"{task_id}_{file.filename}"
        
        content = await file.read()
        with open(temp_pdf_path, 'wb') as f:
            f.write(content)
        
        # 在后台处理
        asyncio.create_task(process_pdf_document(task_id, temp_pdf_path, file.filename))
        
        return {
            "message": "文件上传成功，正在处理中",
            "task_id": task_id,
            "document_name": doc_name,
            "filename": file.filename
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"文件上传失败: {str(e)}")

async def process_pdf_document(task_id: str, file_path: Path, filename: str):
    """后台异步处理 PDF 文档 - 完整流程（7个步骤）"""
    tracker = PDFProgressTracker(task_id)
    doc_name = Path(filename).stem
    
    try:
        tracker.update(5, "【步骤1/7】正在初始化处理流程...", f"文件: {filename}")
        
        if KnowledgeWorkflow is None:
            tracker.error("知识图谱工作流未初始化")
            return
        
        workflow = KnowledgeWorkflow()
        work_dir = get_path("knowledges_dir") / doc_name
        work_dir.mkdir(parents=True, exist_ok=True)
        
        # 步骤1: Docling扫描
        tracker.update(10, "【步骤1/7】正在转换 PDF...", "使用 Docling 解析文档")
        html_raw = workflow._step1_docling_scan(file_path, work_dir)
        if not html_raw:
            tracker.error("PDF 解析失败")
            return
        
        # 步骤2: 清洗HTML
        tracker.update(25, "【步骤2/7】PDF 转换完成", "正在清洗 HTML...")
        html_cleaned = workflow._step2_clean_html(html_raw, work_dir)
        if not html_cleaned:
            tracker.error("HTML 清洗失败")
            return
        
        # 步骤3: 转换为Markdown
        tracker.update(40, "【步骤3/7】HTML 清洗完成", "正在转换为 Markdown...")
        markdown_content = workflow._step3_convert_to_markdown(html_cleaned, work_dir)
        if not markdown_content:
            tracker.error("Markdown 转换失败")
            return
        
        # 步骤4: 实体抽取（耗时较长）
        tracker.update(55, "【步骤4/7】Markdown 转换完成", "正在进行实体抽取（耗时较长，请耐心等待）...")
        
        def update_extraction_progress(progress, message, detail):
            """实体抽取的进度回调"""
            # 将0-100的进度映射到55-70的范围
            mapped_progress = 55 + (progress * 15 / 100)
            tracker.update(int(mapped_progress), f"【步骤4/7】{message}", detail)
        
        knowledge_graph = workflow._step4_entity_extraction(
            markdown_content, 
            work_dir, 
            progress_callback=update_extraction_progress
        )
        
        if not knowledge_graph:
            tracker.error("实体抽取失败")
            return
        
        entity_count = len(knowledge_graph.get('entities', []))
        relation_count = len(knowledge_graph.get('relationships', []))
        tracker.update(70, "【步骤4/7】实体抽取完成", f"提取了 {entity_count} 个实体，{relation_count} 个关系")
        
        # 步骤5: 导入Neo4j
        tracker.update(75, "【步骤5/7】正在导入 Neo4j...", "构建知识图谱")
        neo4j_success = workflow._step5_import_to_neo4j(knowledge_graph, work_dir)
        
        if not neo4j_success:
            tracker.update(80, "【步骤5/7】Neo4j 导入失败", "但其他步骤已完成，可继续使用")
        else:
            tracker.update(83, "【步骤5/7】Neo4j 导入成功", "知识图谱已创建")
        
        # 步骤6: Redis向量化
        tracker.update(85, "【步骤6/7】正在进行文档向量化...", "创建语义检索索引")
        vectorize_success = workflow._step6_vectorize_to_redis(doc_name, work_dir)
        
        if not vectorize_success:
            tracker.update(88, "【步骤6/7】文档向量化失败", "但知识图谱已创建，可使用图数据库查询")
        else:
            tracker.update(90, "【步骤6/7】文档向量化完成", "语义检索索引已创建")
        
        # 步骤7: 症状向量化（自动触发，只向量化当前文档相关的症状）
        tracker.update(92, "【步骤7/7】正在进行症状向量化...", "为症状节点创建向量索引")
        symptom_vectorize_success = workflow._step7_vectorize_symptoms(doc_name)
        
        if not symptom_vectorize_success:
            tracker.update(95, "【步骤7/7】症状向量化跳过", "不影响基本功能")
        else:
            tracker.update(97, "【步骤7/7】症状向量化完成", "症状匹配功能已启用")
        
        # 注册到数据管理器
        if data_manager is not None:
            try:
                redis_indices = []
                neo4j_indices = []
                doc_name_safe = doc_name.replace(' ', '_').replace('-', '_')
                
                if vectorize_success:
                    redis_indices.append(f"kg_{doc_name_safe}")
                
                if symptom_vectorize_success:
                    # 症状向量索引存储在Neo4j中（使用统一索引名）
                    neo4j_indices.append("enhanced_symptom_vectors")
                
                data_manager.register_document(
                    document_name=doc_name,
                    redis_indices=redis_indices,
                    neo4j_labels=neo4j_indices if neo4j_indices else None,
                    entity_count=entity_count,
                    relationship_count=relation_count
                )
                print(f">>> 已注册到数据管理器: {doc_name}")
            except Exception as e:
                print(f">>> 注册到数据管理器失败: {e}")
        
        # 清理临时文件
        if file_path.exists():
            file_path.unlink()
        
        # 构建完成消息
        status_parts = []
        if neo4j_success:
            status_parts.append(f"✓ 知识图谱已创建（{entity_count}个实体，{relation_count}个关系）")
        if vectorize_success:
            status_parts.append("✓ 语义检索索引已创建")
        if symptom_vectorize_success:
            status_parts.append("✓ 症状向量化已完成")
        
        complete_message = f"文档 {doc_name} 处理完成！" + ("".join([f"\n{part}" for part in status_parts]) if status_parts else "")
        tracker.complete(complete_message)
        
    except Exception as e:
        traceback.print_exc()
        tracker.error(f"处理失败: {str(e)}")

@app.post("/api/knowledge/extract")
async def extract_entities(request: ExtractEntitiesRequest):
    """实体抽取（异步）"""
    try:
        task_id = str(uuid.uuid4())
        asyncio.create_task(process_entity_extraction(task_id, request.document_name))
        
        return {
            "message": "实体抽取已开始",
            "task_id": task_id,
            "document_name": request.document_name
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"实体抽取启动失败: {str(e)}")

async def process_entity_extraction(task_id: str, document_name: str):
    """后台异步实体抽取"""
    tracker = PDFProgressTracker(task_id)
    
    try:
        tracker.update(5, "正在准备实体抽取...", f"文档: {document_name}")
        
        if KnowledgeWorkflow is None:
            tracker.error("知识图谱工作流未初始化")
            return
        
        work_dir = get_path("knowledges_dir") / document_name
        if not work_dir.exists():
            tracker.error("文档工作目录不存在")
            return
        
        markdown_path = work_dir / "03_document.md"
        if not markdown_path.exists():
            tracker.error("Markdown文件不存在")
            return
        
        with open(markdown_path, 'r', encoding='utf-8') as f:
            markdown_content = f.read()
        
        workflow = KnowledgeWorkflow()
        
        def update_progress(progress, message, detail):
            tracker.update(progress, message, detail)
        
        tracker.update(20, "正在进行实体抽取...", "使用 LLM 分析文档")
        result = workflow._step4_entity_extraction(markdown_content, work_dir, progress_callback=update_progress)
        
        if not result:
            tracker.error("实体抽取失败")
            return
        
        tracker.complete(f"实体抽取完成！共 {len(result.get('entities', []))} 个实体，{len(result.get('relationships', []))} 个关系")
        
    except Exception as e:
        traceback.print_exc()
        tracker.error(f"实体抽取失败: {str(e)}")

@app.post("/api/knowledge/build")
async def build_knowledge_graph(request: BuildGraphRequest):
    """构建知识图谱"""
    try:
        if KnowledgeWorkflow is None:
            raise HTTPException(status_code=500, detail="知识图谱工作流未初始化")
        
        work_dir = get_path("knowledges_dir") / request.document_name
        if not work_dir.exists():
            raise HTTPException(status_code=404, detail="文档工作目录不存在")
        
        # 构建知识图谱
        entity_type_counts = {}
        for entity in request.entities:
            entity_type = entity['entity_type']
            entity_type_counts[entity_type] = entity_type_counts.get(entity_type, 0) + 1
        
        knowledge_graph = {
            "entities": request.entities,
            "relationships": request.relationships,
            "metadata": {
                "extraction_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "entity_count": len(request.entities),
                "relationship_count": len(request.relationships),
                "entity_type_counts": entity_type_counts,
                "edited": True
            }
        }
        
        # 保存JSON
        json_path = work_dir / "04_knowledge_graph.json"
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(knowledge_graph, f, ensure_ascii=False, indent=2)
        
        workflow = KnowledgeWorkflow()
        success = workflow._step5_import_to_neo4j(knowledge_graph, work_dir)
        
        # 症状向量化
        symptom_vectorize_success = False
        if success and SymptomVectorizer is not None:
            try:
                vectorizer = SymptomVectorizer(
                    uri=NEO4J_CONFIG["uri"],
                    user=NEO4J_CONFIG["user"],
                    password=NEO4J_CONFIG["password"],
                    model_path=str(get_path("m3e_model"))
                )
                
                doc_name_safe = request.document_name.replace(' ', '_').replace('-', '_')
                index_name = f"symptom_vectors_{doc_name_safe}"
                
                vector_store = vectorizer.create_enhanced_symptom_vectors(
                    index_name=index_name,
                    document_name=request.document_name
                )
                
                if vector_store:
                    symptom_vectorize_success = True
                    
            except Exception as e:
                print(f">>> Symptom节点向量化出错: {e}")
        
        # RAG向量化
        rag_vectorize_success = False
        rag_vectorize_error = None
        rag_results = {}
        if KnowledgeRAGVectorizer is not None:
            try:
                rag_vectorizer = KnowledgeRAGVectorizer(
                    host=REDIS_CONFIG['host'],
                    port=REDIS_CONFIG['port'],
                    password=REDIS_CONFIG['password']
                )
                
                rag_results = rag_vectorizer.vectorize_knowledge_document(
                    document_name=request.document_name,
                    vectorize_markdown=True,
                    vectorize_entities=False
                )
                
                if rag_results.get('markdown_vectorized'):
                    rag_vectorize_success = True
                    
            except Exception as e:
                rag_vectorize_error = str(e)
                print(f">>> RAG向量化出错: {e}")
                traceback.print_exc()
        
        # 注册到数据管理器
        if data_manager is not None:
            try:
                redis_indices = []
                if rag_vectorize_success:
                    doc_name_safe = request.document_name.replace(' ', '_').replace('-', '_')
                    redis_indices.append(f"kg_{doc_name_safe}")
                
                if symptom_vectorize_success:
                    doc_name_safe = request.document_name.replace(' ', '_').replace('-', '_')
                    redis_indices.append(f"symptom_vectors_{doc_name_safe}")
                
                data_manager.register_document(
                    document_name=request.document_name,
                    redis_indices=redis_indices,
                    neo4j_labels=None,
                    entity_count=len(request.entities),
                    relationship_count=len(request.relationships)
                )
            except Exception as e:
                print(f">>> 注册到数据管理器失败: {e}")
        
        # 构建详细的状态消息
        status_parts = []
        warnings = []
        
        if success:
            status_parts.append("✓ Neo4j图谱导入成功")
        else:
            warnings.append("✗ Neo4j图谱导入失败")
        
        if symptom_vectorize_success:
            status_parts.append("✓ 症状向量化成功")
        else:
            warnings.append("⚠ 症状向量化失败")
        
        if rag_vectorize_success:
            status_parts.append("✓ RAG向量化成功")
        else:
            if rag_vectorize_error:
                warnings.append(f"⚠ RAG向量化失败: {rag_vectorize_error}")
            else:
                warnings.append("⚠ RAG向量化失败")
        
        # 构建主消息
        if success:
            main_message = "知识图谱构建完成"
            if warnings:
                main_message += f"，但有 {len(warnings)} 个警告"
        else:
            main_message = "知识图谱构建失败"
        
        return {
            "message": main_message,
            "details": "; ".join(status_parts) if status_parts else "无成功步骤",
            "warnings": warnings,
            "neo4j_imported": success,
            "symptom_vectorized": symptom_vectorize_success,
            "rag_vectorized": rag_vectorize_success,
            "rag_results": rag_results,
            "rag_error": rag_vectorize_error,
            "entity_count": len(request.entities),
            "relationship_count": len(request.relationships)
        }
        
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"知识图谱构建失败: {str(e)}")

@app.get("/api/knowledge/progress/{task_id}")
async def get_pdf_progress_stream(task_id: str):
    """
    SSE端点：获取PDF处理进度流
    """
    async def event_generator():
        try:
            while True:
                progress_data = PDFProgressTracker.get_progress(task_id)
                
                if not progress_data:
                    yield {
                        "event": "error",
                        "data": json.dumps({"error": "任务不存在"})
                    }
                    break
                
                yield {
                    "event": "progress",
                    "data": json.dumps(progress_data)
                }
                
                if progress_data.get("status") in ["completed", "error"]:
                    await asyncio.sleep(1)
                    break
                
                await asyncio.sleep(0.5)
                
        except asyncio.CancelledError:
            print(f"[SSE] 客户端断开连接: {task_id}")
        except Exception as e:
            print(f"[SSE] 错误: {e}")
            yield {
                "event": "error",
                "data": json.dumps({"error": str(e)})
            }
    
    return EventSourceResponse(event_generator())

@app.get("/api/knowledge/export/{document_name}")
async def export_knowledge_graph(document_name: str):
    """导出知识图谱JSON文件"""
    try:
        knowledges_dir = get_path("knowledges_dir")
        work_dir = knowledges_dir / document_name
        json_path = work_dir / "04_knowledge_graph.json"
        
        if not json_path.exists():
            raise HTTPException(status_code=404, detail="知识图谱文件不存在")
        
        return FileResponse(
            path=json_path,
            filename=f"{document_name}_knowledge_graph.json",
            media_type="application/json"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"导出失败: {str(e)}")

@app.delete("/api/knowledge/delete/{document_name}")
async def delete_knowledge_document(
    document_name: str,
    delete_files: bool = True,
    delete_redis: bool = True,
    delete_neo4j: bool = True
):
    """删除知识文档及其所有相关资源"""
    try:
        if data_manager is None:
            raise HTTPException(status_code=500, detail="数据管理器未初始化")
        
        print(f">>> 收到删除请求: {document_name}")
        print(f"    - 删除文件: {delete_files}")
        print(f"    - 删除Redis: {delete_redis}")
        print(f"    - 删除Neo4j: {delete_neo4j}")
        
        # 先同步元数据，确保信息最新
        try:
            data_manager.sync_metadata(document_name)
            print(f"    ✓ 已同步元数据")
        except Exception as e:
            print(f"    ⚠ 同步元数据失败: {e}")
        
        # 执行删除
        result = data_manager.delete_document(
            document_name=document_name,
            delete_files=delete_files,
            delete_redis=delete_redis,
            delete_neo4j=delete_neo4j,
            dry_run=False
        )
        
        # 构建详细的删除报告
        report_parts = []
        if result['files_deleted']:
            report_parts.append("✓ 文件夹已删除")
        if result['redis_deleted']:
            report_parts.append(f"✓ 已删除 {len(result['redis_deleted'])} 个Redis索引")
        if result['neo4j_deleted']:
            report_parts.append("✓ Neo4j节点已删除")
        
        detailed_message = "; ".join(report_parts) if report_parts else "无操作"
        
        if result['errors']:
            return {
                "success": False,
                "message": f"删除过程中遇到 {len(result['errors'])} 个错误",
                "details": detailed_message,
                "errors": result['errors'],
                "result": result
            }
        else:
            return {
                "success": True,
                "message": "文档删除成功",
                "details": detailed_message,
                "result": result
            }
        
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"删除文档失败: {str(e)}")

@app.post("/api/knowledge/sync-metadata")
async def sync_metadata():
    """同步元数据并验证数据一致性"""
    try:
        if data_manager is None:
            raise HTTPException(status_code=500, detail="数据管理器未初始化")
        
        print(">>> 开始同步元数据...")
        data_manager.sync_metadata()
        
        # 获取统计信息
        stats = data_manager.get_storage_stats()
        
        # 检查孤立资源（预演模式）
        print(">>> 检查孤立资源...")
        orphaned = data_manager.cleanup_orphaned_resources(dry_run=True)
        
        # 构建一致性报告
        consistency_issues = []
        if orphaned['orphaned_redis_indices']:
            consistency_issues.append(f"{len(orphaned['orphaned_redis_indices'])} 个孤立Redis索引")
        if orphaned['orphaned_neo4j_docs']:
            consistency_issues.append(f"{len(orphaned['orphaned_neo4j_docs'])} 个孤立Neo4j文献")
        
        consistency_status = "良好" if not consistency_issues else f"发现 {len(consistency_issues)} 类问题"
        
        return {
            "success": True,
            "message": "元数据同步完成",
            "stats": stats,
            "consistency_status": consistency_status,
            "consistency_issues": consistency_issues,
            "orphaned_resources": orphaned
        }
        
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"同步元数据失败: {str(e)}")

@app.get("/api/knowledge/stats")
async def get_storage_stats():
    """获取存储统计信息"""
    try:
        if data_manager is None:
            raise HTTPException(status_code=500, detail="数据管理器未初始化")
        
        stats = data_manager.get_storage_stats()
        return stats
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取统计信息失败: {str(e)}")

@app.post("/api/knowledge/cleanup-orphaned")
async def cleanup_orphaned_resources(dry_run: bool = True):
    """清理孤立资源"""
    try:
        if data_manager is None:
            raise HTTPException(status_code=500, detail="数据管理器未初始化")
        
        print(f">>> 开始清理孤立资源（{'预演' if dry_run else '实际删除'}）...")
        
        result = data_manager.cleanup_orphaned_resources(dry_run=dry_run)
        
        message = "孤立资源检测完成" if dry_run else "孤立资源清理完成"
        
        return {
            "success": True,
            "message": message,
            "result": result
        }
        
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"清理孤立资源失败: {str(e)}")

# ============================================================================
# 注意：MCP工具服务已分离
# ============================================================================
# MCP工具现在由独立的服务提供：MCP/mcp_server.py
# 本服务专注于REST API和知识图谱管理
# MCP服务运行在端口 8001，本服务运行在端口 8000
# ============================================================================

# ============================================================================
# 启动服务
# ============================================================================

if __name__ == "__main__":
    import socket
    
    # 获取本机IP地址
    hostname = socket.gethostname()
    local_ip = socket.gethostbyname(hostname)
    
    port = int(os.getenv("MCP_SERVER_PORT", "8000"))
    host = os.getenv("MCP_SERVER_HOST", "0.0.0.0")
    
    print("=" * 70)
    print("启动 知识图谱管理服务 (REST API)")
    print(f"  - 本机访问: http://localhost:{port}")
    print(f"  - 局域网访问: http://{local_ip}:{port}")
    print("=" * 70)
    print("\n可用功能:")
    print("  - 文档管理: /api/knowledge/list")
    print("  - PDF上传: /api/knowledge/upload")
    print("  - 实体抽取: /api/knowledge/extract")
    print("  - 图谱构建: /api/knowledge/build")
    print("  - 进度查询: /api/knowledge/progress/{task_id}")
    print("=" * 70)
    print("\n注意:")
    print("  - MCP工具服务在独立端口 8001")
    print("  - 启动MCP: 运行 '启动MCP服务端.bat' 或 'python -m MCP.mcp_server'")
    print("=" * 70)
    
    uvicorn.run(
        app,
        host=host,
        port=port,
        reload=False,
        log_level="info"
    )


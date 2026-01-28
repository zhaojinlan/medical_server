# mcp_nsti_service.py
from mcp.server.fastmcp import FastMCP
from neo4j import GraphDatabase
from typing import List, Dict, Any, Optional
import traceback
import os
import sys
from pathlib import Path
from langchain_community.vectorstores import Neo4jVector
from langchain_huggingface import HuggingFaceEmbeddings

# 导入全局配置
project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root))

from config import get_neo4j_config, get_path, get_redis_config

try:
    from RAG.tools.KGQuery import DiseaseRiskFactorQuery, SymptomDiseaseAnalyzer
except ModuleNotFoundError:
    # 兼容直接运行当前文件导致的包搜索路径问题
    from RAG.tools.KGQuery import DiseaseRiskFactorQuery, SymptomDiseaseAnalyzer

# 尝试导入Redis向量数据库
try:
    from RAG.tools.rag import RedisVectorDB
except ImportError:
    print("⚠ 警告: 无法导入RedisVectorDB，向量检索功能将不可用")
    RedisVectorDB = None

# ------------- 数据库连接配置（使用全局配置，支持环境变量覆盖） -------------
# 获取Neo4j配置
neo4j_config = get_neo4j_config()
NEO4J_URI = neo4j_config["uri"]
NEO4J_USER = neo4j_config["user"]
NEO4J_PASS = neo4j_config["password"]

# 获取Redis配置
redis_config = get_redis_config()

print("=" * 70)
print("MCP服务器配置信息")
print("=" * 70)
print(f"Neo4j URI: {NEO4J_URI}")
print(f"Neo4j User: {NEO4J_USER}")
print(f"Redis Host: {redis_config['host']}")
print(f"Redis Port: {redis_config['port']}")
print("=" * 70)

# MCP 服务名
# 修改 MCP/mcp_server.py 第30行
mcp = FastMCP("medical-knowledge", port=8002)
 
# ----------------- 工具：症状搜索并分析 -----------------
@mcp.tool()
def symptom_search_analyze(query: str, k: int = 5) -> Dict[str, Any]:
    """
    基于症状描述进行相似检索并查询相关疾病的风险因子。

    参数:
      - query: 症状描述（中文逗号/顿号分隔均可）
      - k: 返回相似症状数量（默认 5）

    返回:
      - { "query": str, "matches": [ { "symptom": str, "related_diseases": [str], "risk_factors": { disease: [ {"risk_factor": str, "description": str} ] } } ] }
    """
    try:
        # 初始化向量存储（使用全局配置）
        vector_store = Neo4jVector.from_existing_index(
            embedding=HuggingFaceEmbeddings(model_name=str(get_path("m3e_model"))),
            url=NEO4J_URI,
            username=NEO4J_USER,
            password=NEO4J_PASS,
            index_name="enhanced_symptom_vectors"
        )

        # 执行检索与分析
        with DiseaseRiskFactorQuery(neo4j_url=NEO4J_URI, username=NEO4J_USER, password=NEO4J_PASS) as risk_query_service:
            analyzer = SymptomDiseaseAnalyzer(vector_store, risk_query_service)
            results = analyzer.search_symptoms(query, k=k)

            # 结构化结果
            structured_matches: List[Dict[str, Any]] = []
            for i, result in enumerate(results, 1):
                metadata = getattr(result, 'metadata', {}) or {}
                symptom_name: str = metadata.get('name', f'未知症状_{i}')
                related_diseases: List[str] = metadata.get('related_diseases', []) or []

                disease_to_risk_list: Dict[str, List[Dict[str, str]]] = {}
                for disease in related_diseases:
                    if not disease:
                        continue
                    risk_factors = risk_query_service.query_risk_factors(disease)
                    disease_to_risk_list[disease] = [
                        {
                            "risk_factor": rf.get('risk_factor', ''),
                            "description": rf.get('risk_description', '')
                        }
                        for rf in risk_factors
                    ]

                structured_matches.append({
                    "symptom": symptom_name,
                    "related_diseases": related_diseases,
                    "risk_factors": disease_to_risk_list
                })

            return {
                "query": query,
                "k": k,
                "matches_count": len(structured_matches),
                "matches": structured_matches
            }

    except Exception as e:
        return {
            "error": str(e),
            "trace": traceback.format_exc()
        }


# @mcp.tool()
# def symptom_search_analyze(triage1_result: str, k: int = 5) -> Dict[str, Any]:


# ----------------- 工具：获取通用诊断检查方法 -----------------
@mcp.tool()
def get_common_diagnostic_methods(
    limit: int = 15,
    category_filter: Optional[str] = None
) -> Dict[str, Any]:
    """
    从知识图谱中获取通用的诊断检查方法（不限定特定疾病）。
    当针对某个疾病没有特异性诊断方法时，可以使用此工具获取通用检查建议。

    参数:
      - limit: 返回的检查方法数量上限（默认15）
      - category_filter: 可选的类别筛选（如"影像学"、"实验室检查"等）

    返回:
      - {
          "methods_count": int,
          "methods": [
            {
              "test_name": str,
              "test_description": str,
              "used_by_diseases": [str],  # 使用该方法的疾病列表
              "usage_count": int  # 使用该方法的疾病数量
            }
          ]
        }
    """
    try:
        driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASS))
        
        with driver.session() as session:
            # 构建查询：获取所有诊断方法及其使用情况（指定节点标签）
            # 统一使用 Disease -> Test 的关系方向，与知识图谱定义一致
            if category_filter:
                cypher = """
                MATCH (d:Disease)-[:DIAGNOSED_BY]->(m:Test)
                WHERE m.category IS NOT NULL AND m.category CONTAINS $category
                WITH m, collect(DISTINCT d.name) AS diseases
                RETURN m.name AS test_name,
                       m.description AS test_description,
                       m.category AS category,
                       diseases AS used_by_diseases,
                       size(diseases) AS usage_count
                ORDER BY usage_count DESC
                LIMIT $limit
                """
                result = session.run(cypher, category=category_filter, limit=limit)
            else:
                cypher = """
                MATCH (d:Disease)-[:DIAGNOSED_BY]->(m:Test)
                WITH m, collect(DISTINCT d.name) AS diseases
                RETURN m.name AS test_name,
                       m.description AS test_description,
                       coalesce(m.category, '未分类') AS category,
                       diseases AS used_by_diseases,
                       size(diseases) AS usage_count
                ORDER BY usage_count DESC
                LIMIT $limit
                """
                result = session.run(cypher, limit=limit)
            
            methods = []
            for record in result:
                methods.append({
                    "test_name": record["test_name"],
                    "test_description": record["test_description"] or "暂无描述",
                    "category": record.get("category", "未分类"),
                    "used_by_diseases": record["used_by_diseases"][:5],  # 只显示前5个疾病
                    "usage_count": record["usage_count"]
                })
        
        driver.close()
        
        return {
            "methods_count": len(methods),
            "methods": methods,
            "note": "这些是知识图谱中已有的通用诊断方法，按使用频率排序"
        }
    
    except Exception as e:
        return {
            "error": str(e),
            "trace": traceback.format_exc(),
            "methods_count": 0,
            "methods": []
        }


@mcp.tool()
def get_diagnostic_tests_for_disease(disease_name: str) -> Dict[str, Any]:
    """
    根据疾病名称获取特异性诊断检查方法（支持模糊匹配）
    
    Args:
        disease_name: 疾病名称
        
    Returns:
        包含检查方法列表的字典，格式为：
        {
            "disease_name": str,
            "methods_count": int,
            "methods": [
                {
                    "test_name": str,
                    "test_description": str
                }
            ]
        }
        如果未找到方法，methods列表中会包含提示信息
    """
    try:
        driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASS))
        
        with driver.session() as session:
            # 查询特定疾病的诊断方法 - 使用模糊匹配（与参考代码一致）
            # 先尝试精确匹配（指定节点标签：Disease和Test）
            cypher_exact = """
            MATCH (d:Disease)-[:DIAGNOSED_BY]->(m:Test)
            WHERE d.name = $disease_name
            RETURN DISTINCT m.name AS test_name, 
                   m.description AS test_description
            """
            
            result = session.run(cypher_exact, disease_name=disease_name)
            methods = []
            
            for record in result:
                test_name = record.get("test_name")
                test_description = record.get("test_description")
                if test_name:  # 确保test_name不为空
                    methods.append({
                        "test_name": test_name,
                        "test_description": test_description or "暂无描述"
                    })
            
            # 如果精确匹配没有结果，尝试模糊匹配
            if not methods:
                cypher_fuzzy = """
                MATCH (d:Disease)-[:DIAGNOSED_BY]->(m:Test)
                WHERE d.name CONTAINS $disease_name OR $disease_name CONTAINS d.name
                RETURN DISTINCT m.name AS test_name, 
                       m.description AS test_description
                LIMIT 20
                """
                
                result = session.run(cypher_fuzzy, disease_name=disease_name)
                for record in result:
                    test_name = record.get("test_name")
                    test_description = record.get("test_description")
                    if test_name:  # 确保test_name不为空
                        methods.append({
                            "test_name": test_name,
                            "test_description": test_description or "暂无描述"
                        })
            
            print(f"📋 查询到 {len(methods)} 个检查方法")  # 添加调试
        
        driver.close()
        
        # 如果没有找到任何方法，返回提示信息（与参考代码一致）
        if not methods:
            return {
                "disease_name": disease_name,
                "methods_count": 2,  # 包含两个提示信息
                "methods": [
                    {
                        "test_name": "暂无诊断方法",
                        "test_description": f"知识图谱中未找到疾病 '{disease_name}' 的诊断方法"
                    },
                    {
                        "test_name": "建议",
                        "test_description": "请咨询专业医生获取诊断建议"
                    }
                ],
                "note": "未找到特异性诊断方法，建议使用get_common_diagnostic_methods工具获取通用检查"
            }
        
        return {
            "disease_name": disease_name,
            "methods_count": len(methods),
            "methods": methods
        }
        
    except Exception as e:
        print(f"获取检查方法错误: {e}")
        import traceback
        traceback.print_exc()
        # 返回错误提示（与参考代码一致）
        return {
            "error": str(e),
            "disease_name": disease_name,
            "methods_count": 2,
            "methods": [
                {
                    "test_name": "查询出错",
                    "test_description": f"无法连接到知识图谱: {str(e)}"
                },
                {
                    "test_name": "建议",
                    "test_description": "请检查Neo4j数据库连接"
                }
            ]
        }


# ----------------- 工具：向量检索医学知识 -----------------
@mcp.tool()
def retrieve_medical_knowledge_vector(query: str, top_k: int = 3) -> Dict[str, Any]:
    """
    从Redis向量数据库检索相关医学知识
    
    参数:
      - query: 查询文本（如"坏死性软组织感染的诊断标准"）
      - top_k: 返回结果数量（默认3）
    
    返回:
      - {
          "query": str,
          "results_count": int,
          "results": [
            {
              "content": str,
              "score": float,
              "metadata": dict
            }
          ]
        }
    """
    try:
        print(f"📚 开始向量检索医学知识")
        print(f"   查询: {query}")
        print(f"   top_k: {top_k}")
        
        # 检查Redis向量数据库是否可用
        if not RedisVectorDB:
            print(f"⚠️ Redis向量数据库模块不可用")
            return {
                "query": query,
                "results_count": 0,
                "results": [],
                "note": "Redis向量数据库不可用，请检查RedisVectorDB模块是否正确安装"
            }
        
        # 初始化向量数据库连接（使用全局Redis配置）
        vector_db = RedisVectorDB(
            host=redis_config['host'],
            port=redis_config['port'],
            password=redis_config.get('password')
        )
        
        # 检查索引是否存在
        index_name = "medical_docs"
        try:
            redis_client = vector_db.redis_client
            existing_indexes = redis_client.execute_command("FT._LIST")
            index_exists = False
            for idx in existing_indexes:
                if isinstance(idx, bytes):
                    if idx == index_name.encode():
                        index_exists = True
                        break
                elif isinstance(idx, str):
                    if idx == index_name:
                        index_exists = True
                        break
            
            if not index_exists:
                print(f"⚠️ 索引 '{index_name}' 不存在")
                return {
                    "query": query,
                    "results_count": 0,
                    "results": [],
                    "note": f"索引 '{index_name}' 不存在。请先构建知识图谱并完成向量化。"
                }
            
            print(f"✓ 索引 '{index_name}' 存在，开始检索")
        except Exception as check_error:
            print(f"⚠️ 无法检查索引状态: {check_error}")
        
        # 执行向量检索
        results = vector_db.search(index_name, query, top_k)
        
        print(f"✓ 检索完成，找到 {len(results)} 个结果")
        
        # 格式化结果
        formatted_results = []
        for i, result in enumerate(results):
            formatted_results.append({
                "content": result.get('content', ''),
                "score": result.get('score', 0.0),
                "metadata": result.get('metadata', {})
            })
            print(f"  结果 {i+1}: 相似度 {result.get('score', 0.0):.4f}, 内容长度 {len(result.get('content', ''))} 字符")
        
        return {
            "query": query,
            "results_count": len(formatted_results),
            "results": formatted_results
        }
        
    except Exception as e:
        print(f"✗ 向量检索出错: {e}")
        traceback.print_exc()
        return {
            "error": str(e),
            "trace": traceback.format_exc(),
            "query": query,
            "results_count": 0,
            "results": []
        }


# ----------------- 启动 MCP 服务 -----------------
if __name__ == "__main__":
    import uvicorn
    
    port = int(os.getenv("MCP_SERVER_PORT", "8002"))
    host = os.getenv("MCP_SERVER_HOST", "0.0.0.0")  # 默认绑定所有网卡，方便远程访问
    
    print("\n" + "=" * 70)
    print("启动医疗知识MCP服务")
    print("=" * 70)
    print(f"服务名称: medical-knowledge")
    print(f"监听地址: {host}:{port}")
    print(f"传输协议: SSE (Server-Sent Events)")
    print(f"MCP工具数: 4")
    print("  1. symptom_search_analyze - 症状搜索并分析")
    print("  2. get_common_diagnostic_methods - 获取通用诊断方法")
    print("  3. get_diagnostic_tests_for_disease - 根据疾病获取诊断方法")
    print("  4. retrieve_medical_knowledge_vector - 向量检索医学知识")
    print("=" * 70)
    print("\n✓ MCP服务器正在启动...\n")
    
    try:
        # 如果FastMCP有app属性
        if hasattr(mcp, 'app'):
            uvicorn.run(
                mcp.app, 
                host=host, 
                port=port,
                log_level="info"
            )
        else:
            mcp.run(transport='sse')
    except KeyboardInterrupt:
        print("\n\n✓ MCP服务器已停止")
    except Exception as e:
        print(f"\n✗ MCP服务器启动失败: {e}")
        import traceback
        traceback.print_exc()
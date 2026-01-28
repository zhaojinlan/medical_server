"""
MCP服务工具测试脚本
测试mcp_server.py中的所有工具功能
"""

import asyncio
import json
from langchain_mcp_adapters.client import MultiServerMCPClient


async def test_mcp_tools():
    """测试MCP服务的所有工具"""
    
    print("="*80)
    print("MCP服务工具测试")
    print("="*80)
    
    # 1. 初始化MCP客户端
    print("\n【步骤1】连接MCP服务器...")
    try:
        client = MultiServerMCPClient({
            "medical-knowledge": {
                "url": "http://localhost:8002/sse",  # 本地测试
                # "url": "http://zjl-mcp.vip.cpolar.cn/sse",  # 公网测试（如需要可取消注释）
                "headers": {},
                "transport": "sse"
            }
        })
        
        tools = await client.get_tools()
        print(f"✓ 成功连接！获取到 {len(tools)} 个工具")
        print(f"  工具列表: {[tool.name for tool in tools]}")
        
    except Exception as e:
        print(f"✗ 连接失败: {e}")
        print("\n请确保MCP服务器已启动:")
        print("  python mcp_server.py")
        return
    
    # 2. 测试工具1: symptom_search_analyze
    print("\n" + "="*80)
    print("【测试1】symptom_search_analyze - 症状搜索并分析")
    print("="*80)
    try:
        tool1 = next(t for t in tools if t.name == "symptom_search_analyze")
        result = await tool1.ainvoke({
            "query": "头痛、发热",
            "k": 3
        })
        print("✓ 测试成功")
        print(f"查询: 头痛、发热")
        print(f"返回结果:")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except StopIteration:
        print("✗ 工具不存在: symptom_search_analyze")
    except Exception as e:
        print(f"✗ 测试失败: {e}")
    
    # 3. 测试工具2: get_diagnostic_tests_for_disease
    print("\n" + "="*80)
    print("【测试2】get_diagnostic_tests_for_disease - 获取疾病诊断检查")
    print("="*80)
    try:
        tool2 = next(t for t in tools if t.name == "get_diagnostic_tests_for_disease")
        result = await tool2.ainvoke({
            "disease_name": "坏死性软组织感染"
        })
        print("✓ 测试成功")
        print(f"疾病: 坏死性软组织感染")
        print(f"返回结果:")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except StopIteration:
        print("✗ 工具不存在: get_diagnostic_tests_for_disease")
    except Exception as e:
        print(f"✗ 测试失败: {e}")
    
    # 4. 测试工具3: get_common_diagnostic_methods
    print("\n" + "="*80)
    print("【测试3】get_common_diagnostic_methods - 获取通用诊断方法")
    print("="*80)
    try:
        tool3 = next(t for t in tools if t.name == "get_common_diagnostic_methods")
        result = await tool3.ainvoke({
            "limit": 5,
            "category_filter": None
        })
        print("✓ 测试成功")
        print(f"限制数量: 5")
        print(f"返回结果:")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except StopIteration:
        print("✗ 工具不存在: get_common_diagnostic_methods")
    except Exception as e:
        print(f"✗ 测试失败: {e}")
    
    # 5. 测试工具4: retrieve_medical_knowledge_vector
    print("\n" + "="*80)
    print("【测试4】retrieve_medical_knowledge_vector - 向量检索医学知识")
    print("="*80)
    try:
        tool4 = next(t for t in tools if t.name == "retrieve_medical_knowledge_vector")
        result = await tool4.ainvoke({
            "query": "坏死性软组织感染的诊断标准",
            "top_k": 3
        })
        print("✓ 测试成功")
        print(f"查询: 坏死性软组织感染的诊断标准")
        print(f"返回结果:")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except StopIteration:
        print("✗ 工具不存在: retrieve_medical_knowledge_vector")
    except Exception as e:
        print(f"✗ 测试失败: {e}")
    
    # 6. 测试总结
    print("\n" + "="*80)
    print("测试完成！")
    print("="*80)


# 简化版测试（只测试连接和工具列表）
async def quick_test():
    """快速测试 - 只检查MCP服务是否正常"""
    print("\n【快速测试模式】")
    print("-"*80)
    
    try:
        client = MultiServerMCPClient({
            "medical-knowledge": {
                "url": "http://localhost:8002/sse",
                "headers": {},
                "transport": "sse"
            }
        })
        
        tools = await client.get_tools()
        
        print(f"✓ MCP服务正常")
        print(f"✓ 可用工具数量: {len(tools)}")
        print(f"✓ 工具列表:")
        for i, tool in enumerate(tools, 1):
            print(f"  {i}. {tool.name}")
            if hasattr(tool, 'description') and tool.description:
                # 只显示描述的第一行
                desc = tool.description.split('\n')[0]
                print(f"     {desc}")
        
        return True
        
    except Exception as e:
        print(f"✗ MCP服务异常: {e}")
        return False


# 主函数
async def main():
    """主测试函数"""
    import sys
    
    # 检查命令行参数
    if len(sys.argv) > 1 and sys.argv[1] == "--quick":
        # 快速测试模式
        await quick_test()
    else:
        # 完整测试模式
        await test_mcp_tools()


if __name__ == "__main__":
    print("""
╔═══════════════════════════════════════════════════════════════╗
║                     MCP服务工具测试                           ║
╚═══════════════════════════════════════════════════════════════╝

使用方法:
  python test_mcp_tools.py           # 完整测试所有工具
  python test_mcp_tools.py --quick   # 快速测试（仅检查连接）

前置条件:
  1. 确保MCP服务器已启动: python mcp_server.py
  2. 确保Neo4j数据库运行正常
  3. 确保Redis服务运行正常（用于向量检索）
""")
    
    asyncio.run(main())


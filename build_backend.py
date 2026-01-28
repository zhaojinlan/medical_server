"""
Python 后端打包脚本
使用 PyInstaller 将 Python 后端打包为可执行文件
"""

import os
import sys
import subprocess
import shutil
from pathlib import Path

# 项目根目录
PROJECT_ROOT = Path(__file__).parent.resolve()
BACKEND_DIR = PROJECT_ROOT / "backend"
DIST_DIR = PROJECT_ROOT / "backend_dist"

def check_pyinstaller():
    """检查 PyInstaller 是否安装"""
    try:
        import PyInstaller
        print("✓ PyInstaller 已安装")
        return True
    except ImportError:
        print("✗ PyInstaller 未安装")
        print("正在安装 PyInstaller...")
        print("注意：正确的包名是 'PyInstaller'（不是 'pyinstall'）")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])
        print("✓ PyInstaller 安装完成")
        return True

def create_spec_file():
    """创建 PyInstaller spec 文件"""
    spec_content = """# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

a = Analysis(
    ['mcp_server_service.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('Construct', 'Construct'),
        ('RAG', 'RAG'),
        ('MCP', 'MCP'),
        ('config.py', '.'),
        ('Knowledges', 'Knowledges'),
        ('.cache', '.cache'),  # 包含 docling 的 HuggingFace 模型缓存
    ],
    hiddenimports=[
        'uvicorn',
        'fastapi',
        'sse_starlette',
        'neo4j',
        'redis',
        'langchain',
        'langchain_openai',
        'langchain_community',
        'sentence_transformers',
        'transformers',
        'docling',
        'rapidocr_onnxruntime',
        'Construct.knowledge_workflow',
        'Construct.knowledge_data_manager',
        'Construct.knowledge_rag_vectorizer',
        'Construct.symptom_vectorizer',
        'RAG.tools.rag',
        'RAG.tools.KGQuery',
        'MCP.mcp_server',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
      'tensorboard',
        'torch.utils.tensorboard',
        'tensorflow',],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='mcp_server_service',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
"""
    
    spec_file = PROJECT_ROOT / "mcp_server_service.spec"
    with open(spec_file, 'w', encoding='utf-8') as f:
        f.write(spec_content)
    
    print(f"✓ 已创建 spec 文件: {spec_file}")
    return spec_file

def build_backend():
    """构建后端可执行文件"""
    print("=" * 70)
    print("开始打包 Python 后端服务")
    print("=" * 70)
    
    # 检查 PyInstaller
    if not check_pyinstaller():
        print("错误：无法安装 PyInstaller")
        return False
    
    # 创建 spec 文件
    spec_file = create_spec_file()
    
    # 清理旧的构建文件
    if (PROJECT_ROOT / "build").exists():
        shutil.rmtree(PROJECT_ROOT / "build")
    if (PROJECT_ROOT / "dist").exists():
        shutil.rmtree(PROJECT_ROOT / "dist")
    
    # 运行 PyInstaller
    print("\n正在运行 PyInstaller...")
    print("这可能需要几分钟时间，请耐心等待...")
    
    try:
        subprocess.check_call([
            sys.executable, "-m", "PyInstaller",
            "--clean",
            "--noconfirm",
            str(spec_file)
        ], cwd=PROJECT_ROOT)
        
        print("\n✓ PyInstaller 构建完成")
        
        # 移动可执行文件到 backend 目录
        dist_exe = PROJECT_ROOT / "dist" / "mcp_server_service.exe" if sys.platform == "win32" else PROJECT_ROOT / "dist" / "mcp_server_service"
        
        if not dist_exe.exists():
            # 尝试查找其他可能的名称
            dist_files = list((PROJECT_ROOT / "dist").glob("mcp_server_service*"))
            if dist_files:
                dist_exe = dist_files[0]
            else:
                print("错误：找不到生成的可执行文件")
                return False
        
        # 创建 backend 目录
        BACKEND_DIR.mkdir(exist_ok=True)
        
        # 复制可执行文件
        target_exe = BACKEND_DIR / dist_exe.name
        shutil.copy2(dist_exe, target_exe)
        print(f"✓ 可执行文件已复制到: {target_exe}")
        
        # 复制必要的目录和文件
        # 注意：RAG 目录不需要复制，因为 PyInstaller 已经将其打包进 exe
        # 运行时 exe 会从临时目录访问 RAG 目录
        for item in ['Construct', 'MCP', 'Knowledges']:
            src = PROJECT_ROOT / item
            if src.exists():
                dst = BACKEND_DIR / item
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.git'))
                print(f"✓ 已复制目录: {item}")
        
        # RAG 目录不需要复制（已在 exe 中），但需要保留 RAG/DB 目录用于运行时数据
        rag_db_src = PROJECT_ROOT / "RAG" / "DB"
        if rag_db_src.exists():
            rag_db_dst = BACKEND_DIR / "RAG" / "DB"
            rag_db_dst.parent.mkdir(parents=True, exist_ok=True)
            if rag_db_dst.exists():
                shutil.rmtree(rag_db_dst)
            shutil.copytree(rag_db_src, rag_db_dst, ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.git'))
            print(f"✓ 已复制目录: RAG/DB (运行时数据目录)")
        
        # .cache 目录不需要复制（已在 exe 中），但 HuggingFace 会在运行时自动使用临时目录中的缓存
        # 如果需要持久化缓存，可以复制到 backend，但会增加打包大小
        # 注意：PyInstaller 打包后，.cache 会在临时目录中，HuggingFace 会自动检测
        
        # 复制配置文件
        config_file = PROJECT_ROOT / "config.py"
        if config_file.exists():
            shutil.copy2(config_file, BACKEND_DIR / "config.py")
            print(f"✓ 已复制配置文件: config.py")
        
        # 创建必要的目录
        for dir_name in ['temp_uploads', 'patient_data']:
            (BACKEND_DIR / dir_name).mkdir(exist_ok=True)
        
        print("\n" + "=" * 70)
        print("后端打包完成！")
        print(f"可执行文件位置: {target_exe}")
        print("=" * 70)
        
        return True
        
    except subprocess.CalledProcessError as e:
        print(f"\n✗ 构建失败: {e}")
        return False
    except Exception as e:
        print(f"\n✗ 构建过程中出错: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    success = build_backend()
    sys.exit(0 if success else 1)


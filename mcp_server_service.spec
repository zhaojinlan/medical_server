# -*- mode: python ; coding: utf-8 -*-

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

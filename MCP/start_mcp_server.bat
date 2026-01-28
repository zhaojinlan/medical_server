@echo off
chcp 65001 >nul
echo ===============================================================
echo 启动医疗知识MCP服务器
echo ===============================================================
echo.

REM 检查Python是否安装
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到Python，请先安装Python 3.8+
    pause
    exit /b 1
)

echo [信息] Python版本:
python --version
echo.

REM 切换到MCP目录
cd /d "%~dp0"
echo [信息] 工作目录: %cd%
echo.

REM 检查配置
echo [信息] 检查配置文件...
if not exist "..\config.py" (
    echo [警告] 未找到全局配置文件 config.py
)

REM 启动MCP服务器
echo [信息] 启动MCP服务器...
echo ===============================================================
python mcp_server.py

pause


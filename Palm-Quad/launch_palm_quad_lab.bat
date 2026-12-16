@echo off
setlocal EnableExtensions
chcp 65001 >nul 2>&1

set "ROOT_DIR=%~dp0"
cd /d "%ROOT_DIR%" || (
    echo [ERROR] Failed to switch to project directory: "%ROOT_DIR%" 1>&2
    endlocal & exit /b 2
)

set "PYTHONPATH="
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PYTHON_EXE=%ROOT_DIR%.venv\Scripts\python.exe"
set "ENTRY_SCRIPT=%ROOT_DIR%simulation\lab\main.py"

if not exist "%PYTHON_EXE%" (
    echo [错误] 未找到项目虚拟环境 Python: "%PYTHON_EXE%" 1>&2
    endlocal & exit /b 1
)

if not exist "%ENTRY_SCRIPT%" (
    echo [错误] 未找到实验室入口脚本: "%ENTRY_SCRIPT%" 1>&2
    endlocal & exit /b 1
)

echo 正在启动 Palm Quad Lab（交互式单轴控制系统仿真实验室）...
"%PYTHON_EXE%" "%ENTRY_SCRIPT%" %*
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo [错误] Palm Quad Lab 异常退出，错误码：%EXIT_CODE% 1>&2
)
endlocal & exit /b %EXIT_CODE%

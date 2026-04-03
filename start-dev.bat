@echo off
chcp 65001 >nul 2>&1
cd /d "%~dp0"

echo.
echo  cheap-paper-banana 开发模式启动
echo  ================================
echo.

:: 检查虚拟环境
if not exist ".venv\Scripts\streamlit.exe" (
    echo  [!!] 未找到虚拟环境，请先运行：
    echo       python -m venv .venv
    echo       .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

:: 清理占用端口
for %%P in (8000 8501) do (
    for /f "tokens=5" %%A in ('netstat -ano 2^>nul ^| findstr ":%%P " ^| findstr "LISTENING"') do (
        echo  [..] 释放端口 %%P (PID %%A)
        taskkill /F /PID %%A >nul 2>&1
    )
)

:: 启动 Streamlit（新窗口后台运行）
echo  [..] 启动 Streamlit :8501
start "Streamlit" cmd /k ".venv\Scripts\streamlit run demo.py --server.port 8501 --server.address 127.0.0.1 --server.headless true"

:: 等待 Streamlit 就绪
ping -n 4 127.0.0.1 >nul

:: 打开浏览器
start http://localhost:8000

:: 启动 FastAPI（当前窗口，Ctrl+C 停止）
echo  [..] 启动 FastAPI :8000 （关闭此窗口停止所有服务）
echo.
.venv\Scripts\uvicorn server:app --host 0.0.0.0 --port 8000 --reload

pause

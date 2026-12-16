@echo off
chcp 65001 >nul
setlocal
set "PYW="
for /f "delims=" %%i in ('where pythonw.exe 2^>nul') do if not defined PYW set "PYW=%%i"
if not defined PYW (
    echo [!] 没有找到 pythonw.exe，请安装 Python 3 并加入 PATH。
    pause
    exit /b 1
)
start "" "%PYW%" "%~dp0snapask_web.py"

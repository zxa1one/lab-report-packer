@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 app.py
    goto :eof
)
where python >nul 2>nul
if %errorlevel%==0 (
    python app.py
    goto :eof
)
echo 未检测到 Python 3，请先从官网安装 Python 3 或使用已打包的 .exe 可执行文件。
pause

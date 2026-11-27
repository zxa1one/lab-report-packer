@echo off
chcp 65001 >nul
cd /d "%~dp0\.."

echo ^>^>^> 创建打包虚拟环境...
python -m venv .venv_build
call .venv_build\Scripts\activate.bat

echo ^>^>^> 安装可选增强依赖与 PyInstaller...
python -m pip install --upgrade pip
pip install pypdf pywebview pyinstaller

echo ^>^>^> 正在打包 Windows 独立可执行文件 (.exe)...
pyinstaller --noconfirm --clean --onefile --windowed --name "LabReportPacker-Windows" --add-data "web;web" --collect-all webview --collect-all clr_loader --collect-all pythonnet app.py

echo ^>^>^> 打包完成！输出位置：dist\LabReportPacker-Windows.exe
pause

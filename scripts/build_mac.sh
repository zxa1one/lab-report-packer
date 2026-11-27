#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo ">>> 创建打包虚拟环境..."
python3 -m venv .venv_build
source .venv_build/bin/activate

echo ">>> 安装可选增强依赖与 PyInstaller..."
pip install --upgrade pip
pip install pypdf pywebview pyinstaller

echo ">>> 正在打包 macOS 独立桌面应用 (.app)..."
pyinstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name "实验报告排序打包助手" \
  --add-data "web:web" \
  --collect-all webview \
  app.py

ditto -c -k --sequesterRsrc --keepParent "dist/实验报告排序打包助手.app" "dist/LabReportPacker-macOS.zip"
echo ">>> 打包完成！输出位置：dist/实验报告排序打包助手.app 与 dist/LabReportPacker-macOS.zip"

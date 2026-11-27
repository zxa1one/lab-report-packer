#!/bin/bash
cd "$(dirname "$0")"
if command -v python3 >/dev/null 2>&1; then
  python3 app.py
else
  echo "未检测到 python3，请先安装 Python 3。"
  read -p "按回车键退出..."
fi

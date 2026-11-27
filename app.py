#!/usr/bin/env python3
"""实验报告排序打包助手 - 跨平台本地桌面启动入口（Windows / macOS）."""

import argparse
import atexit
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from report_packer import __app_name__, __version__
from report_packer.server import create_server


def _safe_print(msg: str) -> None:
    """在 Windows --windowed 打包无控制台模式下安全打印."""
    if sys.stdout is not None:
        try:
            print(msg)
        except Exception:
            pass


def _try_open_app_window(url: str) -> bool:
    """若本机安装了 Edge / Chrome，尝试以简洁无地址栏的桌面应用窗口模式打开."""
    candidates = []
    if sys.platform == "darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        ]
    elif sys.platform == "win32":
        prog_files = [
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        for base in prog_files:
            if not base:
                continue
            candidates.extend(
                [
                    str(Path(base) / "Microsoft/Edge/Application/msedge.exe"),
                    str(Path(base) / "Google/Chrome/Application/chrome.exe"),
                ]
            )

    for exe in candidates:
        if exe and Path(exe).is_file():
            try:
                subprocess.Popen(
                    [exe, f"--app={url}", "--window-size=1280,820"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except Exception:
                continue
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description=f"{__app_name__} v{__version__}")
    parser.add_argument("--port", type=int, default=0, help="指定本地端口（默认自动分配空闲端口）")
    parser.add_argument("--no-open", action="store_true", help="仅启动本地服务，不自动打开窗口")
    parser.add_argument("--browser", action="store_true", help="强制使用浏览器打开而非 pywebview 原生窗口")
    args = parser.parse_args()

    server = create_server(host="127.0.0.1", port=args.port)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}"

    def _cleanup() -> None:
        try:
            server.app_session.cleanup()  # type: ignore[attr-defined]
        except Exception:
            pass

    atexit.register(_cleanup)

    # 优先使用 pywebview 打开独立原生桌面窗口（打包为 .exe / .app 时最佳体验）
    if not args.no_open and not args.browser:
        try:
            import webview  # type: ignore

            server_thread = threading.Thread(target=server.serve_forever, daemon=True)
            server_thread.start()

            window = webview.create_window(
                title=__app_name__,
                url=url,
                width=1280,
                height=820,
                min_size=(960, 640),
            )

            def _close_native_window() -> None:
                time.sleep(0.15)
                try:
                    window.destroy()
                except Exception:
                    pass

            server.on_shutdown = _close_native_window  # type: ignore[attr-defined]

            try:
                webview.start()
            finally:
                server.shutdown()
                server.server_close()
                _cleanup()
            return
        except Exception:
            # 若当前系统缺少 WebView 运行时，平滑回退到浏览器独立窗口模式，确保绝不闪退
            pass

    _safe_print("==================================================")
    _safe_print(f"  {__app_name__} v{__version__}")
    _safe_print(f"  本地离线访问地址: {url}")
    _safe_print("  按 Ctrl+C 或点击界面右上角「退出程序」即可关闭")
    _safe_print("==================================================")

    if not args.no_open:
        def _open_later() -> None:
            time.sleep(0.35)
            if not _try_open_app_window(url):
                webbrowser.open(url)

        threading.Thread(target=_open_later, daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _safe_print("\n正在退出程序...")
    finally:
        server.server_close()
        _cleanup()


if __name__ == "__main__":
    main()

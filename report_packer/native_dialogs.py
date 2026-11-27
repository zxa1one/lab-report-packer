"""跨平台原生文件/文件夹选择对话框与打开所在目录工具（Windows / macOS / Linux）."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple


def _escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def pick_directory(title: str = "选择文件夹", initial_dir: str = "") -> Optional[str]:
    """弹出系统原生文件夹选择框，用户取消时返回 None."""
    if sys.platform == "darwin" and shutil.which("osascript"):
        prompt = _escape_applescript(title)
        script = f'POSIX path of (choose folder with prompt "{prompt}")'
        if initial_dir and Path(initial_dir).is_dir():
            init_esc = _escape_applescript(initial_dir)
            script = (
                f'POSIX path of (choose folder with prompt "{prompt}" '
                f'default location (POSIX file "{init_esc}"))'
            )
        try:
            proc = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip().rstrip("/") or "/"
            return None
        except Exception:
            pass

    if sys.platform == "win32":
        # 使用 PowerShell WinForms 对话框（Windows 自带，无额外依赖）
        safe_title = title.replace("'", "''")
        init_clause = ""
        if initial_dir and Path(initial_dir).is_dir():
            safe_init = initial_dir.replace("'", "''")
            init_clause = f"$d.SelectedPath = '{safe_init}'; "
        ps_cmd = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
            f"$d.Description = '{safe_title}'; "
            "$d.UseDescriptionForTitle = $true; "
            f"{init_clause}"
            "$top = New-Object System.Windows.Forms.Form; $top.TopMost = $true; "
            "if ($d.ShowDialog($top) -eq 'OK') { Write-Output $d.SelectedPath }"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                check=False,
            )
            out = proc.stdout.strip()
            if proc.returncode == 0 and out:
                return out
            return None
        except Exception:
            pass

    # 兜底：Tkinter 对话框
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(title=title, initialdir=initial_dir or None)
        root.destroy()
        return selected or None
    except Exception:
        return None


def pick_file(
    title: str = "选择文件",
    extensions: Optional[List[str]] = None,
    initial_dir: str = "",
) -> Optional[str]:
    """弹出系统原生文件选择框，用户取消时返回 None."""
    exts = [e.lstrip(".").lower() for e in (extensions or []) if e]

    if sys.platform == "darwin" and shutil.which("osascript"):
        prompt = _escape_applescript(title)
        type_clause = ""
        if exts:
            ext_list = ", ".join(f'"{e}"' for e in exts)
            type_clause = f" of type {{{ext_list}}}"
        loc_clause = ""
        if initial_dir and Path(initial_dir).is_dir():
            init_esc = _escape_applescript(initial_dir)
            loc_clause = f' default location (POSIX file "{init_esc}")'
        script = f'POSIX path of (choose file with prompt "{prompt}"{type_clause}{loc_clause})'
        try:
            proc = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
            return None
        except Exception:
            pass

    if sys.platform == "win32":
        safe_title = title.replace("'", "''")
        filter_str = "支持的文件|" + ";".join(f"*.{e}" for e in exts) + "|所有文件|*.*" if exts else "所有文件|*.*"
        init_clause = ""
        if initial_dir and Path(initial_dir).is_dir():
            safe_init = initial_dir.replace("'", "''")
            init_clause = f"$d.InitialDirectory = '{safe_init}'; "
        ps_cmd = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.OpenFileDialog; "
            f"$d.Title = '{safe_title}'; "
            f"$d.Filter = '{filter_str}'; "
            f"{init_clause}"
            "$top = New-Object System.Windows.Forms.Form; $top.TopMost = $true; "
            "if ($d.ShowDialog($top) -eq 'OK') { Write-Output $d.FileName }"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                check=False,
            )
            out = proc.stdout.strip()
            if proc.returncode == 0 and out:
                return out
            return None
        except Exception:
            pass

    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        filetypes = (
            [("支持的文件", " ".join(f"*.{e}" for e in exts)), ("所有文件", "*.*")]
            if exts
            else [("所有文件", "*.*")]
        )
        selected = filedialog.askopenfilename(
            title=title, initialdir=initial_dir or None, filetypes=filetypes
        )
        root.destroy()
        return selected or None
    except Exception:
        return None


def reveal_in_file_manager(path: str) -> Tuple[bool, str]:
    """在系统文件管理器（Finder / 资源管理器）中高亮显示文件或打开目录."""
    p = Path(path)
    if not p.exists():
        return False, "路径不存在"
    try:
        if sys.platform == "darwin":
            if p.is_file():
                subprocess.Popen(["open", "-R", str(p)])
            else:
                subprocess.Popen(["open", str(p)])
            return True, ""
        if sys.platform == "win32":
            if p.is_file():
                subprocess.Popen(["explorer", "/select,", str(p)])
            else:
                os.startfile(str(p))  # type: ignore[attr-defined]
            return True, ""
        target = p.parent if p.is_file() else p
        subprocess.Popen(["xdg-open", str(target)])
        return True, ""
    except Exception as exc:
        return False, str(exc)

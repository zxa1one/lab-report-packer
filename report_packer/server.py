"""本地离线 HTTP 服务与会话状态控制器（零第三方依赖）."""

import json
import mimetypes
import os
import shutil
import sys
import tempfile
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import __app_name__, __version__
from .config import load_config, save_config
from .doc_parser import is_supported_report
from .extractor import ReportItem, reconcile_items, scan_reports
from .native_dialogs import pick_directory, pick_file, reveal_in_file_manager
from .packager import (
    apply_preview_names,
    build_zip_basename,
    create_report_zip,
    sanitize_filename,
)
from .roster import StudentRecord, parse_roster_file, parse_roster_text


def get_web_dir() -> Path:
    """定位前端静态资源目录（兼容源码运行与 PyInstaller 单文件打包）."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "web"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent / "web"


def _detect_capabilities() -> Dict[str, Any]:
    pdf_lib = "builtin"
    for mod_name in ("pypdf", "PyPDF2", "fitz"):
        try:
            __import__(mod_name)
            pdf_lib = mod_name
            break
        except Exception:
            pass
    return {
        "platform": sys.platform,
        "python_version": sys.version.split()[0],
        "pdf_engine": pdf_lib,
        "app_name": __app_name__,
        "version": __version__,
    }


def _is_accessible_dir(p: Path) -> bool:
    try:
        return p.is_dir()
    except OSError:
        return False


def _default_output_dir(reports_dir: str = "") -> Path:
    if reports_dir:
        rp = Path(reports_dir)
        if _is_accessible_dir(rp):
            return rp.parent
    desktop = Path.home() / "Desktop"
    if _is_accessible_dir(desktop):
        return desktop
    home = Path.home()
    if _is_accessible_dir(home):
        return home
    return Path.cwd()


class AppSession:
    """保存当前应用会话的名单、报告列表、配置与临时上传目录."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.config: Dict[str, Any] = load_config()
        self.roster: List[StudentRecord] = []
        self.roster_source: str = ""
        self.reports_dir: str = ""
        self.upload_temp_dir: Optional[Path] = None
        self.items: List[ReportItem] = []
        self.summary: Dict[str, Any] = reconcile_items([], [])
        self.custom_zip_name: str = ""
        self.last_zip_path: str = ""
        self.last_summary_text: str = ""
        self.recursive_scan: bool = True

        # 自动恢复上次使用过的班级名单（省去每周重复导入）
        last_roster = self.config.get("last_roster_path", "")
        if last_roster and Path(last_roster).is_file():
            try:
                self.roster = parse_roster_file(Path(last_roster))
                self.roster_source = Path(last_roster).name
            except Exception:
                pass

        self.summary = reconcile_items(self.items, self.roster)

    def cleanup(self) -> None:
        with self.lock:
            if self.upload_temp_dir and self.upload_temp_dir.exists():
                shutil.rmtree(self.upload_temp_dir, ignore_errors=True)
                self.upload_temp_dir = None

    def _effective_output_dir(self) -> Path:
        configured = (self.config.get("last_output_dir") or "").strip()
        if configured and _is_accessible_dir(Path(configured)):
            return Path(configured)
        return _default_output_dir(self.reports_dir)

    def _effective_zip_name(self) -> str:
        if self.custom_zip_name.strip():
            name = self.custom_zip_name.strip()
            return name if name.lower().endswith(".zip") else f"{name}.zip"
        base = build_zip_basename(
            class_name=self.config.get("class_name", ""),
            experiment_name=self.config.get("experiment_name", ""),
            zip_template=self.config.get("zip_template", "{班级}_{实验名}"),
        )
        return f"{base}.zip"

    def refresh_derived(self) -> None:
        """刷新核对状态、排序与目标文件名预览."""
        self.summary = reconcile_items(self.items, self.roster)
        self.items = apply_preview_names(
            self.items,
            name_template=self.config.get("name_template", "{学号}_{姓名}_{实验名}"),
            class_name=self.config.get("class_name", ""),
            experiment_name=self.config.get("experiment_name", ""),
            sort_mode=self.config.get("sort_mode", "id_asc"),
            roster=self.roster,
        )

    def to_state_dict(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "config": self.config,
                "roster": [s.to_dict() for s in self.roster],
                "roster_source": self.roster_source,
                "reports_dir": self.reports_dir,
                "using_uploads": self.upload_temp_dir is not None and not self.reports_dir,
                "output_dir": str(self._effective_output_dir()),
                "zip_filename": self._effective_zip_name(),
                "recursive_scan": self.recursive_scan,
                "items": [x.to_dict() for x in self.items],
                "summary": self.summary,
                "last_zip_path": self.last_zip_path,
                "capabilities": _detect_capabilities(),
            }

    def update_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            if "zip_filename" in payload:
                self.custom_zip_name = str(payload.get("zip_filename") or "").strip()
            if "recursive_scan" in payload:
                self.recursive_scan = bool(payload["recursive_scan"])

            # 若班级名或实验名发生变化，清空手动覆盖的 zip 名以自动联动更新
            if (
                "class_name" in payload
                and payload["class_name"] != self.config.get("class_name")
            ) or (
                "experiment_name" in payload
                and payload["experiment_name"] != self.config.get("experiment_name")
            ):
                if "zip_filename" not in payload:
                    self.custom_zip_name = ""

            self.config = save_config(payload)
            self.refresh_derived()
            return self.to_state_dict()

    def _collect_dir_files(self, folder: Path) -> List[Path]:
        if self.recursive_scan:
            candidates = [p for p in folder.rglob("*") if p.is_file() and is_supported_report(p)]
        else:
            candidates = [p for p in folder.iterdir() if p.is_file() and is_supported_report(p)]
        return sorted(candidates, key=lambda p: p.name.lower())

    def scan_local_directory(self, folder_path: str) -> Dict[str, Any]:
        folder = Path(folder_path)
        if not folder.is_dir():
            raise ValueError(f"文件夹不存在：{folder_path}")

        with self.lock:
            # 切回本地文件夹模式时清理临时上传目录
            if self.upload_temp_dir and self.upload_temp_dir.exists():
                shutil.rmtree(self.upload_temp_dir, ignore_errors=True)
                self.upload_temp_dir = None

            self.reports_dir = str(folder)
            self.config = save_config({"last_reports_dir": str(folder)})
            files = self._collect_dir_files(folder)
            self.items = scan_reports(
                files,
                roster=self.roster,
                class_name=self.config.get("class_name", ""),
                experiment_name=self.config.get("experiment_name", ""),
                id_regex=self.config.get("id_regex", ""),
                parse_doc_content=bool(self.config.get("parse_doc_content", True)),
            )
            self.refresh_derived()
            return self.to_state_dict()

    def prepare_upload_batch(self, reset: bool = True) -> Path:
        with self.lock:
            if reset or self.upload_temp_dir is None or not self.upload_temp_dir.exists():
                if self.upload_temp_dir and self.upload_temp_dir.exists():
                    shutil.rmtree(self.upload_temp_dir, ignore_errors=True)
                self.upload_temp_dir = Path(tempfile.mkdtemp(prefix="lab_reports_"))
                self.reports_dir = ""
            return self.upload_temp_dir

    def save_uploaded_report(self, filename: str, data: bytes, reset: bool = False) -> str:
        target_dir = self.prepare_upload_batch(reset=reset)
        base_name = Path(filename).name
        safe_name = sanitize_filename(Path(base_name).stem, fallback="report") + Path(base_name).suffix
        dest = target_dir / safe_name
        # 若同批上传有重名文件，自动加序号避免覆盖
        counter = 2
        while dest.exists():
            dest = target_dir / f"{Path(safe_name).stem}({counter}){Path(safe_name).suffix}"
            counter += 1
        dest.write_bytes(data)
        return str(dest)

    def rescan_current_files(self) -> Dict[str, Any]:
        with self.lock:
            if self.reports_dir and Path(self.reports_dir).is_dir():
                files = self._collect_dir_files(Path(self.reports_dir))
            elif self.upload_temp_dir and self.upload_temp_dir.is_dir():
                files = self._collect_dir_files(self.upload_temp_dir)
            else:
                files = [Path(x.file_path) for x in self.items if Path(x.file_path).is_file()]

            self.items = scan_reports(
                files,
                roster=self.roster,
                class_name=self.config.get("class_name", ""),
                experiment_name=self.config.get("experiment_name", ""),
                id_regex=self.config.get("id_regex", ""),
                parse_doc_content=bool(self.config.get("parse_doc_content", True)),
            )
            self.refresh_derived()
            return self.to_state_dict()

    def load_roster_from_path(self, path_str: str) -> Dict[str, Any]:
        p = Path(path_str)
        records = parse_roster_file(p)
        if not records:
            raise ValueError("未能从该名单文件中解析出任何学生记录，请检查文件是否包含学号和姓名列。")
        with self.lock:
            self.roster = records
            self.roster_source = p.name
            self.config = save_config({"last_roster_path": str(p)})
            if self.items:
                return self.rescan_current_files()
            self.refresh_derived()
            return self.to_state_dict()

    def load_roster_from_bytes(self, filename: str, data: bytes) -> Dict[str, Any]:
        ext = Path(filename).suffix.lower() or ".txt"
        tmp_dir = Path(tempfile.mkdtemp(prefix="lab_roster_"))
        tmp_file = tmp_dir / f"roster{ext}"
        try:
            tmp_file.write_bytes(data)
            records = parse_roster_file(tmp_file)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        if not records:
            raise ValueError("未能从该名单文件中解析出任何学生记录，请检查是否包含学号和姓名。")
        with self.lock:
            self.roster = records
            self.roster_source = Path(filename).name
            if self.items:
                return self.rescan_current_files()
            self.refresh_derived()
            return self.to_state_dict()

    def load_roster_from_text(self, text: str) -> Dict[str, Any]:
        records = parse_roster_text(text)
        if not records:
            raise ValueError("未能从粘贴内容中识别出学号与姓名，请确认每行包含「学号 姓名」。")
        with self.lock:
            self.roster = records
            self.roster_source = f"手动粘贴（{len(records)}人）"
            if self.items:
                return self.rescan_current_files()
            self.refresh_derived()
            return self.to_state_dict()

    def clear_roster(self) -> Dict[str, Any]:
        with self.lock:
            self.roster = []
            self.roster_source = ""
            self.config = save_config({"last_roster_path": ""})
            self.refresh_derived()
            return self.to_state_dict()

    def update_item(self, item_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            roster_map = {s.student_id.lower(): s for s in self.roster if s.student_id}
            target: Optional[ReportItem] = None
            for item in self.items:
                if item.id == item_id:
                    target = item
                    break
            if target is None:
                raise KeyError("未找到对应的报告记录")

            if "student_id" in updates:
                new_id = str(updates["student_id"] or "").strip()
                target.student_id = new_id
                target.manual_edited = True
                target.source = "手动修改"
                # 如果手动填入的学号命中班级名单，自动同步为名单中的正式姓名（除非本次同时显式传入了姓名）
                if new_id.lower() in roster_map and "student_name" not in updates:
                    rec = roster_map[new_id.lower()]
                    target.student_id = rec.student_id
                    if rec.name:
                        target.student_name = rec.name

            if "student_name" in updates:
                target.student_name = str(updates["student_name"] or "").strip()
                target.manual_edited = True
                target.source = "手动修改"

            if "included" in updates:
                target.included = bool(updates["included"])

            self.refresh_derived()
            return self.to_state_dict()

    def clear_reports(self) -> Dict[str, Any]:
        with self.lock:
            self.cleanup()
            self.reports_dir = ""
            self.items = []
            self.refresh_derived()
            return self.to_state_dict()

    def pack_zip(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            if payload:
                self.update_config(payload)
            output_dir = self._effective_output_dir()
            zip_name = self._effective_zip_name()
            zip_path, packed_count, summary_text = create_report_zip(
                items=self.items,
                output_dir=output_dir,
                zip_filename=zip_name,
                wrap_in_folder=bool(self.config.get("wrap_in_folder", True)),
                include_summary_in_zip=bool(self.config.get("include_summary_in_zip", False)),
                class_name=self.config.get("class_name", ""),
                experiment_name=self.config.get("experiment_name", ""),
                summary=self.summary,
            )
            self.last_zip_path = str(zip_path)
            self.last_summary_text = summary_text
            return {
                "ok": True,
                "zip_path": str(zip_path),
                "zip_name": zip_path.name,
                "packed_count": packed_count,
                "summary_text": summary_text,
                "download_url": f"/api/download-zip?t={int(zip_path.stat().st_mtime)}",
                "state": self.to_state_dict(),
            }


def create_server(host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """创建本地离线 HTTP 服务器实例."""
    session = AppSession()
    web_dir = get_web_dir()

    class RequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # 保持控制台输出清爽
            return

        def _send_json(self, data: Any, status: int = 200) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_error_json(self, message: str, status: int = 400) -> None:
            self._send_json({"ok": False, "error": message}, status=status)

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return b""
            return self.rfile.read(length)

        def _read_json(self) -> Dict[str, Any]:
            raw = self._read_body()
            if not raw:
                return {}
            return json.loads(raw.decode("utf-8"))

        def _serve_static(self, rel_path: str) -> None:
            clean = rel_path.lstrip("/") or "index.html"
            if ".." in clean:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            file_path = (web_dir / clean).resolve()
            if not str(file_path).startswith(str(web_dir.resolve())) or not file_path.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            mime, _ = mimetypes.guess_type(str(file_path))
            if file_path.suffix == ".js":
                mime = "application/javascript; charset=utf-8"
            elif file_path.suffix == ".css":
                mime = "text/css; charset=utf-8"
            elif file_path.suffix == ".html":
                mime = "text/html; charset=utf-8"
            data = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/state":
                self._send_json({"ok": True, "state": session.to_state_dict()})
                return

            if path == "/api/download-zip":
                zip_p = Path(session.last_zip_path) if session.last_zip_path else None
                if not zip_p or not zip_p.is_file():
                    self._send_error_json("尚未生成压缩包", status=404)
                    return
                data = zip_p.read_bytes()
                encoded_name = quote(zip_p.name)
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/zip")
                self.send_header(
                    "Content-Disposition",
                    f"attachment; filename=\"reports.zip\"; filename*=UTF-8''{encoded_name}",
                )
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            self._serve_static(path)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            try:
                if path == "/api/config":
                    payload = self._read_json()
                    state = session.update_config(payload)
                    self._send_json({"ok": True, "state": state})
                    return

                if path == "/api/pick-reports-dir":
                    initial = session.reports_dir or session.config.get("last_reports_dir", "")
                    picked = pick_directory("选择存放实验报告的文件夹", initial_dir=initial)
                    if not picked:
                        self._send_json({"ok": True, "cancelled": True, "state": session.to_state_dict()})
                        return
                    state = session.scan_local_directory(picked)
                    self._send_json({"ok": True, "cancelled": False, "state": state})
                    return

                if path == "/api/scan-dir":
                    payload = self._read_json()
                    folder = str(payload.get("path") or "").strip()
                    state = session.scan_local_directory(folder)
                    self._send_json({"ok": True, "state": state})
                    return

                if path == "/api/upload-report":
                    filename = unquote((qs.get("filename") or ["report.docx"])[0])
                    reset = (qs.get("reset") or ["0"])[0] == "1"
                    data = self._read_body()
                    if not data:
                        self._send_error_json("上传文件内容为空")
                        return
                    saved_path = session.save_uploaded_report(filename, data, reset=reset)
                    self._send_json({"ok": True, "saved_path": saved_path})
                    return

                if path == "/api/rescan":
                    state = session.rescan_current_files()
                    self._send_json({"ok": True, "state": state})
                    return

                if path == "/api/clear-reports":
                    state = session.clear_reports()
                    self._send_json({"ok": True, "state": state})
                    return

                if path == "/api/pick-roster":
                    initial = ""
                    last_r = session.config.get("last_roster_path", "")
                    if last_r and Path(last_r).parent.is_dir():
                        initial = str(Path(last_r).parent)
                    picked = pick_file(
                        "选择班级名单文件（Excel / CSV / TXT）",
                        extensions=["xlsx", "csv", "tsv", "txt"],
                        initial_dir=initial,
                    )
                    if not picked:
                        self._send_json({"ok": True, "cancelled": True, "state": session.to_state_dict()})
                        return
                    state = session.load_roster_from_path(picked)
                    self._send_json({"ok": True, "cancelled": False, "state": state})
                    return

                if path == "/api/upload-roster":
                    filename = unquote((qs.get("filename") or ["roster.xlsx"])[0])
                    data = self._read_body()
                    if not data:
                        self._send_error_json("名单文件内容为空")
                        return
                    state = session.load_roster_from_bytes(filename, data)
                    self._send_json({"ok": True, "state": state})
                    return

                if path == "/api/roster-text":
                    payload = self._read_json()
                    text = str(payload.get("text") or "")
                    state = session.load_roster_from_text(text)
                    self._send_json({"ok": True, "state": state})
                    return

                if path == "/api/clear-roster":
                    state = session.clear_roster()
                    self._send_json({"ok": True, "state": state})
                    return

                if path == "/api/update-item":
                    payload = self._read_json()
                    item_id = str(payload.get("id") or "")
                    state = session.update_item(item_id, payload)
                    self._send_json({"ok": True, "state": state})
                    return

                if path == "/api/pick-output-dir":
                    initial = str(session._effective_output_dir())
                    picked = pick_directory("选择压缩包保存位置", initial_dir=initial)
                    if not picked:
                        self._send_json({"ok": True, "cancelled": True, "state": session.to_state_dict()})
                        return
                    state = session.update_config({"last_output_dir": picked})
                    self._send_json({"ok": True, "cancelled": False, "state": state})
                    return

                if path == "/api/pack":
                    payload = self._read_json()
                    result = session.pack_zip(payload)
                    self._send_json(result)
                    return

                if path == "/api/reveal":
                    payload = self._read_json()
                    target = str(payload.get("path") or session.last_zip_path or "")
                    ok, err = reveal_in_file_manager(target)
                    if not ok:
                        self._send_error_json(err or "无法打开所在文件夹")
                        return
                    self._send_json({"ok": True})
                    return

                if path == "/api/shutdown":
                    self._send_json({"ok": True})
                    cb = getattr(self.server, "on_shutdown", None)
                    if callable(cb):
                        threading.Thread(target=cb, daemon=True).start()
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return

                self._send_error_json(f"未知接口：{path}", status=404)
            except Exception as exc:
                self._send_error_json(str(exc), status=400)

    server = ThreadingHTTPServer((host, port), RequestHandler)
    server.app_session = session  # type: ignore[attr-defined]
    return server

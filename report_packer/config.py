"""本地配置持久化管理（跨平台 Windows / macOS）."""

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

DEFAULT_CONFIG: Dict[str, Any] = {
    "class_name": "",
    "experiment_name": "",
    "name_template": "{学号}_{姓名}_{实验名}",
    "zip_template": "{班级}_{实验名}",
    "wrap_in_folder": True,
    "sort_mode": "id_asc",  # id_asc | id_desc | roster
    "parse_doc_content": True,
    "id_regex": r"(?<![0-9A-Za-z])([A-Za-z]{0,2}\d{6,15})(?![0-9A-Za-z])",
    "last_reports_dir": "",
    "last_output_dir": "",
    "last_roster_path": "",
    "include_summary_in_zip": False,
    "theme": "auto",  # auto | light | dark
}


def get_config_dir() -> Path:
    """获取跨平台用户配置目录（支持环境变量覆盖与只读目录兜底）."""
    override = os.environ.get("LAB_REPORT_PACKER_CONFIG_DIR", "").strip()
    if override:
        cfg_dir = Path(override)
        cfg_dir.mkdir(parents=True, exist_ok=True)
        return cfg_dir

    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home())
        cfg_dir = Path(base) / "LabReportPacker"
    elif sys.platform == "darwin":
        cfg_dir = Path.home() / "Library" / "Application Support" / "LabReportPacker"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        cfg_dir = Path(base) / "LabReportPacker"
    try:
        cfg_dir.mkdir(parents=True, exist_ok=True)
        return cfg_dir
    except Exception:
        fallback = Path(__file__).resolve().parent.parent / ".local_config"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def get_config_path() -> Path:
    return get_config_dir() / "settings.json"


def load_config() -> Dict[str, Any]:
    """加载本地配置，缺失字段用默认值补全."""
    cfg = dict(DEFAULT_CONFIG)
    path = get_config_path()
    if path.exists():
        try:
            with path.open("r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    return cfg


def save_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    """合并保存本地配置."""
    cfg = load_config()
    for key, value in updates.items():
        if key in DEFAULT_CONFIG:
            cfg[key] = value
    try:
        path = get_config_path()
        with path.open("w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return cfg

"""实验报告排序、统一规整重命名与 ZIP 打包模块."""

import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .extractor import ReportItem
from .roster import StudentRecord

ILLEGAL_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_filename(name: str, fallback: str = "未命名") -> str:
    """清理 Windows 与 macOS 不允许的文件名字符."""
    cleaned = ILLEGAL_FILENAME_CHARS.sub("_", name or "").strip()
    cleaned = cleaned.strip(". ")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned or fallback


def natural_sort_key(text: str) -> List[Tuple[int, object]]:
    """自然排序键：支持纯数字学号与字母+数字混合学号按数值升序排列."""
    parts = re.split(r"(\d+)", (text or "").strip().lower())
    key: List[Tuple[int, object]] = []
    for p in parts:
        if not p:
            continue
        if p.isdigit():
            key.append((0, int(p)))
        else:
            key.append((1, p))
    return key


def sort_report_items(
    items: Sequence[ReportItem],
    sort_mode: str = "id_asc",
    roster: Optional[Sequence[StudentRecord]] = None,
) -> List[ReportItem]:
    """按指定模式对实验报告列表排序（未识别学号的文件始终排在末尾）."""
    roster_order: Dict[str, int] = {}
    if roster:
        for idx, s in enumerate(roster):
            roster_order[s.student_id.lower()] = idx

    def key_id_asc(item: ReportItem):
        has_id = bool(item.student_id.strip())
        # 未勾选的重复旧版紧跟同学生后面
        return (
            0 if has_id else 1,
            natural_sort_key(item.student_id),
            0 if item.included else 1,
            item.original_name.lower(),
        )

    def key_roster(item: ReportItem):
        sid = item.student_id.strip().lower()
        has_id = bool(sid)
        in_r = sid in roster_order
        return (
            0 if in_r else (1 if has_id else 2),
            roster_order.get(sid, 10**9),
            natural_sort_key(item.student_id),
            0 if item.included else 1,
            item.original_name.lower(),
        )

    if sort_mode == "roster" and roster_order:
        return sorted(items, key=key_roster)

    if sort_mode == "id_desc":
        with_id = [x for x in items if x.student_id.strip()]
        without_id = [x for x in items if not x.student_id.strip()]
        with_id.sort(
            key=lambda x: (natural_sort_key(x.student_id), 1 if x.included else 0, x.original_name.lower()),
            reverse=True,
        )
        without_id.sort(key=lambda x: x.original_name.lower())
        return with_id + without_id

    return sorted(items, key=key_id_asc)


def _render_template(template: str, values: Dict[str, str]) -> str:
    """渲染重命名模板并智能清除因空字段产生的多余分隔符."""
    # 先记录模板是否包含任意变量
    result = template or "{学号}_{姓名}_{实验名}"

    # 把占位符替换为标记，以便识别空字段相邻分隔符
    # 支持常见分隔符 _ - 空格
    tokens = re.split(r"(\{[^}]+\})", result)
    rendered_parts: List[str] = []
    for tok in tokens:
        if tok.startswith("{") and tok.endswith("}"):
            key = tok[1:-1].strip()
            val = sanitize_filename(values.get(key, ""), fallback="")
            rendered_parts.append(val)
        else:
            rendered_parts.append(tok)

    # 合并并清理首尾或连续重复的分隔符（当某个字段为空时）
    # 逐段清理：如果一个占位符结果为空，移除它紧邻的一侧分隔符
    out = "".join(rendered_parts)
    out = re.sub(r"_{2,}", "_", out)
    out = re.sub(r"-{2,}", "-", out)
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"^[\s_\-]+|[\s_\-]+$", "", out)
    return sanitize_filename(out, fallback="")


def apply_preview_names(
    items: Sequence[ReportItem],
    name_template: str = "{学号}_{姓名}_{实验名}",
    class_name: str = "",
    experiment_name: str = "",
    sort_mode: str = "id_asc",
    roster: Optional[Sequence[StudentRecord]] = None,
) -> List[ReportItem]:
    """排序并为每个实验报告计算规整后的目标文件名（preview_name）."""
    sorted_items = sort_report_items(items, sort_mode=sort_mode, roster=roster)
    included_count = sum(1 for x in sorted_items if x.included)
    pad_width = max(2, len(str(max(included_count, 1))))

    used_names: Dict[str, int] = {}
    seq = 0

    for item in sorted_items:
        if not item.included:
            item.preview_name = "（已跳过，不打包）"
            continue

        seq += 1
        orig_stem = Path(item.original_name).stem
        ext = item.extension or Path(item.original_name).suffix

        if not item.student_id.strip() and not item.student_name.strip():
            # 完全未识别时保留原文件名（避免变成空名）
            base = sanitize_filename(orig_stem, fallback=f"未识别_{seq:0{pad_width}d}")
        else:
            values = {
                "序号": f"{seq:0{pad_width}d}",
                "学号": item.student_id.strip(),
                "姓名": item.student_name.strip(),
                "班级": class_name.strip(),
                "实验名": experiment_name.strip(),
                "原文件名": orig_stem,
            }
            base = _render_template(name_template, values)
            if not base:
                base = sanitize_filename(orig_stem, fallback=f"报告_{seq:0{pad_width}d}")

        # 避免同名覆盖（例如同一学生刻意勾选了两份报告）
        candidate = f"{base}{ext}"
        lower_cand = candidate.lower()
        if lower_cand in used_names:
            used_names[lower_cand] += 1
            candidate = f"{base}_{used_names[lower_cand]}{ext}"
        else:
            used_names[lower_cand] = 1

        item.preview_name = candidate

    return sorted_items


def build_zip_basename(
    class_name: str = "",
    experiment_name: str = "",
    zip_template: str = "{班级}_{实验名}",
) -> str:
    """根据班级名和实验名生成压缩包名称（不含 .zip 后缀）."""
    values = {
        "班级": class_name.strip(),
        "实验名": experiment_name.strip(),
        "日期": datetime.now().strftime("%Y%m%d"),
    }
    base = _render_template(zip_template, values)
    if not base:
        base = f"实验报告汇总_{datetime.now().strftime('%Y%m%d')}"
    return sanitize_filename(base, fallback="实验报告汇总")


def _build_summary_text(
    class_name: str,
    experiment_name: str,
    packed_items: Sequence[ReportItem],
    summary: Dict[str, object],
) -> str:
    """生成清晰的中文提交核对清单文本."""
    lines = [
        f"实验报告提交核对清单",
        f"========================================",
        f"班级：{class_name or '未填写'}",
        f"实验名称：{experiment_name or '未填写'}",
        f"打包时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"本次打包文件数：{len(packed_items)}",
    ]

    if summary.get("has_roster"):
        lines.append(
            f"班级名单核对：应交 {summary['roster_total']} 人 | 已交 {summary['submitted_count']} 人 | 未交 {summary['missing_count']} 人"
        )
        missing = summary.get("missing_students") or []
        if missing:
            lines.append("")
            lines.append("【未提交同学名单】")
            for idx, stu in enumerate(missing, 1):
                lines.append(f"  {idx:02d}. {stu['student_id']}  {stu['name']}")
        else:
            lines.append("【未提交同学名单】全员已提交！")

        extras = summary.get("extra_files") or []
        if extras:
            lines.append("")
            lines.append("【名单外提交文件】")
            for ex in extras:
                lines.append(f"  - {ex['student_id']} {ex['student_name']} ({ex['original_name']})")

    dup_groups = summary.get("duplicate_groups") or []
    if dup_groups:
        lines.append("")
        lines.append("【重复提交记录】")
        for g in dup_groups:
            lines.append(
                f"  - {g['student_id']} {g['student_name']}：共 {g['total_count']} 份（已打包 {g['included_count']} 份） -> {', '.join(g['files'])}"
            )

    lines.append("")
    lines.append("【已打包文件明细（按最终顺序）】")
    for idx, item in enumerate(packed_items, 1):
        lines.append(
            f"  {idx:02d}. {item.preview_name}   <-- 原文件：{item.original_name}"
        )

    return "\n".join(lines) + "\n"


def create_report_zip(
    items: Sequence[ReportItem],
    output_dir: Path,
    zip_filename: str,
    wrap_in_folder: bool = True,
    include_summary_in_zip: bool = False,
    class_name: str = "",
    experiment_name: str = "",
    summary: Optional[Dict[str, object]] = None,
) -> Tuple[Path, int, str]:
    """将已排序并重命名的实验报告写入 ZIP 压缩包。

    返回:
        (zip_path, packed_count, summary_text)
    """
    packed_items = [x for x in items if x.included]
    if not packed_items:
        raise ValueError("没有勾选任何要打包的文件")

    output_dir.mkdir(parents=True, exist_ok=True)
    clean_zip_name = sanitize_filename(
        zip_filename[:-4] if zip_filename.lower().endswith(".zip") else zip_filename,
        fallback="实验报告汇总",
    )
    zip_path = output_dir / f"{clean_zip_name}.zip"

    # 若同名文件已存在，避免误覆写或按需覆写？直接覆盖或自动重命名？
    # 考虑到班委经常修改后重新打包同一份实验，覆盖最新同名压缩包更符合直觉（避免桌面堆满 (1)(2)(3)）
    folder_prefix = f"{clean_zip_name}/" if wrap_in_folder else ""

    summary_text = _build_summary_text(
        class_name=class_name,
        experiment_name=experiment_name,
        packed_items=packed_items,
        summary=summary or {},
    )

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in packed_items:
            src = Path(item.file_path)
            if not src.is_file():
                raise FileNotFoundError(f"找不到源文件：{src}")
            arcname = f"{folder_prefix}{item.preview_name}"
            zf.write(src, arcname=arcname)

        if include_summary_in_zip:
            zf.writestr(f"{folder_prefix}提交统计与核对清单.txt", summary_text.encode("utf-8"))

    return zip_path, len(packed_items), summary_text

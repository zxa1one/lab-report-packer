"""学号与姓名智能提取、班级名单核对及重复提交检测模块."""

import os
import re
import uuid
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .doc_parser import extract_document_text, is_supported_report
from .roster import StudentRecord

DEFAULT_ID_REGEX = r"(?<![0-9A-Za-z])([A-Za-z]{0,2}\d{6,15})(?![0-9A-Za-z])"

# 从文件名猜姓名时需要剔除的常见非姓名词
FILENAME_NOISE_WORDS = [
    "实验报告", "课程设计", "综合实验", "上机实验", "实验作业", "平时作业", "大作业",
    "研究报告", "实训报告", "实习报告", "调研报告", "实验指导", "实验结果",
    "最终版", "修改版", "正式版", "提交版", "定稿版", "完整版", "修订版", "终版", "定稿", "新版", "旧版",
    "新建文档", "未命名", "未知", "新建", "副本", "测试", "提交", "汇总",
    "实验", "报告", "作业", "论文", "文档", "模板", "附件", "答案", "代码", "程序",
    "计算机", "软件工程", "人工智能", "数据科学", "网络工程", "信息安全", "物联网",
    "电子信息", "通信工程", "自动化", "机械", "电气", "计科", "软工", "信安", "网工", "大数据",
    "学院", "专业", "本科", "班级", "年级", "姓名", "学号", "课程",
]

# 文档正文中可能紧跟在“姓名”后但并非真实姓名的误匹配词
NAME_STOPWORDS = {
    "学号", "班级", "专业", "学院", "年级", "日期", "时间", "成绩", "分数", "指导",
    "教师", "老师", "实验", "报告", "课程", "名称", "地点", "同组", "成员", "签名",
    "目的", "要求", "内容", "原理", "步骤", "结果", "总结", "分析", "序号",
}

FINAL_VERSION_HINTS = ("终版", "最终", "定稿", "修改", "新", "final", "v2", "v3", "修正")


@dataclass
class ReportItem:
    id: str
    file_path: str
    original_name: str
    extension: str
    size_bytes: int
    mtime: float
    mtime_str: str
    student_id: str
    student_name: str
    source: str
    doc_engine: str = ""
    included: bool = True
    manual_edited: bool = False
    is_duplicate: bool = False
    duplicate_note: str = ""
    in_roster: Optional[bool] = None
    status: str = "ok"  # ok | missing_id | missing_name | duplicate | not_in_roster
    preview_name: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _format_mtime(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ""


def _is_likely_date(token: str) -> bool:
    """判断 8 位纯数字是否高度疑似日期（如 20261127）."""
    if not re.fullmatch(r"20\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])", token):
        return False
    # 如果年份 >= 2025 且月日合法，极可能是提交日期而非学号（除非在名单中）
    year = int(token[:4])
    return 2024 <= year <= 2035


def _is_likely_phone(token: str) -> bool:
    return bool(re.fullmatch(r"1[3-9]\d{9}", token))


def _compile_id_regex(pattern: str) -> re.Pattern:
    try:
        return re.compile(pattern or DEFAULT_ID_REGEX)
    except re.error:
        return re.compile(DEFAULT_ID_REGEX)


def _find_roster_id_in_text(text: str, roster_ids_desc: Sequence[str], id_map_lower: Dict[str, StudentRecord]) -> Optional[StudentRecord]:
    """在文本中查找名单里的精确学号（按长度降序，带边界校验）."""
    if not text or not roster_ids_desc:
        return None
    low_text = text.lower()
    for rid in roster_ids_desc:
        rid_low = rid.lower()
        start = 0
        while True:
            idx = low_text.find(rid_low, start)
            if idx == -1:
                break
            before_ok = idx == 0 or not low_text[idx - 1].isalnum()
            end = idx + len(rid_low)
            after_ok = end == len(low_text) or not low_text[end].isalnum()
            if before_ok and after_ok:
                return id_map_lower[rid_low]
            start = idx + 1
    return None


def _find_roster_name_in_text(
    text: str,
    roster_names_desc: Sequence[str],
    name_map: Dict[str, List[StudentRecord]],
) -> Optional[StudentRecord]:
    """在文本中查找名单里唯一对应的学生姓名（按长度降序，避免短名误伤长名）."""
    if not text or not roster_names_desc:
        return None
    for name in roster_names_desc:
        if len(name) < 2:
            continue
        if name in text:
            records = name_map.get(name, [])
            if len(records) == 1:
                return records[0]
    return None


def _extract_id_candidates(text: str, id_pattern: re.Pattern) -> List[str]:
    """使用正则从文本中提取候选学号，并按可信度排序."""
    raw_matches = []
    for m in id_pattern.finditer(text):
        val = m.group(1) if m.lastindex else m.group(0)
        val = val.strip()
        if val and val not in raw_matches:
            raw_matches.append(val)

    if len(raw_matches) <= 1:
        return raw_matches

    def score(tok: str) -> Tuple[int, int]:
        penalty = 0
        if _is_likely_phone(tok):
            penalty += 20
        if _is_likely_date(tok):
            penalty += 15
        # 典型高校学号多为 8~13 位
        length_bonus = 0 if 7 <= len(tok) <= 13 else 5
        return (penalty + length_bonus, -len(tok))

    return sorted(raw_matches, key=score)


def _guess_name_from_filename(
    stem: str,
    student_id: str,
    class_name: str = "",
    experiment_name: str = "",
) -> str:
    """在无名单或名单外时，尽力从文件名猜出中文姓名."""
    cleaned = stem
    if student_id:
        cleaned = re.sub(re.escape(student_id), " ", cleaned, flags=re.I)
    if class_name:
        cleaned = cleaned.replace(class_name, " ")
        # 同时去掉不带“班”字的版本
        if class_name.endswith("班") and len(class_name) > 1:
            cleaned = cleaned.replace(class_name[:-1], " ")
    if experiment_name:
        cleaned = cleaned.replace(experiment_name, " ")

    # 去掉“第X次”之类描述
    cleaned = re.sub(r"第[一二三四五六七八九十\d]+[次章讲节周部分]", " ", cleaned)
    for kw in sorted(FILENAME_NOISE_WORDS, key=len, reverse=True):
        cleaned = cleaned.replace(kw, " ")

    # 去掉数字、英文字母与常见分隔符，保留中文片段
    tokens = re.findall(r"[\u4e00-\u9fff]{2,5}(?:[·•][\u4e00-\u9fff]{1,6})?", cleaned)
    candidates = [t for t in tokens if t not in NAME_STOPWORDS and not t.endswith("班")]
    if not candidates:
        return ""
    # 优先选 2~3 字最像人名的词
    candidates.sort(key=lambda t: (0 if 2 <= len(t) <= 3 else 1, len(t)))
    return candidates[0]


def _extract_from_doc_text(
    text: str,
    id_pattern: re.Pattern,
    roster_ids_desc: Sequence[str],
    id_map_lower: Dict[str, StudentRecord],
    roster_names_desc: Sequence[str],
    name_map: Dict[str, List[StudentRecord]],
) -> Tuple[str, str, str]:
    """从文档正文中提取 (student_id, student_name, detail_source)."""
    if not text.strip():
        return "", "", ""

    found_id = ""
    found_name = ""
    detail = ""

    # 1. 优先匹配带明确标签的学号，如 "学号：20230101"、"学 号\t20230101" 或跨行表格
    id_label_patterns = [
        r"学\s*号\s*[:：|\t ]{0,6}([A-Za-z]{0,3}\d{4,16})",
        r"(?:Student\s*ID|SID|SNO)\s*[:：|\t ]{0,6}([A-Za-z]{0,3}\d{4,16})",
        r"学\s*号\s*\n\s*([A-Za-z]{0,3}\d{4,16})",
    ]
    for pat in id_label_patterns:
        m = re.search(pat, text, flags=re.I)
        if m:
            cand = m.group(1).strip()
            if not _is_likely_phone(cand):
                found_id = cand
                detail = "文档正文提取"
                break

    # 2. 如果带名单，在正文前部直接精确查找名单学号（解决封面格式不规则）
    if not found_id and roster_ids_desc:
        rec = _find_roster_id_in_text(text[:3000], roster_ids_desc, id_map_lower)
        if rec:
            found_id = rec.student_id
            found_name = rec.name
            detail = "正文匹配名单"

    # 3. 带明确标签的姓名提取
    if not found_name:
        name_label_patterns = [
            r"姓\s*名\s*[:：|\t ]{0,6}([\u4e00-\u9fff]{2,5}(?:[·•][\u4e00-\u9fff]{1,6})?)",
            r"(?:报告人|作\s*者|学生姓名)\s*[:：|\t ]{0,6}([\u4e00-\u9fff]{2,5}(?:[·•][\u4e00-\u9fff]{1,6})?)",
            r"姓\s*名\s*\n\s*([\u4e00-\u9fff]{2,5}(?:[·•][\u4e00-\u9fff]{1,6})?)",
        ]
        for pat in name_label_patterns:
            m = re.search(pat, text)
            if m:
                cand_name = m.group(1).strip()
                if cand_name not in NAME_STOPWORDS:
                    found_name = cand_name
                    break

    # 4. 如果正文中提取到了学号且在名单中，用名单规范化姓名
    if found_id and found_id.lower() in id_map_lower:
        rec = id_map_lower[found_id.lower()]
        found_id = rec.student_id
        found_name = rec.name
        detail = "正文匹配名单"

    # 5. 如果仍未找到学号，尝试用正文中的姓名去反查名单
    if not found_id and roster_names_desc:
        if found_name and found_name in name_map and len(name_map[found_name]) == 1:
            rec = name_map[found_name][0]
            found_id = rec.student_id
            found_name = rec.name
            detail = "正文姓名反查名单"
        else:
            rec = _find_roster_name_in_text(text[:1500], roster_names_desc, name_map)
            if rec:
                found_id = rec.student_id
                found_name = rec.name
                detail = "正文姓名反查名单"

    # 6. 兜底：无名单且无标签时，在正文前 1200 字中用正则搜学号（跳过明显日期与手机号）
    if not found_id:
        cands = _extract_id_candidates(text[:1200], id_pattern)
        filtered = [c for c in cands if not _is_likely_date(c) and not _is_likely_phone(c)]
        if filtered:
            found_id = filtered[0]
            detail = "文档正文提取"

    return found_id, found_name, detail


def scan_reports(
    file_paths: Sequence[Path],
    roster: Sequence[StudentRecord],
    class_name: str = "",
    experiment_name: str = "",
    id_regex: str = DEFAULT_ID_REGEX,
    parse_doc_content: bool = True,
) -> List[ReportItem]:
    """扫描一批实验报告文件，自动提取学号、姓名并执行去重推荐与名单核对."""
    id_pattern = _compile_id_regex(id_regex)

    id_map_lower: Dict[str, StudentRecord] = {
        s.student_id.lower(): s for s in roster if s.student_id
    }
    roster_ids_desc = sorted(
        [s.student_id for s in roster if s.student_id], key=len, reverse=True
    )

    name_map: Dict[str, List[StudentRecord]] = {}
    for s in roster:
        if s.name:
            name_map.setdefault(s.name, []).append(s)
    roster_names_desc = sorted(name_map.keys(), key=len, reverse=True)

    items: List[ReportItem] = []

    for p in file_paths:
        if not p.is_file() or not is_supported_report(p):
            continue

        stat = p.stat()
        stem = p.stem
        ext = p.suffix.lower()

        student_id = ""
        student_name = ""
        source = ""
        doc_engine = ""

        # Step 1: 文件名精确匹配名单学号
        rec = _find_roster_id_in_text(stem, roster_ids_desc, id_map_lower)
        if rec:
            student_id = rec.student_id
            student_name = rec.name
            source = "文件名匹配名单"

        # Step 2: 文件名正则提取学号
        if not student_id:
            cands = _extract_id_candidates(stem, id_pattern)
            if cands:
                student_id = cands[0]
                if student_id.lower() in id_map_lower:
                    rec = id_map_lower[student_id.lower()]
                    student_id = rec.student_id
                    student_name = rec.name
                    source = "文件名+名单补全"
                else:
                    source = "文件名识别"

        # Step 3: 文件名漏写学号 -> 尝试用文件名中的姓名反查名单
        if not student_id and roster_names_desc:
            rec = _find_roster_name_in_text(stem, roster_names_desc, name_map)
            if rec:
                student_id = rec.student_id
                student_name = rec.name
                source = "文件名姓名反查"

        # Step 4: 若尚未拿到姓名，先尝试从文件名猜姓名（不覆盖名单姓名）
        if not student_name:
            guessed = _guess_name_from_filename(
                stem, student_id=student_id, class_name=class_name, experiment_name=experiment_name
            )
            if guessed:
                student_name = guessed

        # Step 5: 文件名缺学号或缺姓名时，读取 Word/PDF 文档正文补全
        if parse_doc_content and (not student_id or not student_name):
            doc_text, doc_engine = extract_document_text(p)
            if doc_text.strip():
                doc_id, doc_name, doc_src = _extract_from_doc_text(
                    doc_text,
                    id_pattern=id_pattern,
                    roster_ids_desc=roster_ids_desc,
                    id_map_lower=id_map_lower,
                    roster_names_desc=roster_names_desc,
                    name_map=name_map,
                )
                if not student_id and doc_id:
                    student_id = doc_id
                    if doc_name:
                        student_name = doc_name
                    source = doc_src or "文档正文提取"
                elif student_id and not student_name and doc_name:
                    student_name = doc_name
                    source = f"{source}+正文补全姓名" if source else "文档正文提取"

        if not student_id and not source:
            source = "未识别（请手动补填）"

        items.append(
            ReportItem(
                id=uuid.uuid4().hex[:10],
                file_path=str(p),
                original_name=p.name,
                extension=ext,
                size_bytes=stat.st_size,
                mtime=stat.st_mtime,
                mtime_str=_format_mtime(stat.st_mtime),
                student_id=student_id.strip(),
                student_name=student_name.strip(),
                source=source,
                doc_engine=doc_engine,
                included=True,
                manual_edited=False,
            )
        )

    # 首次扫描时，自动处理重复提交：默认保留最像最终版/最新的那份，旧版取消勾选供核对
    _auto_resolve_duplicates(items)
    reconcile_items(items, roster)
    return items


def _duplicate_priority(item: ReportItem) -> Tuple[int, float, int]:
    """重复提交优先级：文件名含终版/修改版优先 > 修改时间更新优先 > 文件更大优先."""
    low = item.original_name.lower()
    hint_score = 1 if any(h in low for h in FINAL_VERSION_HINTS) else 0
    return (hint_score, item.mtime, item.size_bytes)


def _auto_resolve_duplicates(items: List[ReportItem]) -> None:
    """对同学号重复提交的文件，默认勾选最新/终版，其余自动取消勾选并标注."""
    groups: Dict[str, List[ReportItem]] = {}
    for item in items:
        if item.student_id:
            groups.setdefault(item.student_id.lower(), []).append(item)

    for group in groups.values():
        if len(group) <= 1:
            continue
        ranked = sorted(group, key=_duplicate_priority, reverse=True)
        ranked[0].included = True
        ranked[0].duplicate_note = f"重复提交共{len(group)}份（已自动保留此较新/终版）"
        for older in ranked[1:]:
            older.included = False
            older.duplicate_note = f"重复提交共{len(group)}份（默认跳过旧版，可手动勾选）"


def reconcile_items(
    items: List[ReportItem], roster: Sequence[StudentRecord]
) -> Dict[str, object]:
    """根据当前文件列表与班级名单，刷新每个文件的状态并返回完整核对统计."""
    roster_map: Dict[str, StudentRecord] = {
        s.student_id.lower(): s for s in roster if s.student_id
    }
    has_roster = len(roster_map) > 0

    # 按学号分组（区分全部文件和已勾选文件）
    all_by_id: Dict[str, List[ReportItem]] = {}
    inc_by_id: Dict[str, List[ReportItem]] = {}
    for item in items:
        key = item.student_id.strip().lower()
        if key:
            all_by_id.setdefault(key, []).append(item)
            if item.included:
                inc_by_id.setdefault(key, []).append(item)

    for item in items:
        key = item.student_id.strip().lower()
        item.is_duplicate = bool(key and len(all_by_id.get(key, [])) > 1)
        if not item.is_duplicate:
            item.duplicate_note = ""
        elif not item.duplicate_note:
            total_c = len(all_by_id[key])
            inc_c = len(inc_by_id.get(key, []))
            item.duplicate_note = f"同学生共提交{total_c}份（当前已选{inc_c}份）"

        if has_roster:
            item.in_roster = bool(key and key in roster_map)
        else:
            item.in_roster = None

        if not key:
            item.status = "missing_id"
        elif item.is_duplicate and len(inc_by_id.get(key, [])) > 1:
            item.status = "duplicate"
        elif has_roster and not item.in_roster:
            item.status = "not_in_roster"
        elif not item.student_name.strip():
            item.status = "missing_name"
        else:
            item.status = "ok"

    # 统计未交名单、已交人数、重复提交组、名单外文件、未识别文件
    submitted_students: List[Dict[str, object]] = []
    missing_students: List[Dict[str, object]] = []
    for stu in roster:
        key = stu.student_id.lower()
        if key in inc_by_id:
            submitted_students.append(stu.to_dict())
        else:
            missing_students.append(stu.to_dict())

    duplicate_groups = []
    for key, group in all_by_id.items():
        if len(group) > 1:
            rep = group[0]
            duplicate_groups.append(
                {
                    "student_id": rep.student_id,
                    "student_name": rep.student_name or (roster_map[key].name if key in roster_map else ""),
                    "total_count": len(group),
                    "included_count": sum(1 for x in group if x.included),
                    "files": [x.original_name for x in group],
                }
            )
    duplicate_groups.sort(key=lambda g: g["student_id"])

    extra_files = [
        {"id": x.id, "original_name": x.original_name, "student_id": x.student_id, "student_name": x.student_name}
        for x in items
        if x.included and has_roster and x.student_id and not x.in_roster
    ]
    unrecognized_files = [
        {"id": x.id, "original_name": x.original_name}
        for x in items
        if not x.student_id.strip()
    ]

    return {
        "total_files": len(items),
        "included_files": sum(1 for x in items if x.included),
        "recognized_files": sum(1 for x in items if x.student_id.strip()),
        "unrecognized_count": len(unrecognized_files),
        "unrecognized_files": unrecognized_files,
        "missing_name_count": sum(1 for x in items if x.student_id.strip() and not x.student_name.strip()),
        "duplicate_group_count": len(duplicate_groups),
        "duplicate_groups": duplicate_groups,
        "has_roster": has_roster,
        "roster_total": len(roster),
        "submitted_count": len(submitted_students),
        "missing_count": len(missing_students),
        "missing_students": missing_students,
        "extra_count": len(extra_files),
        "extra_files": extra_files,
    }

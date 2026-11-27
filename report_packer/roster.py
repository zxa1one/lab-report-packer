"""班级名单解析模块（支持 .xlsx / .csv / .tsv / .txt 以及直接粘贴文本）.

零第三方依赖：纯 Python 标准库原生解析 Excel (.xlsx) 与多编码 CSV/TXT。
"""

import csv
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple


@dataclass
class StudentRecord:
    student_id: str
    name: str
    order: int = 0
    extra: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _normalize_id_cell(val: str) -> str:
    """规范化学号单元格（去除 Excel 科学计数/小数点 .0 后缀和空白）."""
    s = str(val or "").strip()
    if not s:
        return ""
    # 处理类似 "20230101.0"
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".", 1)[0]
    # 处理科学计数法如 "2.0230101E+07"
    if re.fullmatch(r"\d+(?:\.\d+)?[Ee][+\-]?\d+", s):
        try:
            s = str(int(round(float(s))))
        except Exception:
            pass
    return s.strip()


def _normalize_name_cell(val: str) -> str:
    s = str(val or "").strip()
    # 去除姓名内部多余空格（如 "张 三" -> "张三"，保留英文名空格）
    if re.fullmatch(r"[\u4e00-\u9fff·•\s]+", s):
        s = re.sub(r"\s+", "", s)
    return s


def _col_letters_to_index(col_ref: str) -> int:
    """将 Excel 列字母 (A, B, ..., AA) 转换为 0 起始列索引."""
    letters = re.match(r"([A-Za-z]+)", col_ref)
    if not letters:
        return 0
    idx = 0
    for ch in letters.group(1).upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[1] if "}" in tag else tag


def _read_xlsx_rows(path: Path) -> List[List[str]]:
    """纯 Python 读取 Excel .xlsx 第一张工作表的所有行."""
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        # 1. 读取 sharedStrings
        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root:
                if _local_tag(si.tag) != "si":
                    continue
                parts = [elem.text or "" for elem in si.iter() if _local_tag(elem.tag) == "t"]
                shared_strings.append("".join(parts))

        # 2. 找到第一个工作表
        sheet_path = "xl/worksheets/sheet1.xml"
        if sheet_path not in names:
            candidates = sorted(
                n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)
            )
            if not candidates:
                raise ValueError("Excel 文件中未找到工作表")
            sheet_path = candidates[0]

        root = ET.fromstring(zf.read(sheet_path))
        rows: List[List[str]] = []

        for row_elem in root.iter():
            if _local_tag(row_elem.tag) != "row":
                continue
            row_map: Dict[int, str] = {}
            max_col = -1
            auto_col = 0
            for c_elem in row_elem:
                if _local_tag(c_elem.tag) != "c":
                    continue
                ref = c_elem.attrib.get("r", "")
                col_idx = _col_letters_to_index(ref) if ref else auto_col
                auto_col = col_idx + 1
                c_type = c_elem.attrib.get("t", "")
                val = ""
                if c_type == "inlineStr":
                    parts = [
                        e.text or "" for e in c_elem.iter() if _local_tag(e.tag) == "t"
                    ]
                    val = "".join(parts)
                else:
                    v_elem = None
                    for child in c_elem:
                        if _local_tag(child.tag) == "v":
                            v_elem = child
                            break
                    if v_elem is not None and v_elem.text is not None:
                        raw_v = v_elem.text
                        if c_type == "s":
                            try:
                                val = shared_strings[int(raw_v)]
                            except Exception:
                                val = raw_v
                        else:
                            val = raw_v
                row_map[col_idx] = val.strip()
                if col_idx > max_col:
                    max_col = col_idx
            if max_col >= 0:
                row_list = [row_map.get(i, "") for i in range(max_col + 1)]
                if any(cell.strip() for cell in row_list):
                    rows.append(row_list)
        return rows


def _decode_bytes(raw: bytes) -> str:
    """自动检测 UTF-8 / UTF-8-BOM / GB18030 / GBK 编码."""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _read_delimited_text(text: str) -> List[List[str]]:
    """将 CSV / TSV / 空格分隔文本解析为二维行列表."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []

    sample = "\n".join(lines[:10])
    # 如果包含制表符或逗号，用 csv.reader 解析
    if "\t" in sample:
        return [
            [c.strip() for c in row]
            for row in csv.reader(io.StringIO(text), delimiter="\t")
            if any(c.strip() for c in row)
        ]
    if "," in sample or "，" in sample:
        normalized = text.replace("，", ",")
        return [
            [c.strip() for c in row]
            for row in csv.reader(io.StringIO(normalized), delimiter=",")
            if any(c.strip() for c in row)
        ]

    # 否则按空白/竖线/斜杠拆分
    rows: List[List[str]] = []
    for ln in lines:
        # 去掉行首序号如 "1. " 或 "01、"
        cleaned = re.sub(r"^\s*\d{1,3}\s*[.、)\）]\s*", "", ln)
        parts = [p.strip() for p in re.split(r"[\s|｜/]+", cleaned) if p.strip()]
        if parts:
            rows.append(parts)
    return rows


def _looks_like_student_id(val: str) -> bool:
    s = _normalize_id_cell(val)
    return bool(re.fullmatch(r"[A-Za-z]{0,3}\d{4,16}", s))


def _looks_like_name(val: str) -> bool:
    s = _normalize_name_cell(val)
    if not s or _looks_like_student_id(s):
        return False
    # 常见中文姓名（2~5字，含少数民族间隔符）或英文名
    if re.fullmatch(r"[\u4e00-\u9fff]{2,5}(?:[·•][\u4e00-\u9fff]{1,6})?", s):
        return True
    if re.fullmatch(r"[A-Za-z][A-Za-z .\-']{1,30}", s):
        return True
    return False


def _detect_columns(rows: List[List[str]]) -> Tuple[int, int, int]:
    """自动识别表头行、学号列索引、姓名列索引。

    返回:
        (data_start_row, id_col, name_col)
    """
    id_headers = ("学号", "学生学号", "编号", "考号", "student_id", "student id", "id", "sno")
    name_headers = ("姓名", "学生姓名", "名字", "名称", "name", "student_name", "student name")

    # 1. 在前 8 行中查找显式表头（兼容教务系统前几行是标题的情况）
    for r_idx, row in enumerate(rows[:8]):
        id_col = -1
        name_col = -1
        for c_idx, cell in enumerate(row):
            low = cell.strip().lower().replace(" ", "")
            if id_col == -1 and any(h.replace(" ", "") == low or h in low for h in id_headers):
                id_col = c_idx
            elif name_col == -1 and any(h.replace(" ", "") == low or h in low for h in name_headers):
                name_col = c_idx
        if id_col != -1 and name_col != -1:
            return r_idx + 1, id_col, name_col

    # 2. 无表头时，统计每列符合学号 / 姓名特征的命中率
    sample_rows = rows[:40]
    max_cols = max((len(r) for r in sample_rows), default=0)
    id_scores = [0] * max_cols
    name_scores = [0] * max_cols

    for row in sample_rows:
        for c_idx, cell in enumerate(row):
            if _looks_like_student_id(cell):
                id_scores[c_idx] += 1
            if _looks_like_name(cell):
                name_scores[c_idx] += 1

    id_col = max(range(max_cols), key=lambda i: id_scores[i]) if max_cols > 0 else 0
    if id_scores[id_col] == 0:
        id_col = 0

    name_candidates = [i for i in range(max_cols) if i != id_col]
    if name_candidates:
        name_col = max(name_candidates, key=lambda i: name_scores[i])
    else:
        name_col = 1 if id_col == 0 else 0

    # 判断第 0 行是否是表头
    start_row = 0
    if rows:
        first_id = rows[0][id_col] if id_col < len(rows[0]) else ""
        if not _looks_like_student_id(first_id):
            start_row = 1

    return start_row, id_col, name_col


def parse_roster_rows(rows: List[List[str]]) -> List[StudentRecord]:
    """从二维表格数据构建规范化的学生名单."""
    if not rows:
        return []

    start_row, id_col, name_col = _detect_columns(rows)
    students: List[StudentRecord] = []
    seen_ids = set()

    for row in rows[start_row:]:
        row_joined = "".join(str(c or "") for c in row)
        if any(kw in row_joined for kw in ("合计", "总计", "人数", "制表", "签名", "备注")):
            continue

        raw_id = row[id_col] if id_col < len(row) else ""
        raw_name = row[name_col] if name_col < len(row) else ""

        sid = _normalize_id_cell(raw_id)
        name = _normalize_name_cell(raw_name)

        # 容错：某些行学号和姓名位置互换（如粘贴文本格式不统一）
        if not _looks_like_student_id(sid) and _looks_like_student_id(name):
            sid, name = _normalize_id_cell(name), _normalize_name_cell(sid)

        # 跳过空行或无效学号（例如末尾统计行里的 "3人"）
        if not sid and not name:
            continue
        if not sid or not re.search(r"\d", sid) or re.search(r"[\u4e00-\u9fff]", sid):
            continue
        if sid in seen_ids:
            continue

        seen_ids.add(sid)
        students.append(
            StudentRecord(student_id=sid, name=name, order=len(students) + 1)
        )

    return students


def parse_roster_file(path: Path) -> List[StudentRecord]:
    """解析名单文件（支持 .xlsx / .csv / .tsv / .txt）."""
    ext = path.suffix.lower()
    if ext == ".xlsx":
        rows = _read_xlsx_rows(path)
        return parse_roster_rows(rows)
    if ext in (".csv", ".tsv", ".txt"):
        text = _decode_bytes(path.read_bytes())
        rows = _read_delimited_text(text)
        return parse_roster_rows(rows)
    if ext == ".xls":
        raise ValueError(
            "暂不支持旧版二进制 .xls 格式，请在 Excel/WPS 中另存为 .xlsx 或 .csv 后导入，或直接复制名单粘贴到文本框。"
        )
    raise ValueError(f"不支持的名单格式：{ext}（支持 .xlsx / .csv / .tsv / .txt）")


def parse_roster_text(text: str) -> List[StudentRecord]:
    """解析用户直接粘贴的班级名单文本."""
    rows = _read_delimited_text(text)
    return parse_roster_rows(rows)

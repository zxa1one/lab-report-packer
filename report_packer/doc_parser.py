"""Word (.docx / .doc) 与 PDF (.pdf) 文档文本提取模块.

设计原则：
1. 零第三方依赖即可离线工作（纯 Python 标准库解析 .docx、内置轻量 .pdf 解析器、macOS textutil / 二进制兜底解析 .doc）。
2. 若运行环境或打包版本中安装了 pypdf / PyMuPDF / pdftotext，将自动优先使用，以提升复杂字体 PDF 的中文识别率。
"""

import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SUPPORTED_EXTENSIONS = {".docx", ".doc", ".pdf"}
MAX_EXTRACT_CHARS = 8000


def is_supported_report(path: Path) -> bool:
    """判断是否为受支持的实验报告文件（过滤系统临时文件与 Word 锁文件）."""
    name = path.name
    if name.startswith("~$") or name.startswith("._") or name.startswith("."):
        return False
    return path.suffix.lower() in SUPPORTED_EXTENSIONS


def extract_document_text(path: Path, max_chars: int = MAX_EXTRACT_CHARS) -> Tuple[str, str]:
    """提取文档前部文本内容。

    返回:
        (text, engine_used)
    """
    ext = path.suffix.lower()
    try:
        if ext == ".docx":
            text = _extract_docx(path, max_chars=max_chars)
            return text, "docx-xml"
        if ext == ".doc":
            return _extract_doc(path, max_chars=max_chars)
        if ext == ".pdf":
            return _extract_pdf(path, max_chars=max_chars)
    except Exception:
        return "", "error"
    return "", "unsupported"


# ---------------------------------------------------------------------------
# DOCX 解析（纯标准库，准确支持封面表格、页眉页脚、文本框）
# ---------------------------------------------------------------------------

def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _extract_docx_xml_text(xml_bytes: bytes) -> str:
    root = ET.fromstring(xml_bytes)
    lines: List[str] = []

    def extract_paragraph(p_elem: ET.Element) -> str:
        parts: List[str] = []
        for elem in p_elem.iter():
            t = _local_tag(elem.tag)
            if t == "t" and elem.text:
                parts.append(elem.text)
            elif t == "tab":
                parts.append("\t")
            elif t in ("br", "cr"):
                parts.append("\n")
        return "".join(parts).strip()

    def walk_container(container: ET.Element) -> None:
        for child in container:
            t = _local_tag(child.tag)
            if t == "p":
                txt = extract_paragraph(child)
                if txt:
                    lines.append(txt)
            elif t == "tbl":
                for tr in child:
                    if _local_tag(tr.tag) != "tr":
                        continue
                    row_cells: List[str] = []
                    for tc in tr:
                        if _local_tag(tc.tag) != "tc":
                            continue
                        cell_lines: List[str] = []
                        for p in tc.iter():
                            if _local_tag(p.tag) == "p":
                                p_txt = extract_paragraph(p)
                                if p_txt:
                                    cell_lines.append(p_txt)
                        cell_text = " ".join(cell_lines).strip()
                        if cell_text:
                            row_cells.append(cell_text)
                    if row_cells:
                        lines.append("\t".join(row_cells))
            elif t in ("body", "sdt", "sdtContent", "txbxContent", "hdr", "ftr"):
                walk_container(child)

    walk_container(root)

    # 补充提取文本框（<w:txbxContent>）中可能遗漏的封面信息
    seen = set(lines)
    for elem in root.iter():
        if _local_tag(elem.tag) == "txbxContent":
            for p in elem.iter():
                if _local_tag(p.tag) == "p":
                    txt = extract_paragraph(p)
                    if txt and txt not in seen:
                        seen.add(txt)
                        lines.append(txt)

    return "\n".join(lines)


def _extract_docx(path: Path, max_chars: int = MAX_EXTRACT_CHARS) -> str:
    chunks: List[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        # 优先读取正文与页眉页脚
        ordered = []
        if "word/document.xml" in names:
            ordered.append("word/document.xml")
        for n in sorted(names):
            if re.match(r"^word/(header|footer)\d*\.xml$", n):
                ordered.append(n)
        for xml_name in ordered:
            try:
                txt = _extract_docx_xml_text(zf.read(xml_name))
                if txt:
                    chunks.append(txt)
            except Exception:
                continue
            if sum(len(c) for c in chunks) >= max_chars:
                break
    return "\n".join(chunks)[:max_chars]


# ---------------------------------------------------------------------------
# DOC 解析（macOS textutil / antiword / 跨平台二进制文本提取兜底）
# ---------------------------------------------------------------------------

def _extract_doc(path: Path, max_chars: int = MAX_EXTRACT_CHARS) -> Tuple[str, str]:
    # 1. macOS 原生 textutil（无需第三方依赖，中文支持极佳）
    if sys.platform == "darwin" and shutil.which("textutil"):
        try:
            proc = subprocess.run(
                ["textutil", "-convert", "txt", "-stdout", str(path)],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout[:max_chars], "macos-textutil"
        except Exception:
            pass

    # 2. 若系统安装了 antiword
    if shutil.which("antiword"):
        try:
            proc = subprocess.run(
                ["antiword", str(path)],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout[:max_chars], "antiword"
        except Exception:
            pass

    # 3. 跨平台纯 Python 二进制扫描（Word .doc 内部大量正文以 UTF-16LE 存储）
    try:
        raw = path.read_bytes()[: 2 * 1024 * 1024]
        text = _extract_utf16le_and_ascii_runs(raw, max_chars=max_chars)
        return text, "doc-binary-fallback"
    except Exception:
        return "", "error"


def _extract_utf16le_and_ascii_runs(raw: bytes, max_chars: int = MAX_EXTRACT_CHARS) -> str:
    """从旧版 .doc 二进制流中提取连续可读的 UTF-16LE 与 ASCII 文本片段."""
    segments: List[str] = []
    # 解码 UTF-16LE（跳过非偶数边界噪声，尝试两个对齐偏移）
    for offset in (0, 1):
        sliced = raw[offset : len(raw) - ((len(raw) - offset) % 2)]
        try:
            decoded = sliced.decode("utf-16le", errors="ignore")
        except Exception:
            continue
        # 提取包含中文或常见标签/学号的连续可读段
        for m in re.finditer(r"[\u4e00-\u9fffA-Za-z0-9_：:\-—\s\t]{4,200}", decoded):
            seg = re.sub(r"[ \t]+", " ", m.group(0)).strip()
            if len(seg) >= 3 and (
                re.search(r"[\u4e00-\u9fff]{2,}", seg) or re.search(r"\d{6,}", seg)
            ):
                segments.append(seg)
        if sum(len(s) for s in segments) >= max_chars:
            break

    # 补充提取 ASCII 连续数字/英文段
    ascii_text = raw.decode("latin-1", errors="ignore")
    for m in re.finditer(r"[A-Za-z0-9_\-: ]{6,80}", ascii_text):
        seg = m.group(0).strip()
        if re.search(r"\d{6,}", seg):
            segments.append(seg)

    # 去重保序
    seen = set()
    result: List[str] = []
    total = 0
    for seg in segments:
        if seg in seen:
            continue
        seen.add(seg)
        result.append(seg)
        total += len(seg) + 1
        if total >= max_chars:
            break
    return "\n".join(result)[:max_chars]


# ---------------------------------------------------------------------------
# PDF 解析（优先 pypdf / PyMuPDF / pdftotext，兜底内置纯 Python 解析器）
# ---------------------------------------------------------------------------

def _extract_pdf(path: Path, max_chars: int = MAX_EXTRACT_CHARS) -> Tuple[str, str]:
    # 1. 优先尝试 pypdf / PyPDF2
    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(str(path))
            parts: List[str] = []
            for page in reader.pages[:4]:
                txt = page.extract_text() or ""
                if txt.strip():
                    parts.append(txt)
                if sum(len(p) for p in parts) >= max_chars:
                    break
            joined = "\n".join(parts).strip()
            if joined:
                return joined[:max_chars], mod_name
        except Exception:
            pass

    # 2. 尝试 PyMuPDF (fitz)
    try:
        fitz = __import__("fitz")
        doc = fitz.open(str(path))
        parts = []
        for idx in range(min(4, len(doc))):
            txt = doc[idx].get_text("text") or ""
            if txt.strip():
                parts.append(txt)
            if sum(len(p) for p in parts) >= max_chars:
                break
        doc.close()
        joined = "\n".join(parts).strip()
        if joined:
            return joined[:max_chars], "pymupdf"
    except Exception:
        pass

    # 3. 尝试系统 pdftotext 命令（poppler）
    if shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-f", "1", "-l", "4", str(path), "-"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout[:max_chars], "pdftotext"
        except Exception:
            pass

    # 4. 内置纯 Python 零依赖 PDF 文本解析器
    text = _extract_pdf_builtin(path, max_chars=max_chars)
    return text, "pdf-builtin"


def _decode_pdf_literal(raw: bytes) -> str:
    """解码 PDF 字面字符串 (...)，支持转义字符与 UTF-16BE BOM."""
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b == 0x5C and i + 1 < n:  # '\'
            nxt = raw[i + 1]
            if nxt == ord("n"):
                out.append(0x0A)
                i += 2
            elif nxt == ord("r"):
                out.append(0x0D)
                i += 2
            elif nxt == ord("t"):
                out.append(0x09)
                i += 2
            elif nxt == ord("b"):
                out.append(0x08)
                i += 2
            elif nxt == ord("f"):
                out.append(0x0C)
                i += 2
            elif nxt in (ord("("), ord(")"), ord("\\")):
                out.append(nxt)
                i += 2
            elif nxt in (0x0A, 0x0D):
                i += 2
                if nxt == 0x0D and i < n and raw[i] == 0x0A:
                    i += 1
            elif ord("0") <= nxt <= ord("7"):
                oct_digits = bytes([nxt])
                j = i + 2
                while j < n and len(oct_digits) < 3 and ord("0") <= raw[j] <= ord("7"):
                    oct_digits += bytes([raw[j]])
                    j += 1
                out.append(int(oct_digits, 8) & 0xFF)
                i = j
            else:
                out.append(nxt)
                i += 2
        else:
            out.append(b)
            i += 1

    data = bytes(out)
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16be", errors="ignore")
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16le", errors="ignore")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return data.decode("gb18030")
        except UnicodeDecodeError:
            return data.decode("latin-1", errors="ignore")


def _parse_tounicode_cmap(stream_text: str) -> Dict[int, str]:
    """解析 PDF ToUnicode CMap，支持 bfchar 与 bfrange 映射."""
    mapping: Dict[int, str] = {}

    def hex_to_unicode(hex_str: str) -> str:
        hex_str = hex_str.strip()
        if len(hex_str) % 2 == 1:
            hex_str = "0" + hex_str
        try:
            raw = bytes.fromhex(hex_str)
            if len(raw) == 1:
                return chr(raw[0])
            return raw.decode("utf-16be", errors="ignore")
        except Exception:
            return ""

    # beginbfchar ... endbfchar
    for block in re.findall(r"beginbfchar(.*?)endbfchar", stream_text, flags=re.S):
        for src_hex, dst_hex in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            try:
                src_code = int(src_hex, 16)
                ch = hex_to_unicode(dst_hex)
                if ch:
                    mapping[src_code] = ch
            except Exception:
                continue

    # beginbfrange ... endbfrange
    for block in re.findall(r"beginbfrange(.*?)endbfrange", stream_text, flags=re.S):
        # 形式 1: <start> <end> <dst_start>
        for s_hex, e_hex, d_hex in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block
        ):
            try:
                start = int(s_hex, 16)
                end = int(e_hex, 16)
                dst_base = int(d_hex, 16)
                if end - start <= 4096:
                    for offset in range(end - start + 1):
                        mapping[start + offset] = chr(dst_base + offset)
            except Exception:
                continue
        # 形式 2: <start> <end> [<d1> <d2> ...]
        for s_hex, e_hex, arr_str in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[([^\]]+)\]", block
        ):
            try:
                start = int(s_hex, 16)
                dst_hexes = re.findall(r"<([0-9A-Fa-f]+)>", arr_str)
                for idx, d_hex in enumerate(dst_hexes):
                    ch = hex_to_unicode(d_hex)
                    if ch:
                        mapping[start + idx] = ch
            except Exception:
                continue

    return mapping


def _decode_pdf_hex_string(hex_str: str, cmap: Dict[int, str]) -> str:
    """解码 PDF 十六进制字符串 <...>."""
    cleaned = re.sub(r"\s+", "", hex_str)
    if not cleaned:
        return ""
    if len(cleaned) % 2 == 1:
        cleaned += "0"
    try:
        raw = bytes.fromhex(cleaned)
    except Exception:
        return ""

    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16be", errors="ignore")

    if cmap:
        # 优先按 2 字节 CID 查表（中文 PDF 最常见），若未命中再尝试 1 字节
        if len(raw) >= 2 and len(raw) % 2 == 0:
            chars_2: List[str] = []
            hits_2 = 0
            for i in range(0, len(raw), 2):
                code = (raw[i] << 8) | raw[i + 1]
                if code in cmap:
                    chars_2.append(cmap[code])
                    hits_2 += 1
                elif 0x20 <= code <= 0x7E:
                    chars_2.append(chr(code))
            if hits_2 > 0:
                return "".join(chars_2)

        chars_1: List[str] = []
        hits_1 = 0
        for b in raw:
            if b in cmap:
                chars_1.append(cmap[b])
                hits_1 += 1
            elif 0x20 <= b <= 0x7E:
                chars_1.append(chr(b))
        if hits_1 > 0:
            return "".join(chars_1)

    # 无 CMap 时的可读 ASCII 兜底
    printable = "".join(chr(b) for b in raw if 0x20 <= b <= 0x7E)
    return printable


def _extract_text_from_pdf_content(content: bytes, cmap: Dict[int, str]) -> str:
    """从单个 PDF 页面内容流中提取 BT...ET 文本块."""
    lines: List[str] = []
    # 扫描所有字面串 (...) 与十六进制串 <...> 在 Tj / TJ / ' / " 之前的文本
    n = len(content)
    i = 0
    in_text = False
    current: List[str] = []

    def flush_line() -> None:
        if current:
            text = "".join(current).strip()
            if text:
                lines.append(text)
            current.clear()

    # 简单状态机扫描文本操作符
    while i < n:
        ch = content[i]
        # 跳过注释
        if ch == ord("%"):
            while i < n and content[i] not in (0x0A, 0x0D):
                i += 1
            continue

        # 检测 BT / ET / T* / Td / TD / Tm
        if content[i : i + 2] == b"BT" and (i == 0 or content[i - 1] in b" \t\r\n[]()<>"):
            if i + 2 == n or content[i + 2] in b" \t\r\n/":
                in_text = True
                i += 2
                continue
        if content[i : i + 2] == b"ET" and in_text and (i == 0 or content[i - 1] in b" \t\r\n[]()<>"):
            if i + 2 == n or content[i + 2] in b" \t\r\n/":
                flush_line()
                in_text = False
                i += 2
                continue

        if not in_text:
            i += 1
            continue

        # 换行操作符 Td / TD / T*
        if content[i : i + 2] in (b"Td", b"TD", b"T*") and (i == 0 or content[i - 1] in b" \t\r\n0123456789.-"):
            if i + 2 == n or content[i + 2] in b" \t\r\n([</":
                if current and not current[-1].endswith("\n"):
                    current.append(" ")
                i += 2
                continue

        # 字面字符串 (...)
        if ch == ord("("):
            depth = 1
            j = i + 1
            while j < n and depth > 0:
                if content[j] == ord("\\"):
                    j += 2
                    continue
                if content[j] == ord("("):
                    depth += 1
                elif content[j] == ord(")"):
                    depth -= 1
                j += 1
            raw_lit = content[i + 1 : j - 1]
            decoded = _decode_pdf_literal(raw_lit)
            if decoded:
                current.append(decoded)
            i = j
            continue

        # 十六进制字符串 <...>（排除字典 << >>）
        if ch == ord("<") and i + 1 < n and content[i + 1] != ord("<"):
            j = content.find(b">", i + 1)
            if j != -1 and j - i < 8192:
                hex_part = content[i + 1 : j].decode("ascii", errors="ignore")
                if re.fullmatch(r"[0-9A-Fa-f\s]+", hex_part):
                    decoded = _decode_pdf_hex_string(hex_part, cmap)
                    if decoded:
                        current.append(decoded)
                i = j + 1
                continue

        i += 1

    flush_line()
    return "\n".join(lines)


def _extract_pdf_builtin(path: Path, max_chars: int = MAX_EXTRACT_CHARS) -> str:
    """内置纯 Python PDF 解析器（零依赖兜底）."""
    try:
        raw = path.read_bytes()[: 15 * 1024 * 1024]
    except Exception:
        return ""

    # 1. 提取所有 stream 并尝试解压 FlateDecode
    streams: List[bytes] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\n?endstream", raw, flags=re.S):
        s_data = m.group(1)
        if not s_data or len(s_data) > 4 * 1024 * 1024:
            continue
        decompressed: Optional[bytes] = None
        # 尝试常规 zlib 解压
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                decompressed = zlib.decompress(s_data, wbits)
                break
            except Exception:
                continue
        streams.append(decompressed if decompressed is not None else s_data)

    # 2. 先收集所有 ToUnicode CMap
    merged_cmap: Dict[int, str] = {}
    for st in streams:
        if b"beginbfchar" in st or b"beginbfrange" in st:
            try:
                st_text = st.decode("latin-1", errors="ignore")
                merged_cmap.update(_parse_tounicode_cmap(st_text))
            except Exception:
                continue

    # 3. 从包含 BT/ET 文本块的内容流提取文本
    extracted_parts: List[str] = []
    # 也检查 PDF 元数据中的 Title / Author / Subject
    for field in (rb"/Title", rb"/Author", rb"/Subject"):
        meta_m = re.search(field + rb"\s*\(([^)]{1,300})\)", raw)
        if meta_m:
            val = _decode_pdf_literal(meta_m.group(1)).strip()
            if val:
                extracted_parts.append(val)

    for st in streams:
        if b"BT" in st and (b"Tj" in st or b"TJ" in st):
            txt = _extract_text_from_pdf_content(st, merged_cmap)
            if txt.strip():
                extracted_parts.append(txt)
            if sum(len(p) for p in extracted_parts) >= max_chars:
                break

    return "\n".join(extracted_parts)[:max_chars]

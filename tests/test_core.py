"""核心模块与本地 HTTP API 端到端自动化测试."""

import json
import os
import tempfile
import threading
import unittest
import urllib.request
import zipfile
import zlib
from pathlib import Path

from report_packer.doc_parser import extract_document_text
from report_packer.extractor import reconcile_items, scan_reports
from report_packer.packager import apply_preview_names, build_zip_basename, create_report_zip
from report_packer.roster import parse_roster_file, parse_roster_text
from report_packer.server import AppSession, get_web_dir


def make_sample_docx(path: Path, paragraphs, table_rows=None, header_text="") -> None:
    """用标准库构造一个合法的 .docx 文件（支持正文、表格、页眉）."""
    body_xml = []
    for p in paragraphs:
        body_xml.append(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>")
    if table_rows:
        rows_xml = []
        for row in table_rows:
            cells_xml = "".join(
                f"<w:tc><w:p><w:r><w:t>{cell}</w:t></w:r></w:p></w:tc>" for cell in row
            )
            rows_xml.append(f"<w:tr>{cells_xml}</w:tr>")
        body_xml.append(f"<w:tbl>{''.join(rows_xml)}</w:tbl>")

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_xml)}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
        if header_text:
            hdr_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f"<w:p><w:r><w:t>{header_text}</w:t></w:r></w:p></w:hdr>"
            )
            zf.writestr("word/header1.xml", hdr_xml.encode("utf-8"))


def make_sample_pdf_with_cmap(path: Path, text_ascii: str, chinese_pairs=None) -> None:
    """构造包含 FlateDecode 内容流和 ToUnicode CMap 的真实 PDF 字节流."""
    # CMap: 映射 CID 0x0001.. 对应给定中文字符
    bfchar_lines = []
    hex_codes = []
    for idx, ch in enumerate(chinese_pairs or [], start=1):
        bfchar_lines.append(f"<{idx:04X}> <{ord(ch):04X}>")
        hex_codes.append(f"{idx:04X}")

    cmap_stream = (
        "/CIDInit /ProcSet findresource begin\n"
        f"{len(bfchar_lines)} beginbfchar\n"
        + "\n".join(bfchar_lines)
        + "\nendbfchar\nend\n"
    ).encode("ascii")

    content_parts = ["BT /F1 12 Tf"]
    if hex_codes:
        content_parts.append(f"<{''.join(hex_codes)}> Tj")
    if text_ascii:
        content_parts.append(f"({text_ascii}) Tj")
    content_parts.append("ET")
    content_compressed = zlib.compress("\n".join(content_parts).encode("latin-1"))

    pdf_bytes = (
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Length " + str(len(cmap_stream)).encode() + b" >>\nstream\n"
        + cmap_stream
        + b"\nendstream\nendobj\n"
        b"2 0 obj\n<< /Filter /FlateDecode /Length " + str(len(content_compressed)).encode() + b" >>\nstream\n"
        + content_compressed
        + b"\nendstream\nendobj\n"
        b"%%EOF\n"
    )
    path.write_bytes(pdf_bytes)


def make_sample_xlsx(path: Path, rows) -> None:
    """用标准库构造一个合法的 .xlsx 班级名单文件."""
    shared = []
    shared_idx = {}

    def add_shared(val: str) -> int:
        if val not in shared_idx:
            shared_idx[val] = len(shared)
            shared.append(val)
        return shared_idx[val]

    sheet_rows = []
    for r_i, row in enumerate(rows, start=1):
        cells = []
        for c_i, val in enumerate(row):
            col_letter = chr(ord("A") + c_i)
            ref = f"{col_letter}{r_i}"
            if isinstance(val, (int, float)):
                cells.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                idx = add_shared(str(val))
                cells.append(f'<c r="{ref}" t="s"><v>{idx}</v></c>')
        sheet_rows.append(f'<row r="{r_i}">{"".join(cells)}</row>')

    ss_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + "".join(f"<si><t>{s}</t></si>" for s in shared)
        + "</sst>"
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(sheet_rows)}</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/sharedStrings.xml", ss_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml.encode("utf-8"))


class TestLabReportPacker(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._old_cfg_dir = os.environ.get("LAB_REPORT_PACKER_CONFIG_DIR")
        os.environ["LAB_REPORT_PACKER_CONFIG_DIR"] = str(self.root / "cfg")

    def tearDown(self) -> None:
        if self._old_cfg_dir is None:
            os.environ.pop("LAB_REPORT_PACKER_CONFIG_DIR", None)
        else:
            os.environ["LAB_REPORT_PACKER_CONFIG_DIR"] = self._old_cfg_dir
        self.tmp.cleanup()

    def test_roster_parsing_xlsx_csv_and_text(self) -> None:
        # 1. Excel .xlsx（带学校标题行、浮点学号 20230101.0）
        xlsx_path = self.root / "名单.xlsx"
        make_sample_xlsx(
            xlsx_path,
            [
                ["计科2301班学生花名册"],
                ["序号", "学号", "姓名"],
                [1, 20230101.0, "张三"],
                [2, "20230102", "李四"],
                [3, "S20230103", "王五"],
                ["合计", "3人", ""],
            ],
        )
        roster = parse_roster_file(xlsx_path)
        self.assertEqual(len(roster), 3)
        self.assertEqual(roster[0].student_id, "20230101")
        self.assertEqual(roster[0].name, "张三")
        self.assertEqual(roster[2].student_id, "S20230103")

        # 2. GBK CSV
        csv_path = self.root / "名单_gbk.csv"
        csv_path.write_bytes("学号,姓名\n20230101,张三\n20230102,李四\n".encode("gbk"))
        roster_csv = parse_roster_file(csv_path)
        self.assertEqual([(s.student_id, s.name) for s in roster_csv], [("20230101", "张三"), ("20230102", "李四")])

        # 3. 直接粘贴文本（带序号与反转列容错）
        pasted = parse_roster_text("1. 20230101 张三\n2. 李四 20230102\n")
        self.assertEqual([(s.student_id, s.name) for s in pasted], [("20230101", "张三"), ("20230102", "李四")])

    def test_doc_and_pdf_extraction(self) -> None:
        docx_path = self.root / "无学号报告.docx"
        make_sample_docx(
            docx_path,
            paragraphs=["数据结构实验报告"],
            table_rows=[["学号", "20230103"], ["姓名", "王五"]],
        )
        txt, engine = extract_document_text(docx_path)
        self.assertEqual(engine, "docx-xml")
        self.assertIn("20230103", txt)
        self.assertIn("王五", txt)

        pdf_path = self.root / "未命名.pdf"
        make_sample_pdf_with_cmap(
            pdf_path,
            text_ascii="20230104",
            chinese_pairs=["学", "号", "：", "姓", "名", "：", "赵", "六"],
        )
        pdf_txt, _ = extract_document_text(pdf_path)
        self.assertIn("20230104", pdf_txt)
        self.assertIn("赵六", pdf_txt)

    def test_full_pipeline_scan_reconcile_sort_rename_and_zip(self) -> None:
        roster = parse_roster_text(
            "20230101 张三\n"
            "20230102 李四\n"
            "20230103 王五\n"
            "20230104 赵六\n"
            "20230105 钱七\n"
        )
        reports_dir = self.root / "reports"
        reports_dir.mkdir()

        # 1) 正常文件名（含提交日期干扰 20261127）
        f1 = reports_dir / "实验三-20261127-20230102-李四.docx"
        make_sample_docx(f1, ["实验三报告"])

        # 2) 文件名漏写学号，仅写姓名（通过名单反查）
        f2 = reports_dir / "张三_实验三.docx"
        make_sample_docx(f2, ["内容"])

        # 3) 文件名既无学号也无姓名，依靠 Word 封面表格提取
        f3 = reports_dir / "实验报告.docx"
        make_sample_docx(f3, ["封面"], table_rows=[["学号", "20230103"], ["姓名", "王五"]])

        # 4) PDF 无学号，依靠 PDF 正文提取
        f4 = reports_dir / "新建文档.pdf"
        make_sample_pdf_with_cmap(f4, text_ascii=" 20230104 ", chinese_pairs=["学", "号", "："])

        # 5) 重复提交（张三又提交了一份终版）
        f5 = reports_dir / "20230101_张三_实验三_终版.docx"
        make_sample_docx(f5, ["终版内容"])

        # 6) Word 临时锁文件（应被自动忽略）
        (reports_dir / "~$20230101_张三.docx").write_bytes(b"lock")

        # 7) 名单外文件
        f6 = reports_dir / "20239999_陈八_实验三.docx"
        make_sample_docx(f6, ["旁听生"])

        items = scan_reports(
            list(reports_dir.iterdir()),
            roster=roster,
            class_name="计科2301班",
            experiment_name="实验三",
        )
        # 应忽略锁文件，共 6 份有效报告
        self.assertEqual(len(items), 6)

        summary = reconcile_items(items, roster)
        self.assertEqual(summary["roster_total"], 5)
        self.assertEqual(summary["submitted_count"], 4)
        self.assertEqual(summary["missing_count"], 1)
        self.assertEqual(summary["missing_students"][0]["student_id"], "20230105")
        self.assertEqual(summary["duplicate_group_count"], 1)
        self.assertEqual(summary["extra_count"], 1)

        # 验证重复提交自动保留终版、跳过旧版
        zhang_items = [x for x in items if x.student_id == "20230101"]
        self.assertEqual(len(zhang_items), 2)
        final_item = [x for x in zhang_items if "终版" in x.original_name][0]
        old_item = [x for x in zhang_items if "终版" not in x.original_name][0]
        self.assertTrue(final_item.included)
        self.assertFalse(old_item.included)

        # 排序与规整重命名
        sorted_items = apply_preview_names(
            items,
            name_template="{学号}_{姓名}_{实验名}",
            class_name="计科2301班",
            experiment_name="实验三",
            sort_mode="id_asc",
            roster=roster,
        )
        included_names = [x.preview_name for x in sorted_items if x.included]
        self.assertEqual(
            included_names,
            [
                "20230101_张三_实验三.docx",
                "20230102_李四_实验三.docx",
                "20230103_王五_实验三.docx",
                "20230104_赵六_实验三.pdf",
                "20239999_陈八_实验三.docx",
            ],
        )

        # 生成 ZIP 并校验内容与顺序
        zip_base = build_zip_basename("计科2301班", "实验三")
        self.assertEqual(zip_base, "计科2301班_实验三")
        out_dir = self.root / "output"
        zip_path, packed_count, summary_txt = create_report_zip(
            sorted_items,
            output_dir=out_dir,
            zip_filename=f"{zip_base}.zip",
            wrap_in_folder=True,
            include_summary_in_zip=True,
            class_name="计科2301班",
            experiment_name="实验三",
            summary=summary,
        )
        self.assertEqual(packed_count, 5)
        self.assertTrue(zip_path.is_file())
        self.assertIn("20230105  钱七", summary_txt)

        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            self.assertEqual(
                names,
                [
                    "计科2301班_实验三/20230101_张三_实验三.docx",
                    "计科2301班_实验三/20230102_李四_实验三.docx",
                    "计科2301班_实验三/20230103_王五_实验三.docx",
                    "计科2301班_实验三/20230104_赵六_实验三.pdf",
                    "计科2301班_实验三/20239999_陈八_实验三.docx",
                    "计科2301班_实验三/提交统计与核对清单.txt",
                ],
            )

    def test_app_session_end_to_end(self) -> None:
        # 确认前端离线静态资源齐全
        web_dir = get_web_dir()
        for fname in ("index.html", "styles.css", "app.js"):
            self.assertTrue((web_dir / fname).is_file())

        session = AppSession()
        try:
            # 1. 导入粘贴名单
            state = session.load_roster_from_text("20230101 张三\n20230102 李四\n")
            self.assertEqual(len(state["roster"]), 2)

            # 2. 扫描本地文件夹
            rdir = self.root / "api_reports"
            rdir.mkdir()
            make_sample_docx(rdir / "实验2_20230102.docx", ["内容"])
            make_sample_docx(rdir / "未知报告.docx", ["没有学号也没有姓名"])

            state = session.scan_local_directory(str(rdir))
            items = state["items"]
            self.assertEqual(len(items), 2)

            # 3. 手动补填未识别学号 -> 自动从名单补全姓名并重新排序
            unknown = [x for x in items if not x["student_id"]][0]
            state = session.update_item(unknown["id"], {"student_id": "20230101"})
            updated_items = state["items"]
            self.assertEqual(updated_items[0]["student_id"], "20230101")
            self.assertEqual(updated_items[0]["student_name"], "张三")
            self.assertEqual(state["summary"]["missing_count"], 0)

            # 4. 生成 ZIP 压缩包
            out_dir = self.root / "api_out"
            out_dir.mkdir()
            res = session.pack_zip(
                {
                    "class_name": "软工2302班",
                    "experiment_name": "实验二",
                    "last_output_dir": str(out_dir),
                }
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["packed_count"], 2)
            self.assertTrue(Path(res["zip_path"]).is_file())
            self.assertEqual(Path(res["zip_path"]).name, "软工2302班_实验二.zip")

            # 5. 测试拖拽上传模式（原始字节流保存 + 识别）
            sample_docx = self.root / "dragged.docx"
            make_sample_docx(sample_docx, ["实验二"], table_rows=[["学号", "20230102"], ["姓名", "李四"]])
            session.save_uploaded_report("未命名提交.docx", sample_docx.read_bytes(), reset=True)
            state_up = session.rescan_current_files()
            self.assertEqual(len(state_up["items"]), 1)
            self.assertEqual(state_up["items"][0]["student_id"], "20230102")
            self.assertEqual(state_up["items"][0]["student_name"], "李四")
        finally:
            session.cleanup()


if __name__ == "__main__":
    unittest.main()

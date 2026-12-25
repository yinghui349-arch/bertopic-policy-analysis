"""Synthetic, local tests of record boundaries and extraction failures."""
import importlib.util
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from auto_input import load_corpus


class CorpusTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, name, value):
        file = self.root / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(value.encode("utf-8") if isinstance(value, str) else value)
        return file

    def test_original_offsets_and_no_unstated_metadata(self):
        raw = "  政策文件。\r\n第二条要求 2023 年自查。\r\n"
        self.write("机关/2024.txt", "\ufeff" + raw)
        self.write("机关/2025.md", raw)
        docs, issues = load_corpus(self.root)
        self.assertEqual(issues, [])
        self.assertEqual([d["text"] for d in docs], [raw, raw])
        self.assertEqual(docs[0]["source"], "机关/2024.txt")
        self.assertTrue(all(not d["year"] and not d["group"] for d in docs))

    def test_csv_multiline_and_invalid_metadata(self):
        path = self.write("p.csv", '正文,发布日期,地区\n"第一条\n继续",2024年3月1日,甲\n申请,2023-02-29,乙\n少列\n')
        docs, issues = load_corpus(path)
        self.assertEqual([d["year"] for d in docs], ["2024", ""])
        self.assertEqual(docs[0]["text"], "第一条\n继续")
        self.assertEqual(docs[1]["group"], "乙")
        self.assertEqual([i["source"] for i in issues], ["p.csv#row=3", "p.csv#row=4"])

    def test_ambiguous_columns_and_custom_selection(self):
        path = self.write("c.tsv", "text\t正文\tyear\tdate\n甲\t乙\t2022\t2024\n")
        self.assertEqual(load_corpus(path)[0], [])
        docs, issues = load_corpus(path, "正文")
        self.assertEqual(docs[0]["text"], "乙")
        self.assertEqual(docs[0]["year"], "")
        self.assertEqual(len(issues), 1)

    def test_long_csv_record_preserves_following_row_and_year_precision(self):
        article = "第十条规范。" * 25000
        path = self.write("p.csv", f"text,年份\n{article},2024年\n第二篇,2024-02/29\n")
        docs, issues = load_corpus(path)
        self.assertEqual([d["text"] for d in docs], [article, "第二篇"])
        self.assertEqual([d["year"] for d in docs], ["2024", ""])
        self.assertEqual([i["source"] for i in issues], ["p.csv#row=3"])

    def test_mixed_json_and_broken_files(self):
        self.write("a.json", '{"documents":[{"body":"追加","year":2021,"issuer":"乙"}]}')
        self.write("b.jsonl", '{"text":"第一行"}\n{missing}\n{"text":"第三行"}\n{"text":"重复键","text":"二"}')
        self.write("c.txt", b"a\x00b")
        self.write("d.bad", "不当作文本")
        self.write("e.docx", "无效文件")
        self.write("f.txt", b"\xff")
        self.write("g.txt", "")
        docs, issues = load_corpus(self.root)
        self.assertEqual([d["text"] for d in docs], ["追加", "第一行", "第三行"])
        self.assertEqual(docs[0]["year"], "2021")
        self.assertEqual(docs[0]["group"], "乙")
        self.assertEqual([i["source"] for i in issues],
                         ["b.jsonl#line=2", "b.jsonl#line=4", "c.txt", "d.bad", "e.docx", "f.txt", "g.txt"])

    def test_legacy_encoding_not_silently_mixed(self):
        self.write("a.txt", "文本材料".encode("gb18030"))
        self.write("b.txt", "另一文件".encode("utf-16"))
        docs, issues = load_corpus(self.root)
        self.assertEqual([d["text"] for d in docs], ["文本材料", "另一文件"])
        self.assertEqual([i["source"] for i in issues], ["a.txt"])

    def test_docx_tables_tabs_and_tracked_changes(self):
        xml = """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:body><w:p><w:r><w:t>正文</w:t><w:tab/><w:t>一</w:t></w:r></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>表中</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
        <w:p><w:del><w:t>已删除</w:t></w:del><w:ins><w:r><w:t>保留</w:t></w:r></w:ins></w:p>
        </w:body></w:document>"""
        path = self.root / "policy.docx"
        with ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", xml)
        docs, issues = load_corpus(path)
        self.assertEqual(docs[0]["text"], "正文\t一\n表中\n\n保留")
        self.assertEqual(len(issues), 1)

    def test_empty_and_dependency_issues(self):
        self.assertTrue(load_corpus(self.root)[1])
        self.assertTrue(load_corpus(self.root / "absent.txt")[1])
        self.write("a.pdf", "")
        self.write("b.xlsx", "")
        with patch.dict(sys.modules, {"pypdf": None, "openpyxl": None}):
            docs, issues = load_corpus(self.root)
        self.assertEqual(docs, [])
        self.assertEqual(len(issues), 2)
        self.assertIn("pypdf", issues[0]["reason"])
        self.assertIn("openpyxl", issues[1]["reason"])

    @unittest.skipUnless(importlib.util.find_spec("openpyxl"), "openpyxl unavailable")
    def test_excel_skips_formula_and_hidden_sheet(self):
        from openpyxl import Workbook
        book = Workbook()
        sheet = book.active
        sheet.append(["正文", "年"])
        sheet.append(["普通文件", 2021])
        sheet.append(["=1+2", 2024])
        book.create_sheet("other").sheet_state = "hidden"
        book.save(self.root / "demo.xlsx")
        book.close()
        docs, issues = load_corpus(self.root)
        self.assertEqual([(d["text"], d["year"]) for d in docs], [("普通文件", "2021")])
        self.assertEqual(len(issues), 2)

    @unittest.skipUnless(importlib.util.find_spec("pypdf") and importlib.util.find_spec("reportlab"),
                         "pypdf or PDF fixture writer unavailable")
    def test_pdf_is_one_document_and_missing_page_is_flagged(self):
        from reportlab.pdfgen.canvas import Canvas
        path = self.root / "pages.pdf"
        pdf = Canvas(str(path))
        pdf.drawString(40, 100, "Page one")
        pdf.showPage()
        pdf.drawString(40, 100, "2")
        pdf.showPage()
        pdf.drawString(40, 100, "Page three")
        pdf.save()
        docs, issues = load_corpus(path)
        self.assertEqual(len(docs), 1)
        page = docs[0]["pages"][2]
        self.assertEqual(docs[0]["text"][page["start"]:page["end"]].strip(), "Page three")
        self.assertEqual([i["source"] for i in issues], ["pages.pdf#page=2"])


if __name__ == "__main__":
    unittest.main()

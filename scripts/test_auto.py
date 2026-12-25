"""Observable checks for unattended routing and limitations. No network or model needed."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from check_interpretation import check
from run_auto import run, verify, read, write, signs, organize


class AutoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.src = self.path/"input"
        self.src.mkdir()
        self.out = self.path/"results"

    def sample(self, name, text):
        (self.src/name).write_text(text, encoding="utf8")

    def pilot(self):
        return run(self.src, self.out, no_topics=True)

    def test_no_claim_from_noise_or_unreadable_input(self):
        self.sample("number.txt", "12345")
        self.sample("scan.docx", "damaged")
        report = self.pilot()
        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["findings"] or report["charts"] or report["questions"])
        self.assertFalse(read(self.out/"manifest.json")["publication_ready"])
        self.assertTrue((self.out/"report.html").exists())

    def test_conflict_can_never_create_a_trend(self):
        self.sample("data.csv", "正文,年份,地区\n甲方案,2022,南\n甲方案,2024,北\n乙方案,2023,北\n")
        p = self.pilot()
        self.assertEqual(p["profile"]["duplicates"], 1)
        self.assertEqual(p["profile"]["dimensions"]["year"]["known"], 1)
        self.assertFalse(p["profile"]["dimensions"]["year"]["comparable"])
        self.assertFalse(any(c["id"].endswith("year") for c in p["charts"]))

    def test_document_not_chunks_as_denominator(self):
        self.sample("2020.txt", "发文机关：某局\n发布日期：2021年3月1日\n" + "甲应当执行。\n"*11)
        self.sample("b.md", "正文提及2023年，仅供研究。")
        p = self.pilot()
        self.assertEqual(p["profile"]["dimensions"]["year"]["counts"], {"2021":1})
        self.assertEqual(p["profile"]["dimensions"]["group"]["counts"], {"某局":1})
        chart = next(c for c in p["charts"] if c["id"] == "cues")
        self.assertEqual(chart["denominator"], 2)
        self.assertEqual(chart["rows"][0]["value"], 1)
        for ref in p["findings"][0]["evidence"]:
            d = next(d for d in read(self.out/"documents.json") if d["document_id"] == ref["parent_doc_id"])
            self.assertEqual(d["text"][ref["start_offset"]:ref["end_offset"]], ref["quote"])

    def test_safe_html_and_variable_denominators(self):
        self.sample("p.csv", "正文,年份\n负责甲,2022\n应当乙,2022\n负责丙,2023\n负责丁,2023\n<script>bad()</script>,2023\n")
        report = self.pilot()
        chart = next(c for c in report["charts"] if c["id"] == "matrix_year")
        self.assertEqual({r["denominator"] for r in chart["rows"]},{2,3})
        ET.parse(self.out/"matrix_year.svg")
        self.assertNotIn("<script>", (self.out/"report.html").read_text(encoding="utf-8"))

    def test_inconsistent_model_not_silently_used(self):
        self.sample("doc.txt", "材料。\n第二段。")
        with patch("run_auto.run_model", return_value={"status":"fitted", "unit_ids":["misaligned"]}):
            r = run(self.src, self.out)
        self.assertEqual(r["model"]["status"], "failed")
        self.assertFalse(r["topics"])
        self.assertTrue(r["findings"])

    def test_outlier_is_preserved(self):
        rows = [dict(unit_id=f"u{n}", parent_doc_id=str(n), text=f"内容{n}", source=str(n), route="network-short")
                for n in range(3)]
        model = dict(status="fitted", unit_ids=[u["unit_id"] for u in rows], assignments=[1,2,-1],
                     probabilities=[1,1,None], terms={"1":["农业"], "2":["教育"]})
        topics, _, queue = organize(model, rows, "network-short")
        self.assertEqual(topics[0]["topic"], -1)
        self.assertEqual(queue["coverage_reviews"][0]["evidence_units"][0]["unit_id"], "u2")

    def test_no_overwrite_or_input_contamination(self):
        with self.assertRaises(ValueError):
            run(self.src, self.src/"output", no_topics=True)
        self.pilot()
        with self.assertRaises(ValueError):
            self.pilot()

    def test_recount_rejects_corrupt_report_even_after_manifest_refresh(self):
        self.sample("a.md", "第一条 本规定不适用于甲。")
        report = self.pilot()
        report["findings"][0]["statement"] = "虚构结论"
        write(self.out/"report.json", report)
        with self.assertRaises(ValueError):
            verify(self.out)
        manifest = read(self.out/"manifest.json")
        manifest["files"] = signs(self.out)
        write(self.out/"manifest.json", manifest)
        with self.assertRaises(ValueError):
            verify(self.out)

    def test_reject_fabricated_quotes_and_repeated_parent(self):
        self.sample("a.txt","市局负责发放。\n村委会不负责发放。")
        r = self.pilot()
        u = read(self.out/"units.json")
        refs = [dict(unit_id=row["unit_id"],quote=row["text"]) for row in u]
        claim = dict(kind="cross_text", statement="责任划分", boundary="仅限样例", countercheck="已比对第二段。",
                     support=refs, counter=[])
        draft = dict(fingerprint=r["profile"]["fingerprint"], reviewer="agent", scope="exploratory_only",
                     question="谁负责？", rationale="有明确主体",method="通读",limitations="仅此一篇",
                     claims=[claim],read_units=[r["unit_id"] for r in u])
        with self.assertRaisesRegex(ValueError,"不同正文"):
            check(self.out, draft)
        claim.update(kind="passage", support=refs[:1],counter=refs[1:])
        span = check(self.out,draft)["claims"][0]["counter"][0]
        original = (self.src/"a.txt").read_bytes().decode("utf-8")
        self.assertEqual(original[span["start"]:span["end"]], "村委会不负责发放。")
        refs[0]["quote"]="虚构引文"
        with self.assertRaisesRegex(ValueError,"引文"):
            check(self.out, draft)


if __name__ == "__main__":
    unittest.main()

from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
import shutil, sys, unittest
from openpyxl import load_workbook
from openpyxl.drawing.image import Image as XLImage
from PIL import Image as PILImage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import smart_excel_compare as sx

BASE = ROOT / "材料" / "excel"
ORIGINAL = BASE / "original_template.xlsx"
FILLED = BASE / "filled_candidate.xlsx"


class SmartExcelEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.assets = self.dir / "assets"

    def tearDown(self):
        self.tmp.cleanup()

    def mutate(self, fn, name):
        p = self.dir / name
        shutil.copy2(ORIGINAL, p)
        wb = load_workbook(p)
        fn(wb)
        wb.save(p)
        return p

    def run_pair(self, candidate):
        return sx.analyze_excel_pair(ORIGINAL, candidate, self.assets, "/api/smart/asset/test")

    def rule_ids(self, result):
        return {f["rule_id"] for f in result["findings"]}

    def test_identical_workbook_has_no_findings(self):
        r = sx.analyze_excel_pair(ORIGINAL, ORIGINAL, self.assets, "/api/smart/asset/test")
        self.assertEqual(r["kind"], "excel")
        self.assertEqual(r["status"], "no_configured_rule_violation")
        self.assertEqual(r["summary"]["template_sections"], 1)
        self.assertEqual(r["summary"]["matched_sections"], 1)
        self.assertEqual(r["summary"]["fill_count"], 0)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["sections"][0]["status"], "unchanged")
        self.assertEqual(r["sections"][0]["rows"][0]["type"], "sheet_row")

    def test_filled_candidate_is_review_not_critical(self):
        r = sx.analyze_excel_pair(ORIGINAL, FILLED, self.assets, "/api/smart/asset/test")
        self.assertEqual(r["status"], "review_required", r["findings"])
        self.assertEqual(r["summary"]["critical"], 0)
        self.assertGreaterEqual(r["summary"]["fill_count"], 4)
        ids = self.rule_ids(r)
        self.assertIn("MIXED_TEXT_FILLED", ids)
        self.assertIn("FILLED_CELL_STYLE_CHANGED", ids)
        self.assertIn("ROW_HEIGHT_CHANGED", ids)
        self.assertIn("IMAGE_ADDED", ids)
        rows = r["sections"][0]["rows"]
        row3 = next(x for x in rows if x.get("row") == 3)
        self.assertEqual(row3["cols"], 11)
        self.assertEqual(len(row3["col_weights"]), 11)
        f3b = next(c for c in row3["b_cells"] if c["coord"] == "F3")
        self.assertIn(f3b["kind"], ("fill", "review"))
        self.assertTrue(f3b["value"])

    def test_fixed_cell_tampering_is_critical(self):
        p = self.mutate(lambda wb: wb["报价表"].__setitem__("A1", "被篡改的标题"), "fixed.xlsx")
        r = self.run_pair(p)
        self.assertEqual(r["status"], "critical")
        self.assertIn("FIXED_CELL_CHANGED", self.rule_ids(r))
        self.assertTrue(any(f.get("location") == "A1" for f in r["findings"]))

    def test_formula_tampering_is_critical(self):
        p = self.mutate(lambda wb: wb["报价表"].__setitem__("H3", "=E3*G3"), "formula.xlsx")
        r = self.run_pair(p)
        self.assertEqual(r["status"], "critical")
        self.assertIn("FORMULA_CHANGED", self.rule_ids(r))
        self.assertTrue(any(f.get("location") == "H3" for f in r["findings"]))

    def test_protected_style_tampering_is_critical(self):
        def fn(wb):
            c = wb["报价表"]["A1"]
            c.font = c.font.copy(bold=not bool(c.font.bold))
        p = self.mutate(fn, "style.xlsx")
        r = self.run_pair(p)
        self.assertEqual(r["status"], "critical")
        self.assertIn("CELL_STYLE_CHANGED", self.rule_ids(r))

    def test_mixed_text_fixed_label_tampering_is_critical(self):
        def fn(wb):
            ws = wb["报价表"]
            ws["A5"] = ws["A5"].value.replace("投标人：", "投标代理人：", 1)
        p = self.mutate(fn, "label.xlsx")
        r = self.run_pair(p)
        self.assertEqual(r["status"], "critical")
        self.assertIn("FIXED_CELL_CHANGED", self.rule_ids(r))
        self.assertTrue(any(f.get("location") == "A5" for f in r["findings"]))

    def test_blank_cell_fill_is_allowed(self):
        p = self.mutate(lambda wb: wb["报价表"].__setitem__("F3", "测试品牌 / 测试型号"), "fill.xlsx")
        r = self.run_pair(p)
        self.assertNotEqual(r["status"], "critical")
        self.assertEqual(r["summary"]["fill_count"], 1)
        self.assertFalse(any(f["severity"] == "critical" for f in r["findings"]))

    def test_extra_sheet_reported_as_extra_section(self):
        p = self.mutate(lambda wb: wb.create_sheet("附加报价"), "extra.xlsx")
        r = self.run_pair(p)
        self.assertEqual(r["summary"]["extra_sections"], 1)
        self.assertIn("EXTRA_SHEET", self.rule_ids(r))
        extra = [s for s in r["sections"] if s["status"] == "extra"]
        self.assertEqual(len(extra), 1)
        self.assertEqual(extra[0]["title"], "附加报价")

    def test_missing_sheet_is_critical(self):
        template = self.dir / "template2.xlsx"
        shutil.copy2(ORIGINAL, template)
        wb = load_workbook(template)
        wb.create_sheet("必须提供表")["A1"] = "固定内容"
        wb.save(template)
        r = sx.analyze_excel_pair(template, ORIGINAL, self.assets, "/api/smart/asset/test")
        self.assertEqual(r["status"], "critical")
        self.assertIn("SHEET_MISSING", self.rule_ids(r))
        self.assertEqual(r["summary"]["missing_sections"], 1)
        missing = [s for s in r["sections"] if s["status"] == "missing"]
        self.assertEqual(missing[0]["title"], "必须提供表")

    def test_original_image_removed_is_critical(self):
        template = self.dir / "tmpl_img.xlsx"
        shutil.copy2(ORIGINAL, template)
        buf = BytesIO()
        PILImage.new("RGB", (30, 20), (180, 40, 40)).save(buf, format="PNG")
        buf.seek(0)
        wb = load_workbook(template)
        wb["报价表"].add_image(XLImage(buf), "C5")
        wb.save(template)
        r = sx.analyze_excel_pair(template, ORIGINAL, self.assets, "/api/smart/asset/test")
        self.assertEqual(r["status"], "critical")
        self.assertIn("ORIGINAL_IMAGE_REMOVED", self.rule_ids(r))


class SmartExcelApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "backend"))
        import importlib
        sys.modules.pop("app.main", None)
        cls.mod = importlib.import_module("app.main")
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        jobs = cls.enterClassContext(TemporaryDirectory())
        cls.enterClassContext(patch.object(cls.mod, "JOBS", Path(jobs) / "jobs"))
        cls.enterClassContext(patch.object(cls.mod, "AUTH_DB", Path(jobs) / "auth.sqlite3"))
        cls.client = cls.enterClassContext(TestClient(cls.mod.app))
        response = cls.client.post("/api/auth/register", json={"username": "tester", "password": "secret1"})
        assert response.status_code == 200, response.text

    def upload(self, endpoint, tender, bid, tender_name="template.xlsx", bid_name="bid.xlsx"):
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return self.client.post(endpoint, files={
            "tender_file": (tender_name, tender.read_bytes(), mime),
            "bid_file": (bid_name, bid.read_bytes(), mime),
        })

    def test_excel_detect_endpoint_and_reports(self):
        r = self.upload("/api/smart/excel-detect", ORIGINAL, FILLED)
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertEqual(data["result"]["kind"], "excel")
        self.assertEqual(data["result"]["status"], "review_required")
        self.assertEqual(self.client.get(data["report_url"]).status_code, 200)
        html = self.client.get(data["html_url"])
        self.assertEqual(html.status_code, 200)
        self.assertIn("工作表可视化对比", html.text)
        asset_urls = []
        for sec in data["result"]["sections"]:
            for row in sec["rows"]:
                asset_urls.extend((row.get("t_images") or []) + (row.get("b_images") or []))
        self.assertTrue(asset_urls)
        self.assertEqual(self.client.get(asset_urls[0]).status_code, 200)

    def test_excel_detect_rejects_docx(self):
        r = self.client.post("/api/smart/excel-detect", files={
            "tender_file": ("template.docx", b"x", "application/octet-stream"),
            "bid_file": ("bid.xlsx", b"x", "application/octet-stream"),
        })
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)

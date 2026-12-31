import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from backend.app import libreoffice as lo
from backend.app import main


class LibreOfficeDetectionTests(unittest.TestCase):
    def test_env_path_file_and_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "soffice.exe"
            exe.write_bytes(b"fake")
            with patch.dict(os.environ, {"LIBREOFFICE_PATH": str(exe)}):
                self.assertEqual(lo.find_libreoffice(), exe.resolve())
                status = lo.libreoffice_status()
                self.assertTrue(status["available"])
                self.assertEqual(status["path"], str(exe.resolve()))
            with patch.dict(os.environ, {"LIBREOFFICE_PATH": str(root)}):
                self.assertEqual(lo.find_libreoffice(), exe.resolve())

    def test_missing_libreoffice_message(self):
        with patch.dict(os.environ, {"LIBREOFFICE_PATH": ""}):
            with patch.object(lo, "_normalize_candidate", return_value=None):
                self.assertIsNone(lo.find_libreoffice())
                status = lo.libreoffice_status()
                self.assertFalse(status["available"])
                self.assertIn("LIBREOFFICE_PATH", status["message"])

    def test_convert_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(lo, "find_libreoffice", return_value=None):
                with self.assertRaises(lo.LibreOfficeUnavailableError) as ctx:
                    lo.render_pdf(Path(tmp) / "source.docx", Path(tmp) / "out")
                self.assertIn("LIBREOFFICE_PATH", str(ctx.exception))


class FakeProc:
    def __init__(self, result_code=0, stdout="", stderr="", timeout_times=0):
        self.pid = 4321
        self.returncode = None
        self._result_code = result_code
        self._stdout = stdout
        self._stderr = stderr
        self._timeout_times = timeout_times
        self.communicate_calls = 0

    def communicate(self, timeout=None):
        self.communicate_calls += 1
        if self._timeout_times > 0:
            self._timeout_times -= 1
            raise lo.subprocess.TimeoutExpired("cmd", timeout or 0)
        self.returncode = self._result_code
        return self._stdout, self._stderr

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9

    def terminate(self):
        self.returncode = -15


class LibreOfficeConvertTests(unittest.TestCase):
    def test_convert_success_command_and_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.docx"
            source.write_bytes(b"fake")
            out_dir = root / "out"
            captured = {}

            def fake_popen(cmd, **kwargs):
                captured["cmd"] = cmd
                captured["kwargs"] = kwargs
                out = Path(cmd[cmd.index("--outdir") + 1])
                out.mkdir(parents=True, exist_ok=True)
                (out / "source.pdf").write_bytes(b"test copy")
                return FakeProc(0)

            with patch.object(lo, "find_libreoffice", return_value=Path("C:/fake/soffice.exe")):
                with patch.object(lo.subprocess, "Popen", side_effect=fake_popen):
                    result = lo.render_pdf(source, out_dir)
            self.assertEqual(result, (out_dir / "source.pdf").resolve())
            self.assertTrue(result.is_file())
            cmd = captured["cmd"]
            self.assertIn("--headless", cmd)
            self.assertEqual(cmd[cmd.index("--convert-to") + 1], "pdf")
            self.assertTrue(any(arg.startswith("-env:UserInstallation=") for arg in cmd))

    def test_convert_failure_reports_detail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.xlsx"
            source.write_bytes(b"fake")
            fake = FakeProc(1, stderr="conversion failed detail")
            with patch.object(lo, "find_libreoffice", return_value=Path("C:/fake/soffice.exe")):
                with patch.object(lo.subprocess, "Popen", return_value=fake):
                    with self.assertRaises(lo.LibreOfficeConversionError) as ctx:
                        lo.render_pdf(source, root / "out")
                self.assertIn("conversion failed detail", str(ctx.exception))

    def test_convert_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.docx"
            source.write_bytes(b"fake")
            with patch.object(lo, "find_libreoffice", return_value=Path("C:/fake/soffice.exe")):
                with patch.object(lo.subprocess, "Popen", return_value=FakeProc(0, timeout_times=1000000)), \
                        patch.object(lo.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
                    with self.assertRaises(lo.LibreOfficeConversionError) as ctx:
                        lo.render_pdf(source, Path(tmp) / "out", timeout=0.05)
                self.assertIn("超时", str(ctx.exception))
                self.assertIn("LIBREOFFICE_TIMEOUT", str(ctx.exception))

    def test_render_timeout_can_be_configured(self):
        with patch.dict(os.environ, {"LIBREOFFICE_TIMEOUT": "3600"}):
            self.assertEqual(lo.configured_render_timeout(), 3600)
        with patch.dict(os.environ, {"LIBREOFFICE_TIMEOUT": ""}):
            self.assertEqual(lo.configured_render_timeout(), lo.DEFAULT_RENDER_TIMEOUT)

    def test_render_cancelled_terminates_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.docx"
            source.write_bytes(b"fake")
            proc = FakeProc(0, timeout_times=1000000)
            class Cancelled(Exception):
                pass
            calls = []
            def cancel():
                calls.append(1)
                if len(calls) > 1:
                    raise Cancelled()
            with patch.object(lo, "find_libreoffice", return_value=Path("C:/fake/soffice.exe")):
                with patch.object(lo.subprocess, "Popen", return_value=proc), \
                        patch.object(lo.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as kill_run:
                    with self.assertRaises(Cancelled):
                        lo.render_pdf(source, root / "out", cancel_check=cancel)
            self.assertGreater(len(calls), 1)
            if lo.sys.platform == "win32":
                self.assertTrue(kill_run.called)


class LibreOfficeApiTests(unittest.TestCase):
    def test_status_endpoint(self):
        with patch.object(main, "libreoffice_status", return_value={
            "available": False, "path": None, "message": "未检测到 LibreOffice"
        }):
            with TestClient(main.app) as client:
                response = client.get("/api/tools/libreoffice/status")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["available"])

class TrialTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        jobs = patch.object(main, "JOBS", self.root)
        jobs.start()
        self.addCleanup(jobs.stop)
        auth_db = patch.object(main, "AUTH_DB", self.root / "auth.sqlite3")
        auth_db.start()
        self.addCleanup(auth_db.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        response = self.client.post("/api/auth/register", json={"username": "tester", "password": "secret1"})
        self.assertEqual(response.status_code, 200, response.text)
        self.tenant_id = response.json()["user"]["id"]

    def excel(self, extra=None):
        from openpyxl import Workbook
        files = {}
        for field, value in (("tender_file", 10), ("bid_file", 11)):
            path = self.root / (field + ".xlsx")
            book = Workbook()
            book.active["A1"] = value
            book.active["B1"] = "=A1+1"
            book.active["D1"] = "固定列"
            if field == "bid_file":
                book.active["C1"] = "正常填写"
            book.save(path)
            files[field] = (path.name, path.read_bytes())
        return self.client.post("/api/smart/excel-detect", files=files, data={"trial":"true", **(extra or {})}).json()

    def test_job_progress_and_custom_id(self):
        import pymupdf
        job_id = self.client.post("/api/smart/jobs").json()["job_id"]
        self.assertRegex(job_id, r"^[a-f0-9]{12}$")
        seen = []

        def convert(source, target, **kwargs):
            state = main.read_state(self.tenant_id, job_id)
            seen.append((state.get("stage"), state.get("progress"), state.get("message")))
            target.mkdir(exist_ok=True)
            path = target / (source.stem + ".pdf")
            with pymupdf.open() as doc:
                doc.new_page().insert_text((40, 100), "Price: 100")
                doc.save(path)
            return path

        with patch.object(main, "render_pdf", side_effect=convert):
            data = self.excel({"job_id": job_id})
        self.assertEqual(data["job_id"], job_id)
        self.assertTrue(any(stage == "render" and 28 <= pct <= 68 for stage, pct, _ in seen))
        job = self.client.get(f"/api/smart/jobs/{job_id}").json()
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["progress"], 100)
        self.assertGreaterEqual(job["elapsed_seconds"], 0)
        self.assertEqual(self.client.get("/api/smart/jobs/000000000000").status_code, 404)

    def test_failure_preserves_original(self):
        with patch.object(main, "render_pdf", side_effect=lo.LibreOfficeError("<fail>")):
            data = self.excel()
        self.assertNotIn("trial_result", data)
        self.assertIn("tender_file.xlsx", data["result"]["trial"]["error"])
        self.assertIn("&lt;fail&gt;", self.client.get(data["html_url"]).text)
        self.assertEqual(self.client.get(data["report_url"]+"?trial=true").status_code, 404)

    def test_visual_report_and_pages(self):
        import pymupdf
        def convert(source, target, **kwargs):
            target.mkdir(exist_ok=True)
            path = target/(source.stem+".pdf")
            with pymupdf.open() as doc:
                page = doc.new_page()
                page.insert_text((40,100), "Price: 100" if source.stem=="tender" else "Price: 101")
                if source.stem == "bid":
                    page.draw_rect((100,300,200,400), fill=(1,0,0))
                doc.save(path)
            return path

        with patch.object(main, "render_pdf", side_effect=convert):
            data = self.excel()
        report = data["trial_result"]
        self.assertEqual(report, self.client.get(data["report_url"]+"?trial=true").json())
        self.assertEqual(data["result"]["trial"]["summary"], report["summary"])
        self.assertEqual(report["summary"]["paired"], 1)
        self.assertEqual({f["rule_id"] for f in report["findings"]}, {"text_changed","appearance"})
        self.assertTrue(all(f["left"] and f["right"] for f in report["findings"]))
        url = report["sections"][0]["right"]["url"]
        self.assertEqual(self.client.get(url).headers["content-type"], "image/png")
        self.assertEqual(self.client.get(url.replace("/1.png","/2.png")).status_code,404)
        self.assertIn("文字变化", self.client.get(data["html_url"]+"?trial=true").text)
        self.assertGreater(data["result"]["summary"]["fill_count"],0)

    def test_word_risk_pages_are_independent_and_scoped_to_volume(self):
        import pymupdf
        from backend.app.word_preview import build_preview, render_html
        paths = []
        for i, pages in enumerate([
            ["Cover", "Section Alpha", "Original clause", "Section Beta"],
            ["Changed clause"], ["Section Alpha", "Changed clause"],
        ]):
            path = self.root / f"{i}.pdf"
            with pymupdf.open() as doc:
                for text in pages:
                    doc.new_page().insert_text((50, 50), text)
                doc.save(path)
            paths.append(path)
        section = dict(id="a", title="Section Alpha", template_title="Section Alpha",
                       bid_title="Section Alpha", source_file="second.docx",
                       rows=[dict(t="Original clause", b="Changed clause")],
                       findings=[dict(message="<test>", row_index=0)])
        missing = dict(section, id="b", template_title="Section Beta", bid_title="",
                       source_file="", rows=[], findings=[dict(message="missing")])
        report = build_preview(paths, ["template.docx", "first.docx", "second.docx"],
                               "/pages", dict(sections=[section, missing]), lambda *_: None)
        changed, absent = report["sections"]
        self.assertEqual(changed["left"]["page"], 3)
        self.assertEqual(changed["right"]["document"], 2)
        self.assertEqual(changed["right"]["page"], 2)
        self.assertEqual(absent["left"]["page"], 4)
        self.assertIsNone(absent["right"])
        self.assertIn("&lt;test&gt;", render_html(report))

    def test_reordered_volumes_insert_and_identical_pages(self):
        import pymupdf
        from backend.app.page_compare import compare_pages, render_html
        paths = []
        a, b = "Commercial offer and guarantees", "Technical specifications and quantities"
        for i, lines in enumerate(((a,b), ("Cover",b), (a,))):
            path = self.root/f"{i}.pdf"
            with pymupdf.open() as doc:
                for text in lines:
                    doc.new_page().insert_text((55,100), text)
                doc.save(path)
            paths.append(path)
        report = compare_pages(paths, ["<test>", "1.docx", "2.docx"], "/pages")
        self.assertEqual([(s["right"]["file"],s["right"]["page"]) for s in report["sections"]],
                         [("2.docx",1),("1.docx",2),("1.docx",1)])
        self.assertEqual([f["rule_id"] for f in report["findings"]], ["extra"])
        self.assertIn("&lt;test&gt;",render_html(report))

    def test_printed_sheet_matches_cells_not_reading_order(self):
        import pymupdf
        from backend.app.page_compare import compare_pages
        paths = []
        for i in range(2):
            path = self.root/f"{i}.pdf"
            with pymupdf.open() as doc:
                p = doc.new_page(width=600, height=400)
                for x in (30,180,330,480,570):
                    p.draw_line((x+i,50),(x+i,220))
                for y in (50,90,220):
                    p.draw_line((30+i,y),(570+i,y))
                p.insert_text((40,70),"Test spreadsheet with four columns")
                p.insert_text((40,140),"Fixed value")
                if i:
                    p.insert_text((190,130),"New")
                    p.insert_text((190,150),"input")
                p.insert_text((340,140),"192.00" if i else "0.00")
                p.insert_text((490,140),"Fixed")
                doc.save(path)
            paths.append(path)
        result = compare_pages(paths,["template.xlsx","candidate.xlsx"],"/pages")
        values = [f for f in result["findings"] if f["rule_id"]=="cell_display"]
        self.assertEqual(len(values),1)
        self.assertGreater(values[0]["right"][0][0],55)
        self.assertEqual(sum(f["rule_id"]=="text_added" for f in result["findings"]),1)
        self.assertFalse(any(w>70 and h>25 for f in result["findings"] for x,y,w,h in f["right"]))
        self.assertFalse(compare_pages(paths[:1]*2,["a.xlsx","b.xlsx"],"/pages")["findings"])

    def test_graphic_and_occluded_text(self):
        from io import BytesIO
        from PIL import Image
        import pymupdf
        from backend.app.page_compare import compare_pages
        paths = []
        for i, color in enumerate(("red","blue")):
            path = self.root/f"{i}.pdf"
            image = BytesIO()
            Image.new("RGB",(60,60),color).save(image,"PNG")
            with pymupdf.open() as doc:
                page = doc.new_page()
                page.insert_text((50,100), "Fixed contract terms and conditions")
                page.insert_image((60,300,120,360),stream=image.getvalue())
                if i:
                    page.draw_rect((48,85,135,105),color=None,fill=(1,1,1))
                doc.save(path)
            paths.append(path)
        report = compare_pages(paths,["a","b"],"/pages")
        self.assertEqual({f["rule_id"] for f in report["findings"]},{"graphic","appearance"})
        for f in report["findings"]:
            self.assertEqual(f["left"], f["right"])
            self.assertTrue(all(0 <= v <= 100 for v in f["left"][0]))

    def test_word_without_headings_has_explicit_structure_failure(self):
        from io import BytesIO
        from docx import Document
        import pymupdf
        def convert(source, target, **kwargs):
            target.mkdir(exist_ok=True)
            path = target/(source.stem+".pdf")
            with pymupdf.open() as doc:
                doc.new_page().insert_text((55,100),"Plain text")
                doc.save(path)
            return path
        doc = Document()
        doc.add_paragraph("Plain text")
        raw = BytesIO()
        doc.save(raw)
        files = {k:(k+".docx",raw.getvalue()) for k in ("tender_file","bid_file")}
        with patch.object(main, "render_pdf", side_effect=convert):
            data = self.client.post("/api/smart/word-detect",files=files,data={"trial":"true"}).json()
        self.assertEqual(data["result"]["status"],"unavailable")
        self.assertTrue(data["result"]["error"])
        self.assertEqual(data["trial_result"]["sections"], [])
        self.assertEqual(len(data["trial_result"]["documents"]), 2)

    @unittest.skipUnless(lo.find_libreoffice(), "需要 LibreOffice")
    def test_real_excel(self):
        data = self.excel()
        self.assertNotIn("error", data["result"]["trial"])
        self.assertEqual(data["trial_result"]["summary"]["paired"], 1)
        self.assertTrue(data["trial_result"]["findings"])
        self.assertGreater(data["result"]["summary"]["critical"],0)

    @unittest.skipUnless(lo.find_libreoffice(), "需要 LibreOffice")
    def test_real_word_volumes(self):
        from docx import Document
        files = []
        for i, titles in enumerate([["一、商务投标函", "二、技术响应书"], ["一、商务投标函"], ["二、技术响应书"]]):
            doc = Document()
            if not i:
                doc.add_paragraph("第六章 投标文件格式")
            for title in titles:
                doc.add_paragraph(title)
                doc.add_paragraph("我方确认并遵守招标文件中的全部要求，承担相应责任，接受所有规定。")
            path = self.root / f"{i}.docx"
            doc.save(path)
            files.append(("bid_file" if i else "tender_file", (path.name, path.read_bytes())))
        data = self.client.post("/api/smart/word-detect", files=files, data={"trial":"true"}).json()
        self.assertNotIn("error", data["result"]["trial"])
        report = data["trial_result"]
        self.assertEqual(data["result"]["summary"]["matched_sections"], 2)
        self.assertEqual(report["summary"]["bid_pages"], 2)
        self.assertEqual({s["right"]["document"] for s in report["sections"]}, {1, 2})
        self.assertTrue(all(s["left"]["page"] == s["right"]["page"] == 1 for s in report["sections"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import main


class RedetectApiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.active = patch.object(main, "ACTIVE_JOBS", set())
        self.active.start()
        self.addCleanup(self.active.stop)
        self.cancelled = patch.object(main, "CANCELLED", set())
        self.cancelled.start()
        self.addCleanup(self.cancelled.stop)
        self.pending = patch.object(main, "PENDING_JOBS", {})
        self.pending.start()
        self.addCleanup(self.pending.stop)
        self.jobs = patch.object(main, "JOBS", self.root / "jobs")
        self.jobs.start()
        self.addCleanup(self.jobs.stop)
        auth_db = patch.object(main, "AUTH_DB", self.root / "auth.sqlite3")
        auth_db.start()
        self.addCleanup(auth_db.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        response = self.client.post("/api/auth/register", json={"username": "tester", "password": "secret1"})
        self.assertEqual(response.status_code, 200, response.text)
        self.tenant_id = response.json()["user"]["id"]

    def make_job(self, job_id, kind="docx", status="completed", trial=False):
        folder = self.root / "jobs" / self.tenant_id / job_id
        folder.mkdir(parents=True)
        now = time.time()
        if kind == "docx":
            (folder / "tender.docx").write_bytes(b"tender-source")
            (folder / "bid.docx").write_bytes(b"bid-one")
            (folder / "bid_2.docx").write_bytes(b"bid-two")
            state = {
                "job_id": job_id,
                "status": status,
                "tender_file": "模板.docx",
                "bid_file": "商务.docx、技术.docx",
                "bid_files": ["商务.docx", "技术.docx"],
                "overall_status": "review_required",
                "summary": {"critical": 1, "manual_review": 2},
                "started_at": now - 5,
                "updated_at": now,
                "created_at": now - 5,
                "finished_at": now,
            }
        else:
            (folder / "tender.xlsx").write_bytes(b"tender-book")
            (folder / "bid.xlsx").write_bytes(b"bid-book")
            state = {
                "job_id": job_id,
                "status": status,
                "tender_file": "模板.xlsx",
                "bid_file": "报价.xlsx",
                "overall_status": "pass",
                "summary": {"critical": 0, "manual_review": 0},
                "started_at": now - 5,
                "updated_at": now,
                "created_at": now - 5,
                "finished_at": now,
            }
        if status == "completed":
            (folder / "smart_report.json").write_text(
                json.dumps({"status": state["overall_status"], "summary": state["summary"]}),
                encoding="utf-8",
            )
        (folder / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        return folder

    def fake_compare(self, captured):
        def compare(tenant_id, job_id, sources, filenames, trial):
            folder = self.root / "jobs" / tenant_id / job_id
            captured.append({
                "tenant_id": tenant_id,
                "job_id": job_id,
                "sources": [Path(p).name for p in sources],
                "source_bytes": [Path(p).read_bytes() for p in sources],
                "filenames": list(filenames),
                "trial": trial,
            })
            result = {
                "status": "review_required",
                "tender_file": filenames[0],
                "bid_file": "、".join(filenames[1:]),
                "summary": {"critical": 0, "manual_review": 1},
                "sections": [],
            }
            (folder / "smart_report.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            if trial:
                trial_folder = folder / "trial"
                trial_folder.mkdir(exist_ok=True)
                (trial_folder / "smart_report.json").write_text("{}", encoding="utf-8")
                result["trial"] = {"mode": "visual", "summary": {}}
            return result, ({"kind": "visual"} if trial else None)
        return compare

    def test_word_redetect_copies_sources_and_keeps_original(self):
        source = self.make_job("aaaaaaaaaaaa", "docx")
        before = {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
        captured = []
        with patch.object(main, "compare_documents", side_effect=self.fake_compare(captured)), \
                patch.object(main, "libreoffice_status", return_value={"available": True, "path": "soffice"}):
            response = self.client.post("/api/smart/jobs/aaaaaaaaaaaa/redetect?trial=true")
        self.assertEqual(response.status_code, 200)
        new_id = response.json()["job_id"]
        self.assertRegex(new_id, r"^[a-f0-9]{12}$")
        self.assertNotEqual(new_id, "aaaaaaaaaaaa")
        self.assertEqual(len(captured), 1)
        job = captured[0]
        self.assertEqual(job["job_id"], new_id)
        self.assertEqual(job["sources"], ["tender.docx", "bid.docx", "bid_2.docx"])
        self.assertEqual(job["source_bytes"], [b"tender-source", b"bid-one", b"bid-two"])
        self.assertEqual(job["filenames"], ["模板.docx", "商务.docx", "技术.docx"])
        self.assertTrue(job["trial"])
        folder = self.root / "jobs" / self.tenant_id / new_id
        self.assertTrue((folder / "tender.docx").is_file())
        self.assertTrue((folder / "bid.docx").is_file())
        self.assertTrue((folder / "bid_2.docx").is_file())
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["overall_status"], "review_required")
        self.assertEqual(state["tender_file"], "模板.docx")
        self.assertEqual(state["bid_files"], ["商务.docx", "技术.docx"])
        self.assertEqual(state["redetect_of"], "aaaaaaaaaaaa")
        self.assertTrue(state["trial"])
        self.assertTrue((folder / "smart_report.json").is_file())
        self.assertTrue((folder / "trial" / "smart_report.json").is_file())
        self.assertEqual(self.client.get(f"/api/smart/report/{new_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/smart/report/{new_id}?trial=true").status_code, 200)
        self.assertEqual({p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}, before)

    def test_excel_redetect_uses_single_bid_and_requested_trial_flag(self):
        self.make_job("bbbbbbbbbbbb", "xlsx")
        captured = []
        with patch.object(main, "compare_documents", side_effect=self.fake_compare(captured)):
            response = self.client.post("/api/smart/jobs/bbbbbbbbbbbb/redetect?trial=false")
        self.assertEqual(response.status_code, 200)
        job = captured[0]
        self.assertEqual(job["sources"], ["tender.xlsx", "bid.xlsx"])
        self.assertEqual(job["source_bytes"], [b"tender-book", b"bid-book"])
        self.assertEqual(job["filenames"], ["模板.xlsx", "报价.xlsx"])
        self.assertFalse(job["trial"])
        state = json.loads((self.root / "jobs" / self.tenant_id / job["job_id"] / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["bid_file"], "报价.xlsx")
        self.assertEqual(state["redetect_of"], "bbbbbbbbbbbb")

    def test_wrong_bid_filename_in_state_is_rejected(self):
        folder = self.make_job("cccccccccccc", "xlsx")
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        state["bid_file"] = ""
        (folder / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        with patch.object(main, "compare_documents") as compare:
            response = self.client.post("/api/smart/jobs/cccccccccccc/redetect")
        self.assertEqual(response.status_code, 404)
        compare.assert_not_called()

    def test_rejects_missing_active_non_completed_and_unavailable_trial(self):
        self.assertEqual(self.client.post("/api/smart/jobs/000000000000/redetect").status_code, 404)
        self.assertEqual(self.client.post("/api/smart/jobs/not-a-job/redetect").status_code, 400)
        self.make_job("dddddddddddd", status="running")
        self.assertEqual(self.client.post("/api/smart/jobs/dddddddddddd/redetect").status_code, 409)
        self.make_job("eeeeeeeeeeee", status="completed")
        with patch.object(main, "ACTIVE_JOBS", {(self.tenant_id, "eeeeeeeeeeee")}):
            self.assertEqual(self.client.post("/api/smart/jobs/eeeeeeeeeeee/redetect").status_code, 409)
        self.make_job("ffffffffffff", status="completed")
        with patch.object(main, "libreoffice_status", return_value={"available": False, "message": "没有 LibreOffice"}):
            response = self.client.post("/api/smart/jobs/ffffffffffff/redetect?trial=true")
        self.assertEqual(response.status_code, 400)
        self.assertIn("LibreOffice", response.json()["detail"])

    def test_missing_original_file(self):
        folder = self.make_job("123456789abc", "docx")
        (folder / "bid_2.docx").unlink()
        with patch.object(main, "compare_documents") as compare:
            response = self.client.post("/api/smart/jobs/123456789abc/redetect")
        self.assertEqual(response.status_code, 404)
        compare.assert_not_called()

    def test_compare_failure_marks_new_job_failed_and_original_intact(self):
        source = self.make_job("abcdefabcdef", "xlsx")
        def fail(*args, **kwargs):
            raise ValueError("模拟比对失败")
        with patch.object(main, "compare_documents", side_effect=fail):
            response = self.client.post("/api/smart/jobs/abcdefabcdef/redetect")
        self.assertEqual(response.status_code, 200)
        new_id = response.json()["job_id"]
        state = json.loads((self.root / "jobs" / self.tenant_id / new_id / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["error"], "模拟比对失败")
        self.assertEqual(state["redetect_of"], "abcdefabcdef")
        self.assertTrue((source / "smart_report.json").is_file())
        self.assertNotIn((self.tenant_id, new_id), main.ACTIVE_JOBS)

    def test_rename_job_persists_custom_name_and_clears(self):
        folder = self.make_job("abababababab", "docx")
        response = self.client.post("/api/smart/jobs/abababababab/rename", json={"name": "  项目A   汇报  "})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["name"], "项目A 汇报")
        items = self.client.get("/api/smart/recent-jobs").json()["items"]
        self.assertEqual(items[0]["name"], "项目A 汇报")
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["name"], "项目A 汇报")
        main.write_state(self.tenant_id, "abababababab", {k: v for k, v in state.items() if k != "name"})
        self.assertEqual(json.loads((folder / "state.json").read_text(encoding="utf-8"))["name"], "项目A 汇报")
        response = self.client.post("/api/smart/jobs/abababababab/rename", json={"name": ""})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "")
        self.assertEqual(self.client.get("/api/smart/recent-jobs").json()["items"][0]["name"], "")
        self.assertEqual(self.client.post("/api/smart/jobs/abababababab/rename", json={"name": "x" * 81}).status_code, 400)
        self.assertEqual(self.client.post("/api/smart/jobs/000000000000/rename", json={"name": "x"}).status_code, 404)
        self.assertEqual(self.client.post("/api/smart/jobs/not-a-job/rename", json={"name": "x"}).status_code, 400)

    def test_redetect_excel_end_to_end(self):
        from openpyxl import Workbook
        files = {}
        for field, value in (("tender_file", "固定"), ("bid_file", "固定")):
            path = self.root / (field + ".xlsx")
            book = Workbook()
            book.active["A1"] = value
            book.active["B1"] = "=A1&\"尾\""
            if field == "bid_file":
                book.active["C1"] = "填写值"
            book.save(path)
            files[field] = (path.name, path.read_bytes())
        original = self.client.post("/api/smart/excel-detect", files=files).json()
        source_id = original["job_id"]
        response = self.client.post(f"/api/smart/jobs/{source_id}/redetect")
        self.assertEqual(response.status_code, 200)
        new_id = response.json()["job_id"]
        job = self.client.get(f"/api/smart/jobs/{new_id}").json()
        self.assertEqual(job["status"], "completed")
        state = json.loads((self.root / "jobs" / self.tenant_id / new_id / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["redetect_of"], source_id)
        self.assertEqual(state["tender_file"], "tender_file.xlsx")
        report = self.client.get(f"/api/smart/report/{new_id}").json()
        self.assertEqual(report["summary"], original["result"]["summary"])
        self.assertEqual(self.client.get(f"/api/smart/report/{new_id}/html").status_code, 200)
        recent = self.client.get("/api/smart/recent-jobs").json()["items"]
        self.assertEqual(recent[0]["job_id"], new_id)
        self.assertTrue((self.root / "jobs" / self.tenant_id / source_id / "smart_report.json").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)

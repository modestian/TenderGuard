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


class CancelJobTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("ACTIVE_JOBS", "CANCELLED"):
            patcher = patch.object(main, name, set())
            patcher.start()
            self.addCleanup(patcher.stop)
        pending = patch.object(main, "PENDING_JOBS", {})
        pending.start()
        self.addCleanup(pending.stop)
        jobs = patch.object(main, "JOBS", self.root / "jobs")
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

    def make_running_job(self, job_id="aaaaaaaaaaaa", sources_ready=True):
        folder = self.root / "jobs" / self.tenant_id / job_id
        folder.mkdir(parents=True)
        now = time.time()
        (folder / "tender.docx").write_bytes(b"tender-source")
        (folder / "bid.docx").write_bytes(b"bid-source")
        state = {
            "job_id": job_id, "status": "running", "stage": "structure", "progress": 40,
            "message": "正在比对", "tender_file": "模板.docx", "bid_file": "响应.docx",
            "bid_files": ["响应.docx"], "started_at": now - 2, "updated_at": now,
            "created_at": now - 2, "sources_ready": sources_ready,
        }
        (folder / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        (folder / "smart_report.json").write_text("{}", encoding="utf-8")
        main.ACTIVE_JOBS.add((self.tenant_id, job_id))
        return folder

    def recent_items(self):
        response = self.client.get("/api/smart/recent-jobs")
        self.assertEqual(response.status_code, 200)
        return response.json()["items"]

    def test_cancel_then_finalize_keeps_sources_and_history_actions(self):
        folder = self.make_running_job()
        response = self.client.post("/api/smart/jobs/aaaaaaaaaaaa/cancel")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertTrue(state["cancel_requested"])
        self.assertEqual(state["message"], "正在停止检测…")
        main.report_progress(self.tenant_id, "aaaaaaaaaaaa", 80, "继续比对", "structure")
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["message"], "正在停止检测…")
        main.finalize_cancelled_job(self.tenant_id, "aaaaaaaaaaaa")
        main.ACTIVE_JOBS.discard((self.tenant_id, "aaaaaaaaaaaa"))
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "cancelled")
        self.assertTrue((folder / "tender.docx").is_file())
        self.assertTrue((folder / "bid.docx").is_file())
        self.assertFalse((folder / "smart_report.json").exists())
        items = self.recent_items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["status"], "cancelled")
        self.assertEqual(items[0]["bid_file"], "响应.docx")
        deleted = self.client.delete("/api/smart/jobs/aaaaaaaaaaaa")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.recent_items(), [])

    def test_cancel_during_detection_keeps_record_for_continue(self):
        def fake_compare(tenant_id, job_id, sources, filenames, trial):
            main.cancel_smart_job(job_id, {"id": tenant_id})
            raise main.JobCancelled()

        files = {
            "tender_file": ("模板.docx", b"tender-source"),
            "bid_file": ("响应.docx", b"bid-source"),
        }
        with patch.object(main, "compare_documents", side_effect=fake_compare):
            response = self.client.post("/api/smart/word-detect", files=files)
        self.assertEqual(response.status_code, 409)
        folder = self.root / "jobs" / self.tenant_id
        folders = [p for p in folder.iterdir() if p.is_dir()]
        self.assertEqual(len(folders), 1)
        kept = folders[0]
        state = json.loads((kept / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "cancelled")
        self.assertTrue((kept / "tender.docx").is_file())
        self.assertTrue((kept / "bid.docx").is_file())
        self.assertEqual(main.ACTIVE_JOBS, set())
        items = self.recent_items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["status"], "cancelled")
        captured = []
        def fake_redetect(tenant_id, job_id, sources, filenames, trial):
            captured.append(list(filenames))
            result = {"status": "review_required", "tender_file": filenames[0],
                      "bid_file": filenames[1], "summary": {"critical": 0, "manual_review": 0}, "sections": []}
            out = self.root / "jobs" / tenant_id / job_id
            (out / "smart_report.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            return result, None
        with patch.object(main, "compare_documents", side_effect=fake_redetect):
            resumed = self.client.post(f"/api/smart/jobs/{kept.name}/redetect")
        self.assertEqual(resumed.status_code, 200, resumed.text)
        self.assertEqual(captured, [["模板.docx", "响应.docx"]])
        self.assertEqual(self.client.get(f"/api/smart/jobs/{kept.name}").json()["status"], "cancelled")

    def test_continue_cancelled_job_in_place(self):
        def fake_compare(tenant_id, job_id, sources, filenames, trial):
            main.cancel_smart_job(job_id, {"id": tenant_id})
            raise main.JobCancelled()

        files = {
            "tender_file": ("模板.docx", b"tender-source"),
            "bid_file": ("响应.docx", b"bid-source"),
        }
        with patch.object(main, "compare_documents", side_effect=fake_compare):
            response = self.client.post("/api/smart/word-detect", files=files, data={"trial": "true"})
        self.assertEqual(response.status_code, 409)
        folder = next(p for p in (self.root / "jobs" / self.tenant_id).iterdir() if p.is_dir())
        job_id = folder.name
        captured = []

        def fake_continue(tenant_id, new_job_id, sources, filenames, trial):
            captured.append((new_job_id, [Path(p).name for p in sources], list(filenames), trial))
            result = {"status": "review_required", "tender_file": filenames[0],
                      "bid_file": filenames[1], "summary": {"critical": 0, "manual_review": 0}, "sections": []}
            (self.root / "jobs" / tenant_id / new_job_id / "smart_report.json").write_text(
                json.dumps(result, ensure_ascii=False), encoding="utf-8")
            return result, None

        with patch.object(main, "compare_documents", side_effect=fake_continue), \
                patch.object(main, "libreoffice_status", return_value={"available": True, "path": "soffice"}):
            response = self.client.post(f"/api/smart/jobs/{job_id}/continue")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["job_id"], job_id)
        self.assertTrue(response.json()["trial"])
        self.assertEqual(captured, [(job_id, ["tender.docx", "bid.docx"], ["模板.docx", "响应.docx"], True)])
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state.get("redetect_of", ""), "")
        self.assertTrue((folder / "smart_report.json").is_file())
        self.assertEqual(main.ACTIVE_JOBS, set())
        items = self.recent_items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["job_id"], job_id)
        self.assertEqual(items[0]["status"], "review_required")
        self.assertEqual(self.client.post(f"/api/smart/jobs/{job_id}/continue").status_code, 409)

    def test_cancel_without_uploaded_sources_removes_folder(self):
        folder = self.make_running_job("bbbbbbbbbbbb", sources_ready=False)
        self.client.post("/api/smart/jobs/bbbbbbbbbbbb/cancel")
        main.finalize_cancelled_job(self.tenant_id, "bbbbbbbbbbbb")
        main.ACTIVE_JOBS.discard((self.tenant_id, "bbbbbbbbbbbb"))
        self.assertFalse(folder.exists())
        self.assertEqual(self.recent_items(), [])

    def test_cleanup_keeps_cancelled_records(self):
        folder = self.make_running_job("cccccccccccc")
        self.client.post("/api/smart/jobs/cccccccccccc/cancel")
        main.finalize_cancelled_job(self.tenant_id, "cccccccccccc")
        main.ACTIVE_JOBS.discard((self.tenant_id, "cccccccccccc"))
        main.cleanup_extra_jobs(self.tenant_id)
        self.assertTrue((folder / "state.json").is_file())


    def test_cancel_before_upload_keeps_stopped_record(self):
        job_id = self.client.post("/api/smart/jobs").json()["job_id"]
        response = self.client.post(f"/api/smart/jobs/{job_id}/cancel")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertTrue(response.json()["pending"])
        files = {
            "tender_file": ("模板.docx", b"tender-source"),
            "bid_file": ("响应.docx", b"bid-source"),
        }
        response = self.client.post("/api/smart/word-detect", files=files, data={"job_id": job_id})
        self.assertEqual(response.status_code, 409)
        folder = self.root / "jobs" / self.tenant_id / job_id
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "cancelled")
        self.assertTrue((folder / "tender.docx").is_file())
        self.assertTrue((folder / "bid.docx").is_file())
        self.assertEqual(main.ACTIVE_JOBS, set())
        items = self.recent_items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["status"], "cancelled")
        self.assertEqual(items[0]["job_id"], job_id)

    def test_cancel_unknown_job_still_404(self):
        self.assertEqual(self.client.post("/api/smart/jobs/000000000000/cancel").status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)

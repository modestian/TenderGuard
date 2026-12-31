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


class ReuseApiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, value in (
            ("ACTIVE_JOBS", set()),
            ("CANCELLED", set()),
            ("JOBS", self.root / "jobs"),
            ("AUTH_DB", self.root / "auth.sqlite3"),
        ):
            patcher = patch.object(main, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        response = self.client.post("/api/auth/register", json={"username": "tester", "password": "secret1"})
        self.assertEqual(response.status_code, 200, response.text)
        self.tenant_id = response.json()["user"]["id"]

    def fake_compare(self, calls):
        def compare(tenant_id, job_id, sources, filenames, trial):
            calls.append((job_id, [Path(p).name for p in sources], list(filenames), bool(trial)))
            folder = self.root / "jobs" / tenant_id / job_id
            result = {
                "status": "review_required",
                "tender_file": filenames[0],
                "bid_file": "、".join(filenames[1:]),
                "summary": {"critical": 0, "manual_review": 1},
                "sections": [],
            }
            (folder / "smart_report.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            visual = None
            if trial:
                trial_folder = folder / "trial"
                trial_folder.mkdir(exist_ok=True)
                (trial_folder / "smart_report.json").write_text(
                    json.dumps({"kind": "visual", "summary": {}}), encoding="utf-8")
                result["trial"] = {"mode": "visual", "summary": {}}
                visual = {"kind": "visual", "summary": {}}
            return result, visual
        return compare

    def upload(self, tender_name="模板.docx", tender_bytes=b"tender", bids=(("投标.docx", b"bid"),),
               trial=False, job_id=None):
        if job_id is None:
            job_id = self.client.post("/api/smart/jobs").json()["job_id"]
        data = {"job_id": job_id}
        if trial:
            data["trial"] = "true"
        files = [("tender_file", (tender_name, tender_bytes, "application/octet-stream"))]
        for name, content in bids:
            files.append(("bid_file", (name, content, "application/octet-stream")))
        response = self.client.post("/api/smart/word-detect", data=data, files=files)
        return response, job_id

    def make_legacy_job(self, job_id, finished_at, tender_bytes=b"tender", bid_bytes=b"bid", report=None):
        folder = self.root / "jobs" / self.tenant_id / job_id
        folder.mkdir(parents=True)
        (folder / "tender.docx").write_bytes(tender_bytes)
        (folder / "bid.docx").write_bytes(bid_bytes)
        state = {
            "job_id": job_id,
            "status": "completed",
            "tender_file": "模板.docx",
            "bid_file": "投标.docx",
            "bid_files": ["投标.docx"],
            "overall_status": "review_required",
            "summary": {"critical": 0, "manual_review": 1},
            "started_at": finished_at - 5,
            "updated_at": finished_at,
            "created_at": finished_at - 5,
            "finished_at": finished_at,
        }
        (folder / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        (folder / "smart_report.json").write_text(
            json.dumps(report or {"status": "review_required", "summary": state["summary"], "sections": []},
                       ensure_ascii=False), encoding="utf-8")
        return folder

    def test_reupload_reuses_completed_job_and_moves_it_to_newest(self):
        calls = []
        with patch.object(main, "compare_documents", side_effect=self.fake_compare(calls)):
            first, first_id = self.upload()
            self.assertEqual(first.status_code, 200, first.text)
            self.assertFalse(first.json().get("reused"))
            second, second_id = self.upload()
            self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(len(calls), 1)
        payload = second.json()
        self.assertTrue(payload["reused"])
        self.assertEqual(payload["job_id"], first_id)
        self.assertEqual(payload["result"], first.json()["result"])
        self.assertNotEqual(first_id, second_id)
        tenant_root = self.root / "jobs" / self.tenant_id
        self.assertTrue((tenant_root / first_id).is_dir())
        self.assertFalse((tenant_root / second_id).exists())
        state = json.loads((tenant_root / first_id / "state.json").read_text(encoding="utf-8"))
        self.assertGreater(state["last_used_at"], state["finished_at"])
        self.assertEqual(state["reuse_count"], 1)
        items = self.client.get("/api/smart/recent-jobs").json()["items"]
        self.assertEqual([item["job_id"] for item in items], [first_id])
        self.assertGreater(items[0]["last_used_at"], 0)

    def test_config_content_or_name_change_is_not_reused(self):
        calls = []
        with patch.object(main, "compare_documents", side_effect=self.fake_compare(calls)):
            first, first_id = self.upload()
            self.assertEqual(first.status_code, 200, first.text)
            toggled, _ = self.upload(trial=True)
            self.assertFalse(toggled.json().get("reused"))
            changed, _ = self.upload(bids=(("投标.docx", b"bid-changed"),))
            self.assertFalse(changed.json().get("reused"))
            renamed, _ = self.upload(bids=(("另一份.docx", b"bid"),))
            self.assertFalse(renamed.json().get("reused"))
        self.assertEqual(len(calls), 4)
        self.assertNotEqual(toggled.json()["job_id"], first_id)

    def test_legacy_job_is_backfilled_reused_and_protected_from_cleanup(self):
        now = time.time()
        legacy = self.make_legacy_job("aaaaaaaaaaaa", now - 500)
        for i in range(10):
            folder = self.make_legacy_job(f"{i:012x}", now - 400 + i, tender_bytes=b"other", bid_bytes=b"other")
            self.assertNotEqual(folder, legacy)
        calls = []
        with patch.object(main, "compare_documents", side_effect=self.fake_compare(calls)):
            response, new_id = self.upload()
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertTrue(payload["reused"])
        self.assertEqual(payload["job_id"], "aaaaaaaaaaaa")
        self.assertEqual(len(calls), 0)
        tenant_root = self.root / "jobs" / self.tenant_id
        self.assertFalse((tenant_root / new_id).exists())
        state = json.loads((legacy / "state.json").read_text(encoding="utf-8"))
        self.assertEqual([item["role"] for item in state["files_meta"]], ["tender", "bid"])
        self.assertGreater(state["last_used_at"], now)
        items = self.client.get("/api/smart/recent-jobs").json()["items"]
        self.assertEqual(len(items), 10)
        self.assertEqual(items[0]["job_id"], "aaaaaaaaaaaa")
        self.assertFalse((tenant_root / "000000000000").exists())

    def test_requested_trial_ignores_job_without_trial_artifact(self):
        now = time.time()
        folder = self.make_legacy_job("bbbbbbbbbbbb", now - 10)
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        state["trial"] = True
        (folder / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        calls = []
        with patch.object(main, "compare_documents", side_effect=self.fake_compare(calls)):
            response, _ = self.upload(trial=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json().get("reused"))
        self.assertEqual(len(calls), 1)

    def test_excel_reupload_reuses_job(self):
        calls = []
        with patch.object(main, "compare_documents", side_effect=self.fake_compare(calls)):
            files = [
                ("tender_file", ("模板.xlsx", b"tender-book", "application/octet-stream")),
                ("bid_file", ("报价.xlsx", b"bid-book", "application/octet-stream")),
            ]
            first = self.client.post("/api/smart/excel-detect", data={"job_id": "cccccccccccc"}, files=files)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertFalse(first.json().get("reused"))
            second = self.client.post("/api/smart/excel-detect", data={"job_id": "dddddddddddd"}, files=files)
            self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(len(calls), 1)
        self.assertTrue(second.json()["reused"])
        self.assertEqual(second.json()["job_id"], "cccccccccccc")
        self.assertFalse((self.root / "jobs" / self.tenant_id / "dddddddddddd").exists())


if __name__ == "__main__":
    unittest.main()

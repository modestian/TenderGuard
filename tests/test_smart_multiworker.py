import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import main

ROOT = Path(__file__).resolve().parents[1]


class MultiWorkerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("ACTIVE_JOBS", "CANCELLED"):
            patcher = patch.object(main, name, set())
            patcher.start()
            self.addCleanup(patcher.stop)
        jobs = patch.object(main, "JOBS", self.root / "jobs")
        jobs.start()
        self.addCleanup(jobs.stop)
        auth_db = patch.object(main, "AUTH_DB", self.root / "auth.sqlite3")
        auth_db.start()
        self.addCleanup(auth_db.stop)
        semaphore = patch.object(main, "DETECT_SEMAPHORE", threading.BoundedSemaphore(1))
        semaphore.start()
        self.addCleanup(semaphore.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        response = self.client.post("/api/auth/register", json={"username": "tester", "password": "secret1"})
        self.assertEqual(response.status_code, 200, response.text)
        self.tenant_id = response.json()["user"]["id"]

    def start_sleeper(self):
        proc = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(60)"])
        self.addCleanup(lambda: proc.wait(timeout=5))
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        return proc

    def child_env(self):
        env = os.environ.copy()
        env.update({
            "TEST_JOBS": str(self.root / "jobs"),
            "TEST_TENANT": self.tenant_id,
            "PYTHONPATH": str(ROOT),
        })
        return env

    def run_child(self, code, **extra_env):
        env = self.child_env()
        env.update(extra_env)
        result = subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def write_running_state(self, job_id, owner_pid=None, cancel_requested=False):
        folder = self.root / "jobs" / self.tenant_id / job_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "tender.docx").write_bytes(b"tender-source")
        (folder / "bid.docx").write_bytes(b"bid-source")
        now = time.time()
        state = {
            "job_id": job_id, "status": "running", "stage": "structure", "progress": 40,
            "message": "正在比对", "tender_file": "模板.docx", "bid_file": "响应.docx",
            "bid_files": ["响应.docx"], "started_at": now - 2, "updated_at": now,
            "created_at": now - 2, "sources_ready": True,
        }
        if owner_pid is not None:
            state["owner_pid"] = owner_pid
        if cancel_requested:
            state["cancel_requested"] = True
        (folder / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        return folder

    def test_jobs_guard_serializes_across_processes(self):
        marker = self.root / "marker.txt"
        code = (
            "import os, time\n"
            "from pathlib import Path\n"
            "from backend.app import main\n"
            "main.JOBS = Path(os.environ['TEST_JOBS'])\n"
            "marker = Path(os.environ['TEST_MARKER'])\n"
            "with main.jobs_guard():\n"
            "    marker.write_text('enter', encoding='utf-8')\n"
            "    time.sleep(0.6)\n"
            "    marker.write_text('exit', encoding='utf-8')\n"
        )
        env = self.child_env()
        env["TEST_MARKER"] = str(marker)
        child = subprocess.Popen([sys.executable, "-B", "-c", code], cwd=str(ROOT), env=env)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        deadline = time.time() + 10
        while not marker.exists() and time.time() < deadline:
            time.sleep(0.01)
        self.assertTrue(marker.exists(), "子进程未进入 jobs_guard")
        started = time.time()
        with main.jobs_guard():
            waited = time.time() - started
            marker_content = marker.read_text(encoding="utf-8")
        self.assertEqual(child.wait(timeout=10), 0)
        self.assertGreaterEqual(waited, 0.35)
        self.assertEqual(marker_content, "exit")

    def test_pending_job_owned_by_other_live_worker_blocks_delete_and_can_be_cancelled_across_workers(self):
        job_id = self.client.post("/api/smart/jobs").json()["job_id"]
        folder = self.root / "jobs" / self.tenant_id / job_id
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "pending")
        self.assertEqual(state["owner_pid"], os.getpid())
        sleeper = self.start_sleeper()
        state["owner_pid"] = sleeper.pid
        (folder / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.client.get("/api/smart/recent-jobs").json()["items"], [])
        self.assertEqual(self.client.delete(f"/api/smart/jobs/{job_id}").status_code, 409)
        cancel_code = (
            "import os\n"
            "from pathlib import Path\n"
            "from backend.app import main\n"
            "main.JOBS = Path(os.environ['TEST_JOBS'])\n"
            "main.CANCELLED = set()\n"
            "print(main.cancel_smart_job(os.environ['TEST_JOB'], {'id': os.environ['TEST_TENANT']}))\n"
        )
        out = self.run_child(cancel_code, TEST_JOB=job_id)
        self.assertIn("'ok': True", out)
        self.assertIn("'pending': True", out)
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertTrue(state["cancel_requested"])
        files = {
            "tender_file": ("模板.docx", b"tender-source"),
            "bid_file": ("响应.docx", b"bid-source"),
        }
        response = self.client.post("/api/smart/word-detect", files=files, data={"job_id": job_id})
        self.assertEqual(response.status_code, 409)
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "cancelled")
        self.assertTrue((folder / "tender.docx").is_file())
        self.assertTrue((folder / "bid.docx").is_file())
        items = self.client.get("/api/smart/recent-jobs").json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["job_id"], job_id)
        self.assertEqual(items[0]["status"], "cancelled")

    def test_running_job_owned_by_other_live_worker_is_active_and_dead_owner_is_cleaned(self):
        sleeper = self.start_sleeper()
        folder = self.write_running_state("aaaaaaaaaaaa", owner_pid=sleeper.pid)
        items = self.client.get("/api/smart/recent-jobs").json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["status"], "running")
        self.assertEqual(self.client.delete("/api/smart/jobs/aaaaaaaaaaaa").status_code, 409)
        self.assertEqual(self.client.post("/api/smart/jobs/aaaaaaaaaaaa/redetect").status_code, 409)
        self.assertTrue(main.is_job_active(self.tenant_id, "aaaaaaaaaaaa"))
        sleeper.kill()
        sleeper.wait(timeout=5)
        self.assertFalse(main.is_job_active(self.tenant_id, "aaaaaaaaaaaa"))
        self.assertEqual(self.client.get("/api/smart/recent-jobs").json()["items"], [])
        self.assertFalse(folder.exists())

    def test_pending_placeholder_cleanup_depends_on_owner_liveness(self):
        sleeper = self.start_sleeper()
        alive = self.root / "jobs" / self.tenant_id / "bbbbbbbbbbbb"
        dead = self.root / "jobs" / self.tenant_id / "cccccccccccc"
        for folder, owner in ((alive, sleeper.pid), (dead, 99999999)):
            folder.mkdir(parents=True)
            now = time.time()
            (folder / "state.json").write_text(json.dumps({
                "job_id": folder.name, "status": "pending", "owner_pid": owner,
                "created_at": now, "updated_at": now,
            }), encoding="utf-8")
        removed = main.cleanup_extra_jobs(self.tenant_id)
        self.assertEqual(removed, ["cccccccccccc"])
        self.assertTrue(alive.exists())
        self.assertFalse(dead.exists())

    def test_write_completed_state_respects_cross_worker_cancel(self):
        folder = self.write_running_state("dddddddddddd", owner_pid=os.getpid(), cancel_requested=True)
        with self.assertRaises(main.JobCancelled):
            main.write_completed_state(self.tenant_id, "dddddddddddd", {"status": "completed"})
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "running")
        self.assertTrue(state["cancel_requested"])

    def test_detection_semaphore_limits_concurrency_and_cancels_waiter(self):
        self.write_running_state("eeeeeeeeeeee", owner_pid=os.getpid())
        self.write_running_state("ffffffffffff", owner_pid=os.getpid())
        started = threading.Event()
        release = threading.Event()
        active = 0
        peak = 0
        lock = threading.Lock()
        errors = []

        def slow_compare(tenant_id, job_id, sources, filenames, trial):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            started.set()
            if job_id == "eeeeeeeeeeee":
                release.wait(timeout=5)
            with lock:
                active -= 1
            return {"status": "pass", "tender_file": "模板.docx", "bid_file": "响应.docx",
                    "summary": {"critical": 0, "manual_review": 0}, "sections": []}, None

        def run(job_id):
            sources = [self.root / "jobs" / self.tenant_id / job_id / "tender.docx",
                       self.root / "jobs" / self.tenant_id / job_id / "bid.docx"]
            try:
                main._run_compare_with_limit(self.tenant_id, job_id, sources, ["模板.docx", "响应.docx"], False)
            except Exception as exc:
                errors.append(exc)

        with patch.object(main, "compare_documents", side_effect=slow_compare):
            first = threading.Thread(target=run, args=("eeeeeeeeeeee",))
            first.start()
            self.assertTrue(started.wait(timeout=5))
            second = threading.Thread(target=run, args=("ffffffffffff",))
            second.start()
            deadline = time.time() + 5
            while time.time() < deadline:
                state = json.loads((self.root / "jobs" / self.tenant_id / "ffffffffffff" / "state.json").read_text(encoding="utf-8"))
                if state.get("stage") == "queued":
                    break
                time.sleep(0.02)
            self.assertEqual(state.get("stage"), "queued")
            self.assertIn("等待空闲检测资源", state.get("message", ""))
            response = self.client.post("/api/smart/jobs/ffffffffffff/cancel")
            self.assertEqual(response.status_code, 200)
            second.join(timeout=5)
            self.assertFalse(second.is_alive())
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], main.JobCancelled)
            release.set()
            first.join(timeout=5)
            self.assertFalse(first.is_alive())
            self.assertEqual(peak, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

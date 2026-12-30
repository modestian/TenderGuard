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


class AuthAndTenantTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.jobs = self.root / "jobs"
        self.auth_db = self.root / "auth.sqlite3"
        self.patches = [
            patch.object(main, "JOBS", self.jobs),
            patch.object(main, "AUTH_DB", self.auth_db),
            patch.object(main, "ACTIVE_JOBS", set()),
            patch.object(main, "CANCELLED", set()),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def client(self):
        context = TestClient(main.app)
        self.addCleanup(context.close)
        return context

    def register(self, client, username, password="secret1"):
        response = client.post("/api/auth/register", json={"username": username, "password": password})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["user"]

    def test_register_login_logout_and_duplicate_username(self):
        client = self.client()
        me = client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertFalse(me.json()["authenticated"])
        self.assertIsNone(me.json()["user"])

        response = client.post("/api/auth/register", json={"username": "Alice", "password": "secret1"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["authenticated"])
        self.assertEqual(response.json()["user"]["username"], "Alice")
        cookie = response.headers.get("set-cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("tender_session=", cookie)
        user = response.json()["user"]
        self.assertEqual(client.get("/api/auth/me").json()["user"], user)

        other = self.client()
        duplicate = other.post("/api/auth/register", json={"username": "alice", "password": "secret2"})
        self.assertEqual(duplicate.status_code, 409)
        self.assertIn("账号已存在", duplicate.json()["detail"])
        self.assertEqual(other.post("/api/auth/register", json={"username": "a", "password": "secret2"}).status_code, 400)
        self.assertEqual(other.post("/api/auth/register", json={"username": "bob", "password": "123"}).status_code, 400)

        self.assertEqual(other.post("/api/auth/login", json={"username": "Alice", "password": "wrong"}).status_code, 401)
        logged_in = other.post("/api/auth/login", json={"username": "alice", "password": "secret1"})
        self.assertEqual(logged_in.status_code, 200)
        self.assertEqual(logged_in.json()["user"], user)

        self.assertEqual(client.post("/api/auth/logout").status_code, 200)
        self.assertFalse(client.get("/api/auth/me").json()["authenticated"])
        self.assertEqual(client.get("/api/smart/recent-jobs").status_code, 401)
        self.assertEqual(other.get("/api/smart/recent-jobs").status_code, 200)

    def test_protected_endpoints_require_login(self):
        client = self.client()
        self.assertEqual(client.get("/api/health").status_code, 200)
        self.assertEqual(client.get("/api/tools/libreoffice/status").status_code, 200)
        job = "aaaaaaaaaaaa"
        checks = [
            ("post", "/api/smart/jobs", None),
            ("get", "/api/smart/recent-jobs", None),
            ("get", f"/api/smart/jobs/{job}", None),
            ("post", f"/api/smart/jobs/{job}/cancel", None),
            ("delete", f"/api/smart/jobs/{job}", None),
            ("post", f"/api/smart/jobs/{job}/redetect", None),
            ("get", f"/api/smart/report/{job}", None),
            ("get", f"/api/smart/report/{job}/html", None),
            ("get", f"/api/smart/asset/{job}/tender/x.png", None),
            ("get", f"/api/smart/trial/asset/{job}/tender/x.png", None),
            ("get", f"/api/smart/page/{job}/0/1.png", None),
        ]
        for method, url, payload in checks:
            response = getattr(client, method)(url) if payload is None else getattr(client, method)(url, json=payload)
            self.assertEqual(response.status_code, 401, f"{method.upper()} {url} -> {response.status_code} {response.text[:120]}")
        self.assertEqual(client.post("/api/smart/excel-detect", files={
            "tender_file": ("t.xlsx", b"x", "application/octet-stream"),
            "bid_file": ("b.xlsx", b"x", "application/octet-stream"),
        }).status_code, 401)
        self.assertEqual(client.post("/api/smart/word-detect", files={
            "tender_file": ("t.docx", b"x", "application/octet-stream"),
            "bid_file": ("b.docx", b"x", "application/octet-stream"),
        }).status_code, 401)

    def make_excel(self, name, value):
        from openpyxl import Workbook
        path = self.root / name
        book = Workbook()
        book.active["A1"] = "固定"
        book.active["B1"] = "=A1&\"尾\""
        book.active["C1"] = value
        book.save(path)
        return path

    def test_tenant_jobs_are_isolated_between_accounts(self):
        alice = self.client()
        bob = self.client()
        alice_user = self.register(alice, "alice")
        bob_user = self.register(bob, "bob")
        template = self.make_excel("template.xlsx", "")
        bid = self.make_excel("bid.xlsx", "填写")
        files = {
            "tender_file": (template.name, template.read_bytes()),
            "bid_file": (bid.name, bid.read_bytes()),
        }
        created = alice.post("/api/smart/excel-detect", files=files)
        self.assertEqual(created.status_code, 200, created.text[:300])
        job_id = created.json()["job_id"]
        self.assertTrue((self.jobs / alice_user["id"] / job_id / "smart_report.json").is_file())
        self.assertFalse((self.jobs / job_id).exists())

        self.assertEqual([item["job_id"] for item in alice.get("/api/smart/recent-jobs").json()["items"]], [job_id])
        self.assertEqual(bob.get("/api/smart/recent-jobs").json()["items"], [])
        for url in (
            f"/api/smart/report/{job_id}",
            f"/api/smart/report/{job_id}/html",
            f"/api/smart/jobs/{job_id}",
        ):
            self.assertEqual(alice.get(url).status_code, 200, url)
            self.assertEqual(bob.get(url).status_code, 404, url)
        self.assertEqual(bob.post(f"/api/smart/jobs/{job_id}/cancel").status_code, 404)
        self.assertEqual(bob.delete(f"/api/smart/jobs/{job_id}").status_code, 404)
        self.assertEqual(bob.post(f"/api/smart/jobs/{job_id}/redetect").status_code, 404)
        self.assertTrue((self.jobs / alice_user["id"] / job_id / "smart_report.json").is_file())

        asset_url = None
        for section in created.json()["result"]["sections"]:
            for row in section["rows"]:
                urls = (row.get("t_images") or []) + (row.get("b_images") or [])
                if urls:
                    asset_url = urls[0]
                    break
            if asset_url:
                break
        if asset_url:
            self.assertEqual(alice.get(asset_url).status_code, 200)
            self.assertEqual(bob.get(asset_url).status_code, 404)

        self.assertEqual(alice.delete(f"/api/smart/jobs/{job_id}").status_code, 200)
        self.assertNotEqual(bob_user["id"], alice_user["id"])
        self.assertFalse((self.jobs / alice_user["id"] / job_id).exists())


class AuthDbTests(unittest.TestCase):
    def test_duplicate_username_is_case_insensitive_and_sessions_expire(self):
        from backend.app import auth
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "auth.sqlite3"
            user = auth.register_user(db, "User.One", "secret1")
            with self.assertRaises(auth.UsernameTaken):
                auth.register_user(db, "user.one", "secret2")
            token = auth.create_session(db, user["id"])
            self.assertEqual(auth.get_session_user(db, token), user)
            auth.delete_session(db, token)
            self.assertIsNone(auth.get_session_user(db, token))
            self.assertIsNone(auth.authenticate_user(db, "User.One", "bad-password"))
            self.assertEqual(auth.authenticate_user(db, "user.one", "secret1"), user)


if __name__ == "__main__":
    unittest.main()

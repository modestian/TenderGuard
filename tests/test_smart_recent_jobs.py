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


class RecentJobsApiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def make_job(self, job_id, finished_at, status='completed', report=True):
        folder = self.root / job_id
        folder.mkdir()
        if report:
            (folder / 'smart_report.json').write_text('{}', encoding='utf-8')
        state = {
            'job_id': job_id,
            'status': status,
            'tender_file': f'{job_id}-template.docx',
            'bid_file': f'{job_id}-bid.docx',
            'bid_files': [f'{job_id}-bid.docx'],
            'overall_status': 'review_required',
            'summary': {'critical': 1, 'manual_review': 2},
            'started_at': finished_at - 5,
            'updated_at': finished_at,
            'created_at': finished_at - 5,
            'finished_at': finished_at,
        }
        (folder / 'state.json').write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
        return folder

    def test_recent_jobs_defaults_to_ten_and_cleans_extra(self):
        now = time.time()
        for i in range(12):
            self.make_job(f'{i:012x}', now - i)
        with patch.object(main, 'JOBS', self.root), patch.object(main, 'MAX_JOBS', 10), TestClient(main.app) as client:
            response = client.get('/api/smart/recent-jobs')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['items']), 10)
        self.assertEqual(data['items'][0]['job_id'], '000000000000')
        self.assertEqual(data['items'][-1]['job_id'], '000000000009')
        self.assertNotIn('retention_days', data)
        self.assertTrue((self.root / '000000000009').exists())
        self.assertFalse((self.root / '00000000000a').exists())
        self.assertFalse((self.root / '00000000000b').exists())

    def test_manual_delete(self):
        now = time.time()
        fresh = self.make_job('bbbbbbbbbbbb', now)
        with patch.object(main, 'JOBS', self.root), patch.object(main, 'MAX_JOBS', 10), TestClient(main.app) as client:
            data = client.get('/api/smart/recent-jobs').json()
            self.assertEqual([item['job_id'] for item in data['items']], ['bbbbbbbbbbbb'])
            response = client.delete('/api/smart/jobs/bbbbbbbbbbbb')
            self.assertEqual(response.status_code, 200)
            self.assertFalse(fresh.exists())
            self.assertEqual(client.delete('/api/smart/jobs/bbbbbbbbbbbb').status_code, 404)

    def test_stale_non_completed_jobs_removed_without_taking_history_slots(self):
        now = time.time()
        for i in range(10):
            self.make_job(f'{i:012x}', now - i)
        failed = self.make_job('dddddddddddd', now + 5, status='failed')
        stale = self.make_job('eeeeeeeeeeee', now + 6, status='running')
        with patch.object(main, 'JOBS', self.root), patch.object(main, 'MAX_JOBS', 10), TestClient(main.app) as client:
            data = client.get('/api/smart/recent-jobs').json()
        self.assertEqual(len(data['items']), 10)
        self.assertFalse(failed.exists())
        self.assertFalse(stale.exists())

    def test_active_job_listed_and_history_cleanup_deferred_until_finished(self):
        now = time.time()
        active = self.make_job('cccccccccccc', now + 5, status='running', report=False)
        for i in range(10):
            self.make_job(f'{i:012x}', now - i)
        with patch.object(main, 'JOBS', self.root), patch.object(main, 'MAX_JOBS', 10), patch.object(main, 'ACTIVE_JOBS', {'cccccccccccc'}), TestClient(main.app) as client:
            data = client.get('/api/smart/recent-jobs').json()
            ids = [item['job_id'] for item in data['items']]
            self.assertEqual(len(ids), 11)
            self.assertEqual(ids[0], 'cccccccccccc')
            self.assertEqual(data['items'][0]['status'], 'running')
            self.assertIn('000000000009', ids)
            self.assertTrue(active.exists())
            self.assertEqual(client.delete('/api/smart/jobs/cccccccccccc').status_code, 409)
            self.assertTrue(active.exists())
        (active / 'smart_report.json').write_text('{}', encoding='utf-8')
        state = json.loads((active / 'state.json').read_text(encoding='utf-8'))
        state.update(status='completed', overall_status='review_required', finished_at=now + 6, updated_at=now + 6)
        (active / 'state.json').write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
        with patch.object(main, 'JOBS', self.root), patch.object(main, 'MAX_JOBS', 10), patch.object(main, 'ACTIVE_JOBS', set()), TestClient(main.app) as client:
            data = client.get('/api/smart/recent-jobs').json()
            ids = [item['job_id'] for item in data['items']]
            self.assertEqual(len(ids), 10)
            self.assertEqual(ids[0], 'cccccccccccc')
            self.assertFalse((self.root / '000000000009').exists())
            self.assertTrue((self.root / '000000000008').exists())


if __name__ == '__main__':
    unittest.main()

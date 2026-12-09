"""Tests for tutti.workerstrip: the dashboard's read-only Workers strip."""
import unittest
from datetime import datetime, timezone

from tutti import workerstrip

NOW = 1_800_000_000.0


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def _cfg():
    return {
        'workers': {'cursor': {'kind': 'cli'}, 'agy': {'kind': 'cli'}, 'codex': {'kind': 'cli'}},
        'accounts': {'agy-pro': {'worker': 'agy'}, 'cursor': {'worker': 'cursor'}},
    }


class WorkerStripTests(unittest.TestCase):
    def test_counts_running_queued_and_recent_finished_with_rc(self):
        jobs = [
            {'kind': 'run', 'title': 'run cursor: fix tests', 'status': 'running', 'rc': None, 'ended': None, 'updated': _iso(NOW - 30)},
            {'kind': 'run', 'title': 'run cursor: lint', 'status': 'done', 'rc': 0, 'ended': _iso(NOW - 600), 'updated': _iso(NOW - 600)},
            {'kind': 'run', 'title': 'run cursor: docs', 'status': 'failed', 'rc': 2, 'ended': _iso(NOW - 120), 'updated': _iso(NOW - 120)},
            {'kind': 'run', 'title': 'run agy-pro: refactor', 'status': 'stalled', 'rc': None, 'ended': None, 'updated': _iso(NOW - 900)},
            {'kind': 'run', 'title': 'delegated run', 'worker': 'codex', 'status': 'ended', 'rc': None,
             'ended': None, 'updated': _iso(NOW - 100)},
        ]
        queue = {'groups': [{'project': 'demo', 'priority': 1, 'items': [
            {'kind': 'task', 'to': 'agy-pro'},
            {'kind': 'task', 'to': 'cursor'},
            {'kind': 'shard', 'to': 'cursor'},
            {'kind': 'scout', 'to': 'scout x'},
        ]}]}
        out = workerstrip.view(_cfg(), jobs, queue, now=NOW)
        self.assertEqual(out['window_minutes'], 60)
        self.assertIn('Claude subagents not included', out['note'])
        by = {r['worker']: r for r in out['items']}
        self.assertEqual(by['cursor'], {'worker': 'cursor', 'running': 1, 'queued': 1, 'finished': 2, 'rcs': [0, 2]})
        self.assertEqual(by['agy'], {'worker': 'agy', 'running': 1, 'queued': 1, 'finished': 0, 'rcs': []})
        self.assertEqual(by['codex'], {'worker': 'codex', 'running': 0, 'queued': 0, 'finished': 1, 'rcs': [None]})
        self.assertEqual(out['items'][0]['worker'], 'cursor')

    def test_ignores_old_finished_and_non_run_jobs(self):
        jobs = [
            {'kind': 'run', 'title': 'run cursor: old', 'status': 'done', 'rc': 0,
             'ended': _iso(NOW - 3601), 'updated': _iso(NOW - 3601)},
            {'kind': 'run', 'title': 'run cursor: bad-ts', 'status': 'done', 'rc': 0, 'ended': 'not-a-date', 'updated': None},
            {'kind': 'run', 'title': 'run cursor: future', 'status': 'done', 'rc': 0, 'ended': _iso(NOW + 60), 'updated': _iso(NOW + 60)},
            {'kind': 'quiet', 'title': 'run cursor: quiet', 'status': 'running', 'rc': None, 'ended': None, 'updated': _iso(NOW - 10)},
            {'kind': 'test', 'title': 'test run', 'status': 'failed', 'rc': 1, 'ended': _iso(NOW - 10), 'updated': _iso(NOW - 10)},
        ]
        queue = {'groups': [{'project': 'demo', 'priority': 1, 'items': [
            {'kind': 'task', 'to': 'no ladder step'},
            {'kind': 'task', 'to': ''},
        ]}]}
        out = workerstrip.view(_cfg(), jobs, queue, now=NOW)
        for row in out['items']:
            self.assertEqual((row['running'], row['queued'], row['finished'], row['rcs']), (0, 0, 0, []))

    def test_empty_state_returns_empty_items(self):
        out = workerstrip.view({}, [], None, now=NOW)
        self.assertEqual(out['items'], [])
        self.assertEqual(out['window_minutes'], 60)


if __name__ == '__main__':
    unittest.main()

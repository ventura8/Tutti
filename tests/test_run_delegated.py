"""run_delegated survives a run whose folder is gone (t257: FileNotFoundError crashed the command)."""
import contextlib
import io
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from tutti import cli, delegate


class RunDelegated(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = {'workers': {'w': {}}}
        self.a = SimpleNamespace(extra=[], bg=False, task='t', check=None, check_where=None, worker='w', files=[], repo='r', id=None,
                                 track=None, no_checks=True, discard=False, remote_track=None, account='acc')

    def run_with(self, r):
        d = os.path.join(self.tmp.name, 'gone', r['id'])
        paths = {'rc': os.path.join(d, 'rc'), 'log': os.path.join(d, 'log')}
        out, said = io.StringIO(), []
        with mock.patch.object(delegate, 'delegate', return_value=r), mock.patch.object(delegate, 'paths', return_value=paths), \
                mock.patch.object(delegate, 'log_run'), mock.patch.object(cli.backlog, 'load', return_value={}), \
                mock.patch.object(cli.backlog, 'with_tasks', side_effect=lambda t, _b: t), mock.patch.object(cli, 'say', said.append), \
                contextlib.redirect_stdout(out):
            rc = cli.run_delegated(self.cfg, self.a, [])
        return rc, out.getvalue(), said, paths

    def test_a_run_whose_folder_is_gone_writes_its_rc_and_prints_its_report(self):
        report = os.path.join(self.tmp.name, 'report.md')
        with open(report, 'w', encoding='utf8') as f:
            f.write('all good\n')
        rc, out, said, paths = self.run_with({'id': '1700000000-1', 'rc': 0, 'report': report})
        self.assertEqual((rc, out.strip(), said), (0, 'all good', []))
        with open(paths['rc'], encoding='utf8') as f:
            self.assertEqual(f.read(), '0\n')

    def test_a_missing_report_is_said_with_the_next_step_not_a_crash(self):
        rc, out, said, _ = self.run_with({'id': '1700000000-2', 'rc': 0, 'report': os.path.join(self.tmp.name, 'none.md')})
        self.assertEqual((rc, out), (1, ''))
        self.assertIn('is missing', said[0])
        self.assertIn('rerun the task', said[0])


if __name__ == '__main__':
    unittest.main()

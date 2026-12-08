"""t183: a CLI worker runs on another machine while this one is in use or quiet."""
import io
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from tutti import awayrun, config, routing, workers


def cfg_in(folder, **auto):
    raw = {'project': {'worktrees': folder, 'state': os.path.join(folder, 'state')},
           'machines': {'nuc': {'host': 'nuc.example', 'transport': 'ssh', 'root': '/w', 'slots': 1}},
           'workers': {'cursor': {'kind': 'cli', 'command': ['cursor-agent', '-p'], 'away_machines': ['nuc', 'nowhere']}}}
    if auto:
        raw['autopilot'] = auto
    return config.normalise(raw)


def UP(m):
    return routing.Probe(True)


def DOWN(m):
    return routing.Probe()


class TargetTest(unittest.TestCase):
    def test_in_use_here_goes_to_the_signed_in_machine(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = cfg_in(d)
            w = cfg['workers']['cursor']
            self.assertEqual(awayrun.target(cfg, w, lambda: 12.0, UP), ('nuc', 'in use'))
            self.assertEqual(awayrun.target(cfg, w, lambda: 3600.0, UP), (None, ''))   # nobody here: it runs here
            self.assertEqual(awayrun.target(cfg, w, lambda: None, UP), (None, ''))     # presence unknown: here
            self.assertEqual(awayrun.target(cfg, w, lambda: 12.0, DOWN), (None, ''))   # the other machine is down: here
            self.assertEqual(awayrun.target(cfg, {**w, 'away_machines': []}, lambda: 1.0, UP), (None, ''))

    def test_quiet_hours_here_go_away_too(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = cfg_in(d, quiet_hours=['00:00-23:59'])
            now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
            self.assertEqual(awayrun.target(cfg, cfg['workers']['cursor'], lambda: 9999.0, UP, now), ('nuc', 'quiet hours'))


class RunTest(unittest.TestCase):
    def test_the_copy_runs_the_cli_and_its_changes_come_back(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = cfg_in(d)
            wt = os.path.join(d, 'tutti-run-ap-t1')
            proc = mock.MagicMock()
            proc.__enter__.return_value = proc
            proc.returncode = 0
            calls = []
            with mock.patch.object(awayrun.remote, 'sync', side_effect=lambda *a: calls.append('sync')), \
                    mock.patch.object(awayrun.subprocess, 'Popen', return_value=proc) as popen, \
                    mock.patch.object(awayrun.subprocess, 'run', return_value=mock.Mock(returncode=0)) as back:
                out = io.StringIO()
                rc, lines = awayrun.run(cfg, 'cursor', 'nuc', ['cursor-agent', '-p', f'work in {wt}'], wt, out,
                                        lambda p, o, kept, w, t: kept.append('done') or False, None, None, 'in use')
            self.assertEqual((rc, lines, calls), (0, ['done'], ['sync']))
            sent = proc.stdin.write.call_args[0][0]
            self.assertIn('cd /w/cli-tutti-run-ap-t1', sent)
            self.assertIn("'work in /w/cli-tutti-run-ap-t1'", sent)   # the worktree path is the copy's there
            self.assertIn('ssh', popen.call_args[0][0][0])
            rsync = back.call_args[0][0]
            self.assertEqual(rsync[-1], f'{wt}/')
            self.assertIn('/.git', rsync)   # never the worktree's .git, .env or keys
            self.assertIn('.env', rsync)
            self.assertIn('runs on nuc (in use here)', out.getvalue())

    def test_changes_that_do_not_come_back_fail_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = cfg_in(d)
            proc = mock.MagicMock()
            proc.__enter__.return_value = proc
            proc.returncode = 0
            with mock.patch.object(awayrun.remote, 'sync'), mock.patch.object(awayrun.subprocess, 'Popen', return_value=proc), \
                    mock.patch.object(awayrun.subprocess, 'run', return_value=mock.Mock(returncode=23)):
                out = io.StringIO()
                rc, _ = awayrun.run(cfg, 'cursor', 'nuc', ['x'], d, out, lambda *a: False, None, None)
            self.assertEqual(rc, 23)
            self.assertIn('did not come back', out.getvalue())

    def test_workers_run_hands_the_run_to_the_away_machine(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = cfg_in(d)
            with mock.patch.object(workers.awayrun, 'target', return_value=('nuc', 'in use')), \
                    mock.patch.object(workers.awayrun, 'run', return_value=(0, ['ok'])) as away, \
                    mock.patch.object(workers.subprocess, 'Popen') as here:
                rc, lines = workers.run(cfg, 'cursor', 'do it', cwd=d, out=io.StringIO())
            self.assertEqual((rc, lines), (0, ['ok']))
            here.assert_not_called()
            self.assertEqual(away.call_args[0][2], 'nuc')

    def test_track_names_are_valid_remote_folders(self):
        self.assertEqual(awayrun.track_of('/a/b/my tree!/'), 'cli-my-tree-')
        awayrun.remote.require_track(awayrun.track_of('/x/' + 'y' * 200))


if __name__ == '__main__':
    unittest.main()

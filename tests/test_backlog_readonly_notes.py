"""`tutti backlog show` reads without starting any process, and every `--note` given with a backlog change is saved and said so."""
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from tutti import backlog, cli, config

TRACE = 'Traceback (most recent call last):\nFileNotFoundError: [Errno 2] No such file or directory: \'cursor-agent\''


def no_process(*_a, **_k):
    raise AssertionError('a read-only backlog command started a process')


class World(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        raw = {'project': {'worktrees': self.tmp.name, 'state': os.path.join(self.tmp.name, 'state')},
               'workers': {'cursor': {'kind': 'cli', 'command': ['cursor-agent', '-p', '{prompt}']}},
               'accounts': {}, 'autopilot': {'repos': {'app': {'path': self.tmp.name, 'check': 'true'}}}}
        path = os.path.join(self.tmp.name, 'tutti.config.json')
        with open(path, 'w', encoding='utf8') as f:
            json.dump(raw, f)
        self.cfg = config.load(path)
        with backlog.locked(self.cfg) as data:
            data['tasks'].append({'id': 't1', 'title': 'x', 'repo': 'app', 'size': 'S', 'status': 'queued', 'notes': [],
                                  'attempts': [{'at': 1700000000, 'step': 'cursor', 'ok': False, 'tail': TRACE}]})

    def tearDown(self):
        self.tmp.cleanup()

    def tutti(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.dict(os.environ, {'PATH': ''}), \
                mock.patch.object(subprocess, 'Popen', no_process), mock.patch.object(subprocess, 'run', no_process):
            rc = cli.main(['--config', self.cfg['_path'], 'backlog', *argv])
        return rc, out.getvalue(), err.getvalue()

    def notes(self):
        return backlog.find(backlog.load(self.cfg), 't1').get('notes')


class ShowIsReadOnly(World):
    def test_show_needs_no_worker_binary_and_starts_nothing(self):
        rc, out, _ = self.tutti('show', 't1')
        self.assertEqual(rc, 0)
        self.assertIn('id: t1', out)

    def test_a_stored_traceback_is_indented_under_its_attempt(self):
        _, out, _ = self.tutti('show', 't1')
        self.assertIn("tail (the end of that attempt's log, recorded then):", out)
        self.assertIn('   | Traceback (most recent call last):', out)
        self.assertFalse(any(line.startswith('Traceback') for line in out.splitlines()))


class NotesAreSaved(World):
    def test_note_is_saved_and_the_reply_says_so(self):
        rc, out, _ = self.tutti('note', 't1', '--note', 'progress A')
        self.assertEqual(rc, 0)
        self.assertIn('t1: queued (1 note saved, 1 in all)', out)
        self.assertEqual(self.notes(), ['progress A'])

    def test_note_with_another_action_is_kept_too(self):
        for action in ('priority', 'accept', 'done'):
            with self.subTest(action=action):
                if action == 'accept':
                    with backlog.locked(self.cfg) as data:
                        backlog.find(data, 't1')['status'] = 'candidate'
                argv = [action, 't1', *(['P1'] if action == 'priority' else []), '--note', f'with {action}']
                rc, out, _ = self.tutti(*argv)
                self.assertEqual(rc, 0)
                self.assertIn('note saved', out)
                self.assertIn(f'with {action}', self.notes())

    def test_note_on_a_running_task_is_kept(self):
        with backlog.locked(self.cfg) as data:
            backlog.find(data, 't1').update(status='running', run='r1')
        rc, out, _ = self.tutti('note', 't1', '--note', 'while it runs')
        self.assertEqual((rc, self.notes()), (0, ['while it runs']))
        self.assertIn('1 note saved', out)

    def test_an_empty_note_is_refused(self):
        rc, _, err = self.tutti('note', 't1', '--note', '  ')
        self.assertEqual(rc, 2)
        self.assertIn('give the progress with --note', err)
        self.assertEqual(self.notes(), [])


if __name__ == '__main__':
    unittest.main()

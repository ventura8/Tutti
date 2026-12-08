"""Quiet mode (tutti/quietmode.py) and GNOME Wayland idle detection (tutti/share.py): a person at the laptop is seen, Tutti's
own jobs are calmed or stopped by exact pid, commands are wrapped, `tutti quiet status` answers by exit code."""
import os
import shutil
import signal
import subprocess
import tempfile
import unittest
from types import SimpleNamespace

from tutti import quietmode, share


def runner(answers):
    def run(argv, **kw):
        for key, out in answers.items():
            if key in ' '.join(argv):
                return SimpleNamespace(returncode=0, stdout=out)
        return SimpleNamespace(returncode=1, stdout='')
    return run


SESSIONS = {'list-sessions': '2 1000 me seat0 6475 user tty2 no -\n',
            'show-session 2': 'Type=wayland\nIdleHint=no\nIdleSinceHint=0\nLockedHint=no\n'}


class IdleTest(unittest.TestCase):
    def setUp(self):
        real = shutil.which
        self.addCleanup(setattr, shutil, 'which', real)
        shutil.which = lambda n: '/usr/bin/' + n if n in ('gdbus', 'loginctl') else None

    def test_wayland_gnome_idle_read_from_mutter(self):
        run = runner({**SESSIONS, 'GetIdletime': '(uint64 42000,)\n'})
        self.assertEqual(share.idle_seconds(run), 42.0)

    def test_gnome_without_hint_and_no_mutter_is_unknown(self):
        self.assertIsNone(share.idle_seconds(runner(SESSIONS)))

    def test_locked_screen_reads_away(self):
        run = runner({**SESSIONS, 'show-session 2': 'Type=wayland\nLockedHint=yes\n', 'GetIdletime': '(uint64 1,)'})
        self.assertGreater(share.idle_seconds(run), 3600)
        self.assertTrue(share.screen_locked(run))

    def test_person_takes_the_whole_share(self):
        self.assertEqual(share.pct({}, None, None, idle_s=10)[0], 0)


class QuietTest(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        p = mock.patch('os.setpriority')
        p.start()
        self.addCleanup(p.stop)
        self.cfg = {'project': {'state': self.tmp}, 'machines': {'laptop': {'transport': 'local'}}}

    def test_status_person_and_memory(self):
        st = quietmode.status(self.cfg, lambda: 5.0, lambda: 2.0)
        self.assertTrue(st['quiet'] and st['person'] and st['low_memory'])
        free = quietmode.status(self.cfg, lambda: 3600.0, lambda: 9.0)
        self.assertFalse(free['quiet'])
        self.assertTrue(quietmode.status(self.cfg, lambda: None, lambda: 1.0)['low_memory'])

    def test_status_home_assistant_person_home_sets_quiet_and_person(self):
        doc = {'configured': True, 'item': {
            'roles': [{'role': 'home-automation-hub'}, {'role': 'presence-source'}],
            'overview': {'people': [{'name': 'Alex', 'home': True}, {'name': 'Sam', 'home': False}]},
        }}
        st = quietmode.status(self.cfg, lambda: 3600.0, lambda: 9.0, ha_fn=lambda c: doc, laptop_fn=lambda c: True)
        self.assertTrue(st['quiet'] and st['person'])
        self.assertEqual(st['home'], ['Alex'])
        self.assertTrue(any('Home Assistant' in r and 'Alex' in r for r in st['reasons']))

    def test_status_home_assistant_away_or_without_role_stays_free(self):
        cases = [
            {'configured': True, 'item': {
                'roles': [{'role': 'presence-source'}],
                'overview': {'people': [{'name': 'Alex', 'home': False}]},
            }},
            {'configured': True, 'item': {
                'roles': [{'role': 'home-automation-hub'}],
                'overview': {'people': [{'name': 'Alex', 'home': True}]},
            }},
            {'configured': False, 'item': None},
        ]
        for doc in cases:
            st = quietmode.status(self.cfg, lambda: 3600.0, lambda: 9.0, ha_fn=lambda c, d=doc: d, laptop_fn=lambda c: True)
            self.assertFalse(st['quiet'])
            self.assertFalse(st['person'])
            self.assertEqual(st['home'], [])

    def test_status_home_assistant_ignored_on_an_always_on_host(self):
        doc = {'configured': True, 'item': {'roles': [{'role': 'presence-source'}],
                                            'overview': {'people': [{'name': 'Alex', 'home': True}]}}}
        st = quietmode.status(self.cfg, lambda: 3600.0, lambda: 9.0, ha_fn=lambda c: doc, laptop_fn=lambda c: False)
        self.assertFalse(st['quiet'])
        self.assertEqual(st['home'], [])

    def test_home_assistant_is_asked_once_a_minute_and_only_when_configured(self):
        from unittest import mock
        doc = {'configured': True, 'item': {'roles': [{'role': 'presence-source'}],
                                            'overview': {'people': [{'name': 'Alex', 'home': True}]}}}
        quietmode._HA_CACHE.clear()
        self.addCleanup(quietmode._HA_CACHE.clear)
        with mock.patch('tutti.homeassistant.status', return_value=doc) as ask:
            self.assertEqual(quietmode.ha_home({}, laptop_fn=lambda c: True), [])
            cfg = {'home_assistant': {'url': 'http://ha.example:8123'}}
            self.assertEqual(quietmode.ha_home(cfg, laptop_fn=lambda c: True), ['Alex'])
            self.assertEqual(quietmode.ha_home(cfg, laptop_fn=lambda c: True), ['Alex'])
        ask.assert_called_once()

    def test_wrap_only_while_quiet(self):
        def which(n):
            return '/usr/bin/' + n
        self.assertEqual(quietmode.wrap(['make'], self.cfg, {'quiet': False}), ['make'])
        argv = quietmode.wrap(['make'], self.cfg, {'quiet': True}, which)
        self.assertEqual(argv[:3], ['systemd-run', '--user', '--scope'])
        self.assertIn('CPUQuota=200%', argv)
        self.assertEqual(argv[-1], 'make')

    def test_guard_stops_and_continues_exact_pids(self):
        sent = []

        def kill(pid, sig):
            sent.append((pid, sig))

        def run(*a, **k):
            return None
        st = {'quiet': True, 'person': True, 'low_memory': True}
        quietmode.guard_round(self.cfg, st, {101, 102}, kill, run, unload=lambda c: ['m'])
        self.assertEqual(sorted(sent), [(101, signal.SIGSTOP), (102, signal.SIGSTOP)])
        sent.clear()
        acts = quietmode.guard_round(self.cfg, {'quiet': False, 'person': False, 'low_memory': False}, {101, 102}, kill, run,
                                     unload=lambda c: [])
        self.assertEqual(sorted(sent), [(101, signal.SIGCONT), (102, signal.SIGCONT)])
        self.assertTrue(any('continued' in a for a in acts))

    def test_guard_stops_while_a_person_is_here_even_with_memory(self):
        sent = []

        def kill(pid, sig):
            sent.append((pid, sig))

        acts = quietmode.guard_round(self.cfg, {'quiet': True, 'person': True, 'low_memory': False}, {201}, kill,
                                     lambda *a, **k: None, unload=lambda c: [])
        self.assertEqual(sent, [(201, signal.SIGSTOP)])
        self.assertTrue(any('person' in a for a in acts))

    def test_guard_stops_on_low_memory_without_a_person(self):
        sent = []

        def kill(pid, sig):
            sent.append((pid, sig))

        acts = quietmode.guard_round(self.cfg, {'quiet': True, 'person': False, 'low_memory': True}, {202}, kill,
                                     lambda *a, **k: None, unload=lambda c: [])
        self.assertEqual(sent, [(202, signal.SIGSTOP)])
        self.assertTrue(any('low memory' in a for a in acts))

    def test_own_pids_include_work_queue_here_leases(self):
        import json
        with open(os.path.join(self.tmp, 'work-queue.json'), 'w', encoding='utf8') as f:
            json.dump({'leases': {'tutti-check': {'pid': os.getpid(), 'machine': 'here'}}}, f)
        self.assertIn(os.getpid(), quietmode.own_pids(self.cfg))

    def test_own_pids_follow_the_pid_file_tree(self):
        d = os.path.join(self.tmp, 'quiet')
        os.makedirs(d)
        child = subprocess.Popen(['sleep', '30'])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        with open(os.path.join(d, '1-1.log.pid'), 'w') as f:
            f.write(str(os.getpid()))
        self.assertIn(child.pid, quietmode.own_pids(self.cfg))
        with open(os.path.join(d, '1-1.log.rc'), 'w') as f:
            f.write('0')
        self.assertEqual(quietmode.own_pids(self.cfg), set())

    def test_own_pids_ignores_reused_pid_started_after_pid_file(self):
        import time
        d = os.path.join(self.tmp, 'quiet')
        os.makedirs(d)
        child = subprocess.Popen(['sleep', '30'])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        pid_file = os.path.join(d, 'old-1.log.pid')
        with open(pid_file, 'w', encoding='utf8') as f:
            f.write(str(child.pid))
        old = time.time() - 3600
        os.utime(pid_file, (old, old))
        self.assertNotIn(child.pid, quietmode.own_pids(self.cfg))

    def test_wait_free(self):
        seq = iter([True, False])
        ok = quietmode.wait_free(self.cfg, None, 1, lambda s: None, status_fn=lambda c: {'quiet': next(seq)})
        self.assertTrue(ok)
        self.assertFalse(quietmode.wait_free(self.cfg, 0, 1, lambda s: None, lambda: 5, lambda c: {'quiet': True}))


if __name__ == '__main__':
    unittest.main()

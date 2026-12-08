"""tutti/sleepwatch.py: logind's sleep and shutdown signals, the delay lock and the hand-over of running work (t106)."""
import io
import os
import shutil
import subprocess
import tempfile
import threading
import unittest

from tutti import sleepwatch


class FakeProc:
    def __init__(self, lines=()):
        self.stdout = io.StringIO(''.join(lines))
        self.ended = None
        self.terminated = False

    def poll(self):
        return self.ended

    def terminate(self):
        self.terminated = True
        self.ended = -15

    def wait(self, timeout=None):
        return self.ended


class ParseTest(unittest.TestCase):
    def test_sleep_and_shutdown_signals_are_read(self):
        self.assertEqual(sleepwatch.parse('/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (true,)'),
                         ('sleep', True))
        self.assertEqual(sleepwatch.parse('...PrepareForSleep (false,)'), ('sleep', False))
        self.assertEqual(sleepwatch.parse('...PrepareForShutdown (true,)'), ('shutdown', True))

    def test_other_lines_and_none_give_none(self):
        self.assertIsNone(sleepwatch.parse('...SessionNew (\'3\',)'))
        self.assertIsNone(sleepwatch.parse(None))
        self.assertIsNone(sleepwatch.parse('PrepareForSleep (maybe,)'))


class DelayTest(unittest.TestCase):
    def run_with(self, out=None, exc=None):
        def run(*a, **k):
            if exc:
                raise exc
            return subprocess.CompletedProcess(a, 0, stdout=out, stderr='')
        return sleepwatch.max_delay(run)

    def test_the_os_delay_less_a_second(self):
        self.assertAlmostEqual(self.run_with('t 10000000\n'), 9.0)

    def test_unreadable_falls_back_to_five_seconds(self):
        self.assertAlmostEqual(self.run_with(exc=OSError('no busctl')), 4.0)
        self.assertAlmostEqual(self.run_with('garbage'), 4.0)
        self.assertAlmostEqual(self.run_with(''), 4.0)
        self.assertAlmostEqual(self.run_with(exc=subprocess.TimeoutExpired('busctl', 2)), 4.0)

    def test_never_below_half_a_second(self):
        self.assertEqual(self.run_with('t 1000000'), 0.5)


class JobsTest(unittest.TestCase):
    def test_every_machine_device_and_worker(self):
        cfg = {'machines': {'nuc': {}}, 'devices': {'pixel': {}}, 'workers': {'cursor': {}, 'agy': {}}}
        self.assertEqual(sleepwatch.jobs(cfg), [('machine', 'nuc'), ('device', 'pixel'), ('worker', 'cursor'), ('worker', 'agy')])

    def test_empty_or_missing_sections(self):
        self.assertEqual(sleepwatch.jobs({'machines': None}), [])

    def test_busy_when_any_job_runs(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        cfg = {'project': {'state': tmp}, 'machines': {'nuc': {}}, 'workers': {'w': {}}}
        self.assertTrue(sleepwatch.busy(cfg, running=lambda d, k, n: [('log', 1)] if n == 'w' else []))
        self.assertFalse(sleepwatch.busy(cfg, running=lambda d, k, n: []))


class LockTest(unittest.TestCase):
    def test_inhibit_waits_on_the_tutti_process(self):
        argv = sleepwatch.inhibit_argv(1234)
        self.assertEqual(argv[0], 'systemd-inhibit')
        self.assertIn('--pid=1234', argv)
        self.assertIn(f'--pid={os.getpid()}', sleepwatch.inhibit_argv())

    def test_taken_once_while_busy_dropped_when_idle_and_taken_again(self):
        made = []

        def popen(argv, **kw):
            made.append(kw['env']['TUTTI_PROC_OWNER'])
            return FakeProc()
        lock = sleepwatch.Lock(popen)
        lock.follow(True)
        lock.follow(True)
        self.assertEqual(len(made), 1)
        first = lock.proc
        lock.follow(False)
        self.assertTrue(first.terminated)
        self.assertIsNone(lock.proc)
        lock.follow(True)
        self.assertEqual(len(made), 2)

    def test_a_lock_that_ended_on_its_own_is_taken_again(self):
        made = []
        lock = sleepwatch.Lock(lambda argv, **kw: made.append(1) or FakeProc())
        lock.take()
        lock.proc.ended = 0
        lock.take()
        self.assertEqual(len(made), 2)

    def test_drop_without_a_lock_or_with_a_failing_one_is_quiet(self):
        lock = sleepwatch.Lock(None)
        lock.drop()

        class Bad:
            def terminate(self):
                raise OSError('gone')
        lock.proc = Bad()
        lock.drop()
        self.assertIsNone(lock.proc)


class StopOneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.log = os.path.join(self.tmp, 'job.log')
        self.ended = []

    def stop(self, spec):
        orig = sleepwatch.handover.read_spec
        sleepwatch.handover.read_spec = lambda log: spec
        self.addCleanup(setattr, sleepwatch.handover, 'read_spec', orig)
        orig_wt = sleepwatch.handover.worktree_of
        sleepwatch.handover.worktree_of = lambda cfg, track: f'/wt/{track}'
        self.addCleanup(setattr, sleepwatch.handover, 'worktree_of', orig_wt)
        return sleepwatch.stop_one({}, self.log, 42, 'it sleeps', self.ended.append, lambda wt, track, rid: f'kept {wt}')

    def test_a_run_is_ended_with_143_and_its_work_kept(self):
        note = self.stop({'kind': 'run', 'track': 'fix-x', 'run_id': 'r1'})
        self.assertEqual(self.ended, [42])
        with open(self.log + '.rc', encoding='utf8') as f:
            self.assertEqual(f.read(), '143\n')
        with open(self.log + '.handoff', encoding='utf8') as f:
            self.assertIn('it sleeps', f.read())
        self.assertEqual(note['kind'], 'run')
        self.assertEqual(note['kept'], 'kept /wt/fix-x')

    def test_an_autopilot_run_is_not_noted_twice(self):
        self.assertIsNone(self.stop({'kind': 'run', 'track': sleepwatch.autopilot.TRACK_PREFIX + 't1'}))

    def test_a_test_job_starts_again_but_a_dispatch_shard_keeps_its_lease(self):
        self.assertEqual(self.stop({'kind': 'test', 'args': ['a'], 'track': 'ci'}),
                         {'kind': 'test', 'args': ['test', 'a'], 'track': 'ci'})
        self.assertIsNone(self.stop({'kind': 'test', 'track': 'dispatch-1'}))
        self.assertIsNone(self.stop({'kind': 'other'}))


class WatchTest(unittest.TestCase):
    def watch(self, lines, busy=True, down_fails=False):
        calls = []
        locks = []
        mon = FakeProc(lines)

        def popen(argv, **kw):
            if argv == sleepwatch.MONITOR:
                return mon
            p = FakeProc()
            locks.append(p)
            return p

        def down(cfg, what, budget):
            calls.append(('down', what, budget))
            if down_fails:
                raise RuntimeError('boom')
        stop = threading.Event()
        sleepwatch.watch({}, popen=popen, delay=lambda: 3.0, down=down, up=lambda cfg: calls.append(('up',)),
                         is_busy=lambda cfg: busy, stop=stop)
        return calls, locks, mon, stop

    def test_going_down_hands_over_then_lets_go_and_wake_takes_the_lock_again(self):
        calls, locks, mon, stop = self.watch(['noise\n', 'PrepareForSleep (true,)\n', 'PrepareForSleep (false,)\n'])
        self.assertEqual(calls, [('down', 'sleep', 3.0), ('up',)])
        self.assertTrue(locks[0].terminated)   # let go before the OS sleeps
        self.assertGreaterEqual(len(locks), 2)  # taken again on wake
        self.assertTrue(mon.terminated)
        self.assertTrue(stop.is_set())

    def test_a_failing_hand_over_still_lets_go_of_the_lock(self):
        calls, locks, _, _ = self.watch(['PrepareForShutdown (true,)\n'], down_fails=True)
        self.assertEqual(calls, [('down', 'shutdown', 3.0)])
        self.assertTrue(all(p.terminated for p in locks))

    def test_idle_never_takes_the_lock(self):
        _, locks, _, _ = self.watch(['PrepareForSleep (false,)\n'], busy=False)
        self.assertEqual(locks, [])


class StartTest(unittest.TestCase):
    def test_off_when_disabled_in_settings(self):
        orig = sleepwatch.presence.settings
        sleepwatch.presence.settings = lambda cfg: {'sleep_watch': False}
        self.addCleanup(setattr, sleepwatch.presence, 'settings', orig)
        self.assertIsNone(sleepwatch.start_in_background({}))


if __name__ == '__main__':
    unittest.main()

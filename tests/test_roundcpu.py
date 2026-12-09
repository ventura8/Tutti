"""t958: the dashboard round's CPU. The usage log is parsed incrementally, a reading time once, the model servers' answers
reused for a few seconds (refreshed behind the view), a scout's measured cost and a task's view steps worked out once."""
import json
import os
import tempfile
import threading
import unittest

from tutti import autopilot, local, pacing, scouts


def reading(i):
    return json.dumps({'at': f'2026-12-08T{i % 24:02d}:00:00+00:00', 'account': 'a', 'used': i}) + '\n'


class UsageLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'usage.jsonl')

    def write(self, text, mode='a'):
        with open(self.path, mode, encoding='utf8') as f:
            f.write(text)

    def test_only_new_lines_are_parsed_and_the_answer_matches_a_full_read(self):
        self.write(''.join(reading(i) for i in range(5)), 'w')
        self.assertEqual([e['used'] for e in pacing.read_log(self.path)], [0, 1, 2, 3, 4])
        offset = pacing._LOGS[self.path]['offset']
        self.write(reading(5) + '{"torn": ')   # a line still being written
        self.assertEqual([e['used'] for e in pacing.read_log(self.path)], [0, 1, 2, 3, 4, 5])
        self.assertGreater(pacing._LOGS[self.path]['offset'], offset)
        self.write('1}\n' + reading(6).rstrip('\n'))   # the torn line completed; the last has no newline yet but parses
        got = pacing.read_log(self.path)
        self.assertEqual(got[-2:], [{'torn': 1}, json.loads(reading(6))])
        from tutti import durable
        self.assertEqual(got, durable.read_jsonl(self.path))
        got.append('mine')   # each call gets its own list
        self.assertNotIn('mine', pacing.read_log(self.path))

    def test_a_replaced_or_cut_file_is_read_anew_and_a_missing_one_is_empty(self):
        self.write(''.join(reading(i) for i in range(4)), 'w')
        pacing.read_log(self.path)
        self.write(reading(9), 'w')   # cut (shorter)
        self.assertEqual([e['used'] for e in pacing.read_log(self.path)], [9])
        other = self.path + '.new'
        with open(other, 'w', encoding='utf8') as f:
            f.write(reading(7) + reading(8))
        os.replace(other, self.path)   # another inode
        self.assertEqual([e['used'] for e in pacing.read_log(self.path)], [7, 8])
        os.remove(self.path)
        self.assertEqual(pacing.read_log(self.path), [])

    def test_a_reading_time_is_parsed_once(self):
        before = pacing._parse_text.cache_info().hits
        a = pacing.parse_time('2026-12-08T10:00:00Z')
        self.assertIs(pacing.parse_time('2026-12-08T10:00:00Z'), a)
        self.assertGreater(pacing._parse_text.cache_info().hits, before)
        from datetime import datetime
        self.assertEqual(pacing.parse_time(datetime(2026, 12, 8, 10)), a)   # a datetime as before
        with self.assertRaises(ValueError):
            pacing.parse_time('not a time')


class ModelServers(unittest.TestCase):
    def setUp(self):
        local._ANSWERS.clear()
        local._ASKING.clear()

    def test_a_fresh_answer_is_reused_and_a_stale_one_served_while_one_thread_asks_again(self):
        t, asked, gate = [0.0], [], threading.Event()

        def get(host, path, timeout):
            asked.append(path)
            if len(asked) > 1:
                gate.wait(10)
            return {'n': len(asked)}

        def ask():
            return local.ollama_cached('h:1', '/api/ps', clock=lambda: t[0], get=get)
        self.assertEqual(ask(), {'n': 1})   # the first ask waits
        self.assertEqual(ask(), {'n': 1})
        self.assertEqual(len(asked), 1)   # fresh: reused
        t[0] += local.OLLAMA_TTL
        self.assertEqual([ask() for _ in range(3)], [{'n': 1}] * 3)   # stale: served at once, asked once behind it
        self.assertEqual(len(asked), 2)
        gate.set()
        for th in threading.enumerate():
            if th.name == 'tutti-ollama':
                th.join(10)
        self.assertEqual(ask(), {'n': 2})

    def test_a_server_that_is_down_is_remembered_too(self):
        asked = []

        def get(host, path, timeout):   # answers None, like a server that is down
            asked.append(1)
        self.assertIsNone(local.ollama_cached('h:2', '/api/ps', clock=lambda: 0.0, get=get))
        self.assertIsNone(local.ollama_cached('h:2', '/api/ps', clock=lambda: 0.0, get=get))
        self.assertEqual(len(asked), 1)


class Measured(unittest.TestCase):
    def test_a_scout_cost_is_worked_out_again_only_when_its_files_change(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = {'project': {'state': tmp.name}}
        log = os.path.join(tmp.name, 'usage.jsonl')
        with open(log, 'w', encoding='utf8') as f:
            f.write(reading(1))
        calls = []
        real = scouts._measure
        scouts._measure = lambda *a: calls.append(a) or {'pct': 1.0}
        self.addCleanup(setattr, scouts, '_measure', real)
        scouts.measured(cfg, 'grok', 'g', log, 2.0)
        got = scouts.measured(cfg, 'grok', 'g', log, 2.0)
        got['pct'] = 99   # the caller's copy
        self.assertEqual((len(calls), scouts.measured(cfg, 'grok', 'g', log, 2.0)['pct']), (1, 1.0))
        with open(log, 'a', encoding='utf8') as f:
            f.write(reading(2))
        scouts.measured(cfg, 'grok', 'g', log, 2.0)
        self.assertEqual(len(calls), 2)


class ViewSteps(unittest.TestCase):
    def test_the_same_task_gets_the_same_steps_until_it_changes_or_the_ttl_passes(self):
        calls, t = [], [0.0]
        real = autopilot.candidates
        autopilot.candidates = lambda cfg, task: calls.append(task['id']) or ['a', 'b']
        self.addCleanup(setattr, autopilot, 'candidates', real)
        autopilot._VIEW_STEPS.clear()
        cfg, task = {}, {'id': 't1', 'attempts': [], 'title': 'x'}

        def clock():
            return t[0]
        steps = autopilot.view_candidates(cfg, task, clock)
        steps.append('mine')
        self.assertEqual(autopilot.view_candidates(cfg, task, clock), ['a', 'b'])
        self.assertEqual(len(calls), 1)
        autopilot.view_candidates(cfg, {**task, 'attempts': [{'step': 'a', 'ok': False}]}, clock)   # changed: asked again
        t[0] += autopilot.VIEW_TTL
        autopilot.view_candidates(cfg, task, clock)
        self.assertEqual(len(calls), 3)


class Round2(unittest.TestCase):
    """t960: the warm round under 0.4 s: ended jobs, the Insights summary, the backlog and the scout questions reused."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_an_ended_job_is_read_again_only_when_its_files_change(self):
        from tutti import state
        log = os.path.join(self.tmp.name, '1796000000-42.log')
        with open(log, 'w', encoding='utf8') as f:
            f.write('working\n')
        with open(log + '.rc', 'w', encoding='utf8') as f:
            f.write('0')
        first = state.log_job(log, 'run', 1796000100.0, 600, lambda pid: False)
        seen = []
        real = state._log_job
        state._log_job = lambda *a: seen.append(a) or real(*a)
        self.addCleanup(setattr, state, '_log_job', real)
        later = state.log_job(log, 'run', 1796000200.0, 600, lambda pid: False)
        self.assertEqual((seen, later['status'], later['tail']), ([], first['status'], first['tail']))
        self.assertEqual(later['idle_seconds'] - first['idle_seconds'], 100)   # the clock still moves its idle time
        later['tail'] = []   # the caller's copy
        self.assertEqual(state.log_job(log, 'run', 1796000200.0, 600, lambda pid: False)['tail'], first['tail'])
        with open(log, 'a', encoding='utf8') as f:
            f.write('more\n')
        os.utime(log, (1796000300, 1796000300))
        self.assertIn('more', ' '.join(state.log_job(log, 'run', 1796000400.0, 600, lambda pid: False)['tail']))
        self.assertEqual(len(seen), 1)

    def test_insights_are_reused_for_a_minute_then_worked_out_behind_the_page(self):
        from tutti import dashtelemetry
        t, calls, gate = [0.0], [], threading.Event()

        def summary(events, days):
            calls.append(1)
            if len(calls) > 1:
                gate.wait(10)
            return {'n': len(calls)}
        real = dashtelemetry.insights.summary
        dashtelemetry.insights.summary = summary
        self.addCleanup(setattr, dashtelemetry.insights, 'summary', real)
        dashtelemetry._cache.pop(self.tmp.name, None)

        def ask():
            return dashtelemetry.cached_insights(self.tmp.name, clock=lambda: t[0])
        self.assertEqual(ask(), {'n': 1})
        with open(os.path.join(self.tmp.name, dashtelemetry.telemetry.EVENTS), 'a', encoding='utf8') as f:
            f.write('{}\n')   # the events file grows every round
        self.assertEqual((ask(), len(calls)), ({'n': 1}, 1))   # inside the minute: reused
        t[0] += dashtelemetry.INSIGHTS_TTL
        self.assertEqual([ask(), ask()], [{'n': 1}] * 2)   # older: served at once, worked out once behind it
        gate.set()
        for th in threading.enumerate():
            if th.name == 'tutti-insights':
                th.join(10)
        self.assertEqual((ask(), len(calls)), ({'n': 2}, 2))

    def test_the_views_share_one_parse_of_the_backlog_and_the_scout_questions_until_they_change(self):
        from tutti import backlog
        cfg = {'project': {'state': self.tmp.name}}
        with backlog.locked(cfg) as d:
            backlog.add(d, backlog.new_task('tutti', 'one'))
        a = backlog.load_shared(cfg)
        self.assertIs(backlog.load_shared(cfg), a)
        with backlog.locked(cfg) as d:
            backlog.add(d, backlog.new_task('tutti', 'two'))
        self.assertEqual(len(backlog.load_shared(cfg)['tasks']), 2)
        self.assertIsNot(backlog.load(cfg), backlog.load(cfg))   # load() stays a fresh copy for writers
        with scouts.locked(cfg) as d:
            d['requests'] = []
        s = scouts.load_shared(cfg)
        self.assertIs(scouts.load_shared(cfg), s)
        self.assertEqual(s['requests'], [])


if __name__ == '__main__':
    unittest.main()

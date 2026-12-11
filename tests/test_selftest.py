import json
import os
import shlex
import unittest
from unittest.mock import Mock, patch

import tmpdirs

from tutti import backlog, durable, selftest


class SelfTest(unittest.TestCase):
    def test_browser_only_forwards_same_origin_gets(self):
        base = 'http://127.0.0.1:4777'
        route = Mock()
        with patch.object(selftest, 'fetch_live') as fetch:
            for method, url in [('POST', base + '/api/restart'), ('GET', 'http://other.example/')]:
                with self.subTest(method=method, url=url):
                    route.request.method = method
                    route.request.url = url
                    selftest.browser_route(route, base, 'mock-permit')
            self.assertEqual(route.abort.call_count, 2)
            fetch.assert_not_called()
            route.request.method = 'GET'
            route.request.url = base + '/api/state'
            selftest.browser_route(route, base, 'mock-permit')
            fetch.assert_called_once()

    def test_runs_after_each_start_and_daily(self):
        first = {'started': 100, 'timestamp': 180}
        self.assertFalse(selftest.due(first, 200, 259))
        self.assertTrue(selftest.due(first, 200, 260))
        self.assertFalse(selftest.due(first, 100, 180 + selftest.EVERY - 1))
        self.assertTrue(selftest.due(first, 100, 180 + selftest.EVERY))

    def test_fenced_dashboard_does_not_start_a_browser(self):
        cfg = {'project': {'state': tmpdirs.mkdtemp()}}
        runner = selftest.Runner(100)
        with (
            patch.object(selftest.time, 'time', return_value=160),
            patch.object(selftest.failover, 'may_write', return_value=False),
            patch.object(selftest.threading, 'Thread') as thread,
        ):
            runner.tick(cfg, 'http://127.0.0.1:1', 'mock-permit')
        thread.assert_not_called()

    def test_scheduled_run_replaces_the_previous_start_result(self):
        folder = tmpdirs.mkdtemp()
        cfg = {'project': {'state': folder}}
        durable.dump_json(os.path.join(folder, selftest.FILE), {'started': 80, 'timestamp': 159})
        runner = selftest.Runner(100)
        checks = dict.fromkeys(selftest.CHECKS, True)

        def inline_thread(*, target, args, daemon):
            return Mock(start=lambda: target(*args))

        with (
            patch.object(selftest.time, 'time', return_value=160),
            patch.object(selftest.threading, 'Thread', side_effect=inline_thread),
            patch.object(selftest, 'run_browser', return_value=(checks, {})) as browser,
        ):
            runner.tick(cfg, 'http://127.0.0.1:1', 'mock-permit')
            runner.tick(cfg, 'http://127.0.0.1:1', 'mock-permit')
        browser.assert_called_once_with('http://127.0.0.1:1', 'mock-permit')
        self.assertEqual(selftest.load(cfg), {**selftest.result_for(checks, 160), 'started': 100})

    def test_failure_creates_a_replay_case_and_one_backlog_task(self):
        folder = tmpdirs.mkdtemp()
        cfg = {'project': {'state': folder}}
        checks = {'page': True, 'state': False}
        fixture = selftest.fixture_for('state', 503)
        with patch.object(selftest, 'run_browser', return_value=(checks, {'state': 503})):
            result = selftest.Runner.measure(cfg, 'http://127.0.0.1:1', '')
            with backlog.locked(cfg) as data:
                data['tasks'][0]['status'] = 'done'
            selftest.Runner.measure(cfg, 'http://127.0.0.1:1', '')
        self.assertEqual(result['status'], 'fail')
        self.assertEqual(result['missed'], [selftest.CHECKS['state']])
        with open(os.path.join(folder, 'selftest-fixtures', 'state-503.json'), encoding='utf8') as f:
            self.assertEqual(json.load(f), fixture)
        task, = backlog.load(cfg)['tasks']
        case, *_ = shlex.split(task['check'])
        self.assertEqual(case, f'TUTTI_SELFTEST_CASE={json.dumps(fixture)}')
        self.assertTrue(task['check'].endswith(selftest.FIX_CHECK))
        self.assertIn(json.dumps(fixture), task['notes'])

    def test_only_known_http_error_statuses_enter_the_fixture(self):
        failures = {}
        selftest.capture_status(failures, Mock(url='http://dashboard.example/api/state?private=example', status=503))
        selftest.capture_status(failures, Mock(url='http://dashboard.example/api/other', status=500))
        self.assertEqual(failures, {'state': 503})
        self.assertEqual(selftest.fixture_for('state', failures['state'])['http_status'], 503)
        self.assertNotIn('http_status', selftest.fixture_for('state', 'private diagnostic'))

    def test_pass_has_no_findings(self):
        cfg = {'project': {'state': tmpdirs.mkdtemp()}}
        checks = dict.fromkeys(selftest.CHECKS, True)
        with patch.object(selftest, 'run_browser', return_value=(checks, {})):
            result = selftest.Runner.measure(cfg, 'http://127.0.0.1:1', '')
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['missed'], [])
        self.assertEqual(backlog.load(cfg)['tasks'], [])

    def test_browser_setup_errors_are_not_persisted_verbatim(self):
        with patch.object(selftest, 'run_browser', side_effect=RuntimeError('private diagnostic')):
            result = selftest.Runner.measure({}, 'http://127.0.0.1:1', '')
        self.assertEqual(result['status'], 'unavailable')
        self.assertEqual(result['message'], selftest.UNAVAILABLE)

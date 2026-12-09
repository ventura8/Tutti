"""A queued task's expanded row (t237): everything the task has, bounded and scrubbed, read when the row opens."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from tutti import dashboard, delegate, taskdetail

TASK = {'id': 't7', 'repo': 'app', 'title': 'Fix the legend', 'size': 'M', 'source': 'mcp', 'status': 'queued', 'priority': 0,
        'added': 1794856046, 'scope': ['web/', 'docs/'], 'check': 'bash scripts/check.sh', 'worker': 'cursor', 'step': 'cursor',
        'pr': 'https://github.example/o/app/pull/4', 'branch': 'autopilot/t7',
        'criteria': ['The legend fits a phone.'],
        'notes': [f'note {i}' for i in range(12)] + ['token=ghp_' + 'a' * 36],
        'attempts': [{'at': 1794856100 + i, 'step': 'cursor', 'ok': i == 14, 'why': f'try {i}'} for i in range(15)]}


class Detail(unittest.TestCase):
    def test_everything_the_task_has_newest_attempts_first_bounded_and_scrubbed(self):
        d = taskdetail.detail(TASK)
        facts = dict(d['facts'])
        self.assertEqual(facts['Id'], 't7')
        self.assertEqual(facts['Priority'], '0')
        self.assertEqual(facts['Scope'], 'web/, docs/')
        from datetime import datetime, timezone

        from tutti import tz
        self.assertEqual(facts['Added'], tz.show(datetime.fromtimestamp(1794856046, timezone.utc)))   # local, with its offset
        self.assertIn('(UTC', facts['Added'])
        self.assertEqual(d['pr'], 'https://github.example/o/app/pull/4')
        self.assertEqual(d['criteria'], ['The legend fits a phone.'])
        self.assertEqual((len(d['notes']), d['notes_total']), (taskdetail.NOTES, 13))
        self.assertNotIn('a' * 36, ' '.join(d['notes']))
        self.assertEqual((len(d['attempts']), d['attempts_total']), (taskdetail.ATTEMPTS, 15))
        self.assertEqual((d['attempts'][0]['why'], d['attempts'][0]['ok']), ('try 14', True))

    def test_an_attempt_says_who_how_long_its_run_and_its_log_tail_cleaned(self):
        lines = '\n'.join(f'line {i}' for i in range(30))
        a = {'at': 1794856700, 'started': 1794856100, 'step': 'codex', 'worker': 'codex', 'model': 'gpt-5', 'ok': False,
             'class': 'environment', 'run': '1796-2', 'why': 'check failed',
             'tail': f'{lines}\n\x1b[38:2::255:0:0m\x1b[>4;1m\x1b[ q\x1b[31mtoken ghp_abcdefghijklmnop0123\x1b[0m\n'}
        got = taskdetail.attempts({'attempts': [a]})[0]
        self.assertEqual((got['who'], got['took'], got['run'], got['kind']), ('codex / gpt-5', '10 min', '1796-2', 'environment'))
        tail = got['tail'].splitlines()
        self.assertEqual(len(tail), taskdetail.TAIL_LINES)
        self.assertEqual(tail[0], 'line 19')
        self.assertNotIn('\x1b', got['tail'])
        self.assertNotIn('ghp_abcdefghijklmnop0123', got['tail'])

    def test_an_attempt_without_times_or_tail_falls_back_to_its_reason(self):
        got = taskdetail.attempts({'attempts': [{'ok': True, 'why': 'passed', 'started': 'x', 'at': 5},
                                                {'ok': False, 'at': 1, 'started': 9}]})
        self.assertEqual((got[0]['took'], got[0]['tail']), ('', ''))
        self.assertEqual((got[1]['took'], got[1]['tail']), ('', 'passed'))
        self.assertEqual(taskdetail._took({'at': 7300, 'started': 0}), '2.0 h')
        blank = taskdetail.attempts({'attempts': [{'ok': False, 'tail': '\x1b[0m\n  \n', 'why': 'no output'}]})[0]
        self.assertEqual(blank['tail'], 'no output')
        key = '-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----'
        leaked = taskdetail.attempts({'attempts': [{'ok': False, 'tail': f'before\n{key}\nafter'}]})[0]['tail']
        self.assertNotIn('MIIEvQIBADANBgkqhkiG9w0BAQEFAASC', leaked)
        self.assertIn('after', leaked)
        self.assertEqual(taskdetail._took({'at': 30, 'started': 0}), '30 s')

    def test_a_bare_task_shows_only_what_is_set_and_no_unsafe_link(self):
        self.assertIsNone(taskdetail.detail({'id': 't1', 'pr': 'https://user:ghp_' + 'a' * 36 + '@github.example/o/a/pull/1'})['pr'])
        d = taskdetail.detail({'id': 't1', 'title': 'x', 'pr': 'javascript:alert(1)', 'attempts': ['junk']})
        self.assertEqual(d['facts'], [['Id', 't1']])
        self.assertIsNone(d['pr'])
        self.assertEqual(d['attempts'], [])

    def test_who_runs_it_the_backups_and_why(self):
        from tutti import autopilot
        fresh = {'id': 't1', 'repo': 'app', 'attempts': []}
        with mock.patch.object(autopilot, 'candidates', return_value=['codex', 'agy']), \
                mock.patch.object(autopilot, 'worn_out', return_value={'cursor'}):
            r = taskdetail.runners({}, fresh)
            self.assertEqual((r['order'], r['skipped']), (['codex', 'agy'], ['cursor']))
            self.assertIn('a fresh task', r['why'])
            failed = {**fresh, 'attempts': [{'step': 'cursor', 'ok': False, 'why': 'stuck:\nno output'}], 'prefer': 'codex'}
            r = taskdetail.runners({}, failed)
            self.assertIn('its last attempt on cursor failed (stuck: no output): one step up the ladder; codex first', r['why'])
            r = taskdetail.runners({}, {**fresh, 'pin': 'worker:codex'})
            self.assertEqual((r['why'], r['skipped']), ('pinned to codex: only its accounts', []))
            r = taskdetail.runners({}, {**fresh, 'pin': None, 'attempts': [{'step': 'agy', 'ok': True}]})
            self.assertIn('its last attempt on agy passed', r['why'])
        with mock.patch.object(autopilot, 'candidates', side_effect=KeyError('repo')):
            r = taskdetail.runners({}, fresh)
        self.assertEqual(r['order'], [])
        self.assertIn('cannot be worked out', r['why'])

    def test_time_spent_time_left_and_credits_say_what_they_know(self):   # t237
        done = [{'repo': 'app', 'size': 'M', 'attempts': [{'ok': True, 'step': 'codex', 'started': 0, 'at': 600}]} for _ in range(3)]
        task = {'id': 't8', 'repo': 'app', 'size': 'M', 'status': 'running', 'step': 'codex', 'started': 1000,
                'attempts': [{'ok': False, 'started': 0, 'at': 90, 'run': 'r1'}, {'ok': False, 'run': 'r2'}, 'junk']}
        with tempfile.TemporaryDirectory() as d:
            cfg = {'project': {'state': d}}
            with open(os.path.join(d, delegate.RUN_LOG), 'w', encoding='utf8') as f:
                f.write('{"id": "r1", "credits": 2.5}\nnot json\n{"id": "r2", "credits": null}\n{"id": "x", "credits": 9}\n')
            lines = taskdetail.effort(cfg, task, [*done, task], now=1200)['lines']
        self.assertEqual(lines, ['90 s over 1 timed attempt', 'about 7 min left on codex (from 3 similar attempts)',
                                 '2.5 credits over 1 of 2 runs (the others did not report any)'])
        queued = {'id': 't9', 'repo': 'app', 'size': 'L', 'status': 'queued', 'attempts': []}
        lines = taskdetail.effort({}, queued, [queued], now=0)['lines']
        self.assertEqual(lines[0], 'no timed attempt yet')
        self.assertIn('no estimate yet', lines[1])
        self.assertEqual(lines[2], 'tokens and cost: its workers did not report any for its runs')
        self.assertIn('usually takes 10 min', taskdetail._eta_text({**task, 'status': 'queued', 'prefer': 'codex'}, done, 0))
        self.assertIn('longer than the usual', taskdetail._eta_text(task, done, 5000))
        self.assertEqual(taskdetail._eta_text({**task, 'status': 'done'}, done, 0), '')
        self.assertEqual(taskdetail._span(9000), '2.5 h')

    def test_the_route_answers_a_known_task_and_says_why_for_an_unknown_one(self):
        c = mock.Mock(cfg={})
        with mock.patch('tutti.backlog.load', return_value={'tasks': [TASK]}):
            code, body, *_ = dashboard.get(c, '/api/task/t7', 'tok', {})
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body)['id'], 't7')
            self.assertEqual(json.loads(body)['links'], ['Ready: nothing it depends on is open'])
            code, body, *_ = dashboard.get(c, '/api/board', 'tok', {})
            self.assertEqual([lane['name'] for lane in json.loads(body)['lanes']], ['Blocked', 'Ready', 'Grouped'])
            code, body, *_ = dashboard.get(c, '/api/task/t99', 'tok', {})
        self.assertEqual(code, 404)
        self.assertIn('no task "t99"', json.loads(body)['error'])

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_the_page_draws_facts_criteria_attempts_and_notes(self):
        with open(os.path.join(dashboard.WEB, 'queue.js'), encoding='utf8') as f:
            src = f.read()
        stub = ('function el(tag, attrs, ...kids) { return { tag, attrs: attrs || {}, kids: kids.flat() }; }\n'
                "function text(n) { return typeof n === 'string' ? n : n ? "
                "[(n.attrs || {}).text || '', ...(n.kids || []).map(text)].join(' ') : ''; }\n")
        d = {**taskdetail.detail(TASK), 'links': ['Depends on: t2 (queued)'],
             'runners': {'order': ['codex', 'agy'], 'skipped': ['cursor'], 'why': 'a fresh task'},
             'effort': {'lines': ['90 s over 1 timed attempt']}}
        js = f'{stub}\n{src}\nconsole.log(JSON.stringify(taskDetailNodes({json.dumps(d)}).map(text).join(" ")));'
        out = json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True).stdout)
        for part in ('Id t7', 'Pull request', 'Done when', 'The legend fits a phone.', 'Attempts (15, newest first)', 'try 14',
                     'Notes (8 of 13, newest last)', 'Dependencies', 'Depends on: t2',
                     'Who runs it', 'codex first, then agy', 'Not again: cursor', 'Log tail', 'Time and cost', '90 s over'):
            self.assertIn(part, out)


if __name__ == '__main__':
    unittest.main()

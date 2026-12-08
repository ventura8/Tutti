"""Unit tests for tutti/linear.py and tutti/linearsync.py (no network calls)."""
import argparse
import io
import json
import tempfile
import unittest

from tutti import backlog, linear, linearsync

STATES = [
    {'id': 'st-triage', 'name': 'Triage', 'type': 'triage'},
    {'id': 'st-todo', 'name': 'Todo', 'type': 'unstarted'},
    {'id': 'st-prog', 'name': 'In Progress', 'type': 'started'},
    {'id': 'st-rev', 'name': 'In Review', 'type': 'started'},
    {'id': 'st-done', 'name': 'Done', 'type': 'completed'},
    {'id': 'st-cancel', 'name': 'Canceled', 'type': 'canceled'},
]

PROJECTS = [
    {'id': 'proj-1', 'name': 'My App', 'slugId': 'P-EX-1'},
    {'id': 'proj-2', 'name': 'Other App', 'slugId': 'P-EX-2'},
]


class FakeLinearAPI:
    """In-memory Linear GraphQL fake for unit tests."""

    def __init__(self, issues_by_project=None):
        self.issues = {k: list(v) for k, v in (issues_by_project or {}).items()}
        self.calls = []
        self._seq = 100

    def __call__(self, method, url, headers, body=None, timeout=20):
        req = json.loads((body or b'{}').decode('utf8'))
        query = req.get('query') or ''
        variables = req.get('variables') or {}
        self.calls.append((query.strip().splitlines()[0], variables))
        if 'TeamContext' in query:
            return self._team(variables)
        if 'ProjectIssues' in query:
            return self._list_issues(variables)
        if 'CreateIssue' in query:
            return self._create_issue(variables)
        if 'UpdateIssue' in query:
            return self._update_issue(variables)
        return 400, {}, json.dumps({'errors': [{'message': 'unknown query'}]}).encode('utf8')

    def _ok(self, data):
        return 200, {'content-type': 'application/json'}, json.dumps({'data': data}).encode('utf8')

    def _team(self, variables):
        if variables.get('key') != 'EX':
            return self._ok({'teams': {'nodes': []}})
        node = {'id': 'team-1', 'key': 'EX', 'name': 'Example', 'states': {'nodes': STATES}, 'projects': {'nodes': PROJECTS}}
        return self._ok({'teams': {'nodes': [node]}})

    def _list_issues(self, variables):
        nodes = self.issues.get(variables.get('projectId'), [])
        return self._ok({'project': {'issues': {'nodes': nodes, 'pageInfo': {'hasNextPage': False, 'endCursor': None}}}})

    def _create_issue(self, variables):
        inp = variables['input']
        self._seq += 1
        state = next((s for s in STATES if s['id'] == inp.get('stateId')), STATES[1])
        issue = {
            'id': f'iss-{self._seq}',
            'identifier': f'EX-{self._seq}',
            'title': inp['title'],
            'description': inp.get('description') or '',
            'url': f'https://linear.app/example/issue/EX-{self._seq}',
            'updatedAt': '2026-12-01T10:00:00Z',
            'state': state,
        }
        self.issues.setdefault(inp['projectId'], []).append(issue)
        return self._ok({'issueCreate': {'success': True, 'issue': issue}})

    def _update_issue(self, variables):
        iid = variables['id']
        inp = variables['input']
        for items in self.issues.values():
            for issue in items:
                if issue['id'] == iid:
                    if 'title' in inp:
                        issue['title'] = inp['title']
                    if 'stateId' in inp:
                        issue['state'] = next((s for s in STATES if s['id'] == inp['stateId']), issue['state'])
                    return self._ok({'issueUpdate': {'success': True, 'issue': issue}})
        return self._ok({'issueUpdate': {'success': False, 'issue': None}})


def _cfg(state_dir, **overrides):
    lin = {'enabled': True, 'workspace': 'example', 'team': 'EX', 'projects': {'my-app': 'P-EX-1'}, 'state_map': {}}
    lin.update(overrides)
    return {'project': {'state': state_dir}, 'linear': lin}


class LinearClientTests(unittest.TestCase):
    def test_refuses_non_linear_url(self):
        with self.assertRaises(linear.LinearError):
            linear.urlopen_http('POST', 'https://evil.example/graphql', {})

    def test_missing_api_key_raises_clear_error(self):
        with self.assertRaises(linear.LinearError) as ctx:
            linear.graphql('query { viewer { id } }', api_key='', http=FakeLinearAPI())
        self.assertIn('TUTTI_LINEAR_KEY', str(ctx.exception))

    def test_http_401_and_graphql_errors(self):
        with self.assertRaises(linear.LinearError) as ctx401:
            linear.graphql('query {}', api_key='secret-val', http=lambda *a, **kw: (401, {}, b'{}'))
        self.assertIn('401', str(ctx401.exception))
        self.assertNotIn('secret-val', str(ctx401.exception))

        err_body = json.dumps({'errors': [{'message': 'boom'}]}).encode('utf8')
        with self.assertRaises(linear.LinearError) as ctxgql:
            linear.graphql('query {}', api_key='secret-val', http=lambda *a, **kw: (200, {}, err_body))
        self.assertIn('boom', str(ctxgql.exception))


class ConfigValidationTests(unittest.TestCase):
    def test_valid_and_invalid_linear_config(self):
        self.assertEqual(linearsync.errors({'linear': {'enabled': False}}), [])
        self.assertEqual(linearsync.errors({'linear': {'enabled': True, 'team': 'EX', 'projects': {'app': 'P-EX-1'}}}), [])
        errs = linearsync.errors({'linear': {'enabled': True, 'team': '', 'projects': {}, 'state_map': {'bogus': 'Todo'}}})
        self.assertTrue(any('linear.team' in e for e in errs))
        self.assertTrue(any('linear.projects' in e for e in errs))
        self.assertTrue(any('linear.state_map.bogus' in e for e in errs))
        self.assertTrue(linearsync.errors({'linear': 'not-a-dict'}))


class StatusMappingTests(unittest.TestCase):
    def test_round_trip_status_mapping(self):
        self.assertEqual(linearsync.status_to_linear_state('queued', STATES)['name'], 'Todo')
        self.assertEqual(linearsync.status_to_linear_state('review', STATES)['name'], 'In Review')
        self.assertEqual(linearsync.status_to_linear_state('done', STATES)['name'], 'Done')
        self.assertEqual(linearsync.linear_state_to_status(STATES[3]), 'review')
        self.assertEqual(linearsync.linear_state_to_status(STATES[4]), 'done')
        self.assertEqual(linearsync.linear_state_to_status(STATES[5]), 'dropped')

    def test_custom_state_map_override(self):
        custom = {'needs-person': 'Triage'}
        self.assertEqual(linearsync.status_to_linear_state('needs-person', STATES, custom)['name'], 'Triage')
        self.assertEqual(linearsync.linear_state_to_status(STATES[0], custom), 'needs-person')


class LinearCannotStartWork(unittest.TestCase):
    """Anyone in the Linear workspace can file an issue: it never queues work on the owner's machines by itself."""

    def test_a_todo_issue_lands_as_a_candidate(self):
        self.assertEqual(linearsync.safe_status(None, 'queued'), 'candidate')
        self.assertEqual(linearsync.safe_status(None, 'done'), 'done')

    def test_a_linear_state_never_moves_a_task_into_the_queue(self):
        self.assertEqual(linearsync.safe_status('candidate', 'running'), 'candidate')
        self.assertEqual(linearsync.safe_status('done', 'queued'), 'done')
        self.assertEqual(linearsync.safe_status('queued', 'review'), 'review')
        self.assertEqual(linearsync.safe_status('running', 'queued'), 'queued')


class TwoWaySyncTests(unittest.TestCase):
    def test_two_way_sync_creates_links_updates_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg(tmp)
            with backlog.locked(cfg) as data:
                backlog.add(data, backlog.new_task('my-app', 'Add dark mode'))
            remote_issue = {
                'id': 'iss-1',
                'identifier': 'EX-1',
                'title': 'Fix crash on startup',
                'url': 'https://linear.app/example/issue/EX-1',
                'updatedAt': '2026-12-01T09:00:00Z',
                'state': STATES[2],
            }
            api = FakeLinearAPI({'proj-1': [remote_issue]})

            # First sync: pushes local task to Linear, pulls Linear issue into backlog
            s1 = linearsync.sync(cfg, api_key='test-key', http=api, clock=lambda: 1796115600.0)
            self.assertEqual(len(s1['created_linear']), 1)
            self.assertEqual(len(s1['created_backlog']), 1)

            # Second sync with no changes: completely idempotent
            s2 = linearsync.sync(cfg, api_key='test-key', http=api, clock=lambda: 1796115700.0)
            self.assertEqual(s2, {'created_linear': [], 'updated_linear': [], 'created_backlog': [], 'updated_backlog': [], 'linked': []})

            # Linear issue updated later -> updates backlog task
            remote_issue['state'] = STATES[4]
            remote_issue['updatedAt'] = '2026-12-02T12:00:00Z'
            s3 = linearsync.sync(cfg, api_key='test-key', http=api, clock=lambda: 1796212800.0)
            self.assertEqual(len(s3['updated_backlog']), 1)
            tasks = backlog.load(cfg)['tasks']
            pulled = next(t for t in tasks if t['linear_id'] == 'iss-1')
            self.assertEqual(pulled['status'], 'done')

            # Local backlog task status updated -> updates Linear issue
            with backlog.locked(cfg) as data:
                local_task = next(t for t in data['tasks'] if t['title'] == 'Add dark mode')
                local_task['status'] = 'done'
            s4 = linearsync.sync(cfg, api_key='test-key', http=api, clock=lambda: 1796212900.0)
            self.assertEqual(len(s4['updated_linear']), 1)
            pushed = next(i for i in api.issues['proj-1'] if i['title'] == 'Add dark mode')
            self.assertEqual(pushed['state']['name'], 'Done')

    def test_dry_run_makes_no_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg(tmp)
            with backlog.locked(cfg) as data:
                backlog.add(data, backlog.new_task('my-app', 'Dry run item'))
            api = FakeLinearAPI({'proj-1': []})
            summary = linearsync.sync(cfg, dry_run=True, api_key='test-key', http=api)
            self.assertEqual(len(summary['created_linear']), 1)
            self.assertEqual(api.issues['proj-1'], [])
            self.assertNotIn('linear_id', backlog.load(cfg)['tasks'][0])

    def test_bad_repo_or_missing_team_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(linear.LinearError):
                linearsync.sync(_cfg(tmp, team=''), api_key='k', http=FakeLinearAPI())
            with self.assertRaises(linear.LinearError):
                linearsync.sync(_cfg(tmp), repos=['no-such-repo'], api_key='k', http=FakeLinearAPI())

    def test_cli_status_hides_key_and_sync_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg(tmp)
            out = io.StringIO()
            rc = linearsync.cmd(cfg, argparse.Namespace(action='status'), out=out, env={'TUTTI_LINEAR_KEY': 'super-secret'})
            self.assertEqual(rc, 0)
            self.assertIn('api key:   set', out.getvalue())
            self.assertNotIn('super-secret', out.getvalue())

            out2 = io.StringIO()
            api = FakeLinearAPI({'proj-1': []})
            args = argparse.Namespace(action='sync', repo='my-app', dry_run=True, json=True)
            rc2 = linearsync.cmd(cfg, args, out=out2, http=api, env={'TUTTI_LINEAR_KEY': 'super-secret'})
            self.assertEqual(rc2, 0)
            parsed = json.loads(out2.getvalue())
            self.assertIn('created_linear', parsed)

"""All household work through Tutti (docs/INTAKE.md): a session claims, notes, releases and completes tasks; leases a machine or
a device for a task; asks the owner on its task and gets it back; `tutti run claude` schedules Claude-only work under its pace;
the MCP tools map to those commands; the intake guard finds commits and leases no task explains; `tutti connect --repo` adds
the AGENTS.md section once. Nothing leaves the temp folder; no real machine, device or account is used."""
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from tutti import autopilot, backlog, claudework, cli, config, connect, intake, mcpserver, needs

T0 = 1_800_000_000.0


def git(cwd, *args, env=None):
    return subprocess.run(['git', '-C', cwd, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, 'app')
        os.makedirs(self.repo)

    def cfg(self):
        raw = {'project': {'state': os.path.join(self.tmp.name, 'state')},
               'machines': {'nuc': {'host': 'nuc.example', 'slots': 1}},
               'workers': {'cursor': {'kind': 'cli', 'command': ['cursor', '{prompt}']},
                           'claude': {'kind': 'cli', 'command': ['claude', '-p', '{prompt}']}},
               'accounts': {'cursor': {'worker': 'cursor'}, 'claude': {'worker': 'claude'}},
               'autopilot': {'accounts': ['cursor'], 'ladder': ['cursor'], 'repos': {'app': {'path': self.repo, 'check': 'true'}}}}
        cfg = config.normalise(raw)
        self.assertEqual(config.validate(cfg), [])
        cfg['_path'] = os.path.join(self.tmp.name, 'tutti.config.yaml')
        return cfg

    def cli(self, cfg, *argv):
        with mock.patch.object(config, 'load', return_value=cfg), mock.patch('sys.stdout'), mock.patch('sys.stderr'):
            return cli.main(list(argv))

    def task(self, cfg, tid='t1'):
        return backlog.find(backlog.load(cfg), tid)


class Sessions(Base):
    def test_task_priority_is_saved_and_invalid_values_leave_it_unchanged(self):
        cfg = self.cfg()
        self.assertEqual(self.cli(cfg, 'backlog', 'add', 'app', 'Fix it'), 0)
        self.assertEqual(self.cli(cfg, 'backlog', 'priority', 't1', 'P0'), 0)
        self.assertEqual(self.task(cfg)['priority'], 0)
        self.assertEqual(self.cli(cfg, 'backlog', 'priority', 't1', 'P9'), 2)
        self.assertEqual(self.task(cfg)['priority'], 0)

    def test_claim_note_release_and_done(self):
        cfg = self.cfg()
        self.assertEqual(self.cli(cfg, 'backlog', 'add', 'app', 'Fix the map legend'), 0)
        self.assertEqual(self.cli(cfg, 'backlog', 'claim', 't1', '--who', 'claude-map'), 0)
        t = self.task(cfg)
        self.assertEqual((t['status'], t['claimed_by']), ('claimed', 'claude-map'))
        self.assertEqual(autopilot.candidates(cfg, t), ['cursor'])   # still a task, but queued() leaves a claimed one alone
        self.assertEqual(backlog.queued(backlog.load(cfg)), [])
        self.assertEqual(self.cli(cfg, 'backlog', 'note', 't1', '--note', 'legend moved'), 0)
        self.assertIn('legend moved', self.task(cfg)['notes'])
        self.assertEqual(self.cli(cfg, 'backlog', 'release', 't1', '--who', 'claude-map'), 0)
        self.assertEqual(self.task(cfg)['status'], 'queued')
        self.assertEqual(self.cli(cfg, 'backlog', 'done', 't1'), 0)
        self.assertEqual(self.task(cfg)['status'], 'done')
        self.assertTrue(self.task(cfg)['closed_at'])

    def test_bad_claims_are_refused_with_the_fix(self):
        cfg = self.cfg()
        self.cli(cfg, 'backlog', 'add', 'app', 'Fix it')
        with mock.patch.dict(os.environ, {'TUTTI_SESSION': ''}):
            self.assertEqual(self.cli(cfg, 'backlog', 'claim', 't1'), 2)   # no --who
        self.cli(cfg, 'backlog', 'claim', 't1', '--who', 'a')
        self.assertEqual(self.cli(cfg, 'backlog', 'claim', 't1', '--who', 'b'), 2)   # someone else's
        self.assertEqual(self.cli(cfg, 'backlog', 'release', 't1', '--who', 'b'), 2)   # only the claimer releases
        self.cli(cfg, 'backlog', 'add', 'app', 'Fix it')   # the same title while claimed is no new task
        self.assertEqual(len(backlog.load(cfg)['tasks']), 1)
        self.cli(cfg, 'backlog', 'add', 'app', 'Parked one')
        with backlog.locked(cfg) as data:
            data['tasks'][1]['status'] = 'needs-person'
        self.assertEqual(self.cli(cfg, 'backlog', 'claim', 't2', '--who', 'a'), 2)   # answer it first
        self.assertEqual(self.cli(cfg, 'backlog', 'note', 't1'), 2)   # no --note
        self.cli(cfg, 'backlog', 'done', 't1', '--who', 'a')
        self.assertEqual(self.cli(cfg, 'backlog', 'claim', 't1', '--who', 'a'), 2)   # not open
        self.assertEqual(self.cli(cfg, 'backlog', 'release', 't1', '--who', 'a'), 2)   # not claimed

    def test_done_over_another_sessions_claim_needs_force_and_a_reason(self):
        cfg = self.cfg()
        self.cli(cfg, 'backlog', 'add', 'app', 'Fix it')
        self.cli(cfg, 'backlog', 'claim', 't1', '--who', 'a')
        with mock.patch.dict(os.environ, {'TUTTI_SESSION': ''}):
            self.assertEqual(self.cli(cfg, 'backlog', 'done', 't1'), 2)   # no --who
        self.assertEqual(self.cli(cfg, 'backlog', 'done', 't1', '--who', 'b'), 2)
        self.assertEqual(self.cli(cfg, 'backlog', 'rm', 't1', '--who', 'b'), 2)
        self.assertEqual(self.cli(cfg, 'backlog', 'done', 't1', '--who', 'b', '--force'), 2)   # no reason
        self.assertEqual(self.cli(cfg, 'backlog', 'done', 't1', '--who', 'b', '--force', '--reason', ' '), 2)
        self.assertEqual(self.task(cfg)['status'], 'claimed')
        self.assertEqual(self.cli(cfg, 'backlog', 'done', 't1', '--who', 'b', '--force', '--reason', 'duplicate of t9'), 0)
        t = self.task(cfg)
        self.assertEqual(t['status'], 'done')
        self.assertIn("closed (done) by b over a's claim: duplicate of t9", t['notes'])

    def test_the_claimer_closes_its_own_task(self):
        cfg = self.cfg()
        self.cli(cfg, 'backlog', 'add', 'app', 'Fix it')
        self.cli(cfg, 'backlog', 'claim', 't1', '--who', 'a')
        self.assertEqual(self.cli(cfg, 'backlog', 'done', 't1', '--who', 'a'), 0)
        self.assertEqual(self.task(cfg)['status'], 'done')

    def test_ask_owner_parks_the_task_and_the_answer_gives_it_back_to_the_session(self):
        cfg = self.cfg()
        self.cli(cfg, 'backlog', 'add', 'app', 'Pick a colour')
        self.cli(cfg, 'backlog', 'claim', 't1', '--who', 'claude-map')
        self.assertEqual(self.cli(cfg, 'needs', 'ask', 't1', 'Which colour?', '--option', 'red', '--option', 'blue'), 0)
        self.assertEqual(self.task(cfg)['status'], 'needs-person')
        ok, _ = needs.answer(cfg, 'q1', 'blue')
        self.assertTrue(ok)
        t = self.task(cfg)
        self.assertEqual(t['status'], 'claimed')   # back to the session, never to the autopilot
        self.assertTrue(any('blue' in n for n in t['notes']))

    def test_ask_owner_refuses_a_closed_task_and_a_missing_question(self):
        cfg = self.cfg()
        self.cli(cfg, 'backlog', 'add', 'app', 'x')
        self.assertEqual(self.cli(cfg, 'needs', 'ask', 't1'), 2)
        self.cli(cfg, 'backlog', 'done', 't1')
        self.assertEqual(self.cli(cfg, 'needs', 'ask', 't1', 'Why?'), 2)


class Leases(Base):
    def test_claim_release_and_another_sessions_lease(self):
        cfg = self.cfg()
        self.assertEqual(self.cli(cfg, 'lease', 'claim', 'machine', 'nuc', '--who', 'a', '--task', 't1'), 0)
        self.assertEqual(self.cli(cfg, 'lease', 'claim', 'machine', 'nuc', '--who', 'b'), 2)
        self.assertEqual(self.cli(cfg, 'lease', 'release', 'machine', 'nuc', '--who', 'b'), 2)
        self.assertEqual(self.cli(cfg, 'lease', 'release', 'machine', 'nuc', '--who', 'a'), 0)
        self.assertEqual(intake.read_leases(cfg), {})
        self.assertEqual(self.cli(cfg, 'lease', 'list'), 0)

    def test_unknown_names_kinds_and_minutes_are_refused(self):
        cfg = self.cfg()
        self.assertEqual(self.cli(cfg, 'lease', 'claim', 'machine', 'nope', '--who', 'a'), 2)
        self.assertEqual(self.cli(cfg, 'lease', 'claim', 'machine', 'nuc', '--who', 'a', '--minutes', '0'), 2)
        self.assertEqual(self.cli(cfg, 'lease', 'claim'), 2)
        with self.assertRaises(intake.IntakeError):
            intake.claim({}, 'robot', 'x', 'a', '', 5, T0)
        with self.assertRaises(intake.IntakeError):
            intake.claim({}, 'machine', 'x', '', '', 5, T0)

    def test_chrome_is_a_short_browser_lease_one_agent_at_a_time(self):
        cfg = self.cfg()
        self.assertEqual(self.cli(cfg, 'lease', 'claim', 'chrome', '--who', 'a', '--task', 't1'), 0)
        held = intake.read_leases(cfg)['browser:chrome']
        self.assertEqual(held['until'] - held['at'], intake.BROWSER_MINUTES * 60)
        self.assertEqual(self.cli(cfg, 'lease', 'claim', 'browser', 'chrome', '--who', 'b', '--task', 't2'), 2)
        self.assertEqual(self.cli(cfg, 'lease', 'claim', 'browser', 'Bad Name!', '--who', 'b'), 2)
        self.assertEqual(self.cli(cfg, 'lease', 'release', 'chrome', '--who', 'a'), 0)
        self.assertEqual(self.cli(cfg, 'lease', 'claim', 'chrome', '--who', 'b', '--task', 't2'), 0)

    def test_an_expired_browser_lease_frees_itself(self):
        data = {}
        intake.claim(data, 'browser', 'chrome', 'a', 't1', 1, T0)
        self.assertTrue(intake.held_by_other(data, 'browser', 'chrome', 'b', T0 + 30))
        self.assertIsNone(intake.held_by_other(data, 'browser', 'chrome', 'b', T0 + 61))
        self.assertIsNone(intake.held_by_other(data, 'browser', 'chrome', 'a', T0 + 30))
        intake.claim(data, 'browser', 'chrome', 'b', 't2', 30, T0 + 61)
        self.assertEqual(data['browser:chrome']['who'], 'b')

    def test_wait_queues_until_the_other_lease_ends_or_the_wait_runs_out(self):
        cfg = self.cfg()
        self.cli(cfg, 'lease', 'claim', 'chrome', '--who', 'a', '--task', 't1', '--minutes', '1')
        start = intake.read_leases(cfg)['browser:chrome']['at']
        clock = iter([start + 30, start + 61])
        a = mock.Mock(kind='browser', name='chrome', wait=120.0)
        a.name = 'chrome'
        sleeps = []
        self.assertEqual(cli.wait_for_lease(cfg, a, 'b', start, sleep=sleeps.append, clock=lambda: next(clock)), start + 61)
        self.assertEqual(len(sleeps), 2)
        a.wait = 10.0
        sleeps.clear()
        cli.wait_for_lease(cfg, a, 'b', start, sleep=sleeps.append, clock=lambda: start + 11)
        self.assertEqual(len(sleeps), 1)

    def test_a_device_lease_also_claims_the_device(self):
        cfg = self.cfg()
        cfg['devices'] = {'phone': {'machine': 'nuc', 'serial': 's1'}}
        from tutti import devicescmd
        with mock.patch.object(devicescmd, 'cmd_claim', return_value=0) as claim:
            self.assertEqual(self.cli(cfg, 'lease', 'claim', 'device', 'phone', '--who', 'a', '--task', 't1'), 0)
        self.assertEqual(claim.call_args[0][1].names, ['phone'])
        with mock.patch.object(devicescmd, 'cmd_claim', return_value=3):
            self.assertEqual(self.cli(cfg, 'lease', 'release', 'device', 'phone', '--who', 'a'), 3)
        self.assertIn('device:phone', intake.read_leases(cfg))   # a refused release keeps the lease
        self.cli(cfg, 'lease', 'release', 'machine', 'nuc', '--who', 'a')
        with mock.patch.object(devicescmd, 'cmd_claim', return_value=0):
            self.cli(cfg, 'lease', 'release', 'device', 'phone', '--who', 'a')
        with mock.patch.object(devicescmd, 'cmd_claim', return_value=3):
            self.assertEqual(self.cli(cfg, 'lease', 'claim', 'device', 'phone', '--who', 'b', '--task', 't1'), 3)
        self.assertEqual(intake.read_leases(cfg), {})   # a refused claim keeps no lease


class ClaudeWorker(Base):
    def test_started_when_the_account_has_room_and_queued_in_panic(self):
        cfg = self.cfg()
        started = []

        def dispatch(cfg_, task, step, now):
            started.append((task['id'], step))
            task.update(status='running', run='1-1')
            return '1-1'
        tid, run, why = claudework.start(cfg, 'app', 'Check the map by eye', state_fn=lambda c, n: {'name': n, 'verdict': 'behind'},
                                         dispatch_fn=dispatch)
        self.assertEqual((tid, run, started), ('t1', '1-1', [('t1', 'claude')]))
        t = self.task(cfg)
        self.assertEqual((t['source'], t['pin'], t['status']), ('claude', 'worker:claude', 'running'))
        tid, run, why = claudework.start(cfg, 'app', 'Another look', state_fn=lambda c, n: {'name': n, 'verdict': 'x', 'panic': True},
                                         dispatch_fn=dispatch)
        self.assertEqual((tid, run), ('t2', None))
        self.assertIn('panic', why)
        self.assertEqual(autopilot.candidates(cfg, self.task(cfg, 't2')), ['claude'])   # only the claude account runs it later

    def test_a_blocked_task_is_never_dispatched(self):
        # t243: `tutti run claude` finds the same queued task; a dependency still open holds it
        cfg = self.cfg()
        with backlog.locked(cfg) as data:
            other, _ = backlog.add(data, backlog.new_task('app', 'First this', check='true'))
            mine, _ = backlog.add(data, {**backlog.new_task('app', 'Check the map by eye', check='true'), 'pin': 'worker:claude'})
            mine['depends_on'] = [other['id']]
        started = []
        tid, run, why = claudework.start(cfg, 'app', 'Check the map by eye', state_fn=lambda c, n: {'name': n, 'verdict': 'behind'},
                                         dispatch_fn=lambda *a: started.append(a))
        self.assertEqual((tid, run, started), (mine['id'], None, []))
        self.assertIn(f'blocked until {other["id"]}', why)

    def test_no_claude_account_or_unknown_repo_is_refused(self):
        cfg = self.cfg()
        with self.assertRaises(claudework.ClaudeError):
            claudework.start(cfg, 'nope', 'x')
        del cfg['accounts']['claude']
        with self.assertRaises(claudework.ClaudeError):
            claudework.start(cfg, 'app', 'x')

    def test_the_cli_routes_run_claude_with_a_repo_through_the_backlog(self):
        cfg = self.cfg()
        with mock.patch.object(claudework, 'start', return_value=('t1', None, 'queued')) as start:
            self.assertEqual(self.cli(cfg, 'run', 'claude', 'look at it', '--repo', self.repo), 0)
        self.assertEqual(start.call_args[0][1:3], ('app', 'look at it'))
        self.assertEqual(self.cli(cfg, 'run', 'claude', 'look', '--repo', '/elsewhere'), 2)


class Mcp(Base):
    def test_the_session_tools_map_to_the_commands(self):
        cfg, calls = self.cfg(), []

        def runner(path, args):
            calls.append(args)
            return 0, 'ok'
        for name, args in (('backlog_claim', {'id': 't1', 'who': 's'}), ('backlog_update', {'id': 't1', 'note': 'n'}),
                           ('backlog_release', {'id': 't1', 'who': 's'}), ('backlog_complete', {'id': 't1'}),
                           ('lease_claim', {'kind': 'machine', 'name': 'nuc', 'who': 's', 'task': 't1'}),
                           ('lease_release', {'kind': 'machine', 'name': 'nuc', 'who': 's'}), ('leases', {}),
                           ('lease_claim', {'kind': 'browser', 'name': 'chrome', 'who': 's', 'task': 't1', 'minutes': 20, 'wait': 9999}),
                           ('usage_report', {'account': 'claude', 'percent': '42'}),
                           ('ask_owner', {'task': 't1', 'question': 'Which?', 'options': ['a', 'b']}),
                           ('claude_task', {'repo': 'app', 'task': 'look'}), ('outside_work', {})):
            err, _ = mcpserver.call(cfg, name, args, 'admin', runner=runner)
            self.assertFalse(err, name)
        self.assertEqual(calls[0], ['backlog', '--who', 's', 'claim', 't1'])
        self.assertEqual(calls[7], [
                         'lease', '--who', 's', '--task', 't1', '--minutes', '20', '--wait', '600', 'claim', 'browser', 'chrome'])
        self.assertEqual(calls[9], ['needs', '--option=a', '--option=b', '--', 'ask', 't1', 'Which?'])
        self.assertEqual(calls[10], ['run', '--repo', 'app', '--size', 'S', '--', 'claude', 'look'])
        for argv in calls:   # every mapped command parses
            cli.parser().parse_args(argv)

    def test_backlog_priority_maps_to_the_cli_and_needs_admin(self):   # t306
        cfg, calls = self.cfg(), []

        def runner(path, args):
            calls.append(args)
            return 0, 'ok'
        self.assertEqual(mcpserver.call(cfg, 'backlog_priority', {'id': 't1', 'priority': 'P2'}, 'admin', runner=runner), (False, 'ok'))
        self.assertEqual(calls, [['backlog', 'priority', 't1', 'P2']])
        a = cli.parser().parse_args(calls[0])
        self.assertEqual((a.action, a.repo, a.title), ('priority', 't1', 'P2'))
        err, text = mcpserver.call(cfg, 'backlog_priority', {'id': 't1', 'priority': 'P2'}, 'viewer', runner=runner)
        self.assertTrue(err)
        self.assertEqual(len(calls), 1)

    def test_backlog_complete_passes_who_and_a_force_reason(self):
        cfg, calls = self.cfg(), []

        def runner(path, args):
            calls.append(args)
            return 0, 'ok'
        mcpserver.call(cfg, 'backlog_complete', {'id': 't1', 'who': 's'}, 'admin', runner=runner)
        mcpserver.call(cfg, 'backlog_complete', {'id': 't1', 'who': 's', 'force_reason': 'dup of t9'}, 'admin', runner=runner)
        self.assertEqual(calls, [['backlog', '--who', 's', 'done', 't1'],
                                 ['backlog', '--who', 's', '--force', '--reason=dup of t9', 'done', 't1']])
        for argv in calls:
            a = cli.parser().parse_args(argv)
        self.assertEqual((a.force, a.reason), (True, 'dup of t9'))

    def test_backlog_complete_defaults_who_to_this_sessions_claim(self):
        cfg, calls = self.cfg(), []

        def runner(path, args):
            calls.append(args)
            return (1, 'refused') if 'nope' in args else (0, 'ok')
        session = {}
        mcpserver.call(cfg, 'backlog_claim', {'id': 't1', 'who': 'claude-a'}, 'admin', runner=runner, session=session)
        mcpserver.call(cfg, 'backlog_claim', {'id': 't2', 'who': 'nope'}, 'admin', runner=runner, session=session)   # refused: not kept
        mcpserver.call(cfg, 'backlog_complete', {'id': 't1'}, 'admin', runner=runner, session=session)
        mcpserver.call(cfg, 'backlog_complete', {'id': 't2'}, 'admin', runner=runner, session=session)
        mcpserver.call(cfg, 'backlog_complete', {'id': 't1', 'who': 'other'}, 'admin', runner=runner, session=session)
        mcpserver.call(cfg, 'backlog_complete', {'id': 't1'}, 'admin', runner=runner)   # no session (HTTP): no default
        self.assertEqual(calls[2:], [['backlog', '--who', 'claude-a', 'done', 't1'], ['backlog', 'done', 't2'],
                                     ['backlog', '--who', 'other', 'done', 't1'], ['backlog', 'done', 't1']])

    def test_serve_stdio_keeps_one_session_across_calls(self):
        import io
        cfg, calls = self.cfg(), []
        lines = [json.dumps({'jsonrpc': '2.0', 'id': i, 'method': 'tools/call', 'params': {'name': n, 'arguments': a}})
                 for i, (n, a) in enumerate([('backlog_claim', {'id': 't5', 'who': 'me'}), ('backlog_complete', {'id': 't5'})], 1)]
        with mock.patch.object(mcpserver, 'run_tutti', side_effect=lambda p, args: (calls.append(args), (0, 'ok'))[1]), \
                mock.patch.object(mcpserver, 'role_of', return_value='admin'):
            mcpserver.serve_stdio(cfg, io.StringIO('\n'.join(lines) + '\n'), io.StringIO())
        self.assertEqual(calls[-1], ['backlog', '--who', 'me', 'done', 't5'])

    def test_a_viewer_cannot_claim_and_an_option_like_id_is_refused(self):
        cfg = self.cfg()
        err, text = mcpserver.call(cfg, 'backlog_claim', {'id': 't1', 'who': 's'}, 'viewer')
        self.assertTrue(err)
        self.assertIn('admin', text)
        err, text = mcpserver.call(cfg, 'backlog_complete', {'id': '--all'}, 'admin')
        self.assertTrue(err)
        self.assertIn('may not start with', text)


class Guard(Base):
    def commit(self, msg, when, branch=None):
        env = {**os.environ, 'GIT_AUTHOR_DATE': f'@{int(when)} +0000', 'GIT_COMMITTER_DATE': f'@{int(when)} +0000',
               'GIT_AUTHOR_NAME': 'p', 'GIT_AUTHOR_EMAIL': 'p@x.example', 'GIT_COMMITTER_NAME': 'p', 'GIT_COMMITTER_EMAIL': 'p@x.example'}
        if branch:
            git(self.repo, 'checkout', '-q', '-B', branch, env=env)
        git(self.repo, 'commit', '-q', '--allow-empty', '-m', msg, env=env)

    def test_commits_without_a_task_and_leases_without_one_are_outside(self):
        import time
        cfg = self.cfg()
        git(self.repo, 'init', '-q', '-b', 'main')
        now = time.time()
        self.cli(cfg, 'backlog', 'add', 'app', 'Fix it')
        self.commit('fix: the legend (t1)', now - 600)
        self.commit('chore: quick hack', now - 500)
        self.commit('fix: x', now - 400, branch='autopilot/t9-x')
        git(self.repo, 'checkout', '-q', 'main')
        self.commit('chore: another hack', now - 300)
        git(self.repo, 'checkout', '-q', '-B', 'autopilot/t10-y')   # a hand commit an autopilot branch also reaches
        git(self.repo, 'checkout', '-q', 'main')
        with intake.leases_locked(cfg) as data:
            intake.claim(data, 'machine', 'nuc', 'a', '', 30, now)
        r = intake.report(cfg, now)
        self.assertEqual([c['subject'] for c in r['commits']], ['chore: another hack', 'chore: quick hack'])
        self.assertEqual([v['why'] for v in r['leases']], ['leased for no task'])
        self.assertIn('quick hack', intake.lines(r))
        self.assertEqual(self.cli(cfg, 'intake', '--strict'), 1)

    def test_a_claimed_window_links_a_commit_and_an_unreadable_repo_is_named(self):
        tasks = [{'id': 't1', 'repo': 'app', 'status': 'claimed', 'claimed_at': T0}]
        c = {'sha': 'a', 'at': T0 + 60, 'author': 'p', 'refs': [], 'text': 'tweak', 'subject': 'tweak'}
        self.assertEqual(intake.outside_commits([c], tasks, 'app', {}, T0 + 120), [])
        bot = {**c, 'author': 'dependabot[bot]', 'at': T0 - 999}
        self.assertEqual(intake.outside_commits([bot], tasks, 'app', {}, T0), [])
        cfg = self.cfg()
        r = intake.report(cfg, T0)   # the folder is not a git repo
        self.assertEqual(r['unreadable'], ['app'])
        self.assertIn('could not be read', intake.lines(r))
        self.assertEqual(self.cli(cfg, 'intake', '--json'), 0)

    def test_view_is_cached(self):
        cfg = self.cfg()
        run = mock.Mock(return_value=mock.Mock(returncode=0, stdout=''))
        intake.view(cfg, T0, run)
        intake.view(cfg, T0 + 10, run)
        self.assertEqual(run.call_count, 1)
        intake.view(cfg, T0 + intake.CACHE_SECONDS + 1, run)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(intake.cached(cfg)['at'], T0 + intake.CACHE_SECONDS + 1)
        intake._CACHE.clear()
        self.assertEqual(intake.cached(cfg)['commits'], [])


class Snippet(Base):
    def test_added_once_replaced_when_older_and_the_users_text_kept(self):
        new, changed = intake.insert_snippet('# Rules\n')
        self.assertTrue(changed)
        self.assertTrue(new.startswith('# Rules\n\n'))
        self.assertEqual(intake.insert_snippet(new), (new, False))
        old = f'# Rules\n\n{intake.MARK_START}\nold text\n{intake.MARK_END}\n\nmore\n'
        new, changed = intake.insert_snippet(old)
        self.assertTrue(changed)
        self.assertNotIn('old text', new)
        self.assertTrue(new.endswith('more\n'))

    def test_connect_repo_writes_agents_md_and_refuses_a_folder_that_is_not_a_repo(self):
        import io
        cfg = self.cfg()
        out = io.StringIO()
        a = mock.Mock(repo=self.repo)   # the rest of connect's options are never read with --repo
        self.assertEqual(connect.cmd(cfg, a, out), 2)
        git(self.repo, 'init', '-q')
        with open(os.path.join(self.repo, 'CLAUDE.md'), 'w', encoding='utf8') as f:
            f.write('# Claude\n')
        self.assertEqual(connect.cmd(cfg, a, out), 0)
        with open(os.path.join(self.repo, 'CLAUDE.md'), encoding='utf8') as f:
            self.assertIn(intake.MARK_START, f.read())
        self.assertEqual(connect.cmd(cfg, a, out), 0)
        self.assertIn('already has', out.getvalue())


if __name__ == '__main__':
    unittest.main()

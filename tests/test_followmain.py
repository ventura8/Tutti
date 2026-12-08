"""Tutti's services follow origin's main (tutti/followmain.py, docs/INSTALL.md *Services follow main*): a dedicated checkout
fast-forwards, an agent's feature-branch checkout or a dirty one is never touched, only the configured origin is fetched, the
records the probe reads are checked field by field, and a failover backup's plain copy is refreshed when main moves."""
import json
import os
import subprocess
import unittest

import tmpdirs

from tutti import failover, failovercmd, followmain


def git(cwd, *args):
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@x.example', 'GIT_COMMITTER_NAME': 't',
           'GIT_COMMITTER_EMAIL': 't@x.example', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
    return subprocess.run(['git', '-C', cwd, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def commit(cwd, name, text='x'):
    with open(os.path.join(cwd, name), 'w', encoding='utf8') as f:
        f.write(text)
    git(cwd, 'add', name)
    git(cwd, 'commit', '-q', '-m', name)
    return git(cwd, 'rev-parse', 'HEAD')


class World:
    """A bare origin with main, a writer clone that pushes to it, and the service's own clone."""

    def __init__(self):
        d = tmpdirs.mkdtemp()
        self.origin, self.writer, self.service = (os.path.join(d, n) for n in ('origin.git', 'writer', 'service'))
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', self.origin], check=True)
        subprocess.run(['git', 'clone', '-q', self.origin, self.writer], check=True, capture_output=True)
        git(self.writer, 'switch', '-q', '-c', 'main')
        commit(self.writer, 'a.py')
        git(self.writer, 'push', '-q', 'origin', 'main')
        subprocess.run(['git', 'clone', '-q', self.origin, self.service], check=True, capture_output=True)

    def push(self, name):
        sha = commit(self.writer, name)
        git(self.writer, 'push', '-q', 'origin', 'main')
        return sha


class FollowTest(unittest.TestCase):
    def test_dedicated_checkout_fast_forwards_to_main(self):
        w = World()
        self.assertEqual(followmain.follow(w.service)['state'], 'current')
        sha = w.push('b.py')
        res = followmain.follow(w.service)
        self.assertEqual(res['state'], 'updated', res)
        self.assertEqual(git(w.service, 'rev-parse', 'HEAD'), sha)
        self.assertEqual(res['origin'], sha)

    def test_feature_branch_checkout_is_never_touched(self):
        w = World()
        git(w.service, 'switch', '-q', '-c', 'feat/x')
        before = git(w.service, 'rev-parse', 'HEAD')
        w.push('b.py')
        res = followmain.follow(w.service)
        self.assertEqual(res['state'], 'failed')
        self.assertIn('feat/x', res['message'])
        self.assertIn('tutti follow-main setup', res['fix'])
        self.assertEqual(git(w.service, 'rev-parse', 'HEAD'), before)
        self.assertEqual(git(w.service, 'symbolic-ref', '--short', 'HEAD'), 'feat/x')

    def test_local_changes_are_not_overwritten(self):
        w = World()
        with open(os.path.join(w.service, 'a.py'), 'w', encoding='utf8') as f:
            f.write('mine')
        w.push('b.py')
        res = followmain.follow(w.service)
        self.assertEqual(res['state'], 'failed')
        self.assertIn('local changes', res['message'])
        with open(os.path.join(w.service, 'a.py'), encoding='utf8') as f:
            self.assertEqual(f.read(), 'mine')

    def test_only_the_configured_origin_is_fetched(self):
        w = World()
        w.push('b.py')
        before = git(w.service, 'rev-parse', 'refs/remotes/origin/main')
        res = followmain.follow(w.service, {'follow_main': {'origin': 'https://elsewhere.example/x.git'}})
        self.assertEqual(res['state'], 'failed')
        self.assertIn('nothing was fetched', res['message'])
        self.assertEqual(git(w.service, 'rev-parse', 'refs/remotes/origin/main'), before)

    def test_diverged_checkout_fails_with_the_fix(self):
        w = World()
        commit(w.service, 'local.py')
        w.push('b.py')
        res = followmain.follow(w.service)
        self.assertEqual(res['state'], 'failed')
        self.assertIn('commits origin lacks', res['message'])

    def test_plain_copy_reports_its_stamp(self):
        d = tmpdirs.mkdtemp()
        with open(os.path.join(d, followmain.COPY_STAMP), 'w', encoding='utf8') as f:
            f.write('abcdef1234567')
        self.assertEqual(followmain.identity(d)['commit'], 'abcdef1234567')
        self.assertEqual(followmain.follow(d)['state'], 'copy')


class FollowerTest(unittest.TestCase):
    class Held:
        def close(self):
            pass

    def test_tick_writes_the_record_at_most_every_minutes(self):
        w = World()
        folder, now = tmpdirs.mkdtemp(), [1000.0]
        f = followmain.Follower({}, w.service, 'dashboard', clock=lambda: now[0], lock=lambda r: self.Held(), folder=folder)
        rec = f.tick()
        self.assertEqual(rec['state'], 'current')
        with open(os.path.join(folder, 'dashboard.json'), encoding='utf8') as fh:
            self.assertEqual(json.load(fh)['commit'], git(w.service, 'rev-parse', 'HEAD'))
        now[0] += 60
        self.assertIsNone(f.tick())

    def test_turned_off_says_how_to_turn_it_on(self):
        w = World()
        f = followmain.Follower({'follow_main': {'enabled': False}}, w.service, 'failover', lock=lambda r: self.Held(),
                                folder=tmpdirs.mkdtemp())
        rec = f.tick()
        self.assertEqual(rec['state'], 'off')
        self.assertIn('Settings', rec['fix'])

    def test_busy_lock_skips_the_round(self):
        w = World()
        f = followmain.Follower({}, w.service, 'failover', lock=lambda r: None, folder=tmpdirs.mkdtemp())
        self.assertIsNone(f.tick())


class ProbeTest(unittest.TestCase):
    def test_parse_checks_every_field(self):
        good = {'service': 'dashboard', 'version': '0.31.34', 'commit': 'a' * 40, 'state': 'current', 'at': 5, 'origin': 'b' * 40}
        r = followmain.parse([f'V {json.dumps(good)}', 'C other', 'V not json'])
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]['commit'], 'a' * 40)
        bad = {'service': '../x', 'version': '0.1'}
        self.assertEqual(followmain.parse([f'V {json.dumps(bad)}']), [])
        odd = {'service': 'failover', 'version': '<b>', 'commit': 'zz', 'state': 'pwned', 'message': 'm' * 5000}
        r = followmain.parse([f'V {json.dumps(odd)}'])[0]
        self.assertEqual((r['version'], r['commit'], r['state']), ('', '', 'failed'))
        self.assertEqual(len(r['message']), followmain.TEXT_MAX)

    def test_annotate_marks_a_service_behind_main(self):
        items = [{'services': [{'service': 'dashboard', 'commit': 'a' * 40, 'origin': 'a' * 40, 'state': 'current', 'at': 100,
                                'message': '', 'fix': ''}]},
                 {'services': [{'service': 'failover', 'commit': 'c' * 12, 'origin': '', 'state': 'copy', 'at': 100,
                                'message': '', 'fix': ''}]}]
        followmain.annotate(items, now=200)
        self.assertFalse(items[0]['services'][0]['stale'])
        s = items[1]['services'][0]
        self.assertTrue(s['stale'])
        self.assertIn('main is at aaaaaaaaaaaa', s['why'])

    def test_annotate_names_a_failure_and_its_fix(self):
        items = [{'services': [{'service': 'dashboard', 'commit': '', 'origin': '', 'state': 'failed', 'at': 100,
                                'message': 'on branch feat/x', 'fix': 'run tutti follow-main setup'}]}]
        followmain.annotate(items, now=200)
        self.assertEqual(items[0]['services'][0]['why'], 'on branch feat/x. Fix: run tutti follow-main setup')


class CopyRefreshTest(unittest.TestCase):
    def cfg(self):
        d = tmpdirs.mkdtemp()
        return {'project': {'state': os.path.join(d, 'state')}, 'machines': {'laptop': {'host': 'local'}, 'nuc': {'host': 'nuc.example'}},
                'failover': {'backup': 'nuc'}}

    def test_main_moved_copies_the_code_once(self):
        w, cfg, calls = World(), self.cfg(), []
        os.makedirs(cfg['project']['state'])

        def run(argv, **kw):
            calls.append(argv)
            if argv[0] == 'git':
                return subprocess.run(argv, **kw)
            return subprocess.CompletedProcess(argv, 0, '', '')
        lines = failovercmd.refresh_copy(cfg, 'nuc', run, root=w.service)
        self.assertIn('refreshed', lines[0])
        self.assertTrue(any(a[0] == 'rsync' for a in calls))
        sha = git(w.service, 'rev-parse', 'HEAD')
        self.assertEqual(failover.read(cfg)['code_pushed'], sha)
        calls.clear()
        self.assertEqual(failovercmd.refresh_copy(cfg, 'nuc', run, root=w.service), [])
        self.assertFalse(any(a[0] == 'rsync' for a in calls))

    def test_failed_copy_says_why_and_keeps_trying(self):
        w, cfg = World(), self.cfg()
        os.makedirs(cfg['project']['state'])

        def run(argv, **kw):
            if argv[0] == 'git':
                return subprocess.run(argv, **kw)
            raise subprocess.CalledProcessError(23, argv, stderr='No space left on device')
        lines = failovercmd.refresh_copy(cfg, 'nuc', run, root=w.service)
        self.assertIn('No space left', lines[0])
        self.assertIn('old code', lines[0])
        self.assertNotEqual(failover.read(cfg).get('code_pushed'), git(w.service, 'rev-parse', 'HEAD'))


class SetupTest(unittest.TestCase):
    def test_setup_clones_origin_and_points_the_services_there(self):
        w, home = World(), tmpdirs.mkdtemp()
        cfg_path = os.path.join(home, 'tutti.config.yaml')
        units = os.path.join(home, '.config', 'systemd', 'user')
        os.makedirs(units)
        with open(os.path.join(units, failovercmd.UNIT), 'w', encoding='utf8') as f:
            f.write('old')
        git(w.service, 'switch', '-q', '-c', 'feat/x')   # the agents' checkout the services ran from
        calls, said = [], []

        def run(argv, **kw):
            calls.append(argv)
            return subprocess.run(argv, **kw) if argv[0] == 'git' else subprocess.CompletedProcess(argv, 0, '', '')
        env = dict(os.environ)
        os.environ['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(env)))
        code = followmain.setup({'_path': cfg_path}, w.service, run, platform='linux', home=home, say=said.append)
        self.assertEqual(code, 0, said)
        dest = os.path.join(home, '.tutti-service', 'tutti')
        self.assertEqual(git(dest, 'symbolic-ref', '--short', 'HEAD'), 'main')
        with open(os.path.join(units, failovercmd.UNIT), encoding='utf8') as f:
            self.assertIn(f'{dest}/bin/tutti', f.read())
        self.assertIn(['systemctl', '--user', 'restart', failovercmd.UNIT], calls)
        self.assertEqual(git(w.service, 'symbolic-ref', '--short', 'HEAD'), 'feat/x')

    def test_setup_refuses_a_folder_with_another_origin(self):
        w, home = World(), tmpdirs.mkdtemp()
        dest = os.path.join(home, '.tutti-service', 'tutti')
        subprocess.run(['git', 'init', '-q', dest], check=True)
        git(dest, 'remote', 'add', 'origin', 'https://elsewhere.example/x.git')
        said = []
        code = followmain.setup({'_path': 'c.yaml'}, w.service, platform='linux', home=home, say=said.append)
        self.assertEqual(code, 1)
        self.assertIn('nothing changed', said[0])


if __name__ == '__main__':
    unittest.main()

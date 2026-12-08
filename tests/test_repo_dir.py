"""config.repo_dir: an autopilot repository's checkout on this machine, whatever its home (t177: a path rewritten by
`tutti move` to another user's home pointed at an empty folder, and every attempt failed with "not inside a git work tree")."""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from tutti import autopilot, config, move


def git(*args, cwd=None):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True)


class RepoDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.origin = os.path.join(self.tmp.name, 'origin')
        git('init', '-q', self.origin)
        git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'x', cwd=self.origin)

    def test_a_checkout_is_used_as_it_is(self):
        self.assertEqual(config.repo_dir({'path': self.origin}, 'app'), self.origin)

    def test_a_tilde_path_follows_this_machines_home(self):
        with mock.patch.dict(os.environ, {'HOME': self.tmp.name}):
            self.assertEqual(config.repo_dir({'path': '~/origin'}, 'app'), self.origin)

    def test_an_empty_folder_is_cloned_from_the_url(self):
        empty = os.path.join(self.tmp.name, 'Projects', 'app')
        os.makedirs(empty)
        self.assertEqual(config.repo_dir({'path': empty, 'url': self.origin}, 'app'), empty)
        self.assertTrue(os.path.isdir(os.path.join(empty, '.git')))

    def test_a_missing_folder_without_a_url_names_the_fix(self):
        missing = os.path.join(self.tmp.name, 'gone')
        with self.assertRaises(config.RepoMissing) as err:
            config.repo_dir({'path': missing}, 'app')
        self.assertIn('autopilot.repos.app.url', str(err.exception))
        self.assertFalse(os.path.exists(missing))

    def test_a_folder_with_files_is_never_cloned_over(self):
        full = os.path.join(self.tmp.name, 'full')
        os.makedirs(full)
        open(os.path.join(full, 'keep'), 'w').close()
        with self.assertRaises(config.RepoMissing) as err:
            config.repo_dir({'path': full, 'url': self.origin}, 'app')
        self.assertIn('did not clone over it', str(err.exception))
        self.assertEqual(os.listdir(full), ['keep'])

    def test_a_failed_clone_says_so(self):
        target = os.path.join(self.tmp.name, 'new')
        with self.assertRaises(config.RepoMissing) as err:
            config.repo_dir({'path': target, 'url': os.path.join(self.tmp.name, 'no-such-origin')}, 'app')
        self.assertIn('cloning', str(err.exception))

    def test_git_that_cannot_start_counts_as_no_work_tree(self):
        def boom(*_a, **_k):
            raise OSError('no git')
        with self.assertRaises(config.RepoMissing):
            config.repo_dir({'path': self.origin, 'url': 'u'}, 'app', run=boom)

    def test_dispatch_keeps_the_task_queued_with_the_reason(self):
        cfg = {'autopilot': {'repos': {'app': {'path': os.path.join(self.tmp.name, 'gone')}}}}
        with mock.patch.object(autopilot, 'settings', return_value=cfg['autopilot']):
            with self.assertRaises(config.RepoMissing):
                autopilot.repo_path(cfg, {'repo': 'app'})

    def test_a_move_records_each_checkouts_origin(self):
        git('remote', 'add', 'origin', 'https://example.invalid/app.git', cwd=self.origin)
        cfg = {'autopilot': {'repos': {'app': {'path': self.origin}, 'set': {'path': self.origin, 'url': 'kept'},
                                       'gone': {'path': os.path.join(self.tmp.name, 'gone')}}}}
        self.assertEqual(move.repo_urls(cfg), [(['autopilot', 'repos', 'app', 'url'], 'https://example.invalid/app.git')])


if __name__ == '__main__':
    unittest.main()

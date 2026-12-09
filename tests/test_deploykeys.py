import os
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from tutti import config, deploykeys


class RepositoryKeys(unittest.TestCase):
    def test_selfheal_registers_once_then_repairs_the_route_on_every_round(self):
        machine = {'transport': 'ssh', 'read_repos': ['example/app']}
        ctx = Mock(cfg={'machines': {'home': {'transport': 'local'}, 'builder': machine}})
        public = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI' + 'A' * 43
        client = Mock()
        client.request.side_effect = [[], {}, [{'key': public + ' comment', 'read_only': True}]]
        with patch.object(deploykeys.github, 'client', return_value=client), \
                patch.object(deploykeys, 'on_machine', side_effect=[public, '', public, '']) as remote:
            self.assertEqual(deploykeys.check(ctx), ['granted builder read access to example/app'])
            self.assertEqual(deploykeys.check(ctx), [])
        self.assertEqual(client.request.call_args_list[1].args,
                         ('POST', '/repos/example/app/keys', {'key': public, 'title': 'Tutti builder', 'read_only': True}))
        self.assertIn('example/app.git.insteadOf', remote.call_args.args[1])
        ctx.ask.assert_not_called()

    def test_git_uses_the_same_private_identity_after_a_retry(self):
        machine = {'transport': 'local'}
        alias = 'tutti-deploy-test'
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {'HOME': home, 'GIT_CONFIG_NOSYSTEM': '1',
                                                                           'GIT_CONFIG_GLOBAL': os.path.join(home, '.gitconfig')}):
            public = deploykeys.public_key(machine, alias)
            for _ in range(2):
                deploykeys.route(machine, 'example/app', alias)
            self.assertEqual(public, deploykeys.public_key(machine, alias))
            for origin in ('https://github.com/', 'git@github.com:', 'ssh://git@github.com/'):
                url = origin + 'example/app.git'
                result = subprocess.run(['git', 'ls-remote', '--get-url', url], cwd=home, capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout.strip(), f'git@{alias}:example/app.git')

    def test_writable_key_requires_owner_action(self):
        client = Mock()
        client.request.return_value = [{'key': 'example', 'read_only': False}]
        with self.assertRaisesRegex(ValueError, 'revoke'):
            deploykeys.register(client, 'example/app', 'builder', 'example')
        self.assertEqual(client.request.call_count, 1)

    def test_invalid_assignments_are_rejected(self):
        for repos in ('example/app', ['../app'], ['example/a;id']):
            self.assertTrue(config._read_repo_errors('builder', {'transport': 'ssh', 'read_repos': repos}))

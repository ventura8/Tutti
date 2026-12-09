import os
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from tutti import config, deploykeys



FAKE_KEYGEN = '''#!/bin/sh
# a stand-in for ssh-keygen: the test must not depend on the host having openssh-client (a check image may lack it)
while [ $# -gt 1 ]; do [ "$1" = -f ] && f=$2; shift; done
[ -e "$f" ] && exec cat "$f"
key=$(date +%N | sha256sum | tr -dc A-Za-z0-9 | head -c 43)
printf 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI%s tutti\\n' "$key" > "$f"
'''


def fake_keygen(home):
    """A folder holding a fake ssh-keygen: generates a key file once (-f), then prints it (-y)."""
    folder = os.path.join(home, 'bin')
    os.makedirs(folder)
    path = os.path.join(folder, 'ssh-keygen')
    with open(path, 'w', encoding='utf8') as f:
        f.write(FAKE_KEYGEN)
    os.chmod(path, stat.S_IRWXU)
    return folder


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
                                                                           'GIT_CONFIG_GLOBAL': os.path.join(home, '.gitconfig'),
                                                                           'PATH': fake_keygen(home) + os.pathsep + os.environ['PATH']}):
            public = deploykeys.public_key(machine, alias)
            for _ in range(2):
                deploykeys.route(machine, 'example/app', alias)
            self.assertEqual(public, deploykeys.public_key(machine, alias))
            for origin in ('https://github.com/', 'git@github.com:', 'ssh://git@github.com/'):
                url = origin + 'example/app.git'
                result = subprocess.run(['git', 'ls-remote', '--get-url', url], cwd=home, capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout.strip(), f'git@{alias}:example/app.git')

    def test_a_failing_tool_is_named_in_the_error(self):
        failed = subprocess.CompletedProcess([], 127, '', 'bash: line 9: ssh-keygen: command not found\n')
        with patch.object(deploykeys.remote, 'sh', return_value=failed), \
                self.assertRaisesRegex(ValueError, r'exit 127: .*ssh-keygen: command not found'):
            deploykeys.public_key({'transport': 'local'}, 'tutti-deploy-test')

    def test_writable_key_requires_owner_action(self):
        client = Mock()
        client.request.return_value = [{'key': 'example', 'read_only': False}]
        with self.assertRaisesRegex(ValueError, 'revoke'):
            deploykeys.register(client, 'example/app', 'builder', 'example')
        self.assertEqual(client.request.call_count, 1)

    def test_invalid_assignments_are_rejected(self):
        for repos in ('example/app', ['../app'], ['example/a;id']):
            self.assertTrue(config._read_repo_errors('builder', {'transport': 'ssh', 'read_repos': repos}))

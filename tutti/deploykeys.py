"""Reconcile explicitly assigned read-only repository keys from the household's main machine."""
import hashlib
import re
import subprocess

from . import failover, github, remote

REPO = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9._-]*')
PUBLIC = re.compile(r'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}')


def on_machine(machine, script, step):
    try:
        result = remote.sh(machine, script, capture=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f'{step} failed: check SSH connectivity and retry selfheal') from exc
    if result.returncode:
        said = ' '.join((result.stderr or '').split())[-300:]   # the machine's own words, e.g. 'ssh-keygen: command not found'
        raise ValueError(f'{step} failed (exit {result.returncode}{": " + said if said else ""}): '
                         'check SSH, file permissions and installed git, flock and ssh-keygen')
    return result.stdout.strip()


def public_key(machine, alias):
    script = f'''set -eu
umask 077
mkdir -p "$HOME/.ssh"
cd "$HOME/.ssh"
exec 9>.tutti-deploy.lock
flock -x 9
if [ ! -e {alias} ]; then
    ssh-keygen -q -t ed25519 -N '' -C tutti -f {alias} >/dev/null
fi
ssh-keygen -y -P '' -f {alias}
'''
    fields = on_machine(machine, script, 'generating the repository key').split()
    key = ' '.join(fields[:2])
    if not PUBLIC.fullmatch(key):
        raise ValueError('ssh-keygen returned an invalid public key: check the repository key on the machine')
    return key


def existing(keys, public):
    for item in keys:
        if ' '.join(item['key'].split()[:2]) == public:
            if item.get('read_only') is not True:
                raise ValueError('this deploy key allows writes: revoke it on GitHub and retry selfheal')
            return True
    return False


def register(client, repo, title, public):
    path = f'/repos/{repo}/keys'
    page = 1
    while True:
        keys = client.request('GET', f'{path}?per_page=100&page={page}')
        if existing(keys, public):
            return False
        if len(keys) < 100:
            break
        page += 1
    client.request('POST', path, {'title': title, 'key': public, 'read_only': True})
    return True


def route(machine, repo, alias):
    script = f'''set -eu
umask 077
cd "$HOME/.ssh"
exec 9>.tutti-deploy.lock
flock -x 9
touch config
if ! grep -Fxq 'Host {alias}' config; then
    cat >> config <<'HOST'

Host {alias}
    HostName github.com
    User git
    IdentitiesOnly yes
    IdentityFile ~/.ssh/{alias}
HOST
fi
for prefix in https://github.com/ git@github.com: ssh://git@github.com/; do
    source="${{prefix}}{repo}.git"
    setting=url.git@{alias}:{repo}.git.insteadOf
    if ! git config --global --get-all "$setting" | grep -Fxq "$source"; then
        git config --global --add "$setting" "$source"
    fi
done
'''
    on_machine(machine, script, 'configuring the Git URL for the deploy key')


def reconcile(cfg, name, machine, repo):
    if not isinstance(repo, str) or not REPO.fullmatch(repo):
        raise ValueError('invalid repository: use owner/name under machines.<name>.read_repos')
    alias = 'tutti-deploy-' + hashlib.sha256(repo.lower().encode()).hexdigest()[:24]
    public = public_key(machine, alias)
    added = register(github.client(cfg), repo, f'Tutti {name}', public)
    route(machine, repo, alias)
    return added


def machine_keys(ctx, name, machine):
    repaired = []
    for repo in machine.get('read_repos', []):
        try:
            if reconcile(ctx.cfg, name, machine, repo):
                repaired.append(f'granted {name} read access to {repo}')
        except (ValueError, github.GitHubError) as exc:
            ctx.ask(ctx.cfg, f'deploy-key:{name}:{repo}', f'Restore read access for {name} to {repo}', str(exc))
    return repaired


def check(ctx):
    if failover.me(ctx.cfg) != failover.main_of(ctx.cfg):
        return []
    return [line for name, machine in ctx.cfg['machines'].items() for line in machine_keys(ctx, name, machine)]

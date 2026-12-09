"""Run a delayed, required Actions job on the project's configured household worker."""
import json
import logging
import re
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from . import config, github

_active = set()
_lock = threading.Lock()
REMOTE = """set -eu
tree=$(mktemp -d)
trap 'rm -rf -- "$tree"' EXIT
git clone --no-checkout {url} "$tree/repo"
cd "$tree/repo"
git fetch origin refs/pull/{number}/head
test "$(git rev-parse FETCH_HEAD)" = {sha}
git checkout --detach {sha}
if [ -d "${{PLAYWRIGHT_BROWSERS_PATH:-}}" ] && [ ! -w "$PLAYWRIGHT_BROWSERS_PATH" ]; then
    export PLAYWRIGHT_BROWSERS_PATH="${{XDG_CACHE_HOME:-$HOME/.cache}}/ms-playwright"
fi
bash scripts/check.sh || exit 78
"""


def gh(*args):
    result = subprocess.run(['gh', *args], capture_output=True, timeout=30, check=False)
    result.check_returncode()
    return json.loads(result.stdout or b'null')


def required_job(repo, pr, link):
    rows = gh('pr', 'checks', str(pr['number']), '--repo', repo, '--required', '--json', 'name,state,link')
    return any(row == {'name': 'check', 'state': 'QUEUED', 'link': link} for row in rows)


def test_head(cfg, machine, repo, number, sha):
    command = REMOTE.format(url=f'https://github.com/{repo}.git', number=number, sha=sha)
    with tempfile.TemporaryDirectory() as src:
        args = [sys.executable, str(Path(config.ROOT, 'bin/tutti')), '--config', cfg['_path'], 'test',
                '--dir', src, '--on', machine, '--only', f'pr-{number}-{sha[:12]}', '--', command]
        return subprocess.run(args, check=False).returncode


def remote_workers(cfg):
    order = cfg.get('routing', {}).get('order', [])
    return [name for name in order if cfg['machines'][name]['transport'] in ('ssh', 'wsl')]


def routed_test(cfg, preferred, repo, pr):
    for machine in dict.fromkeys([preferred, *remote_workers(cfg)]):
        rc = test_head(cfg, machine, repo, pr['number'], pr['sha'])
        if rc != 3:  # tutti test --only refused an unavailable worker before launching the command
            return rc
    return 3


def run(cfg, machine, repo, pr, link):
    sha = pr['sha']
    try:
        if not required_job(repo, pr, link):
            return
        rc = routed_test(cfg, machine, repo, pr)
        if rc not in (0, 78):
            raise RuntimeError(f'test transport or checkout exited {rc}; inspect the test log and retry')
        gh('api', '--method', 'POST', f'repos/{repo}/statuses/{sha}', '-f', 'context=tutti-check',
           '-f', 'state=' + ('failure' if rc else 'success'), '-f', 'description=Household scripts/check.sh')
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        logging.warning('Queued check for %s#%s failed (%s); retrying on the next project refresh', repo, pr['number'], exc)
    finally:
        with _lock:
            _active.discard((repo, sha))


def schedule(cfg, machine, repo, pr, link):
    key = (repo, pr['sha'])
    with _lock:
        if key in _active:
            return
        _active.add(key)
    threading.Thread(target=run, args=(cfg, machine, repo, pr, link), daemon=True).start()


def queued_job(repo, checks):
    links = {c.get('link') for c in checks if (c.get('name'), c.get('status')) == ('check', 'QUEUED')}
    for link in links:
        match = re.fullmatch(rf'https://github\.com/{re.escape(repo)}/actions/runs/\d+/job/(\d+)(?:\?[^#]*)?', link or '', re.I)
        if match:
            job = gh('api', f'repos/{repo}/actions/jobs/{match[1]}')
            if job['status'] == 'queued':
                return link, datetime.fromisoformat(job['created_at'].replace('Z', '+00:00'))
    return None


def inspect(cfg, project, repo, pr, now):
    checks = pr.get('checks') or []
    job = queued_job(repo, checks)
    if not job:
        return ''
    link, since = job
    if now - since.timestamp() < project.get('queued_check_minutes', 30) * 60:
        return ''
    if eligible(pr, checks):
        schedule(cfg, project['queued_check_machine'], repo, pr, link)
    return f'GitHub Actions queued since {since:%H:%M} — likely minutes or billing limit: github.com/settings/billing'


def eligible(pr, checks):
    return (pr.get('same_repo') and re.fullmatch('[a-f0-9]{40}', pr.get('sha') or '')
            and type(pr.get('number')) is int and not any(c.get('name') == 'tutti-check' for c in checks))


def default_worker(cfg, repo):
    try:
        own_repo = github.repo_of_worktree(config.ROOT)
    except (OSError, github.GitHubError):
        return None
    if own_repo.casefold() != repo.casefold():
        return None
    return next(iter(remote_workers(cfg)), None)


def annotate(cfg, project, repo, rows, now):
    if not cfg or not any(c.get('status') == 'QUEUED' for row in rows for c in row.get('checks', [])):
        return None
    machine = project.get('queued_check_machine') or default_worker(cfg, repo)
    if not machine:
        return None
    options = {**project, 'queued_check_machine': machine}
    errors = []
    for row in rows:
        try:
            row['queue_note'] = inspect(cfg, options, repo, row, now)
        except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
            errors.append(f'PR #{row["number"]}: queued check lookup failed ({exc}); check gh access to Actions jobs')
    return ', '.join(errors) or None

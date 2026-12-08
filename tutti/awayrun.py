"""A CLI worker runs on another machine while this one is in use or in its quiet hours (t183).

`workers.<w>.away_machines: [nuc]` names machines where the worker's CLI is installed and signed in. While a person uses this
computer (keyboard or mouse within `away_idle_seconds`, default 300) or it is in `autopilot.quiet_hours`, the run goes to the
first of them that answers: the worktree is copied there (remote.sync, the config's sync excludes: never .git, .env or keys),
the CLI runs in that copy with the machine's own sign-in and environment (nothing of this computer's environment travels),
and the copy's changes come back into the worktree with the same excludes, so the review and the check work as before."""
import collections
import os
import re
import shlex
import subprocess
from datetime import datetime, timezone

from . import planner, remote, share

AWAY_IDLE_SECONDS = 300


def reason_here(cfg, worker, idle_fn=share.idle_seconds, now=None):
    """Why this computer should not run the CLI now ('in use' or 'quiet hours'), or ''."""
    idle = idle_fn()
    if idle is not None and idle < float(worker.get('away_idle_seconds') or AWAY_IDLE_SECONDS):
        return 'in use'
    hours = (cfg.get('autopilot') or {}).get('quiet_hours')
    if hours and planner.quiet(now or datetime.now(timezone.utc), hours):
        return 'quiet hours'
    return ''


def target(cfg, worker, idle_fn=share.idle_seconds, probe_fn=remote.probe, now=None):
    """(machine name, why) where the worker runs instead of here, or (None, '') to run here."""
    away = [n for n in worker.get('away_machines') or []
            if (cfg['machines'].get(n) or {}).get('transport') not in (None, 'local', 'household')]
    if not away:
        return None, ''
    why = reason_here(cfg, worker, idle_fn, now)
    if not why:
        return None, ''
    for name in away:
        if probe_fn(cfg['machines'][name]).reachable:
            return name, why
    return None, ''


def track_of(cwd):
    """The copy's folder name on the other machine: `cli-` and the worktree's own name."""
    base = re.sub(r'[^A-Za-z0-9._-]', '-', os.path.basename(os.path.normpath(cwd)))[:56] or 'tree'
    return f'cli-{base}'


def remote_argv(argv, cwd, there):
    """The CLI's argv with this computer's worktree path replaced by the copy's."""
    return [a.replace(cwd, there) if isinstance(a, str) else a for a in argv]


def script(machine, track, argv):
    """cd into the copy, give it a git repository at the tree's commit (as remote.run does for checks), run the CLI."""
    root = remote.root_path(machine)
    git = (f'{{ [ -d .git ] || {{ rm -f .git; git init -q; }}; }} && git fetch -q --depth 1 {root}/repo.git tutti/{track} && '
           'git update-ref --no-deref HEAD FETCH_HEAD && git reset -q; ')
    return f'cd {root}/{track} && {git}exec {shlex.join(argv)} < /dev/null\n'


def pull_back(cfg, machine, track, cwd, run=None):
    """The copy's changes back into the worktree (the sync excludes keep .git, .env and keys untouched). The exit code."""
    excludes = [a for e in cfg['sync']['exclude'] for a in ('--exclude', e)]
    return (run or subprocess.run)(['rsync', '-a', '--delete', '-e', remote.rsh(cfg, machine), *excludes,
                f'{remote.dest(machine)}:{machine["root"]}/{track}/', f'{cwd}/'], timeout=remote.SYNC_TIMEOUT).returncode


def run(cfg, name, machine_name, argv, cwd, out, pass_through, watch, tap, why=''):
    """Runs the CLI argv on `machine_name` in a copy of `cwd`; (exit code, the last lines), like workers.run."""
    from . import workers
    machine = cfg['machines'][machine_name]
    track = track_of(cwd)
    remote.sync(cfg, machine, track, cwd)
    there = f'{machine["root"]}/{track}'
    out.write(f'tutti: {name} runs on {machine_name} ({why or "away"} here), in its copy {there}\n')
    kept = collections.deque(maxlen=workers.KEEP_LINES)
    with subprocess.Popen(remote.argv(machine, 'bash -s'), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors='replace', bufsize=1, start_new_session=os.name != 'nt') as p:
        p.stdin.write(script(machine, track, remote_argv(argv, cwd, there)))
        p.stdin.close()
        try:
            stopped = pass_through(p, out, kept, watch, tap)
        except KeyboardInterrupt:
            workers.stop_tree(p)
            raise
    back = pull_back(cfg, machine, track, cwd)
    if back != 0:
        out.write(f'tutti: the changes on {machine_name} did not come back (rsync exit {back}): the run counts as failed\n')
        return back or 1, list(kept)
    return (workers.COMPACT_RC if stopped else p.returncode), list(kept)

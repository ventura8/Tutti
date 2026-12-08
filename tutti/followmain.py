"""Tutti's services follow origin's default branch (docs/INSTALL.md, *Services follow main*).

Each service (the dashboard with its coordinator, the failover round) runs from a dedicated checkout that no agent uses for a
feature branch. Every `follow_main.minutes` it fetches the default branch from the checkout's own `origin` (never another
remote or URL) and fast-forwards; the service's code watch then restarts that service only. A failover backup's plain copy
has no git: the main machine copies its code there again whenever its commit changes (tutti/failovercmd.py).

Every service writes what it runs to `~/.cache/tutti/services/<service>.json` (version, commit, the last update's result with
the fix when it failed); the machine probe reads those files, so the Machines card shows stale or failed services."""
import json
import os
import re
import subprocess
import time

from . import __version__

SERVICES = ('dashboard', 'failover')
STATES = ('current', 'updated', 'behind', 'failed', 'copy', 'off')
DEFAULT_DIR = '~/.tutti-service/tutti'
DEFAULTS = {'enabled': True, 'minutes': 5, 'dir': DEFAULT_DIR}
COPY_STAMP = '.tutti-commit'   # a plain copy's commit, written by the main machine that copied it
SHA = re.compile(r'^[0-9a-f]{7,40}$')
TEXT_MAX = 400


def opts(cfg):
    return {**DEFAULTS, **((cfg or {}).get('follow_main') or {})}


def records_dir(home=None):
    return os.path.join(home or os.path.expanduser('~'), '.cache', 'tutti', 'services')


def _git(root, *args, run=subprocess.run, timeout=120):
    """(code, output) of one git command in root; a missing git or a hang is code 1 with its reason."""
    try:
        r = run(['git', '-C', root, *args], capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, f'git {args[0]} could not run ({e})'
    return r.returncode, (r.stdout or '').strip() or (r.stderr or '').strip()


def is_git(root):
    return os.path.exists(os.path.join(root, '.git'))


def copy_commit(root):
    """The commit a plain copy was made from (COPY_STAMP), or ''."""
    try:
        with open(os.path.join(root, COPY_STAMP), encoding='utf8') as f:
            sha = f.read(64).strip()
    except OSError:
        return ''
    return sha if SHA.match(sha) else ''


def identity(root, run=subprocess.run):
    """{version, commit, branch, kind} of the code in root: kind git (a checkout) or copy (no .git)."""
    if not is_git(root):
        return {'version': __version__, 'commit': copy_commit(root), 'branch': '', 'kind': 'copy'}
    code, sha = _git(root, 'rev-parse', 'HEAD', run=run, timeout=20)
    _c, branch = _git(root, 'symbolic-ref', '--short', '-q', 'HEAD', run=run, timeout=20)
    return {'version': __version__, 'commit': sha if code == 0 and SHA.match(sha) else '', 'branch': branch if not _c else '',
            'kind': 'git'}


def default_branch(root, run=subprocess.run):
    """origin's default branch (origin/HEAD), else main or master when origin has it, else None."""
    code, head = _git(root, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD', run=run, timeout=20)
    if not code and head.startswith('origin/'):
        return head.split('/', 1)[1]
    for name in ('main', 'master'):
        if _git(root, 'rev-parse', '--verify', '-q', f'refs/remotes/origin/{name}', run=run, timeout=20)[0] == 0:
            return name
    return None


def result(state, message, fix='', **extra):
    return {'state': state, 'message': message[:TEXT_MAX], 'fix': fix[:TEXT_MAX], **extra}


def refusal(root, branch, default, dirty, origin_url, want_url):
    """A result when the checkout must not be updated (pure), else None."""
    if want_url and origin_url != want_url:
        return result('failed', f'{root}: its origin is {origin_url or "not set"}, not the configured follow_main.origin '
                                f'({want_url}); nothing was fetched',
                      f'set the checkout\'s origin with `git -C {root} remote set-url origin {want_url}`, or correct '
                      'follow_main.origin in Settings')
    if not default:
        return result('failed', f'{root}: origin has no main or master branch to follow; nothing was fetched',
                      f'run `git -C {root} remote set-head origin --auto`, then wait for the next round')
    if branch != default:
        return result('failed', f'the service runs from {root}, which is on branch {branch or "a detached HEAD"}, not {default}: '
                                'a checkout agents use for feature work, so it is never updated by itself and runs stale code',
                      'give the service its own checkout: run `tutti follow-main setup` (it clones origin to '
                      f'{DEFAULT_DIR} and moves the services there; agents\' checkouts and worktrees are not touched)')
    if dirty:
        return result('failed', f'{root} has local changes to tracked files, so it is not fast-forwarded (nothing is overwritten)',
                      f'commit or stash them (`git -C {root} status` lists them), or run `tutti follow-main setup` for a '
                      'clean dedicated checkout')
    return None


def follow(root, cfg=None, run=subprocess.run):
    """Fetch origin's default branch and fast-forward root to it. Returns a result (state, message, fix, origin)."""
    if not is_git(root):
        return result('copy', f'{root} is a plain copy: the main machine copies its code here again whenever main moves')
    want = (opts(cfg).get('origin') or '').strip()
    _c, url = _git(root, 'remote', 'get-url', 'origin', run=run, timeout=20)
    if _c or not url:
        return result('failed', f'{root} has no origin remote, so there is nothing to follow',
                      f'set it with `git -C {root} remote add origin <the repository URL>`')
    _c, branch = _git(root, 'symbolic-ref', '--short', '-q', 'HEAD', run=run, timeout=20)
    branch = '' if _c else branch
    _d, dirty = _git(root, 'status', '--porcelain', '--untracked-files=no', run=run, timeout=60)
    why = refusal(root, branch, default_branch(root, run), bool(_d or dirty), url, want)
    if why:
        return why
    # only the configured origin, only its default branch: an explicit refspec, no tags, no other remote
    code, out = _git(root, 'fetch', '--quiet', '--no-tags', 'origin',
                     f'+refs/heads/{branch}:refs/remotes/origin/{branch}', run=run)
    if code:
        return result('failed', f'git fetch from origin failed in {root} ({out[:200]}); nothing changed',
                      'check this machine reaches the repository (network, VPN, `git -C <checkout> fetch origin`); it retries by '
                      'itself next round')
    _c, origin = _git(root, 'rev-parse', f'refs/remotes/origin/{branch}', run=run, timeout=20)
    _c, head = _git(root, 'rev-parse', 'HEAD', run=run, timeout=20)
    if origin == head:
        return result('current', f'{root} is on origin/{branch}', origin=origin)
    code, out = _git(root, 'merge', '--ff-only', '--quiet', f'refs/remotes/origin/{branch}', run=run)
    if code:
        return result('failed', f'{root} could not be fast-forwarded to origin/{branch} ({out[:200]}): it has commits origin lacks',
                      f'run `tutti follow-main setup` for a clean dedicated checkout, or reset it: `git -C {root} reset --hard '
                      f'origin/{branch}` (drops its own commits)', origin=origin)
    return result('updated', f'{root} moved {head[:12]} -> {origin[:12]}; the service restarts onto it by itself', origin=origin)


def write_record(service, root, res, started, folder=None, now=None):
    """The service's record: the code it runs (started: its identity when it started) and the last update's result."""
    folder = folder or records_dir()
    os.makedirs(folder, exist_ok=True)
    rec = {'service': service, 'version': started.get('version', ''), 'commit': started.get('commit', ''),
           'branch': started.get('branch', ''), 'kind': started.get('kind', ''), 'root': root, 'at': int(now or time.time()),
           'pid': os.getpid(), **res}
    path = os.path.join(folder, f'{service}.json')
    tmp = f'{path}.tmp'
    with open(tmp, 'w', encoding='utf8') as f:
        json.dump(rec, f, separators=(',', ':'))
    os.replace(tmp, path)
    return rec


def _lock(root):
    """A non-blocking lock per checkout: the dashboard and the failover round of one machine never update it at once."""
    import fcntl
    folder = records_dir()
    os.makedirs(folder, exist_ok=True)
    f = open(os.path.join(folder, f'.lock-{abs(hash(os.path.realpath(root))) % 10**8}'), 'w', encoding='utf8')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


class Follower:
    """One service's round: follow main at most every follow_main.minutes, and keep its record current."""

    def __init__(self, cfg, root, service, run=subprocess.run, clock=time.time, lock=_lock, folder=None):
        self.cfg, self.root, self.service, self.run, self.clock, self.lock, self.folder = cfg, root, service, run, clock, lock, folder
        self.started = identity(root, run)
        self.last, self.res = 0.0, result('current', 'not checked yet')

    def tick(self):
        o = opts(self.cfg)
        now = self.clock()
        if now - self.last < float(o['minutes']) * 60:
            return None
        self.last = now
        if not o.get('enabled', True):
            self.res = result('off', 'follow_main.enabled is off: this service is not updated by itself',
                              'turn on "Services follow main" in Settings')
        else:
            held = self.lock(self.root)
            if held is None:   # the machine's other service is updating this checkout right now
                return None
            try:
                self.res = follow(self.root, self.cfg, self.run)
            finally:
                held.close()
        return write_record(self.service, self.root, self.res, self.started, self.folder, now)


def start(cfg, stop, root, service, every=60, follower=None, thread=None):
    """The dashboard's thread: a Follower's tick every minute (it acts every follow_main.minutes)."""
    import threading

    from . import procs
    if follower is None and not procs.daemons_allowed():   # never a real fetch from a test
        return None
    f = follower or Follower(cfg, root, service)

    def loop():
        while True:
            try:
                f.tick()
            except OSError as e:   # a full disk must not end the dashboard; the next round tries again
                import sys
                sys.stderr.write(f'tutti: follow-main round failed ({e}); trying again next round\n')
            if stop.wait(every):
                return
    t = (thread or threading.Thread)(target=loop, daemon=True, name='tutti-follow-main')
    t.start()
    return t


# --- the probe: one `V <json>` line per service record (tutti/remote.py) ---

PROBE = ('for f in "$HOME"/.cache/tutti/services/*.json; do [ -f "$f" ] && printf \'V %s\\n\' "$(head -c 2000 "$f" | tr -d \'\\n\')"; '
         'done; ')
_SERVICE = re.compile(r'^[a-z][a-z-]{0,23}$')
_VERSION = re.compile(r'^[0-9][0-9A-Za-z.+-]{0,30}$')


def _text(v, n=TEXT_MAX):
    return v[:n] if isinstance(v, str) else ''


def parse_line(line):
    """A service record from a probe line (another machine's file: every field checked), or None."""
    try:
        rec = json.loads(line[2:])
    except (ValueError, TypeError):
        return None
    if not isinstance(rec, dict) or not _SERVICE.match(str(rec.get('service', ''))):
        return None
    version, commit, state = rec.get('version'), rec.get('commit'), rec.get('state')
    at = rec.get('at')
    return {'service': rec['service'], 'version': version if isinstance(version, str) and _VERSION.match(version) else '',
            'commit': commit if isinstance(commit, str) and SHA.match(commit) else '',
            'state': state if state in STATES else 'failed', 'branch': _text(rec.get('branch'), 100),
            'message': _text(rec.get('message')), 'fix': _text(rec.get('fix')),
            'origin': rec['origin'] if isinstance(rec.get('origin'), str) and SHA.match(rec['origin']) else '',
            'at': at if isinstance(at, (int, float)) and not isinstance(at, bool) else 0}


def parse(lines):
    return [r for r in (parse_line(x) for x in lines if x.startswith('V ')) if r]


def newest_origin(items):
    """The newest origin commit any service saw (the one with the latest record)."""
    seen = [(s.get('at') or 0, s['origin']) for m in items for s in (m.get('services') or []) if s.get('origin')]
    return max(seen)[1] if seen else ''


def annotate(items, now=None, stale_after=3600):
    """Each machine's services get `stale` (a commit other than main's newest) and `old` (no record for an hour) with why."""
    head = newest_origin(items)
    now = now or time.time()
    for m in items:
        for s in m.get('services') or []:
            s['stale'] = bool(head and s['commit'] and not head.startswith(s['commit']) and not s['commit'].startswith(head))
            s['old'] = bool(s['at']) and now - s['at'] > stale_after
            s['why'] = why(s, head)
    return items


def why(s, head):
    """One sentence for the card: what runs, whether it is behind main, and the fix."""
    if s['state'] in ('failed', 'off'):
        return f'{s["message"]}. Fix: {s["fix"]}' if s['fix'] else s['message']
    if s.get('old'):
        return f'its record is over an hour old: the {s["service"]} service may be stopped (systemctl --user status tutti-{s["service"]})'
    if s.get('stale'):
        return (f'runs {s["commit"][:12]} while main is at {head[:12]}: it moves onto main by itself within a few minutes '
                '(a copy: at the main machine\'s next failover round)')
    return 'on main'


# --- `tutti follow-main setup`: a dedicated checkout for the services ---

def setup(cfg, root, run=subprocess.run, platform=None, home=None, say=print):
    """Clone origin into follow_main.dir (once) and point the dashboard's and failover's user services at it, then restart
    each. The checkout it came from (and every agent worktree) is left as it is. Returns an exit code."""
    from . import failovercmd, install
    home = home or os.path.expanduser('~')
    d = opts(cfg)['dir']
    dest = os.path.join(home, d[2:]) if d.startswith('~/') else os.path.expanduser(d)
    want = (opts(cfg).get('origin') or '').strip()
    code, url = _git(root, 'remote', 'get-url', 'origin', run=run, timeout=20) if is_git(root) else (1, '')
    url = want or (url if not code else '')
    if not url:
        say(f'follow-main setup: {root} has no origin and follow_main.origin is not set, so there is nothing to clone; '
            'set follow_main.origin in Settings to the repository URL')
        return 1
    if is_git(dest):
        code, have = _git(dest, 'remote', 'get-url', 'origin', run=run, timeout=20)
        if code or have != url:
            say(f'follow-main setup: {dest} already exists with origin {have or "unset"}, not {url}; nothing changed. Move it '
                'away or set follow_main.dir to another folder')
            return 1
    elif os.path.exists(dest) and os.listdir(dest):
        say(f'follow-main setup: {dest} exists and is not a checkout; nothing changed. Empty it or set follow_main.dir')
        return 1
    else:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        code, out = _git(os.path.dirname(dest), 'clone', '--quiet', '--no-tags', '--', url, dest, run=run, timeout=600)
        if code:
            say(f'follow-main setup: git clone of {url} failed ({out[:200]}); nothing changed. Check this machine reaches it')
            return 1
    res = follow(dest, cfg, run)
    if res['state'] == 'failed':
        say(f'follow-main setup: {res["message"]}. Fix: {res["fix"]}')
        return 1
    return _point_services(cfg, dest, run, platform or install.platform_name(), home, say, failovercmd, install)


def _point_services(cfg, dest, run, platform, home, say, failovercmd, install):
    if platform not in ('linux', 'wsl'):
        say(f'follow-main setup: {dest} is ready; on {platform} start the dashboard from it with `tutti setup` run from '
            f'{dest}/bin/tutti (only systemd user services are moved by this command)')
        return 0
    tutti, cfg_path = os.path.join(dest, 'bin', 'tutti'), os.path.abspath(cfg['_path'])
    units = os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.join(home, '.config'), 'systemd', 'user')
    files, _cmds = install.service_plan(platform, home, tutti=tutti, config_path=cfg_path)
    moved = []
    for path, text in files:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf8') as f:
            f.write(text)
        moved.append(f'{install.SERVICE}.service')
    fo = os.path.join(units, failovercmd.UNIT)
    if os.path.exists(fo):
        with open(fo, 'w', encoding='utf8') as f:
            f.write(failovercmd.unit_text(tutti, cfg_path))
        moved.append(failovercmd.UNIT)
    run(['systemctl', '--user', 'daemon-reload'], capture_output=True, check=False)
    for unit in moved:
        run(['systemctl', '--user', 'enable', unit], capture_output=True, check=False)
        run(['systemctl', '--user', 'restart', unit], capture_output=True, check=False)
    say(f'follow-main setup: {", ".join(moved)} now run from {dest} and follow origin\'s main by themselves; '
        'agents\' checkouts and worktrees were not touched')
    return 0

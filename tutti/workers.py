"""Outside workers: other vendors' CLI agents (Cursor, Antigravity, Claude) and local models. The orchestrator briefs them,
reviews their diff, then gates it; a worker never commits."""
import collections
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import urllib.request

from . import awayrun, config, inuse, readers

STANDING = ['Work only inside the current directory.', 'Do not commit, push or deploy: leave your edits uncommitted for review.',
            'Do not read or print secrets (.env files, tokens, keys).',
            'This task is already managed by Tutti: do not call its MCP tools for claiming, leasing, delegating or reporting.']


def brief(cfg, task, files=()):
    """The full brief: the task, the files involved, the project's rules and the standing rules."""
    lines = [task.strip(), '']
    if files:
        lines += ['Files involved:'] + [f'- {f}' for f in files] + ['']
    lines += ['Rules:'] + [f'- {r}' for r in [*cfg['brief']['rules'], *STANDING]]
    return '\n'.join(lines)


PLACEHOLDER = re.compile(r'\{(prompt|log)\}')


def command(worker, prompt, log=None):
    """The worker's argv: `{prompt}` is the brief, `{log}` a log file of this run (agy --log-file {log}, where its
    permission denials are written). Without a log path an argument pair ending in `{log}` is dropped."""
    out = []
    for a in worker['command']:
        if '{log}' in a and not log:
            if out and out[-1].startswith('-'):
                out.pop()
            continue
        # one pass over the template: a prompt that mentions {log} keeps it as written
        out.append(PLACEHOLDER.sub(lambda m: {'prompt': prompt, 'log': log or ''}[m.group(1)], a))
    return out


def pairs(args):
    """[(flag, value or None) or (word, None)] of an argument list: `--x v` is one pair when v does not start with `-`."""
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a.startswith('-') and i + 1 < len(args) and not args[i + 1].startswith('-'):
            out.append((a, args[i + 1]))
            i += 2
        else:
            out.append((a, None))
            i += 1
    return out


def with_args(argv, extra):
    """The worker's argv with an account's extra arguments: a `--flag value` the command already has gets the account's value
    (agy-claude's `--settings` replaces the worker's per-command allow list, its `--model` the default), the rest is added."""
    out = list(argv)
    for flag, value in pairs(list(extra)):
        at = out.index(flag) if flag.startswith('-') and value is not None and flag in out[1:] else -1
        if at > 0 and at + 1 < len(out) and not out[at + 1].startswith('-'):
            out[at + 1] = value
        else:
            out += [flag] if value is None else [flag, value]
    return out


def selector_value(args, selector):
    """One explicit selector flag and value, or None for a missing, ambiguous or malformed binding."""
    if not isinstance(selector, str) or not selector.startswith('-') or selector == '-' or '=' in selector:
        return None
    if any(isinstance(arg, str) and arg.startswith(selector + '=') for arg in args):
        return None
    values = [value for flag, value in pairs(args) if flag == selector]
    return values[0] if len(values) == 1 and isinstance(values[0], str) and values[0] else None


KNOWN_SELECTORS = ('--model', '-m', '--account', '--profile')   # flags that pick a model or account in the CLIs Tutti drives


def derive_selector(args_by_account):
    """The flag that tells a shared worker's accounts apart when the config names none: a well-known model or account flag
    that every linked account passes once, with a different value each. None when there is no such flag (then the owner
    names it: workers.<n>.chat_account_selector)."""
    lists = list(args_by_account.values())
    if len(lists) < 2:
        return None
    for flag in KNOWN_SELECTORS:
        values = [selector_value(a or [], flag) for a in lists]
        if all(values) and len(set(values)) == len(values):
            return flag
    return None


def _tagged(name):
    """Ollama's own identity for a model: an untagged `llama3` is `llama3:latest`."""
    return name if ':' in name.rsplit('/', 1)[-1] else f'{name}:latest'


def _ollama_model_names(data):
    """The models an /api/tags answer lists, tagged; ValueError when the answer has another shape."""
    models = data.get('models') if isinstance(data, dict) else None
    if not isinstance(models, list):
        raise ValueError('no "models" list')
    return {_tagged(m[k]) for m in models if isinstance(m, dict) for k in ('name', 'model') if isinstance(m.get(k), str) and m[k]}


def available(worker, timeout=3):
    """(usable now?, a note). A CLI worker needs its binary on PATH; an ollama worker needs its server and its model."""
    if worker['kind'] == 'cli':
        exe = shutil.which(worker['command'][0])
        return (True, exe) if exe else (False, f'{worker["command"][0]} is not on PATH: install it and sign in once')
    model = worker['model']
    try:
        with urllib.request.urlopen(config.ollama_url(worker['host'], '/api/tags'), timeout=timeout) as r:
            names = _ollama_model_names(json.loads(r.read().decode()))
    except ValueError as e:
        return False, f'{worker["host"]} answered /api/tags with something that is not an ollama model list ({e}): is it an ollama server?'
    except OSError as e:
        return False, f'{worker["host"]} does not answer ({e}): start the model server or its tunnel'
    if _tagged(model) not in names:
        pull = f'OLLAMA_HOST={shlex.quote(worker["host"])} ollama pull {shlex.quote(model)}'
        return False, f'model missing: {model}: {pull}'
    return True, f'{model} at {worker["host"]}'


def statuses(cfg, available_fn=None):
    """{worker: (ready, note)}: every worker asked at once. The one status `tutti workers`, the dashboard's Workers card, its
    Local models cards and Needs you all show (a local model is ready when its server answers through the worker's own host,
    its tunnel included, whatever the machine's ssh probe says)."""
    from concurrent.futures import ThreadPoolExecutor
    available_fn = available_fn or available
    names = list(cfg['workers'])
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(names)))) as pool:
        return dict(zip(names, pool.map(lambda n: available_fn(cfg['workers'][n]), names), strict=True))


def listing(cfg, available_fn=None):
    rows = []
    checks = statuses(cfg, available_fn)
    for name, w in cfg['workers'].items():
        ok, note = checks[name]
        rows.append(f'{name:12} {w["kind"]:7} {"ready" if ok else "DOWN":6} {note}')
    return '\n'.join(rows) or 'no workers in the config: add a workers: section (tutti.config.example.yaml)'


KEEP_LINES = 2000
# secrets a worker never needs (it edits a worktree; Tutti pushes, opens pull requests and asks scouts itself): a worker steered
# by a prompt injected through a repository, an issue or a Sentry event cannot hand them on (docs/SECURITY-AUDIT-2026-11.md)
NOT_FOR_WORKERS = ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN', 'GITLAB_TOKEN', 'SENTRY_AUTH_TOKEN',
                   'TUTTI_SENTRY_DSN', 'TUTTI_GROK_KEY', 'TUTTI_GROK_URL', 'NPM_TOKEN', 'NODE_AUTH_TOKEN', 'TWINE_PASSWORD',
                   'PYPI_TOKEN', 'SONAR_TOKEN', 'CODECOV_TOKEN', 'DOCKER_PASSWORD', 'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN')


def worker_env(cfg, base=None):
    """The environment of a worker or a reviewer: this one without NOT_FOR_WORKERS and the variables that hold a scout's
    webhook URL and key (scouts.<name>.url_env, key_env). The worker CLI's own sign-in (its config files, its own API key
    variable) stays."""
    base = os.environ if base is None else base
    drop = set(NOT_FOR_WORKERS)
    for sc in ((cfg or {}).get('scouts') or {}).values():
        drop |= {sc.get(k) for k in ('url_env', 'key_env') if isinstance(sc, dict) and isinstance(sc.get(k), str)}
    return {k: v for k, v in base.items() if k not in drop}



TERM_WAIT = 10   # seconds a CLI stopped at the threshold gets to exit before it is killed
COMPACT_RC = 76   # the run was stopped at the context threshold, to be started again with a handoff (tutti/autocompact.py)


# A path in a brief that names a file under a .tutti-state folder: absolute, `~/...`, `$HOME/...`, or relative to the repo.
GUIDE_SUFFIX = r'\.(?:patch|diff|log|md|txt)'
GUIDE_FILE = re.compile(r'(?<![^\s\'"`,;(=:])((?:[^\s\'"`,;()]*/)?\.tutti-state/[^\s\'"`,;()]+' + GUIDE_SUFFIX + ')')
HOME_PREFIX = re.compile(r'^(?:\$HOME|\$\{HOME\})(?=/)')


def repo_roots(cwd):
    """The folders a relative guide path in a brief is tried against: the worktree, and the checkout it belongs to (a linked
    worktree's `.git` file names `<checkout>/.git/worktrees/<n>`), where the repo's own .tutti-state folder lives."""
    if not cwd:
        return []
    roots = [os.path.abspath(cwd)]
    try:
        with open(os.path.join(cwd, '.git'), encoding='utf8') as f:
            gitdir = f.read().strip()
    except OSError:
        return roots
    if gitdir.startswith('gitdir:'):
        parts = os.path.realpath(os.path.join(cwd, gitdir[7:].strip())).split(os.sep)
        if len(parts) > 3 and parts[-3] == '.git' and parts[-2] == 'worktrees':
            roots.append(os.sep.join(parts[:-3]) or os.sep)
    return roots


def guide_path(m, bases=()):
    """The real file a brief's path names, or None. `~/x` and `$HOME/x` are the home folder's, a relative path is tried against
    each of `bases` (the repo); the result must be an existing file with an allowed suffix whose real path (`..` and symlinks
    resolved) sits under a .tutti-state folder. `..` in the path as written, or `~user`, is refused."""
    home = os.path.expanduser('~')
    if m.startswith('~/'):
        m = home + m[1:]
    elif HOME_PREFIX.match(m):
        m = home + HOME_PREFIX.sub('', m)
    if '..' in m.split('/') or m.startswith('~'):
        return None
    for base in [None] if os.path.isabs(m) else bases:
        real = os.path.realpath(m if base is None else os.path.join(base, m))
        if '.tutti-state' in real.split(os.sep) and re.search(GUIDE_SUFFIX + '$', real) and os.path.isfile(real):
            return real
    return None


def guide_files(task, bases=()):
    """Files the brief points to as guides (an earlier attempt's diff, a run log) under a .tutti-state folder: read-only
    grants, so agy can open them (2026-11-22: a redo task stopped on "read_file ... auto-denied"). Written as an absolute
    path, `~/...`, `$HOME/...` or relative to the repo (`bases`, see repo_roots). Only existing files with these suffixes;
    never a config or credential file."""
    found = (guide_path(m, bases) for m in GUIDE_FILE.findall(str(task or '')))
    return sorted({f for f in found if f})


def grant_tree(argv, cwd, reads=()):
    """A headless CLI with an allow-list (a JSON settings argument with permissions.allow, as agy's --settings) may read and
    write its own worktree: `read_file(<tree>)` and `write_file(<tree>)` are added, never a wider grant. Without them agy
    auto-denies every file read in headless mode and the run ends with no output (2026-11-14: 23 wasted agy runs)."""
    if not cwd:
        return argv
    tree = os.path.abspath(cwd)
    out = []
    for a in argv:
        data = None
        if a.lstrip().startswith('{'):
            try:
                data = json.loads(a)
            except ValueError:
                data = None
        perms = data.get('permissions') if isinstance(data, dict) else None
        allow = perms.get('allow') if isinstance(perms, dict) else None
        if isinstance(allow, list):
            want = (f'read_file({tree})', f'write_file({tree})', *[f'read_file({os.path.abspath(r)})' for r in reads])
            perms['allow'] = [*allow, *[g for g in want if g not in allow]]
            a = json.dumps(data, separators=(',', ':'))
        out.append(a)
    return out


def stop_tree(p):
    """SIGTERM to the process group the CLI leads (its own session: the pid we started and every child, even one forked
    after a /proc scan); on Windows its process tree."""
    if os.name == 'nt':
        from . import handover
        handover.end_tree(p.pid)
        return
    import signal
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:
        pass


def run(cfg, name, task, files=(), cwd=None, out=None, extra=(), log=None, reads=()):
    """Runs a CLI worker on a brief in `cwd` (give each worker its own worktree). Its output is passed through as it comes and
    the last lines are kept, so a limit message in them can be read. Returns (exit code, the last lines); COMPACT_RC when it
    was stopped at the autocompact threshold (a CLI without native compaction whose output shows its context use)."""
    from . import autocompact
    worker = cfg['workers'][name]
    out = out or sys.stdout
    kept = collections.deque(maxlen=KEEP_LINES)
    argv = grant_tree(with_args(command(worker, brief(cfg, task, files), log), extra), cwd, [*guide_files(task, repo_roots(cwd)), *reads])
    env = {**worker_env(cfg), **autocompact.env_for(cfg, worker)}
    watch = autocompact.Watch(cfg, worker)
    tap = readers.UsageTap()   # a claude worker whose command prints stream-json reports the weekly usage as it works
    away, why = awayrun.target(cfg, worker) if cwd and worker.get('away_machines') else (None, '')
    if away:   # this computer is in use or quiet: the CLI runs on a machine where it is signed in (tutti/awayrun.py, t183)
        try:
            return awayrun.run(cfg, name, away, argv, cwd, out, pass_through, watch, tap, why)
        finally:
            readers.note_usage(cfg, name, tap)
    # the use lock: `tutti update` never replaces the program while this run uses it (tutti/inuse.py)
    with inuse.using(config.state_dir(cfg), argv[0]):
        try:
            started = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, errors='replace', bufsize=1, env=env, start_new_session=os.name != 'nt')
        except FileNotFoundError:   # a missing program or folder is the machine's state, said plainly, never a crash (t431)
            line = missing_line(name, argv[0], cwd)
            out.write(line + '\n')
            out.flush()
            return MISSING_RC, [line]
        with started as p:
            limit = Deadline(p, max_minutes(worker))
            try:
                stopped = pass_through(p, out, kept, watch, tap)
            except KeyboardInterrupt:   # its own session gets no Ctrl-C from the terminal: it is ended with us
                stop_tree(p)
                raise
            finally:
                limit.cancel()
                readers.note_usage(cfg, name, tap)
    if limit.expired:
        line = timeout_line(name, limit.minutes)
        out.write(line + '\n')
        out.flush()
        return TIMEOUT_RC, [*kept, line]
    return (COMPACT_RC if stopped else p.returncode), list(kept)


TIMEOUT_RC = 124   # timeout(1)'s code: the run hit workers.<name>.max_minutes and was stopped
MAX_MINUTES = 90   # a worker run's wall-clock limit unless workers.<name>.max_minutes says otherwise; 0 turns it off
TIMEOUT_WORDS = 'tutti: the worker ran past its time limit'


def max_minutes(worker):
    """The run's wall-clock limit in minutes (workers.<name>.max_minutes, default MAX_MINUTES); 0 or less: none."""
    try:
        return float(worker.get('max_minutes', MAX_MINUTES))
    except (TypeError, ValueError):
        return float(MAX_MINUTES)


def timeout_line(name, minutes):
    return (f'{TIMEOUT_WORDS}: stopped after {minutes:g} min (workers.{name}.max_minutes) with everything it started; '
            'the attempt counts as failed: split the task, or raise the limit if this work needs longer')


class Deadline:
    """A hard wall-clock limit on one worker process (t934: one run held its agent and quota for 94 minutes). On expiry
    its whole process group gets SIGTERM, then SIGKILL after TERM_WAIT, so a hung CLI and its children end and the output
    loop sees the pipe close."""

    def __init__(self, p, minutes, timer=threading.Timer):
        self.p, self.minutes, self.expired = p, minutes, False
        self.timer = timer(minutes * 60, self.fire) if minutes > 0 else None
        if self.timer:
            self.timer.daemon = True
            self.timer.start()

    def fire(self):
        if self.p.poll() is not None:
            return
        self.expired = True
        stop_tree(self.p)
        try:
            self.p.wait(timeout=TERM_WAIT)
        except subprocess.TimeoutExpired:   # it ignored SIGTERM
            kill_tree(self.p)

    def cancel(self):
        if self.timer:
            self.timer.cancel()


def kill_tree(p):
    """SIGKILL to the process group (Windows: the tree, as stop_tree)."""
    if os.name == 'nt':
        stop_tree(p)
        return
    import signal
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        p.kill()


MISSING_RC = 127   # the shell's "command not found"
MISSING_WORDS = 'tutti: the worker could not start'


def missing_line(name, program, cwd):
    """Why a worker's program could not be started: its start folder is gone, or the program is not installed here."""
    if cwd and not os.path.isdir(cwd):
        return f'{MISSING_WORDS}: its start folder {cwd} does not exist on this machine (nothing was changed)'
    return (f'{MISSING_WORDS}: its program `{os.path.basename(str(program))}` is not installed on this machine or not on PATH: '
            f'install it, or set workers.{name}.command to its full path')


def pass_through(p, out, kept, watch, tap=None):
    """The CLI's output passed through and kept; True when it was stopped at the autocompact threshold."""
    for line in p.stdout:
        out.write(line)
        out.flush()
        kept.append(line.rstrip('\n'))
        if tap:
            tap.feed(line)
        if watch.line(line) and p.poll() is None:   # only a run still going is stopped; a final status line is not
            stop_tree(p)   # the CLI and everything it started: no child outlives the stop (t128)
            try:
                p.wait(timeout=TERM_WAIT)
            except subprocess.TimeoutExpired:   # it ignored SIGTERM: the restart must not hang on it
                p.kill()
            finally:
                stop_tree(p)   # a child that ignored the first signal or outlived its parent
            out.write(f'tutti: context at {watch.pct:g} % (autocompact.threshold_pct {watch.limit}): stopped, restarting '
                      'with a handoff\n')
            return True
    return False



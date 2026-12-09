"""Finds, loads and checks tutti.config.yaml. Everything personal (hosts, paths, accounts) lives in that file, never in code."""
import copy
import json
import math
import os
import re
import subprocess
import sys

from . import files, organization, slotcpus

PROJECT_NAME = 'tutti.config.yaml'
NAMES = (PROJECT_NAME, 'tutti.config.yml', 'tutti.config.json')
# Under XDG: the canonical name first, then the project-style name as a fallback.
XDG_NAMES = ('config.yaml', PROJECT_NAME)
TRANSPORTS = ('local', 'ssh', 'wsl', 'android', 'household')   # household: another member's machine, run by its owner's Tutti
RUNNERS = ('docker', 'shell', 'native')
# A Termux machine (transport android): one light run at a time, little memory, locks in Termux's own tmp (Android has no /tmp)
ANDROID_DEFAULTS = {'port': 8022, 'slots': 1, 'min_free_gb': 2, 'lock_prefix': '/data/data/com.termux/files/usr/tmp/tutti-slot-'}
# Ollama serves plain HTTP on localhost or through an ssh tunnel; a host written with its own scheme
# (https://proxy:443) keeps it.
OLLAMA_SCHEME = 'http'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ROOT, 'tutti.config.example.yaml')
# Insights skip events older than this: the test suite's fake crashes leaked into real telemetry until #4268 (t334, t975)
IGNORE_BEFORE = '2026-12-09T13:44:18+00:00'

DEFAULTS = {
    'project': {'worktrees': '.', 'state': '~/.local/state/tutti'},
    'machines': {},
    # time.zone: what local time means (owner hours, quiet hours, tariffs, what the CLI prints): auto detects this
    # computer's IANA zone (tutti/tz.py), daylight saving included; an IANA name such as Europe/Bucharest overrides it
    'time': {'zone': 'auto'},
    'runner': {'kind': 'shell', 'memory_gb': 12, 'cpus': 8, 'env': {}, 'args': [], 'prelude': ''},
    'routing': {'order': []},
    'sync': {'exclude': ['/.git', '.env', '.env.*', '*.key', '*.pem'], 'ensure_dirs': []},
    'workers': {},
    'devices': {},
    'brief': {'rules': []},
    'accounts': {},
    'ship': {'protected': ['main', 'master'], 'add': ['.'], 'checks': [], 'full_checks': []},
    # watch_scripts: script names whose running processes are jobs; watch_agents: agent CLIs shown by process; task_globs:
    # an agent session's background task outputs (shown by time only); shapes: a job kind's known phases or counted lines
    # (docs/DASHBOARD.md, *Progress*); typical_minutes: the rough estimate for an agent kind before any run of it finished
    # bind: the address the dashboard listens on (127.0.0.1; another needs sign-in); origins: https names it is reached at
    # through a proxy (a LAN or household address; sign-in required)
    'dashboard': {'port': 4777, 'bind': '127.0.0.1', 'origins': [], 'refresh_seconds': 10, 'probe_seconds': 30, 'stall_minutes': 10,
                  'watch_scripts': [],
                  'watch_agents': [], 'task_globs': [], 'shapes': {}, 'typical_minutes': {'agent': 20, 'agent task': 15, 'conduct': 30}},
    # test.prepare: steps a command needs first ({when: regex, run: cmd}); test.no_coverage: how a run with coverage off looks
    # test.slot_cpu_env: every run gets TUTTI_SLOT_CPUS and the test tools' worker knobs (tutti/slotcpus.py); false leaves them alone
    'test': {'prepare': [], 'no_coverage': '', 'slot_cpu_env': True},
    # delegate: `tutti run --repo`; checks default to ship.checks, worktrees go under project.worktrees/<prefix><id>
    # fix_rounds: how many times a failing check's errors go back to the same worker in the same worktree (0: never)
    # remote_track: base name for per-run remote copies (`<base>-<run-id>`); --remote-track / --track keep a shared folder
    'delegate': {'checks': None, 'prefix': 'tutti-run-', 'remote_track': 'tutti-run', 'fix_rounds': 3, 'base_check': True},
    # review: `tutti pr review`; who to ask, how long to wait for them, and which cheap workers review when none answers
    # coderabbit: wait (default; no merge until CodeRabbit reviewed), fallback, skip or skip-when-unavailable; repos.<owner/name>
    'review': {'reviewers': [], 'timeout_minutes': 20, 'poll_seconds': 30, 'fallback': [],
               'coderabbit': 'wait', 'greptile': 'wait', 'repos': {},
               'modes': {},    # modes.<reviewer>: never, on_pr_open, on_new_pushes (default) or on_pr_ready_to_merge
               'rounds': {}},   # rounds.<reviewer or local>: how often each is asked per pull request (1; 0: never)
    # main: `tutti conduct`; the main (conductor) agent, the ones that take over when its quota is out, a command per agent
    # when it conducts (default: its worker command), extra ask-first actions, how often the run checks the readings
    # autopilot: `tutti autopilot`; accounts whose pace triggers it, the escalation ladder of retries, how many runs at once,
    # when a task is parked for a person, and the repos it may work in ({name: {path, check, where, pr, commit, trailers, gaps,
    # land, base}}); fill_room: free room on the trigger accounts is filled from the repos' sources by itself (tutti/fill.py);
    # auto_review: a result to review is reviewed by review.fallback and landed by its repo's `land` (merge, pr or branch)
    'autopilot': {'enabled': False, 'accounts': [], 'ladder': [], 'fresh_fallback_accounts': [], 'max_parallel': None,
                  'no_progress': 3, 'max_attempts': 12, 'repos': {},
                  'checkpoint_minutes': 5, 'quiet_hours': [], 'fill_room': True, 'auto_review': True, 'stuck_minutes': 30,
                  'orphan_minutes': 120},
    # depbots: dependency bots' pull requests and vulnerability reports as autopilot tasks (tutti/depbots.py,
    # docs/SECURITY-INTAKE.md): the bots whose pull requests are dependency updates (authors and optional branch prefixes; match: a
    # regex the title or branch must hold), the scanners whose review comments are security findings, how often to read
    'depbots': {'enabled': True, 'every_minutes': 360, 'group_trivial': True,
                'bots': [{'name': 'dependabot', 'authors': ['dependabot[bot]'], 'branch_prefixes': ['dependabot/']},
                         {'name': 'cursor', 'authors': ['cursor[bot]'], 'branch_prefixes': ['cursor/'],
                          'match': r'\bbump\b|\bupgrade\b|\bdependenc|\bcve-|\bghsa-|vulnerab'}],
                'scanners': [{'name': 'cursor', 'authors': ['cursor[bot]']}, {'name': 'greptile', 'authors': ['greptile-apps[bot]']}]},
    # dependabot: auto-merge policy for Dependabot pull requests (patch, minor or none; default minor).
    # Major-version bumps are refused unless the pull request carries the `owner-approved` label.
    'dependabot': {'auto_merge': 'minor'},
    # pacing: the owner's own prompting (tutti/owner.py): the weekly schedule that seeds the learned weekday x hour profile
    # (days, hours of the reserve window, the local window, points per owner hour, the UTC offset; None: this computer's),
    # the mode (auto, active, away, vacation-until-YYYY-MM-DD), the owner hours with no rise after which auto says away,
    # and the accounts the owner prompts on (None: the main agent's)
    'pacing': {'schedule': {'days': ['mon', 'tue', 'wed', 'thu', 'fri'], 'hours': 8, 'window': '01-14', 'rate': 1.0,
                            'utc_offset': None},
               'mode': 'auto', 'away_after_hours': 3, 'accounts': None},
    # scouts: helpers that are not workers (Grok Bot's webhook routine): asked questions, they answer on a GitHub issue
    'scouts': {},
    # linear: two-way sync between Tutti's backlog and Linear issues (tutti/linearsync.py, docs/LINEAR.md).
    # API key lives in ~/.config/tutti/linear.env as TUTTI_LINEAR_KEY=..., never in this file.
    'linear': {'enabled': False, 'workspace': '', 'team': '', 'projects': {}, 'state_map': {}},
    # telemetry: crash reports and usage statistics (docs/TELEMETRY.md); recorded locally always, sent only with consent.
    # sentry_dsn: prefer $TUTTI_SENTRY_DSN or ~/.config/tutti/telemetry.env (`tutti telemetry setup`); endpoint: your own
    # collector instead of Sentry; environment: Sentry's environment tag
    'telemetry': {'sentry_dsn': '', 'endpoint': '', 'environment': 'production', 'ignore_before': IGNORE_BEFORE},
    # self_improve: crashes and insights become autopilot tasks, PRs and (where a project allows) merges and patch releases;
    # home: the project Tutti's own fixes go to (docs/TELEMETRY.md, *Self-improvement*); auto_accept: a Sentry or scout triage
    # task joins the queue by itself, no `tutti backlog accept` (still the 3-a-day cap and the dedupe)
    'self_improve': {'enabled': True, 'auto_accept': True, 'every_hours': 6, 'max_new_per_day': 3, 'min_count': 3, 'home': ''},
    # welcome: the welcome-back summary for every user (tutti/welcome.py); away_hours: None is pacing.away_after_hours
    'welcome': {'enabled': True, 'away_hours': None, 'ai': True},
    # failover: the backup main machine (tutti/failover.py, docs/FAILOVER.md): backup '' elects one, 'none' turns it off; the
    # main is silent `minutes` before the backup takes over; Tutti returns after `failback_minutes` healthy; the state's budget
    'failover': {'backup': '', 'minutes': 5, 'failback_minutes': 5, 'sync_seconds': 60, 'dir': '~/.tutti-failover', 'reach': {},
                 'addresses': {}, 'budget_mb': 50, 'delta_kb': 512, 'runs_keep': 200, 'runs_days': 14, 'log_mb': 2, 'junk_days': 3},
    # ai_assist: Tutti uses AI, local and online, to make itself better (tutti/aiassist.py, docs/TELEMETRY.md, *AI assist*);
    # off until an admin opts in; local, online and online_code (code to online models) are separate switches
    'ai_assist': {'enabled': False, 'local': True, 'online': False, 'online_code': False, 'auto_tune': True, 'every_hours': 6,
                  'max_proposals': 5, 'local_worker': '', 'scout': '', 'research_every': '7d', 'online_worker': ''},
    # autocompact: a worker agent's context is compacted at threshold_pct of its window (tutti/autocompact.py); the
    # dashboard can change the percentage; context_tokens is the window when workers.<w>.context_tokens does not say
    'autocompact': {'enabled': True, 'threshold_pct': 60, 'context_tokens': 200000},
    # agents: `tutti agents count` (tutti/subagents.py): the most live Claude subagents a session may have, and how long a quiet
    # transcript still counts as live
    'agents': {'max_claude_subagents': 3, 'subagent_active_seconds': 900},
    # user: who this Tutti works for (docs/HOUSEHOLD.md): the name (default: the login's) and the weight of its share of the
    # household's machines. household: the coordinator's port and bind address, how long a task's lease lasts without a
    # heartbeat, when a member with no slot counts as starved, how long before a reset an account's spare room may be shared
    # (accounts.<n>.share_spare), and how long a call to the coordinator may take before the member works alone
    'user': {'name': '', 'weight': 1},
    # self_update: Tutti installs its newest checksummed release at login and once a day from the dashboard (docs/INSTALL.md);
    # enabled: false is the opt-out
    'self_update': {'enabled': True},
    # follow_main: every Tutti service fast-forwards its own checkout to origin's default branch every `minutes` and restarts
    # onto it (docs/INSTALL.md, *Services follow main*); origin: optional, the only URL it may fetch from; dir: the dedicated
    # checkout `tutti follow-main setup` makes
    'follow_main': {'enabled': True, 'minutes': 5, 'dir': '~/.tutti-service/tutti'},
    # vpn: optional (docs/NETWORK.md). prefer: which one `tutti vpn setup` sets up (tailscale or wireguard); Tutti never needs one
    'vpn': {'prefer': 'tailscale', 'wireguard': {'port': 51820, 'subnet': 'auto', 'hub': None, 'endpoint': None}},
    # member_shell: members' runs on this login's shared machines may use a shell runner (default: a container only)
    'household': {'member_shell': False, 'job_timeout_seconds': 3600, 'port': 4778, 'bind': 'auto', 'lease_minutes': 30,
                  'starve_minutes': 20, 'share_spare_hours': 6, 'timeout_seconds': 3},
    # update: `tutti update` and the dashboard's daily round; auto: false turns the round off, packages: apt packages whose
    # upgrade needs the owner's sudo (named with one exact command), programs: CLIs to update besides the workers' own
    'update': {'auto': True, 'every_hours': 24, 'packages': [], 'programs': []},
    # dispatch: keep devices, machines and workers busy (tutti/dispatch.py, docs/DISPATCH.md): idle targets pull pending test
    # shards (projects.<p>.tests) by themselves; a target idle idle_minutes while compatible work waits gets a warning; a
    # run's lease ends after lease_minutes without a heartbeat; a failed shard is retried `retries` times. On by default.
    # A phone call on a device (any SIM slot) pauses its work: looked for every call_poll_seconds during a run, work starts
    # again resume_after_call_seconds after the call; pause_on_owner_use (opt-in): a screen a person turned on holds it too.
    # night mode for Android devices (docs/DISPATCH.md, *Night mode*): 1 % brightness and every volume at 0 while Tutti holds
    # or works a device in these hours; devices: [] means every device
    'night': {'enabled': True, 'hours': '22-08', 'devices': []},
    'dispatch': {'enabled': True, 'idle_minutes': 5, 'lease_minutes': 10, 'retries': 2, 'quiet_hours': [],
                 'call_poll_seconds': 3, 'resume_after_call_seconds': 30, 'pause_on_owner_use': False,
                 'requeue_cooldown_minutes': 10},   # a device whose run never started or lost the front rests this long
    # energy: local models' estimated energy cost (docs/ENERGY.md). country and currency: '' detects them (time zone, then
    # locale); price_per_kwh: None uses the bundled typical tariff (shown as estimated); tariff: time-of-day prices
    # [{hours: '23-07', price: 0.9}] (local hours); prefer_cheap_hours: local-model autopilot runs wait for the cheap ones;
    # include_idle: count the draw while Tutti keeps a model loaded (keep_alive_minutes after its last run); compare_with:
    # the cloud API priced for the same tokens; machines: per machine {base_w, gpu, gpu_tdp_w, cpu_tdp_w, ollama}
    'energy': {'country': '', 'currency': '', 'price_per_kwh': None, 'tariff': [], 'prefer_cheap_hours': False, 'include_idle': True,
               'keep_alive_minutes': 5, 'compare_with': 'claude-sonnet', 'machines': {}},
    # browser: the household's work browser (tutti/browser.py, docs/BROWSER.md), the one Chrome every user's and worker's
    # browser task uses: machine ('' is this one), mode (existing: the owner's own Chrome profile; dedicated: Tutti's own
    # profile; isolated: a sandboxed Chrome as the tutti-browser user), path, profile, user_profile, headless, idle_minutes,
    # port (127.0.0.1), max_tabs, sites (the admin's sites to sign in to), socket, scopes ({task type: [hosts]}), allow_local
    # backup: the config and the state folder, daily, verified, the newest `keep` kept (docs/BACKUP.md); dest: any folder (a
    # mounted NAS too); empty: ~/.local/share/tutti/backups
    'backup': {'enabled': True, 'dest': '', 'keep': 14, 'every_hours': 24},
    'browser': {'machine': '', 'mode': 'dedicated', 'path': '', 'profile': '', 'user_profile': '', 'headless': True,
                'idle_minutes': 5, 'port': 9333, 'max_tabs': 4, 'sites': [], 'socket': '', 'scopes': {}, 'allow_local': [],
                'file_tasks': [], 'max_file_mb': 50},
    # auth: sign-in with Google for the dashboard (docs/AUTH.md): the OAuth client ID (public; `tutti auth setup` saves it in
    # the state folder instead) and how long a session lasts
    'auth': {'client_id': '', 'session_hours': 72},
    'main': {'agent': 'claude', 'preferred': '', 'fallback': [], 'commands': {}, 'ask_first': [], 'check_seconds': 30,
             'rounds': 12, 'command_timeout': 3600},
    # fleet: the household's local models as workers (docs/FLEET.md): every machine's Ollama is read and a machine with models
    # but no configured ollama worker gets `<machine>-local` (a tunnel from port_base on); memory_floor_gb: this computer
    # runs no local model with less memory free; enabled: false turns the discovery and the overflow routing off
    # work_queue: compute jobs for machines whose model is busy or missing (docs/FLEET.md, The work queue): each job {name, run,
    # project, repo, where (route, here or a machine), heavy, every (commit or 6h), ref, share, findings {pattern, title, size}}
    'work_queue': {'enabled': True, 'jobs': []},
    'fleet': {'enabled': True, 'port_base': 11450, 'memory_floor_gb': 3},
    # decisional: the best free model for Tutti's own judgement (docs/FLEET.md, *The decisional model*): the first of `candidates`
    # (free models, best first; a name, or {model, gb} for a name that shows no size) that fits the strongest machine's graphics
    # memory (`hardware: {<machine>: {vram_gb, mem_gb}}` where it is not measured); host/model pin the choice; purposes: the steps
    # that ask it first; auto_pull: fetch it when missing (a download of tens of GB, so off until you allow it); allow_cpu: a
    # machine without the graphics memory may hold it in RAM; a candidate must keep min_free_gb of memory free there
    'decisional': {'enabled': True, 'host': '', 'model': '', 'auto_pull': False, 'allow_cpu': False, 'min_free_gb': 8,
                   'pull_timeout_minutes': 120, 'hardware': {},
                   'candidates': ['gpt-oss:120b', 'llama3.3:70b', 'qwen3:32b', 'gemma3:27b', 'gpt-oss:20b', 'qwen3:14b', 'gemma3:12b',
                                  'qwen3:8b'],
                   'purposes': ['unblock', 'triage', 'scout', 'needs', 'welcome', 'routing']},
    # host: where Tutti runs (docs/MOVE.md), written by `tutti move`: the machine that serves the dashboard and keeps the
    # state, this computer's own name (me), and on a client how to reach the host (ssh, config, tutti, state, usage_log),
    # the stable name members use (address) and its port; on the host, jobs: the client whose repositories and sign-ins
    # run the worker jobs through its bridge. Empty: Tutti runs here, as it always did.
    'host': {},
}
# Safe by default: a machine without a `heat` block takes one run at 85 C or more and none at 95 C, the hotter of its CPU
# and GPU (a laptop with no limit ran at load 16/16 and 95 C under a work-queue job, 2026-11-15). Termux machines have
# their own battery-temperature policy.
HEAT_DEFAULT = {'cap_c': 85, 'stop_c': 95, 'hot_slots': 1}
MACHINE_DEFAULTS = {'transport': 'ssh', 'root': 'tutti-wt', 'slots': 2, 'min_free_gb': 6, 'lock_prefix': '/tmp/tutti-slot-',
                    'yield_file': '~/.tutti/yield'}


class ConfigError(Exception):
    """The config file is missing or wrong; the message says which key and what to write instead. `reason` is a short code
    for telemetry (the message itself may name paths, so only the code is recorded, t971)."""

    def __init__(self, message, reason='invalid'):
        super().__init__(message)
        self.reason = reason


def ollama_url(host, path):
    """The URL of an Ollama API path on `host` (`name:port`, or a full `scheme://name:port`)."""
    base = host if '://' in host else f'{OLLAMA_SCHEME}://{host}'
    return base.rstrip('/') + path


def safe_ollama_endpoint(host):
    """A plain endpoint suitable for persisted provenance, or None for URLs containing extra data."""
    import ipaddress
    from urllib.parse import urlsplit
    if not isinstance(host, str) or not host or '?' in host or '#' in host or any(c.isspace() or ord(c) < 32 for c in host):
        return None
    try:
        parts = urlsplit(host if '://' in host else f'{OLLAMA_SCHEME}://{host}')
        if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None or parts.password is not None
                or parts.path not in ('', '/') or parts.query or parts.fragment or '@' in parts.netloc or parts.port == 0):
            return None
        name = parts.hostname.lower()
        if '%' in name:
            return None
        try:
            ipaddress.ip_address(name)
        except ValueError:
            labels = name.split('.')
            if (len(name) > 253 or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                                       for label in labels)):
                return None
        port = parts.port or (443 if parts.scheme == 'https' else 80)
        return f'{parts.scheme}://[{name}]:{port}' if ':' in name else f'{parts.scheme}://{name}:{port}'
    except ValueError:
        return None


def xdg_tutti_dir(env=None):
    """`$XDG_CONFIG_HOME/tutti` when set, else `~/.config/tutti`."""
    env = os.environ if env is None else env
    return os.path.join(os.path.expanduser(env.get('XDG_CONFIG_HOME') or '~/.config'), 'tutti')


def xdg_config_path(env=None):
    """The canonical XDG config path to create: `.../tutti/config.yaml`."""
    return os.path.join(xdg_tutti_dir(env), 'config.yaml')


def find(start=None, env=None):
    """The one config of this user, whatever the working directory: $TUTTI_CONFIG, else the XDG config.yaml (or its
    tutti.config.yaml), else the nearest tutti.config.* from `start` upwards; None if absent. The XDG file wins over a
    project file so the dashboard, the MCP server, the service and every command read the same file (docs/CONFIG.md)."""
    env = os.environ if env is None else env
    if env.get('TUTTI_CONFIG'):
        return env['TUTTI_CONFIG']
    base = xdg_tutti_dir(env)
    for n in XDG_NAMES:
        home = os.path.join(base, n)
        if os.path.isfile(home):
            return home
    return nearest(start)


def nearest(start=None):
    """The nearest tutti.config.* from `start` (the working directory) upwards; None if there is none."""
    d = os.path.abspath(start or os.getcwd())
    while True:
        for n in NAMES:
            if os.path.isfile(os.path.join(d, n)):
                return os.path.join(d, n)
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def write_text(path, text):
    """Writes the config atomically (a temp file beside it, then a rename) into the real file: a symlinked config stays a
    symlink, its target gets the new text and keeps its mode. Returns the real path written."""
    real = os.path.realpath(path)
    mode = os.stat(real).st_mode & 0o777 if os.path.exists(real) else 0o644
    os.makedirs(os.path.dirname(real), exist_ok=True)
    tmp = f'{real}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf8') as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, real)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)   # a failed write leaves no temp file behind
    return real


def parse(text, path=PROJECT_NAME):
    if path.endswith('.json'):
        return json.loads(text) or {}
    try:
        import yaml
    except ImportError as e:
        raise ConfigError('PyYAML is needed to read a YAML config: `pip install pyyaml`, or write tutti.config.json',
                          'yaml_missing') from e
    return yaml.safe_load(text) or {}


def merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def physical(cfg, name):
    """The machine whose card a name counts on: a dedicated pseudo-machine (machines.<m>.dedicated, a desktop session for UI
    runs) on the same computer as a regular machine (the same host; `local` is this computer) is that machine, so it gets no
    card of its own and its power and energy are never counted twice."""
    m = cfg['machines'].get(name)
    if not m or not m.get('dedicated') or not m.get('host'):
        return name
    return next((n for n, o in cfg['machines'].items() if n != name and not o.get('dedicated') and o.get('host') == m.get('host')),
                name)


def dashboard_physical(cfg, name):
    """The Machines-tab display group: `machines.<m>.physical_machine` nests environments with different connection addresses
    under one card. Scheduling, power and energy still use `physical` (same-host dedicated only), so this is display-only."""
    m = cfg['machines'].get(name) or {}
    parent = m.get('physical_machine')
    if isinstance(parent, str) and parent in cfg['machines']:
        return parent
    return physical(cfg, name)


def machine_of(cfg, name, own):
    """One machine with its defaults (a Termux machine's own), its name and its runner merged over the shared one."""
    android = own.get('transport') == 'android'
    m = merge(merge(MACHINE_DEFAULTS, ANDROID_DEFAULTS) if android else MACHINE_DEFAULTS, own)
    if m.get('host') == 'local':
        m['transport'] = 'local'
    m['slots_from'] = 'config' if 'slots' in own else 'default'
    if m.get('locks'):
        m['slots'], m['slots_from'] = len(m['locks']), 'locks'
    m['name'] = name
    if not android and not own.get('heat'):
        m['heat'] = dict(HEAT_DEFAULT)
    m['runner'] = merge(cfg['runner'], own.get('runner') or {})
    if android and 'kind' not in (own.get('runner') or {}):
        m['runner']['kind'] = 'native'   # Android has no Docker: a Termux machine runs commands natively, niced
    return m


def hosts_as_machines(raw):
    """`hosts:` is the name (t406: machine -> host); `machines:` still works. Inside, Tutti keeps `machines` for now (the
    migration goes in slices). Both at once is refused: which one is meant cannot be guessed."""
    if 'hosts' not in raw:
        return raw
    if raw.get('machines'):
        raise ConfigError('the config has both hosts: and machines:: keep one (hosts: is the new name), moving the entries '
                          'of the other into it', 'hosts_and_machines')
    out = {k: v for k, v in raw.items() if k != 'hosts'}
    out['machines'] = raw['hosts']
    return out


def normalise(raw):
    """Defaults filled in; every machine gets its name, the machine defaults and its own merged runner."""
    if not isinstance(raw, dict):
        raise ConfigError('the config must be a mapping at the top level (hosts:, workers:, accounts:, ...)', 'not_mapping')
    raw = hosts_as_machines(raw)
    cfg = merge(DEFAULTS, raw)
    cfg['_ai_assist_file'] = dict(raw.get('ai_assist') or {}) if isinstance(raw.get('ai_assist'), dict) else {}   # as written
    for name, m in list(cfg['machines'].items()):
        cfg['machines'][name] = machine_of(cfg, name, m or {})
        if cfg['machines'][name].get('via'):   # probed through that client's bridge (tutti/bridge.py)
            cfg['machines'][name]['_state'] = expand(cfg['project']['state'])
    if not cfg['routing']['order']:
        cfg['routing']['order'] = list(cfg['machines'])
    # an Android device always routes last: it is the slowest and the one a person may pick up
    cfg['routing']['order'] = sorted(cfg['routing']['order'], key=lambda n: (cfg['machines'].get(n) or {}).get('transport') == 'android')
    from . import devices  # devices imports this module
    devices.normalise(cfg)
    cfg['_account_workers'] = {n: ((a or {}).get('worker') or n) for n, a in cfg['accounts'].items()}
    cfg['_account_limits'] = {n: list(a.get('limits') or []) for n, a in cfg['accounts'].items()
                              if isinstance(a, dict) and isinstance(a.get('limits') or [], list)}
    cfg['_account_costs'] = {n: a.get('task_pct') for n, a in cfg['accounts'].items() if isinstance(a, dict)}
    cfg['_account_args'] = {n: list(a.get('args') or []) for n, a in cfg['accounts'].items()
                            if isinstance(a, dict) and isinstance(a.get('args') or [], list)}
    opt_out(cfg)
    lenient(cfg)
    return cfg


def is_on(entry):
    """An account or worker is on unless `enabled: false`; one marked `costs_money: true` (pay per use: API keys, premium
    requests) is off unless `enabled: true`, so nothing that can cost extra money runs by default."""
    entry = entry or {}
    if entry.get('paused'):
        return False   # paused by the owner (dashboard or `tutti pause`): skipped until resumed
    if 'enabled' in entry:
        return entry['enabled'] is not False
    return not (entry.get('costs_money') or entry.get('opt_in'))


def filter_fresh_fallbacks(cfg, off_accounts):
    fallback = cfg['autopilot'].get('fresh_fallback_accounts')
    if isinstance(fallback, list):
        cfg['autopilot']['fresh_fallback_accounts'] = [n for n in fallback if n not in off_accounts]


def opt_out(cfg):
    """Takes the accounts and workers that are off out of the config: out of pacing, panic, routing, review and conduct
    fallbacks (an account's readings stay in the log, unused). An account whose worker is off is off too.
    `off` lists them for display, with their reason for being off."""
    off_workers = sorted(n for n, w in cfg['workers'].items() if not is_on(w))
    off_accounts = sorted(n for n, a in cfg['accounts'].items() if not is_on(a) or (a or {}).get('worker') in off_workers)
    def entry(kind, n, section):
        e = cfg[section][n] or {}
        out = {'name': n, 'kind': kind, 'costs_money': bool(e.get('costs_money'))}
        if e.get('paused'):
            out['paused'] = e['paused']
        worker = e.get('worker') if kind == 'account' else None
        if kind == 'account' and not is_on({k: v for k, v in e.items() if k != 'paused'}):
            out['disabled'] = True
        if worker in off_workers:
            out['off_worker'] = worker
            worker_cfg = cfg['workers'][worker] or {}
            if worker_cfg.get('paused'):
                out['worker_paused'] = worker_cfg['paused']
            if not is_on({k: v for k, v in worker_cfg.items() if k != 'paused'}):
                out['worker_disabled'] = True
        return out
    cfg['off'] = [entry('worker', n, 'workers') for n in off_workers] + [entry('account', n, 'accounts') for n in off_accounts]
    cfg['disabled_accounts'], cfg['disabled_workers'] = off_accounts, off_workers
    paused_workers = {n for n, w in cfg['workers'].items() if (w or {}).get('paused')}
    off_steps = paused_workers | {n for n, a in cfg['accounts'].items()
                                  if (a or {}).get('paused') or (a or {}).get('worker') in paused_workers}
    cfg['accounts'] = {n: a for n, a in cfg['accounts'].items() if n not in off_accounts}
    cfg['workers'] = {n: w for n, w in cfg['workers'].items() if n not in off_workers}
    cfg['autopilot']['ladder'] = [n for n in cfg['autopilot'].get('ladder') or [] if n not in off_steps]
    cfg['autopilot']['accounts'] = [n for n in cfg['autopilot'].get('accounts') or [] if n not in off_steps]
    filter_fresh_fallbacks(cfg, off_accounts)
    gone = set(off_workers)
    cfg['routing']['workers'] = [w for w in cfg['routing'].get('workers') or [] if w not in gone]
    for section in ('main', 'review'):
        if isinstance(cfg.get(section), dict) and isinstance(cfg[section].get('fallback'), list):
            cfg[section]['fallback'] = [w for w in cfg[section]['fallback'] if w not in gone]
    if isinstance(cfg.get('main'), dict) and isinstance(cfg['main'].get('commands'), dict):
        cfg['main']['commands'] = {n: c for n, c in cfg['main']['commands'].items() if n not in gone}


def _machine_errors(name, m):
    errs = []
    if m['transport'] not in TRANSPORTS:
        errs.append(f'machines.{name}.transport is "{m["transport"]}": use one of {", ".join(TRANSPORTS)}')
    if m['transport'] not in ('local', 'household') and not m.get('host'):
        errs.append(f'machines.{name}.host is missing: give its ssh alias, or "local" for this computer')
    errs += _read_repo_errors(name, m)
    errs += _ssh_word_errors(name, m)
    if m['transport'] == 'wsl' and not m.get('wsl_helper'):
        errs.append(f'machines.{name}.wsl_helper is missing: the path, inside WSL, of the base64 runner (docs/MACHINES.md)')
    if not isinstance(m['slots'], int) or m['slots'] < 1:
        errs.append(f'machines.{name}.slots is {m["slots"]!r}: use a whole number, 1 or more')
    if m['runner']['kind'] not in RUNNERS:
        errs.append(f'machines.{name}.runner.kind is "{m["runner"]["kind"]}": use docker, shell or native')
    if m['transport'] == 'android':
        errs += _android_errors(name, m)
    if m['runner']['kind'] == 'docker' and not m['runner'].get('image'):
        errs.append(f'machines.{name}.runner.image is missing: a docker runner needs the image to run')
    c = m.get('containers')
    if c is not None and (not isinstance(c, list) or not all(isinstance(x, str) and x for x in c)):
        errs.append(f'machines.{name}.containers is {c!r}: a list of container name prefixes, e.g. [tutti-, myproj-test-]')
    k = m.get('capped')
    if k is not None and (not isinstance(k, list) or not all(isinstance(x, str) and x and not x.startswith('-') for x in k)):
        errs.append(f'machines.{name}.capped is {k!r}: a list of container names a governor caps, e.g. [map-worker]')
    errs += slotcpus.errors(name, m)
    return errs + _heat_errors(name, m.get('heat'))


def _read_repo_errors(name, machine):
    from .deploykeys import REPO
    repos = machine.get('read_repos', [])
    if not isinstance(repos, list) or not all(isinstance(repo, str) and REPO.fullmatch(repo) for repo in repos):
        return [f'machines.{name}.read_repos is invalid: give a list of GitHub owner/name pairs']
    if repos and machine['transport'] == 'household':
        return [f'machines.{name}.read_repos needs owner access: configure it on the machine owner’s Tutti']
    return []


def _ssh_word_errors(name, m):
    """host and user are one word of the ssh command line: never an option (-oProxyCommand=...) or two words."""
    bad = [k for k in ('host', 'user') if isinstance(m.get(k), str) and (m[k].startswith('-') or any(c.isspace() for c in m[k]))]
    return [f'machines.{name}.{k} is {m[k]!r}: a host name, address or ssh alias (no leading "-", no spaces)' for k in bad]


def _android_errors(name, m):
    from . import devices
    errs = devices.policy_errors(f'machines.{name}', m.get('policy'))
    if m['runner']['kind'] == 'docker':
        errs.append(f'machines.{name}.runner.kind is docker: Android has no Docker; remove the key (a Termux machine runs natively)')
    p = m.get('port')
    if isinstance(p, bool) or not isinstance(p, int) or not 0 < p < 65536:
        errs.append(f'machines.{name}.port is {p!r}: the port of Termux\'s sshd, 8022 unless you changed it')
    return errs


def _heat_errors(name, heat):
    if heat is None:
        return []
    if not isinstance(heat, dict):
        return [f'machines.{name}.heat is {heat!r}: write it as {{cap_c: 85, stop_c: 95, hot_slots: 1}}, or remove the key']
    errs = []
    for k in ('cap_c', 'stop_c'):
        v = heat.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v < 150):
            errs.append(f'machines.{name}.heat.{k} is {v!r}: use degrees C, for example 85')
    if not isinstance(heat.get('use_cpu_crit', False), bool):
        errs.append(f'machines.{name}.heat.use_cpu_crit: use true to opt in to the sensor limit or false (default) for fixed stop_c')
    slots = heat.get('hot_slots', 1)
    if isinstance(slots, bool) or not isinstance(slots, int) or slots < 1:
        errs.append(f'machines.{name}.heat.hot_slots is {slots!r}: use a whole number, 1 or more')
    if heat.get('on_stop', 'throttle') not in ('throttle', 'stop'):
        errs.append(f'machines.{name}.heat.on_stop is {heat["on_stop"]!r}: throttle (docker update --cpus) or stop')
    cpus = heat.get('throttle_cpus', 1)
    if isinstance(cpus, bool) or not isinstance(cpus, (int, float)) or cpus <= 0:
        errs.append(f'machines.{name}.heat.throttle_cpus is {cpus!r}: a number of CPUs above 0, for example 1')
    hold = heat.get('resume_after_s', 120)
    if isinstance(hold, bool) or not isinstance(hold, (int, float)) or not math.isfinite(hold) or hold < 0:
        errs.append(f'machines.{name}.heat.resume_after_s is {hold!r}: seconds under cap_c before a heat pause lifts, for example 120')
    return errs


def _test_errors(cfg):
    errs = []
    for i, r in enumerate(cfg['test'].get('prepare') or []):
        if not isinstance(r, dict) or not isinstance(r.get('run'), str) or not r.get('run'):
            errs.append(f'test.prepare[{i}] needs run: the command to run first, e.g. python3 scripts/ci/e2e_build.py')
            continue
        errs += _regex_errors(f'test.prepare[{i}].when', r.get('when'))
    if not isinstance(cfg['test'].get('slot_cpu_env', True), bool):
        errs.append(f'test.slot_cpu_env is {cfg["test"]["slot_cpu_env"]!r}: write true or false (true: every run gets TUTTI_SLOT_CPUS)')
    if cfg['test'].get('no_coverage'):
        errs += _regex_errors('test.no_coverage', cfg['test']['no_coverage'])
    return errs


def _review_errors(cfg):
    r = cfg['review']
    errs = [f'review.fallback names "{n}", which is not a cli worker under workers:' for n in r.get('fallback') or []
            if (cfg['workers'].get(n) or {}).get('kind') != 'cli']
    errs += [f'review.reviewers has "{n}": use copilot, coderabbit, greptile or a scout named under scouts: (e.g. grok)'
             for n in r.get('reviewers') or [] if n not in ('copilot', 'coderabbit', 'greptile') and n not in (cfg.get('scouts') or {})]
    pols = ('wait', 'fallback', 'skip', 'skip-when-unavailable')
    bots = ('coderabbit', 'greptile')
    where = [(f'review.{b}', r.get(b)) for b in bots] + [(f'review.repos.{n}.{b}', o.get(b)) for n, o in (r.get('repos') or {}).items()
                                                         if isinstance(o, dict) for b in bots]
    errs += [f'{k} is {v!r}: use {", ".join(pols)}' for k, v in where if v is not None and v not in pols]
    errs += [f'review.repos.{n} is {o!r}: use {{coderabbit: <policy>}}' for n, o in (r.get('repos') or {}).items()
             if not isinstance(o, dict)]
    modes = r.get('modes') or {}
    mode_names = ('never', 'on_pr_open', 'on_new_pushes', 'on_pr_ready_to_merge')
    errs += [f'review.modes is {modes!r}: use {{<reviewer>: <mode>}}'] if not isinstance(modes, dict) else \
        [f'review.modes.{n} is {v!r}: use {", ".join(mode_names)}' for n, v in modes.items() if v not in mode_names]
    rounds = r.get('rounds') or {}
    pairs = rounds.items() if isinstance(rounds, dict) else [('', rounds)]
    errs += [f'review.rounds.{n} is {v!r}: use a whole number, 0 or more (0: that reviewer is not called)'
             for n, v in pairs if isinstance(v, bool) or not isinstance(v, int) or v < 0]
    v = r.get('timeout_minutes')
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        errs.append(f'review.timeout_minutes is {v!r}: use minutes, 0 or more (0: do not wait, fall back at once)')
    return errs


def _worker_errors(name, w):
    kind = (w or {}).get('kind')
    if kind == 'cli':
        errors = [] if isinstance(w.get('command'), list) and w['command'] else [
            f'workers.{name}.command is missing: a list such as [cursor-agent, -p, "{{prompt}}"]']
        selector = w.get('chat_account_selector')
        if selector is not None and (not isinstance(selector, str) or not selector.startswith('-') or selector == '-' or '=' in selector):
            errors.append(f'workers.{name}.chat_account_selector is {selector!r}: use a flag such as --model, without a value')
        fmt = w.get('chat_output_format', 'text')
        if fmt not in ('text', 'cursor-stream-json', 'claude-stream-json'):
            errors.append(f'workers.{name}.chat_output_format is {fmt!r}: use text, cursor-stream-json or claude-stream-json')
        return errors
    if kind == 'ollama':
        return [f'workers.{name}.{k} is missing' for k in ('host', 'model') if not w.get(k)]
    return [f'workers.{name}.kind is {kind!r}: use cli or ollama']


def validate(cfg):
    """Every problem at once, each naming its key and the fix; an empty list means the config is usable."""
    errs = []
    for name, m in cfg['machines'].items():
        errs += _machine_errors(name, m)
        parent = m.get('physical_machine')
        if parent is not None and (not isinstance(parent, str) or parent not in cfg['machines'] or parent == name
                                   or cfg['machines'].get(parent, {}).get('physical_machine')
                                   or parent != dashboard_physical(cfg, parent)):
            errs.append(f'machines.{name}.physical_machine is {parent!r}: name another top-level machine')
    errs += [f'routing.order names "{n}", which is not under machines:' for n in cfg['routing']['order'] if n not in cfg['machines']]
    errs += [f'machines.{n}.via names "{m["via"]}", which is not under machines: (the client this machine is reached through)'
             for n, m in cfg['machines'].items() if m.get('via') and m['via'] not in cfg['machines']]
    from . import move
    errs += move.errors(cfg) + organization.errors(cfg)
    fb = (cfg.get('failover') or {}).get('backup') or ''
    if fb not in ('', 'none') and fb not in cfg['machines']:
        errs.append(f'failover.backup names "{fb}", which is not under machines: name one of them, auto (\'\') or none')
    elif fb not in ('', 'none'):
        from . import failover
        if fb not in failover.candidates(cfg):
            errs.append(f'failover.backup is "{fb}", which cannot be the backup main machine (the main itself, a phone or a '
                        f'member\'s machine): name one of {", ".join(failover.candidates(cfg)) or "(none)"}, auto (\'\') or none')
    from . import devices, share, vpn, workq
    errs += workq.errors(cfg)
    for name, m in cfg['machines'].items():
        errs += share.limit_errors(name, m.get('limit'))
    errs += devices.errors(cfg)
    from . import devclass
    errs += devclass.errors(cfg)
    errs += vpn.errors(cfg)
    for name, w in cfg['workers'].items():
        errs += _worker_errors(name, w)
        if (w or {}).get('machine') and w['machine'] not in cfg['machines']:
            errs.append(f'workers.{name}.machine names "{w["machine"]}", which is not under machines:')
    errs += [f'routing.workers names "{n}", which is not under workers:' for n in cfg['routing'].get('workers') or []
             if n not in cfg['workers']]
    for name, a in cfg['accounts'].items():
        errs += _account_source_errors(name, a or {}) + _account_worker_errors(cfg, name, a or {}) + _account_pace_errors(name, a or {})
    errs += _dashboard_errors(cfg['dashboard']) + _auth_errors(cfg.get('auth'))
    errs += files.errors(cfg) + _test_errors(cfg) + _review_errors(cfg)
    # they import modules that import this one
    from . import autocompact, chat, depbots, dispatch, energy, owner, presence, scouts, selfimprove, sentry, tiers, tz, users
    errs += dispatch.errors(cfg) + tiers.errors(cfg) + tz.errors(cfg) + presence.errors(cfg)
    from . import aiassist, decisional, linearsync, needs, selfheal, welcome
    errs += selfheal.errors(cfg) + decisional.errors(cfg) + linearsync.errors(cfg)
    errs += needs.errors(cfg) + welcome.errors(cfg) + aiassist.errors(cfg) + selfimprove.errors(cfg)
    errs += sentry.endpoint_errors((cfg.get('telemetry') or {}).get('endpoint'))
    from . import integrations
    errs += integrations.errors(cfg)
    return errs + autocompact.errors(cfg) + _main_errors(cfg) + _projects_errors(cfg) + _autopilot_errors(cfg) + scouts.errors(cfg) + \
        depbots.errors(cfg) + \
        owner.schedule_errors(cfg['pacing']) + users.errors(cfg) + _update_errors(cfg['update']) + energy.errors(cfg) + \
        chat.errors(cfg)


PACKAGE_NAME = re.compile(r'^[a-z0-9][a-z0-9+.-]*$')
PROGRAM_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')


def _update_errors(u):
    if not isinstance(u, dict):
        return [f'update is {u!r}: write it as a mapping, e.g. update: {{auto: true, packages: [cursor]}}, or remove the key']
    errs = [] if isinstance(u.get('auto'), bool) else [f'update.auto is {u.get("auto")!r}: use true or false']
    hours = u.get('every_hours')
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not math.isfinite(hours) or hours < 1:
        errs.append(f'update.every_hours is {hours!r}: use a number of hours, 1 or more (24: once a day)')
    for key, rule in (('packages', PACKAGE_NAME), ('programs', PROGRAM_NAME)):
        items = u.get(key)
        if not isinstance(items, list):
            errs.append(f'update.{key} is {items!r}: use a list of names, e.g. [cursor]')
            continue
        errs += [f'update.{key} names {n!r}: use a plain {key[:-1]} name such as cursor' for n in items
                 if not isinstance(n, str) or not rule.match(n)]
    return errs


def _autopilot_name_error(cfg, key, n):
    a, w = cfg['accounts'].get(n), cfg['workers'].get(n)
    paid = any(o['name'] == n and o['costs_money'] for o in cfg.get('off') or [])
    if paid or (a or {}).get('costs_money') or (w or {}).get('costs_money'):
        return f'autopilot.{key} names "{n}", which costs money per use: the autopilot never spends money; remove it'
    if a is None and w is None:
        return f'autopilot.{key} names "{n}", which is neither under accounts: nor under workers: (or it is turned off)'
    users = [x for x, acc in cfg['accounts'].items() if (acc or {}).get('worker') == n] if a is None else []
    if users:
        return (f'autopilot.{key} names the worker "{n}", which accounts use: name the account instead ({", ".join(users)}), '
                'so its pace, panic and model apply')
    return None


def _autopilot_name_errors(cfg, key, names):
    return [e for e in (_autopilot_name_error(cfg, key, n) for n in names or []) if e]


REPO_RUNNER_KEYS = ('kind', 'image', 'desktop')


def _repo_runner_errors(n, runner):
    """autopilot.repos.<n>.runner: the runner the repository's checks need ({kind: docker|shell, image, desktop})."""
    if runner is None:
        return []
    key = f'autopilot.repos.{n}.runner'
    if not isinstance(runner, dict) or not runner:
        return [f'{key} is {runner!r}: write {{kind: docker}} or {{image: <image>}}: '
                'a machine whose runner differs is not used for this repo']
    errs = [f'{key}.{k} is not a key: use {", ".join(REPO_RUNNER_KEYS)}' for k in runner if k not in REPO_RUNNER_KEYS]
    if runner.get('kind', 'docker') not in ('docker', 'shell'):
        errs.append(f'{key}.kind is {runner["kind"]!r}: use docker (the machine runs checks in its image) or shell')
    if runner.get('image') and runner.get('kind', 'docker') != 'docker':
        errs.append(f'{key}.image needs kind docker: a shell runner has no image; remove image or set kind: docker')
    if runner.get('image') is not None and not isinstance(runner['image'], str):
        errs.append(f'{key}.image is {runner["image"]!r}: write the image name, e.g. my-quality:local')
    if runner.get('desktop') is not None:
        errs += _regex_errors(f'{key}.desktop', runner['desktop'])
    return errs


def _autopilot_repo_errors(n, r):
    if not isinstance(r, dict) or not r.get('path'):
        return [f'autopilot.repos.{n} needs path: the repository\'s folder (and check: its acceptance check)']
    errs = []
    if r.get('where', 'local') not in ('local', 'route'):
        errs.append(f'autopilot.repos.{n}.where is {r["where"]!r}: use local (the check runs here) or route (a routed machine)')
    if r.get('pr', False) not in (False, 'draft'):
        errs.append(f'autopilot.repos.{n}.pr is {r["pr"]!r}: use false (a branch to review) or draft (also a draft pull request)')
    if not isinstance(r.get('built', []), list):
        errs.append(f'autopilot.repos.{n}.built is {r["built"]!r}: a list of folder names whose files are built, never tested')
    if not isinstance(r.get('household', False), bool):
        errs.append(f'autopilot.repos.{n}.household is {r["household"]!r}: true (its backlog is shared with the household, '
                    'docs/HOUSEHOLD.md) or false')
    if not isinstance(r.get('untested', True), bool):
        errs.append(f'autopilot.repos.{n}.untested is {r["untested"]!r}: true (fill_room queues tests for files no test names) or false')
    errs += _repo_runner_errors(n, r.get('runner'))
    if r.get('land', 'pr') not in ('merge', 'pr', 'branch'):
        errs.append(f'autopilot.repos.{n}.land is {r["land"]!r}: use merge (a reviewed result is merged), pr (a pull request a '
                    'person merges) or branch (it waits for a person)')
    return errs


QUIET = re.compile(r'([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d')


def quiet_hours_errors(hours):
    """autopilot.quiet_hours: local-time spans (time.zone) when the autopilot must not run, e.g. ['22:00-06:00'] (the
    planner gives them nothing)."""
    if hours is None:
        return []
    if not isinstance(hours, list) or not all(isinstance(h, str) and QUIET.fullmatch(h) for h in hours):
        return [f'autopilot.quiet_hours is {hours!r}: a list of local-time spans HH:MM-HH:MM, e.g. ["22:00-06:00"] (past midnight wraps)']
    return []


def _autopilot_errors(cfg):
    ap = cfg['autopilot']
    if not isinstance(ap, dict):
        return [f'autopilot is {ap!r}: write it as a mapping, e.g. autopilot: {{enabled: false, accounts: [...], repos: {{...}}}}']
    errs = _autopilot_name_errors(cfg, 'accounts', ap.get('accounts')) + _autopilot_name_errors(cfg, 'ladder', ap.get('ladder'))
    fallback = ap.get('fresh_fallback_accounts')
    if not isinstance(fallback, list) or any(not isinstance(n, str) or n not in cfg['accounts'] for n in fallback):
        errs.append('autopilot.fresh_fallback_accounts must be a list of configured account names: name accounts from accounts: or use []')
    errs += quiet_hours_errors(ap.get('quiet_hours'))
    errs += [f'autopilot.{k} is {ap[k]!r}: use true or false' for k in ('fill_room', 'auto_review') if not isinstance(ap.get(k), bool)]
    from . import parallel
    errs += parallel.errors(ap.get('parallel'))
    for key in ('max_parallel', 'no_progress', 'max_attempts'):
        v = ap.get(key)
        if key == 'max_parallel' and v is None:   # optional: the limit is adaptive (tutti/parallel.py); a number caps it
            continue
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            errs.append(f'autopilot.{key} is {v!r}: use a whole number of 1 or more')
    repos = ap.get('repos') or {}
    if not isinstance(repos, dict):
        return errs + [f'autopilot.repos is {repos!r}: write {{<name>: {{path: <folder>, check: <command>}}}}']
    for n, r in repos.items():
        errs += _autopilot_repo_errors(n, r)
    return errs


def _projects_errors(cfg):
    ps = cfg.get('projects') or {}
    if not isinstance(ps, dict):
        return [f'projects is {ps!r}: write it as a mapping, e.g. projects: {{my-app: {{match: my-app}}}}']
    errs = []
    for name, p in ps.items():
        errs += _project_errors(cfg, name, p or {})
    return errs


def _project_errors(cfg, name, p):
    if not isinstance(p, dict):
        return [f'projects.{name} is {p!r}: a mapping with match:, machines:, containers:, windows:, repo:, priority:, '
                'commit: or tests:']
    errs = []
    if 'match' in p:
        errs += _regex_errors(f'projects.{name}.match', p['match'])
    errs += [f'projects.{name}.machines names "{m}", which is not under machines:' for m in p.get('machines') or []
             if m not in cfg['machines']]
    win = p.get('windows') or {}
    errs += [f'projects.{name}.windows names "{m}", which is not a wsl machine under machines:' for m in win
             if (cfg['machines'].get(m) or {}).get('transport') != 'wsl']
    pr = p.get('priority', 0)
    if isinstance(pr, bool) or not isinstance(pr, int) or pr < 0:
        errs.append(f'projects.{name}.priority is {pr!r}: a whole number, 0 for the most important project, 1 for the next')
    if 'repo' in p and not (isinstance(p['repo'], str) and re.fullmatch(r'[\w.-]+/[\w.-]+', p['repo'])):
        errs.append(f'projects.{name}.repo is {p["repo"]!r}: the GitHub repository as owner/name, e.g. octo/my-app')
    errs.extend(_queued_check_errors(cfg, name, p))
    return errs


def _queued_check_errors(cfg, name, project):
    errors = []
    machine = project.get('queued_check_machine')
    if machine is not None and (not isinstance(machine, str) or machine not in cfg['machines']):
        errors.append(f'projects.{name}.queued_check_machine is unknown: choose a configured household worker')
    minutes = project.get('queued_check_minutes', 30)
    if type(minutes) is not int or minutes < 0:
        errors.append(f'projects.{name}.queued_check_minutes is invalid: use a non-negative whole number of minutes')
    return errors


def target_errors(key, v):
    """A target_pct: a percentage above 0 and up to 100, or absent (100)."""
    if v is None or (not isinstance(v, bool) and isinstance(v, (int, float)) and 0 < v <= 100):
        return []
    return [f'{key} is {v!r}: the % of the quota to use by its spend-by time, above 0 and up to 100 (default 100)']


def _main_errors(cfg):
    m = cfg['main']
    if not isinstance(m, dict):
        return [f'main is {m!r}: write it as a mapping, e.g. main: {{agent: cursor, fallback: [agy, local]}}']
    fallback = m.get('fallback')
    if not isinstance(fallback, list):
        return [f'main.fallback is {fallback!r}: a list of workers, e.g. [agy, cursor]']
    errs = [f'main.fallback names "{n}", which is not under workers:' for n in fallback if n not in cfg['workers']]
    # main.agent may be a worker or auto (Tutti picks); a missing worker name is left to runtime (current/choose),
    # so a default of claude on a config without that worker still loads (tests and lean configs).
    preferred = m.get('preferred') or ''
    if preferred and preferred not in cfg['workers']:
        errs.append(f'main.preferred names "{preferred}", which is not under workers: '
                    'set it to a worker, or leave it empty (defaults to the first of main.fallback, else claude)')
    errs += target_errors('main.target_pct', m.get('target_pct'))
    commands = m.get('commands') if isinstance(m.get('commands'), dict) else {}
    errs += [f'main.commands.{n}: "{n}" is not under workers:' for n in commands if n not in cfg['workers']]
    errs += [f'main.commands.{n} is {c!r}: a list such as [claude, -p, "{{prompt}}"]' for n, c in commands.items()
             if not isinstance(c, list) or not c or not all(isinstance(x, str) for x in c)]
    for key in ('check_seconds', 'command_timeout'):
        v = m.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
            errs.append(f'main.{key} is {v!r}: use a number above 0')
    rounds = m.get('rounds')
    if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 1:
        errs.append(f'main.rounds is {rounds!r}: use a whole number, 1 or more (a local model\'s answers before it is stopped)')
    return errs


def _account_pace_errors(name, a):
    errs = []
    share = a.get('share', 1)
    if not isinstance(share, (int, float)) or not 0 < share <= 1:
        errs.append(f'accounts.{name}.share is {share!r}: use a fraction above 0 and up to 1 (0.5 = half)')
    panic_at = a.get('panic_at', 95)
    if not isinstance(panic_at, (int, float)) or not 0 < panic_at <= 100:
        errs.append(f'accounts.{name}.panic_at is {panic_at!r}: use a percentage above 0 and up to 100 (95 = panic at 95 % used)')
    errs += target_errors(f'accounts.{name}.target_pct', a.get('target_pct'))
    for key, hint in (('stale_hours', 'hours after which a hand reading is old (0: never remind)'),
                      ('task_pct', 'the points of quota one bounded task costs, e.g. 2'),
                      ('reserve', 'points of the quota the planner leaves for work outside Tutti (default 0)'),
                      ('window_points', 'the points of its limit one whole window costs, e.g. 10')):
        v = a.get(key, 1)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            errs.append(f'accounts.{name}.{key} is {v!r}: use a number, 0 or more: {hint}')
    if 'reading_file' in a and (not isinstance(a['reading_file'], str) or not a['reading_file']):
        errs.append(f'accounts.{name}.reading_file is {a["reading_file"]!r}: give the path of the file an orchestrator writes its % to')
    return errs


def _interval_errors(key, spec):
    every = spec.get('every_minutes', 1)
    if isinstance(every, bool) or not isinstance(every, (int, float)) or not math.isfinite(every) or every <= 0:
        return [f'{key}.every_minutes is {every!r}: use a number of minutes above 0']
    return []


def _command_errors(key, spec, needs):
    if not isinstance(spec, dict):
        return [f'{key} is {spec!r}: write it as a mapping with command: [...] and {needs}:']
    errs = []
    cmd = spec.get('command')
    if not isinstance(cmd, list) or not cmd or not all(isinstance(c, str) for c in cmd):
        errs.append(f'{key}.command is missing: a list such as [agy, -p, /usage, --output-format, json]')
    want = (int, float) if needs == 'allowance' else str
    if isinstance(spec.get(needs), bool) or not isinstance(spec.get(needs), want) or not spec.get(needs):
        errs.append(f'{key}.{needs} is missing (docs/USAGE-PACING.md: Automatic readings)')
    return errs + _interval_errors(key, spec)


def _regex_errors(key, value):
    try:
        re.compile(value)
    except (re.error, TypeError) as e:
        return [f'{key} is {value!r}, not a regular expression ({e}): write a pattern such as "cursor-agent"']
    return []


READER_FORMATS = (None, 'github-premium', 'cursor-api', 'codex-app-server', 'browser-usage')
EXTRA_ACCOUNT_KEYS = {'credits', 'note', 'name'}   # read by the code, not in the Settings tab's schema


def reader_problems(name, a):
    """Why this version cannot read accounts.<name>.reader (an unknown format, a missing command or field), or []."""
    key, r = f'accounts.{name}.reader', a['reader']
    fmt = r.get('format') if isinstance(r, dict) else None
    if fmt not in READER_FORMATS:
        return [f'{key}.format is {fmt!r}, which this Tutti ({_version()}) cannot read (it knows '
                f'{", ".join(f for f in READER_FORMATS if f)} or a command); a newer Tutti may']
    if fmt == 'cursor-api':   # Cursor's account call (tutti/cursorusage.py): no command
        from . import cursorusage
        if r.get('field') not in cursorusage.FIELDS:
            return [f'{key}.field is {r.get("field")!r}: one of {", ".join(cursorusage.FIELDS)} '
                    '(autoPercentUsed is "Cursor Models", apiPercentUsed "Other Models")']
        return []
    if fmt == 'codex-app-server':
        if r.get('bucket') not in (None, 'primary', 'secondary'):
            return [f'{key}.bucket is {r.get("bucket")!r}: use primary or secondary, or omit it to match accounts.{name}.window']
        return _interval_errors(key, r)
    if fmt == 'browser-usage':
        return [f'{key}.format is browser-usage: Tutti no longer opens a usage page to read usage (owner, 2026-11-23); '
                f'remove accounts.{name}.reader, or give it an API or command reader']
    return _command_errors(key, r, 'allowance' if fmt == 'github-premium' else 'bucket')


def _version():
    from . import __version__
    return __version__


def lenient(cfg):
    """Warnings, never errors, for what a config written for another Tutti version may hold: an account key this version
    does not know is ignored, and a reader it cannot read is skipped (removed from the account), so the rest of the config
    and the dashboard still start. Kept in cfg['_warnings']."""
    from . import settings_schema  # it imports this module
    known = {k.split('.')[2] for k in settings_schema.FIELDS if k.startswith('accounts.*.')} | EXTRA_ACCOUNT_KEYS
    warns = []
    for name, a in (cfg.get('accounts') or {}).items():
        if not isinstance(a, dict):
            continue
        warns += [f'accounts.{name}.{k} is not a key Tutti {_version()} knows: ignored (a newer Tutti may read it)'
                  for k in a if k not in known]
        if 'reader' in a:
            problems = reader_problems(name, a)
            if problems:
                warns += [f'{p}: this reader is skipped; the account still works with readings by hand' for p in problems]
                a.pop('reader')
    from . import shards  # a shard entry this version cannot use is skipped with a warning
    warns += shards.lenient(cfg)
    cfg['_warnings'] = warns
    return warns


def _account_source_errors(name, a):
    """usage_url, reader, plan and match: where readings come from without the owner's input."""
    key = f'accounts.{name}'
    errs = []
    url = a.get('usage_url')
    if url is not None and (not isinstance(url, str) or not url.startswith('https://')):
        errs.append(f'{key}.usage_url is {url!r}: give the https:// address of the provider\'s usage page')
    if 'claude_usage_bucket' in a and a['claude_usage_bucket'] not in ('seven_day', 'fable'):
        errs.append(f'{key}.claude_usage_bucket is invalid: select seven_day or fable')
    if 'plan' in a:   # a reader this version cannot read is skipped with a warning (lenient), never an error
        errs += _command_errors(f'{key}.plan', a['plan'], 'field')
    return errs + _match_errors(key, a.get('match'))


def _account_worker_errors(cfg, name, a):
    errs = _limits_errors(cfg, name, a.get('limits'))
    if a.get('worker') and a['worker'] not in cfg['workers']:
        errs.append(f'accounts.{name}.worker names "{a["worker"]}", which is not under workers:')
    args = a.get('args', [])
    if not isinstance(args, list) or not all(isinstance(x, str) for x in args):
        errs.append(f'accounts.{name}.args is {args!r}: a list of extra arguments for its worker, e.g. [--model, gemini-3.8-flash-high]')
    return errs


def _limits_errors(cfg, name, limits):
    if limits is None:
        return []
    if not isinstance(limits, list) or not all(isinstance(x, str) for x in limits):
        return [f'accounts.{name}.limits is {limits!r}: a list of other accounts that also bound this one, e.g. [agy-claude-weekly]']
    return [f'accounts.{name}.limits names "{n}", which is not under accounts: (or it is turned off)' if n != name
            else f'accounts.{name}.limits names the account itself: name its other window, e.g. {name}-weekly'
            for n in limits if n == name or n not in cfg['accounts']]


def _match_errors(key, m):
    if m is None:
        return []
    if not isinstance(m, dict) or not m.get('command'):
        return [f'{key}.match needs command: a pattern for the job command lines of this account (e.g. "\\bagy\\b")']
    errs = _regex_errors(f'{key}.match.command', m['command'])
    return errs + (_regex_errors(f'{key}.match.model', m['model']) if 'model' in m else [])


def _dashboard_errors(d):
    if not isinstance(d, dict):
        return [f'dashboard is {d!r}: write it as a mapping, e.g. dashboard: {{port: 4777}}, or remove the key']
    errs = []
    port = d.get('port')
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        errs.append(f'dashboard.port is {port!r}: use a port number such as 4777')
    for key in ('refresh_seconds', 'probe_seconds', 'stall_minutes'):
        v = d.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            errs.append(f'dashboard.{key} is {v!r}: use a number above 0')
    bind = d.get('bind')
    if not isinstance(bind, str) or not bind:
        errs.append(f'dashboard.bind is {bind!r}: use an address such as 127.0.0.1 (another one needs `tutti auth setup`)')
    origins = d.get('origins')
    if not isinstance(origins, list) or not all(isinstance(o, str) and _origin_ok(o.rstrip('/'))
                                                for o in origins):
        errs.append(f'dashboard.origins is {origins!r}: list https origins such as https://tutti.example '
                    '(no path; plain http only on a loopback name)')
    return errs + _shape_errors(d.get('shapes')) + _typical_errors(d.get('typical_minutes'))


def _origin_ok(origin):
    """An https origin, or plain http only on a loopback name: a session cookie never crosses a network in clear text."""
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(origin)
        port_ok = parts.port is None or parts.port > 0   # a bad port raises ValueError
    except ValueError:
        return False
    if not port_ok or not parts.netloc or parts.path or parts.query or parts.fragment or parts.username:
        return False
    return parts.scheme == 'https' or (parts.scheme == 'http' and parts.hostname in ('127.0.0.1', 'localhost', '::1'))


def _auth_errors(a):
    if not isinstance(a, dict):
        return [f'auth is {a!r}: write it as a mapping, e.g. auth: {{session_hours: 72}}, or remove the key']
    errs = []
    cid = a.get('client_id') or ''
    if cid and not re.fullmatch(r'\d{4,}-[a-z0-9]{8,}\.apps\.googleusercontent\.com', str(cid)):
        errs.append('auth.client_id is not a Google OAuth client ID (…apps.googleusercontent.com): copy it from the console, '
                    'or run `tutti auth setup`')
    if not _positive(a.get('session_hours')):
        errs.append(f'auth.session_hours is {a.get("session_hours")!r}: use hours above 0, e.g. 72')
    return errs


def _positive(v):
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) and v > 0


def _typical_errors(t):
    """dashboard.typical_minutes: {job kind: minutes}; 0 or null turns the rough estimate off for that kind."""
    if not isinstance(t, dict):
        return [f'dashboard.typical_minutes is {t!r}: write it as a mapping such as {{agent: 20}}, or remove the key']
    return [f'dashboard.typical_minutes.{k} is {v!r}: use minutes above 0, or 0 / null to turn it off'
            for k, v in t.items() if v not in (None, 0) and not _positive(v)]


def _shape_errors(shapes):
    """dashboard.shapes: {name: {match or kind, phases: [{name, when}] or count + total / total_command, machine}}; a shape with
    neither phases nor count only names a kind of job (and its machine) for the estimates from history."""
    if not isinstance(shapes, dict):
        return [f'dashboard.shapes is {shapes!r}: write it as a mapping of names to shapes, or remove the key']
    return [e for name, s in shapes.items() for e in _one_shape_errors(f'dashboard.shapes.{name}', s)]


def _one_shape_errors(where, s):
    if not isinstance(s, dict) or not (s.get('match') or s.get('kind')):
        return [f'{where}: give it match (a regex on the job title) or kind (quiet, script, run, ...)']
    errs = []
    if s.get('count') and not (s.get('total') or s.get('total_command')):
        errs.append(f'{where}.count: give total (a number) or total_command (prints the number)')
    if 'total' in s and not _positive(s['total']):
        errs.append(f'{where}.total is {s["total"]!r}: use a number above 0, or total_command')
    if 'phases' in s and not isinstance(s['phases'], list):
        errs.append(f'{where}.phases is {s["phases"]!r}: write a list such as [{{name: build}}, {{name: test, when: "^test"}}]')
    errs += _regex_errors(f'{where}.match', s['match']) if s.get('match') else []
    errs += _regex_errors(f'{where}.count', s['count']) if s.get('count') else []
    phases = s.get('phases') or []
    for i, p in enumerate(phases if isinstance(phases, list) else []):
        if not isinstance(p, dict) or not p.get('name'):
            errs.append(f'{where}.phases[{i}]: write {{name: ..., when: <regex>}} (the first phase may leave out when)')
        elif p.get('when'):
            errs += _regex_errors(f'{where}.phases[{i}].when', p['when'])
    return errs


def load(path=None, start=None, env=None):
    env = os.environ if env is None else env
    path = path or find(start, env)
    if not path:
        dest = xdg_config_path(env)
        raise ConfigError(
            f'no config found here, in a parent folder or at {dest}: '
            f'copy with `cp {EXAMPLE} {dest}` and edit it, or set TUTTI_CONFIG to its path', 'not_found')
    with open(path, encoding='utf8') as f:
        raw = parse(f.read(), path)
    from . import controls  # the owner's switches from the dashboard, kept in the state folder
    state = ((raw or {}).get('project') or {}).get('state') if isinstance(raw, dict) else None
    raw = controls.apply(raw, controls.read(state or DEFAULTS['project']['state']))
    from . import users  # the household's machines this member shares or uses (docs/HOUSEHOLD.md), kept in user.json
    raw = users.apply(raw, users.read(state or DEFAULTS['project']['state']))
    cfg = normalise(raw)
    cfg['raw_entries'] = {k: copy.deepcopy((raw or {}).get(k) or {}) for k in ('workers', 'accounts', 'machines')}
    errs = validate(cfg)
    if errs:
        raise ConfigError(f'{path} has {len(errs)} problem(s):\n  - ' + '\n  - '.join(errs), 'invalid')
    for w in cfg['_warnings']:
        sys.stderr.write(f'tutti: warning: {path}: {w}\n')
    cfg['_path'] = os.path.abspath(path)
    from . import fleet  # the discovered local model workers (<state>/fleet.json), added after validation: built valid
    fleet.apply(cfg)
    from . import tz
    tz.use(cfg)
    return cfg


# A project with no priority comes after every numbered one (projects.<name>.priority: 0 is the most important).
UNRANKED_PRIORITY = 100


def project_priority(cfg, name):
    """projects.<name>.priority (0 is the most important); UNRANKED_PRIORITY for a project without one or not in the config.
    The one helper every scheduler uses: the autopilot's dispatch and fill_room, and idle dispatch."""
    p = ((cfg.get('projects') or {}).get(name) or {}) if name is not None else {}
    team = organization.teams(cfg).get(organization.team_for(cfg, name), {})
    if 'priority' in team:
        return team['priority']
    v = p.get('priority') if isinstance(p, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else UNRANKED_PRIORITY


def project_of_repo(cfg, repo):
    """The project an autopilot repo belongs to: the one whose self_improve.autopilot_repo names it, else the one whose
    `match` finds the repo's name or folder; None when no project claims it."""
    projects = cfg.get('projects') or {}
    for name, p in projects.items():
        if ((p or {}).get('self_improve') or {}).get('autopilot_repo') == repo:
            return name
    path = (((cfg.get('autopilot') or {}).get('repos') or {}).get(repo) or {}).get('path') or ''
    for name, p in projects.items():
        rx = (p or {}).get('match')
        if isinstance(rx, str) and rx and any(re.search(rx, x, re.I) for x in (repo, path) if x):
            return name
    return None


def repo_priority(cfg, repo):
    return project_priority(cfg, project_of_repo(cfg, repo))


def expand(p):
    return os.path.abspath(os.path.expanduser(p))


class RepoMissing(OSError):
    """An autopilot repository has no git work tree on this machine and none could be cloned."""


def _work_tree(path, run):
    try:
        r = run(['git', '-C', path, 'rev-parse', '--is-inside-work-tree'], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and r.stdout.strip() == 'true'


def repo_dir(repo, name='', run=subprocess.run):
    """The work tree of an autopilot.repos entry on this machine. `path` may start with `~` (each machine's own home); a
    path copied from another computer (`tutti move` rewrites homes but carries no checkouts) that is missing or empty is
    cloned from the entry's `url`. Never clones over a folder that holds files."""
    path = expand(repo['path'])
    if _work_tree(path, run):
        return path
    url, key = repo.get('url'), f'autopilot.repos.{name or "<repo>"}'
    empty = not os.path.exists(path) or (os.path.isdir(path) and not os.listdir(path))
    if url and empty:
        try:
            r = run(['git', 'clone', '--quiet', '--', url, path], capture_output=True, text=True, timeout=900)
        except (OSError, subprocess.SubprocessError) as e:
            raise RepoMissing(f'{path} is not a git work tree on this machine and cloning {url} failed ({e}): clone it there '
                              f'by hand or fix {key}.path') from e
        if r.returncode == 0:
            return path
        raise RepoMissing(f'{path} is not a git work tree on this machine and cloning {url} failed '
                          f'({(r.stderr or "").strip()[:200]}): clone it there by hand or fix {key}.path')
    hint = f'set {key}.url so Tutti clones it' if not url else 'the folder holds files, so Tutti did not clone over it'
    raise RepoMissing(f'{path} is not a git work tree on this machine: clone the repository there, point {key}.path '
                      f'at its checkout (`~/...` follows each machine\'s home), or {hint}')


def state_dir(cfg):
    d = expand(cfg['project']['state'])
    os.makedirs(d, exist_ok=True)
    return d


def state_dir_of_machine(machine):
    """The state folder a household machine's entry was made under (`tutti household machine use` records it)."""
    return expand(machine.get('household_state') or DEFAULTS['project']['state'])

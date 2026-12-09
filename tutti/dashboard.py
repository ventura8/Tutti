"""`tutti dashboard`: a local web dashboard (an installable PWA) over the state Tutti already keeps.
Standard library only: a threaded HTTP server bound to 127.0.0.1, static files from tutti/web, and /api/state as JSON.
Machines and workers are probed in a background thread (ssh and model servers can be slow); the rest is read per request."""
import gzip
import hashlib
import hmac
import html
import json
import math
import mimetypes
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

from . import (
    __version__,
    agentsview,
    aiassist,
    authweb,
    autocompact,
    autopilot,
    bridge,
    browsercmd,
    chatrun,
    conduct,
    config,
    connect,
    controls,
    dashtelemetry,
    devicecard,
    devicesweb,
    discovered,
    energy,
    fill,
    fleet,
    github,
    handover,
    helper,
    homeassistant,
    hostapi,
    householduse,
    httpguard,
    idlecheck,
    joblog,
    keepon,
    linkheal,
    local,
    move,
    needs,
    owner,
    pacing,
    presence,
    projects,
    readers,
    recovery,
    releases,
    remote,
    report,
    rolematrix,
    scouts,
    selftest,
    settings,
    setupcmd,
    sleepwatch,
    state,
    stuck,
    taskdetail,
    tasklist,
    telemetry,
    transfer,
    trial,
    unblocker,
    update,
    vpncmd,
    welcome,
    workers,
    workq,
)
from . import dispatch as keepbusy  # dashboard.dispatch() routes POSTs

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'web')
BIND = '127.0.0.1'
JSON_TYPE = 'application/json'
TYPES = {'.webmanifest': 'application/manifest+json', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.html': 'text/html; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png', '.json': JSON_TYPE}
# Never echoes the request path back: nothing the browser sent is reflected into a response.
SOCKET_TIMEOUT = 30    # seconds a connection may stay silent
MAX_CONNECTIONS = 128  # requests served at once (pages poll; a host opening connections without end is cut off)
NOT_FOUND = b'{"error": "this path is not part of the dashboard: open / instead"}'
TOKEN_SLOT = b'__TUTTI_TOKEN__'   # index.html carries this server's token in <meta name="tutti-token">
INDEX = 'index.html'
HTTPS_SLOT = b'__TUTTI_HTTPS__'   # index.html's <meta name="tutti-https">: the private https name to install the app from
VERSION_SLOT = b'__TUTTI_VERSION__'   # index.html's <meta name="tutti-version"> and sw.js's cache name: the running version
MAX_BODY = 4096
BODY_LIMITS = {}   # filled below: a setting's YAML may be longer than a reading
STARTED = time.time()   # when this process started: a restarted dashboard answers /api/health with a new one
RESTART_DELAY = 0.5   # seconds: the answer reaches the page before the process starts again
NOTE_MAX = 200
RESET_PAST = timedelta(days=1)
RESET_AHEAD = timedelta(days=62)
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "manifest-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")



IDLE_LOG = 'idle-with-work.json'


def idle_log(cfg, found):
    """Appends a new idle-with-work case to <state>/idle-with-work.json (bounded) and returns the last few, newest first."""
    from . import tz
    path = os.path.join(config.state_dir(cfg), IDLE_LOG)
    try:
        with open(path, encoding='utf8') as f:
            lines = json.load(f)
        lines = [e for e in lines if isinstance(e, dict)] if isinstance(lines, list) else []   # junk lines are dropped
    except (OSError, ValueError):
        lines = []
    new = idlecheck.entry(found, tz.show(datetime.now(timezone.utc))) if found else None
    kept = idlecheck.keep(lines, new)
    if kept is not lines and kept != lines:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf8') as f:
                json.dump(kept, f)
            os.replace(tmp, path)
        except OSError:
            pass   # a read-only state folder: the note still shows; the log just is not kept
    return [{k: v for k, v in e.items() if k not in ('sig', 'ended')} for e in reversed(kept[-idlecheck.LOG_SHOWN:])]


class Collector:
    """Holds the latest probes and refreshes them every `probe_seconds` in a daemon thread."""

    def __init__(self, cfg, probe_fn=remote.probe, available_fn=workers.available, clock=time.time, reader=None, stored_fn=None,
                 activity_fn=projects.probe_activity, prs_fn=releases.all_prs, readings_fn=remote.device_readings,
                 power_fn=remote.power_readings, ollama_fn=local.ollama_get):
        self.cfg, self.probe_fn, self.available_fn, self.clock = cfg, probe_fn, available_fn, clock
        self.power_fn, self.ollama_fn = power_fn, ollama_fn
        self.readings_fn = readings_fn
        self.activity_fn, self.prs_fn = activity_fn, prs_fn
        self.stored_fn = stored_fn or (lambda m: transfer.stored(cfg, m))
        self.reader = reader or readers.Readers(cfg, clock=clock)
        self.probes = {}
        self.autopilot_parallel_limit = cfg.get('_parallel_limit')
        self.lock = threading.Lock()
        self.read_lock = threading.Lock()   # the probe thread and a Refresh readings click never run the readers at once
        self.stop = threading.Event()
        self.env = os.environ   # the scouts' webhook variables (names only ever leave this process)
        self.update_error = None
        self.updating = threading.Lock()   # one update round at a time in this dashboard (the daily one or a click)
        self.config_error = None
        self.config_mtime = self.config_stamp()   # as loaded: an edit before the first probe is still seen

    def read_usage(self, force=False):
        """The automatic readings: each account's reader (cached per command unless `force`) and limit messages in recent job
        logs, appended to the usage log when they say something new."""
        with self.read_lock:
            now = datetime.fromtimestamp(self.clock(), timezone.utc)
            found = self.reader.read_all(now, force)
            # A remote observation may be made while read_all is in flight; validate it against the receipt time.
            received = datetime.fromtimestamp(self.clock(), timezone.utc)
            readers.record(state.usage_log_path(self.cfg), found, self.reader.scan_jobs(received), received)
            files = {}
            readers.record_files(state.usage_log_path(self.cfg), self.cfg['accounts'], self.cfg, status=files)
            for name, result in files.items():
                if name not in found:
                    found[name] = result
                elif result.get('problem') and not found[name].get('problem'):
                    found[name] = {**found[name], 'problem': result['problem']}
            return found

    def refresh_readings(self):
        """Refresh readings (the dashboard button): the readers now, without waiting for the next probe or their interval."""
        found = self.read_usage(force=True)
        with self.lock:
            self.probes = {**self.probes, 'readers': found}
        return found

    def config_stamp(self):
        """The config file's modification time, None when there is no file or it cannot be read."""
        path = self.cfg.get('_path')
        try:
            return os.stat(path).st_mtime if path else None
        except OSError:
            return None

    LOAD_ERRORS = (config.ConfigError, OSError, ValueError, TypeError, AttributeError, KeyError)   # any edit a load cannot take

    def broken_config(self, e):
        return f'the config changed and does not load ({e}): the dashboard keeps the last good one until it is fixed'

    def reload_round(self):
        """The round's reload. A config broken by an edit keeps the last good one and says why on the page; it was a
        ConfigError crash in load at every probe round (t255)."""
        try:
            self.reload()
        except self.LOAD_ERRORS as e:
            self.config_error = self.broken_config(e)

    def follow_config(self):
        """The config read again when its file changed since it was loaded: a worker added after the dashboard started is
        probed at once, as `tutti workers` sees it (both read the same file). A broken edit keeps the last good config, and
        why is returned at every probe until the file loads again, for the page."""
        mtime = self.config_stamp()
        if mtime is None or mtime == self.config_mtime:
            return self.config_error
        self.config_mtime = mtime
        try:
            self.reload()
        except self.LOAD_ERRORS as e:
            self.config_error = self.broken_config(e)
        else:
            self.config_error = None
        return self.config_error

    def refresh(self):
        config_error = self.follow_config()
        readings = self.readings_fn
        if readings is remote.device_readings:   # the real one: a device whose Wireless debugging went off is revived
            readings = keepon.readings_with_revive(self.cfg, readings)
        probe_fn, activity_fn, power_fn = self.round_fns()
        fresh = state.probe_all(self.cfg, probe_fn, self.available_fn, clock=self.clock, stored_fn=self.stored_fn,
                                readings_fn=readings)
        if config_error:
            fresh['error'] = config_error
        fresh['activity'] = projects.probe_all(self.cfg, activity_fn)
        fresh['prs'] = self.prs_fn(self.cfg)
        try:   # local models: power and models read, energy added to the day's buckets (tutti/energy.py)
            fresh['energy'] = energy.probe_all(self.cfg, power_fn, self.ollama_fn)
            energy.sample(self.cfg, fresh['energy'], self.clock(), 2 * self.cfg['dashboard']['probe_seconds'])
            fleet.after_probe(self.cfg, fresh, self.clock())   # every machine's models: the local workers follow them
        except (OSError, ValueError) as e:
            fresh['energy_error'] = f'local models\' power readings failed ({e}): the next probe tries again'
        try:
            fresh['readers'] = self.read_usage()
        except (OSError, ValueError) as e:   # a broken usage log must not hide machines and workers
            fresh['readers'] = {}
            fresh['error'] = f'automatic usage readings failed ({e}): fix the usage log, the next probe tries again'
        with self.lock:
            self.probes = fresh
        return fresh

    def round_fns(self):
        """(probe_fn, activity_fn, power_fn) for one round: with the real ones, each machine's probe also reads its activity
        and its power in the same ssh call (remote.bundle_script), and the activity and energy cards take those readings
        instead of calling it again (t132). An injected function keeps its own calls."""
        if self.probe_fn is not remote.probe:
            return self.probe_fn, self.activity_fn, self.power_fn
        activity = self.activity_fn is projects.probe_activity
        power_on = ({n: h['on'] for n, h in energy.hosts(self.cfg).items()} if self.power_fn is remote.power_readings else {})
        got, served, guard = {}, set(), threading.Lock()

        def probe_fn(machine):
            name = machine.get('name')
            p = remote.probe(machine, bundle={'activity': activity, 'power': power_on.get(name)})
            bundled = p.__dict__.pop('bundled', None)
            with guard:
                got[name] = (p.reachable, bundled)
            return p

        def activity_fn(machine):
            reachable, bundled = got.get(machine.get('name'), (True, None))
            if not reachable:
                return {'error': "not looked at: the machine did not answer this round's probe, the next round tries again"}
            if bundled and 'activity' in bundled:
                return projects.parse_activity(bundled['activity'])
            return self.activity_fn(machine)

        def power_fn(machine, on):
            name = machine.get('name')
            reachable, bundled = got.get(name, (True, None))
            with guard:
                first = name not in served
                served.add(name)
            if not reachable:
                return None
            text = (bundled or {}).get('power')
            if first and text is not None:
                return energy.parse_power(text) if '== end' in text else None
            return self.power_fn(machine, on)
        return probe_fn, activity_fn, power_fn

    def autopilot_tick(self):
        """Run autopilot when on; when off, checkpoint and conservatively hold reported running work."""
        if not autopilot.enabled(self.cfg):
            autopilot.checkpoint_while_off(self.cfg, self.clock())
            return None
        # A round owns its measurements; other dashboard requests keep their shared config unchanged.
        round_cfg = {k: v for k, v in self.cfg.items() if k not in ('_host_raw', '_host', '_disk', '_parallel_limit')}
        if self.autopilot_parallel_limit is not None:
            round_cfg['_parallel_limit'] = self.autopilot_parallel_limit
        snap = self.snapshot()
        round_cfg['_sharing_machine_at'] = autopilot._ts(snap['machines'].get('probe_started_at'))
        states = {a['name']: a for a in snap['usage']['accounts']}
        from . import sharing  # a household member's heartbeat rides on the round; shared machines offer its grant only
        machines = sharing.limit_items(self.cfg, [dict(m) for m in snap['machines']['items']], self.clock())
        beat = sharing.beat(self.cfg, datetime.fromtimestamp(self.clock(), timezone.utc), machines)
        def reader_status():
            with self.lock:
                return dict(self.probes.get('readers') or {})
        out = autopilot.tick(round_cfg, states, machines, beat=beat, reader_status=reader_status)
        self.autopilot_parallel_limit = round_cfg.get('_parallel_limit')
        try:   # the work queue: machines with a free slot left after the autopilot run the projects' jobs (tutti/workq.py)
            workq.tick(round_cfg, machines)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
            self.probes = {**self.probes, 'workq_error': f'the work queue failed ({e}): the next round tries again'}
        return out

    def update_round(self, force=False):
        """`tutti update` in the background: the daily round (update.auto, update.every_hours) or a click on Update now.
        Returns False when a round is already running here or none is due."""
        if not (force or update.due(self.cfg, self.clock(), update.load(self.cfg))) or not self.updating.acquire(blocking=False):
            return False

        def go():
            try:
                update.run(self.cfg, clock=self.clock, when_due=not force)
            except Exception as e:  # Busy (another round runs), or a failure update.run already noted in the round's file
                self.update_error = None if isinstance(e, update.Busy) else f'{type(e).__name__}: {e}'
            finally:
                self.updating.release()
        threading.Thread(target=go, name='tutti-update', daemon=True).start()
        return True

    def dispatch_tick(self):
        """One dispatch round after each probe: idle devices and machines pull pending shards; the idle watchdog's rows."""
        snap = self.snapshot()
        accounts = {a['name']: a for a in snap['usage']['accounts']}
        from . import coordinator, fairshare
        members = presence.members_of(coordinator.load(coordinator.state_path(self.cfg)), time.time(), fairshare.STALE_SECONDS)
        p = keepbusy.tick(self.cfg, snap['devices']['items'], snap['machines']['items'], accounts, members=members,
                          models=presence.probe_models(self.cfg))
        from . import jobmove
        jobmove.auto_moves(self.cfg, kill=handover.end_tree, stop=keepbusy.stop_pid)   # opt-in: presence.move_after_minutes
        return p

    def scouts_tick(self):
        """One scouts round after each probe: answers collected, due watches and queued questions sent within the allowance."""
        if not self.cfg.get('scouts'):
            return []
        states = {a['name']: a for a in self.snapshot()['usage']['accounts']}
        try:
            events, error = scouts.tick(self.cfg, states, env=self.env), None
        except scouts.ScoutError as e:
            events, error = [], str(e)
            if error != self.probes.get('scout_error'):   # said once per change, not every 30 s
                sys.stderr.write(f'tutti: scouts: {error}\n')
        with self.lock:
            self.probes = {**self.probes, 'scout_error': error}
        return events

    SNAPSHOT_FILE = 'dashboard-state.json'

    def save_snapshot(self):
        """The round's state in <state>/dashboard-state.json, mode 600, for `tutti tui` to show at once (t201). Viewer-level
        data only (it is what /api/state sends every signed-in viewer); a write that fails changes nothing else."""
        path = os.path.join(config.state_dir(self.cfg), self.SNAPSHOT_FILE)
        try:
            data, etag = StateCache.assemble(self)
            cache = state_cache(self)
            with cache.lock:   # the round's assembly also answers /api/state: the first page never waits for one (t956)
                cache.keep(data, etag)
            fd = os.open(path + '.tmp', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'wb') as f:
                f.write(data)
            os.replace(path + '.tmp', path)
        except OSError:
            pass

    def link_round(self):
        """Two-sided link repair, this side (tutti/linkheal.py): every unreachable host diagnosed and repaired, with backoff."""
        try:
            records, events = linkheal.round_(self.cfg, (self.snapshot().get('machines') or {}).get('items') or [])
        except (OSError, ValueError) as e:
            sys.stderr.write(f'tutti: link repair round failed ({type(e).__name__}: {e})\n')
            return
        for e in events:
            sys.stderr.write(f'tutti: links: {e}\n')
        with self.lock:
            self.probes = {**self.probes, 'links': records}

    def acting_rounds(self):
        """Every round that starts work, takes a lease or sends something: only where Tutti is active."""
        self.update_round()
        self.link_round()
        self.autopilot_tick()
        self.dispatch_tick()
        self.scouts_tick()
        dashtelemetry.tick(self.cfg)
        aiassist.tick_in_background(self.cfg)   # off unless an admin opted in
        unblocker.tick_in_background(self.cfg)   # blocked or failing work cleared, local first (docs/TELEMETRY.md, *The unblocker*)
        welcome.tick(self.cfg)   # the owner back: their welcome-back summary
        needs.tick(self.cfg)   # the questions only a person can answer, delivered in batches (docs/NEEDS.md)
        # main agent in panic or spent: MAIN AGENT ROLE to the next in main.fallback (docs/CONDUCT.md)
        snap = self.snapshot()
        from . import chat, integrations
        for line in integrations.attention_tick(self.cfg, snap):   # Needs attention to Slack and Discord (t954)
            print(f'tutti: attention: {line}', file=sys.stderr)
        self.cfg['_model_sizes'] = chat.fleet_sizes(self.cfg)
        self.cfg['_worker_readiness'] = {w['name']: w.get('ready') for w in snap['workers']['items']}
        conduct.hand_off_role(self.cfg, snap['usage']['accounts'], now=datetime.now(timezone.utc), machines=snap['machines']['items'])
        from . import hhjobs  # members' jobs on the machines this login shares (docs/HOUSEHOLD.md, *Compute*)
        hhjobs.tick(self.cfg)

    def loop(self):
        while not self.stop.is_set():
            try:
                self.reload_round()   # time-bound switches (planned absences, blocked hours) apply as the clock passes them
                self.refresh()
                from . import quietmode  # this computer's person first: Tutti's own jobs calmed or stopped, models unloaded
                quietmode.guard_round(self.cfg)
                from . import failover  # only the active main machine acts; a fenced one only shows (docs/FAILOVER.md)
                if failover.may_write(self.cfg):
                    self.acting_rounds()
                self.save_snapshot()
            except Exception as e:  # a probe bug must not end the loop; the page shows the last good data and its age
                telemetry.capture_exception(type(e), e, e.__traceback__, where='dashboard-loop')
                state_error = f'probing failed ({type(e).__name__}: {e}); the dashboard keeps the last results'
                with self.lock:
                    self.probes = {**self.probes, 'error': state_error}
            self.stop.wait(float(self.cfg['dashboard']['probe_seconds']))

    def start(self):
        recovery.on_start(self.cfg)   # a power-off's torn writes repaired, orphaned runs marked interrupted (docs/PRESENCE.md)
        threading.Thread(target=self.loop, name='tutti-probes', daemon=True).start()
        sleepwatch.start_in_background(self.cfg)
        from . import intake
        if not os.environ.get('TUTTI_NO_DAEMONS'):
            intake.refresh_in_background(self.cfg)   # Work outside Tutti: git read off the snapshot's path
            chatrun.resume_follows(self)   # chat checks for a run's report that a restart cut short (t438)
        needs.backfill_in_background(self.cfg)   # tasks parked before the queue existed get their question (docs/NEEDS.md)

    def snapshot(self):
        with self.lock:
            probes = dict(self.probes)
        out = state.assemble(self.cfg, probes)
        state.with_readers(out['usage'], probes.get('readers'))
        out['main'] = conduct.main_state(self.cfg, out['usage']['accounts'])
        projects.tag(self.cfg, out['jobs']['items'])
        out['projects'] = projects.projects_state(self.cfg, out['jobs']['items'], out['machines']['items'], probes.get('activity'),
                                                  out['main']['running'], out['generated_at'])
        releases.attach(out['projects'], probes.get('prs'))
        out['probe_error'] = probes.get('error')
        out['local_models'] = {**energy.view(self.cfg, probes.get('energy'), out['machines']['items'], self.clock(),
                                                  worker_items=out['workers']['items'] if probes.get('workers') else None),
                               'error': probes.get('energy_error')}
        out['autopilot'] = autopilot.view(self.cfg)
        from . import depbots  # the Dependencies and security card (docs/SECURITY-INTAKE.md)
        out['security'] = depbots.view(self.cfg)
        out['household_use'] = householduse.view(self.cfg, self.clock())   # the headline and each machine's use (docs/FLEET.md)
        out['fleet'] = fleet.view(self.cfg)
        out['work_queue'] = workq.view(self.cfg)
        accounts = {a['name']: a for a in out['usage']['accounts']}
        out['scouts'] = {**scouts.view(self.cfg, accounts, self.env), 'error': probes.get('scout_error'), 'trial': trial.view(self.cfg)}
        out['agents'] = agentsview.cards(self.cfg, {**out, '_records': agentsview.records_of(self.cfg)})   # Agents tab (t252)
        out['controls'] = controls.view(self.cfg, controls.read(config.state_dir(self.cfg)))
        out['telemetry'] = dashtelemetry.view(self.cfg)
        out['setup'] = setupcmd.read_report(self.cfg)
        out['work_browser'] = browsercmd.view(self.cfg)
        from . import intake  # the intake guard (docs/INTAKE.md): commits and leases no Tutti task explains
        out['outside'] = intake.cached(self.cfg)
        from . import install  # a release installed under a running dashboard: shown until it restarts onto it
        out['restart_pending'] = install.restart_pending(config.ROOT)
        out['releases_stuck'] = stuck.cached(config.ROOT)   # merged versions no release publishes: never silent
        from . import sharing  # the household (docs/HOUSEHOLD.md): its members, shared machines' use per member, fairness
        out['household'] = sharing.view(self.cfg, self.clock())
        sharing.busy_for(out['machines']['items'], out['household'])
        for m in out['machines']['items']:   # two-sided link repair: each unreachable host's card says how reconnecting goes
            m['link'] = linkheal.note((probes.get('links') or {}).get(m.get('name')))
        out['controls']['opt_in'].append({'kind': 'autopilot', 'name': 'fill_room', 'on': out['autopilot']['fill_room'],
                                          'why': 'free room on the trigger accounts is filled from the repos\' sources by itself'})
        out['controls']['autocompact'] = autocompact.view(self.cfg)
        out['dispatch'] = keepbusy.view(self.cfg)
        devicecard.attach(self.cfg, out)   # one card per device: the pause, the idle watchdog and the reroute folded in
        out['presence'] = presence.attach(self.cfg, out, time.time())
        from . import jobmove
        out['presence']['waiting'] = jobmove.waiting(self.cfg)
        out['controls']['opt_in'].append({'kind': 'dispatch', 'name': 'keep_busy', 'on': out['dispatch']['enabled'],
                                          'why': 'idle devices and machines pull pending test shards by themselves; idle ones warn'})
        autocompact.tag_jobs(self.cfg, out['jobs']['items'])
        out['where'] = move.view(self.cfg, started=STARTED)
        theirs = bridge.client_jobs(self.cfg) if out['where']['clients'] else []
        if theirs:   # a client's own jobs (its scripts, ship checks) after a move: docs/MOVE.md
            out['jobs']['items'] = theirs + out['jobs']['items']
            out['jobs']['total'] += len(theirs)
        from . import waitlist  # the Queued list beside Running jobs: everything waiting and why
        live = sum(1 for j in out['jobs']['items'] if j.get('status') in ('running', 'stalled', 'starting'))
        out['queue'] = waitlist.view(self.cfg, out['where'], live, can_act=self.can_act())
        from . import workerstrip  # read-only Workers strip: running, queued, and last-hour finished runs per worker kind
        out['worker_strip'] = workerstrip.view(self.cfg, out['jobs']['items'], out['queue'], self.clock())
        out['idle_with_work'] = idlecheck.find(out)   # t254: room somewhere while queued work waits, with the queue's reasons
        out['idle_log'] = idle_log(self.cfg, out['idle_with_work'])   # t254: each new case, kept, the last few shown
        out['selftest'] = selftest.load(self.cfg)   # t241: the last live self-test
        from . import backup
        out['backup'] = backup.load(self.cfg)   # t246: the last backup, on the Self-test card
        last = update.load(self.cfg)
        from . import diskroom
        out['disk'] = diskroom.problems(self.cfg)   # this computer's temp folder and work disk (Machines card)
        from . import selfheal
        out['selfheal'] = selfheal.view(self.cfg)   # what self-healing repaired today (Machines card; docs/SELFHEAL.md)
        from . import hygiene
        out['hygiene'] = hygiene.view(self.cfg)   # yield flags, disks, WSL and clean-ups per machine (machine cards)
        from . import failover
        out['failover'] = failover.view(self.cfg)   # the backup main machine (Machines card; docs/FAILOVER.md)
        out['updates'] = {**update.view(self.cfg, last), 'running': self.updating.locked(), 'error': (last or {}).get('error')}
        return out

    def can_act(self):
        """Whether this dashboard's viewer may act on the Queued list: an admin (a sign-in with roles plugs in here)."""
        check = getattr(self, 'authorize', None)
        return check is None or check({}, 'admin') is None

    def reload(self):
        """The config read again after a switch, so routing, workers and the page see it at once."""
        if self.cfg.get('_path'):
            fresh = config.load(self.cfg['_path'])
            with self.read_lock:   # the usage readers follow the switch too: a resumed account is read, a paused one not
                self.cfg = fresh
                self.autopilot_parallel_limit = fresh.get('_parallel_limit')
                if hasattr(self.reader, 'cfg'):
                    self.reader.cfg = fresh
        return self.cfg


LOOPBACK = ('127.0.0.1', 'localhost', '::1')


def allowed_host(host, port, origins=()):
    """Only the loopback names with our port, and the hosts of dashboard.origins (sign-in required for those): a page on
    another site that rebinds its DNS to 127.0.0.1 is refused."""
    return host in (f'127.0.0.1:{port}', f'localhost:{port}', f'[::1]:{port}') or host in {urlsplit(o).netloc for o in origins}


def bind_of(cfg):
    return (cfg.get('dashboard') or {}).get('bind') or BIND


def private_client(addr):
    """A request from loopback or any private range (RFC 1918 from any subnet, as a router's VPN hands out, 100.64.0.0/10,
    fc00::/7): never one from the internet, whatever proxy or port forward someone set up."""
    from . import netpolicy
    return netpolicy.private(addr)


def reach_origins(collector):
    """The non-loopback origins this running server answers: none unless it started with sign-in on (an origin saved later,
    e.g. by `tutti auth setup --tailscale`, never opens a server that runs without sign-in)."""
    if not getattr(collector, 'signed', False):
        return ()
    bind = bind_of(collector.cfg)
    host = f'[{bind}]' if ':' in bind else bind
    lan = [] if bind in LOOPBACK else [f'{authweb.LOCAL_SCHEME}://{host}:{getattr(collector, "port", collector.cfg["dashboard"]["port"])}']
    return [*authweb.origins(collector.cfg), *lan]   # a LAN or VPN bind (netpolicy-checked at start) on plain http


def exposed(cfg):
    """True when others may reach the dashboard (a non-loopback bind, or dashboard.origins): sign-in is then required."""
    return bind_of(cfg) not in LOOPBACK or bool(authweb.origins(cfg))


def static_path(url_path):
    """The file under tutti/web for a request path, or None when it is outside it or missing."""
    rel = url_path.split('?', 1)[0].lstrip('/') or INDEX
    full = os.path.realpath(os.path.join(WEB, rel))
    if not full.startswith(os.path.realpath(WEB) + os.sep) or not os.path.isfile(full):
        return None
    return full


API_SETTINGS, API_RESTART, API_SETUP = '/api/settings', '/api/restart', '/api/setup'
API_PAIR, API_MOVE = '/api/devices/pair', '/api/devices/move'
API_QUEUE = '/api/queue'   # the Queued list's actions: an admin's (Run now, Move to, Cancel, Priority up or down)
API_TUTTI_MOVE = '/api/move'   # Tutti itself to another machine (docs/MOVE.md); API_MOVE moves a device
# these change the config or the queue: an admin's
API_OPENAPI = '/api/openapi.json'
API_LIMIT = '/api/machine-limit'   # a machine's limited-usage window (tutti/share.py), from its card
API_LAYOUT = '/api/dashboard-layout'   # per-user card order and sizes on #dashboard (t447)
ADMIN_PATHS = (API_LIMIT, API_SETTINGS, API_RESTART, API_SETUP, API_PAIR, API_MOVE, API_TUTTI_MOVE, '/api/vpn', API_QUEUE,
               '/api/ai-assist', '/api/main')
API_REPORT = '/api/report'   # Report a problem (docs/REPORT.md): every signed-in user, viewers included
API_VPN_STATUS = '/api/vpn/status'   # GET: the Private network card's state, 200 also when no VPN is set up
API_WORK_MOVE = '/api/work/move'   # work waiting on an away or asleep target moved now (docs/PRESENCE.md)
ADMIN_PATHS += (API_WORK_MOVE,)   # takes work off a member's computer: an admin's (a viewer gets 403 from the auth hook)
BODY_LIMITS[API_SETTINGS] = 65536


def authorize(collector, headers, need='admin'):
    """None when the request may use an admin part of the dashboard (Settings, Restart), else (status, why). The dashboard
    serves this computer only, so its owner is the admin; a sign-in with roles plugs in as `collector.authorize(headers,
    need)`, the one check every admin request passes."""
    check = getattr(collector, 'authorize', None)
    return check(headers, need) if callable(check) else None


def same_origin(origin, host, origins=()):
    """The page's own origin: plain HTTP on the request's host, or one of dashboard.origins (an HTTPS name) for that host."""
    parts = urlsplit(origin or '')
    if (origin or '').rstrip('/') in origins and parts.netloc == host:
        return True
    return parts.scheme == 'http' and parts.netloc == host and parts.path == '' and not parts.query


def check_post(headers, host, token, origins=()):
    """None when a POST may write, else (status, why). Same origin only: the Origin header must be this dashboard's, a
    browser's Sec-Fetch-Site must say same-origin, the body is JSON and the page's token is sent back (with sign-in on, the
    session's CSRF token)."""
    if not same_origin(headers.get('Origin'), host, origins):
        return 403, 'only the dashboard page itself may save a reading (the Origin header is not this dashboard)'
    if headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin':
        return 403, 'only the dashboard page itself may save a reading (the request is cross-site)'
    if not (headers.get('Content-Type') or '').startswith(JSON_TYPE):
        return 415, 'send the reading as application/json'
    if not hmac.compare_digest(headers.get('X-Tutti-Token') or '', token):
        return 403, 'the dashboard restarted since this page loaded: reload the page, then save again'
    return None


def _number(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def parse_resets(resets, now):
    """None, or the posted reset time when it is a time from a day ago to two months ahead; else a ValueError."""
    if resets is None:
        return None
    try:
        resets = pacing.parse_time(resets)
    except (TypeError, ValueError) as e:
        raise ValueError('resets must be a date and time such as 2026-12-01T00:00Z') from e
    if not now - RESET_PAST <= resets <= now + RESET_AHEAD:
        raise ValueError('resets must be the next reset: from a day ago to two months ahead')
    return resets


def parse_reading(cfg, data, now):
    """(account, used, resets or None, note) from a posted reading, or a ValueError that says what to fix."""
    if not isinstance(data, dict):
        raise ValueError('send {"account": ..., "used": 0-100, "resets": ISO time (optional), "note": text (optional)}')
    account = data.get('account')
    if account not in cfg['accounts']:
        raise ValueError(f'no account "{account}" in the config: the accounts are {", ".join(cfg["accounts"]) or "(none)"}')
    used = _number(data.get('used'))
    if used is None or not 0 <= used <= 100:
        raise ValueError('used must be a percentage from 0 to 100')
    resets = parse_resets(data.get('resets') or None, now)
    note = data.get('note') or ''
    if not isinstance(note, str) or len(note) > NOTE_MAX:
        raise ValueError(f'note must be text of at most {NOTE_MAX} characters')
    if 'key' in data and not helper.key_ok(config.state_dir(cfg), data['key']):
        raise PermissionError('this reading helper is from another install or an old key: drag the button from /helper again')
    return account, float(used), resets, note


def save_reading(cfg, raw, now=None):
    """(status, answer) for a POST /api/reading body that passed check_post. Writes the same usage log as `tutti usage log`."""
    now = now or datetime.now(timezone.utc)
    try:
        data = json.loads(raw or b'null')
        account, used, resets, note = parse_reading(cfg, data, now)
    except PermissionError as e:
        return 403, {'error': str(e)}
    except ValueError as e:
        return 400, {'error': str(e)}
    source = 'helper' if isinstance(data, dict) and 'key' in data else 'dashboard'
    entry = pacing.append_log(state.usage_log_path(cfg), account, used, now, note or f'from the {source}', resets=resets, source=source)
    return 200, {'ok': True, 'reading': entry}


def save_main(cfg, raw):
    """(status, answer) for POST /api/main {"agent": <worker|auto>}: the owner's switch of the main agent (admin only).
    Same code path as `tutti main <agent|auto>`."""
    try:
        data = json.loads(raw or b'null')
        agent = data.get('agent') if isinstance(data, dict) else None
        conduct.choose(cfg, agent)
    except ValueError:
        return 400, {'error': 'send {"agent": "<worker|auto>"} as JSON'}
    except conduct.ConductError as e:
        return 400, {'error': str(e)}
    return 200, {'ok': True, 'agent': agent, 'current': conduct.current(cfg), 'auto': conduct.is_auto(cfg)}


def save_owner(collector, raw):
    """(status, answer) for POST /api/owner: the owner's mode ("I'm away until…", kept in the state folder: it is a state, not a
    setting) and schedule edits (days, window, hours: saved in the config file, the Settings tab's pacing.schedule)."""
    try:
        data = json.loads(raw or b'null')
    except ValueError:
        data = None
    cfg = collector.cfg
    if isinstance(data, dict) and 'date' in data:
        return owner.change_date(config.state_dir(cfg), data, cfg['pacing'].get('dates'))
    sched = {k: data[k] for k in ('days', 'window', 'hours') if isinstance(data, dict) and k in data}
    rest = {k: v for k, v in data.items() if k not in sched} if isinstance(data, dict) else data
    if not sched:
        return owner.change(cfg, config.state_dir(cfg), rest)
    trial = {**cfg['pacing'], 'schedule': {**cfg['pacing']['schedule'], **{k: v for k, v in sched.items() if v is not None}}}
    errs = owner.schedule_errors(trial)
    if errs:
        return 400, {'error': '; '.join(errs)}
    if rest:
        code, answer = owner.change(cfg, config.state_dir(cfg), rest)
        if code != 200:
            return code, answer
    return stored(collector, [(['pacing', 'schedule', k], settings.yamledit.DELETE if v is None else v) for k, v in sched.items()],
                  dict(data), lambda: owner.write(config.state_dir(cfg), **sched))


def save_autopilot(collector, raw):
    """(status, answer) for POST /api/autopilot {"enabled": true|false, "fill_room": true|false}: the dashboard's switches
    (either key, or both: "Let autopilot fill it" sends both)."""
    try:
        data = json.loads(raw or b'null')
    except ValueError:
        data = None
    if isinstance(data, dict) and isinstance(data.get('allow'), str):   # the block resolver's one-click fix (tutti/resolver.py)
        from . import resolver
        try:
            return 200, resolver.allow(collector.cfg, data['allow'])
        except ValueError as e:
            return 400, {'error': str(e)}
    keys = [k for k in ('enabled', 'fill_room') if isinstance(data, dict) and k in data]
    if not keys or not all(isinstance(data[k], bool) for k in keys):
        return 400, {'error': 'send {"enabled": true|false} and/or {"fill_room": true|false} as JSON'}
    def in_state():
        if 'enabled' in keys:
            autopilot.set_enabled(collector.cfg, data['enabled'])
        if 'fill_room' in keys:
            fill.set_fill(collector.cfg, data['fill_room'])
    # saved in the config file, the same value as the Settings tab's (a CLI switch kept in the state folder is taken back)
    return stored(collector, [(['autopilot', k], data[k]) for k in keys], {k: data[k] for k in keys}, in_state)


def stored(collector, changes, answer, in_state):
    """(status, answer) of a dashboard switch saved into the config file through the Settings tab's writer, then reloaded.
    A config the dashboard cannot write (JSON, read-only, none) keeps the switch in the state folder, as before."""
    reload = getattr(collector, 'reload', None) or (lambda: collector.cfg)
    try:
        if not settings.writable(collector.cfg):
            in_state()
            reload()
            return 200, {'ok': True, **answer}
        done = settings.store(collector.cfg, changes)
        reload()
    except settings.SettingsError as e:
        return e.status, {'error': str(e)}
    except config.ConfigError as e:
        return 500, {'error': f'saved, but the config no longer loads: {e}'}
    return 200, {'ok': True, **answer, 'backup': done['backup']}


def save_limit(collector, raw):
    """(status, answer) for POST /api/machine-limit {"machine": m, "window": "18-01" | "off", "pct": 60}: saved in the config."""
    from . import share
    try:
        data = json.loads(raw or b'null')
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get('machine'), str) or not isinstance(data.get('window'), str):
        return 400, {'error': 'send {"machine": "<name>", "window": "18-01" or "off", "pct": 60} as JSON'}
    pct = data.get('pct')
    if pct is not None and (isinstance(pct, bool) or not isinstance(pct, (int, float))):
        return 400, {'error': f'pct is {pct!r}: machines.{data["machine"]}.limit.pct is the share of the machine used in the '
                              'window, a number from 0 to 100 (0: not used at all); send it as a number, or leave it out for 60'}
    try:
        changes = share.limit_change(collector.cfg, data['machine'], data['window'], pct)
    except ValueError as e:
        return 400, {'error': str(e)}
    return stored(collector, changes, {'machine': data['machine'], 'window': data['window']}, lambda: None)


def save_control(collector, raw, stop_fn=handover.stop_now):
    """(status, answer) for POST /api/control {"action": "pause"|"resume"|"optin", "kind": "machine"|"device"|"worker"|"account",
    "name": ..., "on": bool (optin), "stop": bool (pause: hand running jobs over, then stop them), "note": str}."""
    try:
        data = json.loads(raw or b'null')
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get('action') not in ('pause', 'resume', 'optin') or data.get('kind') not in controls.SECTIONS:
        return 400, {'error': 'send {"action": "pause"|"resume"|"optin", "kind": "machine"|"device"|"worker"|"account", "name": ...}'}
    cfg, kind, name = collector.cfg, data['kind'], data.get('name')
    section = controls.SECTIONS[kind]
    if name not in ((cfg.get('raw_entries') or {}).get(section) or cfg.get(section) or {}):
        return 404, {'error': f'no {kind} "{name}" in the config: reload the page, the config may have changed'}
    if data['action'] == 'optin':
        return save_optin(collector, kind, name, data.get('on'))
    controls.set_paused(config.state_dir(cfg), kind, name, data['action'] == 'pause', note=str(data.get('note') or '')[:200])
    try:
        cfg = collector.reload()
    except config.ConfigError as e:
        return 500, {'error': f'saved, but the config no longer loads: {e}'}
    handed = stop_fn(cfg, kind, name) if data['action'] == 'pause' and data.get('stop') is True else []
    return 200, {'ok': True, 'handed': [{'log': log, 'to': to} for log, to in handed]}


def save_optin(collector, kind, name, on):
    """An opt-in switch: `enabled` of the entry in the config file (the Settings tab's key), or the state folder's switch
    for a config the dashboard cannot write."""
    if not isinstance(on, bool):
        return 400, {'error': 'send "on": true or false with an optin'}
    section = controls.SECTIONS[kind]
    return stored(collector, [([section, name, 'enabled'], on)], {'handed': []},
                  lambda: controls.set_enabled(config.state_dir(collector.cfg), kind, name, on))


def save_autocompact(collector, raw):
    """(status, answer) for POST /api/autocompact {"threshold_pct": 10-95, or null for the config's value}."""
    try:
        data = json.loads(raw or b'null')
    except ValueError:
        data = None
    pct = data.get('threshold_pct', 'missing') if isinstance(data, dict) else 'missing'
    if pct is not None and not autocompact.valid_pct(pct):
        return 400, {'error': f'send {{"threshold_pct": <a whole number from {autocompact.MIN_PCT} to {autocompact.MAX_PCT}>}}, '
                              'or {"threshold_pct": null} for the config\'s value'}
    code, answer = stored(collector, [(['autocompact', 'threshold_pct'], settings.yamledit.DELETE if pct is None else pct)], {},
                          lambda: controls.set_setting(config.state_dir(collector.cfg), 'autocompact_pct', pct))
    return (code, {**answer, 'threshold_pct': autocompact.threshold(collector.cfg)}) if code == 200 else (code, answer)


def save_dispatch(collector, raw):
    """(status, answer) for POST /api/dispatch {"enabled": true|false} (the Keep busy switch) or {"action": "now"} (a round now)."""
    try:
        data = json.loads(raw or b'null')
    except ValueError:
        data = None
    if isinstance(data, dict) and isinstance(data.get('enabled'), bool):
        keepbusy.set_enabled(collector.cfg, data['enabled'])
        return 200, {'ok': True, 'enabled': data['enabled']}
    if isinstance(data, dict) and data.get('action') == 'now':
        p = collector.dispatch_tick()
        return 200, {'ok': True, 'sent': len(p['assign']), 'blocked': p['blocked']}
    return 400, {'error': 'send {"enabled": true|false} to switch Keep busy, or {"action": "now"} for a dispatch round now'}


POSTS = ('/api/reading', '/api/refresh',
         '/api/main', '/api/autopilot', '/api/control', '/api/telemetry', '/api/self-improve',
         '/api/owner', '/api/autocompact', '/api/update', '/api/dispatch', '/api/connect', API_SETTINGS, API_RESTART, API_SETUP,
         API_PAIR, API_MOVE, API_TUTTI_MOVE, '/api/vpn',
         API_WORK_MOVE, API_QUEUE, API_REPORT, '/api/ai-assist', API_LIMIT)
BODY_LIMITS[chatrun.API] = chatrun.BODY_LIMIT


def save_connect(collector, body, home=None):
    """(status, answer) for POST /api/connect {"action": "status"|"connect"|"undo"|"test", "agent": <name>} (docs/CONNECT.md):
    the "Connect your agent" card. status lists every agent; test starts the agent's configured server and lists its tools."""
    try:
        data = json.loads(body or b'{}')
    except ValueError:
        data = None
    action, name = (data or {}).get('action'), (data or {}).get('agent')
    if action == 'status':
        return 200, {'agents': connect.status_all(home, cfg_path=collector.cfg['_path'])}
    if action not in ('connect', 'undo', 'test') or name not in connect.AGENTS:
        return 400, {'error': 'send {"action": "status"}, or {"action": "connect"|"undo"|"test", "agent": one of '
                              f'{", ".join(connect.AGENTS)}}}'}
    if action == 'test':
        ok, text = connect.test(name, home)
        return 200, {'agent': name, 'ok': ok, 'text': text}
    try:
        return 200, connect.apply(name, collector.cfg['_path'], action == 'connect', home)
    except connect.ConnectError as e:
        return 409, {'error': str(e)}



def post(collector, headers, path, port, token, read):
    """(status, answer) for a POST. `read(n)` reads n bytes of the body, only once the request passed every check."""
    host = headers.get('Host', '')
    origins = reach_origins(collector)
    if not allowed_host(host, port, origins):
        return 403, {'error': 'open the dashboard at http://127.0.0.1:<port>/ (other host names are refused)'}
    path = path.split('?', 1)[0]
    if path not in POSTS and path not in SELF_POSTS:
        return 404, {'error': 'POST a reading to /api/reading, {} to /api/refresh to read usage now, {"agent": ...} to /api/main, '
                          '{"enabled": ...} to /api/autopilot or /api/self-improve, {"action": ...} to /api/control, '
                          '{"mode": ...} to /api/owner, {"threshold_pct": ...} to /api/autocompact, '
                          '{"enabled"|"action": ...} to /api/dispatch, {"action": ...} to /api/connect or /api/vpn, '
                          '{"path": ...} to /api/settings, {} to /api/restart, '
                          '{"consent"|"error"|"use": ...} to /api/telemetry, {"what": ...} to /api/report, '
                          '{} to /api/update, {"action": "run"} to /api/setup, '
                          '{"action": ...} to /api/devices/pair or {"to": ...} to /api/devices/move'}
    refused = check_post(headers, host, token, origins) or (authorize(collector, headers) if path in ADMIN_PATHS else None)
    if refused:
        return refused[0], {'error': refused[1]}
    if path in SELF_POSTS:   # their own role check: an admin for anyone, a member only for themself (tutti/manage.py)
        try:
            size = int(headers.get('Content-Length') or 0)
        except ValueError:
            size = -1
        limit = BODY_LIMITS.get(path, MAX_BODY)
        if not 0 < size <= limit:
            return 413, {'error': f'That is too large to send (over {limit // 1024} KB): send less, a shorter part of a log.'}
        return SELF_POSTS[path](collector, headers, read(size))
    try:
        size = int(headers.get('Content-Length') or 0)
    except ValueError:
        size = -1
    limit = BODY_LIMITS.get(path, MAX_BODY)
    if not 0 < size <= limit:
        return 413, {'error': f'send a small JSON object (at most {limit} bytes)'}
    return dispatch(collector, path, read(size))


def start_update(collector, _body):
    if collector.update_round(force=True):
        return 202, {'ok': True, 'started': True}
    return 409, {'error': 'an update round is already running: wait for it, the Versions list shows when it is done'}


def refresh_now(collector, _body):
    try:
        found = collector.refresh_readings()
    except (OSError, ValueError) as e:
        return 500, {'error': f'reading usage failed ({e}): fix the usage log, then refresh again'}
    return 200, {'ok': True, 'read': sorted(found), 'problems': {n: r['problem'] for n, r in found.items() if r['problem']}}


def without_port(argv):
    """The command line without `--port N`: after a restart the saved dashboard.port applies."""
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
        elif a == '--port':
            skip = True
        elif not a.startswith('--port='):
            out.append(a)
    return out


def move_now(collector, body, popen=subprocess.Popen):
    """POST /api/move (admin, docs/MOVE.md): {"action": "plan", "to": m} answers the dry run's plan; {"action": "move", "to": m,
    "jobs": "wait"|"handover"} starts the move detached (this dashboard stops during it; the page reconnects to the new host
    through the client); {"action": "rollback"} brings Tutti back here."""
    try:
        data = json.loads(body or b'{}')
    except ValueError:
        data = None
    data = data if isinstance(data, dict) else {}
    cfg, to, action = collector.cfg, data.get('to'), data.get('action')
    targets = move.view(cfg)['targets']
    if action in ('plan', 'move') and to not in targets:
        return 400, {'error': f'"to" must be one of {", ".join(targets) or "(no other ssh machine in the config)"}'}
    if action == 'plan':
        plan = move.make_plan(cfg, to, move.Move(cfg, to).facts())
        return 200, {'plan': move.describe(plan), 'blocked': bool(plan['blockers'])}
    if action not in ('move', 'rollback'):
        return 400, {'error': 'send {"action": "plan"|"move", "to": <machine>, "jobs": "wait"|"handover"} or {"action": "rollback"}'}
    argv = [sys.executable, os.path.join(config.ROOT, 'bin', 'tutti'), '--config', cfg['_path'], 'move']
    jobs = 'handover' if data.get('jobs') == 'handover' else 'wait'
    argv += ['--rollback'] if action == 'rollback' else ['--to', to, '--jobs', jobs]
    with open(os.path.join(move.move_dir(cfg), 'move.log'), 'a', encoding='utf8') as f:
        popen(argv, stdout=f, stderr=f, stdin=subprocess.DEVNULL, start_new_session=True)
    return 202, {'ok': True, 'started': action}


def restart_now(collector, _body, execv=os.execv, timer=threading.Timer):
    """POST /api/restart: the dashboard starts again with the same command, so a setting that needs a restart applies. The
    page waits for /api/health and reloads."""
    argv = without_port(getattr(collector, 'argv', None) or [sys.executable, *sys.argv])
    engine = chatrun.engine_of(collector)
    try:
        chatrun.guard_chat_restart(engine, lambda: None)
    except (chatrun.chat.ChatError, OSError) as e:
        return 409, {'error': str(e)}

    def restart_if_idle():
        try:
            chatrun.guard_chat_restart(engine, lambda: execv(argv[0], argv))
        except (chatrun.chat.ChatError, OSError) as e:
            sys.stderr.write(f'tutti: dashboard restart deferred ({e}); retry when Chat is idle\n')

    timer(RESTART_DELAY, restart_if_idle).start()
    return 200, {'ok': True, 'restarting': True}


def run_setup(collector, body, popen=subprocess.Popen):
    """(status, answer) for POST /api/setup {"action": "run"}: `tutti setup --yes` in the background (it fills only what is
    missing, asks nothing and opens no sign-in); the Set up card shows its new report when it is done."""
    try:
        data = json.loads(body or b'null')
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get('action') != 'run':
        return 400, {'error': 'send {"action": "run"} to run setup again'}
    path = ['--config', collector.cfg['_path']] if collector.cfg.get('_path') else []
    # this same Tutti: a checkout's or release's bin/tutti, else the installed package (uv, pipx: no bin/ beside it)
    me = [remote.BIN] if os.path.isfile(remote.BIN) else ['-c', 'import sys; from tutti.cli import entry; sys.exit(entry())']
    argv = [sys.executable, *me, *path, 'setup', '--yes', '--from-dashboard']
    log = os.path.join(config.state_dir(collector.cfg), 'setup.log')
    try:
        with open(log, 'ab') as out:
            popen(argv, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        return 500, {'error': f'setup could not start ({e}): run `tutti setup` in a terminal; its log would be {log}'}
    return 202, {'ok': True, 'log': log}


def save_work_move(collector, body):
    """POST /api/work/move {"job": <id>, "to": <target>|"auto", "bump": bool} or {"evacuate": <target>} (admin only)."""
    from . import jobmove
    try:
        data = json.loads(body or b'null')
    except ValueError:
        data = None
    if not isinstance(data, dict) or not (isinstance(data.get('job'), str) or isinstance(data.get('evacuate'), str)):
        return 400, {'error': 'send {"job": "<id>", "to": "<device or machine>|auto", "bump": false} or {"evacuate": "<machine>"}'}
    try:
        if data.get('evacuate'):
            done = jobmove.evacuate(collector.cfg, data['evacuate'], kill=handover.end_tree, stop=keepbusy.stop_pid)
        else:
            done = [jobmove.move(collector.cfg, data['job'], str(data.get('to') or 'auto'), bool(data.get('bump')),
                                 kill=handover.end_tree, stop=keepbusy.stop_pid)]
    except jobmove.MoveError as e:
        return 409, {'error': str(e)}
    return 200, {'ok': True, 'done': done}


def _sub_of(collector, headers):
    """The signed-in user's id, or None with sign-in off (the dashboard's owner)."""
    return (getattr(collector, 'who', lambda _h: None)(headers) or {}).get('sub')


def _layout_user(collector, headers):
    """Stable key for dashboard-layout.json: Google sub when signed in, else 'local' (sign-in off on this computer)."""
    who = getattr(collector, 'who', lambda _h: None)(headers)
    if who and who.get('sub'):
        return who['sub']
    return 'local'


def layout_get(collector, headers):
    from . import layout_cards
    key = _layout_user(collector, headers)
    return 200, {'user': key, 'layout': layout_cards.for_user(config.state_dir(collector.cfg), key)}


def layout_post(collector, headers, body):
    from . import layout_cards
    try:
        data = json.loads(body or b'{}')
    except ValueError:
        return 400, {'error': 'send JSON {"order": [...], "sizes": {...}} or {"reset": true}'}
    key = _layout_user(collector, headers)
    folder = config.state_dir(collector.cfg)
    if isinstance(data, dict) and data.get('reset'):
        layout = layout_cards.save_user(folder, key, layout_cards.reset_layout())
        return 200, {'ok': True, 'layout': layout}
    if not isinstance(data, dict):
        return 400, {'error': 'send JSON {"order": [...], "sizes": {...}} or {"reset": true}'}
    layout = layout_cards.save_user(folder, key, data)
    return 200, {'ok': True, 'layout': layout}


def _self_posts():
    from . import mainmachine, manage
    return {mainmachine.API: lambda c, h, b: mainmachine.post(c, h, b), manage.API: lambda c, h, b: manage.act_post(c, h, b),
            chatrun.API: chatrun.handle,   # the Chat: every user's own conversations, each action with its own role check
            welcome.API: lambda c, h, b: welcome.post(c, h, b),   # Welcome back: the viewer's own summary and switch
            '/api/browser': browsercmd.post,   # the work browser: any signed-in user, for the admin's sites
            needs.API: lambda c, h, b: needs.post(c, h, b),   # questions: the viewer's own answers and settings
            API_REPORT: lambda c, h, b: report.api(c, b, sub=_sub_of(c, h)),   # filed under the person's own GitHub
            API_LAYOUT: layout_post,   # each user's own card order and sizes on the Dashboard (t447)
            github.ROUTE: github.api}   # Connect GitHub: the person's own connection


SELF_POSTS = _self_posts()


HANDLERS = {
    API_SETUP: run_setup,
    API_QUEUE: lambda c, b: waitlist_post(c, b),
    API_PAIR: lambda c, b: devicesweb.pair_post(c, b),
    API_MOVE: lambda c, b: devicesweb.move_post(c, b),
    API_WORK_MOVE: save_work_move,
    '/api/main': lambda c, b: save_main(c.cfg, b),
    '/api/autopilot': save_autopilot,
    API_SETTINGS: settings.save,
    API_RESTART: restart_now,
    API_TUTTI_MOVE: move_now,
    '/api/owner': save_owner,
    '/api/control': save_control,
    '/api/autocompact': save_autocompact,
    '/api/dispatch': save_dispatch,
    '/api/connect': save_connect,
    '/api/vpn': lambda c, b: vpncmd.api(c.cfg, b),
    API_LIMIT: lambda c, b: save_limit(c, b),
    '/api/refresh': refresh_now,
    '/api/reading': lambda c, b: save_reading(c.cfg, b),
    '/api/telemetry': dashtelemetry.save,
    '/api/self-improve': dashtelemetry.save_self_improve,
    '/api/ai-assist': lambda c, b: aiassist.save(c, b),
    '/api/update': start_update,
}


def waitlist_post(collector, body):
    from . import waitlist
    return waitlist.post(collector, body)


def dispatch(collector, path, body):
    return HANDLERS[path](collector, body)


def safe_json(data):
    """JSON with &, < and > written as \\u escapes (the parsed values are unchanged), so no record read from a file (a goal,
    a job's title) can ever form markup; html.escape then finds nothing left to change and only states that."""
    text = json.dumps(data).replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')
    return html.escape(text, quote=False).encode()


STATE_FRESH = 1.0   # seconds one assembled /api/state serves every tab that asks (a phone and a laptop polling together)
GZIP_FROM = 1024    # bytes: a smaller answer goes as it is


class StateCache:
    """The last /api/state body with its ETag, shared for STATE_FRESH seconds. Counts what it served, for measurements.
    With `background` (the dashboard's own, t956) a stale answer is served at once while one thread assembles the next: the
    assembly reads every file and log of the household (seconds on real data), so no request waits for it. Only the first
    answer, and the first after an admin's change (`invalidate`), is assembled while the request waits."""

    def __init__(self, clock=time.monotonic, background=False):
        self.clock, self.lock = clock, threading.Lock()
        self.at, self.body, self.etag, self.zipped = None, b'', '', None
        self.background, self.building, self.dirty, self.gen = background, False, False, 0
        self.stats = {'built': 0, 'served': 0, 'not_modified': 0, 'gzip': 0, 'stale': 0}

    @staticmethod
    def assemble(collector):
        snap = collector.snapshot()
        # the ETag leaves out generated_at, so an answer whose data did not change keeps its tag (a 304)
        stable = safe_json({k: v for k, v in snap.items() if k != 'generated_at'})
        return safe_json(snap), 'W/"' + hashlib.sha256(stable).hexdigest()[:20] + '"'

    def keep(self, body, etag):
        self.body, self.etag = body, etag
        self.zipped, self.at, self.dirty = None, self.clock(), False
        self.stats['built'] += 1

    def get(self, collector):
        with self.lock:
            stale = self.at is None or self.dirty or self.clock() - self.at >= STATE_FRESH
            if stale and self.background and self.at is not None and not self.dirty:
                self.stats['stale'] += 1
                if not self.building:
                    self.building = True
                    threading.Thread(target=self.rebuild, args=(collector, self.gen), name='tutti-state', daemon=True).start()
            elif stale:
                self.keep(*self.assemble(collector))
            return self.body, self.etag

    def rebuild(self, collector, gen):
        """The background assembly: outside the lock, so requests keep getting the last answer meanwhile; dropped when an
        admin's change came in between (that request assembled a newer one itself)."""
        try:
            body, etag = self.assemble(collector)
            with self.lock:
                if gen == self.gen:
                    self.keep(body, etag)
        except Exception as e:  # the last answer stays; the next request tries again
            telemetry.capture_exception(type(e), e, e.__traceback__, where='dashboard-state')
        finally:
            with self.lock:
                self.building = False

    def invalidate(self):
        """An admin's change: the next answer is assembled fresh, never one from before it."""
        with self.lock:
            self.dirty, self.gen = True, self.gen + 1

    def gzipped(self, etag):
        """The gzipped body of the answer `etag` names, or None when another request built a newer one in between."""
        with self.lock:
            if etag != self.etag:
                return None
            if self.zipped is None:
                self.zipped = gzip.compress(self.body, compresslevel=6, mtime=0)
            return self.zipped


def takes_gzip(accept):
    """True when Accept-Encoding takes gzip: named (or *) with a quality above zero (`gzip;q=0` refuses it)."""
    found = {}
    for part in (accept or '').lower().split(','):
        name, _, params = part.strip().partition(';')
        q = 1.0
        for p in params.split(';'):
            k, _, v = p.strip().partition('=')
            if k == 'q':
                try:
                    q = float(v)
                except ValueError:
                    q = 0.0
        found[name.strip()] = q
    return found.get('gzip', found.get('*', 0.0)) > 0


def state_cache(collector):
    """The collector's /api/state cache, made on first use (background assembly, t956)."""
    cache = collector.__dict__.get('state_cache')
    if cache is None:
        cache = collector.__dict__.setdefault('state_cache', StateCache(background=True))
    return cache


def changed(collector, code):
    """After a POST: one that succeeded makes the page's next /api/state show what it changed (t956)."""
    cache = collector.__dict__.get('state_cache')
    if code < 400 and cache is not None:
        cache.invalidate()


def state_response(collector, headers):
    """(status, body, extra headers) for GET /api/state: 304 when the page already has this answer (If-None-Match), the
    body gzipped when the browser takes it. The page then only parses and renders an answer that changed."""
    cache = state_cache(collector)
    body, etag = cache.get(collector)
    cache.stats['served'] += 1
    extra = {'ETag': etag, 'Vary': 'Accept-Encoding'}
    if etag in [t.strip() for t in (headers.get('If-None-Match') or '').split(',')]:
        cache.stats['not_modified'] += 1
        return 304, b'', extra
    zipped = cache.gzipped(etag) if len(body) >= GZIP_FROM and takes_gzip(headers.get('Accept-Encoding')) else None
    if zipped is not None:   # never a newer body under this answer's ETag
        cache.stats['gzip'] += 1
        return 200, zipped, {**extra, 'Content-Encoding': 'gzip'}
    return 200, body, extra


def route(collector, path, token=''):
    """(status, body, content type, cache control) for a GET of `path`."""
    if path == '/api/state':
        return 200, safe_json(collector.snapshot()), JSON_TYPE, 'no-store'
    if path == '/api/health':   # `started` changes when the process starts again (Settings' Restart waits for it)
        return 200, json.dumps({'ok': True, 'started': STARTED, 'host': socket.gethostname(), 'version': __version__}).encode(), \
            JSON_TYPE, 'no-store'
    if path == API_SETTINGS:
        return 200, safe_json(settings.view(collector.cfg, getattr(collector, 'env', None))), JSON_TYPE, 'no-store'
    if path == API_VPN_STATUS:   # read-only, for every viewer: the card's state on page load (a POST was an admin's: 403)
        return (*[200, safe_json(vpncmd.api(collector.cfg, {'action': 'status'})[1])], JSON_TYPE, 'no-store')
    if path in ('/helper', '/helper.html'):
        port = getattr(collector, 'port', None) or collector.cfg['dashboard']['port']
        return 200, helper.page(collector.cfg, config.state_dir(collector.cfg), port), 'text/html; charset=utf-8', 'no-store'
    full = static_path(path)
    if not full:
        return 404, NOT_FOUND, JSON_TYPE, 'no-store'
    with open(full, 'rb') as f:
        body = f.read()
    if full.endswith(INDEX):
        body = body.replace(TOKEN_SLOT, token.encode()).replace(HTTPS_SLOT, html.escape(https_origin(collector.cfg)).encode())
    if full.endswith((INDEX, 'sw.js')):
        # a new release changes sw.js byte for byte, so the browser installs the new worker; the page compares its version
        # with /api/state's and reloads itself once (web/update.js)
        body = body.replace(VERSION_SLOT, __version__.encode())
    # no-cache: revalidated every time, so a new version reaches the service worker and the page at once.
    return 200, body, TYPES.get(os.path.splitext(full)[1]) or mimetypes.guess_type(full)[0] or 'application/octet-stream', 'no-cache'


def https_origin(cfg):
    """The first https origin the dashboard is reached at (dashboard.origins or the Tailscale name), else ''. A phone on the
    plain http LAN address cannot install the app (browsers allow it only on https or localhost): the page links here."""
    return next((o for o in authweb.origins(cfg) if urlsplit(o).scheme == 'https' and urlsplit(o).hostname), '')


def reported(where, fn, *args):
    """fn(*args), an exception reported to telemetry (sent only with consent) before the server's own error handling."""
    try:
        return fn(*args)
    except Exception as e:
        telemetry.capture_exception(type(e), e, e.__traceback__, where=where)
        raise


def get(collector, path, token, headers):
    """(status, body, content type, cache control, extra headers) for a GET. /api/state is no-cache: the browser keeps it and
    asks with If-None-Match, and an unchanged answer is a 304."""
    if path == '/api/state':
        code, body, extra = state_response(collector, headers)
        return code, body, JSON_TYPE, 'no-cache', extra
    if path == needs.API:   # the viewer's own questions (an admin: everyone's) and notify settings
        code, answer = needs.get(collector, headers)
        return code, safe_json(answer), JSON_TYPE, 'no-store', None
    if path == welcome.API:   # the viewer's own summary: per user, never in the shared /api/state
        code, answer = welcome.get(collector, headers)
        return code, safe_json(answer), JSON_TYPE, 'no-store', None
    if path == API_LAYOUT:   # each user's Dashboard card order and sizes (t447)
        code, answer = layout_get(collector, headers)
        return code, safe_json(answer), JSON_TYPE, 'no-store', None
    shown = viewer_json(collector, path)
    if shown:
        return shown
    refused = authorize(collector, headers) if path in ADMIN_PATHS or path.startswith(joblog.API) or path == discovered.API else None
    if refused:
        return refused[0], json.dumps({'error': refused[1]}).encode(), JSON_TYPE, 'no-store', None
    answered = admin_json(collector, path)
    if answered:
        return answered
    return (*route(collector, path, token), None)


def self_test(collector):
    """The live self-test (t241): every route the pages on disk GET, asked of this running dashboard with its real data."""
    checks = selftest.run(collector, WEB, lambda c, p: get(c, p, '', {})[0])
    return selftest.record(collector.cfg, checks, __version__)


def viewer_json(collector, path):
    """The JSON GETs every signed-in viewer may read (no secret in any), or None for any other path."""
    if path == hostapi.API_HOSTS:   # t406: every host with its live state (the new name for the machines list)
        code, answer = 200, hostapi.hosts(collector.snapshot())
    elif path == API_OPENAPI:   # this API as OpenAPI 3.1 (Swagger), made from docs/API.md
        from . import openapi
        port = getattr(collector, 'port', None) or collector.cfg['dashboard']['port']   # names the session cookie
        code, answer = 200, openapi.from_doc(os.path.join(config.ROOT, 'docs', 'API.md'), port=port)
    elif path == homeassistant.API:   # the Machines tab's Home Assistant card (t268)
        code, answer = 200, homeassistant.status(collector.cfg)
    elif path == rolematrix.API:   # the Machines tab's role matrix (t234)
        code, answer = rolematrix.get(collector.cfg)
    elif path == tasklist.API:   # the Tasks tab (t307), like the Queued list
        code, answer = tasklist.get(collector.cfg)
    elif path == taskdetail.BOARD_API:   # the Queued card's Board (t243)
        code, answer = taskdetail.get_board(collector.cfg)
    elif path.startswith(taskdetail.API):   # a task's expanded row (t237)
        code, answer = taskdetail.get(collector.cfg, path)
    else:
        return None
    return code, safe_json(answer), JSON_TYPE, 'no-store', None


def admin_json(collector, path):
    """The admin-only JSON GETs past the sign-in check, or None for any other path."""
    if path == discovered.API:   # the Discovered tab (t220): it maps the network
        code, answer = discovered.get(collector.cfg, time.time())
    elif path.startswith(joblog.API):   # Chat's Terminal panel (t304): one listed job's log tail
        code, answer = joblog.tail(collector.snapshot(), joblog.job_id(path))
    else:
        return None
    return code, safe_json(answer), JSON_TYPE, 'no-store', None


def response_headers(code, body, ctype, cache, extra=None):
    """[(name, value)] of every answer. A 304 states no Content-Length: it would have to be the full answer's."""
    extra = extra or {}
    out = [(k, x) for k, v in extra.items() for x in (v if isinstance(v, list) else [v])] + [('Content-Type', ctype)]
    out += [] if code == 304 else [('Content-Length', str(len(body)))]
    # the sign-in page sets its own CSP (Google's script and frame) and referrer policy
    return out + [('Cache-Control', cache), ('X-Content-Type-Options', 'nosniff')] + \
        [(k, v) for k, v in (('Referrer-Policy', 'no-referrer'), ('Content-Security-Policy', CSP)) if k not in extra]


def signed_post(rt, collector, headers, path, port, read):
    """(status, answer, extra headers) of a POST with sign-in on: the gate (authweb.post), then the dashboard's own POST with
    the session's CSRF token in place of the per-start token."""
    host = headers.get('Host', '')
    if not allowed_host(host, port, reach_origins(collector)):
        return 403, {'error': 'open the dashboard at one of its addresses (other host names are refused)'}, None
    path = path.split('?', 1)[0]
    if path not in POSTS and path not in authweb.AUTH_POSTS and path not in SELF_POSTS:
        return 404, {'error': 'this path is not part of the dashboard'}, None
    return authweb.post(rt, headers, path, host, read, lambda csrf, rd: post(collector, headers, path, port, csrf, rd))


def any_post(rt, collector, headers, path, port, token, read):
    """(status, answer, extra headers): the per-start token without sign-in, the session's gate with it."""
    if rt is None:
        return (*post(collector, headers, path, port, token, read), None)
    return signed_post(rt, collector, headers, path, port, read)


class Server(httpguard.CappedServer):
    """Drops a connection from a public address before reading it: the dashboard serves this computer, the LAN and a VPN.
    Without sign-in it serves only this login: a loopback connection from another user's process on a shared computer is
    dropped too (httpguard.loopback_owner_ok). At most MAX_CONNECTIONS requests at once."""
    max_connections, max_per_client = MAX_CONNECTIONS, 64   # tailscale serve brings every tailnet user from 127.0.0.1

    def verify_request(self, request, client_address):
        if not private_client(client_address[0]):
            return False
        if getattr(self, 'auth', None) is None and client_address[0] in ('127.0.0.1', '::1', '::ffff:127.0.0.1'):
            return httpguard.loopback_owner_ok(client_address, self.server_address)
        return True


class AuthRequired(Exception):
    """The dashboard would be reachable by others without sign-in."""


def write_stream(handler, code, answer, extra):
    """A chat answer as it is written: one JSON line per event, flushed at once; the connection closes at the end (HTTP/1.0).
    A page that goes away stops the writing, never the answer (it is kept and can be followed again)."""
    handler.send_response(code)
    for k, v in response_headers(code, b'', 'application/x-ndjson', 'no-store', extra):
        if k != 'Content-Length':
            handler.send_header(k, v)
    handler.send_header('X-Accel-Buffering', 'no')
    handler.end_headers()
    try:
        for line in answer.lines():
            handler.wfile.write(line)
            handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError):
        return


def answer_post(handler, code, answer, extra):
    """A POST's answer: JSON, or a chat answer streamed as it is written."""
    if isinstance(answer, chatrun.Stream):
        return write_stream(handler, code, answer, extra)
    return handler.send(code, json.dumps(answer).encode(), JSON_TYPE, extra=extra)


def make_handler(collector, token):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'tutti'
        sys_version = ''
        timeout = SOCKET_TIMEOUT   # a client that sends its request slowly (or never) loses the connection

        def log_message(self, fmt, *args):  # quiet: the dashboard polls every few seconds
            return

        def send(self, code, body, ctype, cache='no-store', extra=None):
            self.send_response(code)
            for k, v in response_headers(code, body, ctype, cache, extra):
                self.send_header(k, v)
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def fail(self, code, text):
            self.send(code, json.dumps({'error': text}).encode(), JSON_TYPE)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not allowed_host(self.headers.get('Host', ''), self.server.server_address[1], reach_origins(collector)):
                return self.fail(403, 'open the dashboard at http://127.0.0.1:<port>/ (other host names are refused)')
            path = self.path.split('?', 1)[0]
            self.send(*reported('dashboard-get', authweb.get, getattr(self.server, 'auth', None), path, self.headers,
                                lambda tok: get(collector, path, tok, self.headers), token))

        def do_POST(self):
            path, named_host = hostapi.route(self.path.split('?', 1)[0])   # t406: a /api/host... route reaches its old handler
            read = (lambda n: hostapi.body(self.rfile.read(n))) if named_host else self.rfile.read
            code, answer, extra = reported('dashboard-post', any_post, getattr(self.server, 'auth', None), collector, self.headers,
                                           path, self.server.server_address[1], token, read)
            gone = hostapi.deprecation(self.path.split('?', 1)[0])
            changed(collector, code)
            answer_post(self, code, answer, {**(extra or {}), **gone} if gone else extra)

    return Handler


def server(cfg, port, collector=None):
    """The HTTP server on 127.0.0.1:<port> (0 picks a free port). Not started: call serve_forever()."""
    collector = collector or Collector(cfg)
    from . import auth
    if exposed(cfg):
        problems = auth.network_errors(cfg)
        if problems:
            raise AuthRequired('; '.join(problems))
    if 'organization' in cfg and not auth.enabled(cfg):
        raise AuthRequired('organization requires staff sign-in: run tutti auth setup before starting the dashboard')
    if exposed(cfg) and not auth.enabled(cfg):
        raise AuthRequired('dashboard.bind or dashboard.origins lets others reach the dashboard, and sign-in is off: run '
                           '`tutti auth setup` first, or remove dashboard.bind and dashboard.origins to keep it on this computer')
    token = secrets.token_urlsafe(24)   # a new one per start: the page loaded from this server sends it back with a POST
    httpd = Server((bind_of(cfg), port), make_handler(collector, token))
    httpd.token = token
    github.use(cfg)   # Connect GitHub: the connections Tutti's GitHub calls use (docs/GITHUB.md)
    httpd.auth = authweb.Runtime(cfg, httpd.server_address[1]) if auth.enabled(cfg) else None
    collector.signed = httpd.auth is not None
    collector.who = lambda headers: authweb.who(httpd.auth, headers)   # the household's handlers ask who is asking
    httpd.daemon_threads = True
    httpd.collector = collector
    collector.httpd = httpd   # the chat asks the sign-in who owns this host
    collector.port = httpd.server_address[1]   # the reading helper's bookmarklets open this exact address
    return httpd

"""Read-only summary of delegated worker runs for the dashboard's Workers strip.

Counts, per worker kind, how many runs are running, queued, and finished in the last hour with their exit codes (`rc`),
from the existing run state (`jobs` and `queue`). Claude Code subagents are not part of Tutti's run state and are not
included. Pure: no I/O."""
import time
from datetime import datetime

WINDOW_SECONDS = 3600
RUNNING_STATUSES = frozenset({'running', 'stalled', 'starting'})
FINISHED_STATUSES = frozenset({'done', 'failed', 'ended'})
NOTE = 'Delegated runs from run state (Claude subagents not included).'


def _resolve_worker(cfg, name):
    """Map an account or worker name to its worker kind, or '' when unknown."""
    if not name:
        return ''
    workers = cfg.get('workers') or {}
    if name in workers:
        return name
    acc = (cfg.get('accounts') or {}).get(name)
    if isinstance(acc, dict) and acc.get('worker'):
        return str(acc['worker'])
    return name


def _job_worker(cfg, job):
    """Worker kind of a delegated run job (`kind == 'run'`), from its `.cmd` title (`run <worker>: ...`) or fields."""
    title = str(job.get('title') or '')
    if title.startswith('run ') and ':' in title:
        raw = title[4:].split(':', 1)[0].strip()
        return _resolve_worker(cfg, raw)
    facts = job.get('facts') or {}
    raw = str(job.get('worker') or facts.get('worker') or '').strip()
    return _resolve_worker(cfg, raw)


def _iso_ts(value):
    """Epoch seconds for an ISO-8601 timestamp string, or None when missing or malformed."""
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def _in_window(job, now, window):
    """Whether a finished job ended (or was last updated) within `window` seconds of `now`."""
    ts = _iso_ts(job.get('ended')) or _iso_ts(job.get('updated'))
    return ts is not None and 0 <= now - ts <= window


def _empty_row(name):
    return {'worker': name, 'running': 0, 'queued': 0, 'finished': 0, 'rcs': []}


def _record_job(row, job, now, window):
    """Add one delegated run job to its worker row."""
    status = job.get('status')
    if status in RUNNING_STATUSES:
        row['running'] += 1
        return
    if status in FINISHED_STATUSES and _in_window(job, now, window):
        row['finished'] += 1
        row['rcs'].append(job.get('rc'))


def _count_runs(cfg, rows, jobs, now, window):
    """Tally running and recently finished delegated runs into `rows`."""
    for job in jobs or []:
        if job.get('kind') != 'run':
            continue
        worker = _job_worker(cfg, job) or 'unknown'
        _record_job(rows.setdefault(worker, _empty_row(worker)), job, now, window)


def _queue_worker(cfg, to):
    """Worker kind for a queued task's `to` target, or '' when it does not name a worker or account."""
    if not to:
        return ''
    if to in (cfg.get('workers') or {}):
        return to
    acc = (cfg.get('accounts') or {}).get(to)
    if isinstance(acc, dict):
        return str(acc.get('worker') or to)
    return ''


def _count_queued(cfg, rows, queue):
    """Tally queued backlog tasks per target worker kind into `rows`."""
    for group in (queue or {}).get('groups') or []:
        for item in group.get('items') or []:
            if item.get('kind') != 'task':
                continue
            worker = _queue_worker(cfg, str(item.get('to') or '').strip())
            if worker:
                rows.setdefault(worker, _empty_row(worker))['queued'] += 1


def view(cfg, jobs, queue=None, now=None, window=WINDOW_SECONDS):
    """Read-only per-worker-kind run summary for the dashboard's Workers strip."""
    now = time.time() if now is None else float(now)
    rows = {name: _empty_row(name) for name in (cfg.get('workers') or {})}
    _count_runs(cfg, rows, jobs, now, window)
    _count_queued(cfg, rows, queue)
    items = sorted(rows.values(), key=lambda r: (-(r['running'] + r['queued'] + r['finished']), r['worker']))
    return {'window_minutes': round(window / 60), 'note': NOTE, 'items': items}

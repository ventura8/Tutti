"""Everything a backlog task has, for its expanded row on the dashboard (t237, docs/DASHBOARD.md, *Queued*).

Pure: a task dict in, short labelled facts out. Bounded (the last notes and attempts, each cut), credentials replaced
(scrub.secrets_only): every signed-in viewer sees the Queued list."""
import re
from datetime import datetime, timezone

from . import scrub

NOTES, ATTEMPTS, CUT = 8, 10, 400
TAIL_LINES, TAIL_LINE = 12, 200   # an attempt's log tail: its last lines, each cut
ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07')   # CSI (any parameter, intermediate, final byte), OSC


def _when(ts):
    try:
        from . import tz
        return tz.show(datetime.fromtimestamp(float(ts), timezone.utc))   # local, with its offset (never bare UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def _text(value, cut=CUT):
    return scrub.secrets_only(str(value))[:cut]


def _join(value):
    return ', '.join(str(v) for v in value) if isinstance(value, (list, tuple)) else str(value or '')


def facts(t):
    """[[label, value]] of the task's fields that are set, in reading order."""
    rows = [('Id', t.get('id')), ('Repository', t.get('repo')), ('Project', t.get('project')), ('Priority', t.get('priority')),
            ('Size', t.get('size')), ('Source', t.get('source')), ('Status', t.get('status')), ('Added', _when(t.get('added'))),
            ('Scope', _join(t.get('scope') or t.get('local_scope'))), ('Check', t.get('check')),
            ('Claimed by', t.get('claimed_by')), ('Last worker', t.get('worker')), ('Last step', t.get('step')),
            ('Model', t.get('model')), ('Last run', t.get('run')), ('Started', _when(t.get('started'))),
            ('Not before', _when(t.get('not_before'))), ('Branch', t.get('branch')), ('Parked', t.get('parked'))]
    return [[k, _text(v)] for k, v in rows if v not in (None, '', [], 0) or k == 'Priority' and v == 0]


def _took(a):
    """How long an attempt ran, from its start to its end ('' when either is missing)."""
    try:
        seconds = float(a['at']) - float(a['started'])
    except (KeyError, TypeError, ValueError):
        return ''
    if seconds < 0:
        return ''
    return f'{round(seconds)} s' if seconds < 120 else f'{round(seconds / 60)} min' if seconds < 7200 else f'{seconds / 3600:.1f} h'


def _clean(raw):
    """The last lines of a log, colour codes removed and credentials replaced over the whole text first (a key block spans
    lines), blank lines dropped, each line cut."""
    text = scrub.secrets_only(ANSI.sub('', str(raw or '')))
    lines = [line.rstrip() for line in text.splitlines() if line.strip()][-TAIL_LINES:]
    return '\n'.join(line[:TAIL_LINE] for line in lines)


def _tail(a):
    """The attempt's log tail; its reason when the kept tail is empty once cleaned."""
    return _clean(a.get('tail')) or _clean(a.get('why'))


def attempts(t):
    """The last attempts, newest first: when, where, who, how long, ok, why, its run and its log tail."""
    out = []
    for a in list(t.get('attempts') or [])[-ATTEMPTS:][::-1]:
        if isinstance(a, dict):
            who = ' / '.join(str(v) for v in (a.get('worker'), a.get('model')) if v)
            out.append({'at': _when(a.get('at')), 'step': _text(a.get('step') or a.get('worker') or '', 60), 'ok': bool(a.get('ok')),
                        'why': _text(a.get('why') or '', CUT), 'run': _text(a.get('run') or '', 60), 'who': _text(who, 80),
                        'took': _took(a), 'kind': _text(a.get('class') or '', 30), 'tail': _tail(a)})
    return out


def detail(t):
    """{facts, criteria, notes, attempts, attempts_total, pr}: what the expanded row shows."""
    pr = t.get('pr')
    return {'facts': facts(t), 'criteria': [_text(c, 300) for c in (t.get('criteria') or [])][:12],
            'notes': [_text(n) for n in (t.get('notes') or [])[-NOTES:]], 'notes_total': len(t.get('notes') or []),
            'attempts': attempts(t), 'attempts_total': len(t.get('attempts') or []),
            'pr': pr if isinstance(pr, str) and pr.startswith('https://') and scrub.secrets_only(pr) == pr and '@' not in pr.split('/')[2]
            else None}


API = '/api/task/'


def get(cfg, path):
    """(status, answer) for GET /api/task/<id>: one backlog task's detail, read when its row is opened (not in every state
    poll: hundreds of queued tasks would make each poll megabytes)."""
    from urllib.parse import unquote

    from . import backlog
    tid = unquote(path[len(API):])
    tasks = backlog.load(cfg)['tasks']
    task = next((t for t in tasks if t.get('id') == tid), None)
    if not task:
        return 404, {'error': f'task-detail: no task "{tid}" in the backlog: it was removed; refresh the dashboard'}
    from . import taskdeps
    return 200, {'id': tid, **detail(task), 'links': taskdeps.describe(task, tasks), 'runners': runners(cfg, task),
                 'effort': effort(cfg, task, tasks)}


def _span(seconds):
    seconds = max(0, round(seconds))
    return f'{seconds} s' if seconds < 120 else f'{round(seconds / 60)} min' if seconds < 7200 else f'{seconds / 3600:.1f} h'


def _eta_text(task, tasks, now):
    """Time left (a running task) or how long one attempt usually takes (a queued one), from comparable passing attempts
    (tutti/tasketa.py); why there is no estimate otherwise."""
    from . import tasketa
    if task.get('status') not in ('running', 'queued'):
        return ''
    step = task.get('step') if task.get('status') == 'running' else task.get('prefer') or task.get('step') or ''
    clean = [{**t, 'attempts': [a for a in t.get('attempts') or [] if isinstance(a, dict)]} for t in tasks if isinstance(t, dict)]
    e = tasketa.estimate(task, step, tasketa.profiles(clean), now)
    n = e.get('samples', 0)
    if e['state'] == 'running':
        return f'about {_span(e["remaining_seconds"])} left on {step} (from {n} similar attempts)'
    if e['state'] == 'overdue':
        return f'running longer than the usual {_span(e["duration_seconds"])} on {step} (from {n} similar attempts)'
    if e['state'] == 'duration':
        return f'an attempt on {step} usually takes {_span(e["duration_seconds"])} (from {n} similar attempts)'
    return f'no estimate yet: {e.get("reason", "nothing to compare")} ({n} of {tasketa.MIN_SAMPLES} needed)'


def _credits(cfg, runs):
    """(credits spent, tokens used, runs that reported either) over the task's runs, read from the worker run log."""
    import json
    import os

    from . import config, delegate
    total, tokens, counted = 0.0, 0, 0
    try:
        with open(os.path.join(config.state_dir(cfg), delegate.RUN_LOG), encoding='utf8') as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get('id') not in runs:
                    continue
                c, t = e.get('credits'), e.get('tokens')
                c = c if isinstance(c, (int, float)) and not isinstance(c, bool) else None
                t = t if isinstance(t, int) and not isinstance(t, bool) else None
                if c is not None or t is not None:
                    total, tokens, counted = total + (c or 0), tokens + (t or 0), counted + 1
    except (OSError, KeyError, TypeError):   # no state folder in this config, or no log yet: nothing reported
        pass
    return total, tokens, counted


def effort(cfg, task, tasks, now=None):
    """{lines}: the time the task's attempts took, its time left or usual attempt length, and the credits its runs reported
    (t237). Tokens and credits come from runs.jsonl (t966); a run that reported none is left out and said so."""
    import time
    tries = [a for a in task.get('attempts') or [] if isinstance(a, dict)]
    spans = [float(a['at']) - float(a['started']) for a in tries
             if isinstance(a.get('at'), (int, float)) and isinstance(a.get('started'), (int, float)) and a['at'] >= a['started']]
    lines = [f'{_span(sum(spans))} over {len(spans)} timed attempt{"s" if len(spans) != 1 else ""}' if spans
             else 'no timed attempt yet']
    eta = _eta_text(task, tasks, time.time() if now is None else now)
    if eta:
        lines.append(eta)
    runs = {str(a.get('run')) for a in tries if a.get('run')}
    credits, tokens, counted = _credits(cfg, runs) if runs else (0.0, 0, 0)
    spent = ', '.join(x for x in (f'{tokens:,} tokens' if tokens else '', f'{credits:g} credits' if credits else '') if x)
    lines.append(f'{spent} over {counted} of {len(runs)} runs (the others did not report any)' if counted
                 else 'tokens and cost: its workers did not report any for its runs')
    return {'lines': lines}


def runners(cfg, task):
    """Who runs the task (t245): the autopilot's own order for it now (first, then the ranked backups it falls to on a
    failure), the steps it will not use again and why. [] order for a task no step may take now."""
    from . import autopilot
    t = {**task, 'attempts': [a for a in task.get('attempts') or [] if isinstance(a, dict)]}
    try:
        order = autopilot.candidates(cfg, t)
        worn = sorted(autopilot.worn_out(t['attempts']))
    except (KeyError, ValueError, TypeError, AttributeError) as e:   # a task the ladder cannot read: say so, not a 500
        return {'order': [], 'skipped': [], 'why': f'its order cannot be worked out ({type(e).__name__}: {_text(e, 120)})'}
    last = t['attempts'][-1] if t['attempts'] else None
    pin = str(t.get('pin') or '')
    if pin.startswith('worker:'):
        why, worn = f'pinned to {pin[7:]}: only its accounts', []   # the ladder does not apply: nothing skipped to show
    elif not last:
        why = 'a fresh task: the accounts behind their pace first, then the local models that fit it (file scope)'
    elif last.get('ok'):
        why = f'its last attempt on {last.get("step")} passed: the same step again for the next part'
    else:
        reason = ' '.join(str(last.get('why') or 'no reason given').split())
        why = f'its last attempt on {last.get("step")} failed ({_text(reason, 120)}): one step up the ladder'
    if t.get('prefer') and order and order[0] == t['prefer']:
        why += f'; {t["prefer"]} first, as picked with Move to'
    return {'order': order[:8], 'skipped': worn, 'why': why}


BOARD_API = '/api/board'


def get_board(cfg):
    """(status, answer) for GET /api/board: the queued tasks' Blocked, Ready and Grouped lanes with their links (t243)."""
    from . import backlog, taskdeps
    return 200, taskdeps.board(backlog.load(cfg)['tasks'])

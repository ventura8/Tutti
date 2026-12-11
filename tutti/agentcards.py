"""Agent inventory shared by the dashboard and its terminal view."""

from collections import Counter, defaultdict
from math import isfinite

from . import config, fleet, jobprogress, settings

FIELDS = {'roles': 'Roles', 'capabilities': 'Capabilities', 'limits': 'Limits', 'live_state': 'Live state',
          'learned': 'Learned strengths and limits', 'benchmarks': 'Benchmark scores', 'cost': 'Cost', 'actions': 'Admin actions'}
METERS = ('window', 'used', 'reset', 'panic_at', 'credits_used')


def selected(data, keys):
    return {k: data[k] for k in keys if data.get(k) is not None}


def inventory(cfg, snapshot):
    """One card per account, unmetered worker, scout, and machine/model pair."""
    workers = {w['name']: w for w in snapshot['workers']['items']}
    scouts = snapshot['scouts']['items']
    accounts = {a['name']: a for a in snapshot['usage']['accounts']}
    cards = online_cards(cfg, snapshot, accounts, workers)
    cards += [scout(cfg, snapshot, s, accounts.get(s['account'], {})) for s in scouts]
    cards += local_cards(cfg, snapshot, workers)
    add_disabled(cfg, cards)
    return sorted(cards, key=lambda c: (c['kind'] == 'ollama', c['name'].casefold()))


def add_disabled(cfg, cards):
    models = {(c['machine'], c['name']): c for c in cards if 'machine' in c}
    for entry in cfg.get('off', []):
        card = disabled(cfg, entry)
        key = (card.get('machine'), card['name'])
        if key in models:
            models[key]['actions'].update(card['actions'])
        else:
            cards.append(card)
            if card.get('machine'):
                models[key] = card


def online_cards(cfg, s, accounts, workers):
    covered = {(a or {}).get('worker') or n for n, a in cfg['accounts'].items()}
    scouted = {row['account'] for row in s['scouts']['items'] if row['name'] == row['account']}
    return ([online(cfg, s, n, workers, a) for n, a in accounts.items() if n not in scouted]
            + [online(cfg, s, n, workers) for n, w in cfg['workers'].items() if w['kind'] != 'ollama' and n not in covered])


def outcomes(tasks):
    counts = defaultdict(Counter)
    timed = defaultdict(Counter)
    for task in tasks:
        kind = fleet.kind_of(task)
        for attempt in task.get('attempts') or []:
            tally_attempt(counts, timed, kind, attempt)
    history = {name: describe_outcomes(tally) for name, tally in counts.items()}
    return history, timed


def tally_attempt(counts, timed, kind, attempt):
    success = bool(attempt.get('ok'))
    for key in outcome_keys(attempt):
        counts[key][kind, success] += 1
    if (duration := attempt_seconds(attempt)) is not None:
        totals = timed[attempt.get('worker'), attempt.get('model')]
        totals['seconds'] += duration
        totals['successes'] += success


def describe_outcomes(tally):
    return {kind: f'{tally[kind, True]} of {tally[kind, True] + tally[kind, False]} passed'
            for kind in sorted({k for k, _ in tally})}


def attempt_seconds(attempt):
    start, end = attempt.get('started'), attempt.get('at')
    if type(start) in (int, float) and type(end) in (int, float) and 0 < start <= end:
        return end - start
    return None


def outcome_keys(attempt):
    worker, model = attempt.get('worker'), attempt.get('model')
    step = attempt.get('step') or worker
    if step:
        yield step
    if worker and model:
        yield worker, model


def attach_outcomes(cards, tasks, tariff=None):
    history, timed = outcomes(tasks)
    for card in cards:
        key = (card.get('model_worker'), card['name']) if card['kind'] == 'ollama' else card.get('account') or card['name']
        if recorded := history.get(key):
            card['learned'] = {'Backlog attempts': recorded, 'Configured notes': card.get('learned')}
        if card['kind'] == 'ollama':
            estimate_cost(card, timed[key], tariff or {})
    return cards


def estimate_cost(card, attempts, tariff):
    cost = mapping(card.get('cost'))
    watts, successes = cost.get('Machine watts'), attempts['successes']
    if watts is None or not successes:
        return
    wh = watts * attempts['seconds'] / (3600 * successes)
    cost['Estimated Wh per success'] = round(wh, 3)
    if tariff.get('price') is not None:
        cost['Estimated electricity cost per success'] = round(wh * tariff['price'] / 1000, 4)


def roles(cfg, name, worker, main):
    inferred = ('Worker', 'Main / conductor', 'Reviewer')
    eligible = (bool(worker), any(choice['name'] == name for choice in main.get('choices', [])),
                name in ((cfg.get('review') or {}).get('fallback') or []))
    return list(dict.fromkeys([*labels(worker.get('roles')), *(r for r, on in zip(inferred, eligible, strict=True) if on)]))


def labels(value):
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def mapping(value):
    return value if isinstance(value, dict) else {}


def metadata(worker, account):
    fields = {k: account.get(k, worker.get(k)) for k in ('capabilities', 'learned')}
    fields['benchmarks'] = benchmark_rows(account.get('benchmarks', worker.get('benchmarks')))
    return settings.redact(fields)


def benchmark_rows(rows):
    if not isinstance(rows, list):
        return []
    return [selected(row, ('name', 'score', 'source')) for row in rows if sourced_score(row)]


def sourced_score(row):
    if not isinstance(row, dict) or not isinstance(row.get('source'), str):
        return False
    score = row.get('score')
    return row['source'].startswith(('https://', 'http://')) and finite_score(score)


def finite_score(score):
    return type(score) is int or (type(score) is float and isfinite(score))


def job_value(job, key):
    return (job.get('facts') or {}).get(key) or job.get(key)


def jobs(snapshot, matches):
    active = [j for j in snapshot['jobs']['items'] if j['status'] in jobprogress.ACTIVE and matches(j)]
    estimates = [(j.get('progress') or {}).get('eta_seconds') for j in active]
    return {'running': len(active), 'ETA (seconds)': [eta for eta in estimates if eta is not None]}


def quota(meter):
    meter = meter or {}
    windows = [{**selected(row, ('name', 'verdict')), **selected(row, METERS)} for row in meter.get('limits') or []]
    return {**selected(meter, METERS), **({'Additional windows': windows} if windows else {})}


def online(cfg, s, name, workers, meter=None):
    account = cfg['accounts'].get(name) or {}
    worker_name = account.get('worker') or name
    worker = cfg['workers'].get(worker_name) or {}
    probed = workers.get(worker_name, {})
    limits = {**mapping(worker.get('limits')), **mapping(account.get('limits_display')), **quota(meter)}
    context = worker.get('context_tokens')
    if context:
        limits['Context size'] = context
    paid = worker.get('costs_money') or account.get('costs_money')
    job_key = 'account' if meter is not None else 'worker'
    return {**metadata(worker, account), 'name': name, 'kind': worker.get('kind') or 'account', 'worker': worker_name if worker else None,
            'roles': roles(cfg, worker_name, worker, s['main']), 'limits': settings.redact(limits),
            'live_state': {'Main agent': worker_name == s['main']['agent'],
                           **selected(probed, ('ready',)), **selected(meter or {}, ('state', 'verdict', 'stale')),
                           **jobs(s, lambda j: job_value(j, job_key) == name)},
            'cost': billing(paid, meter), 'actions': online_actions(name, worker_name, worker, meter)}


def billing(paid, meter):
    mode = 'Pay per use' if paid else 'Paced subscription'
    if meter is None:
        return mode if paid else None
    return {'Billing': mode, **selected({'Credits used this window': meter.get('credits_used')}, ('Credits used this window',))}


def online_actions(name, worker_name, worker, meter):
    actions = {'Retry ladder': 'autopilot.ladder'} if meter is not None else {}
    if meter is not None:
        actions['Account settings'] = f'accounts.{name}.enabled'
    if worker:
        actions.update({'Enable or disable': f'workers.{worker_name}.enabled',
                        'Edit roles': f'workers.{worker_name}.roles', 'Worker order': 'routing.workers'})
    return actions


def scout(cfg, s, row, meter):
    name = row['name']
    sc = cfg['scouts'][name] or {}
    card = online(cfg, s, row['account'] or name, {}, meter or None)
    account = cfg['accounts'].get(row['account']) or {}
    profile = metadata(sc, account)
    return {**card, **profile, 'name': name, 'account': row['account'], 'kind': row['kind'],
            'roles': list(dict.fromkeys(['Scout', *labels(sc.get('roles')), *card['roles']])),
            'capabilities': list(dict.fromkeys([*row['skills'], *labels(profile['capabilities'])])),
            'live_state': {**card['live_state'], **selected(row, ('ready', 'waiting', 'queued', 'plan'))},
            'actions': {'Scout settings': 'scouts', **card['actions']}}


def model_cards(cfg, snapshot, workers):
    """Yield candidates from local workers and live machine inventories."""
    for row in snapshot['fleet']['workers']:
        worker = cfg['workers'][row['name']]
        models = {m['name']: m for m in row['models']}
        if row['model']:
            models.setdefault(row['model'], fleet.classify({'name': row['model']}) or {})
        machine = config.physical(cfg, row['machine']) or 'this computer'
        for name, model in models.items():
            yield (machine, name), (worker, model, workers.get(row['name'], {}), row['name'])


def local_cards(cfg, s, workers):
    candidates = {}
    for key, detail in model_cards(cfg, s, workers):
        if key not in candidates or detail[0].get('model') == key[1]:
            candidates[key] = detail
    energy = {m['name']: m for m in s['local_models']['cards']}
    for machine, row in energy.items():
        for name in filter(None, [*row['installed'], *(m.get('name') for m in row['loaded'])]):
            model = fleet.classify({'name': name}) or {}
            candidates.setdefault((machine, name), ({}, model, {}, ''))
    return [local(cfg, s, key, detail, energy.get(key[0], {})) for key, detail in candidates.items()]


def local_job(cfg, job, host, model):
    name = job_value(job, 'worker')
    worker = cfg['workers'].get(name) or {}
    if worker.get('kind') != 'ollama':
        return False
    machine = config.physical(cfg, fleet.machine_of(cfg, name)) or 'this computer'
    return machine == host and (job_value(job, 'model') or worker.get('model')) == model


def local(cfg, s, key, detail, machine):
    host, name = key
    worker, model, probe, worker_name = detail
    learned = metadata(worker, {})
    configured = name == worker.get('model')
    if not configured:
        learned['benchmarks'] = []
    if model.get('rank_why'):
        learned['learned'] = {'Fleet evidence': model['rank_why'], 'Configured notes': learned['learned']}
    limit = selected({'Context size': worker.get('num_ctx') or worker.get('context_tokens')}, ('Context size',))
    return {**learned, 'name': name, 'machine': host, 'kind': 'ollama', 'worker': worker_name if configured else None,
            'model_worker': worker_name or None,
            'roles': roles(cfg, worker_name if configured else '', worker, s['main']),
            'capabilities': ['Runs locally', *(model.get('kinds') or []), *labels(worker.get('capabilities'))],
            'limits': settings.redact({**mapping(worker.get('limits')), **limit}),
            'live_state': {'Main agent': configured and worker_name == s['main']['agent'],
                           **selected(probe, ('ready',)), **selected(machine, ('status',)),
                           'loaded': any(m['name'] == name for m in machine.get('loaded', [])),
                           **jobs(s, lambda j: local_job(cfg, j, host, name))},
            'cost': {'Billing': 'Electricity only', 'Machine watts': machine.get('watts'),
                     'Machine cost per job': machine.get('per_job'),
                     'Currency': (s['local_models'].get('tariff') or {}).get('currency')},
            'actions': local_actions(worker if configured else {}, worker_name)}


def local_actions(worker, name):
    links = {'Local model settings': 'fleet'}
    if worker and not worker.get('auto'):
        links.update(online_actions(name, name, worker, None))
    return links


def disabled(cfg, entry):
    kind = entry['kind']
    name = entry['name']
    data = cfg.get('_off_agent_entries', {}).get(kind, {}).get(name) or {}
    paused = bool(entry.get('paused'))
    card = {**metadata(data, {}), 'name': name, 'kind': data.get('kind') or kind, 'roles': labels(data.get('roles')),
            'limits': settings.redact(mapping(data.get('limits_display' if kind == 'account' else 'limits'))),
            'live_state': {'status': 'Paused' if paused else 'Disabled'},
            'cost': 'Pay per use (off)' if entry['costs_money'] else None,
            'actions': disabled_actions(cfg, entry, data)}
    if kind == 'worker' and data.get('kind') == 'ollama' and data.get('model'):
        machine = config.physical(cfg, data.get('machine') or fleet.machine_of(cfg, name)) or 'this computer'
        card.update(name=data['model'], machine=machine, model_worker=name, cost='Electricity only')
    return card


def disabled_actions(cfg, entry, data):
    actions = availability_action(entry)
    if entry['kind'] == 'account' and (worker := data.get('worker')) in cfg.get('disabled_workers', []):
        dependency = next(e for e in cfg['off'] if e['kind'] == 'worker' and e['name'] == worker)
        actions.update(availability_action(dependency, f'worker {worker}'))
    return actions


def availability_action(entry, label=None):
    kind, name = entry['kind'], entry['name']
    if entry.get('paused'):
        return {f'Resume {label or name}': {'action': 'resume', 'kind': kind, 'name': name}}
    return {f'Enable {label or name}': f'{kind}s.{name}.enabled'}


def describe(value):
    if isinstance(value, list):
        return ', '.join(map(describe, value)) or 'Unavailable'
    if isinstance(value, dict):
        return ', '.join(f'{k} — {describe(v)}' for k, v in value.items()) or 'Unavailable'
    return str(value) if value is not None else 'Unavailable'


def lines(cards):
    out = ['Agents']
    for card in cards:
        label = ' · '.join(filter(None, (card['name'], card.get('machine') or card.get('account'))))
        out.extend(['', label, *(f'  {label}: {describe(card.get(field))}' for field, label in FIELDS.items())])
    return out if cards else [*out, 'No agents configured.']

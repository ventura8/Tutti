"""Read Claude Code's structured /usage response without starting a model turn."""
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone

from . import config, pacing, transfer

REQUEST = {'type': 'control_request', 'request_id': 'tutti-usage', 'request': {'subtype': 'get_usage', 'skip_behaviors': True}}
COMMAND = ['claude', '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
           '--no-session-persistence', '--strict-mcp-config', '--tools', '']
DEFAULT_BUCKETS = {'claude': 'seven_day', 'claude-fable': 'fable'}


def live_limits(reply):
    limits = reply['response']['rate_limits'] or {}
    # Claude strips the provider's limits array when falling back to a seeded (cached) answer.
    if 'limits' not in limits and limits.get('model_scoped') != []:
        raise ValueError('missing fresh plan limits')
    return limits


def response(output):
    for line in output.splitlines():
        event = json.loads(line)
        if event.get('type') != 'control_response':
            continue
        reply = event['response']
        if reply.get('request_id') == REQUEST['request_id'] and reply.get('subtype') == 'success':
            return live_limits(reply)
    raise ValueError('missing get_usage response')


def fetch():
    with tempfile.TemporaryDirectory() as folder:
        result = subprocess.run(COMMAND, cwd=folder, input=json.dumps(REQUEST) + '\n', text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=30, check=True)
    return response(result.stdout)


def window(limits, bucket, now):
    row = limits.get('seven_day')
    if bucket == 'fable':
        row = next((r for r in limits.get('model_scoped', []) if r.get('display_name', '').casefold() == 'fable'), None)
    if not isinstance(row, dict):
        raise ValueError('missing window')
    used = row.get('utilization')
    if type(used) not in (int, float) or not 0 <= used <= 100:
        raise ValueError('invalid percentage')
    reset = pacing.parse_time(row['resets_at']).astimezone(timezone.utc)
    if reset <= now:
        raise ValueError('expired window')
    return {'used': used, 'at': now.isoformat(), 'resets': reset.isoformat()}


def load_rows(path, names):
    try:
        with open(path, encoding='utf8') as stream:
            text = stream.read().strip()
            data = json.loads(text) if text.startswith('{') else float(text.rstrip('%').strip())
            stamp = datetime.fromtimestamp(os.fstat(stream.fileno()).st_mtime, timezone.utc).isoformat()
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or 'used' in data:
        data = dict.fromkeys(names, data)
    for key, value in data.items():
        value = value if isinstance(value, dict) else {'used': value}
        data[key] = {'at': stamp, **value}
    return data


def merge(path, rows, accounts=None):
    """Serialize Tutti writers and retain the original observation time of legacy file entries."""
    path = os.path.realpath(path)
    with open(path + '.lock', 'a+b') as lock:
        transfer.lock_file(lock)
        data = load_rows(path, accounts or rows)
        changed = False
        for key, row in rows.items():
            previous = data.get(key, {}).get('at')
            if previous and pacing.parse_time(previous) >= pacing.parse_time(row['at']):
                continue
            data[key] = row
            changed = True
        if changed:
            config.write_text(path, json.dumps(data) + '\n')


def targets(accounts):
    files = {}
    for name, account in accounts.items():
        bucket = account.get('claude_usage_bucket', DEFAULT_BUCKETS.get(name))
        if bucket not in ('seven_day', 'fable') or not account.get('reading_file'):
            continue
        if any(account.get(key) for key in ('reading_from', 'read_on', 'reader')):
            continue
        files.setdefault(config.expand(account['reading_file']), {})[name] = bucket
    return files


def update_file(path, accounts, limits, now, problems):
    rows = {}
    for name, bucket in accounts.items():
        try:
            rows[name] = window(limits, bucket, now)
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
            problems[name] = f'Claude Code returned no valid {bucket} window: check /usage and refresh'
    if rows:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            merge(path, rows, accounts)
        except (OSError, ValueError, TypeError, OverflowError):
            problems.update(dict.fromkeys(rows, 'could not update reading_file: check its contents and directory permissions'))


def refresh(files, now):
    try:
        limits = fetch()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return {name: 'Claude Code get_usage failed: check the local Claude login and CLI version, then refresh'
                for accounts in files.values() for name in accounts}
    problems = {}
    for path, accounts in files.items():
        update_file(path, accounts, limits, now, problems)
    return problems

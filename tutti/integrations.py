"""Slack and Discord: the owner's questions from Tutti also reach a channel (t181, part 1; docs/NEEDS.md).

`integrations.slack.url_env` and `integrations.discord.url_env` name the secret that holds an incoming-webhook URL (in
Tutti's secret file or the environment, never in the config). Each delivered batch of the owner's questions is posted as
plain text. Mentions are neutralised (Slack: `<`, `>` and `&` escaped; Discord: `allowed_mentions` empty), so a question's
text can never ping a channel. A webhook that fails is reported and does not stop the chat delivery."""
import json
import re
import urllib.request

from . import secretenv

KINDS = ('slack', 'discord')
DISCORD_MAX = 2000
SLACK_MAX = 39000
TIMEOUT = 10
HOSTS = {'slack': ('hooks.slack.com',), 'discord': ('discord.com', 'discordapp.com')}
ENV_RX = r'[A-Z][A-Z0-9_]{0,63}'


def errors(cfg):
    """What is wrong with the `integrations` section, one line per problem with its fix."""
    out = []
    sec = cfg.get('integrations') or {}
    if not isinstance(sec, dict):
        return ['integrations must be a mapping (slack, discord)']
    for kind, e in sec.items():
        if kind not in KINDS:
            out.append(f'integrations.{kind} is not known: use one of {", ".join(KINDS)}')
        elif not isinstance(e, dict) or (not e.get('bot_token_env') and not isinstance(e.get('url_env'), str)) or \
                (e.get('url_env') is not None and not re.fullmatch(ENV_RX, str(e['url_env']))):
            out.append(f'integrations.{kind}.url_env must name an environment variable, e.g. TUTTI_{kind.upper()}_WEBHOOK')
    return out


def valid_url(kind, url):
    """Only an https URL on the service's own webhook host: a mistyped secret never posts the questions elsewhere."""
    m = re.fullmatch(r'https://([A-Za-z0-9.-]+)/\S+', url or '')
    return bool(m) and m.group(1).lower() in HOSTS[kind]


def slack_escape(text):
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def payload(kind, text):
    if kind == 'slack':
        return {'text': slack_escape(text)[:SLACK_MAX]}
    return {'content': text[:DISCORD_MAX], 'allowed_mentions': {'parse': []}}


def post(url, body, opener=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'}, method='POST')
    with (opener or urllib.request.urlopen)(req, timeout=TIMEOUT) as r:
        return r.status


def send(cfg, text, env=None, opener=None):
    """Posts `text` to every configured webhook. Returns one line per service: what happened (never the URL)."""
    out = []
    for kind, e in sorted((cfg.get('integrations') or {}).items()):
        if kind not in KINDS or not isinstance(e, dict) or not e.get('url_env'):
            continue
        url = secretenv.get(e['url_env'], env).strip()
        if not url:
            out.append(f'{kind}: not sent: {e["url_env"]} is empty; set it with the webhook URL from the {kind} app settings')
            continue
        if not valid_url(kind, url):
            out.append(f'{kind}: not sent: {e["url_env"]} is not a {kind} webhook URL (https on {HOSTS[kind][0]})')
            continue
        try:
            status = post(url, payload(kind, text), opener)
        except Exception as ex:  # any network failure: said, the chat delivery goes on
            out.append(f'{kind}: not sent ({type(ex).__name__}); the next batch tries again')
            continue
        out.append(f'{kind}: sent (HTTP {status})')
    return out


# ---- Needs attention items (t954): the dashboard card's urgent and warning items, posted once each while they last

ATTENTION_FILE = 'integrations-attention.json'


def attention_items(snap):
    """[(key, text)] of the Needs attention card's items that ask for action (tutti/web/attention.js, tuttiAttention):
    parked tasks, accounts in panic or without a reading, stalled jobs, offline machines, down workers, outside agents.
    Items to review only (a branch ready) are left to the dashboard."""
    out = []
    for t in (snap.get('autopilot') or {}).get('parked') or []:
        out.append((f'parked:{t.get("id")}', f'Needs a person: {t.get("title")} ({t.get("id")}, {t.get("repo")}): '
                                              f'{t.get("parked") or "parked after its attempts"}'))
    for a in (snap.get('usage') or {}).get('accounts') or []:
        if a.get('panic'):
            out.append((f'panic:{a.get("name")}', f'{a.get("name")} is in panic. Do: {a.get("action")}'))
        elif a.get('reader_problem'):
            out.append((f'reading:{a.get("name")}', f'{a.get("name")}: automatic reading failed: {a["reader_problem"]}'))
    for j in (snap.get('jobs') or {}).get('items') or []:
        if j.get('status') == 'stalled':
            out.append((f'stalled:{j.get("id")}', f'Stalled: {j.get("title")}: open its log, then stop or restart the job.'))
    for m in (snap.get('summary') or {}).get('machines_offline') or []:
        out.append((f'offline:{m}', f'{m} is offline: runs routed to it wait or go elsewhere; check its power and ssh.'))
    for w in (snap.get('workers') or {}).get('items') or []:
        if not w.get('ready'):
            out.append((f'down:{w.get("name")}', f'Worker {w.get("name")} is down: {w.get("note") or "see Workers"}'))
    return out


def attention_tick(cfg, snap, env=None, opener=None, sender=None):
    """Posts each new Needs attention item once (a resolved item is forgotten, so it is posted again if it comes back).
    Returns the lines `send` gave, for the log. Nothing happens without an `integrations` section."""
    if not cfg.get('integrations'):
        return []
    import os

    from . import config, durable
    path = os.path.join(config.state_dir(cfg), ATTENTION_FILE)
    try:
        with open(path, encoding='utf8') as f:
            sent = set(json.load(f).get('sent') or [])
    except (OSError, ValueError):
        sent = set()
    items = attention_items(snap)
    new = [(k, text) for k, text in items if k not in sent]
    lines = []
    if new:
        text = 'Tutti needs attention:\n' + '\n'.join(f'- {t}' for _, t in new)
        lines = (sender or send)(cfg, text, env, opener)
    if not new or any(': sent (HTTP' in line for line in lines):   # kept only once a service took them
        durable.dump_json(path, {'sent': sorted(k for k, _ in items)})
    return lines

"""Answers and read-only commands from Slack and Discord (t955; docs/NEEDS.md, *Slack and Discord*).

The dashboard stays on the LAN or VPN (no public endpoint, no tunnel), so nothing calls in. Each round Tutti asks the
service itself, over https with a bot token, for the new messages in one channel (Slack `conversations.history`, Discord
`GET /channels/<id>/messages`). Trust comes from that: TLS to the service's own API host, the bot token (a secret, named by
`bot_token_env`), the configured channel, and an allowlist of author ids (`owner_ids`): any other author, a bot, an edit
or a webhook post is ignored. Nothing runs a shell. A message is one of:

- `q3 retry` / `q3`: an answer to an open question, only one of its options (as the Chat takes it, tutti/needs.py);
- `status`, `needs`, `help`: a read-only command from COMMANDS, answered from the dashboard's snapshot.

Anything else gets the help text. Replies are plain text with mentions neutralised."""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, durable, integrations, needs, secretenv

API = {'slack': 'https://slack.com/api', 'discord': 'https://discord.com/api/v10'}
CURSOR_FILE = 'integrations-cursor.json'
TIMEOUT = 10
MAX_TEXT = 500                 # longer messages are not commands: ignored
ID_RX = r'[A-Za-z0-9]{1,32}'   # Slack ids (U0.., C0..) and Discord snowflakes
HELP = ('Tutti answers: "q3 retry" (a question\'s id and one of its options, or the id alone for its default), '
        '"status" (machines, workers, waiting tasks), "needs" (the open questions), "help".')


def bot(cfg, kind):
    """The service's bot settings, or None when the bridge is off for it."""
    e = (cfg.get('integrations') or {}).get(kind) or {}
    return e if isinstance(e, dict) and e.get('bot_token_env') else None


def errors(cfg):
    out = []
    for kind in integrations.KINDS:
        e = bot(cfg, kind)
        if not e:
            continue
        if not re.fullmatch(integrations.ENV_RX, str(e['bot_token_env'])):
            out.append(f'integrations.{kind}.bot_token_env must name an environment variable, e.g. TUTTI_{kind.upper()}_BOT_TOKEN')
        if not re.fullmatch(ID_RX, str(e.get('channel') or '')):
            out.append(f'integrations.{kind}.channel must be the channel id Tutti reads (letters and digits)')
        ids = e.get('owner_ids')
        if not isinstance(ids, list) or not ids or not all(re.fullmatch(ID_RX, str(i)) for i in ids):
            out.append(f'integrations.{kind}.owner_ids must list the user ids whose messages Tutti obeys')
    return out


# ---- the commands: read-only views of the snapshot, nothing else


def cmd_status(cfg, snap):
    s = snap.get('summary') or {}
    ap = snap.get('autopilot') or {}
    down = [w.get('name') for w in (snap.get('workers') or {}).get('items') or [] if not w.get('ready')]
    return (f'Machines offline: {", ".join(s.get("machines_offline") or []) or "none"}. '
            f'Workers down: {", ".join(down) or "none"}. '
            f'Tasks needing a person: {len(ap.get("parked") or [])}; to review: {len(ap.get("review") or [])}.')


def cmd_needs(cfg, snap):
    return needs.lines_for_agent(cfg, 'admin', needs.OWNER)


def cmd_help(cfg, snap):
    return HELP


COMMANDS = {'status': cmd_status, 'needs': cmd_needs, 'help': cmd_help}


def reply_to(cfg, text, snap):
    """The answer to one message from an allowed author."""
    text = (text or '').strip()
    word = text.lower()
    if word in COMMANDS:
        return COMMANDS[word](cfg, snap)
    m = needs.ANSWER_RX.match(text)
    if m and re.fullmatch(r'q\d+', m.group(1), re.I):
        q = next((x for x in needs.load(cfg)['questions'] if x['id'] == m.group(1).lower()), None)
        if q is None:
            return f'There is no question {m.group(1).lower()}. {HELP}'
        if m.group(2) and m.group(2).lower() not in [o.lower() for o in q.get('options') or []]:
            return f'{q["id"]} takes one of: {", ".join(q.get("options") or [])}. A free-text answer goes on the Needs card.'
        ok, why = needs.answer(cfg, q['id'], m.group(2) or None, 'admin', needs.OWNER)
        return why if ok else f'{why}.'
    return HELP


# ---- the services


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is refused: urllib would carry the Authorization header (the bot token) to wherever it points."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f'redirect refused ({code})', headers, fp)


OPENER = urllib.request.build_opener(NoRedirect)


def call(url, token, method='GET', body=None, opener=None, kind='slack'):
    """One API call; the parsed JSON. The token goes in the Authorization header only."""
    auth = f'Bearer {token}' if kind == 'slack' else f'Bot {token}'
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={'Authorization': auth, 'Content-Type': 'application/json; charset=utf-8'})
    with (opener or OPENER.open)(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode() or 'null')


def fetch(kind, e, token, after, opener=None):
    """[(id, author, text)] of the channel's new messages, oldest first; author None for a bot, a webhook post or a system
    message (skipped, but the cursor moves past it)."""
    ch = urllib.parse.quote(str(e['channel']))
    if kind == 'slack':
        q = urllib.parse.urlencode({'channel': e['channel'], 'limit': 50, **({'oldest': after} if after else {})})
        data = call(f'{API["slack"]}/conversations.history?{q}', token, opener=opener, kind=kind) or {}
        if not data.get('ok'):
            raise RuntimeError(f'slack refused the read: {str(data.get("error"))[:80]}')
        msgs = [(m.get('ts'), None if m.get('subtype') or m.get('bot_id') else m.get('user'), m.get('text'))
                for m in data.get('messages') or []]
        return sorted((m for m in msgs if m[0] and (not after or float(m[0]) > float(after))), key=lambda m: float(m[0]))
    q = urllib.parse.urlencode({'limit': 50, **({'after': after} if after else {})})
    data = call(f'{API["discord"]}/channels/{ch}/messages?{q}', token, opener=opener, kind=kind) or []
    if not isinstance(data, list):
        raise RuntimeError('discord refused the read')
    msgs = [(m.get('id'), None if m.get('type', 0) != 0 or (m.get('author') or {}).get('bot') or m.get('webhook_id')
             else (m.get('author') or {}).get('id'), m.get('content')) for m in data]
    return sorted((m for m in msgs if m[0]), key=lambda m: int(m[0]))


def post(kind, e, token, text, opener=None):
    if kind == 'slack':
        call(f'{API["slack"]}/chat.postMessage', token, 'POST', {'channel': e['channel'], 'text': integrations.slack_escape(text)},
             opener, kind)
    else:
        call(f'{API["discord"]}/channels/{urllib.parse.quote(str(e["channel"]))}/messages', token, 'POST',
             integrations.payload('discord', text), opener, kind)


def now_cursor(kind, now):
    """A cursor at `now`: a Slack timestamp, or a Discord snowflake (milliseconds since 2015 shifted by 22 bits)."""
    return f'{now:.6f}' if kind == 'slack' else str((int(now * 1000) - 1420070400000) << 22)


def answer_all(cfg, kind, e, token, msgs, snap, opener):
    """Answers the allowed authors' messages; (log lines, the last message id)."""
    owners = {str(i) for i in e['owner_ids']}
    lines = []
    for mid, author, text in msgs:
        if author is None or str(author) not in owners or not text or len(text) > MAX_TEXT:
            continue
        try:
            post(kind, e, token, reply_to(cfg, text, snap), opener)
            lines.append(f'{kind}: answered message {mid}')
        except Exception as ex:  # the reply failed: the message is not read again (no double answers)
            lines.append(f'{kind}: the reply to {mid} was not sent ({type(ex).__name__})')
    return lines, msgs[-1][0] if msgs else None


def one(cfg, kind, cursor, snap, env, opener, now):
    """(log lines, the new cursor or None) for one service."""
    e = bot(cfg, kind)
    if not e or errors({'integrations': {kind: e}}):
        return [], None
    token = secretenv.get(e['bot_token_env'], env).strip()
    if not token:
        return [f'{kind}: not read: {e["bot_token_env"]} is empty; set it with the bot token from the {kind} app settings'], None
    try:
        msgs = fetch(kind, e, token, cursor, opener)
    except Exception as ex:  # any network or API failure: said, tried again next round
        return [f'{kind}: not read ({type(ex).__name__}); the next round tries again'], None
    if cursor is None:   # first round: start after what is there, never answer old history
        return [], msgs[-1][0] if msgs else now_cursor(kind, now)
    return answer_all(cfg, kind, e, token, msgs, snap, opener)


def tick(cfg, snap, env=None, opener=None, now=None):
    """Reads each bridged channel's new messages and answers the allowed authors'. Returns log lines (no tokens, no text)."""
    now = time.time() if now is None else now
    path = os.path.join(config.state_dir(cfg), CURSOR_FILE)
    try:
        with open(path, encoding='utf8') as f:
            cursors = json.load(f)
    except (OSError, ValueError):
        cursors = {}
    lines, changed = [], False
    for kind in integrations.KINDS:
        got, cursor = one(cfg, kind, cursors.get(kind), snap, env, opener, now)
        lines += got
        if cursor is not None:
            cursors[kind], changed = cursor, True
    if changed:
        durable.dump_json(path, cursors)
    return lines

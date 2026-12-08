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
        elif not isinstance(e, dict) or not isinstance(e.get('url_env'), str) or not re.fullmatch(ENV_RX, e['url_env']):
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

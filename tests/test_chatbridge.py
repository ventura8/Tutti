"""t955: answers and read-only commands from Slack and Discord, polled with a bot token, owners only, no shell."""
import json
import os
import tempfile
import unittest
from unittest import mock

from tutti import chatbridge, config, needs

BOT = {'slack': {'bot_token_env': 'TUTTI_SLACK_BOT_TOKEN', 'channel': 'C01', 'owner_ids': ['U1']},
       'discord': {'bot_token_env': 'TUTTI_DISCORD_BOT_TOKEN', 'channel': '123', 'owner_ids': ['42']}}
ENV = {'TUTTI_SLACK_BOT_TOKEN': 'xoxb-test', 'TUTTI_DISCORD_BOT_TOKEN': 'bot-test'}


class Api:
    """A fake Slack and Discord: the reads return `slack` and `discord`; every post is kept."""
    def __init__(self, slack=(), discord=()):
        self.slack, self.discord, self.posts, self.reads = list(slack), list(discord), [], []

    def __call__(self, req, timeout):
        url = req.full_url
        self.reads.append((url, req.get_header('Authorization')))
        if req.get_method() == 'POST':
            self.posts.append((url, json.loads(req.data)))
            body = {'ok': True}
        elif 'slack.com' in url:
            body = {'ok': True, 'messages': self.slack}
        else:
            body = self.discord
        return mock.MagicMock(__enter__=lambda s: mock.Mock(read=lambda: json.dumps(body).encode()), __exit__=lambda *a: False)


def world(d, cursors=None):
    cfg = {**config.normalise({'project': {'worktrees': d, 'state': os.path.join(d, 'state')}}), 'integrations': BOT}
    os.makedirs(config.state_dir(cfg), exist_ok=True)
    if cursors is not None:
        with open(os.path.join(config.state_dir(cfg), chatbridge.CURSOR_FILE), 'w', encoding='utf8') as f:
            json.dump(cursors, f)
    return cfg


SNAP = {'summary': {'machines_offline': ['nuc']}, 'workers': {'items': [{'name': 'pc', 'ready': False}]},
        'autopilot': {'parked': [{}], 'review': []}}


class TickTest(unittest.TestCase):
    def test_only_owners_get_answers_and_only_allowlisted_commands(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = world(d, {'slack': '100.0', 'discord': '1'})
            api = Api(slack=[{'ts': '101.0', 'user': 'U1', 'text': 'status'},
                             {'ts': '102.0', 'user': 'U9', 'text': 'status'},                  # not an owner
                             {'ts': '103.0', 'user': 'U1', 'text': 'x', 'bot_id': 'B1'},      # a bot
                             {'ts': '104.0', 'user': 'U1', 'text': 'rm -rf / ; status'}],     # not a command: help
                      discord=[{'id': '5', 'author': {'id': '42'}, 'content': 'help', 'type': 0},
                               {'id': '6', 'author': {'id': '42'}, 'content': 'help', 'webhook_id': '9'}])
            lines = chatbridge.tick(cfg, SNAP, ENV, api)
            texts = [b.get('text') or b.get('content') for _, b in api.posts]
            self.assertEqual(len(api.posts), 3)
            self.assertIn('Machines offline: nuc', texts[0])
            self.assertEqual(texts[1], chatbridge.integrations.slack_escape(chatbridge.HELP))
            self.assertEqual(api.posts[2][1]['allowed_mentions'], {'parse': []})
            self.assertTrue(all('test' not in line for line in lines))   # never a token in the log
            auths = {a for _, a in api.reads}
            self.assertEqual(auths, {'Bearer xoxb-test', 'Bot bot-test'})
            self.assertTrue(all(u.startswith(('https://slack.com/api/', 'https://discord.com/api/v10/')) for u, _ in api.reads))
            with open(os.path.join(config.state_dir(cfg), chatbridge.CURSOR_FILE), encoding='utf8') as f:
                self.assertEqual(json.load(f), {'slack': '104.0', 'discord': '6'})

    def test_the_first_round_never_answers_old_history(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = world(d)
            api = Api(slack=[{'ts': '101.0', 'user': 'U1', 'text': 'status'}])
            chatbridge.tick(cfg, SNAP, ENV, api, now=2000.0)
            self.assertEqual(api.posts, [])
            with open(os.path.join(config.state_dir(cfg), chatbridge.CURSOR_FILE), encoding='utf8') as f:
                cur = json.load(f)
            self.assertEqual(cur['slack'], '101.0')
            self.assertEqual(cur['discord'], chatbridge.now_cursor('discord', 2000.0))

    def test_an_answer_takes_only_an_option_and_resumes_through_needs(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = world(d)
            q = {'id': 'q3', 'options': ['retry', 'drop'], 'default': 'retry'}
            with mock.patch.object(needs, 'load', return_value={'questions': [q]}), \
                    mock.patch.object(needs, 'answer', return_value=(True, 'q3 answered: drop; task t1 dropped')) as ans:
                self.assertIn('takes one of: retry, drop', chatbridge.reply_to(cfg, 'q3 delete everything', {}))
                ans.assert_not_called()
                self.assertEqual(chatbridge.reply_to(cfg, 'Q3 drop', {}), 'q3 answered: drop; task t1 dropped')
                self.assertIn('no question q9', chatbridge.reply_to(cfg, 'q9', {}))
            self.assertEqual(ans.call_args[0][1:], ('q3', 'drop', 'admin', needs.OWNER))

    def test_missing_token_failures_and_config_errors_are_said(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = world(d, {'slack': '1.0', 'discord': '1'})

            def down(req, timeout):
                raise OSError('no route')
            lines = chatbridge.tick(cfg, SNAP, {'TUTTI_SLACK_BOT_TOKEN': 'xoxb-test'}, down)
            self.assertIn('slack: not read (OSError)', lines[0])
            self.assertIn('discord: not read: TUTTI_DISCORD_BOT_TOKEN is empty', lines[1])
        self.assertEqual(chatbridge.errors({'integrations': BOT}), [])
        bad = {'integrations': {'slack': {'bot_token_env': 'x y', 'channel': '../x', 'owner_ids': []}}}
        self.assertEqual(len(chatbridge.errors(bad)), 3)
        self.assertEqual(chatbridge.integrations.errors({'integrations': BOT}), [])

    def test_long_messages_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = world(d, {'slack': '1.0'})
            api = Api(slack=[{'ts': '2.0', 'user': 'U1', 'text': 'status' + ' ' * 600}])
            chatbridge.tick({**cfg, 'integrations': {'slack': BOT['slack']}}, SNAP, ENV, api)
            self.assertEqual(api.posts, [])


class RedirectTest(unittest.TestCase):
    def test_a_redirect_is_refused_so_the_token_never_travels_on(self):
        import urllib.error
        req = chatbridge.urllib.request.Request('https://slack.com/api/x', headers={'Authorization': 'Bearer t'})
        with self.assertRaises(urllib.error.HTTPError):
            chatbridge.NoRedirect().redirect_request(req, None, 302, 'Found', {}, 'https://evil.example/')


if __name__ == '__main__':
    unittest.main()

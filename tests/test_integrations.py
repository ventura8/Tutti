"""t181 part 1: the owner's question batches also reach Slack and Discord webhooks."""
import json
import os
import tempfile
import unittest
from unittest import mock

from tutti import config, integrations, needs

SLACK = 'https://hooks.slack.com/services/T0/B0/x'
DISCORD = 'https://discord.com/api/webhooks/1/x'
CFG = {'integrations': {'slack': {'url_env': 'TUTTI_SLACK_WEBHOOK'}, 'discord': {'url_env': 'TUTTI_DISCORD_WEBHOOK'}}}


class Opener:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def __call__(self, req, timeout):
        if self.fail:
            raise OSError('down')
        self.sent.append((req.full_url, json.loads(req.data)))
        return mock.MagicMock(__enter__=lambda s: mock.Mock(status=204), __exit__=lambda *a: False)


class SendTest(unittest.TestCase):
    def test_both_services_get_the_text_with_mentions_neutralised(self):
        op = Opener()
        env = {'TUTTI_SLACK_WEBHOOK': SLACK, 'TUTTI_DISCORD_WEBHOOK': DISCORD}
        lines = integrations.send(CFG, 'q1: <!channel> @everyone ok?', env, op)
        self.assertEqual(lines, ['discord: sent (HTTP 204)', 'slack: sent (HTTP 204)'])
        sent = dict(op.sent)
        self.assertEqual(sent[SLACK], {'text': 'q1: &lt;!channel&gt; @everyone ok?'})
        self.assertEqual(sent[DISCORD]['allowed_mentions'], {'parse': []})
        self.assertTrue(all(SLACK not in x and DISCORD not in x for x in lines))   # never the URL

    def test_empty_wrong_host_and_failure_are_said_and_nothing_is_sent_elsewhere(self):
        op = Opener()
        lines = integrations.send(CFG, 'x', {'TUTTI_SLACK_WEBHOOK': 'https://evil.example/hook', 'TUTTI_DISCORD_WEBHOOK': ''}, op)
        self.assertEqual(op.sent, [])
        self.assertIn('TUTTI_DISCORD_WEBHOOK is empty', lines[0])
        self.assertIn('is not a slack webhook URL', lines[1])
        lines = integrations.send(CFG, 'x', {'TUTTI_SLACK_WEBHOOK': SLACK}, Opener(fail=True))
        self.assertIn('slack: not sent (OSError); the next batch tries again', lines)
        self.assertFalse(integrations.valid_url('slack', 'http://hooks.slack.com/x'))

    def test_discord_text_is_cut_to_its_limit(self):
        self.assertEqual(len(integrations.payload('discord', 'x' * 5000)['content']), integrations.DISCORD_MAX)

    def test_config_errors_name_the_fix(self):
        self.assertEqual(integrations.errors(CFG), [])
        errs = integrations.errors({'integrations': {'teams': {}, 'slack': {'url_env': 'https://x'}}})
        self.assertTrue(any('teams is not known' in e for e in errs))
        self.assertTrue(any('slack.url_env must name' in e for e in errs))
        self.assertEqual(integrations.errors({'integrations': 'x'}), ['integrations must be a mapping (slack, discord)'])


class DeliverTest(unittest.TestCase):
    def test_owner_batches_go_to_the_webhooks_after_the_chat(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = {**config.normalise({'project': {'worktrees': d, 'state': os.path.join(d, 'state')}}), **CFG}
            q = {'id': 'q1', 'question': 'Retry?', 'why': 'it failed', 'options': ['retry', 'drop'], 'default': 'retry'}
            with mock.patch.object(needs, 'deliver_chat') as chat, \
                    mock.patch.object(integrations, 'send', return_value=['slack: sent (HTTP 200)']) as hook:
                needs.deliver_all(cfg, needs.OWNER, [q])
                needs.deliver_all(cfg, 'user-2', [q])   # another user's questions stay private
            self.assertEqual(chat.call_count, 2)
            hook.assert_called_once()
            self.assertIn('q1: Retry?', hook.call_args[0][1])


SNAP = {'autopilot': {'parked': [{'id': 't1', 'title': 'Fix it', 'repo': 'tutti', 'parked': 'two attempts failed'}],
                      'review': [{'id': 't2', 'title': 'ready', 'repo': 'tutti', 'branch': 'b'}]},
        'usage': {'accounts': [{'name': 'claude', 'panic': True, 'action': 'pause'}, {'name': 'agy', 'reader_problem': 'no page'}]},
        'jobs': {'items': [{'id': 'j1', 'title': 'check', 'status': 'stalled'}, {'id': 'j2', 'status': 'running'}]},
        'summary': {'machines_offline': ['nuc']}, 'workers': {'items': [{'name': 'pc', 'ready': False, 'note': 'tunnel'}]}}


class AttentionTest(unittest.TestCase):
    def test_items_mirror_the_card_without_review_only_ones(self):
        keys = [k for k, _ in integrations.attention_items(SNAP)]
        self.assertEqual(keys, ['parked:t1', 'panic:claude', 'reading:agy', 'stalled:j1', 'offline:nuc', 'down:pc'])

    def test_each_item_is_posted_once_and_again_after_it_cleared(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = {**config.normalise({'project': {'worktrees': d, 'state': os.path.join(d, 'state')}}), **CFG}
            os.makedirs(config.state_dir(cfg), exist_ok=True)
            posts = []

            def sender(c, text, env, opener):
                posts.append(text)
                return ['slack: sent (HTTP 200)']
            integrations.attention_tick(cfg, SNAP, sender=sender)
            integrations.attention_tick(cfg, SNAP, sender=sender)
            self.assertEqual(len(posts), 1)
            self.assertIn('nuc is offline', posts[0])
            integrations.attention_tick(cfg, {'summary': {'machines_offline': []}}, sender=sender)   # all cleared
            integrations.attention_tick(cfg, {'summary': {'machines_offline': ['nuc']}}, sender=sender)
            self.assertEqual(len(posts), 2)
            self.assertNotIn('Fix it', posts[1])

    def test_a_failed_post_is_tried_again_and_no_section_does_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = {**config.normalise({'project': {'worktrees': d, 'state': os.path.join(d, 'state')}}), **CFG}
            os.makedirs(config.state_dir(cfg), exist_ok=True)
            calls = []

            def fail(c, text, env, opener):
                calls.append(text)
                return ['slack: not sent (OSError); the next batch tries again']
            integrations.attention_tick(cfg, SNAP, sender=fail)
            integrations.attention_tick(cfg, SNAP, sender=fail)
            self.assertEqual(len(calls), 2)
            self.assertEqual(integrations.attention_tick({}, SNAP, sender=fail), [])


if __name__ == '__main__':
    unittest.main()

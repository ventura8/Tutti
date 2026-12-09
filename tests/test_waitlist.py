"""The dashboard's Queued list (tutti/waitlist.py, tutti/web/queue.js): everything waiting, grouped by project in priority
order, each with why it waits; an admin's actions; the page renders each item with its reason (run in node)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tutti import autopilot, backlog, config, dashboard, waitlist


class Waitlist(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        raw = {'project': {'state': os.path.join(self.tmp.name, 'state')},
               'workers': {'agy': {'kind': 'cli', 'command': ['agy', '{prompt}']}},
               'accounts': {'agy-gemini': {'worker': 'agy'}, 'agy-claude': {'worker': 'agy'}},
               'projects': {'Tutti': {'priority': 0, 'self_improve': {'autopilot_repo': 'tutti'}},
                            'Map': {'priority': 2, 'self_improve': {'autopilot_repo': 'map'}}},
               'autopilot': {'enabled': True, 'accounts': ['agy-gemini', 'agy-claude'], 'ladder': ['agy-gemini', 'agy-claude'],
                             'repos': {'tutti': {'path': self.tmp.name, 'check': 'true'}, 'map': {'path': self.tmp.name, 'check': 'true'}}}}
        self.cfg = config.normalise(raw)
        os.makedirs(self.cfg['project']['state'], exist_ok=True)
        with backlog.locked(self.cfg) as data:
            backlog.add(data, backlog.new_task('map', 'Fix the layer list'))
            backlog.add(data, backlog.new_task('tutti', 'Probe once per round'))
            backlog.add(data, backlog.new_task('tutti', 'Second Tutti task'))
        with autopilot.state_locked(self.cfg) as st:
            st['last'] = {'state': 'stopped', 'reason': 'no worker takes a task now',
                          'waiting': {'t1': 'agy-claude weekly binding until 12:55 (UTC+2)'}}

    def tearDown(self):
        self.tmp.cleanup()

    def test_items_are_grouped_by_priority_with_their_reason_and_counts(self):
        v = waitlist.view(self.cfg, running=3)
        self.assertEqual(v['header'], '3 running · 3 queued')
        self.assertEqual([g['project'] for g in v['groups']], ['Tutti', 'Map'])
        t1 = v['groups'][1]['items'][0]
        self.assertEqual(t1['why'], 'agy-claude weekly binding until 12:55 (UTC+2)')
        self.assertEqual(t1['to'], 'agy-gemini')
        self.assertEqual(v['groups'][0]['items'][0]['why'], 'no worker takes a task now')
        self.assertIn('run', t1['actions'])
        self.assertEqual(waitlist.view(self.cfg, can_act=False)['groups'][0]['items'][0]['actions'], [])   # viewers: read-only

    def test_an_admin_reorders_moves_and_cancels_and_a_bad_action_is_named(self):
        self.assertEqual(waitlist.act(self.cfg, {'kind': 'task', 'id': 't3', 'action': 'up'})[0], 200)
        self.assertEqual(waitlist.act(self.cfg, {'kind': 'task', 'id': 't1', 'action': 'move', 'to': 'agy-claude'})[0], 200)
        tutti = waitlist.view(self.cfg)['groups'][0]['items']
        self.assertEqual([i['id'] for i in tutti], ['t3', 't2'])                         # priority up
        self.assertEqual(waitlist.view(self.cfg)['groups'][1]['items'][0]['to'], 'agy-claude')
        self.assertEqual(autopilot.candidates(self.cfg, backlog.find(backlog.load(self.cfg), 't1'))[0], 'agy-claude')
        self.assertEqual(waitlist.act(self.cfg, {'kind': 'task', 'id': 't2', 'action': 'cancel'})[0], 200)
        self.assertEqual(backlog.find(backlog.load(self.cfg), 't2')['status'], 'dropped')
        code, answer = waitlist.act(self.cfg, {'kind': 'task', 'id': 't1', 'action': 'move', 'to': 'nowhere'})
        self.assertEqual(code, 400)
        self.assertIn('agy-gemini', answer['error'])
        self.assertEqual(waitlist.act(self.cfg, {'kind': 'task', 'id': 't9', 'action': 'run'})[0], 404)
        self.assertIn('/api/queue', dashboard.ADMIN_PATHS)

    def test_an_admin_sets_a_task_priority_from_the_tasks_tab(self):   # t308
        code, answer = waitlist.act(self.cfg, {'kind': 'task', 'id': 't2', 'action': 'priority', 'to': 'p1'})
        self.assertEqual((code, answer['priority']), (200, 'P1'))
        self.assertEqual(backlog.find(backlog.load(self.cfg), 't2')['priority'], 1)
        self.assertEqual(waitlist.act(self.cfg, {'kind': 'task', 'id': 't2', 'action': 'priority', 'to': 'P9'})[0], 400)
        waitlist.act(self.cfg, {'kind': 'task', 'id': 't3', 'action': 'cancel'})
        self.assertEqual(waitlist.act(self.cfg, {'kind': 'task', 'id': 't3', 'action': 'priority', 'to': 'P0'})[0], 404)

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_the_page_renders_each_queued_item_with_its_reason(self):
        with open(os.path.join(dashboard.WEB, 'queue.js'), encoding='utf8') as f:
            src = f.read()
        stub = '''
const nodes = {};
function el(tag, attrs, ...kids) { return { tag, attrs: attrs || {}, kids: kids.flat() }; }
function text(n) { return typeof n === 'string' ? n : n ? [(n.attrs || {}).text || '', ...(n.kids || []).map(text)].join(' ') : ''; }
const $ = (id) => nodes[id] || (nodes[id] = { id, textContent: '', replaceChildren(...k) { this.kids = k; } });
let TOKEN = '', refresh = async () => {}, showBanner = () => {};
'''
        state = {'autopilot': {'ladder': ['agy-gemini']}, 'queue': waitlist.view(self.cfg, running=1)}
        show = 'console.log(JSON.stringify([nodes.queued.kids.map(text).join(" "), nodes["queued-meta"].textContent]));'
        js = f'{stub}\n{src}\nrenderQueue({json.dumps(state)});\n{show}'
        out = json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True).stdout)
        self.assertIn('Waiting: agy-claude weekly binding until 12:55 (UTC+2)', out[0])
        self.assertIn('Tutti · priority 0 · 2 queued', out[0])
        self.assertIn('Run now', out[0])
        self.assertEqual(out[1], '1 running · 3 queued')

    def test_a_queued_shard_brings_its_own_facts_scrubbed_and_bounded(self):   # t237
        sh = {'status': 'queued', 'target': 'pixel9pro', 'tests': ['a', 'b'], 'env': {'X': '1'}, 'note': '',
              'command': 'run --token ghp_' + 'a' * 36, **{f'f{i:02}': i + 1 for i in range(30)}}
        items = waitlist.shard_items(self.cfg, {'projects': {'Tutti': {'shards': {'s1': sh, 's2': {'status': 'running'}}}}})
        self.assertEqual([i['id'] for i in items], ['s1'])
        facts = dict(items[0]['facts'])
        self.assertEqual((facts['Shard'], facts['Target'], facts['Tests']), ('s1', 'pixel9pro', 'a, b'))
        self.assertNotIn('Env', facts)
        self.assertNotIn('Note', facts)
        self.assertNotIn('a' * 36, facts['Command'])
        self.assertEqual(len(items[0]['facts']), waitlist.SHARD_FACTS)

    def test_a_shard_and_a_board_task_open_on_the_page(self):   # t237
        # a machine without node failed here with a bare FileNotFoundError: say what is missing instead
        self.assertTrue(shutil.which('node'), 'node (Node.js) is not installed on this machine: this page test runs queue.js in it; '
                                              'install Node.js or run the check where it is (CI has it)')
        with open(os.path.join(dashboard.WEB, 'queue.js'), encoding='utf8') as f:
            src = f.read()
        stub = ('function el(tag, attrs, ...kids) { return { tag, attrs: attrs || {}, kids: kids.flat() }; }\n'
                "function text(n) { return typeof n === 'string' ? n : n ? "
                "[(n.attrs || {}).text || '', ...(n.kids || []).map(text)].join(' ') : ''; }\n")
        shard = {'kind': 'shard', 'id': 's1', 'title': 'test shard s1', 'size': 'shard', 'to': 'pixel', 'eta': 'soon', 'why': 'idle',
                 'actions': [], 'facts': [['Shard', 's1'], ['Target', 'pixel']]}
        board = {'linked': 1, 'lanes': [{'name': 'Ready', 'items': [{'id': 't9', 'title': 'Board task', 'why': '', 'depends_on': [],
                                                                     'needed_by': [], 'group': []}]}]}
        js = (f'{stub}\n{src}\nconst row = queueItem({json.dumps(shard)}, []); const b = boardNodes({json.dumps(board)});\n'
              'const find = (n, tag) => !n || typeof n !== "object" ? null : n.tag === tag ? n\n'
              '    : (n.kids || []).map((k) => find(k, tag)).find(Boolean);\n'
              'console.log(JSON.stringify([find(row, "details") ? text(row) : null, find(b[1], "details") ? text(b[1]) : null]));')
        out = json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True).stdout)
        self.assertIn('Target pixel', out[0])
        self.assertIn('t9 · Board task', out[1])


if __name__ == '__main__':
    unittest.main()

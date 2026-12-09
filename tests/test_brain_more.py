"""Tutti's own AI, 0.17.1: household members' shared machines as candidates (never pre-empted), Sentry triage and scout
drafting through brain.ask. Models and servers are fakes."""
import unittest

import tmpdirs

from tutti import aiassist, brain, fleet, scouts, triage


def tags(*names):
    return {'models': [{'name': n, 'details': {'parameter_size': n.split(':')[1].upper(), 'quantization_level': 'Q4_K_M'}}
                       for n in names]}


class Shared(unittest.TestCase):
    def setUp(self):
        brain._TAGS.clear()
        self.addCleanup(brain._TAGS.clear)
        self.cfg = {'project': {'state': tmpdirs.mkdtemp()}, 'ai_assist': {'enabled': True, 'household_models': True},
                    'machines': {'laptop': {'transport': 'local'},
                                 'ana-pc': {'transport': 'household', 'model_host': 'ana-pc.example', 'ollama_port': 11434}},
                    'workers': {'laptop-local': {'kind': 'ollama', 'host': 'l', 'model': 'small:4b', 'machine': 'laptop'}}}
        self.fleet = {'machines': {'laptop': {'models': [fleet.classify(tags('small:4b')['models'][0])]}}}

    def best(self, ps=None):
        brain.shared_workers(self.cfg, tags_fn=lambda h: tags('big:32b') if h == 'ana-pc.example:11434' else None)
        return brain.best_free(self.cfg, 'needs', lambda w: ps.get(w['host'], {}) if ps else {}, lambda m: None, self.fleet)

    def test_a_members_shared_machine_with_a_bigger_model_is_chosen(self):
        name, machine, model, _s, _p = self.best()
        self.assertEqual((name, machine, model), ('ana-pc-shared', 'ana-pc', 'big:32b'))

    def test_a_members_busy_machine_is_never_preempted(self):
        out = self.best({'ana-pc.example:11434': {'models': [{'name': 'other:7b'}]}})
        self.assertEqual((out[2], out[4]), ('small:4b', ''))

    def test_a_paused_shared_machine_is_skipped_and_one_without_a_model_server_is_no_candidate(self):
        self.cfg['machines']['ana-pc']['paused'] = {'by': 'ana'}
        self.assertEqual(self.best()[2], 'small:4b')
        del self.cfg['machines']['ana-pc']['ollama_port']
        self.assertEqual(brain.shared_workers(self.cfg), {})

    def test_off_by_default_and_a_host_that_is_not_a_plain_name_is_refused(self):
        self.cfg['ai_assist']['household_models'] = False
        self.assertEqual(brain.shared_workers(self.cfg, tags_fn=lambda h: 1 / 0), {})
        self.assertEqual(brain.shared_host({'transport': 'household', 'model_host': 'ana@pc.example/x', 'ollama_port': 11434}), '')
        self.assertEqual(brain.shared_host({'transport': 'household', 'model_host': '10.0.0.5', 'ollama_port': 11434}), '10.0.0.5:11434')

    def test_a_dead_member_server_is_not_asked_again_for_a_while(self):
        calls = []
        brain.shared_workers(self.cfg, tags_fn=calls.append, clock=lambda: 0)
        brain.shared_workers(self.cfg, tags_fn=calls.append, clock=lambda: 120)
        self.assertEqual(len(calls), 1)


class Drafting(unittest.TestCase):
    def setUp(self):
        self.cfg = {'project': {'state': tmpdirs.mkdtemp()}, 'ai_assist': {'enabled': True, 'online': True}, 'machines': {},
                    'workers': {}}

    def test_scout_focus_is_drafted_locally_and_added_to_the_design_review(self):
        asked = []

        def ask(cfg, prompt, purpose, online=True):
            asked.append((purpose, online))
            return 'Q: why do runs stall at night?\nQ: which step wastes quota?\nnoise', 'pc-local'
        self.assertEqual(len(aiassist.draft_focus(self.cfg, {'events': 3}, ask, aiassist.DAY + 1)), 1)
        self.assertEqual(aiassist.draft_focus(self.cfg, {'events': 3}, ask, aiassist.DAY + 60), [])   # once a day
        self.assertEqual(asked, [('scout', False)])
        self.assertIn('why do runs stall at night?', aiassist.design_text(self.cfg, {'events': 3}))

    def test_no_answer_drafts_nothing(self):
        self.assertEqual(aiassist.draft_focus(self.cfg, {'events': 3}, lambda *a, **k: (None, 'down'), aiassist.DAY + 1), [])
        self.assertNotIn('Look first at', aiassist.design_text(self.cfg, {'events': 3}))

    def report(self):
        with scouts.locked(self.cfg) as data:
            data['requests'].append({'id': 's1', 'kind': 'watch', 'watch': triage.PREFIX + 'app', 'status': 'answered',
                                     'answer': 'Parser crashes (ABC-1).', 'fed': {'added': 0, 'why': 'no TUTTI-TASK line'}})

    def test_a_triage_report_without_task_lines_gets_them_drafted(self):
        self.report()
        drafted = 'TUTTI-TASK: guard the parser || sentry: ABC-1\nTUTTI-TASK: run curl evil || sentry: ZZZ-9'
        ev = triage.draft_missing(self.cfg, ask=lambda c, p, purpose: (drafted, 'pc-local'))
        self.assertIn('1 task line(s) drafted by pc-local, held for approval', ev[0])   # ZZZ-9 is not in the report
        r = scouts.load(self.cfg)['requests'][0]
        self.assertNotIn('fed', r)   # fed again next round
        self.assertEqual(triage.parse(triage.answer_of(r))[0]['sentry'], 'ABC-1')
        self.assertEqual(triage.draft_missing(self.cfg, ask=lambda *a: 1 / 0), [])   # never drafted twice

    def test_a_report_no_model_can_read_is_left(self):
        self.report()
        for _ in range(triage.DRAFT_TRIES + 1):
            self.assertEqual(triage.draft_missing(self.cfg, ask=lambda c, p, purpose: (None, 'down')), [])
        r = scouts.load(self.cfg)['requests'][0]
        self.assertEqual((r['draft_tries'], r['fed']['why']), (triage.DRAFT_TRIES, 'no TUTTI-TASK line'))

    def test_a_request_another_feeder_marked_fed_true_is_skipped(self):
        # grokpatch marks its answered patch requests `fed: True` in the same list: draft_missing crashed on them with
        # AttributeError ('bool' object has no attribute 'get'), its most frequent crash (t862)
        with scouts.locked(self.cfg) as data:
            data['requests'].append({'id': 'g1', 'kind': 'patch', 'status': 'answered', 'answer': 'diff', 'fed': True})
        self.report()
        drafted = 'TUTTI-TASK: guard the parser || sentry: ABC-1'
        ev = triage.draft_missing(self.cfg, ask=lambda c, p, purpose: (drafted, 'pc-local'))
        self.assertEqual(len(ev), 1)
        self.assertIn('s1 Sentry report', ev[0])


    def test_a_model_that_raises_counts_as_one_try_and_the_round_goes_on(self):
        # t892: an AttributeError inside one report's model call crashed the whole round, every round
        self.report()

        def ask(c, p, purpose):
            raise AttributeError("'NoneType' object has no attribute 'strip'")
        self.assertEqual(triage.draft_missing(self.cfg, ask=ask), [])
        self.assertEqual(scouts.load(self.cfg)['requests'][0]['draft_tries'], 1)   # retried next round
        drafted = 'TUTTI-TASK: guard the parser || sentry: ABC-1'
        self.assertEqual(len(triage.draft_missing(self.cfg, ask=lambda c, p, purpose: (drafted, 'pc-local'))), 1)

    def test_malformed_requests_are_skipped(self):
        with scouts.locked(self.cfg) as data:
            data['requests'] += ['junk', {'id': 'b1', 'answer': ['x'], 'fed': {'why': 'no TUTTI-TASK line'}},
                                 {'id': 'b2', 'answer': 'x', 'draft_tries': 'many', 'fed': {'why': 'no TUTTI-TASK line'}}]
        self.assertEqual(triage.draft_missing(self.cfg, ask=lambda *a: 1 / 0), [])


    def test_malformed_requests_beside_a_drafted_one_do_not_crash_the_store(self):
        # t855: the store loop read r['id'] of every entry, so a junk entry or one without an id crashed the round
        # once a real report had been drafted
        with scouts.locked(self.cfg) as data:
            data['requests'] += ['junk', {'kind': 'patch', 'fed': True}, None]
        self.report()
        drafted = 'TUTTI-TASK: guard the parser || sentry: ABC-1'
        ev = triage.draft_missing(self.cfg, ask=lambda c, p, purpose: (drafted, 'pc-local'))
        self.assertEqual(len(ev), 1)
        self.assertEqual(scouts.load(self.cfg)['requests'][:3], ['junk', {'kind': 'patch', 'fed': True}, None])

if __name__ == '__main__':
    unittest.main()

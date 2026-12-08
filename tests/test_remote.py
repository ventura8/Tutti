"""One bundled probe per machine per round (t132): the dashboard's activity and energy cards read the probe's own ssh call."""
import os
import tempfile
import unittest
from unittest import mock

from tutti import config, dashboard, energy, projects, remote

POWER = 'echo "== nvidia"\n== a\nt 1\n== b\nt 2\n== end\n'
ACTIVITY = 'W\t/home/u/p\tpython\nR\t/home/u/p\t/home/u/p\tmain\tgit@x:o/p.git\t/home/u/p/.git\n'
SUMMARY = '1 0.2 4 0 40000 - 7.5 - 30.0 0'


def fake_run(calls):
    def run(argv, **kw):
        script = argv[-1]
        calls.append(script)
        if remote.BUNDLE in script:
            out = (f'Z UTC\n{SUMMARY}\n' + (f'{remote.BUNDLE}activity\n{ACTIVITY}' if f'{remote.BUNDLE}activity' in script else '')
                   + (f'{remote.BUNDLE}power\n{POWER}' if f'{remote.BUNDLE}power' in script else ''))
        elif '== end' in script:
            out = POWER
        elif 'W\\t' in script:
            out = ACTIVITY
        else:
            out = f'Z UTC\n{SUMMARY}\n'
        return mock.Mock(returncode=0, stdout=out, stderr='')
    return run


def cfg_in(folder):
    raw = {'project': {'worktrees': folder, 'state': os.path.join(folder, 'state')},
           'machines': {'nuc': {'host': 'nuc.example', 'transport': 'ssh', 'root': '/w', 'slots': 1, 'yield_file': '~/y'},
                        'box': {'host': 'box.example', 'transport': 'ssh', 'root': '/w', 'slots': 1, 'yield_file': '~/y'}}}
    cfg = config.normalise(raw)
    cfg['_path'] = os.path.join(folder, 'tutti.config.yaml')
    return cfg


class BundledRoundTest(unittest.TestCase):
    def round(self, bundled):
        calls = []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(remote.subprocess, 'run', fake_run(calls)), \
                mock.patch.object(remote, 'ensure_master'):
            cfg = cfg_in(d)
            c = dashboard.Collector(cfg)
            probe_fn, activity_fn, power_fn = c.round_fns() if bundled else (remote.probe, projects.probe_activity,
                                                                              remote.power_readings)
            probes = {n: probe_fn(m) for n, m in cfg['machines'].items()}
            activity = projects.probe_all(cfg, activity_fn)
            power = energy.probe_all(cfg, power_fn, lambda host, path: None)
        return calls, probes, activity, power

    def test_one_ssh_call_per_machine_and_the_cards_use_its_readings(self):
        before, probes0, act0, pow0 = self.round(bundled=False)
        after, probes, act, pw = self.round(bundled=True)
        self.assertEqual(len(before), 6)   # probe, activity and power, each over its own ssh call, on both machines
        self.assertEqual(len(after), 2)    # one bundled probe per machine
        self.assertTrue(all(remote.BUNDLE in s for s in after))
        self.assertEqual(act, act0)
        self.assertEqual(pw, pow0)
        self.assertEqual(act['nuc']['repos']['/home/u/p']['branch'], 'main')
        self.assertEqual({n: (p.reachable, p.mem_gb, p.zone) for n, p in probes.items()},
                         {n: (p.reachable, p.mem_gb, p.zone) for n, p in probes0.items()})
        self.assertFalse(any(hasattr(p, 'bundled') for p in probes.values()))

    def test_an_unreachable_machine_is_not_asked_again(self):
        calls = []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(remote, 'ensure_master'), \
                mock.patch.object(remote.subprocess, 'run', side_effect=lambda a, **k: calls.append(a) or mock.Mock(
                    returncode=255, stdout='', stderr='no route')):
            cfg = cfg_in(d)
            probe_fn, activity_fn, power_fn = dashboard.Collector(cfg).round_fns()
            self.assertFalse(probe_fn(cfg['machines']['nuc']).reachable)
            self.assertIn('did not answer', activity_fn(cfg['machines']['nuc'])['error'])
            self.assertIsNone(power_fn(cfg['machines']['nuc'], ''))
            self.assertIsNone(power_fn(cfg['machines']['nuc'], ''))
        self.assertEqual(len(calls), 1)

    def test_an_injected_activity_function_keeps_its_own_call(self):
        calls = []
        with tempfile.TemporaryDirectory() as d, mock.patch.object(remote.subprocess, 'run', fake_run(calls)), \
                mock.patch.object(remote, 'ensure_master'):
            cfg = cfg_in(d)
            own = mock.Mock(return_value={'repos': {}, 'procs': [], 'gpu': None})
            probe_fn, activity_fn, _ = dashboard.Collector(cfg, activity_fn=own).round_fns()
            probe_fn(cfg['machines']['nuc'])
            self.assertEqual(activity_fn(cfg['machines']['nuc']), own.return_value)
        own.assert_called_once()
        self.assertNotIn('W\\t', calls[0])   # the probe did not read the activity it would not use

    def test_the_bundle_splits_on_its_markers_and_runs_in_bash(self):
        head, sections = remote.split_bundle(f'a\nb\n{remote.BUNDLE}activity\nx\ny\n{remote.BUNDLE}power\n== end\n')
        self.assertEqual((head, sections), ('a\nb', {'activity': 'x\ny', 'power': '== end\n'}))
        self.assertEqual(remote.split_bundle('a\nb\n'), ('a\nb\n', {}))
        m = {'name': 'here', 'transport': 'local', 'yield_file': '~/.tutti-none', 'slots': 1, 'lock_prefix': '/tmp/tutti-t132-'}
        p = remote.probe(m, bundle={'activity': True, 'power': None})
        self.assertTrue(p.reachable)
        self.assertIn('activity', p.bundled)
        self.assertNotIn('power', p.bundled)
        self.assertIsInstance(projects.parse_activity(p.bundled['activity'])['procs'], list)


if __name__ == '__main__':
    unittest.main()

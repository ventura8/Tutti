"""`tutti pr merge`: nothing is merged while a check is pending, failed or missing (t976)."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

from tutti import prmerge

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeGh:
    """gh with a list of `pr checks` answers (one per call, the last repeating) and a recorded merge."""
    def __init__(self, *answers, merge_rc=0):
        self.answers, self.calls, self.merge_rc = list(answers), [], merge_rc

    def __call__(self, args):
        self.calls.append(args)
        if args[:2] == ['pr', 'checks']:
            rows = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            pending = any(r['bucket'] == 'pending' for r in rows)
            return (8 if pending else 0), json.dumps(rows), ''
        if args[:2] == ['pr', 'merge']:
            return self.merge_rc, '', 'not mergeable' if self.merge_rc else ''
        raise AssertionError(args)

    def merged(self):
        return [c for c in self.calls if c[:2] == ['pr', 'merge']]


def rows(**buckets):
    return [{'name': n, 'bucket': b} for n, b in buckets.items()]


class Verdict(unittest.TestCase):
    def test_all_passed_or_skipped_is_ready(self):
        self.assertTrue(prmerge.verdict(rows(check='pass', CodeRabbit='skipping'))[0])

    def test_pending_failed_none_or_only_skipped_is_not_ready(self):
        for checks, part in ((rows(check='pending', sonar='pass'), 'not finished: check'), (rows(check='fail'), 'failed'),
                             (rows(check='cancel'), 'cancelled'), ([], 'no checks'), (rows(a='skipping'), 'skipped')):
            ready, why = prmerge.verdict(checks)
            self.assertFalse(ready)
            self.assertIn(part, why)


class Merge(unittest.TestCase):
    def setUp(self):
        self.said = []

    def run_merge(self, gh, **kw):
        return prmerge.merge('o/r', 7, gh, say=self.said.append, sleep=lambda s: None, **kw)

    def test_a_pending_check_is_refused_and_nothing_merges(self):
        gh = FakeGh(rows(check='pending', sonar='pass'))
        self.assertEqual(self.run_merge(gh), 3)
        self.assertEqual(gh.merged(), [])
        self.assertIn('pending is not ready', self.said[0])

    def test_a_failed_check_is_refused_even_with_wait(self):
        gh = FakeGh(rows(check='fail'))
        self.assertEqual(self.run_merge(gh, wait=True), 1)
        self.assertEqual(gh.merged(), [])

    def test_wait_merges_once_the_checks_pass_with_squash_and_auto(self):
        gh = FakeGh(rows(check='pending'), rows(check='pending'), rows(check='pass', CodeRabbit='skipping'))
        self.assertEqual(self.run_merge(gh, wait=True), 0)
        self.assertEqual(gh.merged(), [['pr', 'merge', '7', '--repo', 'o/r', '--squash', '--auto']])

    def test_wait_gives_up_at_its_timeout_without_merging(self):
        ticks = iter(range(0, 10_000, 100))
        gh = FakeGh(rows(check='pending'))
        rc = prmerge.merge('o/r', 7, gh, wait=True, timeout_s=250, say=self.said.append, sleep=lambda s: None,
                           clock=lambda: next(ticks))
        self.assertEqual((rc, gh.merged()), (3, []))

    def test_a_refused_merge_is_reported(self):
        gh = FakeGh(rows(check='pass'), merge_rc=1)
        self.assertEqual(self.run_merge(gh), 1)
        self.assertIn('not mergeable', self.said[-1])


FAKE_GH = '''#!/bin/sh
echo "$*" >> "$GH_LOG"
case "$1 $2" in
  "pr checks") printf '%s' "$GH_CHECKS"; [ "$GH_PENDING" = 1 ] && exit 8; exit 0 ;;
  "pr merge") exit 0 ;;
esac
exit 1
'''


class Cli(unittest.TestCase):
    """The command itself, with a fake `gh` first on PATH."""
    def run_cli(self, checks, pending):
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, 'gh')
            with open(gh, 'w', encoding='utf8') as f:
                f.write(FAKE_GH)
            os.chmod(gh, stat.S_IRWXU)
            log = os.path.join(tmp, 'gh.log')
            env = {**os.environ, 'PATH': tmp + os.pathsep + os.environ['PATH'], 'GH_LOG': log, 'GH_CHECKS': json.dumps(checks),
                   'GH_PENDING': '1' if pending else '0', 'HOME': tmp, 'XDG_CONFIG_HOME': os.path.join(tmp, 'xdg')}
            r = subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'tutti'), '--config',
                                os.path.join(ROOT, 'tutti.config.example.yaml'), 'pr', 'merge', '7', '--repo', 'o/r'],
                               capture_output=True, text=True, env=env, timeout=120)
            with open(log, encoding='utf8') as f:
                return r.returncode, r.stdout + r.stderr, f.read()

    def test_pending_exits_3_and_never_calls_merge(self):
        rc, out, calls = self.run_cli(rows(check='pending'), True)
        self.assertEqual(rc, 3, out)
        self.assertNotIn('pr merge', calls)

    def test_passed_checks_merge_with_squash_and_auto(self):
        rc, out, calls = self.run_cli(rows(check='pass'), False)
        self.assertEqual(rc, 0, out)
        self.assertIn('pr merge 7 --repo o/r --squash --auto', calls)


if __name__ == '__main__':
    unittest.main()

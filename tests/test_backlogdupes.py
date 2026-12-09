"""Near-duplicate backlog tasks (tutti/backlogdupes.py): one change filed twice in other words is noted on the open task,
and `tutti backlog dedupe --dry-run` lists likely groups without closing any."""
import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace

from tutti import backlog, backlogdupes, cli

T925 = 'Read agy quota via `agy usage --json` (fall back to `agy -p "/usage"` on versions below 1.5.22) instead of any manual reading'
T928 = ('Read agy quota from `agy usage --json` instead of parsing `-p "/usage"` or the TUI, and fall back to the old path when '
        'the subcommand is missing')


def task(title, repo='tutti', status='queued', scope=(), tid=None):
    t = backlog.new_task(repo, title, scope=scope)
    t['status'] = status
    if tid:
        t['id'] = tid
    return t


class NearTest(unittest.TestCase):
    def test_the_same_change_in_other_words(self):
        self.assertTrue(backlogdupes.near(task(T925), task(T928)))
        self.assertTrue(backlogdupes.near(task('Reduce wasted quota by "agy"'), task('Reduce wasted quota for `agy`')))

    def test_one_template_filled_twice_is_two_tasks(self):
        pairs = (('Raise the coverage of tutti/web/a11y.js (0 %) to the 90 % bar',
                  'Raise the coverage of tutti/web/app.js (0 %) to the 90 % bar'),
                 ('Dependency update: Bump ruff from 0.17.3 to 0.17.6 (#81)', 'Dependency update: Bump pylint from 4.1.3 to 4.1.5 (#84)'),
                 ('Address the grok review of #2499 (3 findings)', 'Address the grok review of #2222 (3 findings)'),
                 ('The work-queue job tutti-check fails on d255784: FAILED (failures=4, errors=2)',
                  'The work-queue job tutti-check fails on 04bf7b0: FAILED (failures=3)'),
                 ('Find and fix why `tutti dispatch build` fails (58 of 58 runs)',
                  'Find and fix why `tutti dispatch run` fails (3 of 3 runs)'))
        for a, b in pairs:
            with self.subTest(a=a):
                self.assertFalse(backlogdupes.near(task(a), task(b)))

    def test_other_repo_or_disjoint_scope_is_another_task(self):
        self.assertFalse(backlogdupes.near(task(T925), task(T928, repo='map')))
        self.assertFalse(backlogdupes.near(task(T925, scope=['tutti/readers.py']), task(T928, scope=['tutti/cli.py'])))
        self.assertTrue(backlogdupes.near(task(T925, scope=['tutti/readers.py']), task(T928, scope=['tutti/readers.py'])))

    def test_filing_is_stricter_than_the_report(self):
        a, b = task('Find and fix why `tutti <other> <other>` fails'), task('Find and fix why `tutti run <other>` fails')
        self.assertTrue(backlogdupes.near(a, b))
        self.assertFalse(backlogdupes.near(a, b, strict=True))


class AddTest(unittest.TestCase):
    def test_a_near_duplicate_is_noted_on_the_open_task(self):
        data = {'next': 1, 'tasks': []}
        first, added = backlog.add(data, task(T925))
        again, added_again = backlog.add(data, {**task(T928), 'source': 'insight'})
        self.assertTrue(added)
        self.assertFalse(added_again)
        self.assertIs(again, first)
        self.assertEqual(len(data['tasks']), 1)
        self.assertIn('Also filed as "Read agy quota from', first['notes'][-1])
        self.assertIn('(insight)', first['notes'][-1])
        backlog.add(data, task(T928))
        self.assertEqual(sum('Also filed as' in n for n in first['notes']), 1)   # noted once per title

    def test_a_done_task_is_never_a_match(self):
        data = {'next': 1, 'tasks': []}
        first, _ = backlog.add(data, task(T925))
        first['status'] = 'done'
        _, added = backlog.add(data, task(T928))
        self.assertTrue(added)


class DedupeReportTest(unittest.TestCase):
    def test_groups_are_listed_and_nothing_changes(self):
        tasks = [task(T925, tid='t1'), task('Raise the coverage of a.ts', tid='t2'), task(T928, tid='t3'),
                 task(T928, status='done', tid='t4')]
        self.assertEqual(backlogdupes.groups(tasks), [['t1', 't3']])
        data = {'next': 5, 'tasks': tasks}
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli.backlog_dedupe(data, SimpleNamespace(dry_run=True))
        self.assertEqual(rc, 0)
        self.assertIn('2 look like one change (keep t1)', out.getvalue())
        self.assertIn('1 likely duplicate group(s)', out.getvalue())
        self.assertEqual([t['status'] for t in tasks], ['queued', 'queued', 'queued', 'done'])

    def test_without_dry_run_it_refuses(self):
        self.assertEqual(cli.backlog_dedupe({'next': 1, 'tasks': []}, SimpleNamespace(dry_run=False)), 2)


if __name__ == '__main__':
    unittest.main()

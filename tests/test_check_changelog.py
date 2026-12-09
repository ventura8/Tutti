"""scripts/check-changelog.sh: CHANGELOG.md gains lines only in a release; entries go in changelog.d/."""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CheckChangelog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        os.makedirs(os.path.join(self.repo, 'scripts'))
        os.makedirs(os.path.join(self.repo, 'tutti'))
        shutil.copy(os.path.join(ROOT, 'scripts', 'check-changelog.sh'), os.path.join(self.repo, 'scripts'))
        self.write('CHANGELOG.md', '# Changelog\n\n## Unreleased\n\n- old entry (t1).\n')
        self.write('tutti/__init__.py', "__version__ = '0.1.0'\n")
        self.git('init', '-q')
        self.git('add', '-A')
        self.git('-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'base')
        self.base = self.git('rev-parse', 'HEAD').strip()

    def write(self, name, text):
        with open(os.path.join(self.repo, name), 'w', encoding='utf8') as f:
            f.write(text)

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout

    def check(self):
        env = {k: v for k, v in os.environ.items() if k != 'GITHUB_BASE_REF'}
        return subprocess.run(['bash', 'scripts/check-changelog.sh', self.base], cwd=self.repo, capture_output=True, text=True,
                              env=env)

    def test_an_entry_added_to_changelog_fails_with_the_fix(self):
        self.write('CHANGELOG.md', '# Changelog\n\n## Unreleased\n\n- new entry (t2).\n- old entry (t1).\n')
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn('changelog.d/', r.stderr)

    def test_moving_entries_out_and_a_release_pass(self):
        self.write('CHANGELOG.md', '# Changelog\n\n## Unreleased\n')
        self.assertEqual(self.check().returncode, 0)   # only removed lines
        self.write('CHANGELOG.md', '# Changelog\n\n## 0.1.1\n\n- new entry (t2).\n')
        self.write('tutti/__init__.py', "__version__ = '0.1.1'\n")
        self.assertEqual(self.check().returncode, 0)   # a release bumps the version


if __name__ == '__main__':
    unittest.main()

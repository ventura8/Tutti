"""The tagline (owner, 2026-11-17, t284) stays in README, docs/index.md, the dashboard's title and the PWA manifest."""
import html
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAGLINE = "Tutti \u2014 the household's delegator: every agent and device, working together."


def read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf8') as f:
        return f.read()


class Tagline(unittest.TestCase):
    def test_readme_and_docs_index_open_with_it(self):
        for rel in ('README.md', 'docs/index.md'):
            self.assertIn(TAGLINE, '\n'.join(read(rel).splitlines()[:4]), rel)

    def test_the_dashboard_and_the_pwa_carry_it(self):
        page = html.unescape(read('tutti/web/index.html'))
        self.assertIn("<title>Tutti \u2014 the household's delegator</title>", page)
        self.assertIn(TAGLINE, page)
        self.assertEqual(json.loads(read('tutti/web/manifest.webmanifest'))['description'], TAGLINE)


if __name__ == '__main__':
    unittest.main()

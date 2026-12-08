"""Run the generated tutti/web/helper-bookmarklet.js with the browser interactions captured."""
import json
import shutil
import subprocess
import unittest
from urllib.parse import unquote

from tutti import helper

ORIGIN = 'https://dashboard.example'
TARGETS = [{'account': 'primary', 'label': 'Plan'}, {'account': 'secondary', 'label': 'Extra'}]


@unittest.skipUnless(shutil.which('node'), 'node is required to run the bookmarklet')
class HelperBookmarklet(unittest.TestCase):
    def click(self, page):
        href = helper.bookmarklet(TARGETS, 'fixture', ORIGIN)
        scheme, script = href.split(':', 1)
        self.assertEqual(scheme, 'javascript')
        harness = """
            const document = {body: {innerText: process.argv[1]}};
            const location = new URL('https://provider.example/usage?filter=all');
            const alerts = [], opened = [];
            const alert = message => alerts.push(message);
            const window = {open: (url, name) => opened.push([url, name])};
        """
        result = subprocess.run(['node', '-e', harness + unquote(script) + '\nconsole.log(JSON.stringify({alerts, opened}));', page],
                                capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    def fragment(self, result):
        [(url, name)] = result['opened']
        destination, fragment = url.split('#reading=')
        self.assertEqual((destination, name), (ORIGIN + '/', 'tutti-dashboard'))
        return json.loads(unquote(fragment))

    def test_reads_both_meters_into_the_dashboard_fragment(self):
        result = self.click('Plan\n25% used\nExtra\n14% used')
        self.assertEqual(result['alerts'], [])
        self.assertEqual(self.fragment(result), {
            'key': 'fixture', 'account': 'primary', 'page': 'provider.example/usage',
            'readings': [
                {'account': 'primary', 'used': 25, 'resets': None, 'note': 'read from provider.example/usage (Plan)'},
                {'account': 'secondary', 'used': 14, 'resets': None, 'note': 'read from provider.example/usage (Extra)'},
            ],
        })

    def test_empty_page_warns_without_opening_the_dashboard(self):
        result = self.click('')
        self.assertEqual(result['opened'], [])
        [warning] = result['alerts']
        self.assertIn('still loading', warning)

    def test_missing_meter_is_named_and_available_reading_is_preserved(self):
        result = self.click('Plan\n25% used')
        [warning] = result['alerts']
        self.assertIn('Extra', warning)
        readings = self.fragment(result)['readings']
        self.assertEqual([(r['account'], r['used']) for r in readings], [('primary', 25)])

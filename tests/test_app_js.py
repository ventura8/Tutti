"""Exercise link rendering in tutti/web/app.js without starting the dashboard poller."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / 'tutti' / 'web' / 'app.js'
RENDER_LINK = """
const fs = require('fs');
const vm = require('vm');
const document = {
    querySelector() { return null; },
    addEventListener() {},
    createElement() {
        return {attrs: {}, setAttribute(name, value) { this.attrs[name] = value; }};
    }
};
const page = vm.createContext({document});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), page, {filename: process.argv[1]});
console.log(JSON.stringify(page.el('a', {href: process.argv[2]}).attrs));
"""


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class DashboardLinks(unittest.TestCase):
    def rendered_attributes(self, href):
        result = subprocess.run(['node', '-e', RENDER_LINK, str(APP), href], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_https_link_keeps_its_query_and_fragment(self):
        href = 'https://dashboard.example/jobs?id=12#report'
        self.assertEqual(self.rendered_attributes(href), {'href': href})

    def test_disallowed_scheme_renders_an_inert_link(self):
        self.assertEqual(self.rendered_attributes('data:text/plain,example'), {'href': '#'})


INSTALL_LINK = """
const fs = require('fs');
const vm = require('vm');
const document = {querySelector() { return null; }, addEventListener() {}, createElement() { return {}; }};
const page = vm.createContext({document});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), page, {filename: process.argv[1]});
const [secure, origin, here] = JSON.parse(process.argv[2]);
console.log(JSON.stringify(page.httpsInstallLink(secure, origin, here)));
"""


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class HttpsInstallLink(unittest.TestCase):
    """t274: a plain http page links to the private https name to install the app; nothing on https or a bad origin."""

    def link(self, secure, origin, here='/'):
        args = json.dumps([secure, origin, here])
        result = subprocess.run(['node', '-e', INSTALL_LINK, str(APP), args], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_a_plain_http_page_links_to_the_https_origin(self):
        self.assertEqual(self.link(False, 'https://nuc.tail1234.ts.net', '/'), 'https://nuc.tail1234.ts.net/')
        self.assertEqual(self.link(False, 'https://nuc.lan:8443', '/x'), 'https://nuc.lan:8443/x')

    def test_hidden_on_a_secure_page(self):
        self.assertEqual(self.link(True, 'https://nuc.tail1234.ts.net'), '')

    def test_invalid_origins_give_no_link(self):
        for bad in ('', 'http://192.168.1.33:4777', 'javascript:alert(1)', 'https://host/path', 'https://'):
            self.assertEqual(self.link(False, bad), '', bad)

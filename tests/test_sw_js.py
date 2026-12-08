"""Exercise the dashboard service worker's release cache through its lifecycle events."""
import shutil
import subprocess
import unittest
from pathlib import Path

WORKER = Path(__file__).resolve().parents[1] / 'tutti' / 'web' / 'sw.js'
HARNESS = """
const assert = require('node:assert/strict');
const handlers = {};
const self = {addEventListener(type, handler) { handlers[type] = handler; }};
async function dispatch(type) {
    let lifetime;
    handlers[type]({waitUntil(promise) { lifetime = promise; }});
    assert.ok(lifetime, type + ' must extend the event lifetime');
    await lifetime;
}
"""


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class ServiceWorkerTest(unittest.TestCase):
    def run_worker(self, scenario):
        source = WORKER.read_text(encoding='utf-8').replace('__TUTTI_VERSION__', '1.2.3')
        script = HARNESS + source + '\n(async () => {\n' + scenario + '\n})().catch(err => { console.error(err); process.exitCode = 1; });'
        result = subprocess.run(['node', '-'], input=script, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_install_precaches_versioned_shell_before_takeover(self):
        self.run_worker("""
            const calls = [];
            globalThis.caches = {open: async name => {
                calls.push(name);
                return {addAll: async assets => {
                    assert.ok(assets.includes('app.js?v=1.2.3'));
                    assert.ok(assets.includes('app.css?v=1.2.3'));
                    assert.ok(!assets.includes('index.html'));
                    calls.push('cached');
                }};
            }};
            self.skipWaiting = () => calls.push('takeover');
            await dispatch('install');
            assert.deepEqual(calls, ['tutti-shell-1.2.3', 'cached', 'takeover']);
        """)

    def test_failed_precache_rejects_install_without_takeover(self):
        self.run_worker("""
            const failure = new Error('asset unavailable');
            globalThis.caches = {open: async () => ({addAll: async () => { throw failure; }})};
            let takeovers = 0;
            self.skipWaiting = () => takeovers++;
            await assert.rejects(dispatch('install'), err => err === failure);
            assert.equal(takeovers, 0);
        """)

    def test_activate_keeps_current_cache_and_removes_previous_release(self):
        self.run_worker("""
            const names = new Set(['tutti-shell-1.2.2', 'tutti-shell-1.2.3']);
            globalThis.caches = {keys: async () => [...names], delete: async name => names.delete(name)};
            let claimed;
            self.clients = {claim() { claimed = [...names]; }};
            await dispatch('activate');
            assert.deepEqual(claimed, ['tutti-shell-1.2.3']);
        """)

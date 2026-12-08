"""Exercise the event handlers in tutti/web/a11y.js under Node."""
import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'tutti/web/a11y.js'
HARNESS = """
const assert = require('node:assert/strict');
const handlers = {};
global.document = {
    addEventListener(type, handler) { handlers[type] = handler; }
};
require(process.argv[1]);
"""

FIELD = """
const attributes = new Map([['aria-describedby', 'hint']]);
const messages = [];
document.getElementById = id => messages.find(node => node.id === id);
document.createElement = () => ({setAttribute(name, value) { this[name] = value; }});
const field = {
    id: 'quantity',
    min: '1',
    max: '5',
    validity: {rangeOverflow: true, valid: false},
    closest: () => null,
    after: node => messages.push(node),
    matches: selector => selector.split(', ').includes('input'),
    checkValidity() { return this.validity.valid; },
    setAttribute: (name, value) => attributes.set(name, value),
    getAttribute: name => attributes.get(name),
    removeAttribute: name => attributes.delete(name)
};
handlers.invalid({target: field});
"""


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AccessibilityTests(unittest.TestCase):
    def run_script(self, scenario):
        result = subprocess.run(['node', '-e', HARNESS + scenario, str(SCRIPT)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_invalid_input_keeps_one_linked_alert(self):
        self.run_script(FIELD + """
            handlers.invalid({target: field});
            handlers.input({target: field});
            assert.equal(messages.length, 1);
            assert.equal(messages[0].role, 'alert');
            assert.equal(messages[0].id, 'quantity-error');
            assert.equal(messages[0].textContent, 'Enter a number from 1 to 5.');
            assert.equal(attributes.get('aria-invalid'), 'true');
            assert.equal(attributes.get('aria-describedby'), 'hint quantity-error');
        """)

    def test_corrected_input_clears_the_alert(self):
        self.run_script(FIELD + """
            field.validity = {valid: true};
            handlers.input({target: field});
            assert.equal(attributes.has('aria-invalid'), false);
            assert.equal(messages[0].textContent, '');
        """)

    def test_only_escape_closes_disclosure_and_focuses_summary(self):
        self.run_script("""
            let focused = false;
            const summary = {focus() { focused = true; }};
            const disclosure = {
                open: true,
                querySelector: selector => selector === ':scope > summary' ? summary : null
            };
            document.activeElement = {closest: selector => selector === 'details[open]' ? disclosure : null};
            handlers.keydown({key: 'Enter'});
            assert.equal(disclosure.open, true);
            assert.equal(focused, false);
            handlers.keydown({key: 'Escape'});
            assert.equal(disclosure.open, false);
            assert.equal(focused, true);
        """)

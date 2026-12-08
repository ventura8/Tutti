"""Browser tests fail with a clear install message when Playwright or axe-core is missing (never skip)."""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

E2E_DIR = Path(__file__).resolve().parent / 'e2e'
TEST_UI = E2E_DIR / 'test_ui.py'


def _load_test_ui():
    spec = importlib.util.spec_from_file_location('tutti_test_ui_probe', TEST_UI)
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, 'path', [str(E2E_DIR), *sys.path]):
        spec.loader.exec_module(mod)
    return mod


class BrowserDepsTest(unittest.TestCase):
    def test_missing_playwright_raises_clear_install_error(self):
        real_import = importlib.import_module

        def fail_playwright(name, package=None):
            if name == 'axe_playwright_python':
                return mock.MagicMock()
            if name == 'playwright.sync_api':
                raise ModuleNotFoundError("No module named 'playwright'", name='playwright')
            return real_import(name, package)

        with mock.patch('importlib.import_module', side_effect=fail_playwright):
            with self.assertRaises(RuntimeError) as ctx:
                _load_test_ui()
        msg = str(ctx.exception)
        self.assertIn('playwright', msg)
        self.assertIn(sys.executable, msg)
        self.assertIn('requirements-dev.txt', msg)
        self.assertIn('playwright install', msg)

    def test_present_deps_return_axe_and_sync_playwright(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'axe.min.js').write_text('// axe', encoding='utf8')
            fake_axe = mock.MagicMock(__file__=str(Path(folder) / '__init__.py'))
            fake_pw = mock.MagicMock()
            real_import = importlib.import_module

            def fake_import(name, package=None):
                if name == 'axe_playwright_python':
                    return fake_axe
                if name == 'playwright.sync_api':
                    return fake_pw
                return real_import(name, package)

            with mock.patch('importlib.import_module', side_effect=fake_import):
                mod = _load_test_ui()
        self.assertIs(mod.axe_playwright_python, fake_axe)
        self.assertIs(mod.sync_playwright, fake_pw.sync_playwright)

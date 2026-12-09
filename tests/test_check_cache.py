"""scripts/check.sh uses a private per-user cache directory and never falls back to a fixed /tmp path."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'check.sh'


class CheckCacheDirTest(unittest.TestCase):
    def _run_check_venv_probe(self, extra_env):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            log = root / 'venv.log'
            fake = root / 'python3'
            probe = (
                'import os, pathlib, sys; '
                'p = pathlib.Path(sys.argv[1]); c = p.parent.parent; '
                "m = f'{os.stat(c).st_mode & 0o777:03o}' if c.exists() else 'missing'; "
                "pathlib.Path(sys.argv[2]).write_text(f'{p}\\n{m}\\n')"
            )
            fake.write_text(
                '#!/bin/sh\n'
                'if [ "$1" = -m ] && [ "$2" = venv ]; then\n'
                f'  "{sys.executable}" -c "{probe}" "$3" "{log}"\n'
                '  exit 42\n'
                'fi\n'
                'exit 1\n'
            )
            fake.chmod(0o755)
            env = {'PATH': f'{root}:/usr/bin:/bin', 'TMPDIR': folder}
            env.update(extra_env)
            result = subprocess.run(['bash', str(SCRIPT)], env=env, capture_output=True, text=True, timeout=15, check=False)
            self.assertEqual(result.returncode, 42, result.stderr)
            venv_path, mode = log.read_text().splitlines()
            cache_root = Path(venv_path).parent.parent
            return Path(venv_path), mode, cache_root.exists()

    def test_uses_xdg_cache_home_when_set(self):
        with tempfile.TemporaryDirectory() as xdg:
            venv_path, _mode, _exists = self._run_check_venv_probe({'XDG_CACHE_HOME': xdg})
            self.assertEqual(venv_path, Path(xdg) / 'tutti' / 'check-venv')

    def test_uses_home_cache_when_xdg_unset(self):
        with tempfile.TemporaryDirectory() as home:
            venv_path, _mode, _exists = self._run_check_venv_probe({'HOME': home})
            self.assertEqual(venv_path, Path(home) / '.cache' / 'tutti' / 'check-venv')

    def test_unset_home_uses_private_mkdtemp_cache(self):
        first_venv, first_mode, first_exists = self._run_check_venv_probe({})
        second_venv, second_mode, second_exists = self._run_check_venv_probe({})
        self.assertEqual(first_mode, '700')
        self.assertEqual(second_mode, '700')
        self.assertNotEqual(first_venv, Path('/tmp/.cache/tutti/check-venv'))
        self.assertNotEqual(first_venv.parent.parent, second_venv.parent.parent)
        self.assertFalse(first_exists)
        self.assertFalse(second_exists)

"""A FileNotFoundError that reaches the command line is a clear line, not a crash (t459)."""
import contextlib
import io
import os
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

from tutti import cli

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tutti.config.example.yaml')


def run_with(fn):
    a = SimpleNamespace(fn=fn, cmd='machines', config=EXAMPLE, action=None)
    out = io.StringIO()
    with mock.patch.object(cli, 'parse', return_value=a), mock.patch.object(cli, 'writes_state', return_value=False), \
            mock.patch.object(cli.telemetry, 'record'), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = cli.main(['machines'])
    return rc, out.getvalue()


class MissingProgram(unittest.TestCase):
    def test_a_program_that_is_not_installed_is_named_with_the_fix(self):
        def fn(cfg, a):
            subprocess.run(['tutti-no-such-program-t459'], check=False)
        rc, out = run_with(fn)
        self.assertEqual(rc, 127)
        self.assertIn('the program tutti-no-such-program-t459 was not found', out)
        self.assertIn('add its folder to PATH', out)

    def test_a_missing_file_is_named_and_is_not_taken_for_a_program(self):
        def fn(cfg, a):
            with open('/nonexistent-t459/file.txt', encoding='utf8'):
                pass
        rc, out = run_with(fn)
        self.assertEqual(rc, 1)
        self.assertIn('the file /nonexistent-t459/file.txt does not exist', out)


if __name__ == '__main__':
    unittest.main()

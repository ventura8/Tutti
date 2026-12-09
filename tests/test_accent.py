"""t202: the TUI follows the desktop's accent colour (GNOME, KDE, macOS, Windows, TUTTI_ACCENT), made readable on the
terminal's background, with GNOME blue when nothing answers; and a pty-driven run of the real TUI at 80x24."""
import os
import pty
import select
import subprocess
import sys
import time
import unittest
from unittest import mock

from tutti import accent


class Parse(unittest.TestCase):
    def test_hex_csv_and_gnome_names(self):
        self.assertEqual(accent.parse('#3584e4'), (53, 132, 228))
        self.assertEqual(accent.parse("'purple'"), (145, 65, 172))
        self.assertEqual(accent.parse('10, 20, 300'), (10, 20, 255))
        self.assertIsNone(accent.parse('not a colour'))
        self.assertIsNone(accent.parse(''))


class Detect(unittest.TestCase):
    def test_env_wins(self):
        self.assertEqual(accent.detect({'TUTTI_ACCENT': 'red'}, 'linux'), (230, 45, 66))

    def test_gnome_then_kde_then_default(self):
        with mock.patch.object(accent, '_gnome', return_value=None), mock.patch.object(accent, '_kde', return_value=(1, 2, 3)):
            self.assertEqual(accent.detect({}, 'linux'), (1, 2, 3))
        with mock.patch.object(accent, '_gnome', return_value=None), mock.patch.object(accent, '_kde', return_value=None):
            self.assertEqual(accent.detect({}, 'linux'), accent.DEFAULT)

    def test_gnome_reads_gsettings(self):
        with mock.patch.object(accent.shutil, 'which', return_value='/usr/bin/gsettings'), \
                mock.patch.object(accent, '_out', return_value="'teal'"):
            self.assertEqual(accent._gnome(), (33, 144, 164))

    def test_kde_reads_kdeglobals(self):
        with mock.patch.object(accent.shutil, 'which', side_effect=lambda n: '/usr/bin/kreadconfig6' if n == 'kreadconfig6' else None), \
                mock.patch.object(accent, '_out', return_value='61,174,233'):
            self.assertEqual(accent._kde(), (61, 174, 233))

    def test_macos_absent_key_is_blue(self):
        with mock.patch.object(accent.shutil, 'which', return_value='/usr/bin/defaults'), \
                mock.patch.object(accent, '_out', return_value=''):
            self.assertEqual(accent.detect({}, 'darwin'), (0, 122, 255))
        with mock.patch.object(accent.shutil, 'which', return_value='/usr/bin/defaults'), \
                mock.patch.object(accent, '_out', return_value='3'):
            self.assertEqual(accent._macos(), (98, 186, 70))

    def test_windows_without_winreg_falls_back(self):
        if sys.platform != 'win32':
            self.assertIsNone(accent._windows())
        with mock.patch.object(accent, '_windows', return_value=None):
            self.assertEqual(accent.detect({}, 'win32'), accent.DEFAULT)

    def test_a_missing_or_slow_tool_answers_nothing(self):
        with mock.patch.object(accent.subprocess, 'run', side_effect=subprocess.TimeoutExpired('x', 1)):
            self.assertEqual(accent._out(['x']), '')
        with mock.patch.object(accent.subprocess, 'run', side_effect=OSError):
            self.assertEqual(accent._out(['x']), '')


class Readable(unittest.TestCase):
    def test_dark_accent_is_lightened_on_dark_and_darkened_on_light(self):
        navy = (0, 0, 80)
        self.assertGreaterEqual(accent.contrast(accent.readable(navy, (0, 0, 0)), (0, 0, 0)), 4.5)
        yellow = (255, 230, 0)
        self.assertGreaterEqual(accent.contrast(accent.readable(yellow, (255, 255, 255)), (255, 255, 255)), 4.5)

    def test_background_from_colorfgbg(self):
        self.assertEqual(accent.background({'COLORFGBG': '0;15'}), (255, 255, 255))
        self.assertEqual(accent.background({'COLORFGBG': '15;0'}), (0, 0, 0))
        self.assertEqual(accent.background({}), (0, 0, 0))

    def test_terminal_colour_256_and_basic(self):
        env = {'TUTTI_ACCENT': '#3584e4'}
        self.assertTrue(16 <= accent.terminal_colour(256, env) <= 231)
        basic = accent.terminal_colour(8, env)
        self.assertIn(basic, range(8))
        self.assertGreaterEqual(accent.contrast(accent.BASIC[basic], (0, 0, 0)), 3)
        self.assertNotEqual(accent.terminal_colour(8, {'TUTTI_ACCENT': '#000010', 'COLORFGBG': '15;0'}), 0)

    def test_cube_and_basic_mapping(self):
        self.assertEqual(accent.to_256((0, 0, 0)), 16)
        self.assertEqual(accent.to_256((255, 255, 255)), 231)
        self.assertEqual(accent.to_basic((200, 0, 0)), 1)


@unittest.skipUnless(sys.platform.startswith('linux'), 'pty run needs Linux')
class PtyRun(unittest.TestCase):
    """The real `tutti tui` in a pseudo-terminal at 80x24: it draws, shows the views and the keys, and q quits."""

    def test_draws_and_quits_at_80x24(self):
        import fcntl
        import struct
        import termios
        pid, fd = pty.fork()
        if pid == 0:
            os.environ.update({'TERM': 'xterm-256color', 'TUTTI_ACCENT': 'green', 'COLUMNS': '80', 'LINES': '24'})
            code = ('from unittest import mock\nfrom tutti import tuicmd\nimport argparse, curses\n'
                    "a = argparse.Namespace(view='overview', plain=False, status=None, width=None)\n"
                    "raise SystemExit(tuicmd.cmd_tui({}, a, load_fn=lambda cfg: {'summary': {}}))\n")
            os.execvp(sys.executable, [sys.executable, '-c', code])
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
        seen, deadline = b'', time.monotonic() + 15
        while time.monotonic() < deadline and b'Overview' not in seen:
            r, _, _ = select.select([fd], [], [], 0.5)
            if r:
                try:
                    seen += os.read(fd, 65536)
                except OSError:
                    break
        os.write(fd, b'q')
        end = time.monotonic() + 10
        status = None
        while time.monotonic() < end:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                break
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                try:
                    os.read(fd, 65536)
                except OSError:
                    pass
        else:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
            self.fail('the TUI did not quit on q')
        os.close(fd)
        self.assertEqual(os.waitstatus_to_exitcode(status), 0)
        self.assertIn(b'Overview', seen)

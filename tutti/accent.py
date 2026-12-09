"""The desktop's accent colour for the terminal UI (t202): GNOME, KDE, macOS or Windows, with a contrast-safe fallback.

Order: `TUTTI_ACCENT` (`#rrggbb`, `r,g,b` or a GNOME name) -> the desktop's own setting -> GNOME blue. The colour is then
made readable on the terminal's background (WCAG AA 4.5:1; the background comes from `COLORFGBG`, dark when unknown) and
mapped to the nearest colour the terminal has (256-colour cube or the 8 basic colours). Every reader is best-effort with a
short timeout: a missing tool or a slow desktop never delays the TUI. Adapted from asus-zenbook-linux-tools'
`asus_install_selection_accent.py`."""
import os
import re
import shutil
import subprocess
import sys

DEFAULT = (53, 132, 228)   # GNOME blue #3584e4
GNOME = {'blue': '#3584e4', 'teal': '#2190a4', 'green': '#3a944a', 'yellow': '#c88800', 'orange': '#ed5b00',
         'red': '#e62d42', 'pink': '#d56199', 'purple': '#9141ac', 'slate': '#6f8396'}
# macOS AppleAccentColor -> the system colour (absent key = blue; -1 = graphite)
MACOS = {'-1': '#8c8c8c', '0': '#ff5257', '1': '#f7821b', '2': '#ffc600', '3': '#62ba46', '4': '#007aff',
         '5': '#a550a7', '6': '#f74f9e'}
BASIC = ((0, 0, 0), (205, 0, 0), (0, 205, 0), (205, 205, 0), (0, 0, 238), (205, 0, 205), (0, 205, 205), (229, 229, 229))
_HEX = re.compile(r'^#?([0-9a-fA-F]{6})$')
_CSV = re.compile(r'^(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})$')


def parse(text):
    """`#rrggbb`, `rrggbb`, `r,g,b` or a GNOME accent name -> (r, g, b), else None."""
    t = (text or '').strip().strip('\'"').lower()
    if t in GNOME:
        t = GNOME[t]
    m = _HEX.match(t)
    if m:
        h = m.group(1)
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    m = _CSV.match(t)
    return tuple(min(255, int(v)) for v in m.groups()) if m else None


def _out(argv):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=1.5, stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return p.stdout.strip() if p.returncode == 0 else ''


def _gnome():
    if not shutil.which('gsettings'):
        return None
    return parse(_out(['gsettings', 'get', 'org.gnome.desktop.interface', 'accent-color']))


def _kde():
    tool = shutil.which('kreadconfig6') or shutil.which('kreadconfig5')
    return parse(_out([tool, '--file', 'kdeglobals', '--group', 'General', '--key', 'AccentColor'])) if tool else None


def _macos():
    if not shutil.which('defaults'):
        return None
    return parse(MACOS.get(_out(['defaults', 'read', '-g', 'AppleAccentColor']) or '4', MACOS['4']))


def _windows():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\DWM') as k:
            v = int(winreg.QueryValueEx(k, 'AccentColor')[0])   # 0xAABBGGRR
    except (ImportError, OSError, ValueError):
        return None
    return v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF


def detect(env=None, platform=None):
    """The OS accent as (r, g, b); DEFAULT when nothing answers."""
    env = os.environ if env is None else env
    found = parse(env.get('TUTTI_ACCENT', ''))
    if found:
        return found
    platform = platform or sys.platform
    readers = {'darwin': (_macos,), 'win32': (_windows,)}.get(platform, (_gnome, _kde))
    for read in readers:
        found = read()
        if found:
            return found
    return DEFAULT


def luminance(rgb):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def background(env=None):
    """The terminal's background from COLORFGBG ('15;0' = light text on dark); dark when unknown."""
    env = os.environ if env is None else env
    bg = (env.get('COLORFGBG') or '').split(';')[-1]
    light = bg.isdigit() and int(bg) in (7, 15)
    return (255, 255, 255) if light else (0, 0, 0)


def readable(rgb, bg=(0, 0, 0), ratio=4.5):
    """Lighten (on dark) or darken (on light) the colour until it reaches the contrast ratio on bg."""
    target = (255, 255, 255) if luminance(bg) < 0.5 else (0, 0, 0)
    c = tuple(rgb)
    for step in range(21):
        mixed = tuple(round(v + (t - v) * step / 20) for v, t in zip(c, target, strict=True))
        if contrast(mixed, bg) >= ratio:
            return mixed
    return target


def to_256(rgb):
    """The nearest xterm 256-colour index in the 6x6x6 cube (16-231)."""
    def level(v):
        return 0 if v < 48 else 1 if v < 115 else (v - 35) // 40
    r, g, b = (level(v) for v in rgb)
    return 16 + 36 * r + 6 * g + b


def to_basic(rgb):
    """The nearest of the 8 basic colours (curses COLOR_BLACK..COLOR_WHITE)."""
    return min(range(8), key=lambda i: sum((a - b) ** 2 for a, b in zip(rgb, BASIC[i], strict=True)))


def terminal_colour(colours, env=None, platform=None):
    """The curses colour number for the accent on a terminal with `colours` colours, readable on its background."""
    env = os.environ if env is None else env
    rgb = readable(detect(env, platform), background(env))
    if colours >= 256:
        return to_256(rgb)
    basic = to_basic(rgb)
    return basic if contrast(BASIC[basic], background(env)) >= 3 else (0 if luminance(background(env)) > 0.5 else 7)

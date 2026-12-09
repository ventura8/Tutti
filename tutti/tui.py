"""The terminal UI (t201, docs/TUI.md): the dashboard's main views in a terminal, the same data (the dashboard's snapshot).

Pure: `render(view, state, width, height, ...)` returns the screen as plain lines; `key(view, ui, k)` returns what a key
does. tutti/tuicmd.py draws the lines with curses and reads the keys, so every screen is snapshot-tested at any size here.

Best practice the owner asked for: one layout on every screen (title bar, tabs, body, a footer listing that screen's
keys), discoverable help (`?`), arrow and vim keys, readable at 80x24 and resizing cleanly (lines are cut, never wrapped
into a mess), status as an icon and a word (never colour alone, so colourblind- and NO_COLOR-safe), and a plain mode for
screen readers (no box drawing, no icons)."""
import textwrap
import unicodedata

VIEWS = ('overview', 'tasks', 'needs', 'hosts', 'agents')
TITLES = {'overview': 'Overview', 'tasks': 'Tasks', 'needs': 'Needs you', 'hosts': 'Hosts', 'agents': 'Agents'}
TASK_TABS = ('running', 'queued', 'needs-person', 'review', 'done')
TASK_TAB_TITLES = {'running': 'Active', 'queued': 'Queued', 'needs-person': 'Needs a person', 'review': 'To review', 'done': 'Done'}
# status -> (icon, word, colour role); the word always shows, so colour is never the only signal
STATUS = {'free': ('+', 'free', 'ok'), 'busy': ('~', 'busy', 'warn'), 'offline': ('x', 'offline', 'bad'),
          'paused': ('=', 'paused', 'idle'), 'ready': ('+', 'ready', 'ok'), 'not ready': ('x', 'not ready', 'bad'),
          'checking': ('?', 'checking', 'idle'), 'running': ('>', 'running', 'ok'), 'queued': ('.', 'queued', 'idle'),
          'needs-person': ('!', 'needs you', 'bad'), 'review': ('*', 'to review', 'warn'), 'done': ('+', 'done', 'ok')}
KEYS = {'all': [('?', 'help'), ('Tab/1-5', 'view'), ('j/k ↑/↓', 'move'), ('g/G', 'first/last')],
        'tasks': [('h/l ←/→', 'status')], 'end': [('r', 'refresh'), ('q', 'quit')]}
HELP = ['Keys', '', '  Tab, Shift-Tab, 1-5   next view, previous view, a view by number',
        '  j k, Down Up          move or scroll help', '  g G, Home End         first, last',
        '  h l, Left Right       (Tasks) previous or next status', '  r                     refresh now',
        '  ?                     open/close help (Esc closes it)', '  q, Esc                quit', '',
        'Views: 1 Overview  2 Tasks  3 Needs you  4 Hosts  5 Agents', '',
        'Plain mode (--plain): no icons or lines, for screen readers. NO_COLOR is honoured.']


def cut(text, width):
    """One line cut to `width` columns ('…' when cut); never wraps."""
    text = ' '.join(str(text).split())
    used = 0
    for i, char in enumerate(text):
        columns = 2 if unicodedata.east_asian_width(char) in ('W', 'F') else 1
        if used + columns > width:
            end = i - (used == width)
            return text[:max(0, end)] + '…' if width > 0 else ''
        used += columns
    return text


def status(word, plain=False):
    icon, label, _role = STATUS.get(word, ('?', str(word), 'idle'))
    return label if plain else f'{icon} {label}'


def links(task):
    """t243: a task's dependency note before its title ('[blocked until t1 lands] ', '[with t2, t3] '), or ''."""
    held = str(task.get('held') or '').split(' (')[0].split(':')[0]
    group = task.get('group') or []
    note = held or (f'with {", ".join(group)}' if group else '')
    return f'[{note}] ' if note else ''


def rows_for(view, state, ui):
    """[(text, status word or None)] of the view's list."""
    s = state or {}
    if view == 'overview':
        sm = s.get('summary') or {}
        nxt = (sm.get('next_worker') or {})
        return [(f'Running {sm.get("running", 0)}, stalled {sm.get("stalled", 0)}, free slots {sm.get("free_slots", 0)}', None),
                (f'Next worker: {nxt.get("account") or nxt.get("worker") or "none"}', None),
                (f'Accounts in panic: {", ".join(sm.get("panic") or []) or "none"}', 'needs-person' if sm.get('panic') else None),
                (f'Behind their pace: {", ".join(sm.get("behind") or []) or "none"}', None),
                (f'Hosts offline: {", ".join(sm.get("machines_offline") or []) or "none"}',
                 'offline' if sm.get('machines_offline') else None),
                (f'Queued: {((s.get("queue") or {}).get("header")) or "nothing waits"}', None)]
    if view == 'tasks':
        tab = TASK_TABS[ui.get('tab', 1) % len(TASK_TABS)]
        items = [t for t in (s.get('tasks') or []) if t.get('status') == tab]
        rows = [(f'{t.get("id")}  {links(t)}{t.get("title", "")}', tab) for t in items]
        return rows or [(f'No task is {TASK_TAB_TITLES[tab].lower()}.', None)]
    if view == 'needs':
        parked = (s.get('autopilot') or {}).get('parked') or []
        return [(f'{t.get("id")}  {t.get("title", "")}: {t.get("parked") or "parked"}', 'needs-person') for t in parked] \
            or [('Nothing needs you.', None)]
    if view == 'hosts':
        return [(f'{m.get("name")}  {m.get("reason") or ""}', m.get('status')) for m in (s.get('machines') or {}).get('items') or []] \
            or [('No host yet: tutti machines add --host <address>.', None)]
    if view == 'agents':
        return [(f'{a.get("name")}  {a.get("record") or a.get("kind") or ""}', a.get('state')) for a in s.get('agents') or []] \
            or [('No agent configured yet.', None)]
    return []


def visible_body(view, state, width, room, ui, plain):
    if ui.get('help'):
        lines = help_lines(width)
        top = min(ui.get('help_top', 0), max(0, len(lines) - room))
        return lines[top:top + room]
    if state is None:
        return ['Loading… (the first look at every host takes a few seconds; q quits)']
    if state.get('load_error') and len(state) == 1:
        return [f'Could not load: {state["load_error"]}. Tutti tries again in 15 s; r tries now.']
    return list_body(view, state, width, room, ui, plain)


def help_lines(width):
    return [part for line in HELP for part in (textwrap.wrap(' '.join(line.split()), max(1, width)) or [''])]


def list_body(view, state, width, room, ui, plain):
    body = []
    if state.get('load_error') and room > 2:
        body.append(f'Last load failed ({state["load_error"]}): showing the last good data')
    if view == 'tasks' and room - len(body) > 1:
        tab = TASK_TABS[ui.get('tab', 1) % len(TASK_TABS)]
        tabs = '  '.join(f'<{TASK_TAB_TITLES[t]}>' if t == tab else TASK_TAB_TITLES[t] for t in TASK_TABS)
        body.append(tabs if len(tabs) <= width and not plain else TASK_TAB_TITLES[tab])
    return body + list_rows(rows_for(view, state, ui), room - len(body), ui, plain)


def list_rows(rows, room, ui, plain):
    cur = min(max(ui.get('cursor', 0), 0), max(len(rows) - 1, 0))
    top = min(max(0, cur - room + 1), max(0, len(rows) - room))
    body = []
    for i, (text, word) in enumerate(rows[top:top + room], start=top):
        mark = '> ' if i == cur else '  '
        tag = f'{status(word, plain)}  ' if word else ''
        body.append(f'{"" if plain else mark}{tag}{text}')
    return body


def render(view, state, width, height, ui=None, plain=False):
    """The screen as `height` lines of at most `width` columns."""
    ui = ui or {}
    if plain:
        lines = plain_lines(view, state, width, ui)
        return (lines + [''] * max(0, height - len(lines)))[:height]
    title = f'Tutti {(state or {}).get("version", "")} · {TITLES[view]}'
    header = [title, view_tabs(view, width)] if height >= 5 else [title][:max(0, height - 2)]
    rule = ['─' * width] if height >= 8 else []
    footer = footer_for(view, width, ui)
    room = body_room(height)
    body = visible_body(view, state, width, room, ui, False)[:room]
    lines = [*header, *rule, *body, *([''] * (room - len(body))), *rule, footer]
    return [cut(line, width) for line in lines[:height]]


def view_tabs(view, width):
    tabs = [f'{i} {TITLES[v]}' for i, v in enumerate(VIEWS, 1)]
    active = VIEWS.index(view)
    tabs[active] = f'[{tabs[active]}]'
    if len(' '.join(tabs)) > width:
        tabs = [tab if i == active else str(i + 1) for i, tab in enumerate(tabs)]
    return ' '.join(tabs)


def plain_lines(view, state, width, ui):
    """A linear transcript with all rows and no interactive controls."""
    header = [f'Tutti {TITLES[view]}']
    if view == 'tasks':
        header.append(TASK_TAB_TITLES[TASK_TABS[ui.get('tab', 1) % len(TASK_TABS)]])
    rows = rows_for(view, state, ui)
    rows = list_rows(rows, len(rows), {}, True)
    return [part for line in [*header, *rows] for part in textwrap.wrap(' '.join(line.split()), max(1, width))]


def body_room(height):
    chrome = 5 if height >= 8 else 3 if height >= 5 else 1 + (height >= 3)
    return max(0, height - chrome)


def footer_for(view, width, ui):
    if ui.get('help'):
        return '?/Esc  j/k ↑/↓  g/G'
    keys = [*KEYS['all'], *KEYS.get(view, []), *KEYS['end']]
    full = ' '.join(f'{k} {what}' for k, what in keys)
    return full if len(full) <= width else '? help ' + ' '.join(k for k, _ in keys[1:])


MOVES = {'j': 1, 'down': 1, 'k': -1, 'up': -1}
JUMPS = {'g': 0, 'home': 0, 'G': 10 ** 6, 'end': 10 ** 6}
TAB_MOVES = {'tab': 1, 'btab': -1}
STATUS_MOVES = {'l': 1, 'right': 1, 'h': -1, 'left': -1}
VIEW_KEYS = dict(zip('12345', VIEWS, strict=True))


def key(view, ui, k):
    """(view, ui, quit) after key `k` (a name: 'tab', 'btab', 'up', 'down', 'left', 'right', 'home', 'end', or a character)."""
    ui = dict(ui or {})
    if ui.get('help'):
        help_key(ui, k)
        return view, ui, False
    if k in ('q', 'esc'):
        return view, ui, True
    if k == '?':
        ui['help'] = True
    else:
        view = navigate(view, ui, k)
    return view, ui, False


def navigate(view, ui, k):
    status_move = STATUS_MOVES.get(k, 0) if view == 'tasks' else 0
    if k in TAB_MOVES:
        view, ui['cursor'] = VIEWS[(VIEWS.index(view) + TAB_MOVES[k]) % len(VIEWS)], 0
    elif k in VIEW_KEYS:
        view, ui['cursor'] = VIEW_KEYS[k], 0
    elif status_move:
        ui['tab'], ui['cursor'] = (ui.get('tab', 1) + status_move) % len(TASK_TABS), 0
    else:
        cur = JUMPS.get(k, ui.get('cursor', 0) + MOVES.get(k, 0))
        ui['cursor'] = clamp_cursor(cur, ui.get('rows', cur + 1))
    return view


def clamp_cursor(cursor, rows):
    return min(max(0, cursor), max(0, rows - 1))


def help_key(ui, k):
    if k in MOVES:
        top = max(0, ui.get('help_top', 0) + MOVES[k])
        ui['help_top'] = min(top, ui.get('help_max', top))
    elif k in JUMPS:
        ui['help_top'] = min(JUMPS[k], ui.get('help_max', JUMPS[k]))
    else:
        ui['help'], ui['help_top'] = False, 0


def role_of(line):
    """The colour role of a drawn line: the role of the status icon and word it shows, or None."""
    for icon, label, role in STATUS.values():
        if f'{icon} {label}' in line:
            return role
    return None

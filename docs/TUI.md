# The terminal UI

`tutti tui` (t201, `tutti/tui.py`, `tutti/tuicmd.py`) shows the dashboard's main views in a terminal: **Overview**,
**Tasks** (Active, Queued, Needs a person, To review, Done), **Needs you**, **Hosts** and **Agents**. The data is the
dashboard's own: the running dashboard's last round (`<state>/dashboard-state.json`, written each round) when it is under
5 minutes old, so the screen fills at once; otherwise one look at every host made here. It refreshes every 15 seconds and on
`r`.

In **Tasks**, a queued task that cannot start says why before its title (t243): `[blocked until t1 lands]`,
`[merged into t9]`, `[waits for its group]`, or `[with t4]` for a task that starts together with others. The full
picture is `tutti backlog deps <id>` and the dashboard's Board.

## Keys

The footer of every screen lists its keys; `?` shows them all.

| Key | Does |
| --- | --- |
| Tab, Shift-Tab, 1-5 | Next view, previous view, a view by number |
| j k, Down Up | Move in the list |
| g G, Home End | First, last |
| h l, Left Right | (Tasks) previous or next status |
| r | Refresh now |
| ? | Help (any key closes it) |
| q, Esc | Quit |

## Readable everywhere

- One layout on every screen: a title, the views, the list, a footer with the keys. Lines are cut with `…`, never wrapped,
  so it reads at 80x24 and redraws cleanly when the terminal is resized.
- Status is an icon and a word (`+ free`, `x offline`, `! needs you`), never colour alone, so it reads without colour
  and for colourblind people. Colour follows the terminal (16, 256 or truecolor) and is off with `NO_COLOR` or a dumb
  terminal.
- The title and the views line follow the desktop's accent colour (t202, `tutti/accent.py`): GNOME (`gsettings`
  `accent-color`), KDE (`kdeglobals` `AccentColor`), macOS (`AppleAccentColor`) or Windows (DWM `AccentColor`);
  `TUTTI_ACCENT=#rrggbb` (or `r,g,b`, or a GNOME name) overrides it, and GNOME blue is the fallback. The colour is
  lightened or darkened until it reaches WCAG AA 4.5:1 on the terminal's background (`COLORFGBG`, dark when unknown),
  then mapped to the nearest colour the terminal has. Each lookup times out after 1.5 s, so a slow desktop never delays
  the screen.
- `tutti tui --plain [--view tasks --status queued] [--width 100]` prints one view as plain text, with no icons or lines,
  for screen readers and scripts; it is also what runs when the output is not a terminal.
- It draws at once ("Loading…") and loads in the background, so a slow host never freezes the keys.

Each view is snapshot-tested at 80x24, 40x12 and 132x50 (`tests/test_tui.py`); `tests/test_accent.py` runs the real
`tutti tui` in a pseudo-terminal at 80x24 (it draws the Overview and quits on `q`) and tests the accent lookup and contrast.

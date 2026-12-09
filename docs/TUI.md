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
| j k, Down Up | Move in the list or scroll help |
| g G, Home End | First, last |
| h l, Left Right | (Tasks) previous or next status |
| r | Refresh now |
| ? | Open or close help |
| q, Esc | Quit |

## Readable everywhere

- Each screen has a title, view tabs, a list and a key footer. At narrow widths the footer switches to compact key hints.
  The view tabs keep all five number shortcuts and name the current view. Lists keep the selected row visible, and help
  wraps and scrolls. A failed refresh shows a message above the last good
  data when there is room. Press Esc to close help.
- Status is an icon and a word (`+ free`, `x offline`, `! needs you`), never colour alone, so it reads without colour
  and for colourblind people. Tutti uses RGB when the terminal and curses support it, with indexed and basic palettes as
  fallbacks. Setting `NO_COLOR` or using a dumb terminal turns off colour.
- `tutti tui --plain [--view tasks --status queued] [--width 100]` prints one view in reading order for screen readers and
  scripts. It wraps long entries and omits interactive controls and status icons. Piped output uses the same format.
- It draws at once ("Loading…") and loads in the background, so a slow host never freezes the keys.

Each view is snapshot-tested at 80x24, 40x12 and 132x50 (`tests/test_tui.py`).

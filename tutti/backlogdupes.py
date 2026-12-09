"""Near-duplicate backlog tasks: the same change filed twice in other words (t919, t925 and t928 were one agy feature, and two
agents built it at once, 2026-12-09). Pure: `near(a, b)`, `match(tasks, task)` and `groups(tasks)`.

Two open tasks of one repository are near duplicates when their titles share most of their ordinary words (at least
MIN_SHARED, and SHARE of the shorter title's) and nothing specific tells them apart: no file path that one names and the other
does not (nor a #pull-request number), no scope (`scope:` paths) that is disjoint, and not one template filled twice (each
title has one or two words the other lacks: "Bump ruff ..." and "Bump pylint ..."). "Raise the coverage of a.ts" and
"... of b.ts" stay two tasks."""
import re

OPEN = ('candidate', 'queued', 'claimed', 'running', 'review', 'needs-person')
MIN_SHARED = 4
SHARE = 0.6
WORD = re.compile(r'[a-z0-9][a-z0-9._/-]*[a-z0-9]|[a-z0-9]')
# a file or folder path: a slash between names, or a name with a file extension (app.js, check.sh), never a version (1.5.22)
PATH = re.compile(r'(?=.*[a-z])(?:[\w.-]+/[\w./-]*[a-z]|[\w-]+\.[a-z][a-z0-9]{0,4})$')
STOP = frozenset((
    'a an and any are as at be by do does for from has have in instead into is it its of on or so than that the then this to '
    'via when where which while with without not no all every each one two new old fix add make use runs'
).split())


REF = re.compile(r'#\d+|\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b')   # a pull request or a commit
SLOT = 2   # titles that differ in at most this many words on each side are one template filled twice, not one change


def words(title):
    """(ordinary words, file paths and #references) of a title, lower-cased."""
    text = str(title or '').lower()
    found = WORD.findall(text)
    paths = {w for w in found if PATH.match(w)} | set(REF.findall(text))
    plain = {w for w in found if w not in paths and w not in STOP and not re.fullmatch(r'[\d.]+', w)}
    return plain, paths


def scopes_apart(a, b):
    """True when both tasks name scopes and they share no path."""
    x, y = set(a.get('scope') or []), set(b.get('scope') or [])
    return bool(x and y and not x & y)


def near(a, b, strict=False):
    """True when tasks `a` and `b` are the same change in other words (same repo, see the module doc). `strict` (filing):
    also not when only one title has a word or two the other lacks ("why `tutti <other>` fails" and "why `tutti run <other>`
    fails" are two things); those pairs are left to the report."""
    if a.get('repo') != b.get('repo') or scopes_apart(a, b):
        return False
    (wa, pa), (wb, pb) = words(a.get('title')), words(b.get('title'))
    if pa != pb and pa and pb:
        return False
    if (pa or pb) and not (pa and pb):
        return False
    only_a, only_b = wa - wb, wb - wa
    if only_a and only_b and len(only_a) <= SLOT and len(only_b) <= SLOT:
        return False   # "Bump ruff ..." and "Bump pylint ...", one flaky job on two commits: the same template, two things
    if strict and 0 < max(len(only_a), len(only_b)) <= SLOT:
        return False
    shared = len(wa & wb)
    return shared >= MIN_SHARED and shared >= SHARE * min(len(wa), len(wb))


def match(tasks, task):
    """The open task a new `task` duplicates (the strict test: a wrong match would hide a task), or None."""
    return next((t for t in tasks if t.get('status') in OPEN and t.get('id') != task.get('id') and near(t, task, True)), None)


def groups(tasks):
    """Groups of open tasks that look like one change ([[id, ...], ...], oldest first): a report, nothing is changed."""
    live = [t for t in tasks if t.get('status') in OPEN]
    parent = {t['id']: t['id'] for t in live}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for n, a in enumerate(live):
        for b in live[n + 1:]:
            if near(a, b):
                parent[root(b['id'])] = root(a['id'])
    out = {}
    for t in live:
        out.setdefault(root(t['id']), []).append(t['id'])
    return [ids for ids in out.values() if len(ids) > 1]


def attach_note(existing, task):
    """The note the existing task gets instead of a second task (once per title)."""
    head = f'Also filed as "{task["title"][:200]}"'
    if not any(str(n).startswith(head) for n in existing.setdefault('notes', [])):
        existing['notes'].append(f'{head} ({task.get("source") or "orchestrator"}): the same change, kept here.')

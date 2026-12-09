"""`tutti pr merge <n>`: a pull request is merged only when every check has completed and passed (t976).

Agents merged twice while a check was still pending: a guard that looked only for "fail" let "pending" through. Here a
pending, queued, cancelled or missing check means not ready, and nothing is merged. A ready pull request goes through
`gh pr merge --squash --auto`, so GitHub still waits on anything branch protection requires.

Pure core: `verdict`. The thin edge: `merge`, through an injected `gh_fn` (review.gh's shape)."""
import json
import time

PASSED = {'pass', 'skipping'}
WAIT_POLL_S = 30


def verdict(checks):
    """(ready?, why) from `gh pr checks --json name,bucket` rows: ready only when there is at least one passed check and no
    check is anything but passed or skipped."""
    if not checks:
        return False, 'no checks reported yet: CI has not started, so it is not ready (run again once CI runs)'
    failed = [c['name'] for c in checks if c.get('bucket') in ('fail', 'cancel')]
    if failed:
        return False, f'check(s) failed or were cancelled: {", ".join(failed)}: fix them and push, nothing was merged'
    waiting = [c['name'] for c in checks if c.get('bucket') not in PASSED]
    if waiting:
        return False, (f'check(s) not finished: {", ".join(waiting)}: pending is not ready; run again when they finish, or '
                       'use --wait')
    if not any(c.get('bucket') == 'pass' for c in checks):
        return False, 'every check was skipped: nothing proves the change, nothing was merged'
    return True, f'all {len(checks)} check(s) passed or were skipped'


def checks_of(repo, number, gh_fn):
    rc, out, err = gh_fn(['pr', 'checks', str(number), '--repo', repo, '--json', 'name,bucket'])
    if not out.strip():   # gh exits 8 while checks are pending, with the JSON still printed
        if 'no checks reported' in (err or ''):
            return []
        raise RuntimeError(f'tutti pr merge: could not read the checks of #{number} in {repo} (gh exit {rc}: {err}): '
                           'check `gh auth status` and the pull request number')
    return json.loads(out)


def merge(repo, number, gh_fn, wait=False, timeout_s=3600, say=print, sleep=time.sleep, clock=time.monotonic):
    """Merges when ready; returns 0 merged (or queued by GitHub's auto-merge), 1 a failed check or merge, 3 not ready."""
    end = clock() + timeout_s
    while True:
        ready, why = verdict(checks_of(repo, number, gh_fn))
        failed = why.startswith('check(s) failed')
        if ready or failed or not wait or clock() >= end:
            break
        sleep(WAIT_POLL_S)
    say(f'#{number}: {why}')
    if not ready:
        return 1 if failed else 3
    rc, out, err = gh_fn(['pr', 'merge', str(number), '--repo', repo, '--squash', '--auto'])
    if rc != 0:
        say(f'#{number}: gh pr merge failed (exit {rc}): {err or out}: resolve that (a conflict, a review) and run again')
        return 1
    say(f'#{number}: merged (squash; GitHub waits for anything branch protection requires)')
    return 0

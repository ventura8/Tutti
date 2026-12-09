### Added

- A hard wall-clock limit on every worker run (t934): `workers.<name>.max_minutes` (default 90, `0` for none). Past it the
  CLI and its children are stopped (SIGTERM to the process group, SIGKILL after 10 s), the run exits 124, `runs.jsonl`
  records `"reason": "timeout"`, the report says FAILED with the limit, and the autopilot counts a failed, timed-out
  attempt. Settings shows it as the worker's **Time limit** (docs/WORKERS.md).

### Fixed

- `scripts/check-changelog.sh` refreshes `origin/main` before comparing, so a machine with a stale copy no longer
  blames a branch for main's own changelog changes.

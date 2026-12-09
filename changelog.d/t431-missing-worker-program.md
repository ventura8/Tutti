### Fixed

- `tutti run` no longer crashes with `FileNotFoundError` when a worker's program is not installed or its start folder is
  gone: it exits 127 with a plain line naming the program and the fix, and the autopilot counts it as environment
  (reason `worker_missing`), not as the task's attempt (t431).

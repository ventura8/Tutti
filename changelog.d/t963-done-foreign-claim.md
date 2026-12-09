### Fixed

- `tutti backlog done`/`rm` and the MCP `backlog_complete` no longer close a task another session has claimed: it is
  refused unless `--force --reason` (MCP `force_reason`) says why, and that reason is kept on the task (t963).

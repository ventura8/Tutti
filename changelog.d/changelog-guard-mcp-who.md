### Added

- `scripts/check.sh` fails when a branch edits `CHANGELOG.md` outside a release (`scripts/check-changelog.sh`): entries go
  in `changelog.d/`, and only a release that bumps the version writes `CHANGELOG.md`. Entries added directly since the
  fragments landed (t966, t237, near duplicates, t255, t257) moved to fragments.
- MCP `backlog_complete` without `who` closes as the name this stdio session claimed the task under (`backlog_claim`),
  so a session closing its own claimed task need not repeat it; the shared HTTP server keeps no such memory.

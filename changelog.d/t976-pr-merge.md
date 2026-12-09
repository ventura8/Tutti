### Added

- `tutti pr merge <n>` merges a pull request only when every check has completed and passed: pending or missing checks exit 3 and failed ones exit 1, with nothing merged; `--wait` waits for them. It merges with `gh pr merge --squash --auto`. Agents merge through it, never `gh pr merge` directly (t976).

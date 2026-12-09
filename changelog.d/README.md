# Changelog fragments

Each pull request adds its changelog entry here as its own file instead of editing `CHANGELOG.md`, so two pull requests
never conflict on the changelog (t964). `scripts/release-patch.sh` compiles every fragment into the new version's section of
`CHANGELOG.md` (with anything still under `## Unreleased`) and deletes the fragments in the release commit.

- **Name:** `<task id>-<short-slug>.md`, for example `t964-changelog-fragments.md` (letters, digits, `.`, `_`, `-`).
- **Content:** a `### Added`, `### Changed`, `### Fixed`, `### Removed`, `### Deprecated` or `### Security` line, then the
  entry as a Markdown list item. One file may hold several sections.
- Fragments are not shipped in the source package, so they need no `SDIST_ALLOWLIST` or `MANIFEST.in` line.

```md
### Fixed

- The dashboard's Tasks tab keeps its scroll position on refresh (t123).
```

`scripts/check.sh` runs `scripts/check-changelog.sh`, which fails a branch that adds lines to `CHANGELOG.md` without
bumping `tutti/__init__.py`'s version (only a release does): moving entries out into fragments is allowed.

### Changed

- Changelog entries go in `changelog.d/<task>-<slug>.md` fragments instead of `CHANGELOG.md`, so pull requests no longer
  conflict on it; `scripts/release-patch.sh` compiles them into the release section and removes them (t964).

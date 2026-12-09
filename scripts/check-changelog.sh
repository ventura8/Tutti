#!/usr/bin/env bash
# check-changelog.sh: fails when this branch adds lines to CHANGELOG.md outside a release. A change's entry goes in changelog.d/
# (changelog.d/README.md); only a release (scripts/release-patch.sh, which also bumps tutti/__init__.py's __version__) writes
# CHANGELOG.md. Usage: bash scripts/check-changelog.sh [base]   (base: a commit; default the pull request's base on CI,
# else the merge base with origin/main). Without a base it says why and passes: there is nothing to compare with.
set -euo pipefail
cd "$(dirname "$0")/.."
base="${1:-}"
if [ -z "$base" ] && [ -n "${GITHUB_BASE_REF:-}" ]; then
	# CI's pull request checkout is one merge commit deep: fetch the base tip to compare with
	if git fetch -q --depth=1 origin "$GITHUB_BASE_REF" 2> /dev/null; then
		base="$(git rev-parse FETCH_HEAD)"
	fi
fi
if [ -z "$base" ]; then
	# a stale origin/main would count main's own later CHANGELOG.md changes as this branch's: refresh it when the network allows
	git fetch -q origin main 2> /dev/null || true
	base="$(git merge-base HEAD origin/main 2> /dev/null || true)"
fi
if [ -z "$base" ]; then
	echo "check-changelog: no base to compare with (no origin/main here): skipped"
	exit 0
fi
# only added lines count: moving entries out (to changelog.d/) removes lines and is allowed
if ! git diff "$base" -- CHANGELOG.md | grep -q '^+[^+]'; then
	exit 0
fi
if git diff "$base" -- tutti/__init__.py | grep -q '^+__version__ = '; then
	exit 0   # a release: release-patch.sh compiled the fragments into CHANGELOG.md and bumped the version
fi
echo "check-changelog: lines were added to CHANGELOG.md outside a release. Put the entry in its own file under changelog.d/" >&2
echo "  (changelog.d/README.md: <task id>-<slug>.md with a '### Fixed' (Added, Changed...) line and the entry), and undo" >&2
echo "  the CHANGELOG.md change: git checkout $base -- CHANGELOG.md" >&2
exit 1

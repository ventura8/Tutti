#!/usr/bin/env bash
# check.sh: everything CI runs, in one go: shellcheck, ruff (when installed), the unit tests, the dashboard's browser tests and a CLI smoke test.
set -euo pipefail
cd "$(dirname "$0")/.."
export TUTTI_TELEMETRY=off   # the smoke runs below are not usage: record nothing
export TUTTI_OFFLINE=1      # nothing here asks GitHub (the releases-stuck check, tutti/stuck.py)
export TUTTI_NO_DAEMONS=1   # no real keep-awake loop, tunnel or sleep inhibitor outlives a check (tutti/procs.py)
cache_tmp=""
check_tmp=""
cleanup() {
	if [ -n "$check_tmp" ]; then
		rm -rf "$check_tmp"
	fi
	if [ -n "$cache_tmp" ]; then
		rm -rf "$cache_tmp"
	fi
}
trap cleanup EXIT
# the dev tools (Playwright, axe, shellcheck, ruff) from requirements-dev.txt: when this python3 lacks them (a machine's system Python, a
# work-queue job), a venv of their own in the cache, installed with hashes and reused (t75/t76/t89, 2026-11-16)
# ruff too (t958): a machine without it skipped the lint CI runs, so a local pass could still fail on CI
if ! python3 -c 'import playwright, axe_playwright_python' 2> /dev/null || ! command -v shellcheck > /dev/null || \
	! command -v ruff > /dev/null; then
	# a private cache: never a shared path under /tmp when HOME is unset (security note on #4226)
	if [ -n "${XDG_CACHE_HOME:-}" ]; then
		cache_dir="$XDG_CACHE_HOME"
	elif [ -n "${HOME:-}" ]; then
		cache_dir="$HOME/.cache"
	else
		cache_tmp="$(mktemp -d)"
		chmod 700 "$cache_tmp"
		cache_dir="$cache_tmp"
	fi
	venv="$cache_dir/tutti/check-venv"
	if ! [ -x "$venv/bin/python3" ] || ! "$venv/bin/python3" -m pip --version > /dev/null 2>&1; then
		rm -rf "$venv"
		python3 -m venv "$venv"
	fi
	stamp="$venv/.requirements-dev.sha256"   # pip runs only when requirements-dev.txt changed
	want="$(sha256sum requirements-dev.txt | cut -d' ' -f1)"
	if [ "$(cat "$stamp" 2> /dev/null)" != "$want" ] || \
		! "$venv/bin/python3" -c 'import playwright, axe_playwright_python' 2> /dev/null || \
		! [ -x "$venv/bin/shellcheck" ] || ! [ -x "$venv/bin/ruff" ]; then
		"$venv/bin/python3" -m pip install -q --require-hashes -r requirements-dev.txt
		echo "$want" > "$stamp"
	fi
	PATH="$venv/bin:$PATH"
	export PATH
fi
shellcheck scripts/*.sh install/*.sh
bash scripts/check-changelog.sh   # CHANGELOG.md only in a release; entries go in changelog.d/ (t964)
if command -v ruff > /dev/null; then ruff check . bin/tutti; else echo "ruff is not installed here: skipped (CI runs it)"; fi
# its own temp folder, removed at the end: a test's leftovers never reach /tmp (tests/run.py fails a test that leaves any)
check_tmp="$(mktemp -d)"
TMPDIR="$check_tmp"
export TMPDIR
XDG_CONFIG_HOME="$(mktemp -d)" python3 tests/run.py   # never the owner's grok.env
# the dashboard in a real browser, every tab: layout, accessibility, roles (docs/TESTING.md, *Browser tests*). A hard gate:
# Playwright and axe come from requirements-dev.txt; the browser is fetched once (on CI with its system libraries).
echo "check: installing Playwright's headless Chromium and system dependencies when needed"
bash scripts/check-browser-install.sh
echo "check: running dashboard browser tests"
XDG_CONFIG_HOME="$(mktemp -d)" PYTHONPATH=tests python3 -m unittest discover -s tests/e2e
# smoke: the example config is valid and the commands that need no machine answer. Its own config home: the owner's household
# login there made `household status` ask this computer's live coordinator and fail on a member's laptop (2026-12-08).
XDG_CONFIG_HOME="$(mktemp -d)"
export XDG_CONFIG_HOME
t="python3 bin/tutti --config tutti.config.example.yaml"
$t config
$t usage --at 2026-01-08T00:00Z > /dev/null
$t usage page-script cursor > /dev/null
$t run cursor "smoke" --show > /dev/null
$t wait file "$0" --timeout 1
$t ship "chore: smoke" --dry-run --allow-protected > /dev/null
$t dashboard --once --no-probe > /dev/null
$t conduct --show --main cursor "smoke" > /dev/null
$t main > /dev/null
$t connect --status > /dev/null
$t mcp < /dev/null
$t user > /dev/null
$t household status > /dev/null
$t auth status > /dev/null
$t runs > /dev/null
$t move --status > /dev/null
$t bridge status > /dev/null
$t backlog list > /dev/null
$t telemetry status > /dev/null
$t telemetry report > /dev/null
$t selfimprove > /dev/null
$t ai-assist > /dev/null
$t welcome > /dev/null
$t needs > /dev/null
$t autopilot > /dev/null
$t pr --help > /dev/null
$t scout list > /dev/null
$t scout setup > /dev/null
$t scout trial > /dev/null
$t setup --help > /dev/null
$t self-update --help > /dev/null
echo "check: all passed"

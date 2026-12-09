#!/usr/bin/env bash
# check-browser-install.sh: install Chromium and use existing system libraries when a real launch succeeds.
set -euo pipefail
probe() {
	# Keep the probe bounded and do not pass unrelated environment variables to the browser.
	# timeout signals the process group; detached descendants may require separate cleanup.
	probe_env=("PATH=$PATH" "HOME=$HOME" "TMPDIR=${TMPDIR:-/tmp}")
	if [[ ${XDG_CACHE_HOME+x} ]]; then
		probe_env+=("XDG_CACHE_HOME=$XDG_CACHE_HOME")
	fi
	if [[ ${PLAYWRIGHT_BROWSERS_PATH+x} ]]; then
		probe_env+=("PLAYWRIGHT_BROWSERS_PATH=$PLAYWRIGHT_BROWSERS_PATH")
	fi
	env -i "${probe_env[@]}" \
		timeout --kill-after=5s 20s python3 -c \
		'from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch()
    browser.close()'
}
if probe; then
	exit 0
fi
python3 -m playwright install --only-shell chromium
if [ -n "${CI:-}" ] && ! probe; then
	echo "check: Chromium launch probe failed; installing Playwright system dependencies"
	python3 -m playwright install --with-deps --only-shell chromium
fi

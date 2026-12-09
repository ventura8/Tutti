"""A device run gives its monitor time to stop, then reaps it even if it ignores TERM."""
import shlex
import shutil
import subprocess
import tempfile
import unittest

from tutti.devices import STOP_MONITOR


@unittest.skipUnless(shutil.which('setsid'), 'device monitors run on Linux')
class DeviceMonitorTest(unittest.TestCase):
    def shutdown(self, helper):
        with tempfile.TemporaryDirectory() as folder:
            command = (
                f'setsid bash -c {shlex.quote(helper)} & monitor=$!; '
                'trap \'kill -KILL -- "-$monitor" 2>/dev/null || :\' EXIT; '
                'for ((n=0; n<200; n++)); do [ -e ready ] && break; sleep 0.02; done; [ -e ready ] || exit 1; '
                f'{STOP_MONITOR}; ! kill -0 "$monitor" 2>/dev/null || exit 1; trap - EXIT'
            )
            return subprocess.run(['bash', '-c', command], cwd=folder, capture_output=True, timeout=10, check=True).stdout

    def test_cooperative_monitor_finishes_cleanup(self):
        self.assertEqual(self.shutdown("trap 'echo stopped; exit' TERM; touch ready; while :; do sleep 0.1; done"), b'stopped\n')

    def test_monitor_ignoring_term_is_reaped(self):
        self.assertEqual(self.shutdown("trap '' TERM; touch ready; exec sleep 30"), b'')

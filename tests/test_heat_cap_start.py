"""A run on a machine with heat.cap_c starts with throttle_cpus when the machine is already hot (NUC at 103 C, 2026-11-23)."""
import os
import subprocess
import unittest

import tmpdirs

from tutti import remote


class HeatCapAtStart(unittest.TestCase):
    def test_no_cap_keeps_the_plain_number(self):
        self.assertEqual(remote.cpus_now({}, 8), '8')

    def zones(self, specs):
        """Fake /sys/class/thermal zones: [(type or None, millidegrees text)]; returns the THERMAL_GLOB."""
        root = tmpdirs.mkdtemp()
        for i, (kind, value) in enumerate(specs):
            z = os.path.join(root, f'thermal_zone{i}')
            os.makedirs(z)
            with open(os.path.join(z, 'temp'), 'w') as f:
                f.write(value)
            if kind is not None:
                with open(os.path.join(z, 'type'), 'w') as f:
                    f.write(kind + '\n')
        return os.path.join(root, 'thermal_zone*', 'temp')

    def zone_temp(self, specs):
        env = {'PATH': os.environ['PATH'], 'THERMAL_GLOB': self.zones(specs)}
        out = subprocess.run(['bash', '-c', f'{remote.ZONE_TEMP} echo $t'], capture_output=True, text=True, env=env)
        return int(out.stdout.strip())

    def test_the_package_zone_wins_over_a_stuck_other_sensor(self):
        """The NUC, 2026-12-03: a zone read 104 C for half an hour while the package was at 50 C."""
        self.assertEqual(self.zone_temp([('acpitz', '104000'), ('TCPU', '104000'), ('x86_pkg_temp', '50000')]), 50000)

    def test_without_a_package_zone_non_cpu_sensors_are_skipped(self):
        self.assertEqual(self.zone_temp([('acpitz', '104000'), ('INT3400 Thermal', '20000'), ('iwlwifi_1', '99000'),
                                         ('nvme', '70000'), ('TCPU', '58000')]), 58000)

    def test_placeholders_and_unreadable_zones_are_skipped(self):
        self.assertEqual(self.zone_temp([('x86_pkg_temp', '200000'), (None, '61000'), ('cpu-thermal', 'x')]), 61000)
        self.assertEqual(self.zone_temp([]), 0)

    def test_the_expression_picks_by_the_cpu_zone(self):
        expr = remote.cpus_now({'heat': {'cap_c': 85, 'throttle_cpus': 2}}, 8)
        for specs, want in (([(None, '40000'), (None, '90000')], '2'), ([(None, '40000'), (None, '50000')], '8'), ([], '8'),
                            ([(None, '85000')], '2'), ([('acpitz', '104000'), ('x86_pkg_temp', '50000')], '8')):
            env = {'PATH': os.environ['PATH'], 'THERMAL_GLOB': self.zones(specs)}
            out = subprocess.run(['bash', '-c', f'echo {expr}'], capture_output=True, text=True, env=env)
            self.assertEqual(out.stdout.strip(), want, specs)

    def test_resume_after_s_is_validated(self):
        from tutti import config
        self.assertEqual(config._heat_errors('nuc', {'stop_c': 92, 'resume_after_s': 300}), [])
        self.assertIn('resume_after_s', config._heat_errors('nuc', {'stop_c': 92, 'resume_after_s': -1})[0])
        self.assertIn('resume_after_s', config._heat_errors('nuc', {'stop_c': 92, 'resume_after_s': float('nan')})[0])

    def test_default_throttle_is_one_and_never_above_the_runner(self):
        self.assertIn('echo 1 ||', remote.cpus_now({'heat': {'cap_c': 85}}, 8))
        self.assertIn('echo 4 ||', remote.cpus_now({'heat': {'cap_c': 85, 'throttle_cpus': 16}}, 4))

if __name__ == '__main__':
    unittest.main()

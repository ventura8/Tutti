"""Accelerator inventories and their contribution to the dispatch benchmark."""
import subprocess
import unittest
from unittest.mock import patch

from tutti import accelerators, power, roles

LINUX = ('== sysfs\ngpu\t0000:01:00.0\tcard one\t\ngpu\t0000:02:00.0\tcard two\t\n'
         'npu\t0000:03:00.0\tamdxdna\t\n== nvidia\n00000000:01:00.0, Same card, 8192\n'
         '00000000:02:00.0, Same card, 4096\n== rocm\n'
         '{"card0":{"PCI Bus":"0000:04:00.0","Card series":"Radeon","VRAM Total Memory (B)":"17179869184"}}\n== end')


class InventoryTest(unittest.TestCase):
    def test_merge_and_score_by_individual_capacity(self):
        result = subprocess.CompletedProcess([], 0, 'B 1 1 4 100 30 0 0\n' + LINUX)
        bench = power.measure({'transport': 'local'}, run=lambda *a, **kw: result)
        self.assertEqual([d['name'] for d in bench['accelerators']], ['Radeon', 'Same card', 'Same card', 'amdxdna'])
        self.assertEqual((bench['vram_gb'], bench['npu']), (16, True))

    def test_suite_roles_require_detected_hardware(self):
        found = roles.detect_machine(LINUX)
        self.assertIn('Radeon', found['gpu'])
        self.assertIn('amdxdna', found['npu'])
        self.assertNotIn('gpu', roles.detect_machine('ollama=1'))
        self.assertNotIn('npu', roles.detect_machine('== sysfs\n== end'))

    def test_windows_single_result_and_wsl_overlap(self):
        text = '== windows\n{"name":"Arc","id":"PCI-A","kind":"gpu"}\n' + LINUX
        self.assertEqual([(d['name'], d['id']) for d in accelerators.inventory(text)], [('Arc', 'pci-a'), ('amdxdna', '0000:03:00.0')])

    def test_malformed_and_empty_probes(self):
        self.assertEqual(accelerators.inventory('== windows\nunknown\n== sysfs\ninvalid\n== nvidia\nerror\n== rocm\n[]'), [])
        with patch.object(accelerators.remote, 'sh', return_value=subprocess.CompletedProcess([], 0, '== end')):
            self.assertEqual(accelerators.probe({'transport': 'local'}), {'devices': []})
        with patch.object(accelerators.remote, 'sh', side_effect=subprocess.TimeoutExpired([], 30)):
            self.assertIn('error', accelerators.probe({'transport': 'local'}))

import subprocess
import unittest
from unittest import mock

from tutti import local

CFG = {'machines': {'pc': {'name': 'pc', 'transport': 'ssh'}, 'lap': {'name': 'lap', 'transport': 'local'}}}
W = {'host': 'h', 'model': 'm', 'machine': 'pc', 'vram_wait': 60}


class VramHeadroomTest(unittest.TestCase):
    """t188: a model is loaded only once its GPU has room for it, or after a bounded wait."""

    def run_wait(self, frees, need=4000, worker=W):
        slept, seen = [], []
        it = iter(frees)

        def free(machine):
            seen.append(machine)
            return next(it)
        with mock.patch.object(local, 'log'):
            waited = local.wait_for_vram(CFG, worker, poll=30, sleep=slept.append, free_fn=free, need_fn=lambda h, m: need)
        return waited, slept, seen

    def test_enough_room_loads_at_once(self):
        self.assertEqual(self.run_wait([9000])[0], 0)

    def test_waits_until_the_gpu_frees_up(self):
        waited, slept, seen = self.run_wait([1000, 2000, 8000])
        self.assertEqual((waited, slept), (60, [30, 30]))
        self.assertEqual(seen[0]['name'], 'pc')

    def test_gives_up_after_the_limit(self):
        self.assertEqual(self.run_wait([100] * 10)[0], 60)

    def test_no_reading_or_loaded_model_never_waits(self):
        self.assertEqual(self.run_wait([None])[0], 0)
        self.assertEqual(self.run_wait([], need=None)[0], 0)

    def test_a_local_machine_is_read_here(self):
        self.assertIsNone(self.run_wait([9000], worker=dict(W, machine='lap'))[2][0])

    def test_model_need_from_tags_unless_loaded(self):
        def get(host, path):
            return {'/api/ps': {'models': [{'name': 'a'}]}, '/api/tags': {'models': [{'name': 'b', 'size': 3 << 20}]}}[path]
        with mock.patch.object(local, 'ollama_get', side_effect=get):
            self.assertIsNone(local.model_need_mb('h', 'a'))
            self.assertEqual(local.model_need_mb('h', 'b'), 3)
            self.assertIsNone(local.model_need_mb('h', 'c'))

    def test_free_vram_reading(self):
        ok = subprocess.CompletedProcess([], 0, '1200\n8000\n', '')
        with mock.patch('subprocess.run', return_value=ok):
            self.assertEqual(local.free_vram_mb(None), 8000)
        with mock.patch.object(local.remote, 'sh', return_value=subprocess.CompletedProcess([], 1, '', '')):
            self.assertIsNone(local.free_vram_mb({'name': 'pc'}))
        with mock.patch('subprocess.run', side_effect=OSError):
            self.assertIsNone(local.free_vram_mb(None))


if __name__ == '__main__':
    unittest.main()

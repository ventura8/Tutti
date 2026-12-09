"""t966: the tokens a worker run printed, or its local-model calls counted, are kept on its runs.jsonl line."""
import json
import os
import tempfile
import unittest

from tutti import config, delegate, energy, readers, taskdetail


class RunUsage(unittest.TestCase):
    def test_each_cli_shape_is_read(self):
        self.assertEqual(readers.tokens_in(['tokens used: 12,345']), (0, 0, 12345))       # codex, one line
        self.assertEqual(readers.tokens_in(['tokens used', '1,200', 'done']), (0, 0, 1200))   # codex, number below
        self.assertEqual(readers.tokens_in(['Input Tokens  300', 'Output Tokens 45']), (300, 45, 345))   # agy stats
        self.assertEqual(readers.tokens_in(['{"usage": {"input_tokens": 10, "output_tokens": 4}}']), (10, 4, 14))   # cursor-agent
        self.assertEqual(readers.tokens_in(['tokens used', 'not a number', 'AI Credits 2']), (0, 0, 0))
        self.assertEqual(readers.tokens_in([]), (0, 0, 0))

    def test_the_run_line_keeps_tokens_and_local_calls_fill_in(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.normalise({'project': {'state': d, 'worktrees': d}})
            e = delegate.log_run(cfg, 'codex', 'codex', 0, '1000-1', ['tokens used: 900', 'AI Credits 1.5'], now=2000)
            self.assertEqual((e['tokens'], e['tokens_in'], e['credits']), (900, None, 1.5))
            energy.log_run(cfg, 'pc', 1100, 1200, {'eval_count': 40, 'prompt_eval_count': 60})
            energy.log_run(cfg, 'pc', 2500, 2600, {'eval_count': 7, 'prompt_eval_count': 7})   # after the run
            energy.log_run(cfg, 'nuc', 1100, 1200, {'eval_count': 7, 'prompt_eval_count': 7})   # another worker
            e = delegate.log_run(cfg, 'pc', 'pc', 0, '1000-2', [], now=2000)
            self.assertEqual((e['tokens_in'], e['tokens_out'], e['tokens']), (60, 40, 100))
            e = delegate.log_run(cfg, 'pc', 'pc', 0, None, [], now=2000)
            self.assertIsNone(e['tokens'])
            task = {'id': 't1', 'attempts': [{'run': '1000-1'}, {'run': '1000-2'}, {'run': 'nothing'}]}
            with open(os.path.join(d, delegate.RUN_LOG), 'a', encoding='utf8') as f:
                f.write(json.dumps({'id': 'nothing', 'tokens': True, 'credits': None}) + '\n')
            lines = taskdetail.effort(cfg, task, [task], now=0)['lines']
        self.assertEqual(lines[-1], '1,000 tokens, 1.5 credits over 2 of 3 runs (the others did not report any)')


if __name__ == '__main__':
    unittest.main()

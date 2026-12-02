import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import bench
import historical_summary


class MeasurementTests(unittest.TestCase):
    def test_cpu_uses_raw_seconds_not_rounded_percentage(self):
        m = bench.resource_metrics({1: 1.1}, {1: 1.9}, 1048576, 2, 4)
        self.assertAlmostEqual(m['cpu_seconds_process_tree'], .8)
        self.assertAlmostEqual(m['cpu_ms_per_delivered_request'], 200)
        self.assertEqual(m['rss_end_mib_sum'], 1)

    def test_changed_process_set_does_not_fake_zero_cpu(self):
        m = bench.resource_metrics({1: 1}, {1: 2, 2: 1}, 1, 1, 1)
        self.assertIsNone(m['cpu_seconds_process_tree'])
        self.assertFalse(m['cpu_process_set_stable'])

    def test_counter_regression_is_unknown(self):
        self.assertIsNone(bench.resource_metrics({1: 2}, {1: 1}, 1, 1, 1)['cpu_seconds_process_tree'])

    def test_no_completions_do_not_divide_by_zero(self):
        self.assertIsNone(bench.resource_metrics({1: 1}, {1: 2}, 1, 1, 0)['cpu_ms_per_delivered_request'])

    def test_result_writer_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'result.json'
            bench.write_json(p, {'first': True})
            with self.assertRaises(FileExistsError):
                bench.write_json(p, {})
            self.assertEqual(json.loads(p.read_text()), {'first': True})

    def test_historical_differences_and_cpu_independently(self):
        rows = {r['gateway']: r for r in historical_summary.derive(historical_summary.ROOT/'recheck_2026-10')['low_load_and_resources']}
        for name, expected in [('go', .14), ('rust', .11), ('python', 1.48), ('litellm', 18.59)]:
            self.assertAlmostEqual(rows[name]['p50_distribution_difference_ms'], expected)
        self.assertAlmostEqual(rows['go']['short_cpu_ms_per_completed_estimate'], 490/1525)
        self.assertAlmostEqual(rows['rust']['short_cpu_ms_per_completed_estimate'], 320/1472)
        self.assertAlmostEqual(rows['python']['bigbody_cpu_ms_per_completed_estimate'], 880/444)
        self.assertEqual(rows['litellm']['short_rss_end_mib'], 387)

    def test_historical_counts_and_overload(self):
        s = historical_summary.summary()['recheck_2026_10']
        for rate, rows in s['realistic'].items():
            for row in rows.values():
                self.assertEqual(int(row['ok']), int(rate)*15+1)
                self.assertEqual(int(row['err']), 0)
        self.assertEqual(float(s['realistic']['150']['python']['ttft_p99']), 37966.97)

    @unittest.skipIf(sys.platform == 'linux', 'only verifies the non-Linux guard')
    def test_non_linux_refuses_resource_benchmark(self):
        r = subprocess.run([sys.executable, str(Path(bench.__file__)), 'overhead'], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('资源基准需要 Linux', r.stderr)


if __name__ == '__main__':
    unittest.main()

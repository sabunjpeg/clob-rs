from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from analyze import backlog_curve, distribution


class PipelineStatistics(unittest.TestCase):
    def test_nearest_rank_one_pass_input(self):
        self.assertEqual(distribution(i for i in (3,1,2)),{"p50":2,"p95":3,"p99":3})

    def test_only_positive_half_open_intervals_count(self):
        intervals = [(3,3),(7,3),(1,4),(4,9),(8,11)]
        self.assertEqual(backlog_curve(intervals,2,10),{"peak":2,"mean":1.125})


if __name__ == "__main__":
    unittest.main()

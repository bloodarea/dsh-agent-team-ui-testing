"""Normal/fault tests for R3 body_fit helpers."""
import sys, unittest
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import body_fit as bf


class BodyFitTests(unittest.TestCase):
    def test_scale_to_height(self):
        self.assertAlmostEqual(bf.scale_to_height(2.0, 1.68), 0.84)

    def test_scale_rejects_zero_height(self):
        with self.assertRaises(ValueError):
            bf.scale_to_height(0.0, 1.68)

    def test_relative_error_zero_and_fault(self):
        self.assertEqual(bf.relative_error_pct(0.3, 0.3), 0.0)
        self.assertGreater(bf.relative_error_pct(0.3, 0.325), 5.0)
        with self.assertRaises(ValueError):
            bf.relative_error_pct(0.0, 0.1)

    def test_landmark_fractions_are_bounded(self):
        widths = [50] * 200
        widths[40:70] = [120] * 30
        widths[90:120] = [140] * 30
        widths[130:160] = [110] * 30
        out = bf.landmark_fractions(widths, 200)
        for k in ('headWidthOverHeight', 'shoulderWidthOverHeight', 'hipWidthOverHeight'):
            self.assertGreater(out[k], 0)
        self.assertTrue(0 < out['shoulderYFraction'] < 1)

    def test_landmark_rejects_empty(self):
        with self.assertRaises(ValueError):
            bf.landmark_fractions([], 0)


if __name__ == '__main__':
    unittest.main()

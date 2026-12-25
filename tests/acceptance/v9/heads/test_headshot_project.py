"""Normal and fault-case tests for the R2 headshot projection helpers."""
import sys
import unittest
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import headshot_project as hp


class HeadshotProjectTests(unittest.TestCase):
    def test_head_front_faces_use_front(self):
        self.assertEqual(hp.view_for_normal(0.0, -0.8, 0.8, 0.5), 'front')

    def test_head_back_face_never_uses_front(self):
        self.assertEqual(hp.view_for_normal(0.0, 0.9, 0.8, 0.5), 'back')
        self.assertNotEqual(hp.view_for_normal(0.0, 0.25, 0.8, 0.5), 'front')

    def test_torso_lateral_uses_side(self):
        self.assertEqual(hp.view_for_normal(0.9, 0.0, 0.2, 0.5), 'side')

    def test_torso_midface_uses_front_or_back(self):
        self.assertEqual(hp.view_for_normal(0.1, -0.2, 0.2, 0.5), 'front')
        self.assertEqual(hp.view_for_normal(0.1, 0.2, 0.2, 0.5), 'back')

    def test_component_threshold_keeps_main_and_drops_fragment(self):
        self.assertTrue(hp.should_keep_component(190212, 191588))
        self.assertFalse(hp.should_keep_component(40, 191588))

    def test_extend_colors_fills_transparent_from_neighbour(self):
        a = np.zeros((5, 5, 4), np.float32)
        a[:, :, :3] = 0.1
        a[2, 2] = [0.9, 0.4, 0.2, 1.0]
        out = hp.extend_colors(a, iters=8)
        self.assertAlmostEqual(float(out[2, 1, 0]), 0.9, places=5)
        self.assertAlmostEqual(float(out[2, 2, 1]), 0.4, places=5)

    def test_ratio_error_zero_and_fault(self):
        self.assertEqual(hp.ratio_error_pct(0.3, 0.3), 0.0)
        self.assertGreater(hp.ratio_error_pct(0.3, 0.33), 5.0)
        with self.assertRaises(ValueError):
            hp.ratio_error_pct(0.0, 0.1)


if __name__ == '__main__':
    unittest.main()

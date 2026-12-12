"""Synthetic metre geometry, API doubles, and an explicitly optional Blender test."""

import ast
import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dsh_blender_kit import qa


def crossing(depth_mm=2.1):
    """Analytical oracle: the shortest separating translation is +Z depth_mm.

    Horizontal triangle is wide enough that all edge/side escapes are longer.
    The small triangle's lower edge is depth_mm below Z=0, top is 20mm above.
    """
    d = depth_mm / 1000
    return np.array([(-.1, -.1, 0), (.1, -.1, 0), (0, .1, 0),
                     (0, -.02, -d), (0, .02, -d), (0, 0, .02)]), [(0, 1, 2), (3, 4, 5)]


def strip(section):
    """A single connected ribbon made of quads (explicit triangle/polygon IDs)."""
    vertices = [(x, y, z) for x, z in section for y in (-.02, .02)]
    faces, ids = [], []
    for row in range(len(section) - 1):
        a, b, c, d = 2 * row, 2 * row + 1, 2 * row + 3, 2 * row + 2
        faces.extend(((a, b, c), (a, c, d)))
        ids.extend((row, row))
    return vertices, faces, ids


class SelfGeometryTests(unittest.TestCase):
    def test_single_unfolded_plane(self):
        v, f, ids = strip([(-.04, 0), (0, 0), (.04, 0), (.08, 0)])
        result = qa.self_intersection_report(v, f, polygon_ids=ids)
        self.assertEqual(result['selfIntersectingPairs'], 0)
        self.assertEqual(result['maxPenetrationMm'], 0)
        self.assertTrue(result['passed'])
        self.assertTrue(result['ok'])

    def test_z_fold_of_one_connected_sheet_really_crosses(self):
        # First and last quads are second-order neighbors, connected by quad 1.
        v, f, ids = strip([(-.04, 0), (.04, 0), (.04, .02), (-.04, -.02)])
        result = qa.self_intersection_report(v, f, polygon_ids=ids)
        self.assertEqual(result['selfIntersectingPairs'], 1)
        self.assertGreater(result['maxPenetrationMm'], 2)
        self.assertEqual(result['deepPenetratingPairs'], 1)
        self.assertFalse(result['ok'])

    def test_normally_bent_shared_edge_faces_are_excluded(self):
        v, f, ids = strip([(-.04, 0), (0, 0), (.03, .02), (.04, .05)])
        result = qa.self_intersection_report(v, f, polygon_ids=ids)
        self.assertGreater(result['stats']['aabbCandidatePairs'], 0)
        self.assertEqual(result['selfIntersectingPairs'], 0)
        self.assertEqual(result['deepPenetratingPairs'], 0)

    def test_shared_vertex_even_without_shared_edge_is_excluded(self):
        # They share ONLY vertex 0, with a genuine crossing farther from it.
        # This deliberately tests the stated conservative whole-pair exclusion.
        v = [(0, 0, 0), (.1, 0, 0), (0, .1, 0), (.05, .02, -.02), (.02, .05, .02)]
        f = [(0, 1, 2), (0, 3, 4)]
        result = qa.self_intersection_report(v, f)
        self.assertEqual(result['selfIntersectingPairs'], 0)
        self.assertEqual(result['stats']['narrowPhasePairs'], 0)
        self.assertTrue(any('ANY vertex' in w for w in result['warnings']))
        self.assertTrue(any('Non-manifold' in w for w in result['warnings']))

    def test_equal_coordinates_do_not_imply_topological_adjacency(self):
        v = [(0, 0, 0), (.1, 0, 0), (0, .1, 0),
             (0, 0, 0), (.05, .02, -.02), (.02, .05, .02)]
        result = qa.self_intersection_report(v, [(0, 1, 2), (3, 4, 5)])
        self.assertEqual(result['selfIntersectingPairs'], 1)
        self.assertGreater(result['maxPenetrationMm'], 0)

    def test_analytical_depth_threshold_1_9_2_0_2_1_mm(self):
        for depth, deep in ((1.9, 0), (2.0, 0), (2.1, 1)):
            with self.subTest(depth_mm=depth):
                result = qa.self_intersection_report(*crossing(depth))
                self.assertEqual(result['selfIntersectingPairs'], 1)
                self.assertAlmostEqual(result['maxPenetrationMm'], depth, places=9)
                self.assertEqual(result['maxLocalTrianglePenetrationMm'], result['maxPenetrationMm'])
                self.assertEqual(result['deepPenetratingPairs'], deep)
                self.assertEqual(result['localTriangleDeepPairs'], deep)
                self.assertEqual(result['ok'], not deep)
                self.assertEqual(result['checks'], {'deepPenetratingPairs': not deep})
                self.assertFalse(result['passed'])

    def test_finite_edge_escape_is_shallower_than_infinite_plane_straddle(self):
        # Plane-normal tests alone would report min(20mm, 100mm). The actual
        # finite triangles barely cross near A's slanted edge and can separate
        # with <1mm displacement along an edge-derived SAT axis.
        v = [(-.1, -.1, 0), (.1, -.1, 0), (0, .1, 0),
             (.049, 0, -.02), (.049, 0, .02), (.1, 0, 0)]
        result = qa.self_intersection_report(v, [(0, 1, 2), (3, 4, 5)])
        self.assertEqual(result['selfIntersectingPairs'], 1)
        self.assertGreater(result['maxPenetrationMm'], 0)
        self.assertLess(result['maxPenetrationMm'], 1)
        self.assertEqual(result['deepPenetratingPairs'], 0)

    def test_micron_crease_is_recorded_but_does_not_fail_deep_check(self):
        result = qa.self_intersection_report(*crossing(.001))
        self.assertEqual(result['selfIntersectingPairs'], 1)
        self.assertAlmostEqual(result['maxPenetrationMm'], .001)
        self.assertEqual(result['deepPenetratingPairs'], 0)
        self.assertTrue(result['ok'])

    def test_tolerance_does_not_erase_real_crossing_or_change_deep_check(self):
        result = qa.self_intersection_report(*crossing(2.1), tolerance_mm=100)
        self.assertEqual(result['selfIntersectingPairs'], 1)
        self.assertEqual(result['deepPenetratingPairs'], 1)
        self.assertEqual(result['aboveTolerancePairs'], 0)
        self.assertFalse(result['ok'])

    def test_winding_rigid_rotation_translation_and_reflection(self):
        v, f = crossing(2.1)
        angle = .731
        rotate = np.array([[np.cos(angle), 0, np.sin(angle)], [0, 1, 0],
                           [-np.sin(angle), 0, np.cos(angle)]])
        for changed in (v, v @ rotate.T + (10, -4, 7), v * (-1, 1, 1)):
            for faces in (f, np.array(f)[:, ::-1]):
                with self.subTest(vertices=changed.tolist(), faces=str(faces)):
                    result = qa.self_intersection_report(changed, faces)
                    self.assertAlmostEqual(result['maxPenetrationMm'], 2.1, places=8)
                    self.assertEqual(result['deepPenetratingPairs'], 1)

    def test_coplanar_crossings_touch_and_disjoint_aabb_false_positive(self):
        a = np.array([(0, 0, 0), (.1, 0, 0), (0, .1, 0)])
        cases = [(a + (.01, .01, 0), 1),  # overlap
                 (a + (.1, 0, 0), 1),    # one-point contact
                 (a + (.08, .08, 0), 0), # overlapping AABBs, disjoint triangles
                 (a + (0, 0, .000001), 0)]
        for b, count in cases:
            with self.subTest(b=b.tolist()):
                result = qa.self_intersection_report(np.vstack((a, b)), [(0, 1, 2), (3, 4, 5)])
                self.assertEqual(result['selfIntersectingPairs'], count)
                self.assertEqual(result['deepPenetratingPairs'], 0)
                self.assertEqual(result['maxPenetrationMm'], 0)

    def test_original_polygon_pair_dedup_and_full_polygon_adjacency(self):
        v = [(-.1, -.1, 0), (.1, -.1, 0), (.1, .1, 0), (-.1, .1, 0),
             (0, -.02, -.01), (0, .02, -.01), (0, .02, .02), (0, -.02, .02)]
        f = [(0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7)]
        result = qa.self_intersection_report(v, f, polygon_ids=[10, 10, 20, 20])
        self.assertEqual(result['selfIntersectingPairs'], 1)
        self.assertGreater(result['localTriangleIntersectingPairs'], 1)
        # A separate tessellated ear makes polygon 20 share vertex 0 with 10.
        # Even triangle pairs without their own common vertex must now exclude.
        result = qa.self_intersection_report(v, f + [(0, 6, 7)], polygon_ids=[10, 10, 20, 20, 20])
        self.assertEqual(result['selfIntersectingPairs'], 0)
        self.assertEqual(result['stats']['narrowPhasePairs'], 0)

    def test_nonmanifold_edge_warning(self):
        v = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (0, -1, 0)]
        result = qa.self_intersection_report(v, [(0, 1, 2), (0, 1, 3), (0, 1, 4)])
        self.assertTrue(any('Non-manifold' in w for w in result['warnings']))

    def test_negative_nan_infinite_or_non_numeric_thresholds_rejected(self):
        for name in ('deep_threshold_mm', 'tolerance_mm'):
            for value in (-1, float('nan'), float('inf'), None, True, 'bad'):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    qa.self_intersection_report(*crossing(), **{name: value})

    def test_invalid_geometry_and_polygon_ids_rejected(self):
        for v, f in (([], []), ([(0, 0, 0)], [(0, 0, 0)]),
                     ([(float('nan'), 0, 0)] * 3, [(0, 1, 2)]),
                     ([(0, 0, 0)] * 3, [(0, 1, 9)]),
                     ([(0, 0, 0)] * 3, [(0.0, 1.0, 2.0)])):
            with self.subTest(v=v, f=f), self.assertRaises(ValueError):
                qa.self_intersection_report(v, f)
        for ids in ([0], [-1, 1], [0., 1.], [True, False]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                qa.self_intersection_report(*crossing(), polygon_ids=ids)

    def test_triangle_candidate_and_sat_budgets_raise_not_false_pass(self):
        for attr, value, message in (('_SELF_MAX_TRIANGLES', 1, 'triangle budget'),
                                     ('_SELF_MAX_VERTICES', 1, 'vertex budget'),
                                     ('_SELF_MAX_BVH_VISITS', 0, 'BVH traversal budget'),
                                     ('_SELF_MAX_CANDIDATES', 0, 'candidate budget'),
                                     ('_SELF_MAX_NARROW_PHASE', 0, 'SAT test budget')):
            with self.subTest(budget=attr), patch.object(qa, attr, value):
                with self.assertRaisesRegex(RuntimeError, message):
                    qa.self_intersection_report(*crossing())

    def test_sparse_10000_triangles_does_not_scan_all_pairs(self):
        # Each face is isolated by a full metre. Tree only emits real AABB hits.
        n = 10_000
        origins = np.column_stack((np.arange(n), np.zeros(n), np.zeros(n)))
        vertices = (origins[:, None, :] + np.array([(0, 0, 0), (.01, 0, 0), (0, .01, 0)])).reshape(-1, 3)
        result = qa.self_intersection_report(vertices, np.arange(n * 3).reshape(-1, 3))
        self.assertEqual(result['stats']['triangles'], n)
        self.assertEqual(result['stats']['aabbCandidatePairs'], 0)
        self.assertEqual(result['stats']['narrowPhasePairs'], 0)
        self.assertEqual(result['selfIntersectingPairs'], 0)

    def test_bvh_candidates_unique_and_match_bruteforce(self):
        rng = np.random.default_rng(5402)
        low = rng.uniform(-1, 1, (80, 3))
        high = low + rng.uniform(0, .7, (80, 3))
        actual = list(qa._self_aabb_pairs(low, high, 0))
        expected = {(i, j) for i in range(len(low)) for j in range(i + 1, len(low))
                    if np.all(low[i] <= high[j]) and np.all(low[j] <= high[i])}
        self.assertEqual(set(actual), expected)
        self.assertEqual(len(actual), len(set(actual)))

    def test_report_contains_only_json_serializable_scalars_even_at_large_scale(self):
        vertices, faces = crossing(2.1)
        vertices[:, :2] *= 1000  # Forces scale-aware epsilon above its floor.
        result = qa.self_intersection_report(vertices, faces)
        self.assertAlmostEqual(result['maxPenetrationMm'], 2.1)
        self.assertEqual(json.loads(json.dumps(result))['deepPenetratingPairs'], 1)

    def test_no_import_time_blender_modules(self):
        tree = ast.parse(Path(qa.__file__).read_text(encoding='utf-8'))

        def top_level(node):
            for child in ast.iter_child_nodes(node):
                yield child
                if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    yield from top_level(child)

        forbidden = {'bpy', 'bmesh', 'mathutils'}
        imports = []
        for node in top_level(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name.split('.')[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.append((node.module or '').split('.')[0])
        self.assertFalse(forbidden.intersection(imports))


class SelfWrapperDoubleTests(unittest.TestCase):
    def setUp(self):
        self.scene = SimpleNamespace(frame_current=7, frame_subframe=.25)

        def frame_set(frame, subframe=0):
            self.scene.frame_current, self.scene.frame_subframe = frame, subframe

        self.scene.frame_set = Mock(side_effect=frame_set)
        self.bpy = ModuleType('bpy')
        self.bpy.context = SimpleNamespace(scene=self.scene, view_layer=SimpleNamespace(update=Mock()),
                                          evaluated_depsgraph_get=Mock(return_value='depsgraph'))
        self.clear = Mock()
        self.owner = SimpleNamespace(to_mesh_clear=self.clear, matrix_world=np.eye(3))
        self.obj = SimpleNamespace(type='MESH', name='Cape', evaluated_get=Mock(return_value=self.owner))

        def to_mesh():
            depth = {1: 1.9, 20: 2.1, 40: .001}.get(self.scene.frame_current, 1.9)
            vertices, faces = crossing(depth)
            return SimpleNamespace(vertices=[SimpleNamespace(co=p) for p in vertices],
                                   loop_triangles=[SimpleNamespace(vertices=f, polygon_index=i)
                                                   for i, f in enumerate(faces)], calc_loop_triangles=Mock())

        self.owner.to_mesh = Mock(side_effect=to_mesh)
        self.obj.data = to_mesh()
        self.obj.matrix_world = np.eye(3)

    def test_multiframe_1_20_40_worst_values_and_frame_subframe_restore(self):
        with patch.dict(sys.modules, {'bpy': self.bpy}):
            result = qa.bvh_self_intersection_report(self.obj, frames=[1, 20, 40])
        self.assertEqual([f['frame'] for f in result['frames']], [1, 20, 40])
        self.assertEqual([f['deepPenetratingPairs'] for f in result['frames']], [0, 1, 0])
        self.assertEqual([f['ok'] for f in result['frames']], [True, False, True])
        self.assertEqual(result['selfIntersectingPairs'], 1)
        self.assertEqual(result['deepPenetratingPairs'], 1)
        self.assertAlmostEqual(result['maxPenetrationMm'], 2.1)
        self.assertFalse(result['ok'])
        self.assertEqual(self.clear.call_count, 3)
        self.obj.evaluated_get.assert_called_with('depsgraph')
        self.scene.frame_set.assert_called_with(7, subframe=.25)
        self.assertEqual((self.scene.frame_current, self.scene.frame_subframe), (7, .25))

    def test_multiframe_counts_max_not_sum(self):
        vertices, faces = crossing(2.1)
        sample = qa.self_intersection_report(vertices, faces)
        samples = [{**sample, 'selfIntersectingPairs': count, 'deepPenetratingPairs': count}
                   for count in (1, 3, 2)]
        with patch.dict(sys.modules, {'bpy': self.bpy}), patch.object(qa, 'self_intersection_report', side_effect=samples):
            result = qa.bvh_self_intersection_report(self.obj, frames=[1, 20, 40])
        self.assertEqual(result['selfIntersectingPairs'], 3)
        self.assertEqual(result['deepPenetratingPairs'], 3)

    def test_current_frame_preserves_subframe_and_base_mode(self):
        with patch.dict(sys.modules, {'bpy': self.bpy}):
            result = qa.bvh_self_intersection_report(self.obj, use_evaluated=False)
        self.scene.frame_set.assert_not_called()
        self.obj.evaluated_get.assert_not_called()
        self.bpy.context.evaluated_depsgraph_get.assert_not_called()
        self.clear.assert_not_called()
        self.assertFalse(result['use_evaluated'])
        self.assertEqual(result['frames'][0]['subframe'], .25)
        self.assertTrue(result['ok'])
        self.assertEqual(result['checks'], {'deepPenetratingPairs': True})

    def test_world_transform_is_applied_before_depth_measurement(self):
        self.owner.matrix_world = np.diag((2, 2, 2))
        with patch.dict(sys.modules, {'bpy': self.bpy}):
            result = qa.bvh_self_intersection_report(self.obj)
        self.assertAlmostEqual(result['maxPenetrationMm'], 3.8)
        self.assertEqual(result['deepPenetratingPairs'], 1)

    def test_geometry_failure_clears_mesh_and_restores_frame_subframe(self):
        with patch.dict(sys.modules, {'bpy': self.bpy}), patch.object(
                qa, 'self_intersection_report', side_effect=RuntimeError('SAT budget')):
            with self.assertRaisesRegex(RuntimeError, 'SAT budget'):
                qa.bvh_self_intersection_report(self.obj, frames=[20])
        self.clear.assert_called_once()
        self.scene.frame_set.assert_called_with(7, subframe=.25)

    def test_mesh_resource_limits_clear_temporary_data_and_restore_frame(self):
        for attr, value in (('_SELF_MAX_VERTICES', 1), ('_SELF_MAX_TRIANGLES', 1)):
            self.clear.reset_mock()
            with self.subTest(limit=attr), patch.dict(sys.modules, {'bpy': self.bpy}), patch.object(qa, attr, value):
                with self.assertRaisesRegex(RuntimeError, 'budget exceeded'):
                    qa.bvh_self_intersection_report(self.obj, frames=[20])
            self.clear.assert_called_once()
            self.assertEqual((self.scene.frame_current, self.scene.frame_subframe), (7, .25))

    def test_to_mesh_failure_restores_frame_without_fallback(self):
        self.owner.to_mesh.side_effect = RuntimeError('evaluation failed')
        with patch.dict(sys.modules, {'bpy': self.bpy}):
            with self.assertRaisesRegex(RuntimeError, 'evaluation failed'):
                qa.bvh_self_intersection_report(self.obj, frames=[20])
        self.scene.frame_set.assert_called_with(7, subframe=.25)
        self.clear.assert_not_called()  # No temporary mesh was acquired.

    def test_invalid_parameters_rejected_before_importing_bpy(self):
        for kwargs in ({'deep_threshold_mm': -1}, {'deep_threshold_mm': float('nan')},
                       {'tolerance_mm': -1}, {'use_evaluated': 1}, {'frames': []},
                       {'frames': [1.5]}, {'frames': [True]}, {'frames': list(range(251))}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                qa.bvh_self_intersection_report(self.obj, **kwargs)
        with self.assertRaises(ValueError):
            qa.bvh_self_intersection_report(SimpleNamespace(type='EMPTY'))


@unittest.skipUnless(importlib.util.find_spec('bpy') is not None, 'requires Blender; all core geometry tests are offline')
class SelfBlenderIntegrationTests(unittest.TestCase):
    def test_evaluated_rna_mesh_world_depth_and_temporary_cleanup(self):
        import bpy

        mesh = bpy.data.meshes.new('SelfQATest')
        vertices, faces = crossing(2.1)
        mesh.from_pydata(vertices.tolist(), [], faces)
        obj = bpy.data.objects.new('SelfQATest', mesh)
        bpy.context.scene.collection.objects.link(obj)
        try:
            obj.scale = (2, 2, 2)
            result = qa.bvh_self_intersection_report(obj)
            self.assertEqual(result['selfIntersectingPairs'], 1)
            self.assertEqual(result['deepPenetratingPairs'], 1)
            self.assertAlmostEqual(result['maxPenetrationMm'], 4.2, places=5)
        finally:
            bpy.data.objects.remove(obj, do_unlink=True)
            bpy.data.meshes.remove(mesh)


if __name__ == '__main__':
    unittest.main()

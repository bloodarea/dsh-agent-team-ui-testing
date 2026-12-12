"""Offline geometry oracles, Blender API doubles and optional real RNA checks."""

import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dsh_blender_kit import cloth_collision as cc, qa


def plane(z=0.0):
    return cc._Surface([(-2, -2, z), (2, -2, z), (2, 2, z), (-2, 2, z)],
                       [(0, 1, 2), (0, 2, 3)], [0, 0])


def cube():
    return cc._Surface([(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
                        (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)],
                       [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
                        (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
                        (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)])


class GeometryTests(unittest.TestCase):
    def test_triangle_closest_face_edge_vertex(self):
        tri = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
        for point, expected in [((.2, .2, 3), (.2, .2, 0)),
                                ((.7, .7, 0), (.5, .5, 0)),
                                ((-2, -1, 1), (0, 0, 0))]:
            np.testing.assert_allclose(cc._closest_triangle(point, tri), expected)

    def test_closest_point_matches_independent_right_triangle_oracle(self):
        rng = np.random.default_rng(813)
        # Independent projection oracle for the plane and the 3 boundary segments.
        for point in rng.uniform(-2, 2, (50, 3)):
            x, y = point[:2]
            candidates = [np.array((np.clip(x, 0, 1), 0, 0)),
                          np.array((0, np.clip(y, 0, 1), 0))]
            t = np.clip((x - y + 1) / 2, 0, 1)
            candidates.append(np.array((t, 1 - t, 0)))
            if x >= 0 and y >= 0 and x + y <= 1:
                candidates.append(np.array((x, y, 0)))
            expected = min(np.linalg.norm(point - p) for p in candidates)
            self.assertAlmostEqual(np.linalg.norm(point - cc._closest_triangle(
                point, [(0, 0, 0), (1, 0, 0), (0, 1, 0)])), expected)

    def test_closed_sign_inside_outside_and_boundary(self):
        solid = cube()
        self.assertTrue(solid.closed)
        for point, expected in [((0, 0, 0), -1), ((1.2, 0, 0), .2),
                                ((1, 0, 0), 0), ((2, 2, 2), 3 ** .5)]:
            self.assertAlmostEqual(solid.signed(np.array(point)), expected)
        # Reflection and reversed triangle winding must not flip solid inside.
        reflected = cc._Surface(solid.vertices * (-2, 3, .5), solid.triangles[:, ::-1])
        self.assertAlmostEqual(reflected.signed(np.array((0, 0, 0))), -.5)

    def test_open_sign_and_known_millimetre_gap(self):
        a, b = plane(), plane(.003)
        self.assertFalse(a.closed)
        report = cc._measure_surfaces(a, b, 0)
        self.assertEqual(report['intersectingPairs'], 0)
        self.assertAlmostEqual(report['minSignedDistanceMm'], 3)
        self.assertTrue(report['passed'])
        self.assertEqual(report['negativeVertices'], 0)

    def test_skew_edge_clearance_is_not_overestimated_by_vertex_sampling(self):
        a = cc._Surface([(-2, 0, 0), (2, 0, 0), (2, -.1, 0)], [(0, 1, 2)])
        # Winding is +Z; all B vertices are outside, but the closest features
        # are the interiors of two crossing projected edges, 3 mm apart.
        a = cc._Surface(a.vertices, a.triangles[:, ::-1])
        b = cc._Surface([(0, -2, .003), (0, 2, .003), (.1, 2, .003)], [(0, 1, 2)])
        self.assertGreater(min(a.nearest(p)[2] for p in b.vertices), 1.0)
        self.assertAlmostEqual(cc._surface_gap(a, b), .003)
        self.assertAlmostEqual(cc._measure_surfaces(a, b, 0)['minSignedDistanceMm'], 3)

    def test_native_bvh_branch_matches_offline_closed_sign_oracle(self):
        oracle = cube()

        class Tree:
            def find_nearest(self, point):
                location, normal, distance = oracle.nearest(point)
                return location, normal, 0, distance

            def ray_cast(self, origin, direction, limit):
                t = oracle.ray(origin, direction, limit)
                return (None, None, None, None) if t is None else (origin + direction * t, None, 0, t)

        native = cc._Surface(oracle.vertices, oracle.triangles, tree=Tree())
        mathutils = ModuleType('mathutils')
        mathutils.Vector = lambda value: np.asarray(value, dtype=float)
        with patch.dict(sys.modules, {'mathutils': mathutils}):
            for point in [(0, 0, 0), (.99, .1, .4), (2, 0, 0), (1, 0, 0)]:
                point = np.array(point, dtype=float)
                self.assertAlmostEqual(native.signed(point), oracle.signed(point))

    def test_tolerance_boundary_and_deep_penetration(self):
        a, b = plane(), plane(-.002)
        self.assertTrue(cc._measure_surfaces(a, b, 2)['passed'])
        self.assertFalse(cc._measure_surfaces(a, b, 1.999)['passed'])
        self.assertEqual(cc._measure_surfaces(a, b, 2)['deepPenetratingVertices'], 0)
        report = cc._measure_surfaces(a, plane(-.002001), 3)
        self.assertEqual(report['deepPenetratingVertices'], 4)
        self.assertEqual(report['negativeVertices'], 4)

    def test_pairs_are_polygon_pairs_not_triangle_count(self):
        first = plane()
        vertical = cc._Surface([(0, -1, -1), (0, 1, -1), (0, 1, 1), (0, -1, 1)],
                               [(0, 1, 2), (0, 2, 3)], [42, 42])
        self.assertEqual(first.overlaps(vertical), {(0, 42)})
        # Signed tolerance never removes real face intersections.
        self.assertFalse(cc._measure_surfaces(first, vertical, 10000)['passed'])

    def test_coplanar_edge_crossings_and_separation(self):
        a = np.array([(-2, -1, 0), (2, -1, 0), (0, 2, 0)])
        b = np.array([(-2, 1, 0), (2, 1, 0), (0, -2, 0)])
        self.assertTrue(cc._triangles_intersect(a, b))
        self.assertFalse(cc._triangles_intersect(a, b + (0, 0, .001)))
        self.assertFalse(cc._triangles_intersect(a, b + (10, 0, 0)))

    def test_occlusion_outward_hit_backside_miss_and_uncovered_miss(self):
        points = [(0, 0, 0), (3, 0, 0), (0, 0, .02)]
        normals = [(0, 0, 1)] * 3
        self.assertEqual(cc._occluded_indices(points, normals, plane(.01), .002), [0])
        self.assertEqual(cc._occluded_indices([(0, 0, 0)], [(0, 0, -1)], plane(.01), .002), [])

    def test_occlusion_tolerance_boundary_and_zero_normal(self):
        normals = [(0, 0, 1)]
        self.assertEqual(cc._occluded_indices([(0, 0, 0)], normals, plane(-.002), .002), [0])
        self.assertEqual(cc._occluded_indices([(0, 0, 0)], normals, plane(-.00201), .002), [])
        self.assertEqual(cc._occluded_indices([(0, 0, 0)], [(0, 0, 0)], plane(), .002), [])

    def test_invalid_geometry_is_explicit(self):
        for vertices, faces in [([], []), ([(0, 0, 0)], [(0, 0, 0)]),
                                ([(0, 0, float('nan'))], [(0, 0, 0)]),
                                ([(0, 0, 0)], [(0, 1, 2)])]:
            with self.subTest(vertices=vertices), self.assertRaises(ValueError):
                cc._Surface(vertices, faces)


class Groups(list):
    def get(self, name):
        return next((g for g in self if g.name == name), None)

    def new(self, name):
        group = SimpleNamespace(name=name, index=len(self), add=Mock(), remove=Mock())
        self.append(group)
        return group


class RnaModifier(SimpleNamespace):
    def __setattr__(self, name, value):
        # Blender RNA defines Original Coords as ORCO (not ORIGINAL/REST_STATE).
        if name == 'rest_source' and value not in {'ORCO', 'BIND'}:
            raise ValueError('invalid Blender CorrectiveSmooth rest_source enum')
        super().__setattr__(name, value)


class Modifiers(list):
    def new(self, name, type):
        modifier = RnaModifier(name=name, type=type)
        self.append(modifier)
        return modifier


def obj(name):
    return SimpleNamespace(name=name, type='MESH', vertex_groups=Groups(),
                           modifiers=Modifiers(), data=SimpleNamespace(vertices=[]))


class ApiDoubleTests(unittest.TestCase):
    def context(self):
        self.frame = 7
        scene = SimpleNamespace(frame_current=7, frame_subframe=.25)

        def frame_set(frame, subframe=0):
            self.frame = frame
            scene.frame_current, scene.frame_subframe = frame, subframe
        scene.frame_set = Mock(side_effect=frame_set)
        module = ModuleType('bpy')
        module.context = SimpleNamespace(scene=scene, view_layer=SimpleNamespace(update=Mock()),
                                         evaluated_depsgraph_get=Mock(return_value='graph'))
        return module

    def test_multiframe_max_counts_min_gap_and_restore_subframe(self):
        bpy = self.context()
        a, b = obj('Body'), obj('Cape')

        def surface(o, **kwargs):
            self.assertTrue(kwargs['evaluated'])
            self.assertEqual(kwargs['depsgraph'], 'graph')
            return plane() if o is a else plane({1: .003, 2: -.001, 3: -.004}[self.frame])
        with patch.dict(sys.modules, {'bpy': bpy}), patch.object(cc, '_world_surface', side_effect=surface):
            result = cc.bvh_between_meshes(a, b, frames=[1, 2, 3], tolerance_mm=2)
        self.assertEqual(result['negativeVertices'], 4)
        self.assertEqual(result['intersectingPairs'], 0)
        self.assertEqual(result['minSignedDistanceMm'], -4)
        self.assertFalse(result['passed'])
        self.assertEqual([s['passed'] for s in result['frames']], [True, True, False])
        self.assertTrue(result['use_evaluated'])
        self.assertTrue(result['warnings'])
        bpy.context.scene.frame_set.assert_called_with(7, subframe=.25)

    def test_current_frame_does_not_reset_subframe_and_original_mode_is_reported(self):
        bpy = self.context()
        with patch.dict(sys.modules, {'bpy': bpy}), patch.object(cc, '_world_surface', return_value=plane()) as world:
            report = cc.bvh_between_meshes(obj('A'), obj('B'), use_evaluated=False)
        bpy.context.scene.frame_set.assert_not_called()
        self.assertFalse(report['use_evaluated'])
        self.assertTrue(all(not call.kwargs['evaluated'] for call in world.call_args_list))
        bpy.context.evaluated_depsgraph_get.assert_not_called()

    def test_evaluation_failure_restores_frame_without_fallback(self):
        bpy = self.context()
        with patch.dict(sys.modules, {'bpy': bpy}), patch.object(cc, '_world_surface', side_effect=RuntimeError('evaluation')):
            with self.assertRaisesRegex(RuntimeError, 'evaluation'):
                cc.bvh_between_meshes(obj('A'), obj('B'), frames=[2])
        bpy.context.scene.frame_set.assert_called_with(7, subframe=.25)

    def test_multiframe_pair_counts_aggregate_by_max(self):
        bpy = self.context()
        samples = [{'intersectingPairs': n, 'minSignedDistanceMm': -n,
                    'negativeVertices': n, 'deepPenetratingVertices': 0, 'passed': False}
                   for n in (2, 5, 1)]
        with patch.dict(sys.modules, {'bpy': bpy}), patch.object(cc, '_world_surface', return_value=plane()), \
                patch.object(cc, '_measure_surfaces', side_effect=samples):
            report = cc.bvh_between_meshes(obj('A'), obj('B'), frames=[1, 2, 3])
        self.assertEqual(report['intersectingPairs'], 5)
        self.assertEqual(report['negativeVertices'], 5)
        self.assertEqual(report['minSignedDistanceMm'], -5)

    def test_build_group_updates_indices_and_ratio(self):
        class Matrix:
            def __matmul__(self, value):
                return value
            def to_3x3(self):
                return self
            inverted = transposed = to_3x3
        body, garment = obj('Body'), obj('Garment')
        body.matrix_world = Matrix()
        body.data.vertices = [SimpleNamespace(co=(x, 0, 0), normal=(0, 0, 1)) for x in (0, 3)]
        group = body.vertex_groups.new('Occluded')
        with patch.dict(sys.modules, {'bpy': self.context()}), patch.object(cc, '_world_surface', return_value=plane(.01)):
            result = cc.build_occluded_vertex_group(body, garment)
        self.assertEqual(result['vertexCount'], 1)
        self.assertEqual(result['vertexRatio'], .5)
        group.remove.assert_called_once_with([0, 1])
        group.add.assert_called_once_with([0], 1.0, 'REPLACE')

    def test_mask_invert_and_affected_count(self):
        body = obj('Body')
        body.vertex_groups.new('Occluded')
        body.data.vertices = [SimpleNamespace(groups=[SimpleNamespace(group=0, weight=1)]),
                              SimpleNamespace(groups=[]), SimpleNamespace(groups=[])]
        for invert, count in ((True, 1), (False, 2)):
            result = cc.apply_mask_modifier(body, invert=invert)
            self.assertEqual(result['affectedVertices'], count)
            self.assertEqual(result['modifier'].type, 'MASK')
            self.assertEqual(result['modifier'].invert_vertex_group, invert)
        with self.assertRaises(ValueError):
            cc.apply_mask_modifier(body, 'Missing')

    def test_transfer_builds_groups_and_live_modifier_settings(self):
        body, garment = obj('Body'), obj('Cape')
        body.vertex_groups.new('Chest')
        result = cc.transfer_weights_corrective_smooth(garment, body)
        self.assertEqual([m.type for m in garment.modifiers], ['DATA_TRANSFER', 'CORRECTIVE_SMOOTH'])
        self.assertEqual(result['transferredVertexGroups'], 1)
        self.assertIsNotNone(garment.vertex_groups.get('Chest'))
        transfer, smooth = garment.modifiers
        self.assertIs(transfer.object, body)
        self.assertEqual(transfer.data_types_verts, {'VGROUP_WEIGHTS'})
        self.assertEqual(transfer.vert_mapping, 'POLYINTERP_NEAREST')
        self.assertEqual((smooth.factor, smooth.iterations, smooth.rest_source), (.5, 3, 'ORCO'))
        self.assertEqual(result['smoothSettings']['restState'], 'REST_STATE')

    def test_validation_before_blender_import(self):
        a, b = obj('A'), obj('B')
        for value in (-1, float('nan'), float('inf'), 'bad'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                cc.bvh_between_meshes(a, b, tolerance_mm=value)
            with self.assertRaises(ValueError):
                cc.build_occluded_vertex_group(a, b, offset_m=value)
        for frames in ([], [1.5], [True], list(range(251))):
            with self.assertRaises(ValueError):
                cc.bvh_between_meshes(a, b, frames=frames)
        for kwargs in ({'smooth_factor': 1.1}, {'smooth_repeat': -1}, {'smooth_repeat': True},
                       {'smooth_repeat': 1.5}, {'transfer_data_type': 'UV'}):
            with self.assertRaises(ValueError):
                cc.transfer_weights_corrective_smooth(a, b, **kwargs)
        with self.assertRaises(ValueError):
            cc.bvh_between_meshes(a, a)
        with self.assertRaises(ValueError):
            cc.bvh_between_meshes(a, b, use_evaluated='yes')
        with self.assertRaises(ValueError):
            cc.build_occluded_vertex_group(a, b, name='')
        with self.assertRaises(ValueError):
            cc.apply_mask_modifier(SimpleNamespace(type='CURVE'))

    def test_qa_assertion_bounds_and_strict_pass_are_distinct(self):
        raw = {'intersectingPairs': 1, 'minSignedDistanceMm': -1.5,
               'negativeVertices': 2, 'passed': False, 'toleranceMm': 0.0}
        with patch.object(cc, 'bvh_between_meshes', return_value=raw):
            report = qa.bvh_intersection_report(obj('A'), obj('B'),
                                                max_intersecting_pairs=1,
                                                min_signed_distance_mm=-2,
                                                max_negative_vertices=2)
            self.assertTrue(report['ok'])
            self.assertFalse(report['passed'])
            self.assertFalse(qa.bvh_intersection_report(obj('A'), obj('B'))['ok'])
        for kwargs in ({'max_intersecting_pairs': None}, {'max_intersecting_pairs': -1},
                       {'max_negative_vertices': 1.5}, {'min_signed_distance_mm': float('nan')}):
            with self.assertRaises(ValueError):
                qa.bvh_intersection_report(obj('A'), obj('B'), **kwargs)

    def test_world_extraction_uses_evaluated_matrix_and_clears_mesh(self):
        class Matrix:
            def __matmul__(self, value):
                return np.array(value) * (2, 3, 4) + (10, 0, 0)
        mesh = SimpleNamespace(vertices=[SimpleNamespace(co=p) for p in ((0, 0, 0), (1, 0, 0), (0, 1, 0))],
                               loop_triangles=[SimpleNamespace(vertices=(0, 1, 2), polygon_index=9)],
                               calc_loop_triangles=Mock())
        owner = SimpleNamespace(matrix_world=Matrix(), to_mesh=Mock(return_value=mesh), to_mesh_clear=Mock())
        original = obj('A')
        original.evaluated_get = Mock(return_value=owner)
        mathutils, bvhtree = ModuleType('mathutils'), ModuleType('mathutils.bvhtree')
        mathutils.Vector = lambda value: value
        bvhtree.BVHTree = SimpleNamespace(FromPolygons=Mock(return_value=object()))
        with patch.dict(sys.modules, {'mathutils': mathutils, 'mathutils.bvhtree': bvhtree}):
            surface = cc._world_surface(original, evaluated=True, depsgraph='deps')
        np.testing.assert_allclose(surface.vertices, [(10, 0, 0), (12, 0, 0), (10, 3, 0)])
        self.assertEqual(surface.polygon_ids, [9])
        owner.to_mesh_clear.assert_called_once()
        original.evaluated_get.assert_called_once_with('deps')
        self.assertEqual(bvhtree.BVHTree.FromPolygons.call_args.kwargs['epsilon'], 0.0)

    def test_world_extraction_clears_even_if_triangulation_fails(self):
        owner = SimpleNamespace(to_mesh=Mock(return_value=SimpleNamespace(
            calc_loop_triangles=Mock(side_effect=RuntimeError('bad mesh')))), to_mesh_clear=Mock())
        original = obj('A')
        original.evaluated_get = Mock(return_value=owner)
        module = ModuleType('mathutils.bvhtree')
        module.BVHTree = object()
        mathutils = ModuleType('mathutils')
        mathutils.Vector = tuple
        with patch.dict(sys.modules, {'mathutils': mathutils, 'mathutils.bvhtree': module}):
            with self.assertRaisesRegex(RuntimeError, 'bad mesh'):
                cc._world_surface(original, evaluated=True, depsgraph=None)
        owner.to_mesh_clear.assert_called_once()


@unittest.skipUnless(importlib.util.find_spec('bpy') is not None,
                     'Requires real Blender bpy/mathutils RNA and evaluated dependency graph; offline suite uses doubles')
class BlenderIntegrationTests(unittest.TestCase):
    def test_real_bvh_evaluated_transform_and_rna_modifiers(self):
        import bpy
        objects, meshes = [], []
        try:
            for name, z in (('CC_Body', 0), ('CC_Garment', .003)):
                mesh = bpy.data.meshes.new(name)
                meshes.append(mesh)
                mesh.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
                item = bpy.data.objects.new(name, mesh)
                objects.append(item)
                bpy.context.collection.objects.link(item)
                item.location.z = z
            report = cc.bvh_between_meshes(*objects)
            self.assertEqual(report['intersectingPairs'], 0)
            self.assertAlmostEqual(report['minSignedDistanceMm'], 3, places=4)
            objects[0].vertex_groups.new(name='Chest')
            transfer = cc.transfer_weights_corrective_smooth(objects[1], objects[0])
            self.assertEqual(transfer['smoothModifier'].rest_source, 'ORCO')
            cc.build_occluded_vertex_group(*objects)
            masked = cc.apply_mask_modifier(objects[0])
            self.assertTrue(masked['modifier'].invert_vertex_group)
        finally:
            for item in objects:
                bpy.data.objects.remove(item, do_unlink=True)
            for mesh in meshes:
                if mesh.users == 0:
                    bpy.data.meshes.remove(mesh)


if __name__ == '__main__':
    unittest.main()

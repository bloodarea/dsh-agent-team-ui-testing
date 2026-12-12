"""Offline geometry/validation tests; real Blender integrations explicitly skip.

Run with python -B. No bpy import or Blender process is started by this module.
Integration cases can be run deliberately in a Blender Python process where bpy
is already loaded; their absence is never counted as a successful live bake.
"""

import ast
import inspect
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dsh_blender_kit import mesh_asset as asset

BLENDER_LOADED = "bpy" in sys.modules
BLENDER_REASON = "Requires an already-running Blender Python context; offline suite never starts/imports bpy"


def mesh_stub():
    """Validation-only input; never used to pretend a Blender operator ran."""
    return SimpleNamespace(type="MESH", mode="OBJECT", data=SimpleNamespace(vertices=[0], polygons=[0]))


class BoundingAndAxesTests(unittest.TestCase):
    def test_bbox_measures_actual_points(self):
        result = asset._bbox([(-2, 3, 9), (4, -1, -7), (0, 1, 1)])
        self.assertEqual(result, {"min": [-2., -1., -7.], "max": [4., 3., 9.],
                                  "size": [6., 4., 16.], "center": [1., 1., 1.]})

    def test_bbox_rejects_empty_wrong_shape_and_nonfinite(self):
        for points in ([], [(1, 2)], [(0, 0, float("nan"))], [(0, 0, float("inf"))]):
            with self.subTest(points=points), self.assertRaises(ValueError):
                asset._bbox(points)

    def test_all_nonparallel_signed_axis_pairs_map_to_target(self):
        axes = ("X", "Y", "Z", "-X", "-Y", "-Z")
        for up in axes:
            for forward in axes:
                if up[-1] == forward[-1]:
                    continue
                with self.subTest(up=up, forward=forward):
                    rotation, warnings = asset._source_rotation(up, forward)
                    np.testing.assert_allclose(rotation @ asset._axis_vector(up), (0, 0, 1), atol=1e-12)
                    np.testing.assert_allclose(rotation @ asset._axis_vector(forward), (0, -1, 0), atol=1e-12)
                    np.testing.assert_allclose(rotation @ rotation.T, np.eye(3), atol=1e-12)
                    self.assertAlmostEqual(np.linalg.det(rotation), 1.)
                    self.assertEqual(warnings, [])

    def test_frozen_defaults_warn_and_resolve_to_source_minus_z(self):
        up, forward, warnings = asset._resolved_axes("Y", "-Y")
        self.assertEqual((up, forward), ("Y", "-Z"))
        self.assertIn("collinear", warnings[0])
        self.assertIn("degenerate", warnings[0])
        self.assertIn("-Z", warnings[0])
        rotation, _ = asset._source_rotation("Y", "-Y")
        np.testing.assert_allclose(rotation @ np.array((0, 0, -1)), (0, -1, 0))

    def test_same_sign_collinear_also_warns(self):
        self.assertEqual(asset._resolved_axes("+Y", "+Y")[:2], ("Y", "-Z"))

    def test_axis_validation_including_unresolvable_fallback(self):
        for value in (None, "xy", "", "UP", 3):
            with self.subTest(value=value), self.assertRaises(ValueError):
                asset._axis_vector(value)
        with self.assertRaisesRegex(ValueError, "nonparallel") as caught:
            asset._source_rotation("Z", "-Z")
        self.assertIn("up_axis='Z'", str(caught.exception))
        self.assertIn("forward_axis='-Z'", str(caught.exception))
        self.assertIn("must be non-collinear", str(caught.exception))

    def test_normalization_uniform_scale_and_exact_ground(self):
        points = np.array([(-1, -3, -2), (3, 5, 2), (1, 0, 1)])
        matrix, scale, warnings = asset._normalization_plan(points, 2.0, "Y", "-Z")
        transformed = points @ matrix[:3, :3].T + matrix[:3, 3]
        bounds = asset._bbox(transformed)
        self.assertAlmostEqual(scale, .25)
        self.assertAlmostEqual(bounds["min"][2], 0.)
        self.assertAlmostEqual(bounds["size"][2], 2.)
        self.assertAlmostEqual(np.linalg.norm(transformed[1] - transformed[0]),
                               np.linalg.norm(points[1] - points[0]) * scale)
        self.assertEqual(warnings, [])

    def test_no_height_target_preserves_world_distances(self):
        matrix, scale, _ = asset._normalization_plan([(0, 2, 0), (1, 4, 3)], None, "Y", "X")
        self.assertEqual(scale, 1.)
        self.assertEqual(matrix.shape, (4, 4))
        self.assertAlmostEqual(np.linalg.det(matrix[:3, :3]), 1.)

    def test_zero_height_and_invalid_target_are_rejected(self):
        with self.assertRaises(ValueError):
            asset._normalization_plan([(0, 1, 0), (2, 1, 3)], 1, "Y", "-Z")
        for target in (0, -1, float("nan"), True):
            with self.subTest(target=target), self.assertRaises(ValueError):
                asset._normalization_plan([(0, 0, 0), (0, 1, 0)], target, "Y", "-Z")


class DecimationFormulaTests(unittest.TestCase):
    def test_proportional_update_tracks_observed_polygons(self):
        self.assertAlmostEqual(asset._next_decimation_ratio(.5, 600, 300), .25)
        self.assertAlmostEqual(asset._next_decimation_ratio(.2, 100, 300), .6)

    def test_bracket_uses_bisection_when_proportional_step_escapes(self):
        self.assertAlmostEqual(asset._next_decimation_ratio(.4, 1, 100, .2, .6), .4)
        self.assertAlmostEqual(asset._next_decimation_ratio(.3, 0, 100, .2, .8), .55)

    def test_nonlinear_face_count_search_converges_offline(self):
        # Synthetic count curve tests only the numerical update, not Blender.
        ratio, lower, upper, target = .2, 0., 1., 200
        for _ in range(12):
            observed = int(1000 * ratio ** .8)
            if abs(observed - target) <= 4:
                break
            if observed > target:
                upper = ratio
            else:
                lower = ratio
            ratio = asset._next_decimation_ratio(ratio, observed, target, lower, upper)
        self.assertLessEqual(abs(observed - target), 4)

    def test_ratio_search_rejects_invalid_counts_and_brackets(self):
        for args in ((0, 10, 5), (.5, -1, 3), (.5, 10, 0), (.5, 1.5, 1), (.5, 4, 1, .7, 1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                asset._next_decimation_ratio(*args)


class UVGeometryTests(unittest.TestCase):
    def test_half_open_raster_has_no_cracks_or_shared_edge_overlap(self):
        first, barycentric = asset._raster_triangle([(0, 0), (1, 0), (1, 1)], 32)
        second, _ = asset._raster_triangle([(0, 0), (1, 1), (0, 1)], 32)
        self.assertEqual(len(set(first) & set(second)), 0)
        self.assertEqual(len(set(first) | set(second)), 32 * 32)
        np.testing.assert_allclose(barycentric.sum(axis=1), 1, atol=1e-12)
        self.assertGreaterEqual(float(barycentric.min()), -1e-12)

    def test_raster_winding_preserves_pixel_set(self):
        triangle = [(0, 0), (1, 0), (.5, 1)]
        ids, barycentric = asset._raster_triangle(triangle, 24, 16)
        reverse, weights = asset._raster_triangle(list(reversed(triangle)), 24, 16)
        np.testing.assert_array_equal(ids, reverse)
        np.testing.assert_allclose(barycentric, weights[:, ::-1])

    def test_degenerate_and_offscreen_triangles_have_no_pixels(self):
        for triangle in ([(0, 0), (.5, .5), (1, 1)], [(2, 2), (3, 2), (2, 3)]):
            ids, weights = asset._raster_triangle(triangle, 16)
            self.assertEqual(len(ids), 0)
            self.assertEqual(weights.shape, (0, 3))

    def test_connected_square_is_one_island_with_exact_area(self):
        stats = asset._uv_diagnostics([[(0, 0), (1, 0), (1, 1)], [(0, 0), (1, 1), (0, 1)]],
                                     [[0, 1, 2], [0, 2, 3]], resolution=32)
        self.assertEqual(stats["islandCount"], 1)
        self.assertAlmostEqual(stats["uvArea"], 1.)
        self.assertAlmostEqual(stats["uvUtilization"], 1.)
        self.assertEqual(stats["overlapCandidates"], 0)
        self.assertFalse(stats["outOfBounds"])

    def test_disconnected_stacked_shells_are_overlapping_islands(self):
        triangle = [(0, 0), (1, 0), (0, 1)]
        stats = asset._uv_diagnostics([triangle, triangle, triangle], [[0, 1, 2], [3, 4, 5], [6, 7, 8]], resolution=32)
        self.assertEqual(stats["islandCount"], 3)
        self.assertEqual(stats["overlapCandidates"], 3)
        self.assertAlmostEqual(stats["uvArea"], 1.5)
        self.assertLess(stats["uvUtilization"], .55)

    def test_uv_seam_splits_shared_geometry(self):
        stats = asset._uv_diagnostics([[(0, 0), (.4, 0), (.4, .4)], [(.6, .6), (1, .6), (1, 1)]],
                                     [[0, 1, 2], [0, 2, 3]], resolution=64)
        self.assertEqual(stats["islandCount"], 2)
        self.assertEqual(stats["overlapCandidates"], 0)
        self.assertAlmostEqual(stats["uvArea"], .16)

    def test_outside_uv_and_invalid_topology_reported(self):
        stats = asset._uv_diagnostics([[(-1, 0), (1, 0), (0, 1)]], resolution=16)
        self.assertTrue(stats["outOfBounds"])
        with self.assertRaises(ValueError):
            asset._uv_diagnostics([[(0, 0), (1, 0), (0, 1)]], [[0, 1]])
        with self.assertRaises(ValueError):
            asset._uv_diagnostics([])

    def test_tessellated_concave_polygon_uses_supplied_triangles(self):
        polygon = [(0, 0), (1, 0), (1, .5), (.5, .5), (.5, 1), (0, 1)]
        triangles = [(0, [polygon[a], polygon[b], polygon[c]]) for a, b, c in [(0, 1, 3), (1, 2, 3), (0, 3, 5), (3, 4, 5)]]
        stats = asset._uv_diagnostics([polygon], triangles=triangles, resolution=32)
        self.assertAlmostEqual(stats["uvArea"], .75)
        self.assertAlmostEqual(stats["uvUtilization"], .75)


class ProjectionMathTests(unittest.TestCase):
    def setUp(self):
        self.bounds = np.array([(-1, -1, -1), (1, 1, 1)])

    def test_front_side_back_and_top_frames_are_orthonormal(self):
        for direction in ((0, -1, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 2, 3)):
            with self.subTest(direction=direction):
                frame = asset._view_frame(direction)
                np.testing.assert_allclose(frame.T @ frame, np.eye(3), atol=1e-12)
                self.assertAlmostEqual(np.linalg.det(frame), 1.)

    def test_front_reference_keeps_right_and_up_orientation(self):
        uv, _, _, valid = asset._view_coverage([(-1, -1, -1), (1, -1, 1)], [(0, -1, 0)] * 2,
                                              self.bounds, (0, -1, 0))
        np.testing.assert_allclose(uv, [(0, 0), (1, 1)])
        self.assertTrue(valid.all())

    def test_backfacing_outside_and_grazing_points_not_covered(self):
        _, _, _, valid = asset._view_coverage([(0, 0, 0), (3, 0, 0), (0, 0, 0)],
                                              [(0, 1, 0), (0, -1, 0), (1, 0, 0)], self.bounds, (0, -1, 0))
        self.assertFalse(valid.any())

    def test_reference_aspect_is_preserved(self):
        uv, _, _ = asset._project_points([(-1, 0, 0), (1, 0, 0)], self.bounds, (0, -1, 0), aspect=2.)
        np.testing.assert_allclose(uv, [(.25, .5), (.75, .5)])

    def test_cached_projection_matches_direct_projection(self):
        points, direction = np.array([(-.5, .2, .8), (.4, -.1, -.5)]), (1, 2, 3)
        normals = np.array([direction, direction]) / np.linalg.norm(direction)
        setup = asset._projection_setup(self.bounds, direction, 1.5)
        direct = asset._view_coverage(points, normals, self.bounds, direction, 1.5)
        cached = asset._view_coverage(points, normals, self.bounds, direction, 1.5, setup=setup)
        for expected, actual in zip(direct, cached):
            np.testing.assert_allclose(actual, expected, atol=1e-12)

    def test_view_validation_and_front_priority(self):
        views = asset._reference_views([{"name": "side", "image": None, "direction": (1, 0, 0)},
                                        {"name": "front", "image": None, "direction": (0, -1, 0)}], "FRONT_FIRST")
        self.assertEqual([view["name"] for view in views], ["front", "side"])
        for value in ((0, 0, 0), (0, float("nan"), 1), (1, 2)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                asset._view_frame(value)
        for value in ([], [{"direction": (0, 1, 0)}], [{"image": None, "direction": (0, 1, 0), "name": 3}]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                asset._reference_views(value, "FRONT_FIRST")

    def test_front_first_preserves_front_pixels_and_fills_only_holes(self):
        canvas, covered = np.zeros((4, 4)), np.zeros(4, dtype=bool)
        front = asset._blend_view_pixels(canvas, covered, [0, 1], [[1, 0, 0, 1], [1, 0, 0, 0]])
        side = asset._blend_view_pixels(canvas, covered, [0, 1, 2], [[0, 1, 0, 1]] * 3)
        np.testing.assert_array_equal(front, [0])
        np.testing.assert_array_equal(side, [1, 2])
        np.testing.assert_array_equal(canvas[0], [1, 0, 0, 1])
        np.testing.assert_array_equal(canvas[1], [0, 1, 0, 1])
        self.assertEqual(float(covered.mean()), .75)

    def test_average_accumulates_facing_weighted_color(self):
        canvas, covered, weights = np.zeros((1, 4)), np.zeros(1, dtype=bool), np.zeros(1)
        asset._blend_view_pixels(canvas, covered, [0], [[1, 0, 0, 1]], mode="AVERAGE", weights=[1], weight_sum=weights)
        asset._blend_view_pixels(canvas, covered, [0], [[0, 0, 1, 1]], mode="AVERAGE", weights=[3], weight_sum=weights)
        np.testing.assert_allclose(canvas[0, :3] / weights[0], [.25, 0, .75])

    def test_bilinear_sampling_pixel_centres_and_midpoint(self):
        image = np.array([[[1, 0, 0, 1], [0, 1, 0, 1]], [[0, 0, 1, 1], [1, 1, 1, 1]]], dtype=float)
        sampled = asset._sample_image(image, np.array([[.25, .25], [.75, .75], [.5, .5]]))
        np.testing.assert_allclose(sampled, [[1, 0, 0, 1], [1, 1, 1, 1], [.5, .5, .5, 1]])


class ValidationAndImportTests(unittest.TestCase):
    def test_bake_options_normalize_and_reject_bad_values(self):
        self.assertEqual(asset._bake_options("base_color", 32, 4, 0), (["BASE_COLOR"], 32, 4, 0))
        invalid = [((), 32, 1, 0), (("AO", "AO"), 32, 1, 0), (("EMIT",), 32, 1, 0),
                   (("AO",), 15, 1, 0), (("AO",), 32.5, 1, 0), (("AO",), 9000, 1, 0),
                   (("AO",), 32, 0, 0), (("AO",), 32, 1, -1), (("AO",), 32, 1, 17)]
        for args in invalid:
            with self.subTest(args=args), self.assertRaises(ValueError):
                asset._bake_options(*args)

    def test_public_normalization_rejects_invalid_input_before_blender(self):
        for objs in ([], [None], [SimpleNamespace(type="CAMERA")]):
            with self.subTest(objs=objs), self.assertRaises(ValueError):
                asset.normalize_external_mesh(objs)
        obj = mesh_stub()
        for kwargs in ({"merge_doubles": -1}, {"recalc_normals": 1}, {"drop_loose": "yes"},
                       {"target_height_m": 0}, {"up_axis": "W"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                asset.normalize_external_mesh([obj], **kwargs)
        with self.assertRaises(ValueError):
            asset.normalize_external_mesh([obj, obj])

    def test_public_remesh_rejects_bad_budget_before_blender(self):
        for kwargs in ({}, {"method": "TRIANGULATE"}, {"target_faces": 1.5}, {"target_faces": 0},
                       {"voxel_size": -1}, {"method": "VOXEL"}, {"target_faces": 10, "preserve_uv": "yes"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                asset.remesh_decimate(mesh_stub(), **kwargs)

    def test_public_uv_rejects_invalid_options_before_blender(self):
        for kwargs in ({"angle_limit": 90}, {"angle_limit": float("inf")}, {"island_margin": 1.1},
                       {"island_margin": -1}, {"uv_name": ""}, {"uv_name": " "}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                asset.smart_uv_rebuild(mesh_stub(), **kwargs)

    def test_public_bake_rejects_bad_sources_without_importing_blender(self):
        for sources in ([], [None]):
            with self.subTest(sources=sources), self.assertRaises(ValueError):
                asset.bake_maps(sources, mesh_stub(), size=16, margin_px=0)
        obj = mesh_stub()
        with self.assertRaises(ValueError):
            asset.bake_maps([obj], obj, size=16, margin_px=0)
        with self.assertRaises(ValueError):
            asset.bake_maps([], None, channels=["UNKNOWN"])

    def test_non_object_mesh_modes_are_rejected_before_any_blender_call(self):
        obj = mesh_stub()
        obj.mode = "EDIT"
        for operation in (lambda: asset.normalize_external_mesh([obj]),
                          lambda: asset.remesh_decimate(obj, target_faces=1),
                          lambda: asset.smart_uv_rebuild(obj),
                          lambda: asset.bake_maps([], obj),
                          lambda: asset.project_views_bake(obj, [])):
            with self.assertRaisesRegex(ValueError, "OBJECT mode"):
                operation()

    def test_public_projection_rejects_invalid_views_before_blender(self):
        for kwargs in ({"size": 15}, {"camera_gap_m": 0}, {"blend_mode": "UNKNOWN"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                asset.project_views_bake(mesh_stub(), [], **kwargs)
        with self.assertRaises(ValueError):
            asset.project_views_bake(mesh_stub(), [{"image": None, "direction": (0, -1, 0)}])

    def test_rgb_stats_do_not_confuse_alpha_with_nonempty_color(self):
        black = asset._pixel_stats([[0, 0, 0, 1]] * 4)
        self.assertEqual(black, {"min": 0., "max": 0., "mean": 0., "stddev": 0.})
        white = asset._pixel_stats([[1, 1, 1, 1]] * 4)
        self.assertEqual(white["max"], 1.)
        self.assertEqual(white["stddev"], 0.)
        varied = asset._pixel_stats([[0, 0, 0, 1], [1, 1, 1, 1]])
        self.assertEqual(varied["mean"], .5)
        self.assertEqual(varied["stddev"], .5)
        with self.assertRaises(ValueError):
            asset._pixel_stats([[float("nan"), 0, 0, 1]])

    def test_no_import_time_blender_dependencies_or_unimplemented_stubs(self):
        tree = ast.parse(Path(asset.__file__).read_text(encoding="utf-8"))

        def nodes(root):
            for node in ast.iter_child_nodes(root):
                yield node
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    yield from nodes(node)

        for node in nodes(tree):
            if isinstance(node, ast.Import):
                self.assertFalse({item.name.split(".")[0] for item in node.names} & {"bpy", "bmesh", "mathutils"})
            if isinstance(node, ast.ImportFrom):
                self.assertNotIn((node.module or "").split(".")[0], {"bpy", "bmesh", "mathutils"})
        self.assertFalse(any(isinstance(node, ast.Name) and node.id == "NotImplementedError" for node in ast.walk(tree)))

    def test_clean_subprocess_import_does_not_load_blender(self):
        root = str(Path(__file__).resolve().parents[2])
        code = "import sys; sys.path.insert(0, " + repr(root) + "); import dsh_blender_kit.mesh_asset; assert not ({'bpy','bmesh','mathutils'} & sys.modules.keys())"
        result = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_quality_metrics_are_documented_direct_return_extensions(self):
        expected = {"normalize_external_mesh": ["scaleApplied", "mergedVertices", "droppedLoose", "resolvedUpAxis", "resolvedForwardAxis", "axisSource"],
                    "remesh_decimate": ["reductionRatio", "uvPreserved"],
                    "smart_uv_rebuild": ["uvArea", "uvUtilization", "overlapCandidates"],
                    "bake_maps": ["channelStats", "socketLosses", "allChannelsNonEmpty"],
                    "project_views_bake": ["coverageRatio", "perViewCoverage"]}
        tree = ast.parse(Path(asset.__file__).read_text(encoding="utf-8"))
        for name, fields in expected.items():
            function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
            direct_returns = [node.value for node in function.body if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict)]
            keys = {key.value for value in direct_returns for key in value.keys if isinstance(key, ast.Constant)}
            for field in fields:
                with self.subTest(function=name, field=field):
                    self.assertIn(field, inspect.getdoc(getattr(asset, name)))
                    self.assertIn(field, keys)

    def test_colorspace_assigned_before_bake_or_pixel_write(self):
        tree = ast.parse(Path(asset.__file__).read_text(encoding="utf-8"))
        for name in ("bake_maps", "project_views_bake"):
            function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
            color_lines = [node.lineno for node in ast.walk(function) if isinstance(node, ast.Assign)
                           and any(isinstance(target, ast.Attribute) and isinstance(target.value, ast.Attribute)
                                   and target.value.attr == "colorspace_settings" for target in node.targets)]
            population_lines = [node.lineno for node in ast.walk(function) if isinstance(node, ast.Call)
                                and ((isinstance(node.func, ast.Name) and node.func.id == "bake") or
                                     (isinstance(node.func, ast.Attribute) and node.func.attr == "foreach_set"))]
            self.assertEqual(len(color_lines), 1)
            self.assertTrue(population_lines)
            self.assertLess(color_lines[0], min(population_lines))


class BlenderIntegrationTests(unittest.TestCase):
    def setUp(self):
        import bpy
        self.bpy = bpy
        self.before_objects = set(bpy.data.objects)
        self.before_meshes = set(bpy.data.meshes)
        self.before_materials = set(bpy.data.materials)
        self.before_images = set(bpy.data.images)

    def tearDown(self):
        for obj in set(self.bpy.data.objects) - self.before_objects:
            self.bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in set(self.bpy.data.meshes) - self.before_meshes:
            if mesh.users == 0:
                self.bpy.data.meshes.remove(mesh)
        for material in set(self.bpy.data.materials) - self.before_materials:
            if material.users == 0:
                self.bpy.data.materials.remove(material)
        for image in set(self.bpy.data.images) - self.before_images:
            self.bpy.data.images.remove(image)

    def box(self, name):
        from dsh_blender_kit.geo import make_box
        return make_box(name=name)

    @unittest.skipUnless(BLENDER_LOADED, "Requires bpy object parenting/matrix updates and bmesh welding/normals; offline run skips actual multipart normalization")
    def test_multipart_normalization_preserves_parent_and_ground(self):
        first, second = self.box("V8 Part A"), self.box("V8 Part B")
        second.parent = first
        second.location.z = 2
        result = asset.normalize_external_mesh([first, second], up_axis="Z", forward_axis="-Y", target_height_m=2)
        self.assertIs(second.parent, first)
        self.assertEqual(first.parent.type, "EMPTY")
        self.assertAlmostEqual(result["bboxWorld"]["min"][2], 0, places=5)
        self.assertAlmostEqual(result["heightM"], 2, places=5)
        self.assertEqual(result["partCount"], 2)

    @unittest.skipUnless(BLENDER_LOADED, "Requires bpy Decimate modifier application, evaluated depsgraph counts and UV custom-data propagation; offline run tests only search math")
    def test_decimate_reduces_budget_and_retains_uv(self):
        from dsh_blender_kit.geo import make_sphere
        obj = make_sphere(segments=24, rings=12, name="V8 Decimate")
        asset.smart_uv_rebuild(obj)
        result = asset.remesh_decimate(obj, target_faces=120, preserve_uv=True)
        self.assertLess(result["afterFaces"], result["beforeFaces"])
        self.assertTrue(result["uvPreserved"])
        self.assertAlmostEqual(result["reductionRatio"], 1 - result["afterFaces"] / result["beforeFaces"])

    @unittest.skipUnless(BLENDER_LOADED, "Requires bpy edit-mode uv.smart_project/uv.pack_islands operators and native UV layers; offline run tests area/island analysis only")
    def test_smart_uv_rebuild_reports_measured_area(self):
        result = asset.smart_uv_rebuild(self.box("V8 UV"), uv_name="V8 UV Layer")
        self.assertEqual(result["uvLayer"], "V8 UV Layer")
        self.assertGreater(result["islandCount"], 0)
        self.assertGreater(result["uvUtilization"], 0)
        self.assertEqual(result["overlapCandidates"], 0)

    @unittest.skipUnless(BLENDER_LOADED, "Requires Cycles selected-to-active EMIT/NORMAL/AO image baking and actual RNA material/scene restoration; no render or real pixel result is claimed offline")
    def test_metallic_base_bake_and_scene_material_restoration(self):
        high, low = self.box("V8 High"), self.box("V8 Low")
        low.scale *= .99
        material = self.bpy.data.materials.new("V8 Metal")
        material.use_nodes = True
        shader = next(node for node in material.node_tree.nodes if node.bl_idname == "ShaderNodeBsdfPrincipled")
        shader.inputs["Metallic"].default_value = 1
        shader.inputs["Base Color"].default_value = (1, .1, .02, 1)
        high.data.materials.append(material)
        original_mesh = high.data
        engine = self.bpy.context.scene.render.engine
        samples = self.bpy.context.scene.cycles.samples
        result = asset.bake_maps([high], low, channels=("BASE_COLOR", "NORMAL", "ROUGHNESS", "AO"), size=32, samples=1, margin_px=1)
        self.assertIs(high.data, original_mesh)
        self.assertIs(high.material_slots[0].material, material)
        self.assertEqual(self.bpy.context.scene.render.engine, engine)
        self.assertEqual(self.bpy.context.scene.cycles.samples, samples)
        self.assertGreater(result["channelStats"]["BASE_COLOR"]["max"], .1)
        self.assertTrue(result["allChannelsNonEmpty"])

    @unittest.skipUnless(BLENDER_LOADED, "Requires evaluated Blender mesh UVs, mathutils.BVHTree occlusion rays and Image.pixels buffer writes; offline run tests projection/coverage/blending math only")
    def test_front_back_projection_has_measured_contributions(self):
        obj = self.box("V8 Projection")
        views = []
        for name, direction, color in (("front", (0, -1, 0), (1, 0, 0, 1)), ("back", (0, 1, 0), (0, 0, 1, 1))):
            image = self.bpy.data.images.new("V8 " + name, width=4, height=4, alpha=True, float_buffer=True)
            image.colorspace_settings.name = "sRGB"
            image.pixels.foreach_set(np.tile(color, 16).astype(np.float32))
            image.update()
            views.append({"image": image, "direction": direction, "name": name})
        result = asset.project_views_bake(obj, views, size=32)
        self.assertEqual(result["viewsApplied"], ["front", "back"])
        self.assertGreater(result["coverageRatio"], .1)
        self.assertLess(result["coverageRatio"], 1.)  # grazing cube faces stay unknown
        self.assertTrue(all(item["coveredRatio"] > 0 for item in result["perViewCoverage"]))
        self.assertAlmostEqual(sum(item["coveredRatio"] for item in result["perViewCoverage"]), result["coverageRatio"])


if __name__ == "__main__":
    unittest.main()

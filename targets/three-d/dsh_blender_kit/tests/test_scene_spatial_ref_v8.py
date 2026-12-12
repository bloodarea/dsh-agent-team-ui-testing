"""Offline V8 spatial reference checks; bpy doubles do NOT certify real Blender."""

import ast
from math import atan2, degrees, pi, tan
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dsh_blender_kit import scene_spatial_ref as spatial


K50 = [[50 / 36, 0, 0.5], [0, 50 / 20.25, 0.5], [0, 0, 1]]


class MatrixDouble:
    def __init__(self, values=None):
        self.values = np.eye(4) if values is None else np.array(values, dtype=float)

    def __array__(self, dtype=None, copy=None):
        return np.array(self.values, dtype=dtype, copy=True if copy else None)

    @property
    def translation(self):
        return self.values[:3, 3]

    def to_euler(self, order):
        assert order == "XYZ"
        r = self.values
        return (atan2(r[2, 1], r[2, 2]), np.arcsin(-r[2, 0]), atan2(r[1, 0], r[0, 0]))


class ObjectDouble:
    def __init__(self, name, data):
        self.name, self.data = name, data
        self.type = "CAMERA" if getattr(data, "kind", None) == "camera" else "MESH"
        self._matrix = MatrixDouble()
        self.location, self.rotation_euler = (0, 0, 0), (0, 0, 0)

    @property
    def matrix_world(self):
        return self._matrix

    @matrix_world.setter
    def matrix_world(self, values):
        self._matrix = MatrixDouble(values)


class MeshDouble:
    def __init__(self, name):
        self.name = name

    def from_pydata(self, vertices, edges, faces):
        self.vertices, self.edges, self.faces = vertices, edges, faces

    def update(self):
        pass


class BpyDouble(ModuleType):
    def __init__(self):
        super().__init__("bpy")
        self.created, self.linked, self.meshes = [], [], []
        collection = SimpleNamespace(objects=SimpleNamespace(link=self.linked.append))
        render = SimpleNamespace(resolution_x=1920, resolution_y=1080,
                                 resolution_percentage=50, pixel_aspect_x=1, pixel_aspect_y=1)
        scene = SimpleNamespace(render=render, camera=None)
        self.context = SimpleNamespace(scene=scene, collection=collection,
                                       view_layer=SimpleNamespace(update=lambda: None,
                                       active_layer_collection=SimpleNamespace(collection=collection)))
        self.data = SimpleNamespace(objects=SimpleNamespace(new=self.new_object),
                                    meshes=SimpleNamespace(new=self.new_mesh),
                                    cameras=SimpleNamespace(new=lambda name: SimpleNamespace(kind="camera", type="PERSP")),
                                    collections={"Proxies": collection})

    def new_object(self, name, data):
        existing = {obj.name for obj in self.created}
        actual = name if name not in existing else name + ".001"
        obj = ObjectDouble(actual, data)
        self.created.append(obj)
        return obj

    def new_mesh(self, name):
        mesh = MeshDouble(name)
        self.meshes.append(mesh)
        return mesh


def synthetic_floor(height=0.0, width=80, rows=60, camera_position=(0, 6, 3), rotation=None):
    """Ray/plane intersection, independently generated at image pixel centres."""
    rotation = (atan2(6, 3), 0, pi) if rotation is None else rotation
    r = spatial._rotation_matrix(rotation)
    y, x = np.indices((rows, width))
    rays = np.stack((((x + 0.5) / width - 0.5) / K50[0][0],
                     -((y + 0.5) / rows - 0.5) / K50[1][1], -np.ones_like(x)), axis=-1)
    directions = rays @ r.T
    with np.errstate(divide="ignore", invalid="ignore"):
        depth = (height - camera_position[2]) / directions[:, :, 2]
    return np.where(depth > 0, depth, np.nan)


class CameraMath(unittest.TestCase):
    def test_known_50mm_sensor_fov_and_aspect(self):
        result = spatial._camera_parameters(K50, 1920, 1080)
        self.assertAlmostEqual(result["lens"], 50)
        self.assertEqual(result["sensorWidth"], 36)
        self.assertAlmostEqual(result["sensorHeight"], 20.25)
        self.assertAlmostEqual(result["fovXDeg"], 39.597752709049864)
        self.assertAlmostEqual(result["fovYDeg"], 22.895192527371208)
        self.assertAlmostEqual(result["aspectRatio"], 16 / 9)
        self.assertAlmostEqual(result["pixelAspectX"], result["pixelAspectY"])
        self.assertAlmostEqual(36 / (2 * tan(result["fovXDeg"] * pi / 360)), 50)

    def test_non_square_pixels_and_offcenter_principal_point_recover_k(self):
        k = [[1.2, 0, 0.37], [0, 1.8, 0.61], [0, 0, 1]]
        result = spatial._camera_parameters(k, 800, 600)
        fx = result["lens"] / result["sensorWidth"] * 800
        pixel_ratio = result["pixelAspectY"] / result["pixelAspectX"]
        fy = fx / pixel_ratio
        self.assertAlmostEqual(fx, 960)
        self.assertAlmostEqual(fy, 1080)
        self.assertAlmostEqual((400 - result["shiftX"] * 800) / 800, 0.37)
        self.assertAlmostEqual((300 + result["shiftY"] * 800 / pixel_ratio) / 600, 0.61)
        self.assertEqual(result["aspectRatio"], 4 / 3)

    def test_portrait_aspect(self):
        result = spatial._camera_parameters(K50, 600, 1000)
        self.assertEqual((result["width"], result["height"]), (600, 1000))
        self.assertEqual(result["aspectRatio"], 0.6)

    def test_invalid_intrinsics_rejected_without_bpy(self):
        invalid = [[], np.eye(2), np.zeros((3, 3)), [[1, 0, 0], [0, 0, 0], [0, 0, 1]],
                   [[1, 0.2, 0], [0, 1, 0], [0, 0, 1]],
                   [[1, 0, 0], [0, 1, 0], [0, 1, 1]], np.full((3, 3), np.nan)]
        for k in invalid:
            with self.subTest(k=k), self.assertRaises(ValueError):
                spatial.apply_intrinsics_to_camera(k)

    def test_invalid_dimensions_and_pixel_aspect(self):
        for width, height in [(0, 1080), (1920, -1), (100.5, 100), (True, 100)]:
            with self.subTest(width=width, height=height), self.assertRaises(ValueError):
                spatial._camera_parameters(K50, width, height)
        with self.assertRaises(ValueError):
            spatial._camera_parameters([[1e9, 0, .5], [0, 1, .5], [0, 0, 1]], 100, 100)

    def test_euler_matches_independent_axis_rotations(self):
        np.testing.assert_allclose(spatial._rotation_matrix((0, 0, pi / 2)) @ [1, 0, 0], [0, 1, 0], atol=1e-14)
        np.testing.assert_allclose(spatial._rotation_matrix((pi / 2, 0, 0)) @ [0, 0, -1], [0, 1, 0], atol=1e-14)


class DepthMath(unittest.TestCase):
    def test_pixel_center_and_metric_scale_example(self):
        depth = np.full((3, 3), 10.0)
        k = [[1, 0, .5], [0, 1, .5], [0, 0, 1]]
        full = spatial._backproject_depth(depth, k, 1, 1)
        shrunk = spatial._backproject_depth(depth, k, .52, 1)
        np.testing.assert_allclose(full[4], [0, 0, -10])
        np.testing.assert_allclose(shrunk[4], [0, 0, -5.2])
        np.testing.assert_allclose(shrunk, full * .52)
        expanded = spatial._backproject_depth(depth, k, 1 / .52, 1)
        np.testing.assert_allclose(expanded * .52, full)

    def test_camera_local_quadrants_and_pixel_reprojection(self):
        k = [[1.2, 0, .37], [0, 1.8, .61], [0, 0, 1]]
        points = spatial._backproject_depth(np.full((5, 7), 4), k, 1, 1)
        self.assertLess(points[0, 0], 0)
        self.assertGreater(points[0, 1], 0)
        self.assertTrue(np.all(points[:, 2] < 0))
        cols = (points[:, 0] / -points[:, 2] * k[0][0] + k[0][2]) * 7 - .5
        rows = (-points[:, 1] / -points[:, 2] * k[1][1] + k[1][2]) * 5 - .5
        np.testing.assert_allclose(cols, np.tile(np.arange(7), 5), atol=1e-12)
        np.testing.assert_allclose(rows, np.repeat(np.arange(5), 7), atol=1e-12)

    def test_stride_and_invalid_depth_samples(self):
        depth = np.ones((5, 7))
        depth[0, 0], depth[2, 2], depth[4, 6] = np.nan, -1, np.inf
        self.assertEqual(len(spatial._backproject_depth(depth, K50, 1, 2)), 9)

    def test_empty_depth_and_invalid_stride_rejected(self):
        for depth in [[], np.empty((0, 3)), [1, 2, 3], np.zeros((5, 5)), np.full((5, 5), np.nan)]:
            with self.subTest(depth=depth), self.assertRaises(ValueError):
                spatial.build_ground_from_depth(depth, intrinsics_norm=K50, patch_size=1)
        for stride in [0, -1, 1.5, True]:
            with self.subTest(stride=stride), self.assertRaises(ValueError):
                spatial._backproject_depth(np.ones((5, 5)), K50, 1, stride)

    def test_scale_rejects_nonpositive_and_nonfinite(self):
        for scale in [0, -1, float("nan"), float("inf"), True, "invalid"]:
            with self.subTest(scale=scale), self.assertRaises(ValueError):
                spatial._backproject_depth(np.ones((5, 5)), K50, scale, 1)

    def test_plane_recovers_height_with_outliers(self):
        rng = np.random.default_rng(5)
        xy = rng.uniform(-3, 3, (300, 2))
        floor = np.column_stack((xy, np.full(300, 1.75)))
        outliers = rng.uniform(-4, 4, (90, 3))
        result = spatial._fit_plane(np.concatenate((floor, outliers)), .002)
        self.assertAlmostEqual(result["origin"][2], 1.75, places=10)
        np.testing.assert_allclose(result["normal"], [0, 0, 1], atol=1e-12)
        self.assertAlmostEqual(result["inlierRatio"], 300 / 390)
        self.assertLess(result["reprojectionRmsM"], 1e-12)

    def test_sloping_plane_least_squares(self):
        x, y = np.meshgrid(np.linspace(-1, 1, 10), np.linspace(-2, 2, 10))
        points = np.column_stack((x.ravel(), y.ravel(), (1 + .2 * x + .1 * y).ravel()))
        result = spatial._fit_plane(points, .001)
        normal = np.array([-.2, -.1, 1]) / np.linalg.norm([-.2, -.1, 1])
        np.testing.assert_allclose(result["normal"], normal, atol=1e-12)
        self.assertAlmostEqual(np.dot(result["normal"], result["origin"]) / result["normal"][2], 1)

    def test_collinear_samples_rejected(self):
        with self.assertRaisesRegex(ValueError, "collinear"):
            spatial._fit_plane([[0, 0, 0], [1, 1, 1], [2, 2, 2]], .001)

    def test_supported_floor_preferred_over_larger_wall(self):
        a, b = np.meshgrid(np.linspace(-2, 2, 12), np.linspace(0, 3, 12))
        floor = np.column_stack((a.ravel(), b.ravel(), np.zeros(a.size)))
        wall = np.column_stack((np.full(a.size * 2, 4), np.tile(a.ravel(), 2), np.tile(b.ravel(), 2)))
        fit = spatial._fit_plane(np.concatenate((floor, wall)), .001)
        np.testing.assert_allclose(fit["normal"], [0, 0, 1], atol=1e-12)
        self.assertAlmostEqual(fit["origin"][2], 0)


class BlenderAdapterOffline(unittest.TestCase):
    def setUp(self):
        self.bpy = BpyDouble()
        self.patch = patch.dict(sys.modules, {"bpy": self.bpy})
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_create_camera_and_default_pose(self):
        result = spatial.apply_intrinsics_to_camera(K50)
        self.assertEqual(result["lens"], 50)
        self.assertEqual(result["sensorFit"], "HORIZONTAL")
        self.assertEqual(result["position"], [0, 6, 3])
        self.assertIs(result["camera"], self.bpy.context.scene.camera)
        self.assertEqual(self.bpy.context.scene.render.resolution_percentage, 100)
        world = np.asarray(result["camera"].matrix_world)
        np.testing.assert_allclose(world[:3, :3] @ [0, 0, -1], -np.array([0, 6, 3]) / np.sqrt(45), atol=1e-14)
        self.assertGreater((world[:3, :3] @ [0, 1, 0])[2], 0)
        np.testing.assert_allclose(world[:3, :3] @ [0, 0, -np.sqrt(45)] + world[:3, 3],
                                   [0, 0, 0], atol=1e-14)
        self.assertEqual(result["warnings"], [])

    def test_explicit_pose_scale_and_existing_camera_update(self):
        result = spatial.apply_intrinsics_to_camera(K50, width=800, height=450,
                                                    position=(1, 2, 3), rotation=(.1, .2, .3), scale_factor=.52)
        camera = result["camera"]
        np.testing.assert_allclose(result["position"], [.52, 1.04, 1.56])
        np.testing.assert_allclose(result["rotationEuler"], [.1, .2, .3])
        updated = spatial.apply_intrinsics_to_camera(K50, camera=camera, scale_factor=.52)
        self.assertIs(updated["camera"], camera)
        self.assertEqual(len(self.bpy.created), 1)
        np.testing.assert_allclose(updated["position"], result["position"])
        np.testing.assert_allclose(updated["rotationEuler"], result["rotationEuler"])

    def test_non_square_scene_pixel_aspect_written(self):
        k = [[1.2, 0, .37], [0, 1.8, .61], [0, 0, 1]]
        result = spatial.apply_intrinsics_to_camera(k, width=800, height=600)
        scene = self.bpy.context.scene
        self.assertAlmostEqual(scene.render.pixel_aspect_y / scene.render.pixel_aspect_x, 960 / 1080)
        self.assertAlmostEqual(result["camera"].data.shift_y, (.61 - .5) * 1.2 / 1.8)
        self.assertTrue(result["warnings"])

    def test_non_camera_rejected(self):
        with self.assertRaisesRegex(ValueError, "CAMERA"):
            spatial.apply_intrinsics_to_camera(K50, camera=SimpleNamespace(type="MESH"))

    def test_ground_requires_active_perspective_camera(self):
        with self.assertRaisesRegex(ValueError, "active perspective"):
            spatial.build_ground_from_depth(np.ones((5, 5)), intrinsics_norm=K50, patch_size=1)
        camera = spatial.apply_intrinsics_to_camera(K50)["camera"]
        camera.data.type = "ORTHO"
        with self.assertRaisesRegex(ValueError, "active perspective"):
            spatial.build_ground_from_depth(np.ones((5, 5)), intrinsics_norm=K50, patch_size=1)
        self.assertEqual(len(self.bpy.meshes), 0)

    def test_synthetic_depth_recovers_world_floor_and_editable_mesh(self):
        spatial.apply_intrinsics_to_camera(K50)
        result = spatial.build_ground_from_depth(synthetic_floor(.7), intrinsics_norm=K50, patch_size=3)
        self.assertAlmostEqual(result["heightM"], .7, places=11)
        np.testing.assert_allclose(result["planeNormal"], [0, 0, 1], atol=1e-12)
        self.assertEqual(result["inlierRatio"], 1)
        self.assertLess(result["reprojectionRmsM"], 1e-12)
        self.assertEqual(result["pointCount"], result["sampledPoints"])
        self.assertEqual(len(result["sampledWorldPoints"]), 64)
        self.assertEqual(len(result["object"].data.vertices), 4)
        vertices = np.asarray(result["object"].data.vertices) + result["object"].location
        np.testing.assert_allclose(vertices[:, 2], .7, atol=1e-12)
        self.assertEqual(result["warnings"], [])

    def test_depth_and_camera_translation_scale_together(self):
        depth = synthetic_floor(1)
        spatial.apply_intrinsics_to_camera(K50)
        full = spatial.build_ground_from_depth(depth, intrinsics_norm=K50, patch_size=4)
        spatial.apply_intrinsics_to_camera(K50, scale_factor=.52)
        shrunk = spatial.build_ground_from_depth(depth, intrinsics_norm=K50, patch_size=4, scale_factor=.52)
        self.assertAlmostEqual(shrunk["heightM"], .52, places=11)
        np.testing.assert_allclose(shrunk["sampledWorldPoints"], np.array(full["sampledWorldPoints"]) * .52, atol=1e-12)

    def test_sampled_world_points_follow_camera_matrix(self):
        spatial.apply_intrinsics_to_camera(K50, position=(2, 4, 6), rotation=(0, 0, pi / 2))
        result = spatial.build_ground_from_depth(np.full((8, 8), 2), intrinsics_norm=K50, patch_size=1)
        local = spatial._backproject_depth(np.full((8, 8), 2), K50, 1, 1)
        expected = np.column_stack((-local[:, 1], local[:, 0], local[:, 2])) + [2, 4, 6]
        np.testing.assert_allclose(result["sampledWorldPoints"], expected, atol=1e-12)
        self.assertAlmostEqual(result["heightM"], 4)

    def test_scaled_camera_uses_rigid_pose_only(self):
        camera = spatial.apply_intrinsics_to_camera(K50, position=(0, 0, 3), rotation=(0, 0, 0))["camera"]
        world = np.eye(4)
        world[:3, :3] *= 2
        world[:3, 3] = [0, 0, 3]
        camera.matrix_world = world
        result = spatial.build_ground_from_depth(np.full((8, 8), 2), intrinsics_norm=K50, patch_size=1)
        self.assertAlmostEqual(result["heightM"], 1)
        self.assertTrue(any("scale ignored" in text for text in result["warnings"]))

    def test_vertical_plane_warns(self):
        spatial.apply_intrinsics_to_camera(K50, position=(0, 0, 0), rotation=(pi / 2, 0, 0))
        result = spatial.build_ground_from_depth(np.full((8, 8), 2), intrinsics_norm=K50, patch_size=1)
        self.assertTrue(any("wall" in text for text in result["warnings"]))
        self.assertTrue(any("no floor height" in text for text in result["warnings"]))

    def test_boxes_editable_in_requested_collection_and_real_names(self):
        result = spatial.build_anchor_proxy_boxes({"anchors": [
            {"name": "Chair", "center": [1, 2, 3], "size": [2, 4, 6]},
            {"name": "Chair", "center": [0, 0, 0], "size": [2, 4, 6], "rotation": [0, 0, pi / 2]},
        ], "scale_note": "moge_metric_approx_0.52x"}, scale_factor=.52, collection="Proxies")
        self.assertEqual(result["boxCount"], 2)
        self.assertEqual(result["anchorSource"], "anchors_json")
        self.assertEqual(result["boxNames"], ["Chair", "Chair.001"])
        for obj in result["objects"]:
            self.assertEqual(obj.type, "MESH")
            self.assertEqual(len(obj.data.vertices), 8)
            self.assertEqual(len(obj.data.faces), 6)
            self.assertIn(obj, self.bpy.linked)
        np.testing.assert_allclose(result["anchors"][0]["bboxWorld"]["min"], [0, 0, 0])
        np.testing.assert_allclose(result["anchors"][0]["bboxWorld"]["max"], [1.04, 2.08, 3.12])
        np.testing.assert_allclose(result["anchors"][1]["bboxWorld"]["dimensions"], [2.08, 1.04, 3.12])

    def test_invalid_later_anchor_causes_no_partial_creation(self):
        with self.assertRaises(ValueError):
            spatial.build_anchor_proxy_boxes([{"center": [0, 0, 0], "size": [1, 1, 1]},
                                               {"center": [0, 0, 0], "size": [1, -1, 1]}])
        self.assertEqual(len(self.bpy.created), 0)

    def test_invalid_collection_rejected_before_creation(self):
        with self.assertRaises(ValueError):
            spatial.build_anchor_proxy_boxes([{"center": [0, 0, 0], "size": [1, 1, 1]}], collection="Missing")
        self.assertEqual(len(self.bpy.created), 0)

    def test_empty_anchor_sequence(self):
        result = spatial.build_anchor_proxy_boxes([])
        self.assertEqual(result["boxCount"], 0)
        self.assertEqual(result["objects"], [])


class AnchorMathAndStructure(unittest.TestCase):
    def test_axis_aligned_bounds(self):
        result = spatial._box_record({"center": [2, 3, 4], "size": [2, 4, 6]}, 0, 1, "Anchor")
        self.assertEqual(result["bboxWorld"]["min"], [1, 1, 1])
        self.assertEqual(result["bboxWorld"]["max"], [3, 5, 7])

    def test_general_rotation_bounds_contain_independent_eight_corners(self):
        anchor = {"center": [1, 2, 3], "size": [2, 4, 6], "rotation": [.2, -.4, .7]}
        result = spatial._box_record(anchor, 0, .52, "Anchor")
        x, y, z = anchor["rotation"]
        rx = np.array([[1, 0, 0], [0, np.cos(x), -np.sin(x)], [0, np.sin(x), np.cos(x)]])
        ry = np.array([[np.cos(y), 0, np.sin(y)], [0, 1, 0], [-np.sin(y), 0, np.cos(y)]])
        rz = np.array([[np.cos(z), -np.sin(z), 0], [np.sin(z), np.cos(z), 0], [0, 0, 1]])
        corners = np.array([(a, b, c) for a in [-1, 1] for b in [-2, 2] for c in [-3, 3]])
        corners = corners @ (rz @ ry @ rx).T * .52 + np.array([1, 2, 3]) * .52
        np.testing.assert_allclose(result["bboxWorld"]["min"], corners.min(axis=0))
        np.testing.assert_allclose(result["bboxWorld"]["max"], corners.max(axis=0))

    def test_invalid_anchors_rejected(self):
        for anchor in [{}, {"center": [0, 0], "size": [1, 1, 1]},
                       {"center": [0, 0, 0], "size": [0, 1, 1]},
                       {"center": [0, float("nan"), 0], "size": [1, 1, 1]},
                       {"center": [0, 0, 0], "size": [1, 1, 1], "rotation": [0, 0]},
                       {"center": [0, 0, 0], "size": [1, 1, 1], "name": ""}]:
            with self.subTest(anchor=anchor), self.assertRaises(ValueError):
                spatial._box_record(anchor, 0, 1, "Anchor")

    def test_no_module_scope_blender_dependencies_or_unimplemented_stubs(self):
        tree = ast.parse(Path(spatial.__file__).read_text(encoding="utf-8"))
        pending = list(tree.body)
        while pending:
            node = pending.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(node, ast.Import):
                self.assertTrue(all(alias.name.split(".")[0] not in {"bpy", "bmesh", "mathutils"} for alias in node.names))
            elif isinstance(node, ast.ImportFrom):
                self.assertNotIn((node.module or "").split(".")[0], {"bpy", "bmesh", "mathutils"})
            pending.extend(ast.iter_child_nodes(node))
        self.assertFalse(any(isinstance(node, ast.Name) and node.id == "NotImplementedError" for node in ast.walk(tree)))


if __name__ == "__main__":
    unittest.main()

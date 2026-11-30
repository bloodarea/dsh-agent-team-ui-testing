"""Pure geometry and structural contract tests; these do not validate Blender APIs."""

import ast
from collections import Counter
from contextlib import contextmanager
from math import cos, sin, pi
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace, ModuleType
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import dsh_blender_kit as kit
from dsh_blender_kit import geo, character, material, qa


def edge_counts(faces):
    return Counter(tuple(sorted((a, b))) for face in faces
                   for a, b in zip(face, face[1:] + face[:1]))


def signed_volume(vertices, faces):
    result = 0.0
    for face in faces:
        a = vertices[face[0]]
        for i in range(1, len(face) - 1):
            b, c = vertices[face[i]], vertices[face[i + 1]]
            result += (a[0] * (b[1] * c[2] - b[2] * c[1]) +
                       a[1] * (b[2] * c[0] - b[0] * c[2]) +
                       a[2] * (b[0] * c[1] - b[1] * c[0])) / 6
    return result


class PureGeometry(unittest.TestCase):
    def assert_closed(self, vertices, faces):
        self.assertTrue(all(count == 2 for count in edge_counts(faces).values()))
        self.assertTrue(all(len(face) == len(set(face)) for face in faces))
        self.assertGreater(signed_volume(vertices, faces), 0)

    def test_capped_cylinder(self):
        vertices, faces = geo._lathe_geometry([(1, -1), (1, 1)], 16)
        self.assertEqual((len(vertices), len(faces)), (32, 18))
        self.assert_closed(vertices, faces)
        self.assertAlmostEqual(signed_volume(vertices, faces), 16 * sin(2 * pi / 16))

    def test_axis_poles_are_welded(self):
        vertices, faces = geo._lathe_geometry([(0, -1), (1, 0), (0, 1)], 12)
        self.assertEqual((len(vertices), len(faces)), (14, 24))
        self.assert_closed(vertices, faces)

    def test_sphere_profile(self):
        profile = [(0, -1)] + [(cos(-pi / 2 + pi * i / 16), sin(-pi / 2 + pi * i / 16))
                               for i in range(1, 16)] + [(0, 1)]
        self.assert_closed(*geo._lathe_geometry(profile, 24, False))

    def test_uncapped_lathe_boundary(self):
        _, faces = geo._lathe_geometry([(1, 0), (1, 1)], 8, False)
        self.assertEqual(sum(count == 1 for count in edge_counts(faces).values()), 16)

    def test_invalid_profiles(self):
        for points, segments in [([], 8), ([(1, 0)], 8), ([(-1, 0), (1, 1)], 8),
                                  ([(0, 0), (0, 1)], 8), ([(1, 0), (1, 0)], 8),
                                  ([(1, 0), (1, float("nan"))], 8),
                                  ([(1, 0), (1, 1)], 2), ([(1, 0), (1, 1)], 3.5)]:
            with self.subTest(points=points, segments=segments), self.assertRaises(ValueError):
                geo._lathe_geometry(points, segments)

    def test_closed_dict_loft(self):
        lower = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
        upper = [(x, y, 2) for x, y, _ in lower]
        vertices, faces = geo._loft_geometry([{"points": lower, "closed": True}, {"points": upper, "closed": True}])
        self.assertEqual((len(vertices), len(faces)), (8, 6))
        self.assert_closed(vertices, faces)
        self.assertAlmostEqual(signed_volume(vertices, faces), 2)

    def test_raw_ring_loft(self):
        lower = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
        upper = [(x, y, 1) for x, y, _ in lower]
        self.assert_closed(*geo._loft_geometry([lower, upper]))

    def test_open_dict_loft(self):
        sections = [{"points": [(0, 0, 0), (1, 0, 0)], "closed": False},
                    {"points": [(0, 0, 1), (1, 0, 1)], "closed": False}]
        vertices, faces = geo._loft_geometry(sections)
        self.assertEqual((len(vertices), len(faces)), (4, 1))
        self.assertEqual(sum(count == 1 for count in edge_counts(faces).values()), 4)

    def test_mismatched_loft(self):
        for sections in [[], [[(0, 0, 0)]],
                         [[(0, 0, 0)] * 3, [(0, 0, 1)] * 4],
                         [{"points": [(0, 0, 0)] * 3, "closed": False},
                          {"points": [(0, 0, 1)] * 3, "closed": True}]]:
            with self.subTest(sections=sections), self.assertRaises(ValueError):
                geo._loft_geometry(sections)

    def test_humanoid_anchor_symmetry_and_height(self):
        anchors, _ = character._anchor_positions(1.8)
        self.assertEqual(len(anchors), 22)
        self.assertEqual(anchors["head_tip"], (0, 0, 1.8))
        for key, left in anchors.items():
            if key.endswith(".L"):
                right = anchors[key[:-1] + "R"]
                self.assertEqual(left, (-right[0], right[1], right[2]))
        self.assertGreater(anchors["head"][2], anchors["neck"][2])
        self.assertGreater(anchors["pelvis"][2], anchors["knee.L"][2])

    def test_rig_hierarchy_closed(self):
        anchors, _ = character._anchor_positions(1.75)
        previous = set()
        for name, head, tail, parent in character._bone_specs():
            self.assertIn(head, anchors)
            self.assertIn(tail, anchors)
            if parent:
                self.assertIn(parent, previous)
            previous.add(name)
        self.assertEqual(len(previous), 19)

    def test_invalid_proportions(self):
        for height, proportions in [(0, None), (1.8, {"heads": 0}), (1.8, {"heads": 30}),
                                     (1.8, {"leg_length": .85}), (1.8, {"unknown": 1})]:
            with self.subTest(proportions=proportions), self.assertRaises(ValueError):
                character._anchor_positions(height, proportions)

    def test_bmesh_symmetry_enum_mapping(self):
        for axis in "XYZ":
            self.assertEqual(character._symmetry_direction("NEGATIVE_" + axis), "-" + axis)
            self.assertEqual(character._symmetry_direction("POSITIVE_" + axis), axis)
            self.assertEqual(character._symmetry_direction("+" + axis), axis)
            self.assertEqual(character._symmetry_direction("-" + axis), "-" + axis)
        with self.assertRaises(ValueError):
            character._symmetry_direction("INVALID")

    def test_nearest_bone_distance(self):
        self.assertEqual(character._distance_to_segment((1, 0, 0), (0, 0, 0), (0, 0, 2)), 1)
        self.assertEqual(character._distance_to_segment((0, 0, 3), (0, 0, 0), (0, 0, 2)), 1)
        self.assertEqual(character._distance_to_segment((0, 0, 1), (0, 0, 0), (0, 0, 2)), 0)
        self.assertEqual(character._distance_to_segment((0, 0, 1), (0, 0, 0), (0, 0, 0)), 1)

    def test_bounds_structure(self):
        box = qa._bounds([(1, 2, 3), (-1, -2, 0)])
        self.assertEqual(box, {"min": [-1., -2., 0.], "max": [1., 2., 3.],
                               "center": [0., 0., 1.5], "dimensions": [2., 4., 3.]})
        self.assertTrue(all(type(value) is float for values in box.values() for value in values))

    def test_empty_nonfinite_bounds_rejected(self):
        for points in [[], [(0, 0, float("inf"))]]:
            with self.assertRaises(ValueError):
                qa._bounds(points)


class WorldBBoxWithMathTestDouble(unittest.TestCase):
    """Exercise the transformation contract, without claiming mathutils/bpy validation."""

    @contextmanager
    def vectors(self):
        module = ModuleType("mathutils")
        module.Vector = tuple
        with patch.dict(sys.modules, {"mathutils": module}):
            yield

    def box(self, transform=lambda x, y, z: (x, y, z)):
        class Matrix:
            def __matmul__(self, point):
                return transform(*point)
        return SimpleNamespace(bound_box=[(x, y, z) for x in (-1, 1)
                                          for y in (-1, 1) for z in (-1, 1)], matrix_world=Matrix())

    def test_rotation_negative_scale_translation(self):
        # Local scale(-2,3,4), then Rz(90°), then translation(10,20,30).
        obj = self.box(lambda x, y, z: (10 - 3 * y, 20 - 2 * x, 30 + 4 * z))
        with self.vectors():
            self.assertEqual(qa.world_bbox(obj), {"min": [7., 18., 26.], "max": [13., 22., 34.],
                                                   "center": [10., 20., 30.], "dimensions": [6., 4., 8.]})

    def test_unbounded_empty_at_world_origin(self):
        obj = self.box(lambda x, y, z: (10 + x, 20 + y, 30 + z))
        obj.bound_box = [(-1, -1, -1)] * 8
        with self.vectors():
            self.assertEqual(qa.world_bbox(obj)["min"], [10., 20., 30.])
            self.assertEqual(qa.world_bbox(obj)["dimensions"], [0., 0., 0.])

    def test_grounded_gap_and_tolerance(self):
        with self.vectors():
            obj = self.box(lambda x, y, z: (x, y, z + 1.001))
            result = qa.check_grounded(obj)
            self.assertTrue(result["ok"])
            self.assertAlmostEqual(result["gap"], .001)
            self.assertFalse(qa.check_grounded(obj, tolerance=.0001)["ok"])

    def test_overlap_and_contact(self):
        with self.vectors():
            a = self.box()
            b = self.box(lambda x, y, z: (x + 1, y, z))
            result = qa.overlaps(a, b)
            self.assertEqual(result, {"overlap": True, "volume": 4., "axes": [True, True, True]})
            contact = self.box(lambda x, y, z: (x + 2, y, z))
            self.assertEqual(qa.overlaps(a, contact), {"overlap": False, "volume": 0., "axes": [False, True, True]})
            self.assertFalse(qa.overlaps(a, b, tolerance=1.)["overlap"])


class KitStructuralContract(unittest.TestCase):
    def test_import_needs_no_blender(self):
        script = ("import sys; sys.path.insert(0, " + repr(str(ROOT)) + "); "
                  "import ast_sandbox; import dsh_blender_kit as k; "
                  "assert not any(m in sys.modules for m in ('bpy','bmesh','mathutils')); "
                  "assert all(hasattr(k, m) for m in k.__all__); print('NO_BPY_IMPORT_OK')")
        result = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("NO_BPY_IMPORT_OK", result.stdout)

    def test_public_functions_documented(self):
        expected = {
            "geo": "make_box make_cylinder make_sphere make_torus lathe_profile loft_sections sweep_tube hard_surface_bevel_cut boolean_clean mirror_and_weld",
            "character": "humanoid_blockout symmetrize_mesh create_rig_from_anchors bind_automatic_weights_clean",
            "material": "pbr_metal pbr_wood pbr_fabric pbr_glass pbr_skin pbr_painted pbr_emissive from_image_texture",
            "uv": "smart_uv_project pack_islands ensure_uv_layer",
            "qa": "world_bbox place_on recalc_normals_outside check_manifold scene_stats check_grounded overlaps",
        }
        for module, names in expected.items():
            for name in names.split():
                function = getattr(getattr(kit, module), name)
                self.assertTrue(callable(function))
                self.assertTrue(function.__doc__, module + "." + name)

    def test_socket_identifier_ignores_translated_labels(self):
        wrong = SimpleNamespace(identifier="Other", name="Base Color")
        correct = SimpleNamespace(identifier="Base Color", name="基础色")
        self.assertIs(material._socket([wrong, correct], "Base Color"), correct)
        with self.assertRaises(ValueError):
            material._socket([wrong], "Missing")

    def test_color_validation(self):
        self.assertEqual(material._rgba((.1, .2, .3)), (.1, .2, .3, 1.))
        for color in [(1, 2), (-1, 0, 0), (0, 0, float("nan")), (1, 1, 1, 2)]:
            with self.assertRaises(ValueError):
                material._rgba(color)

    def test_all_bpy_ops_have_scoped_context(self):
        found = []
        for path in (ROOT / "dsh_blender_kit").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                expression = ast.unparse(node.func)
                if not expression.startswith("bpy.ops."):
                    continue
                found.append(expression)
                parent = parents.get(node)
                scoped = False
                while parent is not None:
                    if isinstance(parent, ast.With):
                        for item in parent.items:
                            if isinstance(item.context_expr, ast.Call):
                                target = ast.unparse(item.context_expr.func)
                                scoped |= target in {"bpy.context.temp_override", "object_context"}
                    parent = parents.get(parent)
                self.assertTrue(scoped, f"{path.name}:{node.lineno} {expression}")
        self.assertGreater(len(found), 5)


if __name__ == "__main__":
    unittest.main()

"""V7 cape helper tests; Blender data APIs are replaced with minimal doubles."""

from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dsh_blender_kit import physics


class IdentityMatrix:
    def __matmul__(self, value):
        return tuple(value)


class FakeVertexGroup:
    def __init__(self, name, index):
        self.name, self.index, self.weights = name, index, {}

    def add(self, indices, weight, mode):
        for index in indices:
            self.weights[index] = (weight, mode)


class FakeVertexGroups(list):
    def new(self, name):
        group = FakeVertexGroup(name, len(self))
        self.append(group)
        return group

    def get(self, name):
        return next((group for group in self if group.name == name), None)


class FakeModifierCollection(list):
    def new(self, name, modifier_type=None, **kwargs):
        modifier_type = modifier_type or kwargs.get("type")
        modifier = SimpleNamespace(name=name, type=modifier_type)
        if modifier_type == "CLOTH":
            modifier.settings = SimpleNamespace()
        self.append(modifier)
        return modifier


class FakeMesh:
    def __init__(self, name):
        self.name = name
        self.vertices = []
        self.polygons = []
        self.users = 0

    def from_pydata(self, vertices, edges, faces):
        self.vertices = [SimpleNamespace(co=vertex, index=index)
                         for index, vertex in enumerate(vertices)]
        self.polygons = [SimpleNamespace(use_smooth=False, vertices=face)
                         for face in faces]

    def update(self):
        return None


class FakeObject:
    def __init__(self, name, mesh):
        self.name = name
        self.type = "MESH"
        self.mode = "OBJECT"
        self.data = mesh
        self.modifiers = FakeModifierCollection()
        self.vertex_groups = FakeVertexGroups()
        self.users_collection = []


class FakeObjectLinks(list):
    def link(self, obj):
        self.append(obj)
        obj.users_collection.append(self.owner)


class FakeCollection:
    def __init__(self):
        self.objects = FakeObjectLinks()
        self.objects.owner = self


class FakeBpy:
    def __init__(self):
        collection = FakeCollection()
        self.collection = collection
        self.data = SimpleNamespace(
            meshes=SimpleNamespace(new=lambda name: FakeMesh(name),
                                   remove=lambda mesh: None),
            objects=SimpleNamespace(new=lambda name, mesh: FakeObject(name, mesh),
                                    remove=lambda obj, do_unlink=True: None),
        )
        self.context = SimpleNamespace(
            collection=collection,
            scene=SimpleNamespace(frame_current=1),
            view_layer=SimpleNamespace(update=lambda: None),
        )


class CapeHelperTests(unittest.TestCase):
    def test_grid_is_connected_and_non_planar(self):
        vertices, faces = physics._cape_grid(
            0.0, 1.4, 0.2, shoulder_width=0.8, length=0.9,
            softness=0.8, columns=9, rows=7)
        self.assertEqual(len(vertices), 63)
        self.assertEqual(len(faces), 48)
        self.assertEqual({index for face in faces for index in face}, set(range(63)))
        self.assertGreater(max(point[1] for point in vertices)
                           - min(point[1] for point in vertices), 0.005)
        self.assertLess(min(point[2] for point in vertices), 0.55)

    def test_parameter_boundaries_are_explicit(self):
        with self.assertRaisesRegex(ValueError, "softness"):
            physics._cape_parameters(.8, .9, .006, 1.1, .3, 9, 7, 12, 1000)
        with self.assertRaisesRegex(ValueError, "max_ms"):
            physics._cape_parameters(.8, .9, .006, .5, .3, 9, 7, 12, 10001)
        with self.assertRaisesRegex(ValueError, "at least 3"):
            physics._cape_parameters(.8, .9, .006, .5, .3, 2, 7, 12, 1000)
        normalized = physics._cape_parameters(.8, .9, .006, .5, .3, 9, 7, 12, 1000)
        self.assertEqual(normalized["columns"], 9)
        self.assertEqual(normalized["rows"], 7)

    def _create_cape(self, rows):
        bpy = FakeBpy()
        body_collection = FakeCollection()
        body = SimpleNamespace(
            name="Body", type="MESH", mode="OBJECT", matrix_world=IdentityMatrix(),
            bound_box=[(-.4, -.2, 0), (.4, .2, 0), (-.4, -.2, 1.75), (.4, .2, 1.75)],
            modifiers=FakeModifierCollection(), users_collection=[body_collection],
        )
        bpy.context.collection = body_collection
        bpy_module = ModuleType("bpy")
        bpy_module.data, bpy_module.context = bpy.data, bpy.context
        mathutils = ModuleType("mathutils")
        mathutils.Vector = lambda value: tuple(value)
        settle = {"frames": [1, 2, 3], "advancedFrames": 3,
                  "truncated": False, "truncationReason": None,
                  "elapsedMs": 1.0, "startFrame": 1, "endFrame": 3}
        with patch.dict(sys.modules, {"bpy": bpy_module, "mathutils": mathutils}), \
                patch.object(physics, "_fit_cape_top_edge",
                             side_effect=lambda body, vertices, *args, **kwargs: vertices) as fit, \
                patch.object(physics, "step_simulation_bounded", return_value=settle):
            cape = physics.create_cape(body, shoulder_width=.8, length=.9,
                                       columns=5, rows=rows, settle_frames=3)
        return cape, body, fit

    def test_create_cape_builds_cloth_solidify_and_records_settle(self):
        cape, body, fit = self._create_cape(rows=4)
        self.assertEqual(fit.call_args.kwargs, {"fit_rows": 3})
        self.assertEqual(len(cape.data.vertices), 20)
        self.assertEqual(len(cape.data.polygons), 12)
        self.assertEqual([modifier.type for modifier in cape.modifiers],
                         ["CLOTH", "SOLIDIFY"])
        self.assertEqual(cape.vertex_groups.get("PIN_Collar").weights[0][0], 1.0)
        solid = cape.modifiers[-1]
        self.assertEqual(solid.thickness, .006)
        self.assertTrue(solid.use_rim)
        self.assertFalse(solid.use_even_offset)
        self.assertEqual(cape.kit_simulation_frames, 3)
        self.assertFalse(cape.kit_simulation_truncated)
        self.assertEqual([modifier.type for modifier in body.modifiers], ["COLLISION"])

    def test_ray_fit_covers_pin_rows_and_preserves_misses_and_free_rows(self):
        class Vector:
            def __init__(self, xyz):
                self.x, self.y, self.z = xyz

            def __add__(self, other):
                return Vector((self.x + other.x, self.y + other.y, self.z + other.z))

            def __mul__(self, scale):
                return Vector((self.x * scale, self.y * scale, self.z * scale))

            def normalized(self):
                return self

            def normalize(self):
                return None

        class Matrix:
            def __matmul__(self, value):
                return value

            def inverted(self):
                return self

            to_3x3 = inverted
            transposed = inverted

        original = [(column, 0, 1.4 - row * .04)
                    for row in range(4) for column in range(3)]
        for fit_rows in (1, 3):
            with self.subTest(fit_rows=fit_rows):
                ray_cast = Mock(side_effect=lambda origin, direction, **kwargs:
                                (origin.x != 2, Vector((origin.x, .1, origin.z)),
                                 Vector((0, 1, 0)), 0))
                evaluated = SimpleNamespace(matrix_world=Matrix(), ray_cast=ray_cast)
                body = SimpleNamespace(evaluated_get=lambda graph: evaluated)
                bpy = ModuleType("bpy")
                bpy.context = SimpleNamespace(evaluated_depsgraph_get=lambda: object())
                mathutils = ModuleType("mathutils")
                mathutils.Vector = Vector
                with patch.dict(sys.modules, {"bpy": bpy, "mathutils": mathutils}), \
                        patch.object(physics, "_world_bounds", return_value=((0, 0, 0), (2, .2, 2))):
                    fitted = physics._fit_cape_top_edge(
                        body, original.copy(), 3, 1.4, .1, .004, fit_rows=fit_rows)
                self.assertEqual(ray_cast.call_count, fit_rows * 3)
                for index, point in enumerate(fitted):
                    if index < fit_rows * 3 and index % 3 != 2:
                        self.assertAlmostEqual(point[1], .104)
                        self.assertEqual((point[0], point[2]),
                                         (original[index][0], original[index][2]))
                    else:
                        self.assertEqual(point, original[index])

    def test_pin_weights_release_gradually_and_leave_small_grid_hem_free(self):
        for rows in (3, 4, 5, 25):
            with self.subTest(rows=rows):
                cape, _, fit = self._create_cape(rows=rows)
                expected_weights = (1.0, .75, .5, .25)[:rows - 1]
                weights = cape.vertex_groups.get("PIN_Collar").weights
                self.assertEqual(len(weights), len(expected_weights) * 5)
                for row, weight in enumerate(expected_weights):
                    for column in range(5):
                        self.assertEqual(weights[row * 5 + column], (weight, "REPLACE"))
                self.assertTrue(all(index not in weights
                                    for index in range(len(expected_weights) * 5, rows * 5)))
                self.assertEqual(fit.call_args.kwargs,
                                 {"fit_rows": len(expected_weights)})
                self.assertEqual(cape.modifiers[0].settings.vertex_group_mass, "PIN_Collar")


if __name__ == "__main__":
    unittest.main()

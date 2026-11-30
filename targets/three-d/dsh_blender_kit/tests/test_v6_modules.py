"""Pure-Python V6 kit tests; Blender APIs are replaced with minimal doubles."""

from contextlib import contextmanager
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dsh_blender_kit import anim, gn, material, physics, qa, texture, uv


class Layers(list):
    def __init__(self, values=(), active=None):
        super().__init__(values)
        self.active = active


class RnaModifier:
    """Blender 5.3 shape: modifier IDProperties exist as methods but reject use."""

    def __init__(self, specs):
        items, properties, values = [], [], {}
        for name, interface_id, actual_id, value in specs:
            items.append(SimpleNamespace(name=name, identifier=interface_id,
                                         in_out="INPUT", item_type="SOCKET"))
            properties.append(SimpleNamespace(identifier=actual_id))
            values[actual_id] = SimpleNamespace(name=name, value=value)
        self.node_group = SimpleNamespace(interface=SimpleNamespace(items_tree=items))
        self.properties = SimpleNamespace(inputs=SimpleNamespace(
            bl_rna=SimpleNamespace(properties=properties), **values))
        self.legacy_attempts = []

    def keys(self):
        self.legacy_attempts.append("keys")
        raise TypeError("this type doesn't support IDProperties")

    def __setitem__(self, key, value):
        self.legacy_attempts.append(key)
        raise TypeError("id properties not supported for this type")


class NewModuleTests(unittest.TestCase):
    def test_gn_modifier_uses_named_rna_value_without_idproperties(self):
        modifier = RnaModifier([("Density", "Socket_3", "Socket_3", 1.0),
                                ("Seed", "Socket_4", "Socket_4", 7)])
        path = gn._modifier_value(modifier, "Density", 2.5, expected_socket_id="Socket_4")
        self.assertEqual(path, "modifier.properties.inputs.Socket_3.value")
        self.assertEqual(modifier.properties.inputs.Socket_3.value, 2.5)
        self.assertEqual(modifier.properties.inputs.Socket_4.value, 7)
        self.assertEqual(modifier.legacy_attempts, [])

    def test_gn_modifier_rna_resolves_renamed_real_identifier_by_name(self):
        modifier = RnaModifier([("Density", "Socket_3", "Socket_27", 1.0)])
        path = gn._modifier_value(modifier, "Density", 4.0)
        self.assertEqual(path, "modifier.properties.inputs.Socket_27.value")
        self.assertEqual(modifier.properties.inputs.Socket_27.value, 4.0)
        self.assertEqual(modifier.legacy_attempts, [])

    def test_gn_modifier_rna_error_reports_all_names_keys_and_paths(self):
        modifier = RnaModifier([("Density", "Socket_3", "Socket_27", 1.0),
                                ("Seed", "Socket_4", "Socket_4", 7)])
        # Existing socket with no value is not a writable input.
        del modifier.properties.inputs.Socket_27.value
        with self.assertRaises(RuntimeError) as raised:
            gn._modifier_value(modifier, "Density", 3.0)
        for text in ("Density", "Seed", "Socket_3", "Socket_27", "Socket_4",
                     "attempted paths", "available inputs", "interface inputs"):
            self.assertIn(text, str(raised.exception))
        self.assertEqual(modifier.properties.inputs.Socket_4.value, 7)

    def test_gn_modifier_rna_assignment_failure_is_not_hidden(self):
        class ReadOnlyValue:
            name = "Density"
            @property
            def value(self):
                return 1.0
            @value.setter
            def value(self, value):
                raise TypeError("measured assignment failure")
        modifier = RnaModifier([("Density", "Socket_3", "Socket_3", 1.0)])
        modifier.properties.inputs.Socket_3 = ReadOnlyValue()
        with self.assertRaisesRegex(RuntimeError, "resolved RNA value assignment failed.*measured assignment failure"):
            gn._modifier_value(modifier, "Density", 3.0)
        self.assertEqual(modifier.legacy_attempts, [])

    def test_gn_modifier_missing_name_does_not_write_other_inputs(self):
        modifier = RnaModifier([("Seed", "Socket_4", "Socket_4", 7)])
        with self.assertRaisesRegex(RuntimeError, "'Density'.*available inputs=.*Seed"):
            gn._modifier_value(modifier, "Density", 3.0, expected_socket_id="Socket_4")
        self.assertEqual(modifier.properties.inputs.Socket_4.value, 7)

    def test_gn_modifier_legacy_only_assigns_enumerated_named_key(self):
        class LegacyModifier(dict):
            def __setitem__(self, key, value):
                if key not in self:
                    raise AssertionError("must not create arbitrary keys")
                super().__setitem__(key, value)
        modifier = LegacyModifier(Socket_8=1.0, Socket_9=7)
        modifier.node_group = SimpleNamespace(interface=SimpleNamespace(items_tree=[
            SimpleNamespace(name="Density", identifier="Socket_8", in_out="INPUT"),
            SimpleNamespace(name="Seed", identifier="Socket_9", in_out="INPUT")]))
        self.assertEqual(gn._modifier_value(modifier, "Density", 2.0, expected_socket_id="Socket_9"),
                         "modifier['Socket_8']")
        self.assertEqual(modifier, {"Socket_8": 2.0, "Socket_9": 7})
        del modifier["Socket_8"]
        with self.assertRaisesRegex(RuntimeError, "Density.*Socket_8.*available inputs=.*Seed"):
            gn._modifier_value(modifier, "Density", 3.0)
        self.assertNotIn("Socket_8", modifier)

    def test_gn_failed_named_assignment_rolls_back_modifier_and_tree(self):
        removed_modifiers, removed_trees = [], []
        base = SimpleNamespace(type="MESH", data=SimpleNamespace(polygons=[SimpleNamespace(area=1.0)]),
                               modifiers=SimpleNamespace(remove=removed_modifiers.append))
        tree, modifier = object(), object()
        bpy = ModuleType("bpy")
        bpy.data = SimpleNamespace(node_groups=SimpleNamespace(
            remove=lambda value, do_unlink: removed_trees.append(value)))
        with patch.dict(sys.modules, {"bpy": bpy}), patch.object(
                gn, "_start", return_value=(tree, modifier, None, None, "Socket_0", "Socket_1")), patch.object(
                gn, "_interface", side_effect=["Socket_2", "Socket_3", "Socket_4"]), patch.object(
                gn, "_modifier_value", side_effect=RuntimeError("named input unavailable")):
            with self.assertRaisesRegex(RuntimeError, "named input unavailable"):
                gn.scatter_on_surface(base, SimpleNamespace(objects=[]), 1.0, 0, False)
        self.assertEqual(removed_modifiers, [modifier])
        self.assertEqual(removed_trees, [tree])

    def test_gn_integer_compare_cap_supports_measured_and_legacy_identifiers(self):
        for identifiers in (("A", "B"), ("A_INT", "B_INT")):
            with self.subTest(identifiers=identifiers):
                index, delete = SimpleNamespace(), SimpleNamespace()
                compare = SimpleNamespace(bl_idname="FunctionNodeCompare", inputs=[
                    SimpleNamespace(identifier=name, bl_idname="NodeSocketInt", default_value=None)
                    for name in identifiers])
                links = []
                with patch.object(gn, "_node", side_effect=[index, compare, delete]), patch.object(
                        gn, "_link", side_effect=lambda *args: links.append(args)):
                    self.assertIs(gn._cap_points(object(), object()), delete)
                self.assertEqual(compare.inputs[1].default_value, 20000)
                self.assertEqual((compare.data_type, compare.operation, delete.domain), ("INT", "GREATER_EQUAL", "POINT"))
                self.assertEqual(links[0][4], identifiers[0])

    def test_gn_curve_resample_count_supports_measured_menu_and_legacy_mode(self):
        class Sockets(list):
            def get(self, name):
                return next((socket for socket in self if socket.identifier == name), None)
        for menu in (True, False):
            with self.subTest(menu=menu):
                count = SimpleNamespace(identifier="Count", bl_idname="NodeSocketInt", default_value=0)
                mode = SimpleNamespace(identifier="Mode", bl_idname="NodeSocketMenu", default_value="Evaluated")
                resample = SimpleNamespace(bl_idname="GeometryNodeResampleCurve", inputs=Sockets([count] + ([mode] if menu else [])))
                info = SimpleNamespace(inputs=Sockets())
                tree, modifier = object(), object()
                bpy = ModuleType("bpy")
                with patch.dict(sys.modules, {"bpy": bpy}), patch.object(
                        gn, "_start", return_value=(tree, modifier, None, None, "Socket_0", "Socket_1")), patch.object(
                        gn, "_interface", return_value="Socket_2"), patch.object(gn, "_modifier_value"), patch.object(
                        gn, "_node", side_effect=[info, resample, SimpleNamespace(), SimpleNamespace()]), patch.object(
                        gn, "_link"), patch.object(gn, "_finish"):
                    self.assertIs(gn.curve_array(SimpleNamespace(type="CURVE"), SimpleNamespace(type="MESH"), 5), modifier)
                self.assertEqual(count.default_value, 5)
                self.assertEqual(mode.default_value if menu else resample.mode, "Count" if menu else "COUNT")

    def test_gn_area_and_budget_rejection(self):
        base = SimpleNamespace(type="MESH", data=SimpleNamespace(
            polygons=[SimpleNamespace(area=1.0), SimpleNamespace(area=2.0)]))
        self.assertEqual(gn._area(base), 3.0)
        self.assertEqual(gn._int(4, "count"), 4)
        collection = SimpleNamespace(objects=[])
        with self.assertRaisesRegex(gn.InstanceLimitError, "20,000") as raised:
            gn.scatter_on_surface(base, collection, density=7000, seed=0, align_normal=True)
        self.assertEqual(raised.exception.code, "INSTANCE_LIMIT_EXCEEDED")
        with self.assertRaisesRegex(gn.InstanceLimitError, "20,000"):
            gn.grid_array(base, (20, 20, 60), (1, 1, 1))
        with self.assertRaisesRegex(ValueError, "20,000"):
            gn.curve_array(SimpleNamespace(type="CURVE"), SimpleNamespace(type="MESH"), 20001)

    def test_gn_invalid_socket_is_explicit(self):
        with self.assertRaisesRegex(RuntimeError, "socket identifier is unavailable"):
            gn._socket([SimpleNamespace(identifier="other")], "Density", owner="Node")

    def test_gn_length_socket_accepts_distance_but_density_remains_strict(self):
        grid_size = SimpleNamespace(identifier="Size X", bl_idname="NodeSocketFloatDistance", type="VALUE")
        self.assertIs(gn._socket([grid_size], "Size X", gn.FLOAT_OR_DISTANCE_SOCKET_TYPES, "GeometryNodeMeshGrid"), grid_size)

        plain_float = SimpleNamespace(identifier="Size Y", bl_idname="NodeSocketFloat", type="VALUE")
        self.assertIs(gn._socket([plain_float], "Size Y", gn.FLOAT_OR_DISTANCE_SOCKET_TYPES, "GeometryNodeMeshGrid"), plain_float)

        density = SimpleNamespace(identifier="Density", bl_idname="NodeSocketFloat", type="VALUE")
        self.assertIs(gn._socket([density], "Density", "NodeSocketFloat", "GeometryNodeDistributePointsOnFaces"), density)
        wrong_density = SimpleNamespace(identifier="Density", bl_idname="NodeSocketFloatDistance", type="VALUE")
        with self.assertRaisesRegex(RuntimeError, "expected NodeSocketFloat$"):
            gn._socket([wrong_density], "Density", "NodeSocketFloat", "GeometryNodeDistributePointsOnFaces")

    def test_animation_degree_conversion_and_validation(self):
        radians = anim._euler_degrees((180, 0, 90), "rotation")
        self.assertAlmostEqual(radians[0], 3.141592653589793)
        self.assertAlmostEqual(radians[2], 1.5707963267948966)
        with self.assertRaises(ValueError):
            anim._euler_degrees((0, float("nan"), 0), "rotation")
        with self.assertRaises(ValueError):
            anim._frame(1.5)

    def test_sample_pose_frames_restores_original_scene_frame(self):
        class Scene:
            frame_current = 7
            objects = []
            def frame_set(self, frame):
                self.frame_current = frame
        scene = Scene()
        bpy = ModuleType("bpy")
        bpy.context = SimpleNamespace(scene=scene,
            view_layer=SimpleNamespace(update=lambda: None),
            evaluated_depsgraph_get=lambda: None)
        with patch.dict(sys.modules, {"bpy": bpy}):
            result = anim.sample_pose_frames([1, 3])
        self.assertEqual(result["sampledFrames"], [1, 3])
        self.assertEqual([row["frame"] for row in result["frames"]], [1, 3])
        self.assertEqual(result["frames"][0]["worldTransformDelta"], 0.0)
        self.assertEqual(scene.frame_current, 7)

    def test_physics_frame_step_normal_path(self):
        class Scene:
            def __init__(self):
                self.frames = []
            def frame_set(self, frame):
                self.frames.append(frame)
        scene = Scene()
        bpy = ModuleType("bpy")
        bpy.context = SimpleNamespace(scene=scene, view_layer=SimpleNamespace(update=lambda: None))
        with patch.dict(sys.modules, {"bpy": bpy}), patch.object(physics, "monotonic", return_value=0.0):
            result = physics.step_simulation_bounded(4, 6)
        self.assertEqual(result["frames"], [4, 5, 6])
        self.assertFalse(result["truncated"])
        self.assertEqual(result["advancedFrames"], 3)

    def test_physics_timeout_truncates_before_next_frame(self):
        scene = SimpleNamespace(frame_set=lambda frame: None)
        bpy = ModuleType("bpy")
        bpy.context = SimpleNamespace(scene=scene, view_layer=SimpleNamespace(update=lambda: None))
        with patch.dict(sys.modules, {"bpy": bpy}), patch.object(
                physics, "monotonic", side_effect=[0.0, 0.02, 0.03]):
            result = physics.step_simulation_bounded(1, 5, max_ms=10)
        self.assertEqual(result["frames"], [])
        self.assertTrue(result["truncated"])
        self.assertEqual(result["truncationReason"], "timeout")

    def test_physics_rigid_body_setup(self):
        rigid = SimpleNamespace()
        obj = SimpleNamespace(type="MESH", rigid_body=rigid)
        bpy = ModuleType("bpy")
        with patch.dict(sys.modules, {"bpy": bpy}):
            result = physics.setup_rigid_body(obj, "ACTIVE", "BOX", 3.5)
        self.assertIs(result, rigid)
        self.assertEqual((rigid.type, rigid.collision_shape, rigid.mass), ("ACTIVE", "BOX", 3.5))
        with patch.dict(sys.modules, {"bpy": bpy}), self.assertRaises(ValueError):
            physics.setup_rigid_body(obj, "DYNAMIC", "BOX", 1)

    def test_texture_channel_normalization_and_rejection(self):
        with patch.object(texture, "_normalize_channels", wraps=texture._normalize_channels) as normalize:
            self.assertEqual(texture._normalize_channels(("base_color", "normal")),
                             ("BASE_COLOR", "NORMAL"))
            normalize.reset_mock()
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                texture.bake_procedural_pbr(None, channels=("ALPHA",))
            normalize.assert_called_once_with(("ALPHA",))
            normalize.reset_mock()
            with self.assertRaises(ValueError):
                texture.bake_procedural_pbr(None, channels=("NORMAL", "normal"))
            normalize.assert_called_once_with(("NORMAL", "normal"))
            normalize.reset_mock()
            with self.assertRaisesRegex(ValueError, "size"):
                texture.bake_procedural_pbr(None, size=8)
            normalize.assert_not_called()

    def test_texture_size_validation_without_blender(self):
        with self.assertRaisesRegex(ValueError, "size"):
            texture.bake_procedural_pbr(None, size=8)
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            texture.bake_procedural_pbr(None, channels=("BOGUS",))

    def test_material_map_api_rejects_paths_before_blender_import(self):
        for path in ("C:\\textures\\wood.png", "assets/wood.png", "//server/share.png"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "filesystem path"):
                material.pbr_pbr_maps(path)

    def test_uv_stats_coverage_and_bounds(self):
        layer = SimpleNamespace(data=[SimpleNamespace(uv=uv) for uv in
                                      ((0, 0), (1, 0), (1, 1), (2, 0))])
        layers = Layers([layer], active=layer)
        obj = SimpleNamespace(type="MESH", data=SimpleNamespace(uv_layers=layers,
            polygons=[SimpleNamespace(loop_indices=(0, 1, 2)),
                      SimpleNamespace(loop_indices=(0, 1, 3))]))
        result = uv.uv_stats(obj)
        self.assertEqual(result["uvLayerCount"], 1)
        self.assertTrue(result["hasOutOfBoundsUv"])
        # (0,0)-(1,0)-(1,1) covers half the unit square; the second
        # triangle (0,0)-(1,0)-(2,0) is collinear and adds zero area.
        self.assertEqual(result["estimatedCoverage"], 0.5)
        self.assertEqual(result["zeroAreaIslandCount"], 0)

    def test_uv_stats_zero_area_island_and_no_layer(self):
        # A collapsed UV quad forms a single zero-area island.
        layer = SimpleNamespace(data=[SimpleNamespace(uv=(0, 0)) for _ in range(4)])
        obj = SimpleNamespace(type="MESH", data=SimpleNamespace(uv_layers=Layers([layer], layer),
            polygons=[SimpleNamespace(loop_indices=(0, 1, 2, 3))]))
        self.assertEqual(uv.uv_stats(obj)["zeroAreaIslandCount"], 1)
        empty = SimpleNamespace(type="MESH", data=SimpleNamespace(uv_layers=Layers(), polygons=[]))
        self.assertEqual(uv.uv_stats(empty), {"uvLayerCount": 0, "hasOutOfBoundsUv": False,
                                               "estimatedCoverage": 0.0, "zeroAreaIslandCount": 0})

    def test_external_image_checks_empty_and_loaded_images(self):
        empty_node = SimpleNamespace(type="TEX_IMAGE", name="Empty", image=None)
        loaded = SimpleNamespace(name="registered", source="FILE", has_data=True, packed_file=None)
        loaded_node = SimpleNamespace(type="TEX_IMAGE", name="Loaded", image=loaded)
        material_obj = SimpleNamespace(name="M", use_nodes=True,
            node_tree=SimpleNamespace(nodes=[empty_node, loaded_node]))
        obj = SimpleNamespace(material_slots=[SimpleNamespace(material=material_obj)])
        result = qa.check_external_images(obj)
        self.assertFalse(result["ok"])
        self.assertEqual(result["checked"], 2)
        self.assertEqual(result["missingImages"][0]["issue"], "empty_image")
        empty_node.image = loaded
        self.assertTrue(qa.check_external_images(obj)["ok"])

    def test_connectivity_support_and_disconnected_failure(self):
        class Matrix:
            def __init__(self, z):
                self.z = z
            def __matmul__(self, point):
                return (point[0], point[1], point[2] + self.z)
        corners = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
        lower = SimpleNamespace(name="base", bound_box=corners, matrix_world=Matrix(0))
        upper = SimpleNamespace(name="top", bound_box=corners, matrix_world=Matrix(1))
        mathutils = ModuleType("mathutils")
        mathutils.Vector = tuple
        with patch.dict(sys.modules, {"mathutils": mathutils}):
            result = qa.check_connectivity([lower, upper], [
                {"source": "base", "target": "top", "relation": "supports"}])
            disconnected = qa.check_connectivity([lower, upper], [])
        self.assertTrue(result["ok"])
        self.assertEqual(result["componentCount"], 1)
        self.assertFalse(disconnected["connected"])


if __name__ == "__main__":
    unittest.main()

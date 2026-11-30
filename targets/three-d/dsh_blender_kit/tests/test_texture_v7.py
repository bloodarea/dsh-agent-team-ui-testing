"""Bake pipeline contract tests with a small Blender graph fake."""
from contextlib import nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dsh_blender_kit import texture


class Socket:
    def __init__(self, node, identifier, default_value=None):
        self.node = node
        self.identifier = identifier
        self.default_value = default_value

    @property
    def links(self):
        return [link for link in self.node.tree.links if link.to_socket is self]

    @property
    def is_linked(self):
        return bool(self.links)


class SocketCollection(list):
    def get(self, identifier):
        return next((socket for socket in self if socket.identifier == identifier), None)


class Link:
    def __init__(self, from_socket, to_socket):
        self._from_socket = from_socket
        self._to_socket = to_socket
        self.valid = True

    @property
    def from_socket(self):
        if not self.valid:
            raise ReferenceError("Removed Blender NodeLink")
        return self._from_socket

    @property
    def to_socket(self):
        if not self.valid:
            raise ReferenceError("Removed Blender NodeLink")
        return self._to_socket


class Links(list):
    def new(self, from_socket, to_socket):
        for old in list(to_socket.links):
            self.remove(old)
        link = Link(from_socket, to_socket)
        self.append(link)
        return link

    def remove(self, link):
        super().remove(link)
        link.valid = False


class Node:
    def __init__(self, tree, kind):
        self.tree = tree
        self.bl_idname = kind
        self.select = False
        self.image = None
        self.mode = None
        self.is_active_output = True
        self.label = ""
        inputs, outputs = self._sockets(kind)
        self.inputs = SocketCollection(Socket(self, name, value) for name, value in inputs)
        self.outputs = SocketCollection(Socket(self, name, value) for name, value in outputs)

    @staticmethod
    def _sockets(kind):
        if kind == "ShaderNodeBsdfPrincipled":
            return ([
                ("Base Color", (0.8, 0.8, 0.8, 1.0)), ("Metallic", 0.0),
                ("Roughness", 0.5), ("Normal", (0.0, 0.0, 0.0)),
                ("Anisotropic", 0.0), ("Sheen Weight", 0.0),
                ("Sheen Roughness", 0.5), ("Coat Weight", 0.0),
                ("Coat Roughness", 0.03), ("Coat Normal", (0.0, 0.0, 0.0)),
            ], [("BSDF", None)])
        if kind == "ShaderNodeOutputMaterial":
            return ([("Surface", None), ("Volume", None), ("Displacement", None)], [])
        if kind == "ShaderNodeTexNoise":
            return ([("Vector", None)], [("Color", None), ("Fac", None)])
        if kind == "ShaderNodeTexImage":
            return ([("Vector", None)], [("Color", None), ("Alpha", None)])
        if kind == "ShaderNodeEmission":
            return ([("Color", (0.0, 0.0, 0.0, 1.0)), ("Strength", 1.0)], [("Emission", None)])
        if kind == "ShaderNodeSeparateColor":
            return ([("Color", None)], [("Red", None), ("Green", None), ("Blue", None), ("Alpha", None)])
        if kind == "ShaderNodeNormalMap":
            return ([("Color", None), ("Strength", 1.0)], [("Normal", None)])
        raise AssertionError("unexpected node type: " + kind)


class Nodes(list):
    def __init__(self, tree):
        super().__init__()
        self.tree = tree
        self.active = None

    def new(self, kind):
        node = Node(self.tree, kind)
        self.append(node)
        return node

    def remove(self, node):
        for link in list(self.tree.links):
            if link.from_socket.node is node or link.to_socket.node is node:
                self.tree.links.remove(link)
        if self.active is node:
            self.active = None
        super().remove(node)

    def clear(self):
        for node in list(self):
            self.remove(node)


class NodeTree:
    def __init__(self):
        self.links = Links()
        self.nodes = Nodes(self)


class Material:
    def __init__(self, name):
        self.name = name
        self.use_nodes = True
        self.node_tree = NodeTree()
        self.shader = self.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
        self.output = self.node_tree.nodes.new("ShaderNodeOutputMaterial")
        self.node_tree.links.new(self.shader.outputs.get("BSDF"), self.output.inputs.get("Surface"))
        self.source = self.node_tree.nodes.new("ShaderNodeTexNoise")
        self.node_tree.links.new(self.source.outputs.get("Color"), self.shader.inputs.get("Base Color"))
        self.node_tree.links.new(self.source.outputs.get("Fac"), self.shader.inputs.get("Roughness"))
        self.node_tree.links.new(self.source.outputs.get("Color"), self.shader.inputs.get("Normal"))
        self.node_tree.links.new(self.source.outputs.get("Fac"), self.shader.inputs.get("Coat Weight"))


class Pixels(list):
    def foreach_set(self, values):
        self[:] = values


class Image:
    def __init__(self, name, width, height, alpha, float_buffer):
        self.name = name
        self.size = (width, height)
        self.alpha = alpha
        self.float_buffer = float_buffer
        self.generated_type = None
        self.pixels = Pixels([0.0] * (width * height * 4))
        self.colorspace_settings = SimpleNamespace(name="sRGB", history=[])
        self._colorspace = "sRGB"
        self.colorspace_settings = ColorSpace(self)

    def update(self):
        return None


class ColorSpace:
    def __init__(self, image):
        self.image = image
        self._name = "sRGB"
        self.history = []

    @property
    def name(self):
        return self._name

    @name.setter
    def name(self, value):
        self._name = value
        self.history.append(value)


class Images(list):
    def new(self, name, width, height, alpha, float_buffer):
        image = Image(name, width, height, alpha, float_buffer)
        self.append(image)
        return image


class Fixture:
    def __init__(self, *, linked_base=True, metallic=1.0, bake_result=None, bake_error=None):
        self.material = Material("V7Material_test")
        self.material.shader.inputs.get("Metallic").default_value = metallic
        self.material.shader.inputs.get("Anisotropic").default_value = 0.42
        self.material.shader.inputs.get("Sheen Weight").default_value = 0.37
        self.material.shader.inputs.get("Sheen Roughness").default_value = 0.61
        self.material.shader.inputs.get("Coat Roughness").default_value = 0.14
        self.material.shader.inputs.get("Base Color").default_value = (0.3, 0.45, 0.7, 1.0)
        self.material.source.select = True
        self.material.node_tree.nodes.active = self.material.source
        if not linked_base:
            for link in list(self.material.shader.inputs.get("Base Color").links):
                self.material.node_tree.links.remove(link)
        self.obj = SimpleNamespace(type="MESH", name="V7Object_test",
                                   material_slots=[SimpleNamespace(material=self.material)])
        self.images = Images()
        self.bake_result = bake_result if bake_result is not None else {"FINISHED"}
        self.bake_error = bake_error
        self.bake_calls = []
        self.bpy = SimpleNamespace(data=SimpleNamespace(images=self.images,
                                                       materials=SimpleNamespace(new=lambda name: Material(name))))

        def bake(**kwargs):
            self.bake_calls.append(kwargs)
            if self.bake_error:
                raise self.bake_error
            for slot in self.obj.material_slots:
                tree = slot.material.node_tree
                node = tree.nodes.active
                if node is not None and node.bl_idname == "ShaderNodeTexImage" and node.image is not None:
                    image = node.image
                    channel = kwargs.get("type")
                    if channel == "ROUGHNESS":
                        self.assert_colorspace(image, "Non-Color")
                    if channel == "NORMAL":
                        self.assert_colorspace(image, "Non-Color")
                    count = image.size[0] * image.size[1]
                    values = []
                    for index in range(count):
                        v = 0.2 + 0.2 * (index % 7) / 6
                        values.extend((v, min(v + 0.1, 1.0), min(v + 0.2, 1.0), 1.0))
                    image.pixels[:] = values
            return self.bake_result

        self.bpy.ops = SimpleNamespace(object=SimpleNamespace(bake=bake))

    @staticmethod
    def assert_colorspace(image, expected):
        if image.colorspace_settings.name != expected:
            raise AssertionError(f"{image.name} baked with {image.colorspace_settings.name}, expected {expected}")

    def run(self, channels=("BASE_COLOR", "ROUGHNESS", "NORMAL")):
        with patch.dict(sys.modules, {"bpy": self.bpy}), \
             patch("dsh_blender_kit.uv.ensure_uv_layer", lambda obj: None), \
             patch("dsh_blender_kit._context.object_context", lambda objs: nullcontext()):
            return texture.bake_procedural_pbr(self.obj, size=16, channels=channels)


class TextureBakeV7Tests(unittest.TestCase):
    def test_non_color_is_set_once_before_baking(self):
        fixture = Fixture()
        result = fixture.run()
        for channel in ("ROUGHNESS", "NORMAL"):
            image = result["images"][channel]
            self.assertEqual(image.colorspace_settings.history, ["Non-Color"])
            self.assertEqual(image.colorspace_settings.name, "Non-Color")
        self.assertEqual(result["images"]["BASE_COLOR"].colorspace_settings.history, [])

    def test_linked_base_color_routes_through_emit_at_all_metallic_values(self):
        for metallic in (0.0, 0.5, 1.0):
            with self.subTest(metallic=metallic):
                fixture = Fixture(metallic=metallic)
                observed = []
                def inspect_emit(**kwargs):
                    observed.append(kwargs)
                    tree = fixture.material.node_tree
                    surface = fixture.material.output.inputs.get("Surface")
                    self.assertEqual(kwargs["type"], "EMIT")
                    self.assertEqual(len(surface.links), 1)
                    self.assertEqual(surface.links[0].from_socket.node.bl_idname, "ShaderNodeEmission")
                    color = surface.links[0].from_socket.node.inputs.get("Color")
                    self.assertEqual(color.links[0].from_socket.node, fixture.material.source)
                    self.assertEqual(fixture.material.shader.inputs.get("Metallic").default_value, metallic)
                    for node in tree.nodes:
                        if node.bl_idname == "ShaderNodeTexImage" and node.image.name.endswith("BASE_COLOR"):
                            node.image.pixels[:] = [0.4, 0.3, 0.2, 1.0] * (16 * 16)
                    return {"FINISHED"}
                fixture.bpy.ops.object.bake = inspect_emit
                result = fixture.run(("BASE_COLOR",))
                self.assertEqual(len(observed), 1)
                self.assertEqual(observed[0]["type"], "EMIT")
                self.assertEqual(fixture.material.output.inputs.get("Surface").links[0].from_socket.node, fixture.material.shader)
                self.assertEqual(fixture.material.shader.inputs.get("Metallic").default_value, metallic)
                self.assertEqual(result["images"]["BASE_COLOR"].pixels[:4], [0.4, 0.3, 0.2, 1.0])
                self.assertFalse(any(n.bl_idname == "ShaderNodeEmission" for n in fixture.material.node_tree.nodes))

    def test_unlinked_base_color_uses_constant_without_baking(self):
        fixture = Fixture(linked_base=False, metallic=1.0)
        result = fixture.run(("BASE_COLOR",))
        image = result["images"]["BASE_COLOR"]
        self.assertEqual(fixture.bake_calls, [])
        expected = [0.58383149, 0.70141072, 0.85430583, 1.0]
        for actual, want in zip(image.pixels[:4], expected):
            self.assertAlmostEqual(actual, want, places=6)
        for actual, want in zip(image.pixels[-4:], expected):
            self.assertAlmostEqual(actual, want, places=6)
        self.assertEqual(len(fixture.material.shader.inputs.get("Base Color").links), 1)
        self.assertIs(fixture.material.node_tree.nodes.active, fixture.material.source)
        self.assertTrue(fixture.material.source.select)

    def test_mixed_multi_material_base_color_routes_linked_and_constant_inputs(self):
        fixture = Fixture()
        second = Material("V7Material_constant")
        second.shader.inputs.get("Base Color").default_value = (0.1, 0.2, 0.3, 1.0)
        for link in list(second.shader.inputs.get("Base Color").links):
            second.node_tree.links.remove(link)
        second.source.select = True
        second.node_tree.nodes.active = second.source
        fixture.obj.material_slots.append(SimpleNamespace(material=second))
        observed = []

        def inspect_emit(**kwargs):
            observed.append(kwargs)
            for slot in fixture.obj.material_slots:
                material = slot.material
                surface = material.output.inputs.get("Surface")
                emission = surface.links[0].from_socket.node
                self.assertEqual(emission.bl_idname, "ShaderNodeEmission")
                color = emission.inputs.get("Color")
                if material is second:
                    self.assertFalse(color.is_linked)
                    self.assertEqual(color.default_value, (0.1, 0.2, 0.3, 1.0))
                else:
                    self.assertEqual(color.links[0].from_socket.node, material.source)
                material.node_tree.nodes.active.image.pixels[:] = [0.4, 0.3, 0.2, 1.0] * (16 * 16)
            return {"FINISHED"}

        fixture.bpy.ops.object.bake = inspect_emit
        fixture.run(("BASE_COLOR",))
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0]["type"], "EMIT")
        for slot in fixture.obj.material_slots:
            material = slot.material
            self.assertIs(material.output.inputs.get("Surface").links[0].from_socket.node, material.shader)
            self.assertFalse(any(n.bl_idname == "ShaderNodeEmission" for n in material.node_tree.nodes))
            self.assertIs(material.node_tree.nodes.active, material.source)
            self.assertTrue(material.source.select)

    def test_cancelled_bake_raises_contextual_error_and_restores_graph(self):
        fixture = Fixture(bake_result={"CANCELLED"})
        original_surface = fixture.material.output.inputs.get("Surface").links[0].from_socket
        original_roughness = fixture.material.shader.inputs.get("Roughness").links[0].from_socket
        with self.assertRaisesRegex(RuntimeError, r"V7Object_test.*V7Material_test.*BASE_COLOR"):
            fixture.run(("BASE_COLOR",))
        self.assertIs(fixture.material.output.inputs.get("Surface").links[0].from_socket, original_surface)
        self.assertIs(fixture.material.shader.inputs.get("Roughness").links[0].from_socket, original_roughness)
        self.assertFalse(any(n.bl_idname in ("ShaderNodeEmission", "ShaderNodeTexImage") for n in fixture.material.node_tree.nodes))
        self.assertEqual(fixture.images, [])
        self.assertIs(fixture.material.node_tree.nodes.active, fixture.material.source)
        self.assertTrue(fixture.material.source.select)

    def test_bake_exception_keeps_original_surface_and_removes_temporaries(self):
        fixture = Fixture(bake_error=RuntimeError("mock bake failure"))
        original_surface = fixture.material.output.inputs.get("Surface").links[0].from_socket
        with self.assertRaisesRegex(RuntimeError, "mock bake failure"):
            fixture.run(("BASE_COLOR",))
        self.assertIs(fixture.material.output.inputs.get("Surface").links[0].from_socket, original_surface)
        self.assertFalse(any(n.bl_idname in ("ShaderNodeEmission", "ShaderNodeTexImage") for n in fixture.material.node_tree.nodes))
        self.assertEqual(fixture.images, [])

    def test_success_preserves_unlinked_scalars_and_linked_coat_lobe(self):
        fixture = Fixture(metallic=0.73)
        shader = fixture.material.shader
        coat_source = shader.inputs.get("Coat Weight").links[0].from_socket
        expected = {name: shader.inputs.get(name).default_value for name in
                    ("Metallic", "Anisotropic", "Sheen Weight", "Sheen Roughness", "Coat Roughness")}
        fixture.run()
        self.assertIs(fixture.material.shader, shader)
        self.assertEqual({name: shader.inputs.get(name).default_value for name in expected}, expected)
        self.assertIs(shader.inputs.get("Coat Weight").links[0].from_socket, coat_source)
        self.assertTrue(shader.inputs.get("Coat Weight").is_linked)
        self.assertIs(fixture.material.node_tree.nodes.active, fixture.material.source)
        self.assertTrue(fixture.material.source.select)


    def test_unlinked_lobe_values_and_original_nodes_survive(self):
        fixture = Fixture()
        tree = fixture.material.node_tree
        shader = fixture.material.shader
        for link in list(shader.inputs.get("Coat Weight").links):
            tree.links.remove(link)
        shader.inputs.get("Coat Weight").default_value = 0.81
        original_nodes = list(tree.nodes)
        expected = {socket.identifier: socket.default_value for socket in shader.inputs}
        fixture.run()
        self.assertTrue(all(node in tree.nodes for node in original_nodes))
        self.assertEqual(len(tree.nodes), len(original_nodes) + 5)  # 3 images + separate + normal map
        self.assertEqual(sum(node.bl_idname == "ShaderNodeBsdfPrincipled" for node in tree.nodes), 1)
        self.assertEqual(sum(node.bl_idname == "ShaderNodeOutputMaterial" for node in tree.nodes), 1)
        self.assertEqual({socket.identifier: socket.default_value for socket in shader.inputs}, expected)
        self.assertFalse(shader.inputs.get("Coat Weight").is_linked)

    def test_rna_wrapper_equality_cleans_temporaries_and_restores_editor(self):
        class Handle:
            def __init__(self, node):
                object.__setattr__(self, "node", node)

            def __getattr__(self, name):
                return getattr(self.node, name)

            def __setattr__(self, name, value):
                setattr(self.node, name, value)

            def __eq__(self, other):
                return self.node is getattr(other, "node", other)

        class RnaNodes(Nodes):
            def __iter__(self):
                return (Handle(node) for node in list.__iter__(self))

        for cancelled in (False, True):
            with self.subTest(cancelled=cancelled):
                fixture = Fixture(bake_result={"CANCELLED"} if cancelled else {"FINISHED"})
                tree = fixture.material.node_tree
                nodes = RnaNodes(tree)
                nodes.extend(list(tree.nodes))
                nodes.active = tree.nodes.active
                tree.nodes = nodes
                if cancelled:
                    with self.assertRaisesRegex(RuntimeError, "CANCELLED"):
                        fixture.run()
                else:
                    fixture.run()
                self.assertFalse(any(node.bl_idname == "ShaderNodeEmission" for node in tree.nodes))
                self.assertIs(tree.nodes.active, fixture.material.source)
                self.assertTrue(fixture.material.source.select)
                self.assertEqual(len(fixture.images), 0 if cancelled else 3)

    def test_reconnect_exception_rolls_back_requested_channel_links(self):
        fixture = Fixture()
        tree = fixture.material.node_tree
        original_nodes = list(tree.nodes)
        original_links = [(link.from_socket, link.to_socket) for link in tree.links]
        original_new = tree.links.new
        failed = False

        def fail_once(from_socket, to_socket):
            nonlocal failed
            if from_socket.node.bl_idname == "ShaderNodeTexImage" and not failed:
                failed = True
                raise RuntimeError("mock reconnect failure")
            return original_new(from_socket, to_socket)

        tree.links.new = fail_once
        with self.assertRaisesRegex(RuntimeError, "mock reconnect failure"):
            fixture.run()
        self.assertEqual(list(tree.nodes), original_nodes)
        self.assertCountEqual([(link.from_socket, link.to_socket) for link in tree.links], original_links)
        self.assertEqual(fixture.images, [])
        self.assertIs(tree.nodes.active, fixture.material.source)
        self.assertTrue(fixture.material.source.select)


if __name__ == "__main__":
    unittest.main()

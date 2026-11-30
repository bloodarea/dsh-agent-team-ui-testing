"""Pure-Python shader graph/compatibility tests; no Blender import required."""
import ast
import inspect
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dsh_blender_kit import material


SOCKETS = {
    "ShaderNodeBsdfPrincipled": (
        "Base Color|Metallic|Roughness|IOR|Alpha|Normal|Anisotropic|Sheen Weight|Sheen Roughness|"
        "Coat Weight|Coat Roughness|Coat Normal|Transmission Weight|Subsurface Weight|"
        "Subsurface Radius|Emission Color|Emission Strength", "BSDF"),
    "ShaderNodeOutputMaterial": ("Surface", ""),
    "ShaderNodeTexCoord": ("", "Generated|Normal|UV"),
    "ShaderNodeMapping": ("Vector|Scale", "Vector"),
    "ShaderNodeTexNoise": ("Vector|Scale|Detail|Roughness", "Fac|Color"),
    "ShaderNodeTexWave": ("Vector|Scale|Distortion|Detail|Detail Scale", "Fac|Color"),
    "ShaderNodeTexVoronoi": ("Vector|Scale", "Distance|Color|Position"),
    "ShaderNodeMixRGB": ("Fac|Color1|Color2", "Color"),
    "ShaderNodeBump": ("Strength|Distance|Height|Normal", "Normal"),
    "ShaderNodeValToRGB": ("Fac", "Color|Alpha"),
    "ShaderNodeSeparateXYZ": ("Vector", "X|Y|Z"),
    "ShaderNodeMath": ("Value|Value_001|Value_002", "Value"),
}


class Socket:
    def __init__(self, identifier, node):
        self.identifier = identifier
        self.node = node
        self.default_value = None


class Node:
    def __init__(self, kind):
        self.bl_idname = kind
        ins, outs = SOCKETS[kind]
        self.inputs = [Socket(name, self) for name in ins.split("|") if name]
        self.outputs = [Socket(name, self) for name in outs.split("|") if name]
        self.label = ""
        self.color_ramp = SimpleNamespace(elements=[
            SimpleNamespace(position=0.0, color=None), SimpleNamespace(position=1.0, color=None)])


class Nodes(list):
    def new(self, kind):
        node = Node(kind)
        self.append(node)
        return node


class Links(list):
    def new(self, source, target):
        # NodeLinks.new defaults to verify_limits=True: scalar inputs have one link.
        self[:] = [(a, b) for a, b in self if b is not target]
        self.append((source, target))


class MaterialTests(unittest.TestCase):
    def setUp(self):
        self.created = []
        def new(name):
            value = SimpleNamespace(name=name, node_tree=SimpleNamespace(nodes=Nodes(), links=Links()))
            self.created.append(value)
            return value
        self.mock_bpy = SimpleNamespace(data=SimpleNamespace(materials=SimpleNamespace(new=new)))
        self.bpy_patch = patch.dict(sys.modules, {"bpy": self.mock_bpy})
        self.bpy_patch.start()
        self.addCleanup(self.bpy_patch.stop)

    def nodes(self, mat, kind):
        return [n for n in mat.node_tree.nodes if n.bl_idname == kind]

    def input_value(self, node, name):
        return material._socket(node.inputs, name).default_value

    def incoming(self, mat, node, name):
        return [a for a, b in mat.node_tree.links if b.node is node and b.identifier == name]

    def test_ceramic_has_varying_clearcoat_and_relief(self):
        mat = material.pbr_ceramic()
        shader = self.nodes(mat, "ShaderNodeBsdfPrincipled")[0]
        for socket in ("Coat Weight", "Coat Roughness", "Coat Normal", "Base Color", "Normal", "Roughness"):
            self.assertEqual(len(self.incoming(mat, shader, socket)), 1, socket)
        self.assertTrue(any("Clearcoat" in n.label for n in mat.node_tree.nodes))
        self.assertGreaterEqual(len(self.nodes(mat, "ShaderNodeTexNoise")), 2)

    def test_stone_contains_distinct_weathering_scales_and_recessed_pores(self):
        mat = material.pbr_stone()
        textures = self.nodes(mat, "ShaderNodeTexNoise") + self.nodes(mat, "ShaderNodeTexVoronoi")
        scales = {self.input_value(node, "Scale") for node in textures}
        self.assertGreaterEqual(len(scales), 3)
        self.assertGreater(max(scales) / min(scales), 20)
        self.assertEqual(len(self.nodes(mat, "ShaderNodeBump")), 3)
        pits = next(n for n in mat.node_tree.nodes if n.label == "Small pore cavities")
        self.assertLess(pits.color_ramp.elements[1].position, 0.3)

    def test_metal_has_cast_and_directional_scratch_layers(self):
        mat = material.pbr_metal()
        self.assertGreaterEqual(len(self.nodes(mat, "ShaderNodeTexNoise")), 3)
        self.assertGreaterEqual(len(self.nodes(mat, "ShaderNodeBump")), 2)
        mappings = self.nodes(mat, "ShaderNodeMapping")
        self.assertIn((1, 0.2, 0.012), [self.input_value(n, "Scale") for n in mappings])
        groove = next(n for n in mat.node_tree.nodes if n.label == "Contrasted brush grooves")
        self.assertAlmostEqual(groove.color_ramp.elements[1].position - groove.color_ramp.elements[0].position, 0.24)
        shader = self.nodes(mat, "ShaderNodeBsdfPrincipled")[0]
        self.assertEqual(self.input_value(shader, "Metallic"), 1)
        self.assertTrue(self.incoming(mat, shader, "Roughness"))

    def test_wood_uses_local_normal_to_select_end_grain(self):
        mat = material.pbr_wood()
        rings = self.nodes(mat, "ShaderNodeTexWave")[0]
        self.assertEqual((rings.wave_type, rings.rings_direction), ("RINGS", "Z"))
        self.assertEqual(len(self.nodes(mat, "ShaderNodeSeparateXYZ")), 1)
        selector = next(n for n in mat.node_tree.nodes if n.label == "Side fibres / exposed end grain")
        self.assertTrue(self.incoming(mat, selector, "Fac"))
        self.assertGreaterEqual(len(self.nodes(mat, "ShaderNodeBump")), 2)

    def test_fabric_has_two_mappings_two_axes_chained_normals_and_sheen(self):
        mat = material.pbr_fabric()
        waves = self.nodes(mat, "ShaderNodeTexWave")
        self.assertEqual({n.bands_direction for n in waves}, {"X", "Y"})
        self.assertEqual(len(self.nodes(mat, "ShaderNodeMapping")), 4)
        bumps = self.nodes(mat, "ShaderNodeBump")
        self.assertEqual(len(bumps), 3)
        self.assertTrue(self.incoming(mat, bumps[1], "Normal"))
        shader = self.nodes(mat, "ShaderNodeBsdfPrincipled")[0]
        self.assertGreater(self.input_value(shader, "Sheen Weight"), 0)

    def test_painted_works_without_engine_specific_pointiness(self):
        mat = material.pbr_painted()
        self.assertEqual(len(self.nodes(mat, "ShaderNodeTexNoise")), 3)
        self.assertEqual(len(self.nodes(mat, "ShaderNodeBump")), 2)
        shader = self.nodes(mat, "ShaderNodeBsdfPrincipled")[0]
        self.assertTrue(self.incoming(mat, shader, "Base Color"))
        self.assertTrue(self.incoming(mat, shader, "Roughness"))

    def test_all_six_graphs_are_procedural_connected_and_bakeable(self):
        for recipe in (material.pbr_metal, material.pbr_wood, material.pbr_fabric,
                       material.pbr_painted, material.pbr_ceramic, material.pbr_stone):
            with self.subTest(recipe=recipe.__name__):
                mat = recipe()
                shader = self.nodes(mat, "ShaderNodeBsdfPrincipled")[0]
                self.assertEqual(len(self.nodes(mat, "ShaderNodeOutputMaterial")), 1)
                for socket in ("Base Color", "Roughness", "Normal"):
                    self.assertEqual(len(self.incoming(mat, shader, socket)), 1, socket)
                self.assertFalse(any(n.bl_idname == "ShaderNodeTexImage" for n in mat.node_tree.nodes))
                # Every procedural texture must receive explicit coordinates.
                for node in mat.node_tree.nodes:
                    if node.bl_idname in ("ShaderNodeTexNoise", "ShaderNodeTexWave", "ShaderNodeTexVoronoi"):
                        self.assertTrue(self.incoming(mat, node, "Vector"))

    def test_invalid_parameters_rejected_without_creating_datablocks(self):
        cases = [(material.pbr_ceramic, "glaze", -0.1),
                 (material.pbr_ceramic, "glaze_scale", 0),
                 (material.pbr_ceramic, "glaze_scale", None),
                 (material.pbr_stone, "pore_scale", None),
                 (material.pbr_wood, "grain_scale", None),
                 (material.pbr_fabric, "weave_scale", None),
                 (material.pbr_ceramic, "micro_detail", float("nan")),
                 (material.pbr_stone, "weathering", 1.1),
                 (material.pbr_stone, "pore_scale", float("inf")),
                 (material.pbr_stone, "bump_strength", -1),
                 (material.pbr_metal, "micro_detail", 2),
                 (material.pbr_wood, "grain_scale", 0),
                 (material.pbr_fabric, "weave_scale", -1),
                 (material.pbr_painted, "coat", None)]
        for recipe, key, value in cases:
            with self.subTest(recipe=recipe.__name__, key=key), self.assertRaises(ValueError):
                recipe(**{key: value})
        self.assertEqual(self.created, [])

    def test_invalid_common_parameters_rejected_before_bpy_import(self):
        with patch.dict(sys.modules, {"bpy": None}):
            for recipe in (material.pbr_ceramic, material.pbr_stone, material.pbr_metal,
                           material.pbr_wood, material.pbr_fabric, material.pbr_painted):
                for key, value in (("roughness", -1), ("base_color", (1, 2)),
                                   ("base_color", None), ("roughness", None)):
                    with self.subTest(recipe=recipe.__name__, key=key), self.assertRaises(ValueError):
                        recipe(**{key: value})

    def test_existing_recipe_signatures_remain_compatible(self):
        expected = {
            "pbr_metal": "name base_color metallic roughness micro_detail",
            "pbr_wood": "name base_color roughness grain_scale bump_strength",
            "pbr_fabric": "name base_color roughness weave_scale bump_strength",
            "pbr_glass": "name base_color roughness ior transmission",
            "pbr_skin": "name base_color roughness subsurface pore_scale",
            "pbr_painted": "name base_color metallic roughness coat wear",
            "pbr_emissive": "name base_color emission_color emission_strength roughness",
            "from_image_texture": "image name base_color roughness metallic use_alpha",
        }
        for name, params in expected.items():
            self.assertEqual(list(inspect.signature(getattr(material, name)).parameters), params.split())
        material.pbr_metal("M", (0.3, 0.4, 0.5), 0.8, 0.4, micro_detail=0)
        material.pbr_wood("W", (0.3, 0.1, 0.04), 0.5, grain_scale=4, bump_strength=0)
        material.pbr_fabric("F", (0.1, 0.2, 0.3), 0.9, weave_scale=90, bump_strength=0)
        material.pbr_painted("P", (0.1, 0.2, 0.3), 0.2, 0.3, coat=0, wear=0)

    def test_glass_preserves_transmission_and_opts_into_eevee_refraction(self):
        mat = material.pbr_glass(ior=1.45, transmission=0.9)
        shader = self.nodes(mat, "ShaderNodeBsdfPrincipled")[0]
        self.assertEqual(self.input_value(shader, "IOR"), 1.45)
        self.assertEqual(self.input_value(shader, "Transmission Weight"), 0.9)
        self.assertEqual(self.input_value(shader, "Roughness"), 0.05)
        self.assertTrue(mat.use_raytrace_refraction)

    def test_module_has_no_top_level_blender_dependency(self):
        tree = ast.parse(inspect.getsource(material))
        for node in tree.body:
            if isinstance(node, ast.Import):
                self.assertFalse(any(alias.name == "bpy" for alias in node.names))
            if isinstance(node, ast.ImportFrom):
                self.assertNotEqual(node.module, "bpy")


if __name__ == "__main__":
    unittest.main()

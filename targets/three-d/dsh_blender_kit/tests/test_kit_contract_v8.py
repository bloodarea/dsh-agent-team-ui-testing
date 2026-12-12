"""Frozen V8 continuation signatures; run in ordinary Python with -B."""

import ast
import importlib
import inspect
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import dsh_blender_kit
from ast_sandbox import _KIT_MODULES


# Literal strings intentionally duplicate the public signatures: any drift in
# parameter names, parameter kinds or defaults must fail the contract check.
EXPECTED_SIGNATURES = {
    "mesh_asset": {
        "normalize_external_mesh": "(objs, *, target_height_m=None, up_axis='Y', forward_axis='-Y', recalc_normals=True, merge_doubles=1e-05, drop_loose=True)",
        "remesh_decimate": "(obj, *, target_faces=None, voxel_size=None, method='DECIMATE', preserve_uv=False)",
        "smart_uv_rebuild": "(obj, *, angle_limit=66.0, island_margin=0.02, uv_name='UVMap')",
        "bake_maps": "(high_objs, low_obj, *, channels=('BASE_COLOR', 'NORMAL', 'ROUGHNESS', 'AO'), size=1024, samples=16, margin_px=8)",
        "project_views_bake": "(obj, views, *, size=1024, blend_mode='FRONT_FIRST', camera_gap_m=2.0)",
    },
    "human_rig_motion": {
        "parse_smplh_npz": "(path, *, model='smplh')",
        "build_armature_from_motion": "(motion, *, fps=30, name='MotionRig', bone_scale=1.0, collection=None)",
        "align_mesh_to_rig": "(mesh_objs, armature_obj, *, bind=True, height_normalize=True, clearance=0.002)",
    },
    "scene_spatial_ref": {
        "apply_intrinsics_to_camera": "(intrinsics_norm, *, width=None, height=None, camera=None, position=None, rotation=None, scale_factor=1.0, name='SpatialRefCamera')",
        "build_ground_from_depth": "(depth, *, intrinsics_norm, scale_factor=1.0, patch_size=16, name='GroundPlane')",
        "build_anchor_proxy_boxes": "(anchors, *, scale_factor=1.0, collection=None, prefix='Anchor')",
    },
    "cloth_collision": {
        "build_occluded_vertex_group": "(body_obj, garment_obj, *, name='Occluded', offset_m=0.002)",
        "apply_mask_modifier": "(body_obj, group_name='Occluded', *, invert=True)",
        "transfer_weights_corrective_smooth": "(garment_obj, body_obj, *, transfer_data_type='VGROUP_WEIGHTS', smooth_factor=0.5, smooth_repeat=3)",
        "bvh_between_meshes": "(mesh_a, mesh_b, *, frames=None, tolerance_mm=0.0, use_evaluated=True)",
    },
}


def _module_scope_nodes(tree):
    """Walk import-time control flow, excluding deferred function bodies."""
    for node in ast.iter_child_nodes(tree):
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            yield from _module_scope_nodes(node)


class KitContractV8(unittest.TestCase):
    def test_modules_import_and_export(self):
        for name, functions in EXPECTED_SIGNATURES.items():
            with self.subTest(module=name):
                module = importlib.import_module("dsh_blender_kit." + name)
                self.assertIs(getattr(dsh_blender_kit, name), module)
                self.assertIn(name, dsh_blender_kit.__all__)
                self.assertEqual(set(module.__all__), set(functions))

    def test_single_source_registry(self):
        expected = frozenset({
            "geo", "character", "material", "uv", "qa", "gn", "anim",
            "physics", "texture", "lookdev", "mesh_asset", "human_rig_motion",
            "scene_spatial_ref", "cloth_collision",
        })
        self.assertIsInstance(_KIT_MODULES, frozenset)
        self.assertEqual(len(_KIT_MODULES), 14)
        self.assertEqual(_KIT_MODULES, expected)
        self.assertEqual(set(dsh_blender_kit.__all__), _KIT_MODULES)

    def test_frozen_signatures(self):
        for name, functions in EXPECTED_SIGNATURES.items():
            module = importlib.import_module("dsh_blender_kit." + name)
            for function_name, signature in functions.items():
                with self.subTest(module=name, function=function_name):
                    self.assertEqual(str(inspect.signature(getattr(module, function_name))), signature)

    def test_no_module_scope_bpy_imports(self):
        for name in EXPECTED_SIGNATURES:
            module = importlib.import_module("dsh_blender_kit." + name)
            tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
            for node in _module_scope_nodes(tree):
                with self.subTest(module=name, line=getattr(node, "lineno", None)):
                    if isinstance(node, ast.Import):
                        self.assertFalse(any(alias.name.split(".")[0] == "bpy" for alias in node.names))
                    elif isinstance(node, ast.ImportFrom):
                        self.assertNotEqual((node.module or "").split(".")[0], "bpy")


if __name__ == "__main__":
    unittest.main()

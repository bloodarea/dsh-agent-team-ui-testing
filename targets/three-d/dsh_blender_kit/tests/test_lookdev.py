"""Pure numeric/admission contracts; real Blender coverage lives in acceptance."""

import ast
import inspect
from itertools import product
from math import cos, radians, sin, sqrt
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dsh_blender_kit import lookdev
from ast_sandbox import check_script, SandboxError, _KIT_MODULES


class CameraMath(unittest.TestCase):
    box = {"min": [-1, -1, -1], "max": [1, 1, 1]}

    def test_axis_aligned_closed_form(self):
        fit = lookdev._camera_fit(self.box, azimuth_deg=0, elevation_deg=0)
        expected = 1 + 1 / (0.65 * (18 / 50))
        self.assertLess(abs(fit['distance'] - expected), 1e-6)
        self.assertEqual(fit['forward'], [-1, 0, 0])
        self.assertLess(abs(fit['location'][0] - expected), 1e-6)

    def test_oblique_projection_independently(self):
        bounds = {'min': [2, -4, 0.1], 'max': [3.1, -1, 5.1]}
        fit = lookdev._camera_fit(bounds, lens=72, aspect=16/9)
        az, el = radians(35), radians(22)
        right = (-sin(az), cos(az), 0)
        up = (-sin(el)*cos(az), -sin(el)*sin(az), cos(el))
        forward = (-cos(el)*cos(az), -cos(el)*sin(az), -sin(el))
        projected = []
        for corner in product(*zip(bounds['min'], bounds['max'])):
            delta = [p-c for p, c in zip(corner, fit['location'])]
            z = sum(a*b for a, b in zip(delta, forward))
            projected.append((sum(a*b for a,b in zip(delta, right))/(2*z*(18/72)),
                              sum(a*b for a,b in zip(delta, up))/(2*z*(18/72)/(16/9))))
        spans = [max(p[i] for p in projected)-min(p[i] for p in projected) for i in (0,1)]
        self.assertLess(abs(max(spans)-0.65), 1e-6)
        for a, b in zip(fit['forward'], forward):
            self.assertLess(abs(a-b), 1e-6)

    def test_scale_equivariance(self):
        small = lookdev._camera_fit({'min': [-.15]*3, 'max': [.15]*3})
        large = lookdev._camera_fit({'min': [-2.5]*3, 'max': [2.5]*3})
        self.assertAlmostEqual(large['distance']/small['distance'], 5/.3, places=12)
        self.assertAlmostEqual(max(small['projectedFill']), .65, places=12)
        self.assertAlmostEqual(max(large['projectedFill']), .65, places=12)

    def test_portrait_landscape_and_pixel_aspect(self):
        for aspect in (.5, 1, 16/9, 4):
            with self.subTest(aspect=aspect):
                fit = lookdev._camera_fit(self.box, aspect=aspect)
                self.assertAlmostEqual(max(fit['projectedFill']), .65, places=12)

    def test_long_lens_increases_distance(self):
        a = lookdev._camera_fit(self.box, lens=35)
        b = lookdev._camera_fit(self.box, lens=85)
        self.assertGreater(b['distance'], a['distance'])

    def test_translation_preserves_distance(self):
        fit = lookdev._camera_fit(self.box)
        translated = lookdev._camera_fit({'min': [9,19,29], 'max': [11,21,31]})
        self.assertAlmostEqual(fit['distance'], translated['distance'], places=12)
        for a,b,shift in zip(fit['location'], translated['location'], (10,20,30)):
            self.assertAlmostEqual(b-a, shift, places=12)

    def test_zero_bounds_rejected(self):
        with self.assertRaisesRegex(ValueError, 'targets.*positive'):
            lookdev._camera_fit({'min': [0]*3, 'max': [0]*3})

    def test_fill_limits_and_requested_override(self):
        for fill in (.3, .55, .65, .75, .9):
            self.assertAlmostEqual(max(lookdev._camera_fit(self.box, fill_ratio=fill)['projectedFill']), fill, places=12)

    def test_poles_remain_orthonormal(self):
        for elevation in (-90, 90):
            fit = lookdev._camera_fit(self.box, elevation_deg=elevation)
            self.assertAlmostEqual(sum(v*v for v in fit['forward']), 1)
            self.assertAlmostEqual(sum(a*b for a,b in zip(fit['forward'], fit['up'])), 0)


class Validation(unittest.TestCase):
    def test_invalid_fill_before_bpy_import(self):
        for value in (.29, .91, float('nan'), float('inf'), None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'fill_ratio'):
                lookdev.frame_camera([object()], fill_ratio=value)

    def test_invalid_mood_before_bpy_import(self):
        for mood in ('noir', None, [], {}):
            with self.subTest(mood=mood), self.assertRaisesRegex(ValueError, 'mood'):
                lookdev.setup_lighting([object()], mood=mood)

    def test_empty_targets(self):
        for targets in ([], (), iter(()), None):
            with self.subTest(targets=targets), self.assertRaisesRegex(ValueError, 'targets.*at least one'):
                lookdev.frame_camera(targets)
        with self.assertRaisesRegex(ValueError, 'targets.*at least one'):
            lookdev.setup_lighting([])

    def test_invalid_camera_parameters(self):
        for kwargs, name in [({'lens': 0}, 'lens'), ({'lens': -50}, 'lens'),
                             ({'elevation_deg': 91}, 'elevation_deg'),
                             ({'azimuth_deg': float('nan')}, 'azimuth_deg'), ({'name': ''}, 'name')]:
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, name):
                lookdev.frame_camera([object()], **kwargs)

    def test_invalid_lighting_parameters(self):
        for kwargs, name in [({'key_energy': 0}, 'key_energy'), ({'key_energy': -2}, 'key_energy'),
                             ({'environment_strength': -1}, 'environment_strength')]:
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, name):
                lookdev.setup_lighting([object()], **kwargs)

    def test_invalid_world_parameters(self):
        for color in ((0,0), (0,0,2), (-.1,0,0), None, (0,0,float('nan'))):
            with self.subTest(color=color), self.assertRaisesRegex(ValueError, 'color'):
                lookdev.clean_world_bg(color)
        with self.assertRaisesRegex(ValueError, 'strength'):
            lookdev.clean_world_bg(strength=-1)

    def test_single_object_and_union_bounds(self):
        first = SimpleNamespace(type='MESH')
        second = SimpleNamespace(type='MESH')
        boxes = [{'min': [-2,0,1], 'max': [0,2,3]}, {'min': [1,-1,0], 'max': [4,1,2]}]
        fake_bpy = SimpleNamespace(context=SimpleNamespace(view_layer=SimpleNamespace(update=lambda: None)))
        self.assertEqual(lookdev._targets(first), [first])
        with patch.dict(sys.modules, {'bpy': fake_bpy}), patch.object(lookdev, 'world_bbox', side_effect=boxes):
            bounds = lookdev._target_bounds([first, second])
        self.assertEqual(bounds['min'], [-2,-1,0])
        self.assertEqual(bounds['max'], [4,2,3])


class PublicContracts(unittest.TestCase):
    def test_signatures(self):
        self.assertEqual(str(inspect.signature(lookdev.frame_camera)), "(targets, *, azimuth_deg=35.0, elevation_deg=22.0, fill_ratio=0.65, lens=50.0, name='LookdevCamera')")
        self.assertEqual(str(inspect.signature(lookdev.setup_lighting)), "(targets, *, mood='studio', key_energy=None, environment_strength=0.6)")
        self.assertEqual(str(inspect.signature(lookdev.clean_world_bg)), "(color=(0.14, 0.14, 0.16), strength=0.6)")

    def test_import_without_blender(self):
        source = "import sys; sys.path.insert(0, " + repr(str(ROOT)) + "); import dsh_blender_kit as kit; assert 'lookdev' in kit.__all__; assert 'bpy' not in sys.modules; assert 'bmesh' not in sys.modules"
        result = subprocess.run([sys.executable, '-B', '-c', source], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_top_level_blender_imports(self):
        tree = ast.parse(inspect.getsource(lookdev))
        for node in tree.body:
            if isinstance(node, ast.Import):
                self.assertFalse(any(alias.name in ('bpy', 'bmesh', 'mathutils') for alias in node.names))
            if isinstance(node, ast.ImportFrom):
                self.assertNotIn(node.module, ('bpy', 'bmesh', 'mathutils'))

    def test_exact_fourteen_module_allowlist(self):
        self.assertEqual(len(_KIT_MODULES), 14)
        self.assertIn('lookdev', _KIT_MODULES)
        self.assertIn('mesh_asset', _KIT_MODULES)
        self.assertIn('human_rig_motion', _KIT_MODULES)
        self.assertIn('scene_spatial_ref', _KIT_MODULES)
        self.assertIn('cloth_collision', _KIT_MODULES)

    def test_lookdev_admitted(self):
        for source in ('import dsh_blender_kit.lookdev',
                       'from dsh_blender_kit.lookdev import frame_camera',
                       'from dsh_blender_kit import lookdev\nlookdev.frame_camera(targets)',
                       'import dsh_blender_kit as kit\nkit.lookdev.setup_lighting(targets)'):
            with self.subTest(source=source):
                self.assertIsNone(check_script(source))

    def test_runtime_import_hook_uses_same_exact_allowlist(self):
        import builtins
        source = (ROOT / 'agent_runtime.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == '_script_namespace')
        isolated = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
        namespace = {'builtins': builtins, 'importlib': SimpleNamespace(import_module=lambda name: name), 'kit': object()}
        exec(compile(isolated, '<runtime-import-contract>', 'exec'), namespace)
        hook = namespace['_script_namespace']({})['__builtins__']['__import__']
        for part in _KIT_MODULES:
            name = 'dsh_blender_kit.' + part
            self.assertEqual(hook(name, fromlist=('public',)), name)
        for name in ('dsh_blender_kit.lookdev_evil', 'dsh_blender_kit.lookdev.nested', 'os'):
            with self.assertRaises(ImportError):
                hook(name, fromlist=('public',))

    def test_lookdev_near_misses_rejected(self):
        for source in ('import dsh_blender_kit.lookdev_evil',
                       'from dsh_blender_kit.lookdev_evil import frame_camera',
                       'import dsh_blender_kit.lookdev.nested',
                       'from dsh_blender_kit.lookdev import _camera_fit'):
            with self.subTest(source=source), self.assertRaises(SandboxError):
                check_script(source)


if __name__ == '__main__':
    unittest.main()

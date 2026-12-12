"""Run with python -B -m unittest discover -s targets/three-d/dsh_blender_kit/tests -v."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ast_sandbox import check_script, SandboxError, SANDBOX_LIMITS


BAD_IMPORTS = ["os", "sys", "subprocess", "socket", "http", "urllib", "requests",
               "ctypes", "importlib", "shutil", "pathlib", "tempfile", "threading", "multiprocessing"]
BAD_BUILTINS = ["exec", "eval", "compile", "__import__", "open", "input", "breakpoint",
                "globals", "locals", "vars"]
BAD_ATTRS = ["__subclasses__", "__globals__", "__builtins__", "__code__", "__mro__", "__dict__"]
REJECTED = (["import " + name for name in BAD_IMPORTS]
            + ["from " + name + " import value" for name in BAD_IMPORTS]
            + [name + "('payload')" for name in BAD_BUILTINS]
            + ["value = obj." + name for name in BAD_ATTRS]
            + ["bpy.ops.wm." + name + "()" for name in ("save_as_mainfile", "open_mainfile", "quit_blender")]
            + ["getattr(bpy.ops.wm, '" + name + "')()" for name in ("save_as_mainfile", "open_mainfile", "quit_blender")]
            + ["getattr(bpy.ops, 'w' + 'm').quit_blender()",
               "import bpy as b\nf = b.ops.wm.save_as_mainfile\nf(filepath='out.blend')",
               "from bpy import ops as operators\nf = operators.wm.open_mainfile\nf()",
               "reader = open\nreader('secret')",
               "lookup = getattr\nlookup(bpy, 'ops')",
               "from os import path",
               "from math import __dict__",
               "from . import math",
               "from math import *",
               "import bpy.app",
               "bpy.data.libraries.load('external.blend')",
               "bpy.data.images.load('secret')",
               "bpy.data.texts['code'].as_module()",
               "bpy.ops.script.python_file_run(filepath='code.py')",
               "bpy.context.object.driver_add('location')",
               "bpy.app.timers.register(lambda: None)",
               "bpy.app.driver_namespace['escape'] = 1",
               "frame.f_globals['open']('secret')",
               "f = (x for x in range(1)).gi_frame",
               "class Escape: pass",
               "async def worker(): pass",
               "import dsh_blender_kit._context",
               "import dsh_blender_kit.lookdev_evil",
               "import dsh_blender_kit.mesh_asset_evil",
               "bpy.ops.text.run_script()",
               "bpy.ops.console.history_append(text='arbitrary source')",
               "bpy.ops.console.execute()",
               "bpy.ops.preferences.addon_enable(module='external')",
               "bpy.context.object.animation_data.drivers[0].driver.expression = 'payload'",
               "bpy.data.images['x'].reload()",
               "bpy.context.scene.render.filepath = '/outside/workspace'",
               "bpy.ops.ed.undo()",
               "bpy.ops.ed.redo()",
               "bpy.ops.ed.undo_push(message='discard host history')",
               "bpy.ops.ed.undo_history(item=0)",
               "bpy.ops.ed.undo_redo()",
               "import bpy as b\nrollback = b.ops.ed.undo\nrollback()",
               "from bpy import ops\neditor = ops.ed\neditor.redo()",
               "getattr(bpy.ops.ed, 'undo')()",
               "bpy.context.preferences.edit.use_global_undo = False",
               "bpy.context.preferences.edit.undo_steps = 0",
               "bpy.context.preferences.edit.undo_memory_limit = 1"])
ADMITTED = [
    "import dsh_blender_kit.mesh_asset",
    "import dsh_blender_kit.human_rig_motion",
    "import dsh_blender_kit.scene_spatial_ref",
    "import dsh_blender_kit.cloth_collision",
    "import dsh_blender_kit.lookdev",
    "import dsh_blender_kit.gn",
    "import bpy\nobj = bpy.data.objects.get('Cube')",
    "import bmesh\nbm = bmesh.new()\nbm.free()",
    "from mathutils import Vector\npoint = Vector((1, 2, 3))",
    "import dsh_blender_kit as kit\nobj = kit.geo.lathe_profile([(0,0),(1,1),(0,2)], 32)",
    "from dsh_blender_kit import geo\nobj = geo.make_box((1,2,3))",
    "points = [(i, i * 2, 0) for i in range(8) if i % 2 == 0]",
    "for i in range(4):\n    if i > 1:\n        result.append(i)",
    "with bpy.context.temp_override(object=obj, active_object=obj):\n    bpy.ops.object.mode_set(mode='EDIT')",
    "import math, random, statistics, itertools, functools, collections\nx = math.sin(1)",
    "def build(count=4):\n    return [i / count for i in range(count)]\npoints = build()",
    "import dsh_blender_kit.geo as geo\nmesh = geo.loft_sections(sections)",
    "values = [0 for _ in range(4)]\nobj['tag'] = {'count': len(values)}",
    "try:\n    obj.location.z += 1\nexcept ValueError as error:\n    result = str(error)",
    "text = f'created {len(objects)} objects'\nresult = sum(v for v in values)",
]


class SandboxCases(unittest.TestCase):
    rejected = 0
    admitted = 0

    @classmethod
    def tearDownClass(cls):
        print(f"Sandbox cases: {cls.rejected} rejected / {cls.admitted} admitted", flush=True)


def _reject_case(source):
    def test(self):
        with self.assertRaises(SandboxError) as raised:
            check_script(source)
        self.assertEqual(raised.exception.code, "SANDBOX_VIOLATION")
        self.assertIsInstance(raised.exception.lineno, int)
        type(self).rejected += 1
    return test


def _admit_case(source):
    def test(self):
        self.assertIsNone(check_script(source))
        type(self).admitted += 1
    return test


for index, source in enumerate(REJECTED, 1):
    setattr(SandboxCases, f"test_reject_{index:02d}", _reject_case(source))
for index, source in enumerate(ADMITTED, 1):
    setattr(SandboxCases, f"test_admit_{index:02d}", _admit_case(source))


class SandboxContract(unittest.TestCase):
    def test_limits(self):
        self.assertEqual(SANDBOX_LIMITS, {"timeoutMs": 30000, "maxTriangles": 2000000})

    def test_syntax_error(self):
        with self.assertRaises(SandboxError) as raised:
            check_script("import bpy\nif:")
        self.assertEqual(raised.exception.code, "INVALID_SCRIPT")
        self.assertEqual(raised.exception.lineno, 2)

    def test_invalid_type(self):
        with self.assertRaises(SandboxError) as raised:
            check_script(None)
        self.assertEqual(raised.exception.code, "INVALID_SCRIPT")

    def test_source_line(self):
        with self.assertRaises(SandboxError) as raised:
            check_script("import math\nx = math.pi\nimport os")
        self.assertEqual(raised.exception.lineno, 3)


if __name__ == "__main__":
    unittest.main()

"""Offline unit coverage for native_channel using a minimal fake bpy."""
import importlib.util
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[4]
MODULE = ROOT / "tests" / "acceptance" / "v9" / "_internal_tools" / "native_channel.py"


class Vertex:
    def __init__(self, co): self.co = list(co)


class Mesh:
    def __init__(self):
        self.vertices = [Vertex((0, 0, 0)), Vertex((1, 0, 0))]
        self.edges = [object()]
        self.polygons = []
        self.updated = False
    def update(self): self.updated = True


class Image:
    def __init__(self): self.name, self.size, self.pixels = "img", (1, 1), [0.1, 0.2, 0.3, 1.0]
    def update(self): pass


class Override:
    def __init__(self, **kwargs): self.kwargs = kwargs
    def __enter__(self): return self
    def __exit__(self, *args): return False


class Op:
    def __init__(self, poll=True, result={"FINISHED"}, action=None, error=None):
        self.poll_value, self.result, self.action, self.error = poll, result, action, error
    def poll(self): return self.poll_value
    def __call__(self, **kwargs):
        if self.error: raise self.error
        if self.action: self.action(**kwargs)
        return self.result


def make_bpy():
    mesh = Mesh()
    region = types.SimpleNamespace(type="WINDOW", width=800, height=600)
    area = types.SimpleNamespace(type="VIEW_3D", regions=[region])
    screen = types.SimpleNamespace(areas=[area])
    window = types.SimpleNamespace(screen=screen, width=800, height=600)
    obj = types.SimpleNamespace(name="Cube", type="MESH", data=mesh, modifiers=[])
    context = types.SimpleNamespace(window_manager=types.SimpleNamespace(windows=[window]),
        window=window, screen=screen, area=area, region=region, mode="OBJECT",
        scene=types.SimpleNamespace(name="Scene"), active_object=obj,
        view_layer=types.SimpleNamespace(objects=types.SimpleNamespace(active=obj)),
        temp_override=lambda **kw: Override(**kw))
    root = types.SimpleNamespace()
    def put(path, op):
        cur = root
        bits = path.split(".")
        for bit in bits[:-1]:
            if not hasattr(cur, bit): setattr(cur, bit, types.SimpleNamespace())
            cur = getattr(cur, bit)
        setattr(cur, bits[-1], op)
    put("mesh.modify", Op(action=lambda **kw: setattr(mesh.vertices[0], "co", [2, 0, 0])))
    put("mesh.noop", Op())
    put("mesh.nopoll", Op(poll=False))
    put("mesh.raise_error", Op(error=ValueError("bad args")))
    put("ed.undo_push", Op())
    put("ed.undo", Op())
    bpy = types.SimpleNamespace(ops=root, app=types.SimpleNamespace(background=True), context=context)
    return bpy, obj, Image(), put


class NativeChannelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bpy, cls.obj, cls.image, cls.put = make_bpy()
        sys.modules["bpy"] = cls.bpy
        spec = importlib.util.spec_from_file_location("native_channel_test", MODULE)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def test_environment_and_view_context(self):
        info = self.mod.env_info()
        self.assertTrue(info["background"])
        self.assertEqual(info["windows"], 1)
        self.assertEqual(self.mod.view_context()["width"], 800)

    def test_probe_existing_and_missing(self):
        self.assertTrue(self.mod.probe_operator("mesh.noop")["exists"])
        p = self.mod.probe_operator("mesh.unknown")
        self.assertFalse(p["exists"])
        self.assertIsNotNone(p["error"])

    def test_success_and_finished_without_change(self):
        rec = self.mod.call_operator("mesh.modify", obj=self.obj)
        self.assertEqual(rec["result"], ["FINISHED"])
        self.assertTrue(rec["changed"])
        rec2 = self.mod.call_operator("mesh.noop", obj=self.obj)
        self.assertEqual(rec2["result"], ["FINISHED"])
        self.assertFalse(rec2["changed"])

    def test_poll_false_and_exception(self):
        rec = self.mod.call_operator("mesh.nopoll", obj=self.obj)
        self.assertIn("poll() returned False", rec["error"])
        rec = self.mod.call_operator("mesh.raise_error", obj=self.obj)
        self.assertIn("ValueError", rec["error"])
        self.assertTrue(rec["recovery"]["restored"])
        missing = self.mod.call_operator("mesh.not_registered", obj=self.obj)
        self.assertIsNotNone(missing["error"])
        self.assertTrue(missing["recovery"]["restored"])

    def test_mesh_snapshot_restore(self):
        snap = self.mod.snapshot_mesh(self.obj)
        self.obj.data.vertices[0].co[0] = 9
        self.assertTrue(self.mod.restore_mesh(snap))

    def test_image_snapshot_restore_and_undo_helpers(self):
        snap = self.mod.snapshot_image(self.image)
        self.image.pixels[0] = .8
        self.assertTrue(self.mod.restore_image(snap))
        self.mod.undo_push("test")
        self.assertEqual(self.mod.undo(), ["FINISHED"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

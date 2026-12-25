"""R7-02: step probe to localise a Blender-level crash on the split working copy.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_selftest.py -- \
      <split.blend> <evidence dir>

Prints a marker before each step and flushes, so the last marker in the log names the
operation that killed the process (a native crash leaves no Python traceback).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy
import numpy as np

import r7_02_lib as L


def mark(s):
    print("STEP|" + s, flush=True)
    sys.stdout.flush()


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, out = a[0], a[1]
    with open(os.path.join(out, "r7_02_freeze.json"), encoding="utf-8") as f:
        frz = json.load(f)

    mark("open")
    L.open_blend(blend)
    mark("opened")
    names = [(o.name, o.type) for o in bpy.context.scene.objects]
    print("OBJECTS|" + json.dumps(names), flush=True)

    mark("rig_begin")
    sc = bpy.context.scene
    for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            sc.render.engine = e
            mark("engine|" + e)
            break
        except Exception as ex:
            mark("engine_fail|" + e + "|" + type(ex).__name__)
    sc.render.resolution_x = sc.render.resolution_y = int(frz["resolution"])
    mark("res")
    sc.render.film_transparent = bool(frz["film_transparent"])
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = frz["view_transform"]
    mark("render_settings")
    try:
        sc.eevee.taa_render_samples = int(frz["samples"])
    except Exception as ex:
        mark("samples_fail|" + type(ex).__name__)
    mark("samples")
    sc.frame_set(1)
    mark("frame")
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = tuple(frz["world_color"])
    mark("world")

    from mathutils import Vector
    for lg in frz["lights"]:
        mark("light|" + lg["role"])
        ld = bpy.data.lights.new("L." + lg["role"], "AREA")
        ld.energy, ld.size = float(lg["energy"]), float(lg["size"])
        o = bpy.data.objects.new("L." + lg["role"], ld)
        sc.collection.objects.link(o)
        o.location = Vector(lg["location"])
        L.look_at(o, Vector(frz["camera_center"]))
    mark("lights_done")

    cd = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = frz["camera_type"]
    cd.ortho_scale = float(frz["ortho_scale"])
    cd.clip_start, cd.clip_end = 0.005, 100.0
    mark("camera_done")

    for v, c in frz["repeatability"].items():
        mark("aim|" + v)
        cam.location = c["camera"]["location"]
        L.look_at(cam, frz["camera_center"])
        bpy.context.view_layer.update()
        p = L.render_to(os.path.join(os.path.dirname(blend), "selftest_%s.png" % v))
        mark("rendered|" + v + "|" + os.path.basename(p))
        img = L.load_png(p)
        mark("loaded|" + v + "|%dx%d" % (img.shape[0], img.shape[1]))
        break

    for ob in list(bpy.context.scene.objects):
        if ob.type != "MESH":
            continue
        mark("health|" + ob.name + "|faces=%d" % len(ob.data.polygons))
        h = {"faces": len(ob.data.polygons), "verts": len(ob.data.vertices)}
        me = ob.data
        nl = len(me.loops)
        lv = np.empty(nl, dtype=np.int32)
        me.loops.foreach_get("vertex_index", lv)
        mark("loops|" + ob.name)
        t = lv.reshape(-1, 3).astype(np.int64)
        e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
        e.sort(axis=1)
        key = e[:, 0] * len(me.vertices) + e[:, 1]
        uq, cnt = np.unique(key, return_counts=True)
        mark("edges|" + ob.name + "|open=%d|nm=%d" % ((cnt == 1).sum(), (cnt > 2).sum()))
    mark("done")
    sys.stdout.flush()
    os._exit(0)


main()

"""O-05: render a debug view with the measured band faces highlighted, to see exactly which
geometry the dark band belongs to.

Creates a second material (emissive magenta) and assigns it to the band faces, then renders
the same camera as after_neck_front_tex plus a wide clay view. Also renders a second variant
where only the head-sourced band faces are highlighted and a third where only the
merge-created bridge band faces are, so the three groups can be told apart.

Face provenance ranges come from the stage reports:
  body  : faces [0, 4595006]
  head  : faces [4595007, 7753668]
  bridge: faces [7753669, 7754227]   (zipper band)
  cleanup: faces [7754228, 7754231]

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_fix_debug_render.py -- \
      <merged.blend> <o05_probe.json> <out_dir>
"""
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
MERGED, PROBE, OUTDIR = argv[:3]
OUTDIR = Path(OUTDIR)
OUTDIR.mkdir(parents=True, exist_ok=True)

BODY_END = 4595006
HEAD_END = 7753668
BRIDGE_END = 7754227

probe = json.loads(Path(PROBE).read_text(encoding="utf-8"))
faces = sorted({f["face"] for f in probe["faces"]})
groups = {
    "body": [f for f in faces if f <= BODY_END],
    "head": [f for f in faces if BODY_END < f <= HEAD_END],
    "bridge": [f for f in faces if HEAD_END < f <= BRIDGE_END],
    "cleanup": [f for f in faces if f > BRIDGE_END],
}
print("[dbg] groups", {k: len(v) for k, v in groups.items()})
sys.stdout.flush()

bpy.ops.wm.open_mainfile(filepath=MERGED, load_ui=False, use_scripts=False)
scene = bpy.context.scene
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data

mat = bpy.data.materials.new("BAND_DEBUG")
mat.use_nodes = True
mat.diffuse_color = (1.0, 0.0, 1.0, 1.0)   # Workbench MATERIAL shading reads this
bsdf = mat.node_tree.nodes.get("Principled BSDF")
if bsdf:
    bsdf.inputs["Base Color"].default_value = (1.0, 0.0, 1.0, 1.0)
me.materials.append(mat)
dbg_slot = len(me.materials) - 1
orig = [0] * len(me.polygons)
me.polygons.foreach_get("material_index", orig)

scene.render.engine = "BLENDER_WORKBENCH"
sh = scene.display.shading
sh.light = "STUDIO"
sh.show_shadows = False
sh.show_cavity = False
sh.show_object_outline = False
sh.color_type = "MATERIAL"
scene.render.image_settings.file_format = "PNG"

cam_data = bpy.data.cameras.new("dbgcam")
cam = bpy.data.objects.new("dbgcam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam
cam_data.type = "ORTHO"


def shoot(name, target, direction, ortho, res):
    scene.render.resolution_x = res[0]
    scene.render.resolution_y = res[1]
    scene.render.resolution_percentage = 100
    t = Vector(target)
    d = Vector(direction).normalized()
    cam.location = t + d * 3.0
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    cam_data.ortho_scale = ortho
    cam_data.clip_start = 0.01
    cam_data.clip_end = 100.0
    fp = str(OUTDIR / (name + ".png"))
    scene.render.filepath = fp
    bpy.ops.render.render(write_still=True)
    print("[dbg] rendered", fp)
    sys.stdout.flush()


def set_group(keys):
    sel = set()
    for k in keys:
        sel.update(groups[k])
    idx = list(orig)
    for f in sel:
        idx[f] = dbg_slot
    me.polygons.foreach_set("material_index", idx)
    me.update()


# 1. all band faces
set_group(["body", "head", "bridge", "cleanup"])
shoot("dbg_band_all_neck", (0.04, 0, 0.335), (1, 0, 0), 0.26, (620, 620))
shoot("dbg_band_all_front", (0, 0, 0), (1, 0, 0), 1.06, (500, 760))

# 2. head only
set_group(["head"])
shoot("dbg_band_head_neck", (0.04, 0, 0.335), (1, 0, 0), 0.26, (620, 620))

# 3. body only
set_group(["body"])
shoot("dbg_band_body_neck", (0.04, 0, 0.335), (1, 0, 0), 0.26, (620, 620))

# 4. bridge only
set_group(["bridge"])
shoot("dbg_band_bridge_neck", (0.04, 0, 0.335), (1, 0, 0), 0.26, (620, 620))

# 5. none (control)
set_group([])
shoot("dbg_band_none_neck", (0.04, 0, 0.335), (1, 0, 0), 0.26, (620, 620))

print("DEBUG_RENDER_OK", str(OUTDIR))
sys.stdout.flush()

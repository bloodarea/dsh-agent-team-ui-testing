"""R7-01 realistic: build the merged working-copy .blend from the surgery result.

Reads <work>/merged_mesh.npz (written by r7_01_realistic_merge.py), appends the two
source materials (body + head) from the read-only input assets, builds one object with
two material slots, per-corner UVs, smooth shading, and saves the merged working copy.

Usage:
  blender -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_01_realistic_build.py -- \
      <work> <out.blend> <body.blend> <head.blend>
"""
import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np

a = sys.argv[sys.argv.index("--") + 1:]
WORK, OUT_BLEND, BODY_BLEND, HEAD_BLEND = a[0], a[1], a[2], a[3]

z = np.load(Path(WORK) / "merged_mesh.npz")
co = z["co"].astype(np.float32)
tris = z["tris"].astype(np.int32)
uv = z["uv"].astype(np.float32)
mat = z["mat"].astype(np.int32)
meta = z["meta"]
print("BUILD_INPUT", len(co), len(tris), len(uv), mat.min(), mat.max())

# ---- fresh scene
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# ---- append the two materials (and their packed images) from the sources
def append_material(blend_path, slot_index_expect=0):
    with bpy.data.libraries.load(blend_path, link=False) as (src, dst):
        dst.materials = src.materials[:]
    return [m for m in dst.materials]


body_mats = append_material(BODY_BLEND)
head_mats = append_material(HEAD_BLEND)
print("MATERIALS body", [m.name for m in body_mats], "head", [m.name for m in head_mats])

# ---- mesh
me = bpy.data.meshes.new("R7MergedMesh")
me.vertices.add(len(co))
me.vertices.foreach_set("co", co.ravel())
me.loops.add(len(tris) * 3)
me.loops.foreach_set("vertex_index", tris.ravel())
me.polygons.add(len(tris))
me.polygons.foreach_set("loop_start", np.arange(0, len(tris) * 3, 3, dtype=np.int32))
me.polygons.foreach_set("loop_total", np.full(len(tris), 3, dtype=np.int32))
me.polygons.foreach_set("material_index", mat)
me.update(calc_edges=True)
me.validate(verbose=False)
print("MESH", len(me.vertices), len(me.polygons), len(me.loops))

# ---- uv layer (per corner)
uvl = me.uv_layers.new(name="UVMap")
uvl.data.foreach_set("uv", uv.ravel())

# ---- materials: slot 0 = body, slot 1 = head
for m in body_mats[:1]:
    me.materials.append(m)
for m in head_mats[:1]:
    me.materials.append(m)
print("SLOTS", [m.name if m else None for m in me.materials])

for p in me.polygons:
    p.use_smooth = True

ob = bpy.data.objects.new("R7RealisticMerged", me)
scene.collection.objects.link(ob)
bpy.context.view_layer.objects.active = ob
ob.select_set(True)

# ---- sanity: bounding box / ratios recorded for the report
bb = np.array([ob.matrix_world @ __import__("mathutils").Vector(c) for c in ob.bound_box])
rep = {"verts": len(me.vertices), "tris": len(me.polygons), "loops": len(me.loops),
       "material_slots": [m.name if m else None for m in me.materials],
       "uv_layers": [l.name for l in me.uv_layers],
       "bbox_min": [round(float(v), 6) for v in bb.min(0)],
       "bbox_max": [round(float(v), 6) for v in bb.max(0)],
       "images": [{"name": im.name, "size": list(im.size), "packed": bool(im.packed_file)}
                  for im in bpy.data.images]}

Path(OUT_BLEND).parent.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=str(Path(OUT_BLEND).resolve()), compress=True)
print("BUILD_OK", json.dumps(rep))

h = hashlib.sha256()
with open(OUT_BLEND, "rb") as f:
    for chunk in iter(lambda: f.read(1 << 22), b""):
        h.update(chunk)
size = Path(OUT_BLEND).stat().st_size
print("SHA256", h.hexdigest(), "size", size)
Path(str(OUT_BLEND) + ".json").write_text(json.dumps(
    {"path": str(Path(OUT_BLEND)), "sha256": h.hexdigest(), "bytes": size, **rep},
    ensure_ascii=False, indent=1), encoding="utf-8")

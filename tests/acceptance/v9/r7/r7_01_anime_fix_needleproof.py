"""R7-01-ANIME-FIX round 2: strict invisibility test for the extreme needle faces.

The pose regression is caused by a handful of cap triangles shaped like 20 cm x 1 mm slivers
(aspect 2,500-21,700). Their normal is numerically ill-conditioned, so the deterministic
z-only smoothstep pose field rotates them past 90 deg. This script does not argue about that
number: it applies the same shrug transform, renders the region twice -- once with the needle
faces present, once with exactly those faces deleted -- and reports the pixel difference.
Zero changed pixels is the strict form of "not visible".

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_fix_needleproof.py -- \
      <merged.blend> <verify-report.json> <out.json> <render_dir>
"""
import json
import os
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector

NEEDLE_ASPECT = 500.0
NEEDLE_MIN_LONG_EDGE = 0.03
NEEDLE_TINY_AREA = 1.0e-8

argv = sys.argv[sys.argv.index("--") + 1:]
blend, ver_json, out_json, render_dir = argv[0], argv[1], argv[2], argv[3]
ver = json.loads(open(ver_json, encoding="utf-8").read())
render_dir = Path(render_dir)
render_dir.mkdir(parents=True, exist_ok=True)


def log(*a):
    print("[needleproof]", *a)
    sys.stdout.flush()


bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
scene = bpy.context.scene
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data
nv = len(me.vertices)
co = np.empty(nv * 3, dtype=np.float32)
me.vertices.foreach_get("co", co)
co = co.reshape(-1, 3)
lv = np.empty(len(me.loops), dtype=np.int32)
me.loops.foreach_get("vertex_index", lv)
tri = lv.reshape(-1, 3)

v0 = co[tri[:, 0]]
v1 = co[tri[:, 1]]
v2 = co[tri[:, 2]]
e0 = v1 - v0
e1 = v2 - v1
e2 = v0 - v2
l2 = np.maximum(np.maximum((e0 * e0).sum(1), (e1 * e1).sum(1)), (e2 * e2).sum(1))
cr = np.cross(e0, v2 - v0)
ar = 0.5 * np.sqrt((cr * cr).sum(1))
asp = l2 / np.maximum(2.0 * ar, 1e-300)
def smoothstep(w):
    return w * w * (3 - 2 * w)


def posed_coords(c, p):
    z = c[:, 2]
    z_lo, z_hi = p["z_lo"], p["z_hi"]
    if p["kind"] == "shrug":
        w = smoothstep(np.clip((z_hi - z) / max(1e-6, (z_hi - z_lo)), 0.0, 1.0))
        out = c.copy()
        out[:, 2] += p["dz"] * w
        return out.astype(np.float32)
    w = smoothstep(np.clip((z - z_lo) / max(1e-6, (z_hi - z_lo)), 0.0, 1.0))
    pivot = np.array(p["pivot"], dtype=np.float64)
    rel = c.astype(np.float64) - pivot
    ang = np.radians(p["angle"] if p["kind"] != "turn_neg" else -p["angle"])
    cs, sn = np.cos(ang), np.sin(ang)
    if p["kind"] == "nod":
        newrel = np.stack([rel[:, 0] * cs - rel[:, 2] * sn, rel[:, 1],
                           rel[:, 0] * sn + rel[:, 2] * cs], 1)
    else:
        newrel = np.stack([rel[:, 0] * cs - rel[:, 1] * sn,
                           rel[:, 0] * sn + rel[:, 1] * cs, rel[:, 2]], 1)
    return (pivot + rel + (newrel - rel) * w[:, None]).astype(np.float32)


def face_normals(c):
    n = np.cross(c[tri[:, 1]] - c[tri[:, 0]], c[tri[:, 2]] - c[tri[:, 0]])
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-12)[:, None]


flip = set()
per_pose = {}
for name, p in ver["poses"]["parameters"].items():
    pc = posed_coords(co, p)
    moved = np.linalg.norm(pc - co, axis=1) > 1e-9
    dot = np.einsum("ij,ij->i", face_normals(pc), face_normals(co))
    m = moved[tri].all(axis=1) & (dot < 0)
    per_pose[name] = int(m.sum())
    flip |= set(np.nonzero(m)[0].tolist())
needles = np.array(sorted(flip), dtype=np.int64)
log("flipped faces", per_pose, "union", len(needles))
rows = []
for f in needles.tolist():
    rows.append({"face": int(f), "areaM2": float(ar[f]),
                 "aspect": round(float(asp[f]), 1),
                 "longestEdgeM": round(float(np.sqrt(l2[f])), 6),
                 "centroid": [round(float(x), 6) for x in co[tri[f]].mean(axis=0)]})

# ---- shrug pose (same params as r7_01_anime_verify.py) ----------------------
shrug = ver["poses"]["parameters"]["shrug_up_2pct"]


def shrug_pose(c):
    z = c[:, 2]
    z_lo, z_hi = shrug["z_lo"], shrug["z_hi"]
    w = np.clip((z_hi - z) / max(1e-6, (z_hi - z_lo)), 0.0, 1.0)
    w = w * w * (3 - 2 * w)
    out = c.copy()
    out[:, 2] += shrug["dz"] * w
    return out.astype(np.float32)


posed = shrug_pose(co)

# ---- renderer ----------------------------------------------------------------
scene.render.engine = "BLENDER_WORKBENCH"
sh = scene.display.shading
sh.light = "STUDIO"
sh.show_shadows = False
sh.show_cavity = False
sh.show_object_outline = False
sh.show_specular_highlight = False
cam_data = bpy.data.cameras.new("ncam")
cam = bpy.data.objects.new("ncam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam
cam_data.type = "ORTHO"
cam_data.clip_start = 0.01
cam_data.clip_end = 100.0

SHOTS = [
    ("shrug_neckfront_tex", (-0.020, -0.050, 0.232), (1, 0, 0), 0.14, "texture"),
    ("shrug_neckfront_side", (-0.020, -0.050, 0.232), (0, -1, 0), 0.14, "texture"),
    ("shrug_chestfront_tex", (-0.020, -0.050, 0.232), (1, 0, 0), 0.34, "texture"),
    ("shrug_full_front_tex", (0.0, 0.0, 0.10), (1, 0, 0), 0.90, "texture"),
]


def render(tag, hide_faces=None):
    if hide_faces is not None and len(hide_faces):
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        drop = [bm.faces[i] for i in hide_faces.tolist() if i < len(bm.faces)]
        bmesh.ops.delete(bm, geom=drop, context="FACES")
        bm.to_mesh(me)
        bm.free()
        me.update()
    me.vertices.foreach_set("co", posed.reshape(-1).astype(np.float32))
    me.update()
    out = []
    for name, target, d, ortho, mode in SHOTS:
        scene.render.resolution_x = 640
        scene.render.resolution_y = 640
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.film_transparent = False
        sh.color_type = "TEXTURE" if mode == "texture" else "SINGLE"
        if sh.color_type == "SINGLE":
            sh.single_color = (0.75, 0.75, 0.75)
        t = Vector(target)
        dv = Vector(d).normalized()
        cam.location = t + dv * 3.0
        cam.rotation_euler = (-dv).to_track_quat("-Z", "Y").to_euler()
        cam_data.ortho_scale = ortho
        fp = render_dir / ("%s_%s.png" % (name, tag))
        scene.render.filepath = str(fp)
        bpy.ops.render.render(write_still=True)
        out.append(str(fp))
        log("rendered", fp)
    return out


def load_png(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = int(img.size[0]), int(img.size[1])
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    arr = px.reshape(h, w, 4)[::-1, :, :3].copy()
    bpy.data.images.remove(img)
    return arr


def srgb255(a):
    s = np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(np.maximum(a, 1e-8), 1 / 2.4) - 0.055)
    return s * 255.0


with_needles = render("withneedles", None)
without = render("withoutneedles", needles)
res = {"blend": blend, "needleFaces": len(needles), "needles": rows,
       "shrugParams": {k: shrug[k] for k in ("kind", "dz", "z_lo", "z_hi")},
       "shots": {}}
for p in with_needles:
    q = p.replace("_withneedles.png", "_withoutneedles.png")
    a = srgb255(load_png(p))
    b = srgb255(load_png(q))
    d = np.abs(a - b).max(axis=2)
    changed = int((d > 1e-6).sum())
    res["shots"][Path(p).stem] = {
        "shape": list(a.shape), "changedPixelsAnyLevel": changed,
        "maxAbsSrgb": round(float(d.max()), 4),
        "meanAbsSrgb": round(float(d.mean()), 6),
        "withNeedles": p, "withoutNeedles": q,
    }
    log("diff", Path(p).stem, "changed", changed, "max", round(float(d.max()), 4))
Path(out_json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print("NEEDLEPROOF_OK", out_json)
sys.stdout.flush()
os._exit(0)

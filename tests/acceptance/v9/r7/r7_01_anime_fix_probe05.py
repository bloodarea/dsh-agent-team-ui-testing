"""O-05 attribution: ray-cast the dark band pixels back onto the merged mesh.

The band is a thin jagged dark red-brown strip on the TOP rim of the white ruffle collar in
`after_neck_front_tex.png`; the same pixels are continuous light grey in
`after_neck_front_gray.png`, so it is a texture/UV artefact, not a hole.

This script rebuilds the exact camera of that shot, casts an orthographic ray through every
sampled band pixel, and prints for each hit: face index, material, area, world position, the
per-corner UVs, and the texel colour that Workbench TEXTURE shading would show. That decides
"UV lands in a hair/dark texel" vs "UV is the default (0,0) texel" vs "face is body geometry
that should not be there".

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_fix_probe05.py -- \
      <merged.blend> <band.json> <out.json>
"""
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
MERGED, BANDJSON, OUTJSON = argv[:3]

# camera of the after_neck_front_tex shot (copied from spec_after.json / o01check.json)
TARGET = (0.04, 0.0, 0.335)
DIRV = (1.0, 0.0, 0.0)
ORTHO = 0.26
RES = (620, 620)

band = json.loads(Path(BANDJSON).read_text(encoding="utf-8"))


def log(*a):
    print("[o05]", *a)
    sys.stdout.flush()


bpy.ops.wm.open_mainfile(filepath=MERGED, load_ui=False, use_scripts=False)
scene = bpy.context.scene
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data
dg = bpy.context.evaluated_depsgraph_get()

# ---------------- textures per material slot -------------------------------------
imgs = []
for slot in obj.material_slots:
    found = None
    m = slot.material
    if m and m.use_nodes:
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image and n.image.name.startswith("Color_"):
                found = n.image
                break
    if found is None:
        imgs.append(None)
        continue
    w, h = int(found.size[0]), int(found.size[1])
    px = np.empty(w * h * 4, dtype=np.float32)
    found.pixels.foreach_get(px)
    imgs.append({"name": found.name, "w": w, "h": h, "px": px.reshape(-1, 4)})
    log("material", slot.material.name if slot.material else None, "->", found.name, w, h)

uvl = me.uv_layers.active.data
uvs = np.empty(len(me.loops) * 2, dtype=np.float32)
uvl.foreach_get("uv", uvs)
uvs = uvs.reshape(-1, 2)
lt = np.empty(len(me.polygons), dtype=np.int32)
me.polygons.foreach_get("loop_total", lt)
mat_idx = np.empty(len(me.polygons), dtype=np.int32)
me.polygons.foreach_get("material_index", mat_idx)
loop_start = np.empty(len(me.polygons), dtype=np.int32)
me.polygons.foreach_get("loop_start", loop_start)
areas = np.empty(len(me.polygons), dtype=np.float32)
me.polygons.foreach_get("area", areas)


def texel(mi, uv):
    im = imgs[mi] if mi < len(imgs) else None
    if im is None:
        return None
    w, h = im["w"], im["h"]
    x = int(uv[0] * w) % w
    y = int(uv[1] * h) % h
    c = im["px"][y * w + x, :3]
    return [round(float(v), 4) for v in c]


# ---------------- camera frame -----------------------------------------------------
t = Vector(TARGET)
d = Vector(DIRV).normalized()
cam_loc = t + d * 3.0
rot = (-d).to_track_quat("-Z", "Y").to_euler()
from mathutils import Euler
M = Euler(rot, "XYZ").to_matrix()
right = M @ Vector((1, 0, 0))
up = M @ Vector((0, 1, 0))
fwd = -(M @ Vector((0, 0, 1)))  # camera looks along -Z
log("cam", list(cam_loc), "right", list(right), "up", list(up), "fwd", list(fwd))

W, H = RES
half_w = ORTHO / 2.0
half_h = ORTHO / 2.0


def ray(px, py):
    u = ((px + 0.5) / W) * 2.0 - 1.0
    v = 1.0 - ((py + 0.5) / H) * 2.0
    origin = cam_loc + right * (u * half_w) + up * (v * half_h)
    return origin, fwd


def cast(px, py):
    o, dd = ray(px, py)
    r = scene.ray_cast(dg, o, dd, distance=10.0)
    hit, loc, nor, idx = r[0], r[1], r[2], r[3]
    if not hit:
        return None
    return {"pixel": [int(px), int(py)], "face": int(idx),
            "loc": [round(float(c), 5) for c in loc],
            "normal": [round(float(c), 4) for c in nor]}


# ---------------- sample the band pixels --------------------------------------------
pix = band.get("pixels") or []
log("band pixels", len(pix))
if not pix:
    raise SystemExit("no band pixels in %s" % BANDJSON)
# every band pixel is cast; the list is already the measured band, not a guess
hits = []
for (x, y) in pix:
    h = cast(float(x), float(y))
    if h:
        hits.append(h)
log("hits", len(hits), "of", len(pix))

faces = {}
for h in hits:
    faces.setdefault(h["face"], []).append(h["pixel"])
log("distinct faces", len(faces))

rowsout = []
for fi, pix in sorted(faces.items(), key=lambda kv: -len(kv[1])):
    ls = int(loop_start[fi])
    lt_ = int(lt[fi])
    mi = int(mat_idx[fi])
    fuv = [uvs[ls + k].tolist() for k in range(lt_)]
    cols = [texel(mi, uv) for uv in fuv]
    poly = me.polygons[fi]
    ctr = poly.center
    rowsout.append({
        "face": fi, "hits": len(pix), "pixels": pix[:8], "materialIndex": mi,
        "loops": lt_, "area": round(float(areas[fi]), 9),
        "center": [round(float(c), 5) for c in ctr],
        "normal": [round(float(c), 4) for c in poly.normal],
        "uvs": [[round(float(u), 5), round(float(v), 5)] for u, v in fuv],
        "texels": cols,
        "uvCentroid": [round(float(np.mean([u[0] for u in fuv])), 5),
                       round(float(np.mean([u[1] for u in fuv])), 5)],
        "uvIsDefaultZero": bool(np.all(np.abs(np.asarray(fuv)) < 1e-6)),
    })

# ---------------- aggregate -------------------------------------------------------
uvz = [r for r in rowsout if r["uvIsDefaultZero"]]
log("faces with UV exactly (0,0):", len(uvz), "of", len(rowsout))
if rowsout:
    allc = [c for r in rowsout for c in r["texels"] if c]
    med = np.median(np.asarray(allc), axis=0)
    log("median texel of hit faces", med.round(4).tolist())
    zs = [r["center"][2] for r in rowsout]
    log("hit face z range", round(min(zs), 5), round(max(zs), 5))

# where does the (0,0) texel sit in each image?
zero_cols = {}
for k, im in enumerate(imgs):
    if im is None:
        continue
    w, h = im["w"], im["h"]
    zero_cols[k] = {"image": im["name"], "texel00": [round(float(v), 4) for v in im["px"][0, :3]],
                    "meanRGB": [round(float(v), 4) for v in im["px"][:, :3].mean(axis=0)]}
log("texel(0,0) per material", json.dumps(zero_cols, ensure_ascii=False))

out = {"schema": "r7-01-anime-o05-probe.v1", "merged": MERGED, "bandJson": BANDJSON,
       "camera": {"target": list(TARGET), "dir": list(DIRV), "orthoScale": ORTHO, "res": list(RES)},
       "hitCount": len(hits), "distinctFaces": len(faces),
       "facesWithDefaultZeroUV": len(uvz),
       "texel00": zero_cols,
       "faces": rowsout}
Path(OUTJSON).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print("PROBE05_OK", OUTJSON, "faces", len(rowsout), "defaultUV", len(uvz))
sys.stdout.flush()

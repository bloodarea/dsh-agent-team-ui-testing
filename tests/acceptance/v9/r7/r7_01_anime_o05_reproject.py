"""O-05 forensics: reproject the dark collar-band pixels of the neck_closeup view back to faces.

executor-33's probes proved the band is NOT "a dark texel": with lighting removed the same
pixels come out as a bright saturated orange-red (unlit median sRGB 198,63,28 vs rendered
81,24,12, luma ratio 2.38), and the band is drawn 58.7 % by material slot 1 (head asset) /
41.2 % by slot 0 (body). So the questions are (a) WHICH faces draw those pixels and (b) WHY
they render dark.

This probe answers both with the harness camera:
  * rebuild the exact r7_04_capture neck_closeup camera (same target / location / 85 mm /
    36 mm sensor / 1024 px) and cast a ray per band pixel into a BVH of the merged mesh;
  * per hit: face id, material slot, centroid, z, radius from the neck axis, area, the
    sampled texel colour of that face's own material, the face normal vs the view ray, and
    the SECOND hit along the same ray (what is behind / whether the pixel is a gap);
  * aggregate: slot split, normal sign split (backface test), grazing-angle split, and what
    sits behind the first hit.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_o05_reproject.py -- \
      <merged.blend> <review_neck_closeup_tex.png> <out.json> [<debug_mask.png>]
"""
import json
import os
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

SENSOR_MM = 36.0
LENS_MM = 85.0
RES = 1024
CAM_LOC = Vector((0.2325377, -3.1e-05, 0.354779))
CAM_TGT = Vector((-3.1e-05, -3.1e-05, 0.354779))
NECK_AXIS = (0.04918, -0.00061)

argv = sys.argv[sys.argv.index("--") + 1:]
blend, review_png, out_json = argv[0], argv[1], argv[2]
debug_png = argv[3] if len(argv) > 3 else None


def log(*a):
    print("[o05re]", *a)
    sys.stdout.flush()


def srgb255(a):
    s = np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(np.maximum(a, 1e-8), 1 / 2.4) - 0.055)
    return s * 255.0


# ---------------- band mask from the reviewed image ---------------------------
img = bpy.data.images.load(review_png, check_existing=False)
w, h = int(img.size[0]), int(img.size[1])
# read the file's stored 8-bit values verbatim: Non-Color stops Blender from applying the
# sRGB->linear transform, so no round-trip guesswork is needed to compare with reported sRGB
try:
    img.colorspace_settings.name = "Non-Color"
except Exception:
    pass
px = np.empty(w * h * 4, dtype=np.float32)
img.pixels.foreach_get(px)
rgb = px.reshape(h, w, 4)[::-1, :, :3] * 255.0
bpy.data.images.remove(img)
r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
mask = (r > 40) & (r < 150) & (g < 0.60 * r) & (b < 0.50 * r) & (luma < 100)
log("mask pixels", int(mask.sum()), "median sRGB",
    [round(float(v), 1) for v in np.median(rgb[mask], axis=0)] if mask.any() else None)
mask_bbox = None
if mask.any():
    ys, xs = np.nonzero(mask)
    mask_bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]

# ---------------- mesh + bvh ---------------------------------------------------
bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data
nv = len(me.vertices)
co = np.empty(nv * 3, dtype=np.float32)
me.vertices.foreach_get("co", co)
co = co.reshape(-1, 3)
lv = np.empty(len(me.loops), dtype=np.int32)
me.loops.foreach_get("vertex_index", lv)
tri = lv.reshape(-1, 3)
nf = len(tri)
mat = np.empty(nf, dtype=np.int32)
me.polygons.foreach_get("material_index", mat)
area = np.empty(nf, dtype=np.float32)
me.polygons.foreach_get("area", area)
uv = np.empty(len(me.loops) * 2, dtype=np.float32)
me.uv_layers.active.data.foreach_get("uv", uv)
uv = uv.reshape(-1, 2)

verts = [tuple(float(x) for x in v) for v in co]
polys = [tuple(int(i) for i in t) for t in tri]
tree = BVHTree.FromPolygons(verts, polys, all_triangles=True)
log("mesh", nv, "verts", nf, "faces; bvh built")


def tex_of(slot):
    if slot >= len(obj.material_slots):
        return None
    m = obj.material_slots[slot].material
    if not m or not getattr(m, "node_tree", None):
        return None
    for n in m.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image:
            iw, ih = int(n.image.size[0]), int(n.image.size[1])
            p = np.empty(iw * ih * 4, dtype=np.float32)
            n.image.pixels.foreach_get(p)
            return (p.reshape(-1, 4), iw, ih)
    return None


TEX = {s: tex_of(s) for s in range(len(obj.material_slots))}


def sampled_srgb(face):
    t = TEX.get(int(mat[face]))
    if t is None:
        return None
    p, iw, ih = t
    out = []
    for k in range(3):
        u = uv[face * 3 + k]
        ix = int(np.clip(u[0] * iw, 0, iw - 1)) % iw
        iy = int(np.clip(u[1] * ih, 0, ih - 1)) % ih
        out.append(srgb255(p[iy * iw + ix, :3]))
    return [round(float(v), 1) for v in np.median(np.asarray(out), axis=0)]


# ---------------- camera -------------------------------------------------------
cam_data = bpy.data.cameras.new("o05cam")
cam = bpy.data.objects.new("o05cam", cam_data)
bpy.context.scene.collection.objects.link(cam)
cam_data.lens = LENS_MM
cam_data.sensor_width = SENSOR_MM
cam.location = CAM_LOC
cam.rotation_euler = (CAM_TGT - CAM_LOC).to_track_quat("-Z", "Y").to_euler()
bpy.context.view_layer.update()
mw = cam.matrix_world.copy()
cam_origin = mw.translation.copy()
rot = mw.to_3x3()

# ---------------- cast --------------------------------------------------------
ys, xs = np.nonzero(mask)
step = max(1, len(xs) // 40000)
ys, xs = ys[::step], xs[::step]
log("casting", len(xs), "rays (step %d)" % step)

hits = {}
first_backface = 0
grazing = 0
second_hits = 0
second_faces = {}
second_dists = []
noslot = {}
for py_, px_ in zip(ys.tolist(), xs.tolist()):
    ndc_x = (px_ + 0.5) / RES * 2.0 - 1.0
    ndc_y = 1.0 - (py_ + 0.5) / RES * 2.0
    d_cam = Vector((ndc_x * SENSOR_MM * 0.5, ndc_y * SENSOR_MM * 0.5, -LENS_MM))
    d = (rot @ d_cam).normalized()
    hit = tree.ray_cast(cam_origin, d, 5.0)
    loc, nor, idx, dist = hit[0], hit[1], hit[2], hit[3]
    if idx is None:
        noslot["miss"] = noslot.get("miss", 0) + 1
        continue
    if idx not in hits:
        t = tri[idx]
        p = co[t].astype(np.float64)
        c = p.mean(axis=0)
        # geometric normal from the triangle winding (what the shader sees)
        gn = np.cross(p[1] - p[0], p[2] - p[0])
        ln = np.linalg.norm(gn)
        gn = gn / ln if ln > 1e-12 else np.zeros(3)
        hits[idx] = {
            "face": int(idx), "material": int(mat[idx]), "areaM2": float(area[idx]),
            "centroid": [round(float(v), 6) for v in c],
            "z": round(float(c[2]), 6),
            "radius": round(float(np.hypot(c[0] - NECK_AXIS[0], c[1] - NECK_AXIS[1])), 6),
            "texSrgb": sampled_srgb(int(idx)),
            "geomNormal": [round(float(v), 4) for v in gn],
            "hits": 0,
        }
    rec = hits[idx]
    rec["hits"] += 1
    gn = Vector(rec["geomNormal"])
    cosv = gn.dot(-d)
    rec.setdefault("cosSum", 0.0)
    rec["cosSum"] += cosv
    rec.setdefault("cosMin", 9.0)
    rec["cosMin"] = min(rec["cosMin"], cosv)
    if cosv < 0.0:
        first_backface += 1
    elif cosv < 0.25:
        grazing += 1
    # what is behind (start just past the first hit)
    o2 = cam_origin + d * (dist + 1e-5)
    h2 = tree.ray_cast(o2, d, 5.0)
    if h2[2] is not None:
        second_hits += 1
        second_faces[int(h2[2])] = second_faces.get(int(h2[2]), 0) + 1
        second_dists.append(float((h2[0] - cam_origin).length))

faces = sorted(hits.values(), key=lambda r: -r["hits"])
tot = sum(r["hits"] for r in faces)
by_slot = {}
for r in faces:
    by_slot[str(r["material"])] = by_slot.get(str(r["material"]), 0) + r["hits"]
    r["cosMean"] = round(r["cosSum"] / r["hits"], 4)
    r["cosMin"] = round(r["cosMin"], 4)
    r.pop("cosSum", None)
    idx = r["face"]
    t = tri[idx]
    el = [float(np.linalg.norm(co[t[i]] - co[t[(i + 1) % 3]])) for i in range(3)]
    r["maxEdgeM"] = round(max(el), 6)
    r["aspectEst"] = round(max(el) * max(el) / max(2.0 * float(area[idx]), 1e-30), 1)

zs = [r["z"] for r in faces if r["hits"] > 0]
radii = [r["radius"] for r in faces if r["hits"] > 0]
res = {
    "schema": "r7-01-anime-o05-reproject.v1",
    "blend": blend, "review": review_png,
    "bandMaskPixels": int(mask.sum()), "bandMaskBbox": mask_bbox,
    "bandMaskMedianSrgb255": ([round(float(v), 1) for v in np.median(rgb[mask], axis=0)]
                              if mask.any() else None),
    "raysCast": int(len(xs)),
    "facesHit": len(faces),
    "pixelsCovered": int(tot),
    "slotHitShare": {k: round(v / max(tot, 1), 4) for k, v in sorted(by_slot.items())},
    "backfacePixels": int(first_backface),
    "grazingPixelsCosLt0_25": int(grazing),
    "secondHitPixels": int(second_hits),
    "secondHitMedianDistM": round(float(np.median(second_dists)), 6) if second_dists else None,
    "secondHitTopFaces": sorted([{"face": f, "count": c} for f, c in second_faces.items()],
                                key=lambda rr: -rr["count"])[:8],
    "faceZRange": [round(float(min(zs)), 5), round(float(max(zs)), 5)] if zs else None,
    "faceRadiusRange": [round(float(min(radii)), 5), round(float(max(radii)), 5)] if radii else None,
    "topFaces": faces[:14],
    "camera": {"loc": list(CAM_LOC), "target": list(CAM_TGT), "lensMm": LENS_MM,
               "sensorMm": SENSOR_MM, "res": RES},
}
log("facesHit", len(faces), "slotShare", res["slotHitShare"],
    "backface", first_backface, "grazing", grazing, "secondHit", second_hits)
open(out_json, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))

if debug_png:
    out = np.zeros((h, w, 3), dtype=np.float32)
    out[...] = rgb / 255.0
    out[mask] = np.array([0.0, 1.0, 1.0])
    im = bpy.data.images.new("dbg", width=w, height=h, alpha=True)
    flat = np.concatenate([out[::-1], np.ones((h, w, 1), dtype=np.float32)], axis=2)
    im.pixels.foreach_set(flat.reshape(-1))
    im.filepath_raw = debug_png
    im.file_format = "PNG"
    im.save()
    log("debug mask written", debug_png)

print("O05REPROJECT_OK", out_json)
sys.stdout.flush()
os._exit(0)

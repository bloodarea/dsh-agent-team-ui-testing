"""O-05 attribution, part 2: characterise the band faces and find their provenance.

Part 1 (r7_01_anime_fix_probe05.py) ray-cast every band pixel and found 368 sub-pixel
triangles whose corner texels are mostly hair-orange. This part answers the two questions
that decide the fix:

 Q1  Are the band faces UV-degenerate? For each band face compare
       geometric area  vs  UV-space area (shoelace)  vs  UV bounding-box size
     and the same for a CONTROL sample of faces at the same height / neck radius that do NOT
     appear in the band. A sub-pixel triangle whose UV triangle spans a large texture region
     is filtered against that whole region, so it can read dark even though its three corner
     texels are white - that is a UV defect, and re-projecting the UV fixes it.

 Q2  Which asset do the band faces come from - the body (inherited) or the head (inherited) or
     neither (created by the merge: cap fan / zipper band)? Provenance is established by
     matching the band face's corner positions against the welded vertices of each source
     asset (body identity transform, head with the registration transform from
     merge-report.json).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_fix_probe05b.py -- \
      <merged.blend> <o05_probe.json> <body.blend> <head.blend> <merge-report.json> <out.json>
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
MERGED, PROBE, BODY, HEAD, MERGEREp, OUT = argv[:6]


def log(*a):
    print("[o05b]", *a)
    sys.stdout.flush()


def mesh_arrays(me):
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    lt = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("loop_total", lt)
    ls = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("loop_start", ls)
    return co.reshape(-1, 3), lv.reshape(-1, 3), lt, ls


def loop_uv(me):
    uv = np.empty(len(me.loops) * 2, dtype=np.float32)
    me.uv_layers.active.data.foreach_get("uv", uv)
    return uv.reshape(-1, 2)


def uv_area(uvs):
    a = 0.0
    n = len(uvs)
    for i in range(n):
        x1, y1 = uvs[i]
        x2, y2 = uvs[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


probe = json.loads(Path(PROBE).read_text(encoding="utf-8"))
band_faces = sorted({f["face"] for f in probe["faces"]})
log("band faces", len(band_faces))

bpy.ops.wm.open_mainfile(filepath=MERGED, load_ui=False, use_scripts=False)
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data
co, tri, lt, ls = mesh_arrays(me)
uv = loop_uv(me)
areas = np.empty(len(me.polygons), dtype=np.float32)
me.polygons.foreach_get("area", areas)
mats = np.empty(len(me.polygons), dtype=np.int32)
me.polygons.foreach_get("material_index", mats)
ctrs = np.empty(len(me.polygons) * 3, dtype=np.float32)
me.polygons.foreach_get("center", ctrs)
ctrs = ctrs.reshape(-1, 3)


def face_stats(fi):
    s, n = int(ls[fi]), int(lt[fi])
    fuv = uv[s:s + n]
    uva = uv_area(fuv)
    span = fuv.max(axis=0) - fuv.min(axis=0)
    return {"face": int(fi), "mat": int(mats[fi]), "geomArea": float(areas[fi]),
            "uvArea": float(uva), "uvSpan": [float(span[0]), float(span[1])],
            "uvCentroid": [float(fuv[:, 0].mean()), float(fuv[:, 1].mean())],
            "z": float(ctrs[fi, 2]), "radius": float(np.hypot(ctrs[fi, 0] - 0.04918,
                                                              ctrs[fi, 1] + 0.00061))}


band = [face_stats(f) for f in band_faces]
# ratio of UV area to geometric area: a conformal-ish UV has a roughly constant ratio; a
# degenerate sliver is an extreme outlier
ratios = np.array([b["uvArea"] / max(b["geomArea"], 1e-12) for b in band])
log("band UVarea/geomArea: min %.3e med %.3e max %.3e" %
    (ratios.min(), np.median(ratios), ratios.max()))

# CONTROL: faces in the same z / radius shell that are not in the band
zs = ctrs[:, 2]
rad = np.hypot(ctrs[:, 0] - 0.04918, ctrs[:, 1] + 0.00061)
shell = (zs > 0.330) & (zs < 0.352) & (rad < 0.060)
shell_idx = np.nonzero(shell)[0]
shell_set = set(int(v) for v in shell_idx) - set(band_faces)
ctrl_idx = np.array(sorted(shell_set), dtype=np.int64)
log("control candidates in the same shell", len(ctrl_idx))
rng = np.random.default_rng(20261218)
if len(ctrl_idx) > 4000:
    ctrl_idx = rng.choice(ctrl_idx, size=4000, replace=False)
ctrl = [face_stats(int(f)) for f in ctrl_idx]
cratios = np.array([c["uvArea"] / max(c["geomArea"], 1e-12) for c in ctrl])
log("control UVarea/geomArea: min %.3e med %.3e max %.3e" %
    (cratios.min(), np.median(cratios), cratios.max()))

# distribution comparison: how many band faces exceed the control's p99
p99 = float(np.percentile(cratios, 99))
n_extreme = int((ratios > p99).sum())
log("band faces with UV/geom ratio above control p99 (%.3e): %d of %d" % (p99, n_extreme, len(band)))
# UV span of a typical source triangle: control median
span_ctrl = np.array([max(c["uvSpan"]) for c in ctrl])
span_band = np.array([max(b["uvSpan"]) for b in band])
log("UV max span: control med %.5f p99 %.5f | band med %.5f p99 %.5f" %
    (np.median(span_ctrl), np.percentile(span_ctrl, 99),
     np.median(span_band), np.percentile(span_band, 99)))

# ---- Q2 provenance: match corner positions against the two sources ------------------
mr = json.loads(Path(MERGEREp).read_text(encoding="utf-8"))
S = float(mr["registration"]["scale"])
T = np.array(mr["registration"]["translate"], dtype=np.float64)


def load_src_positions(path, transform):
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
    o = [x for x in bpy.data.objects if x.type == "MESH"][0]
    m = o.data
    n = len(m.vertices)
    c = np.empty(n * 3, dtype=np.float32)
    m.vertices.foreach_get("co", c)
    c = c.reshape(-1, 3).astype(np.float64)
    if transform is not None:
        c = c * S + T
    return c


body_pos = load_src_positions(BODY, None)
head_pos = load_src_positions(HEAD, (S, T))
log("source verts body", len(body_pos), "head", len(head_pos))

from mathutils.kdtree import KDTree

Q = 1e-6


def kd(pts):
    t = KDTree(len(pts))
    for i, p in enumerate(pts):
        t.insert((float(p[0]), float(p[1]), float(p[2])), i)
    t.balance()
    return t


kd_body = kd(body_pos)
kd_head = kd(head_pos)


def provenance(fi):
    s, n = int(ls[fi]), int(lt[fi])
    vs = tri[s:s + n]
    nb = nh = nn = 0
    for v in vs:
        p = co[v]
        r1 = kd_body.find((float(p[0]), float(p[1]), float(p[2])), 5e-5)
        r2 = kd_head.find((float(p[0]), float(p[1]), float(p[2])), 5e-5)
        if r1[2] is not None and r1[2] < 5e-5:
            nb += 1
        elif r2[2] is not None and r2[2] < 5e-5:
            nh += 1
        else:
            nn += 1
    return nb, nh, nn


prov = {"bodyAll": 0, "headAll": 0, "mixed": 0, "none": 0}
detail = []
for b in band:
    nb, nh, nn = provenance(b["face"])
    if nb == 3:
        prov["bodyAll"] += 1
    elif nh == 3:
        prov["headAll"] += 1
    elif nn == 3:
        prov["none"] += 1
    else:
        prov["mixed"] += 1
    b["prov"] = {"body": nb, "head": nh, "none": nn}
    detail.append(b)
log("provenance", prov)

# ---- what the fix must cover: union of band faces + faces whose UV is degenerate in the
# same shell ---------------------------------------------------------------
shell_deg = []
for fi in np.nonzero(shell)[0]:
    st = face_stats(int(fi))
    r = st["uvArea"] / max(st["geomArea"], 1e-12)
    if r > p99 and st["geomArea"] < 5e-8:
        shell_deg.append(st)
log("shell faces with degenerate UV and tiny area:", len(shell_deg))

res = {
    "schema": "r7-01-anime-o05-attrib.v1",
    "merged": MERGED,
    "bandFaces": len(band_faces),
    "provenance": prov,
    "uvStats": {
        "band": {"uvPerGeomMin": float(ratios.min()), "uvPerGeomMedian": float(np.median(ratios)),
                 "uvPerGeomMax": float(ratios.max()),
                 "uvSpanMedian": float(np.median(span_band)),
                 "uvSpanP99": float(np.percentile(span_band, 99))},
        "control": {"count": len(ctrl), "uvPerGeomMin": float(cratios.min()),
                    "uvPerGeomMedian": float(np.median(cratios)),
                    "uvPerGeomMax": float(cratios.max()),
                    "uvPerGeomP99": p99,
                    "uvSpanMedian": float(np.median(span_ctrl)),
                    "uvSpanP99": float(np.percentile(span_ctrl, 99))},
        "bandFacesAboveControlP99": n_extreme,
    },
    "shellFacesDegenerateUV": len(shell_deg),
    "faces": detail,
}
Path(OUT).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print("PROBE05B_OK", OUT, json.dumps(prov))
sys.stdout.flush()

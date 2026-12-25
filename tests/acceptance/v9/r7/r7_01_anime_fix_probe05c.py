"""O-05 attribution, part 3: what does each band face's UV triangle actually sample?

Part 1 found 368 sub-pixel triangles under the dark band. Part 2 found that their UV triangles
are NOT uniformly small: the UV max span p99 is 0.874 while the control p99 is 0.0017, i.e.
some band faces have a UV triangle that covers most of the texture. Workbench TEXTURE shading
filters across the whole UV triangle, so such a face reads whatever dark texel lies inside it
even when its three corner texels are white.

This script measures, per band face:
  * the UV triangle's area and bounding box
  * the fraction of DARK (hair-orange / dark red-brown) texels inside that UV triangle,
    by rasterising the triangle in texture space
  * a control sample of faces in the same z / neck-radius shell
and then reports how much of the band is explained by "UV triangle covers dark texels" versus
"corner texels are already dark".

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_fix_probe05c.py -- \
      <merged.blend> <o05_probe.json> <out.json>
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
MERGED, PROBE, OUT = argv[:3]
NECK_AXIS = (0.04918, -0.00061)


def log(*a):
    print("[o05c]", *a)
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


probe = json.loads(Path(PROBE).read_text(encoding="utf-8"))
band_faces = np.array(sorted({f["face"] for f in probe["faces"]}), dtype=np.int64)
log("band faces", len(band_faces))

bpy.ops.wm.open_mainfile(filepath=MERGED, load_ui=False, use_scripts=False)
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data
co, tri, lt, ls = mesh_arrays(me)
uv = np.empty(len(me.loops) * 2, dtype=np.float32)
me.uv_layers.active.data.foreach_get("uv", uv)
uv = uv.reshape(-1, 2)
areas = np.empty(len(me.polygons), dtype=np.float32)
me.polygons.foreach_get("area", areas)
mats = np.empty(len(me.polygons), dtype=np.int32)
me.polygons.foreach_get("material_index", mats)
ctrs = np.empty(len(me.polygons) * 3, dtype=np.float32)
me.polygons.foreach_get("center", ctrs)
ctrs = ctrs.reshape(-1, 3)

# ---- texture per material slot, plus a dark mask ------------------------------------
tex = {}
for si, slot in enumerate(obj.material_slots):
    m = slot.material
    img = None
    if m:
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image and n.image.name.startswith("Color_"):
                img = n.image
                break
    if img is None:
        continue
    w, h = int(img.size[0]), int(img.size[1])
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(h, w, 4)[:, :, :3]
    r, g, b = px[:, :, 0], px[:, :, 1], px[:, :, 2]
    v = px.max(axis=2)
    # "dark red-brown / hair orange": the band's own rendered colour is ~(0.56,0.17,0.00) sRGB
    # which is linear ~(0.27,0.025,0.0). Use a generous test: red-dominant and not white.
    dark = (r > g + 0.06) & (r > b + 0.10) & (v < 0.85)
    white = (v > 0.80) & (np.abs(r - g) < 0.10) & (np.abs(g - b) < 0.12)
    tex[si] = {"img": img.name, "w": w, "h": h, "px": px, "dark": dark, "white": white}
    log("slot", si, img.name, w, h, "dark frac %.3f white frac %.3f"
        % (dark.mean(), white.mean()))


def texel(mi, u, v):
    t = tex.get(int(mi))
    if t is None:
        return None
    x = int(np.clip(u, 0, 0.999999) * t["w"])
    y = int(np.clip(v, 0, 0.999999) * t["h"])
    return t["px"][y, x]


def uv_triangle_stats(fi, nsamp=12):
    s, n = int(ls[fi]), int(lt[fi])
    fuv = uv[s:s + n]
    u0, u1 = float(fuv[:, 0].min()), float(fuv[:, 0].max())
    v0, v1 = float(fuv[:, 1].min()), float(fuv[:, 1].max())
    span = max(u1 - u0, v1 - v0)
    uva = 0.0
    for i in range(n):
        a, b = fuv[i], fuv[(i + 1) % n]
        uva += a[0] * b[1] - b[0] * a[1]
    uva = abs(uva) / 2.0
    mi = int(mats[fi])
    t = tex.get(mi)
    darkfrac = None
    whitefrac = None
    if t is not None and n >= 3:
        # barycentric sampling of the UV triangle
        A, B, C = fuv[0], fuv[1], fuv[2]
        us, vs = [], []
        for i in range(nsamp + 1):
            for j in range(nsamp + 1 - i):
                k = nsamp - i - j
                us.append((i * A[0] + j * B[0] + k * C[0]) / nsamp)
                vs.append((i * A[1] + j * B[1] + k * C[1]) / nsamp)
        us = np.clip(np.asarray(us), 0, 0.999999)
        vs = np.clip(np.asarray(vs), 0, 0.999999)
        xi = (us * t["w"]).astype(np.int64)
        yi = (vs * t["h"]).astype(np.int64)
        darkfrac = float(t["dark"][yi, xi].mean())
        whitefrac = float(t["white"][yi, xi].mean())
    corner_dark = 0
    if t is not None:
        for u_, v_ in fuv:
            x = int(np.clip(u_, 0, 0.999999) * t["w"])
            y = int(np.clip(v_, 0, 0.999999) * t["h"])
            if t["dark"][y, x]:
                corner_dark += 1
    return {"face": int(fi), "mat": mi, "nloops": n, "geomArea": float(areas[fi]),
            "uvArea": float(uva), "uvSpan": [u1 - u0, v1 - v0], "uvMaxSpan": float(span),
            "uvBBox": [u0, v0, u1, v1], "uvCentroid": [float(fuv[:, 0].mean()),
                                                       float(fuv[:, 1].mean())],
            "darkFrac": darkfrac, "whiteFrac": whitefrac, "cornersDark": corner_dark,
            "z": float(ctrs[fi, 2]),
            "radius": float(np.hypot(ctrs[fi, 0] - NECK_AXIS[0], ctrs[fi, 1] - NECK_AXIS[1]))}


band = [uv_triangle_stats(int(f)) for f in band_faces]

# ---- control: same shell, not in band -----------------------------------------------
zs = ctrs[:, 2]
rad = np.hypot(ctrs[:, 0] - NECK_AXIS[0], ctrs[:, 1] - NECK_AXIS[1])
shell = np.nonzero((zs > 0.330) & (zs < 0.352) & (rad < 0.060))[0]
shell = np.setdiff1d(shell, band_faces)
rng = np.random.default_rng(20261218)
ctrl_idx = rng.choice(shell, size=min(3000, len(shell)), replace=False)
ctrl = [uv_triangle_stats(int(f)) for f in ctrl_idx]

bd = np.array([b["darkFrac"] for b in band if b["darkFrac"] is not None])
cd = np.array([c["darkFrac"] for c in ctrl if c["darkFrac"] is not None])
log("band darkFrac: mean %.4f med %.4f p90 %.4f" %
    (bd.mean(), np.median(bd), np.percentile(bd, 90)))
log("control darkFrac: mean %.4f med %.4f p90 %.4f" %
    (cd.mean(), np.median(cd), np.percentile(cd, 90)))

# classification
cls = {"uvSpansDark": 0, "cornersDarkOnly": 0, "cleanUV": 0, "other": 0}
for b in band:
    span_big = b["uvMaxSpan"] > 0.02
    dk = (b["darkFrac"] or 0.0)
    if span_big and dk > 0.05:
        cls["uvSpansDark"] += 1
    elif b["cornersDark"] >= 1:
        cls["cornersDarkOnly"] += 1
    elif dk > 0.05:
        cls["uvSpansDark"] += 1
    elif dk <= 0.02:
        cls["cleanUV"] += 1
    else:
        cls["other"] += 1
log("band classification", cls)

# how many band faces are "created" faces (high index) vs source faces
nfaces = len(me.polygons)
created_like = int((band_faces > 4595007 + 1000).sum())
log("band faces above body+head face count", created_like, "of", len(band_faces),
    "| total merged faces", nfaces)
hi = np.sort(band_faces)[-10:]
log("highest band face indices", hi.tolist())

res = {"schema": "r7-01-anime-o05-uvanalysis.v1", "merged": MERGED,
       "bandFaces": int(len(band_faces)),
       "totalFaces": int(nfaces),
       "bandFaceIndexRange": [int(band_faces.min()), int(band_faces.max())],
       "bandFacesAboveBodyHeadCount": created_like,
       "bandDarkFrac": {"mean": float(bd.mean()), "median": float(np.median(bd)),
                        "p90": float(np.percentile(bd, 90))},
       "controlDarkFrac": {"n": int(len(cd)), "mean": float(cd.mean()),
                           "median": float(np.median(cd)), "p90": float(np.percentile(cd, 90))},
       "classification": cls,
       "band": band}
Path(OUT).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print("PROBE05C_OK", OUT, json.dumps(cls))
sys.stdout.flush()

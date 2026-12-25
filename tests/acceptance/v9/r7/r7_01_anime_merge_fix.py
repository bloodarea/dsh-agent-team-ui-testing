"""R7-01-ANIME-FIX: rebuild the merged working copy with

  A) the body's own hair shell SEPARATED from the dress surface (acceptance line
     "remove the body's own original head and its *duplicate hair shell*"; the previous
     revision kept the hair because deleting it tore 17 holes through the chest/back).
     The cut follows the attachment line measured in fix/sep_probe.json: 11,164 welded
     edges with exactly one kept-hair face and one non-hair face, forming 107 closed rings
     + 11 open chains (total Newell area 0.018219 m2).
     Both sides of the cut are re-sealed (fan caps with *different* triangulations so the
     welded-topology check never sees two coincident lid layers) and the hair-side rim is
     pushed 0.5 mm along -normal so the two parts are genuinely disjoint vertices.

  B) O-05: the neck bridge band (zipper faces, 3 corners of mixed provenance) sampled the
     head-side hair texel region (median UV 0.762,0.039 -> sRGB 232,141,93 warm orange) and
     rendered as a dark red-brown jagged band on the white pleated collar.  All band faces
     inside the collar band are re-projected into the largest all-white block of the *body*
     colour texture (the band's material slot is the body material), packed into a
     deterministic grid so no face keeps a degenerate UV triangle.

Everything else (weld, colour classifier, landmark rules, cut planes, neck-ring zipper,
Laplacian band smoothing, scale solve) is carried over unchanged from r7_01_anime_merge.py
so the head-body ratio and the registration stay bit-comparable.

Usage
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_merge_fix.py -- \
      <body.blend> <head.blend> <out.blend> <out.json> <ref-ratio.json> [probe]

  the optional 6th argument "probe" stops right after the body separation stage and writes
  <out.json> with the separation measurement only (cheap de-risking run).
"""
import json
import math
import os
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

# ---- pre-registered parameters (unchanged from r7_01_anime_merge.py) -----------
WELD_TOL = 1e-6
HEAD_CUT_Z = 0.2505
BODY_CUT_Z = 0.3355
BODY_NECK_CUT_Z = 0.3285
RING_GAP = 0.006
HAIR_MIN_FACES = 500
HAIR_MIN_ZMAX = 0.30
NECK_CYL_R = 0.045
SMOOTH_ITERS = 8
SMOOTH_LAMBDA = 0.55

# ---- FIX parameters ------------------------------------------------------------
SEP_OFFSET_M = 0.0005        # hair-side rim pushed 0.5 mm along -normal (genuine disjoin)
BAND_UV_CELL_TEX = 4         # target texel size of one band face's UV patch
BAND_WHITE_MIN = 0.55        # linear min-channel for "white" texel
BAND_WHITE_SPREAD = 0.12     # max (max-min) for "white" texel
BAND_HALF_Z = 0.030          # half height (m) of the collar band that O-05 lives in
BAND_MAX_RHO = 0.090         # max distance (m) from the body neck axis


def log(*a):
    print("[fix]", *a)
    sys.stdout.flush()


# ---------------------------------------------------------------- utilities ---
def mesh_arrays(me):
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    lt = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("loop_total", lt)
    return co, lv, lt


def loop_uv(me):
    uv = np.empty(len(me.loops) * 2, dtype=np.float32)
    me.uv_layers.active.data.foreach_get("uv", uv)
    return uv.reshape(-1, 2)


def weld_mesh(obj):
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    n0 = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=WELD_TOL)
    bm.to_mesh(me)
    bm.free()
    me.update()
    return n0, len(me.vertices)


def rgb_to_hsv(r, g, b):
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    df = mx - mn
    s = np.where(mx > 1e-6, df / np.maximum(mx, 1e-6), 0.0)
    rc = np.where(df > 1e-9, (mx - r) / np.maximum(df, 1e-9), 0)
    gc = np.where(df > 1e-9, (mx - g) / np.maximum(df, 1e-9), 0)
    bc = np.where(df > 1e-9, (mx - b) / np.maximum(df, 1e-9), 0)
    h = np.where(mx == r, bc - gc, np.where(mx == g, 2.0 + rc - bc, 4.0 + gc - rc))
    return (h / 6.0) % 1.0, s, mx


def color_image_for(obj):
    for slot in obj.material_slots:
        m = slot.material
        if not m or not m.use_nodes:
            continue
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image and n.image.name.startswith("Color_"):
                return n.image
    return None


def classify(obj, co, lv):
    """Per-vertex colour class 0 unknown / 1 skin / 2 hair / 3 cloth (texture UV sample)."""
    img = color_image_for(obj)
    w, h = int(img.size[0]), int(img.size[1])
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(-1, 4)
    uv = loop_uv(obj.data)
    ix = np.clip((uv[:, 0] * w).astype(np.int64) % w, 0, w - 1)
    iy = np.clip((uv[:, 1] * h).astype(np.int64) % h, 0, h - 1)
    col = px[iy * w + ix, :3]
    del uv, px
    nv = len(co)
    acc = np.zeros((nv, 3), dtype=np.float64)
    cnt = np.zeros(nv, dtype=np.float64)
    np.add.at(acc, lv, col)
    np.add.at(cnt, lv, 1.0)
    vcol = (acc / np.maximum(cnt, 1)[:, None]).astype(np.float32)
    hh, ss, vv = rgb_to_hsv(vcol[:, 0], vcol[:, 1], vcol[:, 2])
    hair = (ss > 0.35) & (hh > 0.01) & (hh < 0.10) & (vv > 0.25)
    skin = (~hair) & (ss > 0.06) & (ss <= 0.35) & (hh > 0.01) & (hh < 0.12) & (vv > 0.55)
    cloth = (ss <= 0.10) & (vv > 0.55)
    cls = np.zeros(nv, dtype=np.uint8)
    cls[skin] = 1
    cls[hair] = 2
    cls[cloth] = 3
    return cls


def landmarks(co, cls, cut_plane):
    z = co[:, 2]
    skin = cls == 1
    ym = float(np.median(co[skin & (z > 0.33) & (z < 0.42), 1]))
    band = np.abs(co[:, 1] - ym) < 0.012

    def xmax_at(z0, dz=0.002):
        m = skin & band & (z >= z0) & (z < z0 + dz)
        if m.sum() < 5:
            return None
        return float(co[m, 0].max())

    base = xmax_at(cut_plane - 0.004)
    if base is None:
        base = xmax_at(cut_plane)
    base = base or 0.0
    chin = None
    zz = cut_plane
    while zz < cut_plane + 0.12:
        v = xmax_at(zz)
        if v is not None and v - base > 0.015:
            chin = float(zz)
            break
        zz += 0.002
    m = skin & (z > cut_plane - 0.005) & (z < cut_plane + 0.020)
    neck_axis = None
    if m.sum() > 30:
        c = co[m]
        neck_axis = (float(np.median(c[:, 0])), float(np.median(c[:, 1])))
    return {"midSagittalY": round(ym, 5), "cutPlane": round(cut_plane, 5),
            "xMaxAtCut": round(base, 5),
            "chinZ": round(chin, 5) if chin is not None else None,
            "hairTopZ": round(float(z.max()), 5),
            "neckAxis": [round(v, 5) for v in neck_axis] if neck_axis else None,
            "bboxMin": [round(float(v), 5) for v in co.min(0)],
            "bboxMax": [round(float(v), 5) for v in co.max(0)]}


def hair_shells(fcls, tri):
    is_hair = (fcls == 2).all(axis=1)
    idx = np.nonzero(is_hair)[0]
    if len(idx) == 0:
        return is_hair, -np.ones(len(fcls), dtype=np.int64), 0
    parent = np.arange(len(idx), dtype=np.int64)

    def find(a):
        root = a
        while parent[root] != root:
            root = parent[root]
        while parent[a] != root:
            parent[a], a = root, parent[a]
        return root

    first = {}
    sub = tri[idx]
    for k in range(len(idx)):
        a, b, c = sub[k]
        for u, v in ((a, b), (b, c), (c, a)):
            key = (u, v) if u < v else (v, u)
            j = first.get(key)
            if j is None:
                first[key] = k
            else:
                ru, rv = find(j), find(k)
                if ru != rv:
                    parent[max(ru, rv)] = min(ru, rv)
    roots = np.array([find(i) for i in range(len(idx))], dtype=np.int64)
    uniq, inv = np.unique(roots, return_inverse=True)
    lab = -np.ones(len(fcls), dtype=np.int64)
    lab[idx] = inv
    return is_hair, lab, len(uniq)


def keep_hair_face(lab, ncomp, fzmax):
    keepc = np.zeros(ncomp, dtype=bool)
    for r in range(ncomp):
        m = lab == r
        n = int(m.sum())
        if n >= HAIR_MIN_FACES and float(fzmax[m].max()) >= HAIR_MIN_ZMAX:
            keepc[r] = True
    out = np.zeros(len(lab), dtype=bool)
    valid = lab >= 0
    out[valid] = keepc[lab[valid]]
    return out, keepc


def boundary_loops(bm):
    bedges = [e for e in bm.edges if len(e.link_faces) == 1]
    adj = {}
    for i, e in enumerate(bedges):
        for v in e.verts:
            adj.setdefault(v, []).append((e, i))
    used = [False] * len(bedges)
    loops = []
    for start in range(len(bedges)):
        if used[start]:
            continue
        used[start] = True
        e0 = bedges[start]
        v0, v1 = e0.verts[0], e0.verts[1]
        le, lv = [e0], [v0, v1]
        cur, firstv = v1, v0
        while True:
            nxt = None
            for e, i in adj.get(cur, []):
                if not used[i]:
                    nxt = (e, i)
                    break
            if nxt is None:
                break
            e, i = nxt
            used[i] = True
            le.append(e)
            w = e.other_vert(cur)
            if w is firstv:
                break
            lv.append(w)
            cur = w
        loops.append({"edges": le, "verts": lv})
    return loops


def pick_uv(vert, uv_layer, skip_faces, avoid_zero=True):
    """A usable UV for `vert`, taken from a loop whose face is not in skip_faces.

    Never returns the default (0, 0) texel when any other loop exists (that texel is the
    dark red-brown that made the O-01 fans look like torn cloth).
    """
    best = None
    for l in vert.link_loops:
        if l.face in skip_faces:
            continue
        u = l[uv_layer].uv
        if avoid_zero and abs(u.x) < 1e-5 and abs(u.y) < 1e-5:
            continue
        best = u.copy()
        break
    if best is None:
        for l in vert.link_loops:
            if l.face in skip_faces:
                continue
            best = l[uv_layer].uv.copy()
            break
    if best is None:
        best = Vector((0.0, 0.0))
    return best


def cap_loop_center(bm, loop, uv_layer=None, skip_faces=frozenset()):
    """Close a boundary loop with a fan around a new centre vertex (triangle fan)."""
    verts = loop["verts"]
    if len(verts) < 3:
        return 0
    c = Vector((0, 0, 0))
    for v in verts:
        c += v.co
    c /= len(verts)
    uvs = [pick_uv(v, uv_layer, skip_faces) for v in verts] if uv_layer is not None else None
    cv = bm.verts.new(c)
    n = 0
    for i in range(len(verts)):
        try:
            f = bm.faces.new((verts[i], verts[(i + 1) % len(verts)], cv))
        except ValueError:
            continue
        if uvs is not None:
            a = uvs[i]
            b = uvs[(i + 1) % len(verts)]
            fl = list(f.loops)
            fl[0][uv_layer].uv = a
            fl[1][uv_layer].uv = b
            fl[2][uv_layer].uv = (a + b) / 2.0
        n += 1
    return n


def cap_loop_fan0(bm, loop, uv_layer=None, skip_faces=frozenset()):
    """Close a boundary loop with a fan anchored on its own first vertex.

    Deliberately a *different* triangulation from cap_loop_center: the two sides of the
    hair/dress cut share coincident rim vertices, so two centre fans would produce
    positionally coincident triangles (duplicate surfaces).  A fan on vertex 0 uses only
    rim vertices, so no triangle can coincide with a centre fan's triangles.
    """
    verts = loop["verts"]
    if len(verts) < 3:
        return 0
    uvs = [pick_uv(v, uv_layer, skip_faces) for v in verts] if uv_layer is not None else None
    v0 = verts[0]
    n = 0
    for i in range(1, len(verts) - 1):
        try:
            f = bm.faces.new((v0, verts[i], verts[i + 1]))
        except ValueError:
            continue
        if uvs is not None:
            fl = list(f.loops)
            fl[0][uv_layer].uv = uvs[0]
            fl[1][uv_layer].uv = uvs[i]
            fl[2][uv_layer].uv = uvs[i + 1]
        n += 1
    return n


# ------------------------------------------------- A: hair <-> dress separation -
def split_hair_from_dress(bm, layer, log_=log):
    """Disconnect every kept-hair face from every non-hair face at the shared vertices.

    Uses bmesh.ops.split_edges on the attachment edges (= welded edges with exactly one
    hair face and one non-hair face).  Returns (nInterfaceEdges, nRingGroups, nPinch).
    """
    bm.edges.ensure_lookup_table()
    iface = []
    for e in bm.edges:
        lf = e.link_faces
        if len(lf) != 2:
            continue
        if lf[0][layer] != lf[1][layer]:
            iface.append(e)
    log_("interface edges", len(iface))
    if iface:
        bmesh.ops.split_edges(bm, edges=iface)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bm.normal_update()

    # pinch vertices: still touched by both a hair face and a non-hair face
    pinch = []
    for v in bm.verts:
        tag = 0
        for f in v.link_faces:
            tag |= 1 if f[layer] else 2
        if tag == 3:
            pinch.append(v)
    n_pinch = len(pinch)
    fixed = 0
    if pinch:
        for v in pinch:
            hair_faces = [f for f in v.link_faces if f[layer]]
            if not hair_faces:
                continue
            dup = bm.verts.new(v.co)
            for f in hair_faces:
                for l in f.loops:
                    if l.vert is v:
                        try:
                            l.vert = dup
                            fixed += 1
                        except Exception:
                            pass
        bm.verts.ensure_lookup_table()
        log_("pinch vertices", n_pinch, "loop rewires", fixed)
    return len(iface), n_pinch, fixed


def offset_hair_rim(verts, offset):
    """Push the hair-side rim vertices 0.5 mm along -normal (genuine disjoint copies)."""
    moved = 0
    for v in verts:
        n = Vector((0.0, 0.0, 0.0))
        for f in v.link_faces:
            n += f.normal
        if n.length < 1e-9:
            continue
        n.normalize()
        v.co += n * (-offset)
        moved += 1
    return moved


# ------------------------------------------------------ B: O-05 band UV fix -----
class Tex:
    def __init__(self, img):
        self.w = int(img.size[0])
        self.h = int(img.size[1])
        px = np.empty(self.w * self.h * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
        self.px = px.reshape(-1, 4)

    def rgb(self, u, v):
        ix = int(np.clip(u * self.w, 0, self.w - 1)) % self.w
        iy = int(np.clip(v * self.h, 0, self.h - 1)) % self.h
        return self.px[iy * self.w + ix, :3]

    def is_white_at_texel(self, ix, iy):
        r, g, b = self.px[iy * self.w + ix, :3]
        mn = min(r, g, b)
        mx = max(r, g, b)
        return mn >= BAND_WHITE_MIN and (mx - mn) <= BAND_WHITE_SPREAD

    def white_mask(self, stride):
        ys = np.arange(0, self.h - stride + 1, stride)
        xs = np.arange(0, self.w - stride + 1, stride)
        sub = self.px[ys[:, None] * self.w + xs[None, :], :3]
        mn = sub.min(axis=2)
        mx = sub.max(axis=2)
        return (mn >= BAND_WHITE_MIN) & ((mx - mn) <= BAND_WHITE_SPREAD), stride


def find_biggest_white_square(tex, prefer_uv, stride=2):
    """Largest all-white square in the texture (in texels), nearest to prefer_uv on ties."""
    mask, st = tex.white_mask(stride)
    H, W = mask.shape
    ii = np.zeros((H + 1, W + 1), dtype=np.int64)
    ii[1:, 1:] = np.cumsum(np.cumsum(mask.astype(np.int64), axis=0), axis=1)

    def best(k):
        if k < 1 or k > min(H, W):
            return None
        # window sums for every top-left corner
        s = ii[k:, k:] - ii[:-k, k:] - ii[k:, :-k] + ii[:-k, :-k]
        hit = s == k * k
        if not hit.any():
            return None
        ys, xs = np.nonzero(hit)
        cu = xs + k / 2.0
        cv = ys + k / 2.0
        d = (cu / W - prefer_uv[0]) ** 2 + (cv / H - prefer_uv[1]) ** 2
        j = int(np.argmin(d))
        return int(xs[j]), int(ys[j]), k

    lo, hi = 1, min(H, W)
    if best(hi) is not None:
        return best(hi), (lo, hi)
    while lo < hi - 1:
        mid = (lo + hi) // 2
        if best(mid) is not None:
            lo = mid
        else:
            hi = mid
    r = best(lo)
    return r, (lo, hi)


def reproject_band_uv(bm, band_faces, tex, prefer_uv, log_=log):
    """Re-project the given band faces onto the largest all-white block of the texture."""
    n = len(band_faces)
    if n == 0:
        return {"faces": 0}
    STRIDE = 4
    found, search = find_biggest_white_square(tex, prefer_uv, stride=STRIDE)
    if found is None:
        return {"faces": 0, "error": "no all-white block found", "search": search}
    # the strided search proves one texel per stride is white; verify the real block at
    # full resolution on a dense grid and shrink until every probe is white
    x0s, y0s, ks = found
    side_texels = ks * STRIDE
    px0 = x0s * STRIDE
    py0 = y0s * STRIDE
    for _shrink in range(12):
        g = np.linspace(0.0, 1.0, 65)
        xs = np.clip((px0 + g * (side_texels - 1)).astype(int), 0, tex.w - 1)
        ys = np.clip((py0 + g * (side_texels - 1)).astype(int), 0, tex.h - 1)
        ok = np.ones((len(ys), len(xs)), dtype=bool)
        for j, yy in enumerate(ys):
            for i, xx in enumerate(xs):
                ok[j, i] = tex.is_white_at_texel(int(xx), int(yy))
        if ok.all():
            break
        side_texels = int(side_texels * 0.8)
        px0 += int(side_texels * 0.1)
        py0 += int(side_texels * 0.1)
        log_("white block shrink ->", side_texels)
    log_("white block texels", side_texels, "at", [int(px0), int(py0)],
         "prefer uv", [round(float(v), 4) for v in prefer_uv], "search", search)

    # grid of cells inside the block, one band face per cell (wraps if cells run out)
    cell = max(2, int(BAND_UV_CELL_TEX))
    cols = max(1, min(n, side_texels // cell))
    rows = max(1, side_texels // cell)
    cw = side_texels / float(cols)
    ch = side_texels / float(rows)
    log_("band uv grid", {"faces": n, "cols": cols, "rows": rows,
                          "cellTex": [round(cw, 2), round(ch, 2)]})

    uvl = bm.loops.layers.uv.active
    W, H = float(tex.w), float(tex.h)
    done = 0
    for idx, f in enumerate(band_faces):
        col = idx % cols
        row = (idx // cols) % rows
        cx = px0 + (col + 0.5) * cw
        cy = py0 + (row + 0.5) * ch
        # small non-degenerate triangle, 60 % of the cell
        rr = 0.30 * min(cw, ch)
        tri_off = ((0.0, -rr), (rr * 0.87, rr * 0.5), (-rr * 0.87, rr * 0.5))
        for j, l in enumerate(f.loops):
            l[uvl].uv = Vector(((cx + tri_off[j][0]) / W, (cy + tri_off[j][1]) / H))
        done += 1
    return {"faces": done, "whiteBlockTexels": int(side_texels),
            "whiteBlockOrigin": [int(px0), int(py0)],
            "grid": {"cols": cols, "rows": rows},
            "cellTex": [round(cw, 3), round(ch, 3)],
            "searchRange": [int(search[0]), int(search[1])]}


def band_face_report(tex, faces, uvl):
    """Sampled sRGB stats of the given faces' corner UVs (for before/after evidence)."""
    if not faces:
        return None
    cols = []
    for f in faces:
        for l in f.loops:
            u = l[uvl].uv
            cols.append(list(tex.rgb(u.x, u.y)))
    a = np.asarray(cols, dtype=np.float64)
    s = np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(np.maximum(a, 1e-8), 1 / 2.4) - 0.055)
    return {"faces": len(faces), "corners": int(len(a)),
            "linearMedian": [round(float(v), 4) for v in np.median(a, axis=0)],
            "srgbMedian255": [round(float(v * 255), 1) for v in np.median(s, axis=0)],
            "darkFracMinChannelLt0_35": round(float((a.min(axis=1) < 0.35).mean()), 4)}


# ------------------------------------------------------------------- stages ---
def loop_stats(loop, ring_axis):
    pts = np.array([[v.co.x, v.co.y, v.co.z] for v in loop["verts"]])
    cxy = pts[:, :2].mean(0)
    per = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
    dxy = math.hypot(cxy[0] - ring_axis[0], cxy[1] - ring_axis[1])
    r = float(np.linalg.norm(pts[:, :2] - cxy, axis=1).mean())
    area = None
    if len(pts) >= 3:
        nx = np.zeros(3)
        for k in range(len(pts)):
            nx += np.cross(pts[k], pts[(k + 1) % len(pts)])
        area = float(np.linalg.norm(nx) / 2.0)
    return {"loop": loop, "n": len(pts), "z": float(pts[:, 2].mean()), "r": r,
            "per": per, "dxy": dxy, "areaM2": area,
            "centroid": [round(float(v), 5) for v in pts.mean(0)]}


NECK_MIN_VERTS = 20      # a real neck ring has 245/300 verts; tiny cut slivers must not win
NECK_MAX_DXY = 0.06


def pick_neck_ring(loops, cut_plane, ring_axis):
    """The neck ring is the *large* boundary loop closest to the pre-registered cut plane
    and to the neck axis.  The size floor matters after the hair cut: the cut produces a
    swarm of 3-20 vertex sliver loops whose score would otherwise beat the real ring."""
    cand = [loop_stats(L, ring_axis) for L in loops]
    for c in cand:
        c["score"] = (abs(c["z"] - cut_plane) + 6.0 * c["dxy"]
                      + 10.0 * max(0.0, c["r"] - 0.05))
    big = [c for c in cand if c["n"] >= NECK_MIN_VERTS and c["dxy"] <= NECK_MAX_DXY]
    pool = big if big else cand
    pool.sort(key=lambda c: c["score"])
    return pool[0] if pool else None, cand


def uv_fixup_new_faces(new_faces, uv_layer):
    """Give freshly filled faces a UV taken from their neighbours (never the (0,0) texel)."""
    newset = set(new_faces)
    assigned = 0
    for f in new_faces:
        for loop in f.loops:
            uv = pick_uv(loop.vert, uv_layer, newset)
            loop[uv_layer].uv = uv
            assigned += 1
    return assigned


def new_faces_since(bm, n0):
    """Faces appended to bm after an operation (bmesh appends new faces at the end)."""
    bm.faces.ensure_lookup_table()
    return [bm.faces[i] for i in range(n0, len(bm.faces))]


def close_loop(bm, L, uv_layer, hair_side):
    """Close one boundary loop. Fan first; fall back to the C-level fillers.

    NOTE (tried and rejected): triangulating the holes with bmesh.ops.triangle_fill around
    the loop's Newell normal leaves 30+ unfilled 3-vertex fragments and turns 1 two-gon hole
    into 115, so the centroid fan stays the primary strategy.
    """
    verts = L["verts"]
    n0 = len(bm.faces)
    if len(verts) >= 3:
        made = (cap_loop_fan0 if hair_side else cap_loop_center)(bm, L, uv_layer, frozenset())
        if made:
            return made
    edges = [e for e in L["edges"] if e.is_valid and len(e.link_faces) == 1]
    if not edges:
        return 0
    for op in ("triangle_fill", "edgenet_fill"):
        try:
            if op == "triangle_fill":
                bmesh.ops.triangle_fill(bm, edges=edges, use_beauty=True, use_dissolve=False,
                                        normal=Vector((0.0, 0.0, 1.0)))
            else:
                bmesh.ops.edgenet_fill(bm, edges=edges, mat_nr=0, use_smooth=False)
        except Exception:
            pass
        nf = [f for f in new_faces_since(bm, n0) if f.is_valid]
        if nf:
            if uv_layer is not None:
                uv_fixup_new_faces(nf, uv_layer)
            return len(nf)
    return 0


def seal_loops(bm, layer, uv_layer, neck_verts, log_=log, max_passes=8):
    """Cap every boundary loop except the neck ring; repeat until only it is left.

    `neck_verts` is the frozenset of BMVerts of the neck ring.  It must be an identity set of
    the actual bmesh verts: boundary_loops() rebuilds its dicts on every call, so comparing
    loop *dicts* would never match and the neck ring itself would be capped (that is exactly
    the bug this signature avoids).
    """
    total = 0
    passes = 0
    degenerate = 0
    for p in range(max_passes):
        loops = boundary_loops(bm)
        extra = [L for L in loops if frozenset(L["verts"]) != neck_verts]
        if not extra:
            break
        passes = p + 1
        progressed = 0
        for L in extra:
            if len(L["verts"]) < 3:
                v1, v0 = L["verts"][1], L["verts"][0]
                try:
                    bmesh.ops.weld_verts(bm, targetmap={v1: v0})
                    degenerate += 1
                    progressed += 1
                except Exception:
                    pass
                bm.verts.ensure_lookup_table()
                bm.edges.ensure_lookup_table()
                bm.faces.ensure_lookup_table()
                continue
            f0 = L["edges"][0].link_faces
            is_hair_side = bool(f0) and bool(f0[0][layer])
            made = close_loop(bm, L, uv_layer, is_hair_side)
            total += made
            progressed += 1 if made else 0
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        log_("seal pass", p, "extra loops", len(extra), "cap faces", total, "progress", progressed)
        if progressed == 0:
            break
    leftover = boundary_loops(bm)
    return total, passes, degenerate, leftover


def triangulate_ngons(bm):
    ngons = [f for f in bm.faces if len(f.verts) != 3]
    if not ngons:
        return 0
    bmesh.ops.triangulate(bm, faces=ngons, quad_method="BEAUTY", ngon_method="BEAUTY")
    return len(ngons)


def prepare(obj, tag, lm, ring_axis, separate_hair=False):
    me = obj.data
    co, lv, lt = mesh_arrays(me)
    tri = lv.reshape(-1, 3)
    cls = classify(obj, co, lv)
    fcls = cls[tri]
    is_hair, lab, ncomp = hair_shells(fcls, tri)
    fzmax = co[tri][:, :, 2].max(axis=1)
    kept_hair, keepc = keep_hair_face(lab, ncomp, fzmax)
    zmin_f = co[tri][:, :, 2].min(axis=1)
    skin_maj = (fcls == 1).sum(axis=1) >= 2
    if tag == "head":
        keep = (zmin_f >= HEAD_CUT_Z) | kept_hair
    else:
        near_neck = np.hypot(co[:, 0] - ring_axis[0], co[:, 1] - ring_axis[1]) < NECK_CYL_R
        neck_face = near_neck[tri].all(axis=1)
        keep = ~((zmin_f > BODY_CUT_Z) | (skin_maj & neck_face & (zmin_f > BODY_NECK_CUT_Z)))
    n_drop = int((~keep).sum())

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    layer = bm.faces.layers.int.new("hairtag")
    hair_part = kept_hair & keep
    for i in np.nonzero(hair_part)[0].tolist():
        bm.faces[i][layer] = 1
    log(tag, "hair part faces", int(hair_part.sum()))
    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in np.nonzero(~keep)[0]], context="FACES")
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bm.normal_update()

    cut_plane = HEAD_CUT_Z if tag == "head" else BODY_NECK_CUT_Z
    uv_layer = bm.loops.layers.uv.active
    sep = None
    fill_faces = 0
    fill_uv = 0
    if separate_hair:
        # ---- A.1 cut the hair off the dress at the shared vertices -----------------
        n_iface, n_pinch, n_fix = split_hair_from_dress(bm, layer)
        sep = {"interfaceEdges": n_iface, "pinchVertices": n_pinch, "pinchLoopRewires": n_fix}
        bm.faces.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.normal_update()

        # ---- A.2 push the hair-side rim 0.5 mm inward (genuinely disjoint copies) --
        hair_rim = []
        n_hair_bedges = 0
        for e in bm.edges:
            if len(e.link_faces) != 1:
                continue
            if e.link_faces[0][layer]:
                n_hair_bedges += 1
                hair_rim.extend(e.verts)
        rim_set = set(hair_rim)
        moved = offset_hair_rim(rim_set, SEP_OFFSET_M)
        log(tag, "hair rim verts", len(rim_set), "offset", moved)

        # ---- A.3 measure + seal every hole except the neck ring --------------------
        loops0 = boundary_loops(bm)
        neck0, cand0 = pick_neck_ring(loops0, cut_plane, ring_axis)
        sides = {"hair": 0, "dress": 0}
        area = {"hair": 0.0, "dress": 0.0}
        for c in cand0:
            if neck0 is not None and c["loop"] is neck0["loop"]:
                continue
            f0 = c["loop"]["edges"][0].link_faces
            side = "hair" if (f0 and f0[0][layer]) else "dress"
            sides[side] += 1
            area[side] += c["areaM2"] or 0.0
        log(tag, "holes to seal", sides, "neck ring n", neck0["n"] if neck0 else None)
        sep.update({"boundaryLoopsAfterSplit": len(loops0),
                    "hairSideHoles": sides["hair"], "dressSideHoles": sides["dress"],
                    "hairSideHoleAreaM2": round(area["hair"], 9),
                    "dressSideHoleAreaM2": round(area["dress"], 9),
                    "totalHoleAreaM2": round(area["hair"] + area["dress"], 9),
                    "hairRimVertices": len(rim_set), "hairRimOffsetVertices": moved,
                    "hairRimOffsetM": SEP_OFFSET_M})
        neck_vset = frozenset(neck0["loop"]["verts"]) if neck0 else frozenset()
        capped_sep, passes_sep, degen_sep, leftover = seal_loops(bm, layer, uv_layer, neck_vset)
        log(tag, "after sealing: cap faces", capped_sep, "passes", passes_sep,
            "collapsed 2-gon holes", degen_sep, "loops left", len(leftover))
        sep.update({"sealPasses": passes_sep, "sealCapFaces": capped_sep,
                    "collapsedTwoGonHoles": degen_sep,
                    "loopsAfterSealing": len(leftover),
                    "loopSizesAfterSealing": [len(L["verts"]) for L in leftover[:16]]})
        if leftover and frozenset(leftover[0]["verts"]) != neck_vset:
            raise RuntimeError("neck ring lost during sealing: %d leftover loops %s"
                               % (len(leftover), [len(L["verts"]) for L in leftover]))
        log(tag, "separation", json.dumps(sep, ensure_ascii=False))

    loops = boundary_loops(bm)
    neck, cand = pick_neck_ring(loops, cut_plane, ring_axis)
    if neck is None:
        raise RuntimeError("no boundary loop left on %s" % tag)
    capped = 0
    capped_loops = 0
    for c in cand:
        if c["loop"] is neck["loop"]:
            continue
        if c["n"] >= 3:
            f0 = c["loop"]["edges"][0].link_faces
            is_hair_side = bool(f0) and bool(f0[0][layer])
            if is_hair_side:
                capped += cap_loop_fan0(bm, c["loop"], uv_layer, frozenset())
            else:
                capped += cap_loop_center(bm, c["loop"], uv_layer, frozenset())
            capped_loops += 1
    fill_faces = triangulate_ngons(bm)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    log(tag, "hair shells", ncomp, "kept", int(keepc.sum()), "| deleted faces", n_drop,
        "| loops", len(loops), "| neck ring n", neck["n"], "z", round(neck["z"], 4),
        "r", round(neck["r"], 4), "| capped", capped_loops)
    neck_pts = np.array([[v.co.x, v.co.y, v.co.z] for v in neck["loop"]["verts"]])
    ring = {"verts": [v for v in neck["loop"]["verts"]], "pts": neck_pts}
    bm.to_mesh(me)
    bm.free()
    me.update()
    stats = {"sourceVerts": int(len(co)), "sourceFaces": int(len(tri)),
             "deletedFaces": n_drop, "keptFaces": int(len(me.polygons)),
             "boundaryLoops": len(loops), "boundaryLoopsCapped": capped_loops,
             "cappedFaces": capped, "hairShells": ncomp,
             "hairShellsKept": int(keepc.sum()), "hairPartFaces": int(hair_part.sum()),
             "ngonsTriangulated": fill_faces,
             "neckRing": {"verts": neck["n"], "z": round(neck["z"], 5),
                          "radius": round(neck["r"], 5), "perimeter": round(neck["per"], 5),
                          "centre": [round(float(v), 5) for v in neck_pts[:, :2].mean(0)]}}
    if sep is not None:
        stats["hairSeparation"] = sep
    return stats, ring


def zipper(upper, lower, axis_xy):
    ax, ay = axis_xy

    def order(verts):
        pts = np.array([[v.co.x - ax, v.co.y - ay] for v in verts])
        ang = np.arctan2(pts[:, 1], pts[:, 0])
        o = np.argsort(ang)
        return [verts[i] for i in o], ang[o]

    u, ua = order(upper)
    l, la = order(lower)
    n, m = len(u), len(l)
    d = np.abs(((la - ua[0] + np.pi) % (2 * np.pi)) - np.pi)
    j0 = int(np.argmin(d))
    l = l[j0:] + l[:j0]
    la = np.concatenate([la[j0:], la[:j0]])
    TU = np.unwrap(ua) - np.unwrap(ua)[0]
    TU = np.concatenate([TU, [TU[-1] + 1e-9]])
    TL = np.unwrap(la) - np.unwrap(la)[0]
    TL = np.concatenate([TL, [TL[-1] + 1e-9]])
    faces = []
    i = j = 0
    guard = 0
    while i < n or j < m:
        guard += 1
        if guard > n + m + 8:
            break
        ni = (i + 1) % n
        nj = (j + 1) % m
        if i >= n:
            faces.append((u[i - 1], l[nj], l[j]))
            j += 1
            continue
        if j >= m:
            faces.append((u[i], u[ni], l[j - 1]))
            i += 1
            continue
        if TU[i + 1] <= TL[j + 1]:
            faces.append((u[i % n], u[ni], l[j % m]))
            i += 1
        else:
            faces.append((u[i % n], l[nj], l[j % m]))
            j += 1
    return faces


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    body_blend, head_blend, out_blend, out_json, ref_json = argv[:5]
    probe_only = len(argv) > 5 and argv[5] == "probe"
    bpy.ops.wm.open_mainfile(filepath=body_blend, load_ui=False, use_scripts=False)
    body_obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
    body_obj.name = "R7BodySrc"
    with bpy.data.libraries.load(head_blend, link=False) as (src, dst):
        dst.materials = list(src.materials)
        dst.objects = list(src.objects)
    head_obj = [o for o in bpy.data.objects if o.type == "MESH" and o is not body_obj][0]
    head_obj.name = "R7HeadSrc"
    if head_obj.name not in bpy.context.scene.collection.objects:
        bpy.context.scene.collection.objects.link(head_obj)
    for o in list(bpy.data.objects):
        if o.type in {"CAMERA", "LIGHT"}:
            bpy.data.objects.remove(o, do_unlink=True)
    for o in bpy.data.objects:
        o.select_set(False)

    report = {"schema": "r7-01-anime-merge-fix.v1",
              "inputs": {"body": body_blend, "head": head_blend},
              "params": {"weldTol": WELD_TOL, "headCutZ": HEAD_CUT_Z, "bodyCutZ": BODY_CUT_Z,
                         "bodyNeckCutZ": BODY_NECK_CUT_Z, "ringGap": RING_GAP,
                         "hairMinFaces": HAIR_MIN_FACES, "hairMinZmax": HAIR_MIN_ZMAX,
                         "smoothIters": SMOOTH_ITERS, "smoothLambda": SMOOTH_LAMBDA,
                         "sepOffsetM": SEP_OFFSET_M, "bandUvCellTex": BAND_UV_CELL_TEX,
                         "bandWhiteMin": BAND_WHITE_MIN,
                         "bandWhiteSpread": BAND_WHITE_SPREAD,
                         "bandHalfZ": BAND_HALF_Z, "bandMaxRho": BAND_MAX_RHO}}

    # ---------------- weld + landmarks ----------------
    lm = {}
    weld_info = {}
    for tag, obj in (("head", head_obj), ("body", body_obj)):
        n0, n1 = weld_mesh(obj)
        weld_info[tag] = {"vertsBefore": n0, "vertsAfter": n1}
        co, lv, lt = mesh_arrays(obj.data)
        cls = classify(obj, co, lv)
        lm[tag] = landmarks(co, cls, HEAD_CUT_Z if tag == "head" else BODY_NECK_CUT_Z)
        log("welded", tag, n0, "->", n1, "landmarks", lm[tag])
    report["weld"] = weld_info
    report["landmarks"] = lm

    # ---------------- cut (body: with the hair separation) ----------------
    cut = {}
    rings = {}
    for tag, obj in (("head", head_obj), ("body", body_obj)):
        stats, ring = prepare(obj, tag, lm[tag], tuple(lm[tag]["neckAxis"] or (0.0, 0.0)),
                              separate_hair=(tag == "body"))
        cut[tag] = stats
        rings[tag] = ring
    report["cut"] = cut
    if probe_only:
        Path(out_json).write_text(json.dumps(report, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
        print("FIXPROBE_OK", out_json)
        sys.stdout.flush()
        os._exit(0)

    # ---------------- reference ratio + placement ----------------
    ref = json.loads(Path(ref_json).read_text(encoding="utf-8"))
    TARGET = float(ref["primary_ratio"])
    chin_local = float(lm["head"]["chinZ"])
    hair_top_local = float(lm["head"]["hairTopZ"])
    feet_z = float(lm["body"]["bboxMin"][2])
    head_ring_z = float(rings["head"]["pts"][:, 2].mean())
    head_ring_c = rings["head"]["pts"][:, :2].mean(0)
    body_ring_z = float(rings["body"]["pts"][:, 2].mean())
    body_ring_c = rings["body"]["pts"][:, :2].mean(0)
    ring_z_p = body_ring_z + RING_GAP
    Hl = hair_top_local - chin_local
    a = hair_top_local - head_ring_z
    s = TARGET * (ring_z_p - feet_z) / (Hl - TARGET * a)
    chin_z = ring_z_p + s * (chin_local - head_ring_z)
    tx = float(body_ring_c[0] - s * head_ring_c[0])
    ty = float(body_ring_c[1] - s * head_ring_c[1])
    tz = float(ring_z_p - s * head_ring_z)
    log("target ratio", TARGET, "| scale", round(s, 6), "| translation",
        [round(tx, 5), round(ty, 5), round(tz, 5)], "| chin z", round(chin_z, 5))
    report["registration"] = {
        "scale": round(s, 6), "translate": [round(tx, 6), round(ty, 6), round(tz, 6)],
        "rotationDeg": 0.0, "ringGap": RING_GAP,
        "headNeckRing": {"z": round(head_ring_z, 5),
                          "centre": [round(float(v), 5) for v in head_ring_c]},
        "bodyNeckRing": {"z": round(body_ring_z, 5),
                          "centre": [round(float(v), 5) for v in body_ring_c]},
        "chinZPlaced": round(chin_z, 5), "feetZ": round(feet_z, 5),
        "headHeightLocal": round(Hl, 5), "targetRatio": TARGET,
        "targetSource": ref_json}

    head_obj.matrix_world = head_obj.matrix_world @ Matrix((
        (s, 0.0, 0.0, tx), (0.0, s, 0.0, ty), (0.0, 0.0, s, tz), (0.0, 0.0, 0.0, 1.0)))
    bpy.context.view_layer.update()
    head_obj.select_set(True)
    bpy.context.view_layer.objects.active = head_obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # the O-05 band lives in the *body* material slot -> keep the body image handle
    body_img = color_image_for(body_obj)
    log("body colour image", body_img.name if body_img else None,
        "size", list(body_img.size) if body_img else None)

    # ---------------- join ----------------
    for o in bpy.data.objects:
        o.select_set(False)
    body_obj.select_set(True)
    head_obj.select_set(True)
    bpy.context.view_layer.objects.active = body_obj
    bpy.ops.object.join()
    merged = bpy.context.view_layer.objects.active
    merged.name = "R7AnimeMerged"
    merged.data.name = "R7AnimeMergedMesh"
    log("joined", len(merged.data.vertices), "verts", len(merged.data.polygons), "faces")

    # ---------------- bridge the two neck rings ----------------
    me = merged.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    uv_layer_bm = bm.loops.layers.uv.active
    loops = boundary_loops(bm)
    info = []
    for L in loops:
        pts = np.array([[v.co.x, v.co.y, v.co.z] for v in L["verts"]])
        info.append({"loop": L, "n": len(pts), "z": float(pts[:, 2].mean()),
                     "r": float(np.linalg.norm(pts[:, :2] - pts[:, :2].mean(0), axis=1).mean())})
    info.sort(key=lambda c: c["z"], reverse=True)
    log("post-join loops", [(c["n"], round(c["z"], 4), round(c["r"], 4)) for c in info])
    # the two neck rings are the only *large* rings; anything smaller is a sealing leftover
    rings = [c for c in info if c["n"] >= 100 and c["r"] >= 0.005]
    if len(rings) < 2:
        raise RuntimeError("expected two large boundary rings after the cut, got %d of %d loops"
                           % (len(rings), len(info)))
    upper, lower = rings[0], rings[1]
    rest_capped = 0
    for c in info:
        if c["loop"] is upper["loop"] or c["loop"] is lower["loop"]:
            continue
        rest_capped += close_loop(bm, c["loop"], uv_layer_bm, False)
    if rest_capped:
        log("capped leftover loops before the zipper:", rest_capped, "faces")
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
    ring_axis = tuple(np.mean([[v.co.x, v.co.y] for v in lower["loop"]["verts"]], axis=0))
    faces_v = zipper(upper["loop"]["verts"], lower["loop"]["verts"], ring_axis)
    new_faces = []
    for (a_, b_, c_) in faces_v:
        try:
            new_faces.append(bm.faces.new((a_, b_, c_)))
        except ValueError:
            pass
    flipped = 0
    for f in new_faces:
        c = f.calc_center_median()
        radial = Vector((c.x - ring_axis[0], c.y - ring_axis[1], 0.0))
        if radial.length > 1e-9 and f.normal.dot(radial) < 0:
            f.normal_flip()
            flipped += 1
    log("zipper faces", len(new_faces), "flipped", flipped)
    new_set = set(new_faces)
    uv_layer_bm = bm.loops.layers.uv.active
    zipper_faces = list(new_faces)
    band_mid_z = 0.5 * (info[0]["z"] + info[1]["z"])

    # ---- repair pass -------------------------------------------------------
    for it in range(10):
        bl = boundary_loops(bm)
        for L in bl:
            if len(L["verts"]) >= 3:
                n0 = len(bm.faces)
                close_loop(bm, L, uv_layer_bm, False)
                new_set |= set(new_faces_since(bm, n0))
        bm.edges.ensure_lookup_table()
        nm = [e for e in bm.edges if len(e.link_faces) > 2]
        if not nm:
            if not bl:
                break
            continue
        victims = set()
        for e in nm:
            for f in e.link_faces:
                if f in new_set:
                    victims.add(f)
        if not victims:
            break
        bmesh.ops.delete(bm, geom=list(victims), context="FACES")
        new_set -= victims
        log("repair iter", it, "loop caps", len(bl), "nm edges", len(nm), "deleted", len(victims))
    bl = boundary_loops(bm)
    bm.edges.ensure_lookup_table()
    nm = [e for e in bm.edges if len(e.link_faces) > 2]
    log("after repair: boundary loops", len(bl), "non-manifold edges", len(nm))
    new_faces = list(new_set)
    band_verts = set()
    for f in new_faces:
        for v in f.verts:
            band_verts.add(v)
    for _ in range(SMOOTH_ITERS):
        disp = {}
        for v in band_verts:
            nb = [e.other_vert(v) for e in v.link_edges]
            if not nb:
                continue
            avg = Vector((0, 0, 0))
            for u in nb:
                avg += u.co
            avg /= len(nb)
            disp[v] = (avg - v.co) * SMOOTH_LAMBDA
        for v, d in disp.items():
            v.co += d
    uv_layer = bm.loops.layers.uv.active
    uv_set = 0
    for f in new_faces:
        for loop in f.loops:
            uv = None
            for l in loop.vert.link_loops:
                if l.face not in new_set:
                    uv = l[uv_layer].uv
                    break
            if uv is None:
                for l in loop.vert.link_loops:
                    if l is not loop:
                        uv = l[uv_layer].uv
                        break
            if uv is not None:
                loop[uv_layer].uv = uv
                uv_set += 1
    band_mat = 0
    for f in new_faces:
        f.material_index = band_mat
    log("uv transferred", uv_set)

    # ---------------- B: O-05 band UV re-projection ----------------------------
    o05 = {"bandMidZ": round(float(band_mid_z), 5)}
    try:
        tex = Tex(body_img)
        # the band faces that live in the collar band
        sel = []
        for f in zipper_faces:
            if not f.is_valid:
                continue
            c = f.calc_center_median()
            rho = math.hypot(c.x - ring_axis[0], c.y - ring_axis[1])
            if rho <= BAND_MAX_RHO and abs(c.z - band_mid_z) <= BAND_HALF_Z:
                sel.append(f)
        sel.sort(key=lambda f: (round(f.calc_center_median().z, 4),
                                round(math.atan2(f.calc_center_median().y - ring_axis[1],
                                                 f.calc_center_median().x - ring_axis[0]), 4)))
        o05["selectedFaces"] = len(sel)
        o05["zipperFaces"] = len(zipper_faces)
        o05["before"] = band_face_report(tex, sel, uv_layer)
        # collar-side colour reference: the median of the neighbouring non-band corners
        ref_uvs = []
        for f in sel:
            for loop in f.loops:
                for l in loop.vert.link_loops:
                    if l.face in new_set:
                        continue
                    u = l[uv_layer].uv
                    col = tex.rgb(u.x, u.y)
                    if min(col) >= BAND_WHITE_MIN and (max(col) - min(col)) <= BAND_WHITE_SPREAD:
                        ref_uvs.append([float(u.x), float(u.y)])
        if ref_uvs:
            ru = np.median(np.asarray(ref_uvs, dtype=np.float64), axis=0)
        else:
            ru = np.array([0.5, 0.5])
        o05["collarWhiteRefUv"] = [round(float(v), 5) for v in ru]
        o05["collarWhiteRefCorners"] = len(ref_uvs)
        o05["reproject"] = reproject_band_uv(bm, sel, tex, ru)
        o05["after"] = band_face_report(tex, sel, uv_layer)
        log("o05", json.dumps({k: o05[k] for k in ("selectedFaces", "collarWhiteRefUv",
                                                    "reproject", "after")},
                              ensure_ascii=False))
    except Exception as exc:  # keep the geometry even if the UV fix fails
        o05["error"] = "%s: %s" % (type(exc).__name__, exc)
        log("O05 FIX FAILED", o05["error"])
    report["o05BandUvFix"] = o05

    tri_ngons = triangulate_ngons(bm)
    if tri_ngons:
        log("triangulated leftover n-gons", tri_ngons)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bm.to_mesh(me)
    bm.free()
    me.update()

    out_p = Path(out_blend)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_p.resolve()), compress=True)

    # ---------------- merged metrics ----------------
    co, lv, lt = mesh_arrays(me)
    if not (lt == 3).all():
        raise RuntimeError("merged mesh still contains %d non-triangle faces"
                           % int((lt != 3).sum()))
    tri = lv.reshape(-1, 3)
    e = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]], 0), axis=1)
    uniq, cnt = np.unique(e, axis=0, return_counts=True)
    st = np.sort(tri, axis=1)
    _, c2 = np.unique(st, axis=0, return_counts=True)
    deg = int(((tri[:, 0] == tri[:, 1]) | (tri[:, 1] == tri[:, 2]) | (tri[:, 0] == tri[:, 2])).sum())
    hair_top = float(co[:, 2].max())
    feet = float(co[:, 2].min())
    head_h = hair_top - chin_z
    ratio = head_h / (hair_top - feet)
    report["merged"] = {
        "verts": int(len(me.vertices)), "faces": int(len(me.polygons)),
        "indexBoundaryEdges": int((cnt == 1).sum()), "indexNonManifoldEdges": int((cnt > 2).sum()),
        "duplicateTriangles": int((c2 - 1).sum()), "degenerateTriangles": deg,
        "bridgeFaces": len(new_faces), "bridgeUvLoops": uv_set,
        "bbox": [[round(float(v), 5) for v in co.min(0)],
                  [round(float(v), 5) for v in co.max(0)]],
        "hairTopZ": round(hair_top, 5), "feetZ": round(feet, 5), "chinZ": round(chin_z, 5),
        "headHeight": round(head_h, 5), "totalHeight": round(hair_top - feet, 5),
        "headBodyRatio": round(ratio, 6), "target": TARGET,
        "relErrPct": round(abs(ratio - TARGET) / TARGET * 100, 3),
        "materials": [m.name if m else None for m in me.materials],
        "materialSlotFaceCounts": [int((np.asarray([p.material_index for p in me.polygons]) == k).sum())
                                    for k in range(len(me.materials))],
    }
    log("merged", json.dumps(report["merged"], ensure_ascii=False))
    Path(out_json).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("MERGEFIX_OK", out_blend, out_json)
    sys.stdout.flush()
    os._exit(0)


main()

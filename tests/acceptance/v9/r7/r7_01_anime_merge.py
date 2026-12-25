"""R7-01 anime head<->body merge: build the merged working copy.

Working-copy only; tests/acceptance/evidence/v9/tripo-input is read-only.

Stages
 1. open the body .blend and append the head object + material from the head .blend
 2. weld each imported mesh (bmesh remove_doubles at WELD_TOL) so the glTF UV-split
    vertices become one surface again; this is what makes the neck-ring cut produce a
    single closed ring instead of hundreds of seam fragments.
 3. colour-classify every vertex by sampling that asset's own packed 4K Color texture at
    the vertex UV (skin / hair / cloth), group all-hair triangles into shells.
 4. cut:
      head asset (a full-body render) -> keep the head + hair + neck stub:
          keep a face if z_min >= HEAD_CUT_Z or it belongs to a kept hair shell
      body asset -> drop its own head and its duplicate hair shell:
          drop a face if (skin majority and z_min > BODY_NECK_CUT_Z)
                     or  z_min > BODY_CUT_Z
                     or  it belongs to a kept hair shell
    Every boundary loop except the neck ring is capped with a small fan (they sit inside
    the hair volume); the two neck rings remain the only open rings.
 5. place the head: uniform scale about the neck ring + translation so its neck ring sits
    RING_GAP above the body neck ring with coincident (x, y) centre. The scale is solved so
    that the merged head-body ratio equals the ratio measured on the 2D anime reference
    crops (ref-ratio.json primary view = front).
 6. join, rebuild the neck ring band with a deterministic angular zipper
    (local neck-ring rebuild + bridge), Laplacian-smooth the band, transfer UVs on the new
    triangles from the adjacent source faces.
 7. save the merged .blend and the stage report JSON.

Usage
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_merge.py -- \
      <body.blend> <head.blend> <out.blend> <out.json> <ref-ratio.json>
"""
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

# ---- pre-registered parameters ------------------------------------------------
WELD_TOL = 1e-6
HEAD_CUT_Z = 0.2505          # head asset local z: below the chin (0.264), above the shoulders
BODY_CUT_Z = 0.3355          # body asset local z: above the collar rim, removes the whole head
BODY_NECK_CUT_Z = 0.3285     # body neck-skin cut, inside the collar -> seam hidden in the collar
RING_GAP = 0.006             # head neck ring sits this far above the body neck ring
HAIR_MIN_FACES = 500         # a hair shell must have at least this many triangles
HAIR_MIN_ZMAX = 0.30         # ... and must reach above this z to be head hair
NECK_CYL_R = 0.045           # neck cylinder radius for the "true neck skin" rule (O-01)
SMOOTH_ITERS = 8
SMOOTH_LAMBDA = 0.55


def log(*a):
    print("[merge]", *a)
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
    """Deterministic landmarks in asset-local coordinates (front = +x).

    Anchored on the pre-registered neck cut plane so no global arg-min heuristic is used:
      mid-sagittal y : median y of skin vertices with z in [0.33, 0.42]
      x_max(z)       : max x of skin vertices with |y - mid| < 12 mm, 2 mm slices
      chin           : lowest slice above cut_plane where x_max rises more than 15 mm over
                       the value at the cut plane (the jaw comes forward)
      hair top       : max z over all vertices
      neck axis      : median (x, y) of skin vertices in the 25 mm band above the cut plane
    """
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
    """Label all-hair triangles by connected component (shared edge)."""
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
    """Keep shells with enough faces that reach into the head region."""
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


def vert_uv(v, uv_layer):
    for l in v.link_loops:
        return l[uv_layer].uv
    return Vector((0.0, 0.0))


def cap_loop(bm, loop, uv_layer=None):
    """Close one boundary loop with a triangle fan.

    UVs are taken from the adjacent kept faces (and averaged at the fan centre) so a cap
    is never textured with the default (0, 0) texel - that default texel is the dark
    red-brown that made the O-01 chest fans look like torn cloth.
    """
    verts = loop["verts"]
    if len(verts) < 3:
        return 0
    c = Vector((0, 0, 0))
    for v in verts:
        c += v.co
    c /= len(verts)
    uvs = [vert_uv(v, uv_layer) for v in verts] if uv_layer is not None else None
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


# ------------------------------------------------------------------- stages ---
def prepare(obj, tag, lm, ring_axis):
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
        # O-01 fix: the body's hair is *welded into* the dress surface, so deleting the
        # hair shells tears 17 holes straight through the chest/back.  The body's hair is
        # therefore KEPT; only its head (everything above the collar rim) and the true
        # neck-skin ring (skin faces inside the neck cylinder above the collar) are removed.
        near_neck = np.hypot(co[:, 0] - ring_axis[0], co[:, 1] - ring_axis[1]) < NECK_CYL_R
        neck_face = near_neck[tri].all(axis=1)
        keep = ~((zmin_f > BODY_CUT_Z) | (skin_maj & neck_face & (zmin_f > BODY_NECK_CUT_Z)))
    n_drop = int((~keep).sum())

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in np.nonzero(~keep)[0]], context="FACES")
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    loops = boundary_loops(bm)
    cut_plane = HEAD_CUT_Z if tag == "head" else BODY_NECK_CUT_Z
    cand = []
    for L in loops:
        pts = np.array([[v.co.x, v.co.y, v.co.z] for v in L["verts"]])
        cxy = pts[:, :2].mean(0)
        per = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
        dxy = math.hypot(cxy[0] - ring_axis[0], cxy[1] - ring_axis[1])
        cand.append({"loop": L, "n": len(pts), "z": float(pts[:, 2].mean()),
                     "r": float(np.linalg.norm(pts[:, :2] - cxy, axis=1).mean()),
                     "per": per, "dxy": dxy,
                     "score": abs(float(pts[:, 2].mean()) - cut_plane) + 6.0 * dxy
                              + 10.0 * max(0.0, float(np.linalg.norm(pts[:, :2] - cxy, axis=1).mean()) - 0.05)})
    cand.sort(key=lambda c: c["score"])
    neck = cand[0]
    capped = 0
    capped_loops = 0
    uv_layer = bm.loops.layers.uv.active
    for c in cand[1:]:
        if c["n"] >= 3:
            capped += cap_loop(bm, c["loop"], uv_layer)
            capped_loops += 1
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
             "hairShellsKept": int(keepc.sum()),
             "neckRing": {"verts": neck["n"], "z": round(neck["z"], 5),
                           "radius": round(neck["r"], 5), "perimeter": round(neck["per"], 5),
                           "centre": [round(float(v), 5) for v in neck_pts[:, :2].mean(0)]}}
    return stats, ring


def zipper(upper, lower, axis_xy):
    """Deterministic zipper between two closed rings of existing vertices.

    Both rings are ordered by angle around the neck axis, then merged by cumulative angle
    parameter. Exactly one full lap is walked, so every boundary edge of both rings is
    consumed exactly once and the resulting band is watertight.
    """
    ax, ay = axis_xy

    def order(verts):
        pts = np.array([[v.co.x - ax, v.co.y - ay] for v in verts])
        ang = np.arctan2(pts[:, 1], pts[:, 0])
        o = np.argsort(ang)
        return [verts[i] for i in o], ang[o]

    u, ua = order(upper)
    l, la = order(lower)
    n, m = len(u), len(l)
    # rotate the lower ring so its first vertex is angularly closest to the upper first
    d = np.abs(((la - ua[0] + np.pi) % (2 * np.pi)) - np.pi)
    j0 = int(np.argmin(d))
    l = l[j0:] + l[:j0]
    la = np.concatenate([la[j0:], la[:j0]])
    # cumulative unwrapped angle, normalised to one lap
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

    report = {"schema": "r7-01-anime-merge.v1",
              "inputs": {"body": body_blend, "head": head_blend},
              "params": {"weldTol": WELD_TOL, "headCutZ": HEAD_CUT_Z, "bodyCutZ": BODY_CUT_Z,
                          "bodyNeckCutZ": BODY_NECK_CUT_Z, "ringGap": RING_GAP,
                          "hairMinFaces": HAIR_MIN_FACES, "hairMinZmax": HAIR_MIN_ZMAX,
                          "smoothIters": SMOOTH_ITERS, "smoothLambda": SMOOTH_LAMBDA}}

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

    # ---------------- cut ----------------
    cut = {}
    rings = {}
    for tag, obj in (("head", head_obj), ("body", body_obj)):
        stats, ring = prepare(obj, tag, lm[tag], tuple(lm[tag]["neckAxis"] or (0.0, 0.0)))
        cut[tag] = stats
        rings[tag] = ring
    report["cut"] = cut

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

    # ---------------- bridge the two neck rings (deterministic zipper) ----------
    me = merged.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    loops = boundary_loops(bm)
    info = []
    for L in loops:
        pts = np.array([[v.co.x, v.co.y, v.co.z] for v in L["verts"]])
        info.append({"loop": L, "n": len(pts), "z": float(pts[:, 2].mean()),
                     "r": float(np.linalg.norm(pts[:, :2] - pts[:, :2].mean(0), axis=1).mean())})
    info.sort(key=lambda c: c["z"], reverse=True)
    log("post-join loops", [(c["n"], round(c["z"], 4), round(c["r"], 4)) for c in info])
    if len(info) < 2:
        raise RuntimeError("expected two boundary rings after the cut, got %d" % len(info))
    upper, lower = info[0], info[1]
    axis = (float((upper["loop"]["verts"][0].co.x + lower["loop"]["verts"][0].co.x) / 2), 0.0)
    ring_axis = tuple(np.mean([[v.co.x, v.co.y] for v in lower["loop"]["verts"]], axis=0))
    faces_v = zipper(upper["loop"]["verts"], lower["loop"]["verts"], ring_axis)
    new_faces = []
    for (a, b, c) in faces_v:
        try:
            new_faces.append(bm.faces.new((a, b, c)))
        except ValueError:
            pass
    # orient the band outward (normal roughly radial from the neck axis)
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

    # ---- repair pass: cap leftover boundary loops, drop created faces that sit on a
    # non-manifold edge, repeat until the surface is closed again --------------------
    for it in range(10):
        bl = boundary_loops(bm)
        for L in bl:
            if len(L["verts"]) >= 3:
                before = set(bm.faces)
                cap_loop(bm, L, uv_layer_bm)
                new_set |= (set(bm.faces) - before)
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
    # material of the band = the body's material (the seam lives in the collar region)
    band_mat = 0
    for f in new_faces:
        f.material_index = band_mat
    log("uv transferred", uv_set)
    bm.to_mesh(me)
    bm.free()
    me.update()

    out_p = Path(out_blend)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_p.resolve()), compress=True)

    # ---------------- merged metrics ----------------
    co, lv, lt = mesh_arrays(me)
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
    }
    log("merged", json.dumps(report["merged"], ensure_ascii=False))
    Path(out_json).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("MERGE_OK", out_blend, out_json)
    sys.stdout.flush()


main()

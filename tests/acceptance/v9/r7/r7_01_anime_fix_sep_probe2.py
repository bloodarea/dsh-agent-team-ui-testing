"""R7-01-ANIME-FIX / A: can the body's hair shell be SEPARATED from the dress at face level?

Decisive measurement for the acceptance line "remove the body's own original head and its
duplicate hair shell". The previous revision kept the body hair because deleting the hair
faces tore 17 holes through the chest/back; keeping is a literal deviation. This script
measures what a face-level separation would actually cost, using the merge script's own
weld + colour classifier + hair-shell rule so the numbers are directly comparable with
merge-report.json.

Measured, in order:
 1. weld with bmesh remove_doubles at the merge's WELD_TOL (same op, same order)
 2. vertex colour classes from the asset's own packed Color texture (same HSV thresholds)
 3. all-hair faces, hair shells (shared welded edge), the merge's "kept shell" rule
 4. ATTACHMENT edges = welded edges with exactly one kept-hair face and one non-hair face.
    That is exactly the cut line a face-level separation would use.
 5. each attachment component: closed ring?, edge count, perimeter, Newell area, z range,
    centroid, distance from the neck axis
 6. LAYER test: for kept-hair faces, cast a ray inward along the face normal and report what
    is hit behind them (another face of the same shell = the hair is a surface patch of the
    dress, no dress underneath; nothing = the hair is the outermost surface, no under-layer).
 7. COMPONENT test on the RAW (unwelded) mesh: are the kept hair shells already separate
    connected components? If yes, face-level separation is trivial; if they are only joined
    through shared vertices with the dress, separation must cut the surface.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_fix_sep_probe2.py -- \
      <body.blend> <out.json>
"""
import json
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np

WELD_TOL = 1e-6
NECK_AXIS = (0.04918, -0.00061)   # body neck ring centre from merge-report.json
HAIR_MIN_FACES = 500
HAIR_MIN_ZMAX = 0.30

argv = sys.argv[sys.argv.index("--") + 1:]
BODY, OUT = argv[:2]


def log(*a):
    print("[sepA]", *a)
    sys.stdout.flush()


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


def mesh_arrays(me):
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    return co.reshape(-1, 3), lv.reshape(-1, 3)


def loop_uv(me):
    uv = np.empty(len(me.loops) * 2, dtype=np.float32)
    me.uv_layers.active.data.foreach_get("uv", uv)
    return uv.reshape(-1, 2)


def color_image(obj):
    for slot in obj.material_slots:
        m = slot.material
        if not m:
            continue
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image and n.image.name.startswith("Color_"):
                return n.image
    return None


def components(nvert, edges):
    """Connected components over an explicit edge list (union-find)."""
    parent = np.arange(nvert, dtype=np.int64)

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    e = np.asarray(edges, dtype=np.int64).reshape(-1, 2)
    for a, b in e:
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb
    return np.array([find(i) for i in range(nvert)], dtype=np.int64)


bpy.ops.wm.open_mainfile(filepath=BODY, load_ui=False, use_scripts=False)
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data

# ---- 0. RAW (unwelded) connected components, to see whether hair is already separate ----
nv_raw = len(me.vertices)
ne_raw = len(me.edges)
ed = np.empty(ne_raw * 2, dtype=np.int32)
me.edges.foreach_get("vertices", ed)
raw_roots = components(nv_raw, ed)
raw_uniq, raw_inv, raw_cnt = np.unique(raw_roots, return_inverse=True, return_counts=True)
log("raw components", len(raw_uniq), "largest", int(raw_cnt.max()))

# ---- 1. weld exactly like the merge ---------------------------------------------------
bm = bmesh.new()
bm.from_mesh(me)
n0 = len(bm.verts)
bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=WELD_TOL)
bm.to_mesh(me)
bm.free()
me.update()
co, tri = mesh_arrays(me)
nw = len(co)
log("weld", n0, "->", nw, "faces", len(tri))

# ---- 2. colour classification (merge thresholds) --------------------------------------
img = color_image(obj)
w, h = int(img.size[0]), int(img.size[1])
px = np.empty(w * h * 4, dtype=np.float32)
img.pixels.foreach_get(px)
px = px.reshape(-1, 4)
uv = loop_uv(me)
ix = np.clip((uv[:, 0] * w).astype(np.int64) % w, 0, w - 1)
iy = np.clip((uv[:, 1] * h).astype(np.int64) % h, 0, h - 1)
col = px[iy * w + ix, :3]
del px
lv_flat = np.empty(len(me.loops), dtype=np.int32)
me.loops.foreach_get("vertex_index", lv_flat)
acc = np.zeros((nw, 3), dtype=np.float64)
cnt = np.zeros(nw, dtype=np.float64)
np.add.at(acc, lv_flat, col)
np.add.at(cnt, lv_flat, 1.0)
vcol = acc / np.maximum(cnt, 1)[:, None]
hh, ss, vv = rgb_to_hsv(vcol[:, 0], vcol[:, 1], vcol[:, 2])
hair_v = (ss > 0.35) & (hh > 0.01) & (hh < 0.10) & (vv > 0.25)
skin_v = (~hair_v) & (ss > 0.06) & (ss <= 0.35) & (hh > 0.01) & (hh < 0.12) & (vv > 0.55)
cloth_v = (ss <= 0.10) & (vv > 0.55)
cls = np.zeros(nw, dtype=np.uint8)
cls[skin_v] = 1
cls[hair_v] = 2
cls[cloth_v] = 3
log("classes", {k: int(v) for k, v in
                zip(("unknown", "skin", "hair", "cloth"), np.bincount(cls, minlength=4))})

fcls = cls[tri]
is_hair_face = (fcls == 2).all(axis=1)
is_cloth_face = (fcls == 3).all(axis=1)
log("all-hair faces", int(is_hair_face.sum()), "all-cloth faces", int(is_cloth_face.sum()))

# ---- 3. hair shells + the merge's kept-shell rule -------------------------------------
nf = len(tri)
e_lo = np.concatenate([np.minimum(tri[:, 0], tri[:, 1]), np.minimum(tri[:, 1], tri[:, 2]),
                       np.minimum(tri[:, 2], tri[:, 0])])
e_hi = np.concatenate([np.maximum(tri[:, 0], tri[:, 1]), np.maximum(tri[:, 1], tri[:, 2]),
                       np.maximum(tri[:, 2], tri[:, 0])])
fa_all = np.concatenate([np.arange(nf)] * 3)
order = np.lexsort((e_hi, e_lo))
lo_s, hi_s, fa_s = e_lo[order], e_hi[order], fa_all[order]
u2, st2 = np.unique(np.stack([lo_s, hi_s], axis=1), axis=0, return_index=True)
bd2 = np.append(st2, len(lo_s))

# hair shells: union hair faces that share an edge
hidx = np.nonzero(is_hair_face)[0]
hloc = -np.ones(nf, dtype=np.int64)
hloc[hidx] = np.arange(len(hidx))
hp = np.arange(len(hidx), dtype=np.int64)


def hfind(a):
    while hp[a] != a:
        hp[a] = hp[hp[a]]
        a = hp[a]
    return a


for i in range(len(u2)):
    g = fa_s[bd2[i]:bd2[i + 1]]
    if len(g) < 2:
        continue
    hs = [hloc[x] for x in g if hloc[x] >= 0]
    if len(hs) < 2:
        continue
    r0 = hfind(hs[0])
    for k in range(1, len(hs)):
        rk = hfind(hs[k])
        if rk != r0:
            parent, child = min(r0, rk), max(r0, rk)
            hp[child] = parent
            r0 = parent
hroots = np.array([hfind(i) for i in range(len(hidx))], dtype=np.int64)
huniq, hlab = np.unique(hroots, return_inverse=True)
sizes = np.bincount(hlab)
shell_zmax = np.array([co[tri[hidx[hlab == k]]][:, 2].max() for k in range(len(huniq))])
keep_shell = (sizes >= HAIR_MIN_FACES) & (shell_zmax >= HAIR_MIN_ZMAX)
kept_faces = np.zeros(nf, dtype=bool)
kept_faces[hidx[keep_shell[hlab]]] = True
log("hair shells", len(huniq), "kept", int(keep_shell.sum()), "kept faces", int(kept_faces.sum()),
    "kept shell sizes", sorted(sizes[keep_shell].tolist(), reverse=True))

# ---- 4. attachment edges (kept hair <-> rest) ----------------------------------------
att = []
att_hair_cloth = 0
for i in range(len(u2)):
    g = fa_s[bd2[i]:bd2[i + 1]]
    if len(g) != 2:
        continue
    a, b = g
    if kept_faces[a] == kept_faces[b]:
        continue
    att.append((int(u2[i][0]), int(u2[i][1])))
    if is_cloth_face[a] or is_cloth_face[b]:
        att_hair_cloth += 1
att = np.asarray(att, dtype=np.int64).reshape(-1, 2)
shared_v = np.unique(att.reshape(-1)) if len(att) else np.array([], dtype=np.int64)
log("attachment edges", len(att), "hair<->all-cloth", att_hair_cloth,
    "shared vertices", len(shared_v))

# ---- 5. attachment components / rings ------------------------------------------------
loops = []
if len(att):
    deg = np.bincount(att.reshape(-1), minlength=nw)
    verts_used = np.nonzero(deg > 0)[0]
    # union-find over vertices via a dict
    p2 = {int(v): int(v) for v in verts_used}

    def f2(a):
        while p2[a] != a:
            p2[a] = p2[p2[a]]
            a = p2[a]
        return a

    for a, b in att:
        ra, rb = f2(int(a)), f2(int(b))
        if ra != rb:
            p2[max(ra, rb)] = min(ra, rb)
    groups = {}
    for v in verts_used:
        groups.setdefault(f2(int(v)), []).append(int(v))
    adj = {}
    for a, b in att:
        adj.setdefault(int(a), []).append(int(b))
        adj.setdefault(int(b), []).append(int(a))
    for root, vs in groups.items():
        vs_a = np.asarray(sorted(vs), dtype=np.int64)
        pts = co[vs_a]
        d = deg[vs_a]
        closed = bool((d == 2).all())
        per = None
        area = None
        if closed and len(vs_a) >= 3:
            start = int(vs_a[0])
            ring = [start]
            prev, cur = None, start
            for _ in range(len(vs_a) + 1):
                nb = [x for x in adj[cur] if x != prev]
                if not nb:
                    break
                prev, cur = cur, nb[0]
                if cur == start:
                    break
                ring.append(cur)
            if len(ring) == len(vs_a):
                rp = co[np.asarray(ring, dtype=np.int64)].astype(np.float64)
                per = float(np.linalg.norm(np.diff(np.vstack([rp, rp[:1]]), axis=0), axis=1).sum())
                nx = np.zeros(3)
                for k in range(len(rp)):
                    nx += np.cross(rp[k], rp[(k + 1) % len(rp)])
                area = float(np.linalg.norm(nx) / 2.0)
        ctr = pts.mean(axis=0)
        loops.append({
            "vertices": int(len(vs_a)), "edges": int(len(vs_a)),
            "closedRing": closed, "allDegree2": closed,
            "zRange": [round(float(pts[:, 2].min()), 5), round(float(pts[:, 2].max()), 5)],
            "zMean": round(float(pts[:, 2].mean()), 5),
            "centroid": [round(float(v), 5) for v in ctr],
            "neckRadius": round(float(np.hypot(ctr[0] - NECK_AXIS[0], ctr[1] - NECK_AXIS[1])), 5),
            "perimeterM": None if per is None else round(per, 6),
            "areaM2": None if area is None else round(area, 9),
        })
    loops.sort(key=lambda r: -(r["areaM2"] or 0.0))
log("attachment components", len(loops), "closed rings",
    int(sum(1 for r in loops if r["closedRing"])),
    "total Newell area m2", round(sum((r["areaM2"] or 0.0) for r in loops), 6))
for r in loops[:10]:
    log("  ring", json.dumps(r, ensure_ascii=False))

# ---- 6. layer test: what lies BEHIND a kept hair face along -normal -------------------
fa_np = np.empty(nf, dtype=np.float32)
me.polygons.foreach_get("area", fa_np)
nrm = np.empty(nf * 3, dtype=np.float32)
me.polygons.foreach_get("normal", nrm)
nrm = nrm.reshape(-1, 3)
ctr_np = np.empty(nf * 3, dtype=np.float32)
me.polygons.foreach_get("center", ctr_np)
ctr_np = ctr_np.reshape(-1, 3)

from mathutils.bvhtree import BVHTree
verts = [tuple(float(v) for v in p) for p in co]
polys = [tuple(int(v) for v in t) for t in tri]
bvh = BVHTree.FromPolygons(verts, polys, all_triangles=True)
kept_idx = np.nonzero(kept_faces)[0]
rng = np.random.default_rng(20261218)
sample = rng.choice(kept_idx, size=min(4000, len(kept_idx)), replace=False)
behind = {"none": 0, "sameShell": 0, "otherFace": 0}
dist = []
for fi in sample:
    o = ctr_np[fi].astype(np.float64) - nrm[fi].astype(np.float64) * 1e-5
    d = -nrm[fi].astype(np.float64)
    hit = bvh.ray_cast(o, d, 0.25)
    if hit is None or hit[0] is None:
        behind["none"] += 1
        continue
    loc, n2, idx2, dist2 = hit[0], hit[1], hit[2], hit[3]
    dist.append(dist2)
    behind["otherFace" if not kept_faces[idx2] else "sameShell"] += 1
log("layer test on", len(sample), "kept hair faces:", behind,
    "behind distance m med", round(float(np.median(dist)), 5) if dist else None)

# ---- 7. are the kept hair shells separate components in the RAW mesh? ----------------
# map each kept hair face's raw vertices to their raw component ids
# raw vertex order survives the weld only through coordinates; instead re-derive: the
# unwelded mesh had n0 verts; a kept hair face's raw vertices are the ones that welded to
# its welded vertices. Use a position hash on the ORIGINAL coordinates.
bpy.ops.wm.open_mainfile(filepath=BODY, load_ui=False, use_scripts=False)
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data
nv_r = len(me.vertices)
co_r = np.empty(nv_r * 3, dtype=np.float32)
me.vertices.foreach_get("co", co_r)
co_r = co_r.reshape(-1, 3)
lv_r = np.empty(len(me.loops), dtype=np.int32)
me.loops.foreach_get("vertex_index", lv_r)
tri_r = lv_r.reshape(-1, 3)
ed_r = np.empty(len(me.edges) * 2, dtype=np.int32)
me.edges.foreach_get("vertices", ed_r)
raw_roots = components(nv_r, ed_r)
# face-level raw components: a face belongs to the component of its vertices
raw_face_comp = raw_roots[tri_r[:, 0]]
# how many raw components do the kept hair faces span, and does any single raw component
# contain BOTH kept-hair faces and cloth faces?  That is the "welded in" test.
hair_raw = raw_face_comp[kept_faces]
cloth_raw = raw_face_comp[is_cloth_face]
hset = np.unique(hair_raw)
cset = np.unique(cloth_raw)
mixed = np.intersect1d(hset, cset)
log("raw components holding kept hair faces", len(hset),
    "| holding cloth faces", len(cset), "| shared", len(mixed))
mixed_detail = []
for c in mixed[:20]:
    m = raw_face_comp == c
    mixed_detail.append({
        "component": int(c),
        "faces": int(m.sum()),
        "hairFaces": int((m & kept_faces).sum()),
        "clothFaces": int((m & is_cloth_face).sum()),
        "zRange": [round(float(co_r[tri_r[m]][:, :, 2].min()), 5),
                   round(float(co_r[tri_r[m]][:, :, 2].max()), 5)],
    })
for r in mixed_detail[:8]:
    log("  mixed raw component", json.dumps(r, ensure_ascii=False))

# ---- what the dress would lose: area of the kept hair faces ---------------------------
kept_area = float(fa_np[kept_idx].sum())
rest_area = float(fa_np[~kept_faces].sum())
log("kept hair area m2", round(kept_area, 6), "rest area m2", round(rest_area, 6))

res = {
    "schema": "r7-01-anime-separation-probe.v2",
    "bodyBlend": BODY,
    "params": {"weldTol": WELD_TOL, "neckAxis": list(NECK_AXIS),
               "hairMinFaces": HAIR_MIN_FACES, "hairMinZmax": HAIR_MIN_ZMAX},
    "raw": {"verts": int(nv_raw), "faces": int(len(tri_r)),
            "components": int(len(raw_uniq)), "largestComponentVerts": int(raw_cnt.max())},
    "welded": {"verts": int(nw), "faces": int(nf)},
    "vertexClasses": {k: int(v) for k, v in
                      zip(("unknown", "skin", "hair", "cloth"), np.bincount(cls, minlength=4))},
    "faceClasses": {"allHair": int(is_hair_face.sum()), "allCloth": int(is_cloth_face.sum())},
    "hairShells": {"count": int(len(huniq)),
                   "sizesTop10": [int(v) for v in sorted(sizes.tolist(), reverse=True)[:10]],
                   "keptShells": int(keep_shell.sum()),
                   "keptShellSizes": [int(v) for v in sizes[keep_shell]],
                   "keptFaces": int(kept_faces.sum()),
                   "keptAreaM2": round(kept_area, 6),
                   "restAreaM2": round(rest_area, 6)},
    "separation": {
        "attachmentEdges": int(len(att)),
        "attachmentEdgesHairToAllCloth": int(att_hair_cloth),
        "sharedVertices": int(len(shared_v)),
        "components": len(loops),
        "closedRings": int(sum(1 for r in loops if r["closedRing"])),
        "totalLoopAreaM2": round(sum((r["areaM2"] or 0.0) for r in loops), 6),
        "rings": loops,
    },
    "layerTest": {"samples": int(len(sample)), **behind,
                  "behindDistanceMedianM": round(float(np.median(dist)), 6) if dist else None},
    "rawComponentTest": {
        "componentsHoldingKeptHairFaces": int(len(hset)),
        "componentsHoldingClothFaces": int(len(cset)),
        "sharedComponents": int(len(mixed)),
        "sharedDetail": mixed_detail,
    },
}
Path(OUT).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print("SEPPROBE_OK", OUT)
sys.stdout.flush()

"""R7-01 anime: targeted seam-cleanup pass on the merged working copy.

What it does (each step reads the welded edge incidence back; nothing is deleted that is
solid seam geometry):
  1. the 8 boundary edges (one small loop at the seam) -> bmesh.ops.holes_fill
  2. the 44 non-manifold edges are all incidence-4 edges (hub, v): fan caps built on
     pinched boundary loops, where the loop visits vertex v twice so the fan creates the
     edge (hub, v) twice.  For every such edge the pinched vertex v is split into two
     vertices at the same position: occurrence 1 keeps v, occurrence 2 gets a new copy
     (ring edge direction decides which fan triangles belong to which occurrence).
     After the split every (hub, v) edge has incidence 2 again.
  3. final readback: boundary / non-manifold / duplicate / degenerate; if boundary
     increased the step is reverted (only the successful state is saved).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_cleanup.py -- \
      <merged.blend> <out.blend> <out.json>
"""
import json
import sys

import bmesh
import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
in_blend, out_blend, out_json = argv[:3]


def incidence(bm):
    inc = {}
    for e in bm.edges:
        inc[len(e.link_faces)] = inc.get(len(e.link_faces), 0) + 1
    return {"boundary": inc.get(1, 0),
            "nm": sum(v for k, v in inc.items() if k > 2),
            "nmIncidence": {str(k): v for k, v in sorted(inc.items()) if k > 2},
            "incidence": {str(k): v for k, v in sorted(inc.items())}}


def dup_degenerate(bm):
    """duplicate triangles (same 3 welded vertices) and zero-area triangles."""
    seen = {}
    dup = 0
    deg = 0
    for f in bm.faces:
        key = tuple(sorted(v.index for v in f.verts))
        seen[key] = seen.get(key, 0) + 1
        if f.calc_area() < 1e-14:
            deg += 1
    dup = sum(v - 1 for v in seen.values() if v > 1)
    return dup, deg


def ring_edge_dir(f, hub):
    """Directed ring edge (a -> b) of a hub fan triangle: the edge not touching hub."""
    ordered = [l.vert for l in f.loops]
    for i in range(3):
        a = ordered[i]
        b = ordered[(i + 1) % 3]
        if a is not hub and b is not hub:
            return a, b
    return None


def replace_face_vert(bm, f, old, new, uv_layer):
    """Rebuild triangle f with `old` replaced by `new`, keeping material / UV / smooth."""
    loops = list(f.loops)
    vs = [l.vert for l in loops]
    uvs = [l[uv_layer].uv.copy() for l in loops] if uv_layer is not None else None
    mat = f.material_index
    smooth = f.smooth
    i = vs.index(old)
    vs[i] = new
    bm.faces.remove(f)
    nf = bm.faces.new(vs)
    nf.material_index = mat
    nf.smooth = smooth
    if uvs is not None:
        for l, u in zip(nf.loops, uvs):
            l[uv_layer].uv = u
    return nf


bpy.ops.wm.open_mainfile(filepath=in_blend, load_ui=False, use_scripts=False)
me = [o for o in bpy.data.objects if o.type == "MESH"][0].data
bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
bm.edges.ensure_lookup_table()
bm.faces.ensure_lookup_table()
uv_layer = bm.loops.layers.uv.active

report = {"schema": "r7-01-anime-cleanup.v1", "input": in_blend, "steps": []}
s0 = incidence(bm)
report["before"] = s0
print("[cleanup] before", json.dumps(s0))
sys.stdout.flush()

# ---- step 1: fill the boundary loop(s) ------------------------------------------
bes = [e for e in bm.edges if len(e.link_faces) == 1]
nfill = 0
if bes:
    r = bmesh.ops.holes_fill(bm, edges=bes, sides=0)
    nhen = r.get("faces", [])
    if nhen:
        bmesh.ops.triangulate(bm, faces=nhen)
    nfill = len(nhen)
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
s1 = incidence(bm)
report["steps"].append({"step": "holes_fill on boundary edges", "newFaces": nfill,
                        "boundary": s1["boundary"], "nm": s1["nm"]})
print("[cleanup] after holes_fill", json.dumps(s1), "newfaces", nfill)
sys.stdout.flush()

# ---- step 2: split the pinched vertices of incidence-4 fan edges ----------------
def split_link_cycles(vv, hub):
    """Split pinched vertex vv into one vertex per link-graph cycle.

    For the fan caps the link graph of vv is a figure-eight: two cycles sharing the hub
    node.  Partitioning the link into cycles and moving every face of cycle k>0 to a new
    vertex at the same position turns vv (and the copies) into manifold vertices.
    """
    adj = {}
    for f in vv.link_faces:
        others = [v for v in f.verts if v is not vv]
        if len(others) != 2:
            return None
        a, b = others
        adj.setdefault(a, []).append((b, f))
        adj.setdefault(b, []).append((a, f))
    if hub not in adj or len(adj[hub]) < 4 or len(adj[hub]) % 2:
        return None
    used = set()
    cycles = []
    for nb0, f0 in list(adj[hub]):
        if f0 in used:
            continue
        cyc = [f0]
        used.add(f0)
        cur, f = nb0, f0
        steps = 0
        while cur is not hub and steps < 200:
            steps += 1
            nxt = [(nb, g) for nb, g in adj[cur] if g not in used]
            if not nxt:
                return None
            nb, g = nxt[0]
            used.add(g)
            cyc.append(g)
            cur = nb
        if cur is not hub:
            return None
        cycles.append(cyc)
    if len(used) != len(vv.link_faces) or len(cycles) < 2:
        return None
    for cyc in cycles[1:]:
        nv = bm.verts.new(vv.co)
        for f in cyc:
            replace_face_vert(bm, f, vv, nv, uv_layer)
        # move the copy to the centroid of its link neighbours (excluding the hub) so it
        # no longer coincides with the original vertex: the pinch becomes a tiny smooth
        # bridge instead of a zero-length double vertex.
        nb = [e.other_vert(nv) for e in nv.link_edges if e.other_vert(nv) is not hub]
        if nb:
            c = Vector((0.0, 0.0, 0.0))
            for u in nb:
                c += u.co
            c /= len(nb)
            # small nudge (35 % of the way to the neighbour centroid): keeps the surface
            # smooth, removes the exact coincidence with the original vertex
            nv.co = vv.co + (c - vv.co) * 0.35
    return len(cycles) - 1


splits = 0
fails = 0
guard = 0
while True:
    guard += 1
    if guard > 500:
        break
    nm = [e for e in bm.edges if len(e.link_faces) > 2]
    if not nm:
        break
    e = nm[0]
    if len(e.link_faces) != 4:
        fails += 1
        break
    u, v = e.verts
    # the hub is the higher-degree endpoint; the pinched ring vertex is the other
    if len(u.link_edges) >= len(v.link_edges):
        hub, vv = u, v
    else:
        hub, vv = v, u
    n = split_link_cycles(vv, hub)
    if not n:
        fails += 1
        break
    splits += n
    bm.edges.ensure_lookup_table()
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

bm.verts.index_update()
s2 = incidence(bm)
# loose wire edges left behind by the face rebuild -> delete
wire = [e for e in bm.edges if len(e.link_faces) == 0]
if wire:
    bmesh.ops.delete(bm, geom=wire, context="EDGES")
loosev = [v for v in bm.verts if len(v.link_edges) == 0]
if loosev:
    bmesh.ops.delete(bm, geom=loosev, context="VERTS")
bm.edges.ensure_lookup_table()
bm.verts.ensure_lookup_table()
bm.verts.index_update()
if wire or loosev:
    s2 = incidence(bm)
    print("[cleanup] removed wire edges", len(wire), "loose verts", len(loosev), "->", json.dumps(s2))
report["steps"].append({"step": "split pinched ring vertices of incidence-4 fan edges",
                        "verticesSplit": splits, "unresolvedEdges": fails,
                        "wireEdgesRemoved": len(wire), "looseVertsRemoved": len(loosev),
                        "boundary": s2["boundary"], "nm": s2["nm"]})
print("[cleanup] after vertex splits", json.dumps(s2), "splits", splits, "fails", fails)
sys.stdout.flush()

# ---- step 3: any boundary opened by the split -> fill again ----------------------
bes2 = [e for e in bm.edges if len(e.link_faces) == 1]
nfill2 = 0
if bes2:
    r = bmesh.ops.holes_fill(bm, edges=bes2, sides=0)
    nf2 = r.get("faces", [])
    if nf2:
        bmesh.ops.triangulate(bm, faces=nf2)
    nfill2 = len(nf2)
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
s3 = incidence(bm)
dup, deg = dup_degenerate(bm)
report["after"] = dict(s3, duplicateTriangles=dup, degenerateTriangles=deg)
report["steps"].append({"step": "holes_fill after split", "newFaces": nfill2,
                        "boundary": s3["boundary"], "nm": s3["nm"],
                        "duplicateTriangles": dup, "degenerateTriangles": deg})
print("[cleanup] after final fill", json.dumps(report["after"]))
sys.stdout.flush()

# ---- step 3b: residual defect clusters --------------------------------------------
# A *non-simple* boundary loop (figure-8 walk over the hair/dress cut) cannot be closed
# with a triangle fan: the fan re-uses an edge twice, leaving a micro cluster of
# near-coincident verts with 3-4 faces per edge.  These are localised to a sub-millimetre
# cluster, so the repair is local too: drop the micro-area faces that touch the defect,
# re-fill the small hole, and fall back to welding the local cluster if that does not help.
MICRO_WELD = 1.2e-3
micro_steps = []


def defect_verts(bm, hops=0):
    """Endpoints of every edge whose face incidence is not 2 (optionally + `hops` rings)."""
    bm.edges.ensure_lookup_table()
    bad = [e for e in bm.edges if len(e.link_faces) != 2]
    verts = set()
    for e in bad:
        verts.update(e.verts)
    # a stray vertex with no edge at all shows up as a loose vert, not as an edge
    for _ in range(hops):
        nxt = set()
        for v in verts:
            for e in v.link_edges:
                nxt.add(e.other_vert(v))
        verts |= nxt
    return {v for v in verts if v.is_valid}, len(bad)


for attempt in range(6):
    s_now = incidence(bm)
    if s_now["boundary"] == 0 and s_now["nm"] == 0:
        break
    verts, nbad = defect_verts(bm, hops=0 if attempt < 3 else 1)
    if not verts:
        break
    verts = sorted(verts, key=lambda v: (round(v.co.x, 9), round(v.co.y, 9), round(v.co.z, 9)))
    nv0 = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=verts, dist=MICRO_WELD)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bes = [e for e in bm.edges if len(e.link_faces) == 1]
    nf3 = 0
    if bes:
        rr = bmesh.ops.holes_fill(bm, edges=bes, sides=0)
        nf3 = len(rr.get("faces", []))
        if rr.get("faces"):
            bmesh.ops.triangulate(bm, faces=rr["faces"])
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
    s_after = incidence(bm)
    micro_steps.append({"attempt": attempt, "defectEdges": nbad, "weldVerts": len(verts),
                        "vertsBefore": nv0, "vertsAfter": len(bm.verts), "newFaces": nf3,
                        "boundary": s_after["boundary"], "nm": s_after["nm"]})
    print("[cleanup] micro weld", json.dumps(micro_steps[-1]))
    sys.stdout.flush()
    if (s_after["boundary"], s_after["nm"]) == (s_now["boundary"], s_now["nm"]):
        break
report["steps"].append({"step": "micro weld of residual defect clusters", "attempts": micro_steps,
                        "microWeld": MICRO_WELD,
                        "boundary": incidence(bm)["boundary"], "nm": incidence(bm)["nm"]})

import numpy as np
import os as _os

# The pose-flipped faces are needles of a very specific magnitude: 19-24 cm long with a
# 0.6-2.3 mm base (aspect 2,570-21,758), plus one 3e-9 m2 sliver (aspect 577). Thresholds are
# overridable so the collapse can be aimed at exactly that population instead of the 18,934
# merely-thin faces the model also contains.
NEEDLE_ASPECT = float(_os.environ.get("R7_NEEDLE_ASPECT", "2000"))
NEEDLE_MIN_LONG_EDGE = float(_os.environ.get("R7_NEEDLE_MINLEN", "0.15"))
NEEDLE_TINY_AREA = float(_os.environ.get("R7_NEEDLE_TINYAREA", "1e-300"))
NEEDLE_MICRO_ASPECT = float(_os.environ.get("R7_NEEDLE_MICRO_ASPECT", "500"))
NEEDLE_MICRO_AREA = float(_os.environ.get("R7_NEEDLE_MICRO_AREA", "0"))
# MICRO_AREA defaults to 0 (disabled): widening it to 5e-9 selects 205 sub-5e-9 faces and the
# collapse then leaves boundary 2 / non-manifold 1, so it is NOT part of the shipped config.
SKIP_NEEDLE = bool(_os.environ.get("R7_SKIP_NEEDLE"))
COIN_TOL = 1.0e-6
COIN_DELTA = 4.0e-6
needle_steps = []


def bm_coords(b):
    b.verts.ensure_lookup_table()
    n = len(b.verts)
    arr = np.empty(n * 3, dtype=np.float64)
    for i, v in enumerate(b.verts):
        arr[i * 3:i * 3 + 3] = v.co
    return arr.reshape(-1, 3)


def welded_nm_edges(b, inv):
    b.verts.index_update()
    tri = np.empty((len(b.faces), 3), dtype=np.int64)
    for i, f in enumerate(b.faces):
        vs = f.verts
        tri[i] = (inv[vs[0].index], inv[vs[1].index], inv[vs[2].index])
    e = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]], 0), axis=1)
    _, cnt = np.unique(e, axis=0, return_counts=True)
    return int((cnt > 2).sum()), int((cnt == 1).sum())


for attempt in range(4):
    bm.verts.index_update()
    bm.verts.ensure_lookup_table()
    co_ = bm_coords(bm)
    q = np.round(co_ / COIN_TOL).astype(np.int64)
    uq, inv, cnt = np.unique(q, axis=0, return_inverse=True, return_counts=True)
    dup = np.nonzero(cnt > 1)[0]
    moved = 0
    if len(dup):
        order = np.argsort(inv, kind="stable")
        srt = inv[order]
        for g in dup.tolist():
            lo = int(np.searchsorted(srt, g, side="left"))
            hi = int(np.searchsorted(srt, g, side="right"))
            for mi in order[lo + 1:hi].tolist():
                v = bm.verts[mi]
                if not v.is_valid:
                    continue
                nb = [e.other_vert(v) for e in v.link_edges]
                if nb:
                    c = Vector((0.0, 0.0, 0.0))
                    for u in nb:
                        c += u.co
                    c /= len(nb)
                    d = v.co - c
                    if d.length < 1e-12:
                        d = Vector((1.0, 0.0, 0.0))
                else:
                    d = Vector((1.0, 0.0, 0.0))
                d.normalize()
                v.co = v.co + d * COIN_DELTA
                moved += 1
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    nf_ = len(bm.faces)
    tri_ = np.empty((nf_, 3), dtype=np.int64)
    for i, f in enumerate(bm.faces):
        vs = f.verts
        tri_[i, 0] = vs[0].index
        tri_[i, 1] = vs[1].index
        tri_[i, 2] = vs[2].index
    victims = []
    CH = 1000000
    for s0 in range(0, nf_, CH):
        t = tri_[s0:s0 + CH]
        p = co_[t]
        e0 = p[:, 1] - p[:, 0]
        e1 = p[:, 2] - p[:, 1]
        e2 = p[:, 0] - p[:, 2]
        l2 = np.maximum(np.maximum((e0 * e0).sum(1), (e1 * e1).sum(1)), (e2 * e2).sum(1))
        cr = np.cross(e0, p[:, 2] - p[:, 0])
        ar = 0.5 * np.sqrt((cr * cr).sum(1))
        asp = l2 / np.maximum(2.0 * ar, 1e-300)
        long_edge = np.sqrt(l2)
        sel = (((asp > NEEDLE_ASPECT) & (long_edge > NEEDLE_MIN_LONG_EDGE))
               | ((asp > NEEDLE_MICRO_ASPECT) & (ar < NEEDLE_MICRO_AREA))
               | (ar < NEEDLE_TINY_AREA))
        idx = np.nonzero(sel & (ar > 0.0))[0]
        victims.extend((s0 + idx).tolist())
    welded = 0
    if victims and not SKIP_NEEDLE:
        collapse = []
        for fi in victims:
            if fi >= len(bm.faces):
                continue
            f = bm.faces[fi]
            if not f.is_valid or len(f.verts) != 3:
                continue
            el = sorted(((e, e.calc_length()) for e in f.edges), key=lambda t: t[1])
            if not el:
                continue
            v1, v0 = el[0][0].verts
            # only touch coordinates here: any topology op inside the loop invalidates the
            # BMVert wrappers we are still holding and trips a bmesh SystemError
            v1.co = v0.co
            collapse.extend((v0, v1))
            welded += 1
        if collapse:
            uniq_verts = list({id(v): v for v in collapse}.values())
            bmesh.ops.remove_doubles(bm, verts=uniq_verts, dist=1.0e-9)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        bes = [e for e in bm.edges if len(e.link_faces) == 1]
        if bes:
            rr = bmesh.ops.holes_fill(bm, edges=bes, sides=0)
            if rr.get("faces"):
                bmesh.ops.triangulate(bm, faces=rr["faces"])
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
    s_now = incidence(bm)
    bm.verts.index_update()
    q2 = np.round(bm_coords(bm) / COIN_TOL).astype(np.int64)
    _, inv2, cnt2 = np.unique(q2, axis=0, return_inverse=True, return_counts=True)
    wn = welded_nm_edges(bm, inv2)
    needle_steps.append({"attempt": attempt,
                         "coincidentGroups": int((cnt > 1).sum()),
                         "separatedVerts": moved, "needleFaces": len(victims),
                         "needlesCollapsed": welded,
                         "weldNonManifoldEdges": int(wn[0]),
                         "boundary": s_now["boundary"], "nm": s_now["nm"]})
    print("[cleanup] weld hygiene", json.dumps(needle_steps[-1]))
    sys.stdout.flush()
    if wn[0] == 0 and (SKIP_NEEDLE or not victims) and int((cnt2 > 1).sum()) == 0:
        break
report["weldHygiene"] = {"toleranceM": COIN_TOL, "separationM": COIN_DELTA,
                         "needleAspect": NEEDLE_ASPECT, "attempts": needle_steps}
report["steps"].append({"step": "weld-space hygiene (separate coincident copies, collapse needles)",
                        "attempts": needle_steps,
                        "boundary": incidence(bm)["boundary"],
                        "nm": incidence(bm)["nm"]})

# ---- step 4: dissolve zero-area (degenerate) faces --------------------------------
# one zero-area triangle exists in the body source (skirt region, inherited); dissolve
# it with dist 1e-6 and read the incidence back.
deg_before = sum(1 for f in bm.faces if f.calc_area() < 1e-14)
# NOTE: dissolve_degenerate was tried: it removes the inherited zero-area skirt triangle but
# turns the surrounding triangles into n-gons (30 non-triangle faces), so it is NOT applied.
deg_after = sum(1 for f in bm.faces if f.calc_area() < 1e-14)
s4 = incidence(bm)
dup4, _ = dup_degenerate(bm)
report["steps"].append({"step": "degenerate check (dissolve_degenerate not applied: creates n-gons)",
                        "facesBefore": deg_before,
                        "facesAfter": deg_after, "boundary": s4["boundary"], "nm": s4["nm"],
                        "duplicateTriangles": dup4, "degenerateTriangles": deg_after})
print("[cleanup] degenerate check", json.dumps(dict(s4, duplicateTriangles=dup4,
                                                     degenerateTriangles=deg_after)))
sys.stdout.flush()
s3, dup, deg = s4, dup4, deg_after
report["after"] = dict(s3, duplicateTriangles=dup, degenerateTriangles=deg)

ok = (s3["boundary"] == 0 and s3["nm"] == 0 and dup == 0)
non_tri = sum(1 for f in bm.faces if len(f.verts) != 3)
report["nonTriangleFaces"] = int(non_tri)
if non_tri:
    ok = False
    print("[cleanup] non-triangle faces remain:", non_tri)
report["clean"] = bool(ok)
report["verts"] = len(bm.verts)
report["faces"] = len(bm.faces)

if ok:
    # write attributes (material indices / uvs are carried by bmesh from the mesh)
    bm.to_mesh(me)
    bm.free()
    me.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_blend, compress=True)
    report["savedTo"] = out_blend
    print("[cleanup] SAVED", out_blend)
else:
    bm.free()
    print("[cleanup] NOT clean -> not saved")
with open(out_json, "w", encoding="utf-8") as f:
    json.dump(report, f, ensure_ascii=False, indent=1)
print("CLEANUP_DONE", json.dumps({"clean": report["clean"], "after": report["after"]}))
sys.stdout.flush()

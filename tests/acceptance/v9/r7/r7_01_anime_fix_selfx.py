"""R7-01-ANIME-FIX round 2: classify the rest-pose self-intersection pairs in the joint band.

verify.py reports a single "selfIntersectingPairs" count for a 250k-triangle band around the
seam. That number went from 1,292 (previous revision) to 3,702 because the hair-side rim is
pushed 0.5 mm along -normal. This script splits the count into:

  * LAYER CONTACT  - the two triangles belong to DIFFERENT connected components
                     (hair part vs garment / head vs body). Expected and harmless: the cut
                     made those parts genuinely separate, so the hair root now rests inside
                     the collar surface instead of sharing its vertices with it.
  * SAME-LAYER     - both triangles are in the SAME component, i.e. a real self-overlap of
                     one surface. This is the one that would be a defect.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_fix_selfx.py -- \
      <merged.blend> <verify-report.json> <out.json>
"""
import json
import os
import sys

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

# exactly the mask verify.py uses for restPoseBandBaseline:
#   band_mask(co, seam_z + 0.02, dz=0.05, r=SELF_ISECT_R=0.140, axis)
BAND_Z_OFFSET = 0.02
BAND_DZ = 0.050
BAND_R = 0.140
LIMIT = 250000

argv = sys.argv[sys.argv.index("--") + 1:]
blend, ver_json, out_json = argv[0], argv[1], argv[2]
ver = json.loads(open(ver_json, encoding="utf-8").read())


def log(*a):
    print("[selfx]", *a)
    sys.stdout.flush()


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
mat = np.empty(len(tri), dtype=np.int32)
me.polygons.foreach_get("material_index", mat)


def union_find_components(nvert, edges, max_rounds=70):
    e = np.asarray(edges, dtype=np.int64).reshape(-1, 2)
    a, b = e[:, 0].copy(), e[:, 1].copy()
    oa = np.argsort(a, kind="stable")
    a_s, b_of_a = a[oa], b[oa]
    a_st = np.nonzero(np.r_[True, np.diff(a_s) != 0])[0]
    a_key = a_s[a_st]
    ob = np.argsort(b, kind="stable")
    b_s, a_of_b = b[ob], a[ob]
    b_st = np.nonzero(np.r_[True, np.diff(b_s) != 0])[0]
    b_key = b_s[b_st]
    parent = np.arange(nvert, dtype=np.int64)
    rounds = 0
    converged = False
    for it in range(max_rounds):
        rounds = it + 1
        prev = parent
        ma = np.minimum.reduceat(parent[b_of_a], a_st)
        mb = np.minimum.reduceat(parent[a_of_b], b_st)
        parent[a_key] = np.minimum(parent[a_key], ma)
        parent[b_key] = np.minimum(parent[b_key], mb)
        parent = parent[parent]
        if np.array_equal(prev, parent):
            converged = True
            break
    for _ in range(40):
        nxt = parent[parent]
        if np.array_equal(nxt, parent):
            converged = True
            break
        parent = nxt
    roots = parent[parent]
    uniq, inv = np.unique(roots, return_inverse=True)
    return inv, rounds, converged


edges = np.unique(np.sort(np.concatenate(
    [tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]], 0), axis=1), axis=0)
comp_v, rounds, converged = union_find_components(nv, edges)
comp_face = comp_v[tri[:, 0]]      # a face belongs to the component of its first vertex
log("components", int(comp_face.max()) + 1, "rounds", rounds, "converged", converged)

# the seam sits at z = shrug z_lo + 0.10 in verify.py's pose parameters
seam_z = float(ver["poses"]["parameters"]["shrug_up_2pct"]["z_lo"]) + 0.10
axis = ver.get("neckAxis", [0.04918, -0.00061])
axis = (float(axis[0]), float(axis[1]))
log("seam_z", seam_z, "axis", axis)

band_z = seam_z + BAND_Z_OFFSET
d = np.hypot(co[:, 0] - axis[0], co[:, 1] - axis[1])
mask_v = (np.abs(co[:, 2] - band_z) <= BAND_DZ) & (d <= BAND_R)
tri_match = mask_v[tri].any(axis=1)
t = tri[tri_match]
if len(t) > LIMIT:
    t = t[:LIMIT]
used = np.unique(t.reshape(-1))
remap = -np.ones(len(co), dtype=np.int64)
remap[used] = np.arange(len(used))
verts = [tuple(float(v) for v in co[i]) for i in used]
polys = [tuple(int(remap[j]) for j in tri_) for tri_ in t]
tree = BVHTree.FromPolygons(verts, polys, all_triangles=True)
pairs = tree.overlap(tree)
log("raw overlap pairs", len(pairs))

facelist = np.nonzero(tri_match)[0][:len(t)]
log("band faces", len(facelist))

share = 0
seen = set()
layer = 0
same = 0
bycomp = {}
bycomp_pair = {}
bymat = {}
for a, b in pairs:
    if a >= len(polys) or b >= len(polys) or a == b:
        continue
    key = (a, b) if a < b else (b, a)
    if key in seen:
        continue
    seen.add(key)
    if set(polys[a]) & set(polys[b]):
        share += 1
        continue
    fa, fb = int(facelist[a]), int(facelist[b])
    comp_a, comp_b = int(comp_face[fa]), int(comp_face[fb])
    if comp_a == comp_b:
        same += 1
        bycomp[comp_a] = bycomp.get(comp_a, 0) + 1
    else:
        layer += 1
        k = (min(comp_a, comp_b), max(comp_a, comp_b))
        bycomp_pair[k] = bycomp_pair.get(k, 0) + 1
    mk = (min(int(mat[fa]), int(mat[fb])), max(int(mat[fa]), int(mat[fb])))
    bymat[mk] = bymat.get(mk, 0) + 1

res = {"blend": blend, "verts": int(nv), "faces": int(len(tri)),
       "components": int(comp_face.max()) + 1, "unionFindConverged": bool(converged),
       "seamZ": round(seam_z, 5), "band": {"z": round(band_z, 5), "dz": BAND_DZ, "r": BAND_R,
                                           "note": "identical to verify.py restPoseBandBaseline"},
       "bandTriangles": int(len(t)),
       "rawOverlapPairs": int(len(pairs)),
       "uniquePairs": int(len(seen)),
       "sharedVertexPairs": int(share),
       "layerContactPairs": int(layer),
       "sameComponentPairs": int(same),
       "sameComponentBreakdown": {str(k): int(v) for k, v in
                                  sorted(bycomp.items(), key=lambda kv: -kv[1])[:12]},
       "componentPairBreakdown": {"%d-%d" % k: int(v) for k, v in
                                  sorted(bycomp_pair.items(), key=lambda kv: -kv[1])[:12]},
       "materialPairBreakdown": {"%d-%d" % k: int(v) for k, v in
                                 sorted(bymat.items(), key=lambda kv: -kv[1])[:8]}}
log(json.dumps({k: res[k] for k in ("uniquePairs", "sharedVertexPairs",
                                    "layerContactPairs", "sameComponentPairs")}, ensure_ascii=False))
open(out_json, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
print("SELFX_OK", out_json)
sys.stdout.flush()
os._exit(0)

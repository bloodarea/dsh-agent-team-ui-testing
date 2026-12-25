"""R7-02: pure-topology census of the split working copy (no rendering).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_topo.py -- \
      <split.blend> <out.json>

For every mesh object it reports the edge census (open = incidence 1, non-manifold =
incidence > 2), unordered-triple duplicate faces, and the vertex degree histogram of
the *boundary* graph (vertices with an open edge).  This is the ground truth the
split report has to be written against; r7_02_verify.py re-measures it with renders,
but that costs minutes and hides the cap structure.
"""
import json
import os
import sys

import bpy
import numpy as np


def census(me):
    nv = len(me.vertices)
    nl = len(me.loops)
    lv = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    t = lv.reshape(-1, 3).astype(np.int64)

    # ---- edge census (1-D keys: np.unique on rows at 25M scale is far too slow)
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    e.sort(axis=1)
    key = e[:, 0] * np.int64(nv) + e[:, 1]
    uk, cnt = np.unique(key, return_counts=True)
    open_edges = int((cnt == 1).sum())
    nm_edges = int((cnt > 2).sum())

    # ---- duplicate faces: same unordered vertex triple more than once.
    # NOTE: (a*nv+b)*nv+c overflows int64 at these vertex counts (nv=4.3M => 8e19), so
    # the triple is keyed through an exact pair index instead: pair -> rank in the
    # uniqued pair list (<= nf), rank*(nv+1)+c stays <= 8.4M*4.3M = 3.6e13.
    k = np.sort(t, axis=1)
    pair = k[:, 0] * np.int64(nv) + k[:, 1]
    _, pair_idx = np.unique(pair, return_inverse=True)
    h = pair_idx.astype(np.int64) * np.int64(nv + 1) + k[:, 2]
    _, fcnt = np.unique(h, return_counts=True)
    dup_faces = int((fcnt > 1).sum())

    # ---- boundary graph degree histogram (open edges only)
    open_keys = uk[cnt == 1]
    deg_hist = {}
    if len(open_keys):
        a = open_keys // np.int64(nv)
        b = open_keys % np.int64(nv)
        vids = np.concatenate([a, b])
        # also count boundary vertices touched by nm edges (they are where pairing fails)
        mv = np.concatenate([uk[cnt > 2] // np.int64(nv), uk[cnt > 2] % np.int64(nv)])
        dg = np.bincount(vids, minlength=nv)
        deg_hist = {int(d): int((dg == d).sum()) for d in np.unique(dg[vids])}
        nm_deg = np.bincount(mv, minlength=nv) if len(mv) else None
        nm_hist = ({int(d): int((nm_deg == d).sum()) for d in np.unique(nm_deg[mv])}
                   if nm_deg is not None else {})
    else:
        nm_hist = {}
    return {"verts": int(nv), "faces": int(len(t)), "edges": int(len(uk)),
            "open_edges": open_edges, "nonmanifold_edges": nm_edges,
            "duplicate_faces": dup_faces,
            "boundary_vertex_degree_hist": deg_hist,
            "nm_vertex_degree_hist": nm_hist}


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, outp = a[0], a[1]
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    rec = {"schema": "r7_02_topo.v1", "blend": blend, "objects": {}}
    for ob in bpy.context.scene.objects:
        if ob.type != "MESH":
            continue
        r = census(ob.data)
        rec["objects"][ob.name] = r
        print("TOPO|%s|%s" % (ob.name, json.dumps(r)), flush=True)
    tot = {"open_edges": sum(v["open_edges"] for v in rec["objects"].values()),
           "nonmanifold_edges": sum(v["nonmanifold_edges"]
                                    for v in rec["objects"].values()),
           "duplicate_faces": sum(v["duplicate_faces"]
                                  for v in rec["objects"].values())}
    rec["totals"] = tot
    print("TOPO_TOTALS", json.dumps(tot), flush=True)
    os.makedirs(os.path.dirname(os.path.abspath(outp)), exist_ok=True)
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    sys.stdout.flush()
    os._exit(0)


main()

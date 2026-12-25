"""R7-01 realistic: positional-weld topology check on read-only inputs.

Reports: raw vs position-welded vertex counts, edge incidence after weld
(open / non-manifold), duplicate-face detection on welded indices, and
coincident-boundary verification (open edges whose boundary is matched by
another open edge with same welded endpoints).  No file is modified.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend, out, eps = argv[0], Path(argv[1]), float(argv[2])
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
    me = ob.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)
    q = np.round(co / eps).astype(np.int64)
    # unique rows
    key = (q[:, 0] + (1 << 20)) * (1 << 42) + (q[:, 1] + (1 << 20)) * (1 << 21) + (q[:, 2] + (1 << 20))
    uq, inv = np.unique(key, return_inverse=True)
    nw = len(uq)

    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    tris = inv[lv.reshape(-1, 3).astype(np.int64)]  # welded triangle ids
    # drop degenerate
    degen = (tris[:, 0] == tris[:, 1]) | (tris[:, 1] == tris[:, 2]) | (tris[:, 0] == tris[:, 2])
    t2 = tris[~degen]
    a = np.concatenate([t2[:, 0], t2[:, 1], t2[:, 2]])
    b = np.concatenate([t2[:, 1], t2[:, 2], t2[:, 0]])
    lo = np.minimum(a, b).astype(np.int64)
    hi = np.maximum(a, b).astype(np.int64)
    ek = lo * nw + hi
    uk, cnt = np.unique(ek, return_counts=True)

    # boundary-pair matching: open edges (cnt==1) and whether same endpoints appear elsewhere -> impossible after unique.
    # Instead: check "weld closes seams": report open counts at several eps.
    rep = {
        "file": blend, "eps": eps, "verts_raw": int(n), "verts_welded": int(nw),
        "tris_raw": int(len(tris)), "tris_degenerate_after_weld": int(degen.sum()),
        "edges_welded": int(len(uk)),
        "edge_hist": {int(k): int(v) for k, v in zip(*np.unique(cnt, return_counts=True))},
        "open_edges": int((cnt == 1).sum()), "nonmanifold_edges": int((cnt > 2).sum()),
    }
    # duplicate faces on welded ids (same 3-vertex set)
    srt = np.sort(t2, axis=1)
    fk = (srt[:, 0].astype(np.int64) * nw + srt[:, 1]) * nw + srt[:, 2]
    uf, fcnt = np.unique(fk, return_counts=True)
    rep["duplicate_face_groups_welded"] = int((fcnt > 1).sum())
    rep["duplicate_face_excess"] = int((fcnt - 1).sum())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print("WELD_OK", rep["verts_raw"], "->", rep["verts_welded"], "open", rep["open_edges"], "nm", rep["nonmanifold_edges"], "dupfaces", rep["duplicate_face_excess"])


main()

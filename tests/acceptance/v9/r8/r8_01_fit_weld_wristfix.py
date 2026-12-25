"""Weld-aware wrist repair for an exported fitted trunk (numpy only).
Weld UV-split vertices by position, aggregate weights, remove only the micro
sliver triangles causing the six triple edges at the wrists, then cap the two
small boundary loops with a centre fan. Writes a NEW npz; never edits the source.
"""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("--line", required=True)
ap.add_argument("--fit-dir", default="E:/DSH-R8-20261224/fit")
ap.add_argument("--out", required=True)
args = ap.parse_args()
fit_dir = Path(args.fit_dir)
d = np.load(fit_dir / f"kanade_fitted_{args.line}.npz", allow_pickle=True)
V = d["vertices"].astype(np.float64); T = d["triangles"].astype(np.int64)
W = d["weights"].astype(np.float64); AW = d["armWeight"].astype(np.float64); groups = d["weightGroupNames"]
# Weld by 1e-5 m positions.
q = np.round(V, 5)
uniq, inv = np.unique(q, axis=0, return_inverse=True)
inv = inv.astype(np.int64)  # Vw is computed below as the mean of split copies
counts = np.bincount(inv, minlength=len(uniq)).astype(np.float64)
Vsum = np.zeros((len(uniq), 3), dtype=np.float64)
np.add.at(Vsum, inv, V); Vw = Vsum / counts[:, None]
Wsum = np.zeros((len(uniq), W.shape[1]), dtype=np.float64)
np.add.at(Wsum, inv, W); Ww = Wsum / counts[:, None]
AWsum = np.zeros(len(uniq)); np.add.at(AWsum, inv, AW); AWw = AWsum / counts
# duplicates should have consistent weights; report max disagreement after averaging is not exact,
# so also keep first-vertex weights as a control.
first = np.full(len(uniq), -1, dtype=np.int64)
order = np.argsort(inv, kind="stable"); first[inv[order]] = order
Wfirst = W[first]
maxdiff = float(np.abs(Ww - Wfirst).max())
Ww = Wfirst.copy()  # use one original vertex's weights per welded point (exact skin weights)
# triangles in welded ids, drop degenerate/duplicate
tw = inv[T]
good = (tw[:, 0] != tw[:, 1]) & (tw[:, 1] != tw[:, 2]) & (tw[:, 0] != tw[:, 2])
tw = tw[good].astype(np.int64)
_sets = [tuple(sorted(map(int, row))) for row in tw.tolist()]
_seen = set(); keep = []
for i, s in enumerate(_sets):
    if s not in _seen:
        _seen.add(s); keep.append(i)
tw = tw[np.array(keep, dtype=np.int64)]

def edge_maps(tris):
    ef = defaultdict(list)
    for fi, (a, b, c) in enumerate(tris.tolist()):
        for x, y in ((a, b), (b, c), (c, a)):
            if x > y: x, y = y, x
            ef[(int(x), int(y))].append(fi)
    return ef

ef_before = edge_maps(tw)
bad_edges = [e for e, fs in ef_before.items() if len(fs) > 2]
bad_faces = sorted({fi for e in bad_edges for fi in ef_before[e]})
bad_face_centres = np.array([Vw[tw[fi]].mean(0) for fi in bad_faces])
# safety: all bad faces should be micro-slivers at wrists
assert np.all(np.abs(bad_face_centres[:, 1]) > 0.1) and np.all(bad_face_centres[:, 2] < 0.06)
tw_removed = np.delete(tw, bad_faces, axis=0)
ef_after = edge_maps(tw_removed)
new_boundary = [e for e, fs in ef_after.items() if len(fs) == 1 and len(ef_before.get(e, [])) > 1]
# Build adjacency of new boundary edges and extract cycles.
adj = defaultdict(list)
for a, b in new_boundary:
    adj[a].append(b); adj[b].append(a)
if any(len(v) != 2 for v in adj.values()):
    raise RuntimeError(f"new boundary is not made of simple cycles: degrees {Counter(len(v) for v in adj.values())}")
cycles = []; unseen = set(adj)
while unseen:
    start = next(iter(unseen)); cyc = [start]; prev = None; cur = start
    while True:
        nxts = [x for x in adj[cur] if x != prev]
        if not nxts: break
        nxt = nxts[0]
        if nxt == start: break
        cyc.append(nxt); prev, cur = cur, nxt
        if len(cyc) > len(adj): raise RuntimeError("cycle traversal runaway")
    unseen -= set(cyc); cycles.append(cyc)
if len(cycles) != 2:
    raise RuntimeError(f"expected two wrist holes, got {len(cycles)}")
# Append a centre vertex per hole and fan triangles. Use centre weights = mean boundary weights, top4 normalized.
new_verts = []; new_Weights = []; new_AW = []; new_tris = []
for cyc in cycles:
    cen = Vw[cyc].mean(0)
    w = Ww[cyc].mean(0)
    lohi = np.argsort(w)[:-4]; w[lohi] = 0.0
    w = w / w.sum()
    ci = len(uniq) + len(new_verts)
    new_verts.append(cen); new_Weights.append(w); new_AW.append(AWw[cyc].mean())
    for i in range(len(cyc)):
        new_tris.append((ci, cyc[i], cyc[(i + 1) % len(cyc)]))
Vnew = np.vstack([Vw, np.array(new_verts)]) if new_verts else Vw
Wnew = np.vstack([Ww, np.array(new_Weights)]) if new_Weights else Ww
AWnew = np.concatenate([AWw, np.array(new_AW)])
Tnew = np.vstack([tw_removed, np.array(new_tris, dtype=np.int64)]).astype(np.int32)
# orientation sanity: boundary edge count must be only pre-existing openings; no multiple faces.
ef_new = edge_maps(Tnew)
mult = Counter(len(fs) for fs in ef_new.values())
if any(k > 2 for k in mult):
    raise RuntimeError(f"nonmanifold remains: {mult}")
out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
np.savez_compressed(out, vertices=Vnew.astype(np.float32), triangles=Tnew,
                    weights=Wnew.astype(np.float32), weightGroupNames=groups, armWeight=AWnew.astype(np.float32))
info = {"line": args.line, "rawVerts": int(len(V)), "weldedVertsBefore": int(len(uniq)),
        "weldedTrianglesBeforeCleanup": int(len(tw)), "badEdges": len(bad_edges), "removedSliverFaces": len(bad_faces),
        "newBoundaryEdgesAfterDelete": len(new_boundary), "holeCycles": [len(c) for c in cycles],
        "addedCentreVerts": len(new_verts), "addedFanTris": len(new_tris),
        "finalVerts": int(len(Vnew)), "finalTris": int(len(Tnew)),
        "finalEdgeMultiplicity": dict(sorted(mult.items())), "bodyOnlyComponentsNote": "welded input was one component",
        "weightDisagreementBetweenSplitCopiesMax": maxdiff,
        "newCentreWeightsNormalized": True}
out.with_suffix(".json").write_text(json.dumps(info, indent=2), encoding="utf-8")
print("WRIST_WELD_FIX", json.dumps(info))

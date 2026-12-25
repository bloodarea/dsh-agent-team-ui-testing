"""Locate remaining geometric boundary/nonmanifold seams on the body-only copy."""
import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np


SKIN = {"Body", "Body2", "Head"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    me = obj.data
    nv = len(me.vertices); nf = len(me.polygons)
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    mi = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("material_index", mi)
    mats = [s.material.name if s.material else "" for s in obj.material_slots]
    sel_slots = [i for i, x in enumerate(mats) if x in SKIN]
    tri_all = loops[starts[:, None] + np.arange(3)[None, :]]
    face_mask = np.isin(mi, sel_slots)
    tri = tri_all[face_mask]
    _, weld = np.unique(np.round(p, 6), axis=0, return_inverse=True)
    wt = weld[tri]
    keep = (wt[:, 0] != wt[:, 1]) & (wt[:, 1] != wt[:, 2]) & (wt[:, 0] != wt[:, 2])
    wt = wt[keep]
    e = np.concatenate([wt[:, [0, 1]], wt[:, [1, 2]], wt[:, [2, 0]]], axis=0)
    e = np.sort(e, axis=1)
    we, wc = np.unique(e, axis=0, return_counts=True)
    boundary = we[wc == 1]; over = we[wc > 2]
    # Connected boundary loops (graph of welded boundary edge endpoints).
    parent = {}
    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for a, b in boundary.tolist():
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    groups = {}
    for a, b in boundary.tolist():
        groups.setdefault(find(a), []).append((a, b))
    wp = np.zeros((int(weld.max()) + 1, 3), dtype=np.float64)
    wp[weld] = np.round(p, 6)
    loops_report = []
    for ed in groups.values():
        ids = sorted({x for pair in ed for x in pair})
        q = wp[ids]
        deg = {}
        for a, b in ed:
            deg[a] = deg.get(a, 0) + 1; deg[b] = deg.get(b, 0) + 1
        loops_report.append({"edges": len(ed), "vertices": len(ids),
                             "closedLoop": all(v == 2 for v in deg.values()),
                             "min": q.min(0).tolist(), "max": q.max(0).tolist(),
                             "center": q.mean(0).tolist()})
    loops_report.sort(key=lambda x: -x["edges"])
    report = {"source": bpy.data.filepath, "surfaceTriangles": len(tri),
              "weldedSurfaceVertices": int(weld.max()) + 1,
              "boundaryEdges": int(len(boundary)), "boundaryLoops": len(loops_report),
              "boundaryLoopList": loops_report[:40],
              "overTwoEdges": int(len(over))}
    over_list = []
    for i in np.where(wc > 2)[0]:
        a, b = we[i]
        over_list.append({"a": wp[a].tolist(), "b": wp[b].tolist(), "midpoint": ((wp[a] + wp[b]) * 0.5).tolist(),
                          "faceCount": int(wc[i])})
    report["overTwoList"] = over_list
    # Duplicate raw rows at one welded point: do weights and current deformation agree?
    gnames = [g.name for g in obj.vertex_groups]
    rows_by_weld = {}
    for v in me.vertices:
        rows_by_weld.setdefault(int(weld[v.index]), []).append(v.index)
    dup_groups = [(k, ids) for k, ids in rows_by_weld.items() if len(ids) > 1]
    weight_mismatch = 0; max_weight_diff = 0.0
    for k, ids in dup_groups:
        def wdict(i):
            return {ge.group: round(ge.weight, 6) for ge in me.vertices[i].groups if ge.weight > 1e-9}
        ref = wdict(ids[0])
        if any(wdict(i) != ref for i in ids[1:]):
            weight_mismatch += 1
            for i in ids[1:]:
                d = wdict(i); keys = set(ref) | set(d)
                diff = max(abs(ref.get(x, 0) - d.get(x, 0)) for x in keys)
                max_weight_diff = max(max_weight_diff, diff)
    # Evaluated (current pose) positions of duplicate rows.
    bpy.context.view_layer.update()
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    em = ev.to_mesh(); eco = np.empty(nv * 3, dtype=np.float32); em.vertices.foreach_get("co", eco)
    ep = eco.reshape(-1, 3).astype(np.float64) @ np.array(ev.matrix_world, dtype=np.float64)[:3, :3].T + np.array(ev.matrix_world, dtype=np.float64)[:3, 3]
    ev.to_mesh_clear()
    max_dup_gap = 0.0
    for k, ids in dup_groups:
        q = ep[ids]
        max_dup_gap = max(max_dup_gap, float(np.linalg.norm(q - q[0], axis=1).max()))
    report["duplicatePositionGroups"] = len(dup_groups)
    report["duplicateRowsInGroups"] = sum(len(ids) for k, ids in dup_groups)
    report["duplicateWeightMismatchGroups"] = weight_mismatch
    report["duplicateMaxWeightDiff"] = float(max_weight_diff)
    report["duplicateEvaluatedCurrentPoseMaxGapM"] = max_dup_gap
    (out / "seams.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print("SEAMS", json.dumps({"boundaryEdges": report["boundaryEdges"], "loops": loops_report[:12],
                               "overTwo": over_list, "duplicateGroups": len(dup_groups),
                               "weightMismatch": weight_mismatch, "maxWeightDiff": max_weight_diff,
                               "maxCurrentPoseGapM": max_dup_gap}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()

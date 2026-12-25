"""Read-only topology/material/weight audit of the user-supplied Kanade base body.

Run inside Blender 5.3 on the supplied .blend. Does not save or modify the input.
The source package contains one mesh with body, hair, outfit and prop material
slots. This audit separates those sets by original material index and reports
topology without assuming a material is a clean closed surface.
"""
import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np


SKIN = ["Body", "Body2", "Head"]
FACE_INTERNAL = ["EyeWhite", "Eye", "HL", "facepart", "Teeth", "Tongue", "MouthInner", "HeadInner"]


def unique_edges(tri):
    e = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]], axis=0)
    e = np.sort(e.astype(np.int64), axis=1)
    return np.unique(e, axis=0, return_counts=True)


def components(n, edges):
    parent = list(range(int(n)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in edges.tolist():
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    roots = {}
    for i in range(int(n)):
        r = find(i)
        roots[r] = roots.get(r, 0) + 1
    sizes = sorted(roots.values(), reverse=True)
    return sizes


def audit_subset(name, face_mask, tri_all, verts):
    tri = tri_all[face_mask]
    used = np.unique(tri) if len(tri) else np.zeros(0, dtype=np.int32)
    edges, counts = unique_edges(tri) if len(tri) else (np.zeros((0, 2), np.int64), np.zeros(0, np.int64))
    # Graph degree uses edges that actually occur in this material set.
    local = {}
    for i, v in enumerate(used.tolist()):
        local[v] = i
    val = np.zeros(len(used), dtype=np.int64)
    if len(edges):
        le = np.vectorize(local.get)(edges)
        val += np.bincount(le[:, 0], minlength=len(used))
        val += np.bincount(le[:, 1], minlength=len(used))
    comp_sizes = components(len(used), np.vectorize(local.get)(edges)) if len(edges) else ([len(used)] if len(used) else [])
    p = verts[used] if len(used) else np.zeros((0, 3))
    return {
        "name": name, "triangles": int(len(tri)), "vertices": int(len(used)),
        "boundsMin": p.min(0).tolist() if len(p) else None,
        "boundsMax": p.max(0).tolist() if len(p) else None,
        "edges": int(len(edges)),
        "edgeFaceCounts": {"one": int((counts == 1).sum()), "two": int((counts == 2).sum()),
                           "overTwo": int((counts > 2).sum()), "max": int(counts.max()) if len(counts) else 0},
        "valence": {"le2": int((val <= 2).sum()), "eq3": int((val == 3).sum()), "eq4": int((val == 4).sum()),
                    "eq5": int((val == 5).sum()), "gt5": int((val > 5).sum())},
        "connectedComponents": len(comp_sizes), "largestComponents": comp_sizes[:8],
        "componentSizeCounts": {"eq1": comp_sizes.count(1), "le4": sum(x <= 4 for x in comp_sizes)},
    }


def weld_tris(tri, verts, decimals=6):
    """Merge vertex rows at identical positions to separate geometric seams from raw split rows."""
    if not len(tri):
        return tri.reshape(0, 3), np.zeros((0, 3)), {"rawVertices": 0, "weldedVertices": 0, "degenerateFaces": 0}
    used, inverse = np.unique(tri, return_inverse=True)
    p = verts[used]
    q = np.round(p.astype(np.float64), decimals)
    _, qinv = np.unique(q, axis=0, return_inverse=True)
    wt = qinv[inverse].reshape(-1, 3)
    keep = (wt[:, 0] != wt[:, 1]) & (wt[:, 1] != wt[:, 2]) & (wt[:, 0] != wt[:, 2])
    p2 = np.zeros((int(qinv.max()) + 1, 3), dtype=np.float64)
    # One representative coordinate per welded id.
    p2[qinv] = p.astype(np.float64)
    return wt[keep], p2, {"rawVertices": int(len(used)), "weldedVertices": int(len(p2)),
                           "degenerateFaces": int((~keep).sum())}


def welded_metrics(name, tri_raw, verts):
    wt, wp, meta = weld_tris(tri_raw, verts)
    edges, counts = unique_edges(wt) if len(wt) else (np.zeros((0, 2), np.int64), np.zeros(0, np.int64))
    val = np.zeros(len(wp), dtype=np.int64)
    if len(edges):
        val += np.bincount(edges[:, 0], minlength=len(wp))
        val += np.bincount(edges[:, 1], minlength=len(wp))
    comp_sizes = components(len(wp), edges) if len(edges) else ([])
    row = {"name": name, "triangles": int(len(wt)), **meta, "edges": int(len(edges)),
           "edgeFaceCounts": {"one": int((counts == 1).sum()), "two": int((counts == 2).sum()),
                              "overTwo": int((counts > 2).sum()), "max": int(counts.max()) if len(counts) else 0},
           "valence": {"le2": int((val <= 2).sum()), "eq3": int((val == 3).sum()), "eq4": int((val == 4).sum()),
                       "eq5": int((val == 5).sum()), "gt5": int((val > 5).sum())},
           "connectedComponents": len(comp_sizes), "largestComponents": comp_sizes[:10],
           "componentSizeCounts": {"eq1": comp_sizes.count(1), "le4": sum(x <= 4 for x in comp_sizes)}}
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    mesh_obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    arm_obj = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    me = mesh_obj.data
    mats = [s.material.name if s.material else None for s in mesh_obj.material_slots]
    nv, nf = len(me.vertices), len(me.polygons)
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(mesh_obj.matrix_world, dtype=np.float64)
    world = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    starts = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    totals = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    mi = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("material_index", mi)
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    all_tri = bool(np.all(totals == 3))
    if all_tri:
        tri = loops[starts[:, None] + np.arange(3)[None, :]]
    else:
        tri = np.stack([np.resize(loops[s:s + t][:3], 3) for s, t in zip(starts, totals)])
    report = {"source": bpy.data.filepath, "object": mesh_obj.name, "vertices": nv, "polygons": nf,
              "allTriangles": all_tri, "uvLayers": [x.name for x in me.uv_layers],
              "shapeKeys": [k.name for k in me.shape_keys.key_blocks] if me.shape_keys else [],
              "shapeKeyCount": len(me.shape_keys.key_blocks) if me.shape_keys else 0,
              "modifiers": [{"name": m.name, "type": m.type, "object": getattr(getattr(m, "object", None), "name", None)} for m in mesh_obj.modifiers],
              "vertexGroups": len(mesh_obj.vertex_groups), "materials": mats,
              "currentPoseMovedBones": [], "materialAudit": [], "subsetAudit": []}
    if arm_obj:
        report["armature"] = {"name": arm_obj.name, "bones": len(arm_obj.data.bones),
                              "posePosition": arm_obj.data.pose_position}
        for pb in arm_obj.pose.bones:
            if pb.matrix_basis != pb.matrix_basis.Identity(4):
                q = pb.matrix_basis.to_quaternion()
                t = pb.matrix_basis.to_translation()
                report["currentPoseMovedBones"].append({"name": pb.name, "translation": list(t),
                                                         "rotationWXYZ": [q.w, q.x, q.y, q.z]})
    # Material membership. MMD material ranges normally use distinct vertex rows;
    # overlap is measured, not assumed.
    used_by = {}
    for i, name in enumerate(mats):
        t = tri[mi == i]
        used_by[name] = np.unique(t) if len(t) else np.zeros(0, dtype=np.int32)
        row = {"slot": i, "name": name, "triangles": int(len(t)), "vertices": int(len(used_by[name]))}
        if len(t):
            p = world[used_by[name]]
            row.update({"boundsMin": p.min(0).tolist(), "boundsMax": p.max(0).tolist()})
        report["materialAudit"].append(row)
    overlap = []
    for i, a in enumerate(mats):
        if a not in SKIN and a not in FACE_INTERNAL:
            continue
        for b in mats[i + 1:]:
            if b not in SKIN and b not in FACE_INTERNAL:
                continue
            if a is None or b is None:
                continue
            nsh = np.intersect1d(used_by[a], used_by[b], assume_unique=True).size
            if nsh:
                overlap.append({"a": a, "b": b, "sharedVertexIds": int(nsh)})
    report["selectedMaterialSharedVertexIds"] = overlap
    for name in SKIN + FACE_INTERNAL:
        if name in mats:
            row = audit_subset(name, mi == mats.index(name), tri, world)
            report["subsetAudit"].append(row)
    for label, names in (("SKIN_SURFACE", SKIN), ("SKIN_PLUS_FACE_INTERNAL", SKIN + FACE_INTERNAL), ("FULL_PACKAGE", [x for x in mats if x])):
        mask = np.isin(mi, [i for i, x in enumerate(mats) if x in names])
        report["subsetAudit"].append(audit_subset(label, mask, tri, world))
    report["weldedAudit"] = []
    for name in SKIN + FACE_INTERNAL:
        if name in mats:
            report["weldedAudit"].append(welded_metrics(name, tri[mi == mats.index(name)], world))
    for label, names in (("SKIN_SURFACE", SKIN), ("SKIN_PLUS_FACE_INTERNAL", SKIN + FACE_INTERNAL), ("FULL_PACKAGE", [x for x in mats if x])):
        mask = np.isin(mi, [i for i, x in enumerate(mats) if x in names])
        report["weldedAudit"].append(welded_metrics(label, tri[mask], world))
    # Deform weight coverage by material subset.
    deform = {b.name for b in arm_obj.data.bones if b.use_deform} if arm_obj else set()
    gnames = [g.name for g in mesh_obj.vertex_groups]
    wsum = np.zeros(nv, dtype=np.float32)
    winf = np.zeros(nv, dtype=np.int16)
    for v in me.vertices:
        s = 0.0; c = 0
        for ge in v.groups:
            if ge.weight > 1e-7 and gnames[ge.group] in deform:
                s += ge.weight; c += 1
        wsum[v.index] = s; winf[v.index] = c
    weight_rows = {}
    for name in SKIN + FACE_INTERNAL:
        if name not in mats:
            continue
        ids = used_by[name]
        weight_rows[name] = {"vertices": int(len(ids)), "zeroDeformWeight": int((winf[ids] == 0).sum()),
                              "weightSumMin": float(wsum[ids].min()), "weightSumMax": float(wsum[ids].max()),
                              "weightSumMedian": float(np.median(wsum[ids])), "maxInfluences": int(winf[ids].max()),
                              "influencesOver4": int((winf[ids] > 4).sum())}
    report["deformWeightAudit"] = {"deformBones": len(deform), "byMaterial": weight_rows}
    (out / "audit.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print("KANADE_AUDIT_WRITTEN", str(out / "audit.json"), flush=True)
    for r in report["subsetAudit"]:
        print("SUBSET", r["name"], r["triangles"], r["vertices"], "components", r["connectedComponents"],
              "boundary", r["edgeFaceCounts"]["one"], "overTwo", r["edgeFaceCounts"]["overTwo"], flush=True)
    for r in report["weldedAudit"]:
        print("WELDED", r["name"], "v", r["rawVertices"], "->", r["weldedVertices"], "degenerate", r["degenerateFaces"],
              "components", r["connectedComponents"], "largest", r["largestComponents"][:4],
              "boundary", r["edgeFaceCounts"]["one"], "overTwo", r["edgeFaceCounts"]["overTwo"],
              "valence", r["valence"], flush=True)
    print("WEIGHTS", json.dumps(weight_rows, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()

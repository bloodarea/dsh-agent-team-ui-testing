"""First-pass structural fit probe: largest R7 garment shell against posed Kanade body.

This is a diagnosis, not a final try-on: global body-bbox registration only. It reports
how much of the largest garment shell lies near/inside the shared Kanade body so we can
decide whether the original garment can be retained or needs panel/rig adaptation.
"""
import argparse
import json
import math
from pathlib import Path
import sys
import time

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils import Matrix


SKIN_R7_BBOX = {
    "real": ([-0.0872, -0.169, -0.4072], [0.0787, 0.169, 0.4948]),
    "anime": ([-0.2003, -0.2148, -0.4905], [0.2002, 0.2148, 0.4867]),
}


def union_labels(n, edges):
    parent = list(range(n)); size = [1] * n
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for a, b in edges.tolist():
        ra, rb = find(a), find(b)
        if ra != rb:
            if size[ra] < size[rb]:
                ra, rb = rb, ra
            parent[rb] = ra; size[ra] += size[rb]
    labels = np.fromiter((find(i) for i in range(n)), dtype=np.int64, count=n)
    return labels


def audit_coords(obj):
    me = obj.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    return co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--line", choices=["real", "anime"], required=True)
    ap.add_argument("--garment", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    body_obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
    arm.data.pose_position = "POSE"
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    # Arms-down neutral pose so the shared rig is closer to the R7 garment rest pose.
    posed_bones = {}
    for name, deg in (("腕.L", 60.0), ("腕.R", 60.0)):
        pb = arm.pose.bones[name]
        old_mode, old_basis = pb.rotation_mode, pb.matrix_basis.copy()
        pb.rotation_mode = "XYZ"
        e = pb.rotation_euler.copy()
        e[2] = math.radians(math.degrees(e[2]) + deg)
        pb.rotation_euler = e
        posed_bones[name] = {"old_mode": old_mode, "old_basis": old_basis, "deg": deg}
    bpy.context.view_layer.update()
    # Evaluated body coordinates, only outward Body/Body2/Head triangles.
    deps = bpy.context.evaluated_depsgraph_get()
    ev = body_obj.evaluated_get(deps)
    em = ev.to_mesh()
    co = np.empty(len(em.vertices) * 3, dtype=np.float32); em.vertices.foreach_get("co", co)
    mw = np.array(ev.matrix_world, dtype=np.float64)
    body_world = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    ev.to_mesh_clear()
    me = body_obj.data
    mats = [s.material.name if s.material else "" for s in body_obj.material_slots]
    skin_slots = {i for i, x in enumerate(mats) if x in {"Body", "Body2", "Head"}}
    mi = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("material_index", mi)
    loops = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", loops)
    starts = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_start", starts)
    tri_all = loops[starts[:, None] + np.arange(3)[None, :]]
    skin_tri = tri_all[np.isin(mi, list(skin_slots))]
    skin_vids = np.unique(skin_tri)
    kb = body_world[skin_vids]
    kmin, kmax = kb.min(0), kb.max(0)
    bvh = BVHTree.FromPolygons([tuple(v) for v in body_world], [tuple(int(i) for i in t) for t in skin_tri], all_triangles=True)
    # Import only the R7 CLOTHING object, leaving the destination blend unsaved.
    with bpy.data.libraries.load(args.garment, link=False) as (src, dst):
        print("GARMENT_LIB_OBJECTS", [n for n in src.objects if "CLOTH" in n.upper()], flush=True)
        dst.objects = ["CLOTHING"]
    garment = dst.objects[0]
    bpy.context.scene.collection.objects.link(garment)
    bpy.context.view_layer.update()
    gme = garment.data
    nv = len(garment.data.vertices)
    lc = np.empty(nv * 3, dtype=np.float32); gme.vertices.foreach_get("co", lc)
    gmw = np.array(garment.matrix_world, dtype=np.float64)
    gp = lc.reshape(-1, 3).astype(np.float64) @ gmw[:3, :3].T + gmw[:3, 3]
    gl = np.empty(len(gme.loops), dtype=np.int32); gme.loops.foreach_get("vertex_index", gl)
    gs = np.empty(len(gme.polygons), dtype=np.int32); gme.polygons.foreach_get("loop_start", gs)
    gt = gl[gs[:, None] + np.arange(3)[None, :]]
    # Largest connected garment shell (connectivity by welded coordinates).
    q = np.round(gp, 6)
    _, weld = np.unique(q, axis=0, return_inverse=True)
    wt = weld[gt]
    keep = (wt[:, 0] != wt[:, 1]) & (wt[:, 1] != wt[:, 2]) & (wt[:, 0] != wt[:, 2])
    wt = wt[keep]; gtf = gt[keep]
    e = np.sort(np.concatenate([wt[:, [0, 1]], wt[:, [1, 2]], wt[:, [2, 0]]], axis=0), axis=1)
    ue = np.unique(e, axis=0)
    labels = union_labels(int(weld.max()) + 1, ue)
    flab = labels[wt[:, 0]]
    vals, cnts = np.unique(flab, return_counts=True)
    main_root = int(vals[np.argmax(cnts)])
    sel = flab == main_root
    main_vids = np.unique(gtf[sel])
    print("MAIN_GARMENT", len(main_vids), int(sel.sum()), flush=True)
    # Global registration: rotate R7 front +X to Kanade front -Y, scale from skin height,
    # align skin bounding-box centres / minimum Z.
    rmin, rmax = SKIN_R7_BBOX[args.line]
    rmin = np.array(rmin); rmax = np.array(rmax)
    rcenter_rot = np.array([(rmin[1] + rmax[1]) * 0.5, -(rmin[0] + rmax[0]) * 0.5, 0.0])
    rheight = rmax[2] - rmin[2]
    # Depth must be centred on the trunk, not on arms lowered/rotated forward
    # (with both arms down the full bounding box reaches y=-0.53 while the torso
    # stays around y=-0.05).
    trunk = kb[(np.abs(kb[:, 0]) < 0.13) & (kb[:, 2] > 0.72) & (kb[:, 2] < 1.34)]
    kcenter = np.array([(kmin[0] + kmax[0]) * 0.5, float(np.median(trunk[:, 1])), (kmin[2] + kmax[2]) * 0.5])
    kh = kmax[2] - kmin[2]
    scale = kh / rheight
    shift = np.array([kcenter[0] - scale * rcenter_rot[0], kcenter[1] - scale * rcenter_rot[1],
                      kmin[2] - scale * rmin[2]])
    p = gp[main_vids]
    rot = np.column_stack([p[:, 1], -p[:, 0], p[:, 2]])
    fitted = rot * scale + shift
    # Signed nearest-surface sampling, deterministic thinning to <=12k vertices.
    n = len(fitted)
    step = max(1, n // 12000)
    ids = np.arange(0, n, step)
    signed = np.empty(len(ids)); absd = np.empty(len(ids))
    for k, i in enumerate(ids.tolist()):
        co, nor, _, dist = bvh.find_nearest(Vector(fitted[i]))
        d = (Vector(fitted[i]) - co).dot(nor)
        signed[k] = d; absd[k] = dist
    qs = [0, 1, 5, 25, 50, 75, 95, 99, 100]
    report = {
        "source": args.garment, "line": args.line, "phase": "diagnostic global registration only",
        "posedBones": {k: v["deg"] for k, v in posed_bones.items()},
        "kanadeSkinBounds": [kmin.tolist(), kmax.tolist()],
        "kanadeTrunkMedianY": kcenter[1].tolist(),
        "r7SkinBounds": [rmin.tolist(), rmax.tolist()],
        "registration": {"rotateZdeg": -90, "scale": float(scale), "shift": shift.tolist()},
        "garmentAll": {"vertices": nv, "triangles": len(gt)},
        "mainShell": {"triangles": int(sel.sum()), "vertices": int(len(main_vids)),
                      "sourceBounds": [p.min(0).tolist(), p.max(0).tolist()],
                      "fittedBounds": [fitted.min(0).tolist(), fitted.max(0).tolist()]},
        "distanceSample": {"samples": int(len(ids)), "step": int(step),
                           "signedPercentilesM": {str(q): float(np.percentile(signed, q)) for q in qs},
                           "absPercentilesM": {str(q): float(np.percentile(absd, q)) for q in qs},
                           "insideNegative": int((signed < 0).sum()), "insideFrac": float((signed < 0).mean()),
                           "insideLtMinus10mm": int((signed < -0.010).sum()),
                           "absLe5mm": int((absd <= 0.005).sum()), "absLe10mm": int((absd <= 0.010).sum()),
                           "absLe20mm": int((absd <= 0.020).sum()), "absGt50mm": int((absd > 0.05).sum())},
        "seconds": time.monotonic() - start,
    }
    (out / "clothing-fit-probe.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print("FIT_SUMMARY", json.dumps({"line": args.line, "scale": scale, "mainTris": report["mainShell"]["triangles"],
                                      "fittedBounds": report["mainShell"]["fittedBounds"],
                                      "signedP50": report["distanceSample"]["signedPercentilesM"]["50"],
                                      "signedP95": report["distanceSample"]["signedPercentilesM"]["95"],
                                      "insideFrac": report["distanceSample"]["insideFrac"],
                                      "absLe20mm": report["distanceSample"]["absLe20mm"],
                                      "absGt50mm": report["distanceSample"]["absGt50mm"]}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()

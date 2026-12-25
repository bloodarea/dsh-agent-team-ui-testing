"""Compare quad-recovered body against the original body-only copy (no saves)."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
import bmesh
import numpy as np


POSES = [("wristL_Z30", "腕.L", "Z", 30), ("elbowL_Z_m60", "ひじ.L", "Z", -60),
         ("elbowL_Z_m30", "ひじ.L", "Z", -30), ("kneeD_L_Z30", "ひざD.L", "Z", 30),
         ("hipD_L_Y30", "足D.L", "Y", 30), ("head_Z25", "頭", "Z", 25)]


def hbytes(a):
    return hashlib.sha256(a if isinstance(a, (bytes, bytearray)) else a.tobytes()).hexdigest()


def eval_world(obj):
    bpy.context.view_layer.update()
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    em = ev.to_mesh()
    co = np.empty(len(em.vertices) * 3, dtype=np.float32); em.vertices.foreach_get("co", co)
    mw = np.array(ev.matrix_world, dtype=np.float64)
    p = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]
    ev.to_mesh_clear()
    return p


def process(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
    me = obj.data
    nv, nf = len(me.vertices), len(me.polygons)
    co = np.empty(nv * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    totals = np.empty(nf, dtype=np.int32); me.polygons.foreach_get("loop_total", totals)
    vals, cnts = np.unique(totals, return_counts=True)
    faces = {str(k): int(v) for k, v in zip(vals, cnts)}
    raw_face_sizes = {int(k): int(v) for k, v in zip(vals, cnts)}
    # Raw edge adjacency / vertex degree from the saved mesh.
    bm = bmesh.new(); bm.from_mesh(me)
    efc = {}
    for e in bm.edges:
        k = len(e.link_faces); efc[k] = efc.get(k, 0) + 1
    val = {}
    for v in bm.verts:
        k = len(v.link_edges); val[k] = val.get(k, 0) + 1
    bm.free()
    # Raw connected vertex components through mesh edges.
    ne = len(me.edges); ed = np.empty(ne * 2, dtype=np.int32); me.edges.foreach_get("vertices", ed); ed = ed.reshape(-1, 2)
    parent = list(range(nv)); sz = [1] * nv
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    for a, b in ed.tolist():
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra; sz[ra] += sz[rb]
    comps = sorted((sz[i] for i in range(nv) if parent[i] == i), reverse=True)
    sk = []
    if me.shape_keys:
        for kb in me.shape_keys.key_blocks:
            a = np.empty(nv * 3, dtype=np.float32); kb.data.foreach_get("co", a)
            sk.append({"name": kb.name, "relative_key": kb.relative_key.name if kb.relative_key else None,
                       "value": float(kb.value), "sha256": hbytes(a)})
    # Stable aggregate of deform-group weights.
    gnames = [g.name for g in obj.vertex_groups]
    hw = hashlib.sha256()
    for v in me.vertices:
        for ge in sorted(v.groups, key=lambda x: x.group):
            hw.update(f"{v.index}:{ge.group}:{ge.weight:.9g}:".encode())
    report = {"path": path, "vertices": nv, "faces": nf, "faceSizes": faces,
              "edgeFaceCounts": {str(k): v for k, v in efc.items()},
              "vertexDegree": {str(k): v for k, v in sorted(val.items())},
              "rawConnectedComponents": len(comps), "largestRawComponents": comps[:8],
              "rawComponentSingleton": comps.count(1), "coordsSha256": hbytes(co),
              "shapeKeyCount": len(sk), "shapeKeyCoordsSha256": hbytes(np.array([k["sha256"] for k in sk], dtype="S64")) if sk else None,
              "shapeKeyNamesSha256": hbytes("\n".join(k["name"] for k in sk).encode()),
              "weightsSha256": hw.hexdigest(), "uvLayers": [u.name for u in me.uv_layers],
              "groupCount": len(obj.vertex_groups), "armature": arm.name,
              "modifiers": [m.type for m in obj.modifiers], "shapeKeys": sk}
    # Evaluated warm-deformed coords for comparison with quad candidate.
    posed = {"restCurrent": eval_world(obj)}
    for label, bone, axis, deg in POSES:
        pb = arm.pose.bones[bone]
        mode, old = pb.rotation_mode, pb.matrix_basis.copy()
        pb.rotation_mode = "XYZ"
        e = pb.rotation_euler.copy(); e[{"X": 0, "Y": 1, "Z": 2}[axis]] = math.radians(math.degrees(e[{"X": 0, "Y": 1, "Z": 2}[axis]]) + deg)
        pb.rotation_euler = e
        try:
            posed[label] = eval_world(obj)
        finally:
            pb.rotation_mode = mode; pb.matrix_basis = old
    return report, posed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--original", required=True)
    ap.add_argument("--quad", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    orig, op = process(args.original)
    quad, qp = process(args.quad)
    pose_cmp = {}
    for k in op:
        d = np.linalg.norm(op[k] - qp[k], axis=1)
        pose_cmp[k] = {"maxVertexDeltaM": float(d.max()), "meanVertexDeltaM": float(d.mean()),
                       "exactCount": int((d == 0).sum()), "vertices": int(len(d))}
    r = {"original": orig, "quad": quad, "poseComparison": pose_cmp,
         "shapeKeysPreserved": orig["shapeKeys"] == quad["shapeKeys"],
         "coordsPreserved": orig["coordsSha256"] == quad["coordsSha256"],
         "weightsPreserved": orig["weightsSha256"] == quad["weightsSha256"]}
    (out / "quad-v1-verify.json").write_text(json.dumps(r, indent=2, ensure_ascii=True), encoding="utf-8")
    print("QUAD_VERIFY", json.dumps({"beforeFaces": orig["faceSizes"], "afterFaces": quad["faceSizes"],
                                      "coordsPreserved": r["coordsPreserved"], "weightsPreserved": r["weightsPreserved"],
                                      "shapeKeysPreserved": r["shapeKeysPreserved"],
                                      "poseMaxDeltaM": {k: v["maxVertexDeltaM"] for k, v in pose_cmp.items()},
                                      "quadEdgeFaceCounts": quad["edgeFaceCounts"],
                                      "quadVertexDegree": quad["vertexDegree"],
                                      "rawComponents": quad["rawConnectedComponents"]}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()

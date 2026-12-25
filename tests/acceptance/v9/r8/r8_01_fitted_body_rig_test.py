"""R9 prep: put a fitted Kanade trunk back on an armature.

Opens the quad body candidate (read-only), sets the same X30 arm pose used for
the fit, applies that pose as the new rest pose, moves the armature into R7
space with the fitted global transform, adds the fitted mesh + exported 313
group weights and an armature modifier, and checks a small test bend.
"""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Matrix

ap = argparse.ArgumentParser()
ap.add_argument("--line", required=True)
ap.add_argument("--fit-dir", default="E:/DSH-R8-20261224/fit")
ap.add_argument("--out", required=True)
ap.add_argument("--views", default="front,three_quarter")
args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
fit_dir = Path(args.fit_dir)
info = json.loads((fit_dir / f"kanade_fitted_{args.line}.json").read_text(encoding="utf-8"))
arr = np.load(fit_dir / f"kanade_fitted_{args.line}.npz", allow_pickle=True)
V = arr["vertices"].astype(np.float32); T = arr["triangles"].astype(np.int32)
W = arr["weights"].astype(np.float32)
G = [str(x) for x in arr["weightGroupNames"].tolist()]

arm = bpy.data.objects["Kanade-Original-Skin-Base_arm"]
orig_arm_world = arm.matrix_world.copy()
# Clear any pose then set the same X30 arms-down pose as the fit export.
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
arm.data.pose_position = "POSE"
for name, sign in (("腕.L", 1.0), ("腕.R", -1.0)):
    pb = arm.pose.bones[name]; pb.rotation_mode = "XYZ"
    e = pb.rotation_euler.copy(); e[0] = sign * math.radians(30.0); pb.rotation_euler = e
bpy.context.view_layer.update()
pre = {n: [float(pb.head.x), float(pb.head.y), float(pb.head.z)] for n, pb in arm.pose.bones.items()}
# Apply pose as rest for the arms-down fitted mesh.
bpy.context.view_layer.objects.active = arm
arm.select_set(True)
bpy.ops.object.mode_set(mode="POSE")
bpy.ops.pose.armature_apply(selected=False)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.context.view_layer.update()
post = {n: [float(pb.head.x), float(pb.head.y), float(pb.head.z)] for n, pb in arm.pose.bones.items()}

# Global R7 mapping used by the fit export: Rz(+90) * scale s + shift.
s = float(info["scale"]); tx, ty, tz = [float(x) for x in info["shift"]]
M = Matrix.Translation((tx, ty, tz)) @ Matrix.Rotation(math.radians(90.0), 4, "Z") @ Matrix.Diagonal((s, s, s, 1.0))
arm.matrix_world = M @ orig_arm_world
bpy.context.view_layer.update()

# Hide original body mesh; only fitted trunk + armature are shown.
for ob in bpy.data.objects:
    if ob.type == "MESH":
        ob.hide_render = True
        ob.hide_set(True)

mesh = bpy.data.meshes.new("FittedRiggedBodyMesh")
mesh.vertices.add(len(V)); mesh.vertices.foreach_set("co", V.ravel())
mesh.loops.add(len(T) * 3); mesh.loops.foreach_set("vertex_index", T.ravel())
mesh.polygons.add(len(T)); mesh.polygons.foreach_set("loop_start", (np.arange(len(T), dtype=np.int32) * 3))
mesh.polygons.foreach_set("loop_total", np.full(len(T), 3, dtype=np.int32))
mesh.update(calc_edges=True)
body = bpy.data.objects.new("FittedRiggedBody", mesh); bpy.context.scene.collection.objects.link(body)
# Vertex groups and weights.
for gi, gname in enumerate(G):
    vg = body.vertex_groups.new(name=gname)
    col = W[:, gi]
    nz = np.nonzero(col > 1e-6)[0]
    for vi in nz.tolist():
        vg.add([vi], float(col[vi]), "REPLACE")
mod = body.modifiers.new("KanadeArmature", "ARMATURE"); mod.object = arm
for p in mesh.polygons:
    p.use_smooth = True
mat = bpy.data.materials.new("FittedBodyClay"); mat.use_nodes = True
bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
bsdf.inputs["Base Color"].default_value = (0.52, 0.54, 0.57, 1.0); bsdf.inputs["Roughness"].default_value = 0.62
mesh.materials.append(mat)
bpy.context.view_layer.update()

def evaluated_coords():
    dg = bpy.context.evaluated_depsgraph_get(); ev = body.evaluated_get(dg); em = ev.to_mesh()
    co = np.empty(len(em.vertices) * 3, dtype=np.float32); em.vertices.foreach_get("co", co)
    ev.to_mesh_clear()
    return co.reshape(-1, 3)

rest = evaluated_coords(); rest_err = np.linalg.norm(rest - V, axis=1)
# Small test bend at left elbow, then restore.
pb = arm.pose.bones["ひじ.L"]; pb.rotation_mode = "XYZ"; pb.rotation_euler = (0.0, 0.0, math.radians(25.0))
bpy.context.view_layer.update(); bent = evaluated_coords()
move = np.linalg.norm(bent - rest, axis=1)
pb.rotation_euler = (0.0, 0.0, 0.0); bpy.context.view_layer.update()
after = evaluated_coords(); restore_err = float(np.linalg.norm(after - rest, axis=1).max())

report = {"line": args.line, "armature": arm.name, "boneCount": len(arm.data.bones),
          "meshVertices": int(len(V)), "meshTriangles": int(len(T)), "vertexGroups": len(G),
          "restMaxError": float(rest_err.max()), "restMeanError": float(rest_err.mean()),
          "elbowTestMovedVertices": int((move > 1e-5).sum()), "elbowTestMaxDisplacement": float(move.max()),
          "afterRestoreMaxError": restore_err,
          "armatureWorldMatrix": [list(r) for r in arm.matrix_world],
          "wristBoneRestBeforeLocal": pre.get("腕.L"), "wristBoneRestAfterLocal": post.get("腕.L")}
bpy.ops.wm.save_as_mainfile(filepath=str(out), check_existing=False, compress=False)
(out.with_suffix(".json")).write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
print("RIG_TEST", json.dumps(report, ensure_ascii=True), flush=True)

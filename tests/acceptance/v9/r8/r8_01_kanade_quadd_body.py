"""Save an in-memory tri-to-quad recovery candidate from the Kanade body-only copy."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def face_sizes(mesh):
    t = np.empty(len(mesh.polygons), dtype=np.int32); mesh.polygons.foreach_get("loop_total", t)
    vals, cnts = np.unique(t, return_counts=True)
    return {str(k): int(v) for k, v in zip(vals, cnts)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", default="kanade_body_quad_v1.blend")
    ap.add_argument("--report", default="quad-v1.report.json")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    dst = out / args.name
    if dst.exists():
        raise RuntimeError("refusing to overwrite existing quad candidate")
    bpy.ops.wm.save_as_mainfile(filepath=str(dst))
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    me = obj.data
    before = {"vertices": len(me.vertices), "faces": len(me.polygons), "faceSizes": face_sizes(me),
              "shapeKeys": len(me.shape_keys.key_blocks) if me.shape_keys else 0,
              "groups": len(obj.vertex_groups), "uvs": [u.name for u in me.uv_layers]}
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    returned = list(bpy.ops.mesh.tris_convert_to_quads(face_threshold=0.9, shape_threshold=1.2))
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=str(dst))
    after = {"vertices": len(me.vertices), "faces": len(me.polygons), "faceSizes": face_sizes(me),
             "shapeKeys": len(me.shape_keys.key_blocks) if me.shape_keys else 0,
             "groups": len(obj.vertex_groups), "uvs": [u.name for u in me.uv_layers]}
    report = {"source": before, "returned": returned, "thresholds": [0.9, 1.2], "after": after,
              "output": str(dst), "outputSha256": sha256(dst),
              "sourceOfInput": bpy.data.filepath}
    (out / args.report).write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print("QUAD_CANDIDATE", json.dumps(report, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()

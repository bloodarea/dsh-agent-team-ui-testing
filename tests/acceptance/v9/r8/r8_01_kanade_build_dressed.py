"""Build a clean dressed working copy from the supplied Kanade package:
body/face internals + its own fitted school-uniform/shoe material subsets.

This does not overwrite the supplied file and keeps the original rig, weights,
shape keys and UVs. R7 garments are evaluated separately; this is the fallback
clean geometry path when those Tripo-derived shells fail the clay-structure check.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy
import bmesh
import numpy as np


BODY_FACE = {"Body", "Body2", "Head", "EyeWhite", "Eye", "HL", "facepart", "Teeth", "Tongue",
             "MouthInner", "HeadInner"}
# SeifukuTie is excluded: its rest geometry has 508 tris and a long narrow
# forward protrusion (y -0.289..-0.062) visible as needle-like streams in the
# neutral clay side view. The clean uniform body does not need it.
OUTFIT = {"SeifukuTop", "SeifukuBottom", "Shoe", "Shoe2", "HairFront", "HairBack"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    dst = out / "kanade_body_seifuku_hair_v3.blend"
    if dst.exists():
        raise RuntimeError("refusing to overwrite working copy")
    source = bpy.data.filepath
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]; me = obj.data
    mats = [s.material.name if s.material else "" for s in obj.material_slots]
    keep_slots = {i for i, n in enumerate(mats) if n in BODY_FACE or n in OUTFIT}
    before_faces, before_verts = len(me.polygons), len(me.vertices)
    bpy.ops.wm.save_as_mainfile(filepath=str(dst))
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    remove = [f for f in bm.faces if f.material_index not in keep_slots]
    expected_kept = len(bm.faces) - len(remove)
    bmesh.ops.delete(bm, geom=remove, context="FACES")
    bm.to_mesh(me); bm.free(); me.update(); bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=str(dst))
    # Count weight coverage on kept vertices.
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    gnames = [g.name for g in obj.vertex_groups]
    deform = {b.name for b in arm.data.bones if b.use_deform} if arm else set()
    zero = 0
    for v in me.vertices:
        if not any(ge.weight > 1e-7 and gnames[ge.group] in deform for ge in v.groups):
            zero += 1
    report = {"source": source, "output": str(dst), "sourceSha256": sha256(source),
              "outputSha256": sha256(dst), "keptMaterials": [mats[i] for i in sorted(keep_slots)],
              "before": {"vertices": before_verts, "faces": before_faces},
              "expectedKeptFaces": expected_kept,
              "after": {"vertices": len(me.vertices), "faces": len(me.polygons)},
              "shapeKeys": len(me.shape_keys.key_blocks) if me.shape_keys else 0,
              "vertexGroups": len(obj.vertex_groups), "uvLayers": [u.name for u in me.uv_layers],
              "zeroDeformWeightVertices": zero,
              "modifiers": [{"name": m.name, "type": m.type, "object": getattr(getattr(m, "object", None), "name", None)}
                            for m in obj.modifiers]}
    (out / "kanade_body_seifuku_hair_v3.report.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print("KANADE_DRESSED_SAVED", json.dumps(report, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()

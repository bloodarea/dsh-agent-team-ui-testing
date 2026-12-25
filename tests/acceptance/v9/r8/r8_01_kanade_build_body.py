"""Save a working body-only copy of the supplied Kanade base (never overwrites input).

Keeps original triangles, UVs, vertex groups, armature modifier and shape keys.
Only body/face material faces are retained; clothing, hair and accessory material
slots stay declared on the mesh but have no faces. The original file stays intact.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy
import bmesh
import numpy as np


KEEP = {"Body", "Body2", "Head", "EyeWhite", "Eye", "HL", "facepart", "Teeth", "Tongue",
        "MouthInner", "HeadInner"}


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
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if (out / "kanade_body_v1.blend").exists():
        raise RuntimeError("refusing to overwrite existing working copy")
    source = bpy.data.filepath
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]
    me = obj.data
    mats = [s.material.name if s.material else "" for s in obj.material_slots]
    keep_slots = {i for i, n in enumerate(mats) if n in KEEP}
    before_faces = len(me.polygons)
    before_verts = len(me.vertices)
    # Save first so subsequent mesh edits can only reach the new output path.
    dst = out / "kanade_body_v1.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(dst))
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    remove = [f for f in bm.faces if f.material_index not in keep_slots]
    kept = len(bm.faces) - len(remove)
    bmesh.ops.delete(bm, geom=remove, context="FACES")
    bm.to_mesh(me)
    bm.free()
    me.update()
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=str(dst))
    # Read back from the in-memory final object.
    report = {
        "source": source,
        "output": str(dst),
        "sourceSha256": sha256(source),
        "outputSha256": sha256(dst),
        "keepMaterialNames": [mats[i] for i in sorted(keep_slots)],
        "excludedMaterialNames": [mats[i] for i in range(len(mats)) if i not in keep_slots],
        "before": {"vertices": before_verts, "faces": before_faces},
        "expectedKeptFaces": kept,
        "after": {"vertices": len(me.vertices), "faces": len(me.polygons)},
        "shapeKeys": len(me.shape_keys.key_blocks) if me.shape_keys else 0,
        "vertexGroups": len(obj.vertex_groups),
        "uvLayers": [u.name for u in me.uv_layers],
        "modifiers": [{"name": m.name, "type": m.type, "object": getattr(getattr(m, "object", None), "name", None)}
                      for m in obj.modifiers],
        "armature": next((o.name for o in bpy.data.objects if o.type == "ARMATURE"),None),
    }
    (out / "kanade_body_v1.report.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print("KANADE_BODY_SAVED", json.dumps(report, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()

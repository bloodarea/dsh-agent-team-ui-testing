"""Read-only reopen check for saved R8 inspection candidate scenes."""
import json
from pathlib import Path
import bpy

objs = []
for o in bpy.data.objects:
    row = {"name": o.name, "type": o.type, "hide_render": bool(o.hide_render)}
    if o.type == "MESH":
        row.update(vertices=len(o.data.vertices), polygons=len(o.data.polygons),
                   materials=[m.name if m else None for m in o.data.materials],
                   custom_normals=bool(getattr(o.data, "has_custom_normals", False)))
    if o.type == "ARMATURE":
        row.update(bones=len(o.data.bones))
    objs.append(row)
rep = {"file": bpy.data.filepath, "objectCount": len(objs),
       "meshObjects": [r for r in objs if r["type"] == "MESH"],
       "armatures": [r for r in objs if r["type"] == "ARMATURE"],
       "lights": [r["name"] for r in objs if r["type"] == "LIGHT"],
       "cameras": [r["name"] for r in objs if r["type"] == "CAMERA"],
       "scene": {"engine": bpy.context.scene.render.engine,
                 "resolution": [bpy.context.scene.render.resolution_x, bpy.context.scene.render.resolution_y]}}
print("CANDIDATE_CHECK", json.dumps(rep, ensure_ascii=True), flush=True)

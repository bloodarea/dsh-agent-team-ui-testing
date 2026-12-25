"""Run in Blender with --background or a hidden/UI window; writes JSON evidence."""
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.."))
sys.path.insert(0, os.path.join(ROOT, "tools", "blender", "v9"))
import native_channel as nc

OPS = [
    "object.mode_set", "mesh.select_mode", "mesh.loop_multi_select",
    "mesh.bridge_edge_loops", "mesh.subdivide", "mesh.bevel",
    "mesh.extrude_region_move", "transform.translate", "sculpt.brush_stroke",
    "paint.image_paint", "uv.unwrap", "uv.pack_islands", "uv.seams_from_islands",
    "object.modifier_add", "node.add_node", "node.link_make", "node.links",
]
data = nc.env_info()
data["view_context_available"] = nc.view_context() is not None
data["temp_override_available"] = callable(getattr(nc.bpy.context, "temp_override", None))
view = nc.view_context()
data["view_context_shape"] = ({"area": view["area"].type, "region": view["region"].type,
                               "width": view["width"], "height": view["height"]}
                              if view else None)
data["view_temp_override_probe"] = nc.probe_operator("transform.translate", use_view=True)
# The shared GUI instance was supplied as a verified runtime fact in the task
# contract; this script does not launch or expose another GUI process.
data["shared_gui_reference"] = {
    "source": "task-provided shared live Blender observation",
    "background": False, "windows": 2, "has_view_3d": True,
    "temp_override": "not independently captured by this background probe",
}
data["operators"] = [nc.probe_operator(op, use_view=op in (
    "sculpt.brush_stroke", "paint.image_paint")) for op in OPS]
out = os.environ.get("R6_CONTEXT_OUT")
if not out:
    out = os.path.join(ROOT, "tests", "acceptance", "evidence", "v9", "r6", "r6-01", "context_probe.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=2, sort_keys=True)
print("R6_CONTEXT_PROBE=" + json.dumps(data, sort_keys=True))

"""Blender-hosted smoke and recovery receipt for native_channel."""
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.."))
sys.path.insert(0, os.path.join(ROOT, "tools", "blender", "v9"))
import bpy
import native_channel as nc

records = []
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
bpy.ops.mesh.primitive_cube_add()
obj = bpy.context.object
mesh_before = nc.snapshot_mesh(obj)
records.append(nc.call_operator("object.modifier_add", {"type": "BEVEL"}, obj=obj,
                                label="receipt_modifier_add"))
# Returning to the already active OBJECT mode finishes without changing the
# object signature, exposing FINISHED-without-effect handling.
records.append(nc.call_operator("object.mode_set", {"mode": "OBJECT"}, obj=obj,
                                label="finished_no_change_expected"))
# Bad property triggers an operator exception; no mesh mutation is expected.
records.append(nc.call_operator("object.modifier_add", {"type": "NOT_A_MODIFIER"},
                                obj=obj, label="bad_parameter_expected"))
post_failure = nc.state_signature(obj)
mesh_before = nc.snapshot_mesh(obj)
obj.data.vertices[0].co.x += 0.25
mesh_restored = nc.restore_mesh(mesh_before)
mesh_exact = nc.state_signature(obj) == mesh_before["signature"]

image = bpy.data.images.new("R6_unpacked_receipt", width=2, height=2, alpha=True, float_buffer=True)
image.pixels[:] = [0.2] * (2 * 2 * 4)
image_before = nc.snapshot_image(image)
image.pixels[0] = 0.9
image_restored = nc.restore_image(image_before)
image_exact = nc.image_signature(image) == image_before["signature"]

receipt = {"blender_version": bpy.app.version_string, "environment": nc.env_info(),
           "view_context_available": nc.view_context() is not None, "records": records,
           "failure_pre_equals_post": [r["pre"] == r["post"] for r in records if r["error"]],
           "mesh_restore": {"returned": mesh_restored, "exact": mesh_exact},
           "image_restore": {"returned": image_restored, "exact": image_exact},
           "post_failure_signature": post_failure}
out = os.environ.get("R6_RECEIPT_OUT") or os.path.join(
    ROOT, "tests", "acceptance", "evidence", "v9", "r6", "r6-01", "channel_receipt.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump(receipt, f, indent=2, sort_keys=True)
print("R6_CHANNEL_RECEIPT=" + json.dumps(receipt, sort_keys=True))

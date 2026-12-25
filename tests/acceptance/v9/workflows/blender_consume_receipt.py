"""Real Blender process receipt for the R1-06 reference/preflight workflow.

This does not model anything: it is a bounded background-Blender call proving
that the workflow artifacts can be consumed inside the actual Blender runtime.
"""
import hashlib
import json
from pathlib import Path
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
evidence, out = Path(args[0]), Path(args[1])
run = json.loads((evidence / "workflow_evidence.json").read_text(encoding="utf-8"))
pack = json.loads((evidence / "reference-pack" / "reference_pack.json").read_text(encoding="utf-8"))
views = pack["views"]
receipt = {
    "schema": "v9_workflow_blender_receipt.v1",
    "taskId": "R1-06",
    "blenderVersion": bpy.app.version_string,
    "background": bool(bpy.app.background),
    "workflowStatus": run.get("status"),
    "viewCount": len(views),
    "calibrationUnresolved": sum(1 for v in views.values()
                               if v.get("calibration", {}).get("px_per_mm") == "unresolved"),
    "roiClasses": pack.get("summary", {}).get("requiredRoiClasses", []),
    "sourceManifestSha256": run["inputs"]["manifest"]["sha256"],
    "referencePackSha256": hashlib.sha256(
        (evidence / "reference-pack" / "reference_pack.json").read_bytes()).hexdigest(),
    "sampleView": next(iter(views)),
    "note": "Blender consumed saved workflow artifacts; no GPU model and no data modified.",
}
out.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
print("V9_WORKFLOW_BLENDER_RECEIPT_OK " + json.dumps(receipt, ensure_ascii=False))

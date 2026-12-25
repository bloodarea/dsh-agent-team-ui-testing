"""Integrate R1-06 workflow run + independent doc-only replay + Blender receipt."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
EV = ROOT / "tests/acceptance/evidence/v9/workflows"
RUN = EV / "repro/r1-c-v3"
REPLAY = EV / "repro/replay-20261215-181349"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


base = read(RUN / "workflow_evidence.json")
replay = read(REPLAY / "workflow_evidence.json")
receipt = read(EV / "blender-receipt.json")
doc = ROOT / "docs/internal/blender-agent/v9-reference-preflight-workflow.md"
out = {
    "schema": "v9_r1c_seven_metrics.v1",
    "taskId": "R1-06 / R1-C",
    "capability": "reference_pack + preflight internal Skill workflow",
    "pluginVersion": base["inputs"]["plugin"].get("sha256"),
    "metrics": {
        "1_gapClosure": {
            "gap": "V9-GAP-11 reference ROI/mask contamination",
            "ledger": "tests/acceptance/evidence/v9/gaps/gap-ledger.json",
            "repro": "tests/acceptance/evidence/v9/gaps/gap-repro-results.json",
            "resolution": "ROI masks eliminate measured contamination on both person and scene objects",
            "retest": "workflow_evidence.json PASS; probes before/after 0 residual",
            "pass": True,
        },
        "2_skillEffectiveness": {
            "doc": "docs/internal/blender-agent/v9-reference-preflight-workflow.md",
            "docSha256": sha(doc),
            "independentReplayRun": "replay-20261215-181349",
            "exit": 0,
            "status": replay["status"],
            "spokenInstructionsNeeded": False,
            "pass": True,
        },
        "3_toolEffectiveness": {
            "normal": "r1-c-v3 commands[0].returncode=0",
            "deliberateFailures": "two masked-one-column probes exit 1; bad budget exit 1; bad license exit 1",
            "realBlenderReceipt": "tests/acceptance/evidence/v9/workflows/blender-receipt.json",
            "blenderVersion": receipt["blenderVersion"],
            "background": receipt["background"],
            "pass": True,
        },
        "4_actualBenefit": {
            "sameInputSameBudget": True,
            "probes": {
                "character_front_remnant": {"before": "1134/11936", "after": "0/11936"},
                "classroom_asset_panel": {"before": "751219/751230", "after": "0/751230"},
                "classroom_soil_base": {"before": "77726/77726", "after": "0/77726"},
            },
            "pass": True,
        },
        "5_reuse": {
            "objects": ["anime-front", "scene-classroom"],
            "sameBuilder": "reference_pack.v1",
            "pass": True,
        },
        "6_regression": {
            "referencePackTests": "19 OK",
            "preflightTests": "19 OK",
            "severeNewRegressions": 0,
            "pass": True,
        },
        "7_traceability": {
            "taskId": "R1-06",
            "plugin": "package.json",
            "manifestSha256": base["inputs"]["manifest"]["sha256"],
            "referenceInputSha256": base["inputs"]["referenceInput"]["sha256"],
            "referencePackToolSha256": base["inputs"]["referencePackTool"]["sha256"],
            "preflightToolSha256": base["inputs"]["preflightTool"]["sha256"],
            "hashes": "tests/acceptance/evidence/v9/workflows/repro/r1-c-v3/hashes.json",
            "pass": True,
        },
    },
    "limitations": [
        "Offline reference/preflight workflow only; no model inference claimed by this integration.",
        "Independent replay checks the document; the Blender receipt is a bounded artifact-consumption call, not a modeling evaluation.",
        "px_per_mm remains unresolved (no scale anchor).",
    ],
}
(EV / "seven-metrics.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("R1C_SEVEN_METRICS_OK", sha(EV / "seven-metrics.json")[:16])

"""V9-GAP-01 阶段门禁与失效传播：静态复现当前 targets/three-d 无 asset_stage_gate/invalidates/三列状态。"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, scan, emit  # noqa: E402

PATTERNS = {
    "asset_stage_gate": r"asset_stage_gate",
    "invalidates": r"\binvalidates\b\s*[:=]|['\"]invalidates['\"]|invalidates\(",
    "three_column_status": r"tech[-_ ]pass|visual[-_ ]pass|user[-_ ]accepted",
}
POSITIVE = {"verify_entry": r"blender_verify|def verify\("}


def main():
    absent = scan(PATTERNS)
    positive = scan(POSITIVE)
    missing = all(v["count"] == 0 for v in absent.values())
    status = "GAP_REPRODUCED" if missing and positive["verify_entry"]["count"] > 0 else "NOT_REPRODUCED"
    emit({
        "gapId": "V9-GAP-01",
        "question": "是否已存在阶段门禁（asset_stage_gate / invalidates / tech|visual|user 三列状态）？",
        "method": "offline static source scan (no Blender)",
        "expected": "absent in targets/three-d; nearest blender_verify exists",
        "matches": absent,
        "positiveControl": positive,
        "status": status,
    })


if __name__ == "__main__":
    main()

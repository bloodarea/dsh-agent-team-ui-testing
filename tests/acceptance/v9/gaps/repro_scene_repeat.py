"""V9-GAP-06 场景重复构件/面板映射：静态复现无构件库/参数化生成器，统计 30 条面板。"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, scan, emit  # noqa: E402

PATTERNS = {
    "asset_panel_mapping": r"assetPanel|asset_panel|panel_mapping|component_library",
    "scene_generator": r"seat_row|window_grid|stair_generator|repeated_component|parametric_component",
}
POSITIVE = {"gn_array": r"def grid_array|def curve_array|\bgrid_array\b"}


def main():
    absent = scan(PATTERNS)
    positive = scan(POSITIVE)
    man = json.loads((ROOT / "docs/internal/blender-agent/v9-input/manifest.json").read_text(encoding="utf-8"))
    labels = [lab for sc in man["scenes"].values() for lab in sc["assetPanel"]]
    comboish = [lab for lab in labels if ("与" in lab or "连体" in lab or lab == "单双杠")]
    emit({
        "gapId": "V9-GAP-06",
        "question": "是否有场景构件库/面板→模型映射/排座·窗格·楼梯参数化生成器？",
        "method": "offline static source scan + manifest count",
        "expected": "absent in targets/three-d; nearest gn.grid_array / modifier ARRAY exist",
        "matches": absent,
        "positiveControl": positive,
        "manifestPanelEntries": len(labels),
        "sceneCount": len(man["scenes"]),
        "comboLikeLabels": comboish,
        "comboLikeCount": len(comboish),
        "status": "GAP_REPRODUCED" if all(v["count"] == 0 for v in absent.values()) and positive["gn_array"]["count"] > 0 else "NOT_REPRODUCED",
    })


if __name__ == "__main__":
    main()

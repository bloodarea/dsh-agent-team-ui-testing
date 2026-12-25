"""V9-GAP-12 场景等轴测相机反解：静态复现无相机求解/等轴测拟合代码。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import scan, emit  # noqa: E402

PATTERNS = {
    "iso_camera_solve": r"iso[_-]?solve|solve_camera|isometric[_-]?camera|camera_from_reference",
}
POSITIVE = {"camera_ensure": r"camera\.ensure|iso_3_4"}


def main():
    absent = scan(PATTERNS)
    positive = scan(POSITIVE)
    emit({
        "gapId": "V9-GAP-12",
        "question": "是否能从参考图反解等轴测角度/相机（或提供多视角评审包机位链）？",
        "method": "offline static source scan (no Blender)",
        "expected": "absent iso camera solver; nearest camera.ensure / iso_3_4 view preset exist",
        "matches": absent,
        "positiveControl": positive,
        "status": "GAP_REPRODUCED" if all(v["count"] == 0 for v in absent.values()) and positive["camera_ensure"]["count"] > 0 else "NOT_REPRODUCED",
    })


if __name__ == "__main__":
    main()

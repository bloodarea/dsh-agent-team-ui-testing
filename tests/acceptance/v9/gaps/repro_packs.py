"""V9-GAP-04 参考包/评审包工件规范：静态复现无 reference_pack.v1 / review_pack.v1。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import scan, emit  # noqa: E402

PATTERNS = {
    "reference_pack": r"reference_pack",
    "review_pack": r"review_pack",
    "blind_review": r"blind[_-]?review|blind[_-]?score",
}
POSITIVE = {
    "reference_analyze": r"blender_reference_analyze",
    "capture_service": r"blender_capture",
}


def main():
    absent = scan(PATTERNS)
    positive = scan(POSITIVE)
    missing = all(v["count"] == 0 for v in absent.values())
    emit({
        "gapId": "V9-GAP-04",
        "question": "是否已有 reference_pack.v1 / review_pack.v1 规范（裁剪/坐标/哈希/固定机位/版本/盲评表）？",
        "method": "offline static source scan (no Blender)",
        "expected": "absent in targets/three-d; nearest blender_reference_analyze/blender_capture exist",
        "matches": absent,
        "positiveControl": positive,
        "status": "GAP_REPRODUCED" if missing and positive["reference_analyze"]["count"] > 0 else "NOT_REPRODUCED",
    })


if __name__ == "__main__":
    main()

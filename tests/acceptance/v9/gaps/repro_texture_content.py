"""V9-GAP-02 贴图内容四路探针：静态复现无 texture_content_report。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import scan, emit  # noqa: E402

PATTERNS = {
    "texture_content_report": r"texture_content_report",
    "four_route_stats": r"four[_-]?(route|way)|source[_-]?image.*bake|node[_-]?ref.*export",
    "empty_dark_check": r"near[_-]?black|empty_image_check",
}
POSITIVE = {"bake_entry": r"bake_maps|project_views_bake", "texture_module": r"texture\.py"}


def main():
    absent = scan(PATTERNS)
    positive = scan(POSITIVE)
    missing = all(v["count"] == 0 for v in absent.values())
    emit({
        "gapId": "V9-GAP-02",
        "question": "是否已有源图/内存烘焙/节点引用/导出解码四路统计与空图近黑图失败门？",
        "method": "offline static source scan (no Blender)",
        "expected": "absent texture_content_report; nearest bake_maps/project_views_bake exist",
        "matches": absent,
        "positiveControl": positive,
        "status": "GAP_REPRODUCED" if missing and positive["bake_entry"]["count"] > 0 else "NOT_REPRODUCED",
    })


if __name__ == "__main__":
    main()

"""V9-GAP-03 形变/可见穿插探针：静态复现无 deformation_probe / 可见遮挡分类。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import scan, emit  # noqa: E402

PATTERNS = {
    "deformation_probe": r"deformation_probe",
    "visible_occlusion_class": r"visible[_-]?occl|occlu[s]?ion[_-]?class",
    "pose_set": r"pose_set|pose_set_probe",
}
POSITIVE = {
    "bvh_entry": r"bvh_between_meshes|bvh_intersection_report",
    "pose_entry": r"sample_pose_frames|set_pose_bone_rotation",
    "self_intersection_nearest": r"self_intersection_report",
}


def main():
    absent = scan(PATTERNS)
    positive = scan(POSITIVE)
    missing = all(v["count"] == 0 for v in absent.values())
    emit({
        "gapId": "V9-GAP-03",
        "question": "是否已有形变探针：姿势集/关节角度/可见遮挡分类/跨部件与自身相交分开？",
        "method": "offline static source scan (no Blender)",
        "expected": "absent deformation_probe; nearest bvh_between_meshes / sample_pose_frames exist",
        "matches": absent,
        "positiveControl": positive,
        "status": "GAP_REPRODUCED" if missing and positive["bvh_entry"]["count"] > 0 else "NOT_REPRODUCED",
    })


if __name__ == "__main__":
    main()

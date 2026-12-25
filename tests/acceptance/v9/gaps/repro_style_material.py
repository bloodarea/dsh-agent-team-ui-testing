"""V9-GAP-07/08/09/10：写实身份、二次元风格、服装层次、材质分层的源码缺口复现。"""
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import scan, emit  # noqa: E402

CASES = {
    "face": {
        "gapId": "V9-GAP-07",
        "question": "是否有自动人脸标志点/五官眼镜刘海身份检测与还原？",
        "absent": {"face_landmark": r"face_ratio|face[_-]?landmark|face[_-]?detect", "glasses": r"glasses|eyewear"},
        "positive": {"humanoid": r"humanoid_blockout", "pbr_skin": r"pbr_skin"},
    },
    "anime": {
        "gapId": "V9-GAP-08",
        "question": "是否有动漫脸/眼型/虹膜/刘海分束、发束发片、NPR/toon 着色流水线？",
        "absent": {"anime_pipeline": r"\banime\b|anime_", "toon_npr": r"toon|cel_shader|\bnpr\b", "hair_cards": r"hair_card|hair_groom"},
        "positive": {"pbr": r"def pbr_", "material_presets": r"material\.preset"},
    },
    "garment": {
        "gapId": "V9-GAP-09",
        "question": "是否有服装分层/遮挡下身体反推能力？",
        "absent": {"garment_layer": r"garment_layer|layer_garment|occluded_body|body_under_cloth"},
        "positive": {"garment_shell": r"create_garment_shell", "occlusion": r"build_occluded_vertex_group"},
    },
    "material": {
        "gapId": "V9-GAP-10",
        "question": "是否有皮肤/针织/牛仔/皮革/金属分层材质与贴图绘制？",
        "absent": {"texture_paint": r"texture_paint|paint_texture", "fabric_detail": r"knit|denim|leather_pattern|embroidery"},
        "positive": {"pbr_skin": r"pbr_skin", "image_tex": r"from_image_texture"},
    },
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", choices=sorted(CASES), required=True)
    a = ap.parse_args()
    c = CASES[a.case]
    absent = scan(c["absent"])
    positive = scan(c["positive"])
    missing = all(v["count"] == 0 for v in absent.values())
    emit({
        "gapId": c["gapId"],
        "case": a.case,
        "question": c["question"],
        "method": "offline static source scan (no Blender)",
        "expected": "targeted symbols absent; nearest PBR/garment shells exist",
        "matches": absent,
        "positiveControl": positive,
        "status": "GAP_REPRODUCED" if missing and any(v["count"] > 0 for v in positive.values()) else "NOT_REPRODUCED",
    })


if __name__ == "__main__":
    main()

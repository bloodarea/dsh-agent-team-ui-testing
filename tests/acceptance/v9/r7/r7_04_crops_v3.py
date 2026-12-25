"""R7-04 v3 review crops (third re-issue).

Crops the regions the v3 review record refers to, at 2x/4x nearest-neighbour so
pixel structure is judgeable rather than guessed from a downscaled frame.

v3 exists because the anime merged asset was rebuilt again (sha 0cfcd837...):
the body hair shell was separated from the skirt shell, the O-05 collar band
faces were reprojected onto the white texel block, and the hair-root ring was
pushed in 0.5 mm. This script re-derives every crop that the review leans on and
adds the O-05 before/after pair, because the O-05 verdict is the one thing that
this round has to re-decide on the picture rather than on the upstream report.

Leaves everything else (realistic line) untouched - the realistic captures are
byte-identical to v2 and their crops are not regenerated here.

Usage:
  python -B tests/acceptance/v9/r7/r7_04_crops_v3.py
"""
import json
from pathlib import Path

from PIL import Image, ImageDraw

EV = Path(__file__).resolve().parents[2] / "evidence" / "v9" / "r7" / "r7-04"
OUT = EV / "review-crops"
ANIME = EV / "assembled" / "anime"
SUPERSEDED = ANIME / "_superseded_before_O05fix"

# (source path, crop box in image px, output name, note)
CROPS = [
    (ANIME / "anime_neck_closeup_tex.png", (180, 650, 860, 800),
     "O-05_v3_collar_band_2x",
     "O-05 re-check on the v3 asset: the jaw->collar band. The dark red-brown "
     "serrated strip along the top edge of the white frill is STILL PRESENT, "
     "so O-05 is not fixed by the 541-face reprojection."),
    (ANIME / "anime_neck_closeup_clay.png", (180, 650, 860, 800),
     "O-05_v3_collar_band_clay_2x",
     "O-05 reverse control: the clay pass of the same camera has NO dark band "
     "and the frill is continuous, so the strip is not a hole/open seam."),
    (ANIME / "anime_neck_closeup_clay.png", (400, 880, 620, 1024),
     "O-06_brooch_tears_clay_4x",
     "O-06 (new in v3): torn/sharded geometry at the sunflower brooch and the "
     "frill ruffle above it. Visible only in the clay pass, so it is GEOMETRY, "
     "not texture. Measured: strong-edge pixels 102 -> 177 in this box."),
    (ANIME / "anime_neck_closeup_tex.png", (400, 880, 620, 1024),
     "O-06_brooch_tears_tex_4x",
     "O-06 in the textured pass: the same shards show as pale flat tabs over "
     "the orange petals."),
    (ANIME / "anime_face_closeup_tex.png", (330, 660, 760, 920),
     "anime_sternum_v3_2x",
     "O-01 AFTER (v3 asset): chest is still intact - white dress + sunflower "
     "brooch + black-gold bodice. No star-fan, no hole, no stain."),
    # --- crops that v2 produced from the anime images; the anime images have
    # --- since been re-captured, so these must be re-derived or they go stale
    (ANIME / "anime_neck_closeup_clay.png", (330, 470, 700, 720),
     "anime_neck_crease_2x",
     "D01: vertical centerline crease down the neck (re-cut from the v3 clay "
     "pass; same box as v2 so the crease is comparable across re-issues)."),
    (ANIME / "anime_face_closeup_tex.png", (330, 660, 760, 920),
     "anime_sternum_AFTER_2x",
     "O-01 AFTER, same box as BEFORE: chest intact - white dress, sunflower "
     "brooch, black-gold bodice. Re-cut from v3."),
    (ANIME / "anime_back_tex.png", (420, 140, 640, 290),
     "anime_neck_back_probe_4x",
     "O-04 coverage probe: back-of-head hairline at 4x, from the v3 back view. "
     "Shows whether the nape is reviewable from this harness at all."),
]

rec = {
    "schema": "r7-04-review-crops/v3",
    "taskId": "R7-04",
    "asset": "anime v3",
    "blendSha256": "0cfcd8377cc813d0afc50f0f3ee04b9a22f7a4d790e9f41bc6ec3525e5adc696",
    "supersededBlendSha256": "28f31ef0cec73dea6ca636f7460723af0e4380fb72813add4cdff47a074e1134",
    "crops": [],
}
OUT.mkdir(parents=True, exist_ok=True)


def save_crop(src, box, name, note, scale):
    im = Image.open(src).convert("RGB")
    c = im.crop(box)
    c = c.resize((c.width * scale, c.height * scale), Image.NEAREST)
    dst = OUT / (name + ".png")
    c.save(dst)
    rec["crops"].append({
        "file": dst.name,
        "source": str(Path(src).relative_to(EV.parents[3])).replace("\\", "/")
                  if False else str(src),
        "cropBoxPx": list(box),
        "scale": scale,
        "sizePx": [c.width, c.height],
        "note": note,
    })
    return c


for src, box, name, note in CROPS:
    if name is None:
        continue
    scale = 4 if name.endswith("_4x") else 2
    c = save_crop(src, box, name, note, scale)
    print("wrote", name, c.size)


# --- O-05 before/after: identical box AND zoom across the two assets -----
O05_BOX = (180, 650, 860, 800)
before_src = SUPERSEDED / "anime_neck_closeup_tex.png"
if before_src.exists():
    b = Image.open(before_src).convert("RGB").crop(O05_BOX)
    b = b.resize((b.width * 2, b.height * 2), Image.NEAREST)
    a = Image.open(OUT / "O-05_v3_collar_band_2x.png").convert("RGB")
    pad, lh = 14, 34
    W = b.width + a.width + pad * 3
    H = max(b.height, a.height) + lh + pad * 2
    comp = Image.new("RGB", (W, H), (24, 24, 28))
    comp.paste(b, (pad, lh + pad))
    comp.paste(a, (pad * 2 + b.width, lh + pad))
    d = ImageDraw.Draw(comp)
    d.text((pad, 12), "BEFORE v2 28f31ef0  O-05 dark band",
           fill=(255, 190, 90))
    d.text((pad * 2 + b.width, 12), "AFTER v3 0cfcd837  band STILL THERE",
           fill=(255, 120, 120))
    dst = OUT / "O-05_before_after_2x.png"
    comp.save(dst)
    rec["o05_comparison"] = {
        "file": dst.name,
        "cropBoxPx": list(O05_BOX),
        "scale": 2,
        "sizePx": [comp.width, comp.height],
        "beforeBlendSha256": rec["supersededBlendSha256"],
        "afterBlendSha256": rec["blendSha256"],
        "note": ("Same crop box and same zoom on both assets. The dark "
                 "red-brown serrated strip is present in BOTH, i.e. the v3 "
                 "rework did not remove O-05."),
    }
    print("wrote", dst.name, comp.size)
else:
    print("WARN: no v2 neck tex at", before_src)

# --- O-06 before/after (clay, geometry only) ------------------------------
O06_BOX = (400, 880, 620, 1024)
before_clay = SUPERSEDED / "anime_neck_closeup_clay.png"
if before_clay.exists():
    b = Image.open(before_clay).convert("RGB").crop(O06_BOX)
    b = b.resize((b.width * 4, b.height * 4), Image.NEAREST)
    a = Image.open(OUT / "O-06_brooch_tears_clay_4x.png").convert("RGB")
    pad, lh = 14, 34
    W = b.width + a.width + pad * 3
    H = max(b.height, a.height) + lh + pad * 2
    comp = Image.new("RGB", (W, H), (24, 24, 28))
    comp.paste(b, (pad, lh + pad))
    comp.paste(a, (pad * 2 + b.width, lh + pad))
    d = ImageDraw.Draw(comp)
    d.text((pad, 12), "BEFORE v2 28f31ef0  brooch (clay 4x)",
           fill=(255, 190, 90))
    d.text((pad * 2 + b.width, 12), "AFTER v3 0cfcd837  torn shards",
           fill=(255, 120, 120))
    dst = OUT / "O-06_brooch_before_after_4x.png"
    comp.save(dst)
    rec["o06_comparison"] = {
        "file": dst.name,
        "cropBoxPx": list(O06_BOX),
        "scale": 4,
        "sizePx": [comp.width, comp.height],
        "beforeBlendSha256": rec["supersededBlendSha256"],
        "afterBlendSha256": rec["blendSha256"],
        "note": ("Clay pass on both sides, so this is geometry only. v3 shows "
                 "additional torn shards on the brooch petals and on the "
                 "ruffle above it."),
    }
    print("wrote", dst.name, comp.size)

(OUT / "crops.v3.json").write_text(
    json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("ok")

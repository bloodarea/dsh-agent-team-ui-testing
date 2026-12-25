"""R7-04 close-inspection crops.

Crops the specific regions the review record refers to, at 2x nearest-neighbour
so the pixel structure (blockiness, serration, staining) is actually judgeable
rather than guessed from a downscaled full frame.

Also builds the O-01 before/after pair + side-by-side composite, because O-01
("torn chest: star-fan + hole + stains") was found by this harness and then
fixed upstream by R7-01 - the re-issue must be able to show that.

Usage:
  python -B tests/acceptance/v9/r7/r7_04_crops.py
Writes PNG crops under evidence/v9/r7/r7-04/review-crops/.
"""
import json
from pathlib import Path

from PIL import Image, ImageDraw

EV = Path(__file__).resolve().parents[2] / "evidence" / "v9" / "r7" / "r7-04"
OUT = EV / "review-crops"
ANIME = EV / "assembled" / "anime"
BEFORE = ANIME / "_superseded_before_O01fix"

# (source image, crop box in image px, output name, note)
CROPS = [
    ("assembled/realistic/realistic_face_closeup_tex.png", (500, 30, 830, 700),
     "realistic_white_streak_2x",
     "D02: white/silver highlight streak, root to mid-length, on the "
     "character's right side (image right)."),
    ("assembled/realistic/realistic_neck_closeup_clay.png", (150, 760, 900, 960),
     "realistic_neck_seam_2x",
     "D01: the chin->collar band. Skin is continuous; the hard serrated ledge "
     "is the garment collar top rim."),
    ("assembled/anime/anime_neck_closeup_clay.png", (330, 470, 700, 720),
     "anime_neck_crease_2x",
     "D01: vertical centerline crease down the neck on the anime asset."),
    ("assembled/anime/anime_face_closeup_tex.png", (330, 660, 760, 920),
     "anime_sternum_AFTER_2x",
     "O-01 AFTER (new asset): chest restored - intact white dress, sunflower "
     "brooch, black-gold bodice."),
]

# O-01 before/after: same box, same zoom, so the pair is directly comparable.
O01_BOX = (330, 660, 760, 920)

rec = {"schema": "r7-04-review-crops/v2", "taskId": "R7-04", "crops": []}
OUT.mkdir(parents=True, exist_ok=True)


def save_crop(src, box, name, note, source_rel):
    im = Image.open(src).convert("RGB")
    c = im.crop(box)
    c = c.resize((c.width * 2, c.height * 2), Image.NEAREST)
    dst = OUT / (name + ".png")
    c.save(dst)
    rec["crops"].append({
        "file": dst.name,
        "source": source_rel,
        "cropBoxPx": list(box),
        "scale": 2,
        "sizePx": [c.width, c.height],
        "note": note,
    })
    return c


for rel, box, name, note in CROPS:
    c = save_crop(EV / rel, box, name, note,
                  "tests/acceptance/evidence/v9/r7/r7-04/" + rel)
    print("wrote", name, c.size)

# --- Can this harness see the NAPE (neck_back_hair_seam) at all? ---------
# neck_closeup is az=90 (front) only, so the nape is out of its reach. The
# question is whether the back full-body view shows it: the head is only
# ~130 px wide there, so this crops the back-of-head hairline at 4x to decide
# honestly whether the low-magnification view can support a claim.
im = Image.open(ANIME / "anime_back_tex.png").convert("RGB")
nb_box = (420, 140, 640, 290)
c = im.crop(nb_box)
c = c.resize((c.width * 4, c.height * 4), Image.NEAREST)
nb_dst = OUT / "anime_neck_back_probe_4x.png"
c.save(nb_dst)
rec["crops"].append({
    "file": nb_dst.name,
    "source": "tests/acceptance/evidence/v9/r7/r7-04/assembled/anime/anime_back_tex.png",
    "cropBoxPx": list(nb_box),
    "scale": 4,
    "sizePx": [c.width, c.height],
    "note": "Coverage probe for neck_back_hair_seam: back full-body view, "
            "back-of-head hairline, 4x. Decides whether the nape is "
            "reviewable from this harness at all.",
})
print("wrote", nb_dst.name, c.size)

# --- O-01 before/after pair + composite ---------------------------------
before_src = BEFORE / "anime_face_closeup_tex.BEFORE.png"
if before_src.exists():
    b = save_crop(before_src, O01_BOX, "anime_sternum_BEFORE_2x",
                  "O-01 BEFORE (superseded asset): star-fan + torn hole revealing "
                  "dark red-brown underlayer + brown stains + comb-toothed rim.",
                  "tests/acceptance/evidence/v9/r7/r7-04/assembled/anime/"
                  "_superseded_before_O01fix/anime_face_closeup_tex.BEFORE.png")
    a = Image.open(OUT / "anime_sternum_AFTER_2x.png").convert("RGB")
    pad, label_h = 12, 34
    W = b.width + a.width + pad * 3
    H = max(b.height, a.height) + label_h + pad * 2
    comp = Image.new("RGB", (W, H), (24, 24, 28))
    comp.paste(b, (pad, label_h + pad))
    comp.paste(a, (pad * 2 + b.width, label_h + pad))
    d = ImageDraw.Draw(comp)
    d.text((pad, 10), "BEFORE  O-01 torn chest", fill=(255, 190, 90))
    d.text((pad * 2 + b.width, 10), "AFTER  O-01 fixed", fill=(140, 235, 140))
    dst = OUT / "O-01_before_after_2x.png"
    comp.save(dst)
    rec["o01_comparison"] = {
        "file": dst.name,
        "cropBoxPx": list(O01_BOX),
        "scale": 2,
        "sizePx": [comp.width, comp.height],
        "beforeBlendSha256": "84394e2fab9dc15b9bcb6e45c407477c36bf337c677dfa4d9171417e801ede40",
        "afterBlendSha256": "28f31ef0cec73dea6ca636f7460723af0e4380fb72813add4cdff47a074e1134",
        "note": "Identical crop box and zoom on both assets, so the chest "
                "geometry/texture is directly comparable.",
    }
    print("wrote", dst.name, comp.size)
else:
    print("WARN: no before image at", before_src)

(OUT / "crops.json").write_text(
    json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("ok")

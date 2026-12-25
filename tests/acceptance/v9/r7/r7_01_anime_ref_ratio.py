"""R7-01 anime: measure the anime reference head-body ratio from the 2D four-view crops.

Reference source (read-only): docs/internal/blender-agent/v9-input/crops/character_{front,side}.png
derived from v9-input/02ed8468-7f56-4600-95cd-cad236c14bc2.webp (2720x1530 anime four-view).
Crop boxes and SHA-256 are in v9-input/manifest.json.

Pre-registered definition
-------------------------
  y_hair_top : first silhouette row of the character (top of the hair mass)
  y_feet     : last silhouette row of the character (boot sole)
  y_chin     : bottom row of the *face skin* connected component (the component that
               contains the face centre column and the nose), i.e. where the jaw ends
  head height H = y_chin - y_hair_top
  total height T = y_feet - y_hair_top
  head-body ratio = H / T

The silhouette is measured inside a central column band that excludes the neighbouring
view / accessory panel that bleeds into the crop's left edge.
"""
import json
import sys
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image

CROPS = {
    "front": ("docs/internal/blender-agent/v9-input/crops/character_front.png", (150, 500)),
    "side": ("docs/internal/blender-agent/v9-input/crops/character_side.png", (150, 470)),
}
BG = np.array([215, 219, 222])


def components(mask, min_size=200):
    """4-connected component labelling (row-major, deterministic)."""
    h, w = mask.shape
    lab = np.zeros((h, w), np.int32)
    cur = 0
    out = []
    for y in range(h):
        row = mask[y]
        for x in np.where(row)[0]:
            if lab[y, x]:
                continue
            cur += 1
            q = deque([(y, x)])
            lab[y, x] = cur
            pix = []
            while q:
                cy, cx = q.popleft()
                pix.append((cy, cx))
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not lab[ny, nx]:
                        lab[ny, nx] = cur
                        q.append((ny, nx))
            if len(pix) >= min_size:
                arr = np.array(pix)
                out.append({"id": cur, "n": len(pix),
                            "y": [int(arr[:, 0].min()), int(arr[:, 0].max())],
                            "x": [int(arr[:, 1].min()), int(arr[:, 1].max())]})
    return lab, out


def measure(path, band):
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(np.int32)
    h, w, _ = a.shape
    x0, x1 = band
    fg = np.abs(a - BG).sum(axis=2) > 30
    fg[:, :x0] = False
    fg[:, x1:] = False
    rows = np.where(fg.any(axis=1))[0]
    y_top, y_bot = int(rows.min()), int(rows.max())
    T = y_bot - y_top

    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    # face skin: bright warm, low chroma (avoid saturated orange hair)
    skin = fg & (r > 205) & (g > 175) & (b > 155) & ((r - b) > 18) & ((r - b) < 75) & ((r - g) < 40) & ((g - b) < 30)
    skin[:, :x0] = False
    skin[:, x1:] = False
    # only search the upper 30% of the figure for the face blob
    lim = y_top + int(0.30 * T)
    skin[lim:] = False
    lab, comps = components(skin, min_size=400)
    comps.sort(key=lambda c: -c["n"])
    face = None
    # face blob: contains the face centre column near the silhouette centre and lies high
    cx = (np.where(fg[y_top:y_top + int(0.10 * T)].any(axis=0))[0])
    cxc = int((cx.min() + cx.max()) / 2)
    for c in comps:
        if c["x"][0] - 40 <= cxc <= c["x"][1] + 40 and c["y"][0] < y_top + int(0.20 * T):
            face = c
            break
    out = {
        "file": path, "image": [w, h], "column_band": [x0, x1],
        "silhouette": {"y_top": y_top, "y_bottom": y_bot, "height_px": T},
        "skin_components_top5": comps[:5],
        "face_component": face,
    }
    if face is None:
        out["head_body_ratio"] = None
        return out
    y_chin = face["y"][1]
    H = y_chin - y_top
    out.update({"y_chin": y_chin, "head_height_px": H,
                "head_body_ratio": round(H / T, 5), "heads_tall": round(T / H, 3)})
    return out


views = {}
for name, (p, band) in CROPS.items():
    o = measure(p, band)
    views[name] = o
    print("==", name, json.dumps(o, ensure_ascii=False)[:1200])
    print()

res = {
    "schema": "r7-01-anime-ref-ratio.v1",
    "reference_source": "docs/internal/blender-agent/v9-input/crops/character_{front,side}.png "
                         "(from v9-input/02ed8468-7f56-4600-95cd-cad236c14bc2.webp, manifest.json)",
    "definition": "H = y_chin - y_hair_top (face-skin component bottom) ; T = y_feet - y_hair_top ; ratio = H/T",
    "views": views,
    "primary_view": "front",
    "primary_ratio": views["front"]["head_body_ratio"],
    "note": "back view has no visible face skin (hair covers the face); it is measured for silhouette only.",
}
d = Path("tests/acceptance/evidence/v9/r7/r7-01/anime")
d.mkdir(parents=True, exist_ok=True)
(d / "ref-ratio.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print("WROTE", d / "ref-ratio.json")
sys.stdout.flush()

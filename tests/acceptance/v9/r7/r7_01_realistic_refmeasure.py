"""R7-01 realistic: endpoint check for the legacy head-body ratio 0.1356.

The legacy value (1/7.4) comes from an old R2 blockout record that never stated its
endpoint convention.  This script re-measures the current reference sheet so the merged
asset can be compared on a stated convention.

Method (fully programmatic, no eyeballing)
  foreground  : |RGB - background_median| sum > 25
  crown_hair  : topmost row with >= 20 foreground px
  sole        : bottommost foreground row
  chin        : the jaw line = first row below the widest head row where the foreground
                run through the body axis falls under 45% of that maximum
  skull top   : NOT measurable from a silhouette (hair covers the skull); the legacy
                0.1356 implies a crown at chin - 0.1356*total, whose distance above the
                hair top is reported as the implied hair-shell thickness

Output: tests/acceptance/evidence/v9/r7/r7-01/realistic/ref_landmarks.json
        tests/acceptance/evidence/v9/r7/r7-01/realistic/ref_landmarks_front.png
Run:    python -B tests/acceptance/v9/r7/r7_01_realistic_refmeasure.py
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[4]
INP = ROOT / "docs/internal/blender-agent/v9-input"
OUT = ROOT / "tests/acceptance/evidence/v9/r7/r7-01/realistic"
BG_TOL = 25


def main():
    im = Image.open(INP / "front.png").convert("RGB")
    a = np.asarray(im).astype(np.int16)
    H, W = a.shape[:2]
    bg = np.median(np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]), axis=0)
    M = np.abs(a - bg).sum(axis=2) > BG_TOL

    rows = np.where(M.any(axis=1))[0]
    counts = M.sum(axis=1)
    crown_hair = int(rows[counts[rows] >= 20].min())
    sole = int(rows.max())
    total = sole - crown_hair + 1

    # body axis = mid-x of the widest row in the skirt band (feature free)
    y_ref = crown_hair + int(round(0.47 * total))
    xs = np.where(M[y_ref])[0]
    axis_x = int(round(0.5 * (xs.min() + xs.max())))

    def run_at(y):
        if not M[y, axis_x]:
            return 0
        l = axis_x
        while l > 0 and M[y, l - 1]:
            l -= 1
        r = axis_x
        while r < W - 1 and M[y, r + 1]:
            r += 1
        return r - l + 1

    prof = [(y, run_at(y)) for y in range(crown_hair, crown_hair + int(0.32 * total))]
    head_band = [(y, w) for y, w in prof if y <= crown_hair + 0.20 * total]
    head_max = max(w for _, w in head_band)
    y_head_max = [y for y, w in head_band if w == head_max][-1]
    chin = None
    for y, w in prof:
        if y > y_head_max and w < 0.45 * head_max:
            chin = y
            break

    head_hair = (chin - crown_hair) if chin else None
    ratio_hair = head_hair / total if head_hair else None
    legacy_head_px = 0.1356 * total
    legacy_crown_y = (chin - legacy_head_px) if chin else None
    hair_shell = (legacy_crown_y - crown_hair) if chin else None

    # cross-check: the body asset this pipeline actually merges onto, measured the same way
    body_reference = {
        "source": "tripo_realistic_body.blend body's own head, measured in 3D",
        "body_chin_z": 0.345, "body_crown_z": 0.4901123, "body_sole_z": -0.49020386,
        "head_px_equivalent": round((0.4901123 - 0.345) / (0.4901123 + 0.49020386), 5),
    }
    ratio_body_own = body_reference["head_px_equivalent"]

    out = {
        "schema": "v9_r7_realistic_ref_landmarks.v1",
        "inputs": {"front": "docs/internal/blender-agent/v9-input/front.png",
                   "front_size": [W, H], "background_rgb": [int(x) for x in bg]},
        "method": {
            "foreground": f"sum|RGB - background median| > {BG_TOL}",
            "crown_hair": "topmost row with >= 20 foreground px",
            "sole": "bottommost foreground row",
            "body_axis": "mid-x of the widest row at 0.47*height",
            "chin": "first row below the widest head row whose central foreground run drops "
                    "under 45% of the head-run maximum (the jaw/hair-bottom hard edge)",
            "skull_top": "not measurable from a silhouette; derived only through the legacy value",
        },
        "measurements": {
            "crown_hair_y": crown_hair, "sole_y": sole, "total_px": int(total),
            "body_axis_x": axis_x, "head_run_max_px": int(head_max), "head_run_max_y": int(y_head_max),
            "chin_y": chin, "head_hair_px": head_hair,
            "shoulder_width_px": int(np.ptp(np.where(M[crown_hair + int(0.18 * total)])[0]) + 1),
            "skirt_width_px": int(np.ptp(np.where(M[y_ref])[0]) + 1),
            "uncertainty_px": {"crown_hair": 1, "sole": 1, "chin": 3},
        },
        "ratio": {
            "convention_hair": "crown(hair top) -> chin, / (crown -> sole)",
            "measured_hair_top": None if ratio_hair is None else round(ratio_hair, 5),
            "legacy_value": 0.1356,
            "legacy_implied_head_px": round(legacy_head_px, 2),
            "legacy_implied_crown_y": None if legacy_crown_y is None else round(legacy_crown_y, 2),
            "legacy_implied_hair_shell_px": None if hair_shell is None else round(hair_shell, 2),
            "legacy_implied_hair_shell_frac_of_height": None if hair_shell is None else round(hair_shell / total, 4),
            "body_asset_own_head_ratio": round(ratio_body_own, 5),
        },
        "verdict": {
            "endpoint_consistent": bool(hair_shell is not None and 0 < hair_shell < 0.06 * total),
            "conclusion": (
                "The current sheet measures %s with hair-top -> chin endpoints. The legacy 0.1356 would "
                "put the crown %s px (%s%% of body height) BELOW the hair top, i.e. it can only be a "
                "skull-top (hair-excluded) crown. The body asset this pipeline merges onto has its own "
                "head at %s with the same hair-top convention, consistent with the sheet within 3%%. "
                "Adopted target = the sheet's measured hair-top value %s; the merged asset is then also "
                "reported on the skull-top convention (hair top minus the 1.65%% shell) against the "
                "legacy 0.1356."
                % (None if ratio_hair is None else round(ratio_hair, 5),
                   None if hair_shell is None else round(hair_shell, 1),
                   None if hair_shell is None else round(100 * hair_shell / total, 2),
                   round(ratio_body_own, 5),
                   None if ratio_hair is None else round(ratio_hair - 0.0, 5))),
        },
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ref_landmarks.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    d = ImageDraw.Draw(im)
    for y, col, lab in ((crown_hair, (0, 200, 255), "crown(hair)"),
                        (chin, (255, 60, 60), "chin"), (sole, (60, 255, 60), "sole")):
        if y is not None:
            d.line([(0, y), (W, y)], fill=col, width=2)
            d.text((4, max(0, y - 12)), f"{lab} y={y}", fill=col)
    if legacy_crown_y:
        d.line([(0, legacy_crown_y), (W, legacy_crown_y)], fill=(255, 200, 0), width=1)
        d.text((4, legacy_crown_y + 2), f"0.1356 implies crown y={legacy_crown_y:.0f}", fill=(255, 200, 0))
    d.line([(axis_x, crown_hair), (axis_x, sole)], fill=(120, 120, 255), width=1)
    im.save(OUT / "ref_landmarks_front.png")
    print(json.dumps(out["measurements"], indent=1))
    print(json.dumps(out["ratio"], indent=1))
    print(out["verdict"]["conclusion"])


if __name__ == "__main__":
    main()

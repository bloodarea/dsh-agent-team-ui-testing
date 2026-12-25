"""CPU wireframe/valence/subdivision evidence for the Kanade quad body candidate."""
import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_01_visuals import draw_view, FG, BACKGROUND


VIEWS = {
    # Kanade faces -Y; depth vector points toward the viewer so near surfaces are
    # painted last and cover the back of the shell.
    "front": (np.array([1., 0., 0.]), np.array([0., 0., 1.]), np.array([0., -1., 0.])),
    "side": (np.array([0., 1., 0.]), np.array([0., 0., 1.]), np.array([1., 0., 0.])),
}


def load(path):
    with np.load(path) as d:
        return {k: d[k] for k in d.files}


def font(size):
    try:
        return ImageFont.truetype("C:/Windows/Fonts/consola.ttf", size)
    except OSError:
        return ImageFont.load_default()


def corners(lo, hi):
    return np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], dtype=float)


def render(out, name, mesh, bounds, style, view_name, subtitle, size=(1400, 800)):
    view = VIEWS[view_name]
    img = Image.new("RGB", size, BACKGROUND)
    draw = ImageDraw.Draw(img)
    draw.text((24, 12), f"Kanade body - {name} - {style} - {subtitle}", fill=FG, font=font(22))
    draw.text((24, 46), f"{view_name}; quads/tris/ngons drawn as actual polygon loops", fill=FG, font=font(16))
    draw_view(img, mesh, bounds, view, style, (16, 78, size[0] - 16, size[1] - 16))
    if style == "heat":
        colors = {2: "#e8e9ed", 3: "#dfb866", 4: "#3cbd88", 5: "#f6c252", 6: "#ee735d"}
        for i, (val, label) in enumerate(((2, "<=2"), (3, "3"), (4, "4"), (5, "5"), (6, ">=6"))):
            x = 28 + 105 * i
            draw.ellipse((x, size[1] - 32, x + 15, size[1] - 17), fill=colors[val])
            draw.text((x + 20, size[1] - 34), label, fill=FG, font=font(16))
    img.save(out / f"{name}.png")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("directory", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    low = load(args.directory / "body_skin_low.npz")
    sub = load(args.directory / "body_skin_subdiv.npz")
    v = low["vertices"]
    # Whole-character views and closeups by world bounds (Kanade front = -Y, up = +Z).
    regions = {
        "full": None,
        "face": (np.array([-0.105, -0.16, 1.29]), np.array([0.105, 0.06, 1.51])),
        "neck_shoulder": (np.array([-0.185, -0.16, 1.16]), np.array([0.185, 0.09, 1.32])),
        "armpit_L": (np.array([0.015, -0.16, 1.02]), np.array([0.19, 0.08, 1.29])),
        "armpit_R": (np.array([-0.19, -0.16, 1.02]), np.array([-0.015, 0.08, 1.29])),
        "elbow_L": (np.array([0.215, -0.10, 1.02]), np.array([0.345, 0.06, 1.17])),
        "elbow_R": (np.array([-0.345, -0.10, 1.02]), np.array([-0.215, 0.06, 1.17])),
        "knee_L": (np.array([0.02, -0.09, 0.40]), np.array([0.10, 0.03, 0.57])),
        "knee_R": (np.array([-0.10, -0.09, 0.40]), np.array([-0.02, 0.03, 0.57])),
    }
    full_box = {"vertices": corners(v.min(0), v.max(0))}
    for view in ("front", "side"):
        render(args.out, f"body_{view}_wire", low, full_box, "wire", view, "cage 1400x800")
        render(args.out, f"body_{view}_heat", low, full_box, "heat", view, "vertex degree (welded cage)")
        render(args.out, f"body_{view}_subdiv1", sub, full_box, "subdivision", view, "Catmull-Clark level 1")
    for region, bounds in regions.items():
        if bounds is None:
            continue
        lo, hi = bounds
        box = {"vertices": corners(lo, hi)}
        render(args.out, f"roi_{region}_front_wire", low, box, "wire", "front", f"ROI {region}")
        render(args.out, f"roi_{region}_front_heat", low, box, "heat", "front", f"ROI {region}")
    print("VISUALS_WRITTEN", len(list(args.out.glob("*.png"))), flush=True)


if __name__ == "__main__":
    main()

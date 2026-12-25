"""R7-02: re-judge check C from pixels, independently of the in-run comparison.

The in-run C metric compares visible-vs-hidden renders restricted to a per-part
projected mask.  This script recomputes the same question from the *saved* renders and
the *saved* per-part masks (both are artefacts of r7_02_verify.py), and adds the number
that actually decides C: how many of the pixels that changed when the part was hidden /
replaced fall INSIDE that part's own pre-registered mask.

Usage (no Blender needed):
  python -B r7_02_c_recheck.py --out <evidence dir> --run <run dir>
"""
import argparse
import json
import os

import numpy as np
from PIL import Image

QUANT = 1.0 / 255.0


def load(path):
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float64) / 255.0


def cmp(a, b, mask):
    d = np.abs(a - b).mean(axis=2)
    ch = d > QUANT
    inter = int((ch & mask).sum())
    union = int((ch | mask).sum())
    return {
        "changed_px": int(ch.sum()),
        "changed_inside_mask_px": inter,
        "changed_outside_mask_px": int(ch.sum()) - inter,
        "iou_changed_vs_mask": round(inter / max(union, 1), 6),
        "inside_mask_mae": round(float(d[mask].mean()), 8) if mask.any() else None,
        "outside_mask_mae": round(float(d[~mask].mean()), 8) if (~mask).any() else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--run", required=True)
    A = ap.parse_args()
    with open(os.path.join(A.out, "r7_02_verify.json"), encoding="utf-8") as f:
        V = json.load(f)
    masks = np.load(os.path.join(A.out, "r7_02_part_masks.npz"))
    rec = {"schema": "r7_02_c_recheck.v1",
           "source": "saved verify renders + saved per-part masks; PIL sRGB loads, "
                     "threshold = one 8-bit code value",
           "threshold_mae": {v: d["mae"] for v, d in V["thresholds"].items()},
           "parts": {}}
    for name, c in V["checks"]["C_hide_replace_reassemble"].items():
        if "hide" not in c:
            rec["parts"][name] = {"status": "absent"}
            continue
        m = masks[name]
        d = os.path.join(A.run, "verify")
        vis = load(os.path.join(d, "%s_visible.png" % name))
        hid = load(os.path.join(d, "%s_hidden.png" % name))
        rep = load(os.path.join(d, "%s_replaced.png" % name))
        rec["parts"][name] = {
            "view": c["view"], "mask_px": int(m.sum()),
            "hide": cmp(vis, hid, m),
            "replace": cmp(vis, rep, m),
        }
        print("C|%s|%s" % (name, json.dumps(rec["parts"][name])), flush=True)
    with open(os.path.join(A.out, "r7_02_c_recheck.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    print("C_RECHECK_DONE", flush=True)


main()

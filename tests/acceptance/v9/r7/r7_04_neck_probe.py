"""R7-04 neck band probe.

Measures, per input blend, a horizontal cross-section profile so the neck
close-up camera band can be derived from the asset instead of guessed.

Usage:
  blender -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_04_neck_probe.py -- \
      --blend <path.blend> --label <name> [--bins 120] [--out <json>]

Reports per z-bin: vertex count, x extent, y extent.  The neck is the narrow
waist between the (wide) shoulders and the (narrower) head; this profile lets
the caller pick chin/neck/collarbone heights with evidence rather than a guess.
Never saves the .blend; writes JSON only when --out is given.
"""
import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def world_verts(objs):
    chunks = []
    for ob in objs:
        me = ob.data
        n = len(me.vertices)
        if n == 0:
            continue
        co = np.empty(n * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        M = np.array(ob.matrix_world, dtype=np.float64)
        chunks.append(co @ M[:3, :3].T + M[:3, 3])
    return np.concatenate(chunks, axis=0)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--bins", type=int, default=120)
    ap.add_argument("--out", default=None)
    opt = ap.parse_args(argv)

    blend = Path(opt.blend).resolve()
    bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    objs = [o for o in scene.objects if o.type == "MESH" and not o.hide_render]
    v = world_verts(objs)

    lo = v.min(axis=0)
    hi = v.max(axis=0)
    H = float(hi[2] - lo[2])
    nb = opt.bins
    edges = np.linspace(lo[2], hi[2] + 1e-9, nb + 1)
    rows = []
    idx = np.clip(np.searchsorted(edges, v[:, 2], side="right") - 1, 0, nb - 1)
    for b in range(nb):
        m = idx == b
        c = int(m.sum())
        z0 = float(edges[b])
        z1 = float(edges[b + 1])
        frac = (z0 + z1) * 0.5
        frac = (frac - float(lo[2])) / H if H > 0 else 0.0
        if c == 0:
            rows.append({"bin": b, "z": [z0, z1], "frac_from_bottom": round(frac, 4),
                         "count": 0, "x_extent": 0.0, "y_extent": 0.0})
            continue
        sub = v[m]
        rows.append({
            "bin": b,
            "z": [round(z0, 6), round(z1, 6)],
            "frac_from_bottom": round(frac, 4),
            "count": c,
            "x_extent": round(float(sub[:, 0].max() - sub[:, 0].min()), 6),
            "y_extent": round(float(sub[:, 1].max() - sub[:, 1].min()), 6),
            "x_center": round(float((sub[:, 0].max() + sub[:, 0].min()) * 0.5), 6),
            "y_center": round(float((sub[:, 1].max() + sub[:, 1].min()) * 0.5), 6),
        })

    # Neck candidate: in the upper region, the bin with the smallest horizontal
    # girth (max of x/y extent) that still has a decent vertex population.
    upper = [r for r in rows if r["frac_from_bottom"] >= 0.60 and r["count"] > 0]
    neck = None
    if upper:
        pops = sorted(r["count"] for r in upper)
        floor_c = pops[int(len(pops) * 0.25)]
        cand = [r for r in upper if r["count"] >= floor_c]
        if cand:
            neck = min(cand, key=lambda r: max(r["x_extent"], r["y_extent"]))

    rec = {
        "schema": "r7-04-neck-probe/v1",
        "label": opt.label,
        "blend": str(blend),
        "meshObjects": [o.name for o in objs],
        "vertexCount": int(v.shape[0]),
        "bboxMin": [round(float(x), 6) for x in lo],
        "bboxMax": [round(float(x), 6) for x in hi],
        "height": round(H, 6),
        "bins": nb,
        "profile": rows,
        "neckCandidate": neck,
        "caveats": [
            "Profile is a vertex-count cross-section, not a surface area; dense "
            "regions (hair shells, eyes) over-report.",
            "x/y extent includes every shell at that height (e.g. hair strands), "
            "so a 'waist' bin can be a genuine narrow band or a sparse bin.",
        ],
    }
    txt = json.dumps(rec, indent=2, ensure_ascii=False)
    if opt.out:
        outp = Path(opt.out).resolve()
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(txt + "\n", encoding="utf-8")
        print("[r7-04-neck] wrote %s" % outp)
    else:
        # Compact stdout: only the upper 45% of the profile, one line per bin.
        for r in rows:
            if r["frac_from_bottom"] >= 0.55 or r["bin"] == 0:
                print("%5.3f  n=%7d  x=%8.4f  y=%8.4f" % (
                    r["frac_from_bottom"], r["count"], r["x_extent"], r["y_extent"]))
    if neck is not None:
        print("[r7-04-neck] neckCandidate frac=%.4f x=%.4f y=%.4f" % (
            neck["frac_from_bottom"], neck["x_extent"], neck["y_extent"]))
    sys.stdout.flush()
    import os
    os._exit(0)


if __name__ == "__main__":
    main()

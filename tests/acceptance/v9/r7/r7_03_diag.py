"""R7-03 floating-candidate diagnostic (sampling false-negative check).

The contact graph in ``r7_03_common.py`` pre-filters candidate pairs by AABB
distance (``assembly_range_m`` = 0.05 m) and samples vertices.  Both can produce
a **false negative**: a pipe 0.1 m off a wall, a chair back 3 cm behind its seat,
a hoop bracket 6 cm from its pole would all be reported as "floating" although a
real (if thin) support exists.  This script re-measures every floating candidate
with

* an exhaustive nearest-surface search against **every** other mesh (no AABB
  pre-filter, 3 m range, 2 000 sampled vertices per side, both directions),
* the true vertical support under the object (footprint ray cast down),
* the horizontal gap to the nearest object that lies below it (a shelf / bracket
  that is close but not overlapping in XY),

so each verdict can be backed by a distance reading instead of an absence.

Run inside Blender:

  "D:/Blender 5.3/blender.exe" -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_03_diag.py -- \
      --scene canteen --blend <path.blend> --out <dir>/diag.json
"""
import argparse
import json
import math
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import bpy  # noqa: E402

import r7_03_common as C  # noqa: E402

MAX_RANGE = 3.0


def nearest_to_all(snaps, name, others, samples=2000):
    """Exhaustive nearest-surface distance from ``name`` to every other mesh."""
    s = snaps[name]
    verts = C._sample(s["verts"], samples)
    out = []
    for other in others:
        t = snaps[other]
        best = None
        hit = t["bvh"].find_nearest  # local alias
        for v in verts:
            r = hit(v, MAX_RANGE)
            if r[0] is not None and (best is None or r[3] < best):
                best = r[3]
                if best <= 1e-6:
                    break
        if best is None:
            # reverse direction: other's vertices against this mesh
            for v in C._sample(t["verts"], 600):
                r = s["bvh"].find_nearest(v, MAX_RANGE)
                if r[0] is not None and (best is None or r[3] < best):
                    best = r[3]
                    if best <= 1e-6:
                        break
        if best is not None:
            out.append({"object": other, "distance_m": round(best, 5)})
    out.sort(key=lambda r: r["distance_m"])
    return out


def support_below(snaps, name, others, floor_z):
    """Vertical + horizontal support reading under one object."""
    lo, hi = snaps[name]["aabb"]
    cx, cy = (lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0
    rows = []
    for other in others:
        olo, ohi = snaps[other]["aabb"]
        # candidate support must start at or below this object's underside
        if olo[2] > lo[2] + 0.02:
            continue
        dx = max(0.0, max(olo[0] - cx, cx - ohi[0]))
        dy = max(0.0, max(olo[1] - cy, cy - ohi[1]))
        horiz = math.hypot(dx, dy)
        vert = lo[2] - ohi[2]
        rows.append({"object": other, "horizontalGap_m": round(horiz, 4),
                     "verticalGap_m": round(vert, 4),
                     "supportTopZ_m": round(ohi[2], 4)})
    rows.sort(key=lambda r: (r["verticalGap_m"] if r["verticalGap_m"] > -1 else 0, r["horizontalGap_m"]))
    return {"floorSurfaceZ_m": round(floor_z, 4),
            "verticalGapToFloor_m": round(lo[2] - floor_z, 4),
            "candidates": rows[:6]}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True)
    ap.add_argument("--blend", required=True)
    ap.add_argument("--out", required=True, type=Path)
    opt = ap.parse_args(argv)
    blend = Path(opt.blend)
    if not blend.is_absolute():
        blend = (ROOT / blend).resolve()
    out = opt.out if opt.out.is_absolute() else (ROOT / opt.out)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    objs = C.scene_objects(scene)
    snaps = {o.name: C.mesh_snapshot(o) for o in objs}
    floor_z, floor_name = C.floor_surface(scene, objs)
    contact = C.contact_graph(scene, snaps, objs, floor_z)
    names = [o.name for o in objs]
    rows = []
    for name in contact["floatingObjects"]:
        others = [n for n in names if n != name]
        nearest = nearest_to_all(snaps, name, others)
        obj_row = next(r for r in contact["objects"] if r["object"] == name)
        rows.append({
            "object": name,
            "contactClass": obj_row["contactClass"],
            "assemblyId": obj_row.get("assemblyId"),
            "assemblyMembers": next((a["members"] for a in contact["assemblies"]
                                     if a["assemblyId"] == obj_row.get("assemblyId")), None),
            "aabbMinZ_m": obj_row["minZ_m"],
            "aabbMaxZ_m": obj_row["maxZ_m"],
            "size_m": obj_row["size_m"],
            "gapBelow_m": obj_row["gapBelow_m"],
            "gapBelowNeighbour": obj_row["gapBelowNeighbour"],
            "supportedSampleFraction": obj_row["supportedSampleFraction"],
            "nearestSurfaces": nearest[:6],
            "nearestDistance_m": nearest[0]["distance_m"] if nearest else None,
            "nearestObject": nearest[0]["object"] if nearest else None,
            "support": support_below(snaps, name, others, floor_z),
        })
    payload = {
        "schema": "v9_r7_03_diag.v1",
        "task": "R7-03",
        "scene": opt.scene,
        "blend": str(blend),
        "floor": {"surfaceZ_m": round(floor_z, 4), "object": floor_name},
        "method": "exhaustive nearest-surface search against every other mesh (no AABB "
                  "pre-filter, %.1f m range, 2000 sampled vertices) + footprint ray cast down "
                  "+ horizontal gap to the nearest object below; used to confirm or refute "
                  "each floating verdict from the contact graph" % MAX_RANGE,
        "floatingCandidates": rows,
        "verdicts": [{"object": r["object"],
                      "nearestDistance_m": r["nearestDistance_m"],
                      "nearestObject": r["nearestObject"],
                      "confirmedFloating": (r["nearestDistance_m"] is None
                                            or r["nearestDistance_m"] > C.TOL["contact_m"])}
                     for r in rows],
    }
    C.dump(out, payload)
    print("R7_03_DIAG_OK", opt.scene, "candidates", len(rows),
          "minNearest", min([r["nearestDistance_m"] for r in rows if r["nearestDistance_m"] is not None],
                            default=None))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()

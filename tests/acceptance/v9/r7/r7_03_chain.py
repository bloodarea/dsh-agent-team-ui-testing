"""R7-03 support-chain diagnostic: why is this object classified the way it is?

Answers, per queried object:

* the nearest real surface and its distance,
* what the downward footprint ray actually hits,
* the full support chain (A rests on B, B rests on C ...) and the exact step
  where it stops reaching structure,
* the shortest **contact** path to a scene-structure object, with the edge that
  makes the connection (this is what exposes a side/overhead mount, which a
  downward-only chain cannot see).

Run inside Blender:

  "D:/Blender 5.3/blender.exe" -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_03_chain.py -- --scene classroom \
      --blend <candidate.blend> \
      --out tests/acceptance/evidence/v9/r7/r7-03/classroom/baseline/chain.json \
      --objects Chair.0.0.Back,Chair.0.0.ArmRest,Lectern.Keyboard,Lectern.Screen,Lectern.ScreenFace
"""
import argparse
import json
import math
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

import r7_03_common as C  # noqa: E402

DEFAULT_OBJECTS = {
    "classroom": ["Chair.0.0.Back", "Chair.0.0.ArmRest", "Lectern.Keyboard",
                  "Lectern.Screen", "Lectern.ScreenFace", "Tier.0", "Tier.1",
                  "Desk.0.0.Leg.LF"],
    "dorm-interior": ["PanelItem.空调内机", "PanelItem.保温瓶",
                      "PanelItem.上床下桌.0.Mattress"],
    "canteen": ["PanelItem.蓝橘连体餐桌椅.0.0.Table", "CanteenBench.0.0"],
    "sports-field": ["Ball.0", "PanelItem.移动球车.Base", "PanelItem.单双杠.0"],
    "dorm-building": ["PanelItem.公共洗漱槽.0", "PanelItem.走廊管线.0"],
    "teaching-building": ["StairStep.0", "Bike.0.WheelA", "Bike.1.WheelA"],
}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True)
    ap.add_argument("--blend", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--objects", default="")
    opt = ap.parse_args(argv)
    src = Path(opt.blend)
    if not src.is_absolute():
        src = ROOT / src
    out = Path(opt.out)
    if not out.is_absolute():
        out = ROOT / out

    bpy.ops.wm.open_mainfile(filepath=str(src))
    scene = bpy.context.scene
    objects = C.scene_objects(scene)
    floor_z, floor_name = C.floor_surface(scene, objects)
    floor = {"surfaceZ_m": round(floor_z, 4), "object": floor_name}
    snaps = {o.name: C.mesh_snapshot(o) for o in objects}
    names = [o.name for o in objects]

    # contact graph (same rule as the library)
    edges = {}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if C.aabb_distance(snaps[a]["aabb"], snaps[b]["aabb"]) <= C.TOL["assembly_range_m"]:
                kind, d = C._mesh_contact(snaps[a], snaps[b],
                                          range_m=C.TOL["assembly_range_m"])
                if kind is None:
                    continue
                edges.setdefault(a, {})[b] = {"kind": kind, "distance_m": round(d, 5)}
                edges.setdefault(b, {})[a] = {"kind": kind, "distance_m": round(d, 5)}

    gaps = {n: C.gap_below(scene, snaps, n, [m for m in names if m != n], floor_z)
            for n in names}

    struct_names = [n for n in names if C.is_structure(n)]
    query = ([s for s in opt.objects.split(",") if s] or DEFAULT_OBJECTS.get(opt.scene, []))

    report = {"scene": opt.scene, "blend": str(src), "floor": floor,
              "tolerances": {"contact_m": C.TOL["contact_m"],
                             "assembly_range_m": C.TOL["assembly_range_m"]},
              "objects": {}}

    for name in query:
        if name not in snaps:
            cand = [n for n in names if name in n][:5]
            report["objects"][name] = {"error": "not found", "similar": cand}
            continue
        lo, hi = snaps[name]["aabb"]
        # nearest surface anywhere
        nearest = None
        for other in names:
            if other == name:
                continue
            d = C._mesh_distance(snaps[name], snaps[other])
            if d is None:
                continue
            if nearest is None or d < nearest[1]:
                nearest = (other, d)
        # downward support chain
        chain = []
        seen = set()
        cur = name
        break_at = None
        for _ in range(64):
            g = gaps[cur]
            if g["gapBelow_m"] is None:
                break_at = {"object": cur, "reason": "no surface found below"}
                break
            if g["gapBelow_m"] > C.TOL["contact_m"]:
                break_at = {"object": cur, "reason": "air below, larger than contact_m",
                            "gap_m": g["gapBelow_m"],
                            "support": g["gapBelowNeighbour"]}
                break
            tgt = g["gapBelowNeighbour"]
            chain.append({"object": cur, "gap_m": g["gapBelow_m"], "restsOn": tgt})
            if tgt in (None, "floor_surface"):
                break
            if C.is_structure(tgt):
                break
            if tgt in seen:
                break_at = {"object": cur, "reason": "cycle"}
                break
            seen.add(tgt)
            cur = tgt
        # shortest contact path to structure (BFS)
        prev = {name: None}
        queue = [name]
        hit = None
        while queue and hit is None:
            nxt = []
            for cur2 in queue:
                for nb in sorted(edges.get(cur2, {})):
                    if nb in prev:
                        continue
                    prev[nb] = cur2
                    if C.is_structure(nb):
                        hit = nb
                        break
                    nxt.append(nb)
                if hit:
                    break
            queue = nxt
        path = None
        if hit:
            path = [hit]
            while prev[path[-1]] is not None:
                path.append(prev[path[-1]])
            path.reverse()
        report["objects"][name] = {
            "aabb": [[round(v, 4) for v in lo], [round(v, 4) for v in hi]],
            "contactClass": None,
            "nearestSurface": ({"object": nearest[0], "distance_m": round(nearest[1], 5)}
                               if nearest else None),
            "footprintRay": gaps[name],
            "supportChain": chain,
            "supportChainBreak": break_at,
            "contactPathToStructure": path,
            "contactPathEdges": ([{"from": path[i], "to": path[i + 1],
                                   "distance_m": edges[path[i]][path[i + 1]]["distance_m"],
                                   "kind": edges[path[i]][path[i + 1]]["kind"]}
                                  for i in range(len(path) - 1)] if path else None),
            "assemblyId": None,
        }

    # annotate with the library's own classification for cross-checking
    contact = C.contact_graph(scene, snaps, objects, floor_z)
    byname = {r["object"]: r for r in contact["objects"]}
    for name, row in report["objects"].items():
        if name in byname:
            row["contactClass"] = byname[name]["contactClass"]
            row["assemblyId"] = byname[name]["assemblyId"]
            row["libraryGapBelow"] = byname[name]["gapBelow_m"]
            row["librarySupportChain"] = byname[name].get("supportChain")
    report["classCounts"] = contact["classCounts"]
    C.dump(out, report)
    for name, row in report["objects"].items():
        print("=" * 70)
        print(name, "->", row.get("contactClass"), row.get("assemblyId"))
        print("  nearest :", row.get("nearestSurface"))
        print("  ray     :", row.get("footprintRay"))
        print("  chain   :", [(c["object"], c["gap_m"], c["restsOn"]) for c in row["supportChain"]])
        print("  break   :", row.get("supportChainBreak"))
        print("  path    :", row.get("contactPathToStructure"))
    print("R7_03_CHAIN_OK", opt.scene, len(report["objects"]))
    sys.stdout.flush()


if __name__ == "__main__":
    main()

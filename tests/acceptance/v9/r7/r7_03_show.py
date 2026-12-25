"""R7-03 baseline inspection helper (pure python, no bpy).

Prints a compact view of one scene's baseline measurement: object families with
their contact class and neighbour classes, assemblies, and panel aggregates.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True)
    ap.add_argument("--tag", default="baseline")
    ap.add_argument("--all", action="store_true")
    opt = ap.parse_args()
    path = (ROOT / "tests/acceptance/evidence/v9/r7/r7-03" / opt.scene / opt.tag / "measure.json")
    d = json.loads(path.read_text(encoding="utf-8"))
    rows = {r["object"]: r for r in d["contact"]["objects"]}
    print("SCENE", d["scene"], "floor", d["floor"], "objects", d["meshObjectCount"])
    print("classCounts", d["contact"]["classCounts"])
    print("assemblyClassCounts", d["contact"].get("assemblyClassCounts"))
    print("belowWorldZero", d["contact"]["belowWorldZero"])
    print("sunk", d["contact"]["sunkObjects"])
    print("-- assemblies --")
    for a in d["contact"]["assemblies"]:
        print("  %s %-20s n=%-3d minGap=%-8s members=%s"
              % (a["assemblyId"], a["class"], a["memberCount"], a["minGapBelow_m"],
                 a["members"][:6]))
    print("-- objects --")
    seen = set()
    for name in sorted(rows):
        if not opt.all:
            key = re.sub(r"\.\d+.*$", "", name)
            if key in seen:
                continue
            seen.add(key)
        r = rows[name]
        print("  %-40s z[%7.3f,%7.3f] %-10s gap=%-8s supFrac=%-6s nbrs=%s"
              % (name[:40], r["minZ_m"], r["maxZ_m"], r["contactClass"], r["gapBelow_m"],
                 r["supportedSampleFraction"],
                 [(x[:20], rows[x]["contactClass"]) for x in r["contactNeighbours"][:4]]))
    print("-- panels --")
    for p in d["panels"]:
        print("  %-4s n=%-4d agg=%s r4=%s err=%s"
              % (p["panelId"], p["matchedObjectCount"], (p["aggregate"] or {}).get("size_m"),
                 p["r4Size_m"], p["aggregateMaxRelativeError"]))


if __name__ == "__main__":
    main()

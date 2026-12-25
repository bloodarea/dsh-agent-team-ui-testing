"""R7-03 targeted object probe: print gap-below, neighbours and AABB for the
objects named on the command line (substring match), for one scene."""
import argparse
import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import bpy  # noqa: E402

import r7_03_common as C  # noqa: E402


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True)
    ap.add_argument("--blend", required=True)
    ap.add_argument("--match", action="append", required=True)
    opt = ap.parse_args(argv)
    blend = Path(opt.blend)
    if not blend.is_absolute():
        blend = (ROOT / blend).resolve()
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    objs = C.scene_objects(scene)
    snaps = {o.name: C.mesh_snapshot(o) for o in objs}
    floor_z, floor_name = C.floor_surface(scene, objs)
    contact = C.contact_graph(scene, snaps, objs, floor_z)
    rows = {r["object"]: r for r in contact["objects"]}
    names = [o.name for o in objs]
    for pat in opt.match:
        hits = [n for n in names if pat in n]
        print("MATCH", pat, "->", len(hits), "objects")
        for name in hits:
            r = rows[name]
            print("  %-38s z[%7.3f,%7.3f] cls=%-10s gap=%-8s supFrac=%-6s nbrs=%s"
                  % (name[:38], r["minZ_m"], r["maxZ_m"], r["contactClass"],
                     r["gapBelow_m"], r["supportedSampleFraction"],
                     [(x[:24], rows[x]["contactClass"]) for x in r["contactNeighbours"][:5]]))
            # nearest surface to every other mesh (cheap: only a few names)
            best = []
            for other in names:
                if other == name:
                    continue
                kind, d = C._mesh_contact(snaps[name], snaps[other],
                                          range_m=0.60)
                if d is not None:
                    best.append((d, other, kind))
            best.sort()
            print("      nearest(<0.6m):", [(round(d, 4), o[:26], k) for d, o, k in best[:4]])
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()

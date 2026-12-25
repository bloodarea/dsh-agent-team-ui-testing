"""R7-01 anime: connected-component / slice analysis of one input blend.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_components.py -- <blend> <out.json>

Read-only. Uses numpy union-find over mesh edges to list connected components
(vertex count, bbox, z range). Used to decide head/body cut zones.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np


def components(nvert, edges):
    parent = np.arange(nvert, dtype=np.int64)

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    eu = edges.reshape(-1, 2)
    for a, b in eu:
        ra = find(a)
        rb = find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb
    roots = np.array([find(i) for i in range(nvert)], dtype=np.int64)
    return roots


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend = argv[0]
    out = Path(argv[1])
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)

    res = {"file": blend}
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        me = ob.data
        nv = len(me.vertices)
        ne = len(me.edges)
        co = np.empty(nv * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        ed = np.empty(ne * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", ed)
        roots = components(nv, ed)
        uniq, inv, cnt = np.unique(roots, return_inverse=True, return_counts=True)
        order = np.argsort(-cnt)
        comps = []
        for k in order[:64]:
            m = inv == k
            c = co[m]
            comps.append({
                "id": int(k), "verts": int(cnt[k]),
                "bbox_min": [round(float(x), 5) for x in c.min(axis=0)],
                "bbox_max": [round(float(x), 5) for x in c.max(axis=0)],
                "centroid": [round(float(x), 5) for x in c.mean(axis=0)],
            })
        # save roots for reuse by other scripts
        np.save(str(out) + ".roots.npy", roots.astype(np.int32))
        res[ob.name] = {"verts": nv, "edges": ne, "ncomp": int(len(uniq)), "components": comps,
                        "comp_sizes": [int(c) for c in cnt[order[:64]]]}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("COMPONENTS_OK ->", out)
    sys.stdout.flush()


main()

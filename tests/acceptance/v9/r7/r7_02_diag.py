"""R7-02 diagnostic: render the frozen partition as a colour-coded label map.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_diag.py -- \
      --blend <merged.blend> --out <evidence dir> --tag realistic [--views front,side,threequarter]

The rendered label map is what the partition is accepted or rejected on: spatial,
normal and texture criteria are combined in r7_02_split.py `partition`, and this
diag makes the result visible on the actual asset (multi-view joint delineation).

Read-only on the .blend.  Materials are only modified in memory.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy
import numpy as np

import r7_02_lib as L

LABEL_COLOURS = {
    0: ("SKIN", (0.62, 0.45, 0.33, 1)),
    1: ("HAIR", (0.02, 0.02, 0.02, 1)),
    2: ("CLOTHING", (0.05, 0.22, 0.85, 1)),
    3: ("SHOES", (0.85, 0.05, 0.05, 1)),
    4: ("ORNAMENT", (0.95, 0.75, 0.02, 1)),
}


def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    d = {"views": "front,side,threequarter", "tag": "realistic"}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            d[a[i][2:]] = a[i + 1]
            i += 2
        else:
            i += 1
    return d


def main():
    A = args()
    out = A["out"]
    lab = np.load(os.path.join(out, "r7_02_labels.npz"))["labels"]
    with open(os.path.join(out, "r7_02_partition.json"), encoding="utf-8") as f:
        prt = json.load(f)

    L.open_blend(A["blend"])
    ob = L.mesh_object()[0]
    me = ob.data
    mi = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("material_index", mi)
    nf = len(me.polygons)
    if len(lab) != nf:
        raise RuntimeError("labels %d != faces %d" % (len(lab), nf))

    rec = {"schema": "r7_02_diag.v1", "blend": A["blend"],
           "blend_sha256": L.fsha(A["blend"]),
           "total_faces": int(nf), "views": {}, "files": []}
    rig = L.build_rig(prt["landmarks"]["z_min"], prt["landmarks"]["z_max"])
    rec["rig"] = rig

    # ---- textured pass (ground truth reference) ----------------------------
    tex_paths = {}
    for v in A["views"].split(","):
        c = L.aim_camera(v, rig["camera_center"])
        p = os.path.join(A["run"], "diag", "tex_%s.png" % v)
        p = L.render_to(p)
        tex_paths[v] = p
        rec["files"].append(p)
    rec["views"]["textured"] = tex_paths

    # ---- label pass --------------------------------------------------------
    mats = []
    for lid in sorted(LABEL_COLOURS):
        nm, col = LABEL_COLOURS[lid]
        m = bpy.data.materials.new("LBL_" + nm)
        m.use_nodes = True
        b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        b.inputs["Base Color"].default_value = col
        b.inputs["Roughness"].default_value = 0.55
        mats.append(m)
    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    me.polygons.foreach_set("material_index", lab.astype(np.int32))
    me.update()

    lab_paths = {}
    for v in A["views"].split(","):
        c = L.aim_camera(v, rig["camera_center"])
        p = os.path.join(A["run"], "diag", "label_%s.png" % v)
        p = L.render_to(p)
        lab_paths[v] = p
        rec["files"].append(p)
    rec["views"]["label"] = lab_paths
    rec["legend"] = {str(k): {"name": v[0], "rgb": list(v[1])}
                     for k, v in LABEL_COLOURS.items()}
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "r7_02_diag.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    L.log("DIAG_OK", len(rec["files"]))
    sys.stdout.flush()
    os._exit(0)


main()

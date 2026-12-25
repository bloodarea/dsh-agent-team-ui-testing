"""R7-02-ANIME-FIX: size the painted eye region on the mesh, connected, per side.

The anchors are already settled by two independent routes (mesh colour clusters and
ray-cast visible pixels: L y=-22.92 z=402.06 mm, R y=+21.02 z=401.70 mm).  What the
carve rule still needs is the SIZE of the painted opening, and it must be measured as a
connected region on the face graph -- not as a bounding box inside an arbitrary disc,
which grows with the disc radius and would swallow the lid crease and the shadow under
the fringe.

Definition used here: the connected set of SKIN faces, containing the anchor, whose
texture is measurably NOT the pale face skin.  Connectivity comes from the fixed
`r7_02_lib.face_adjacency`, so this is a real flood fill on the mesh.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_anime_eyegrow.py -- \
      --blend <merged.blend> --out <evidence dir>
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


def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    d = {}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            d[a[i][2:].replace("-", "_")] = a[i + 1]
            i += 2
        else:
            i += 1
    return d


def main():
    A = args()
    out = A["out"]
    with open(os.path.join(out, "r7_02_partition.json"), encoding="utf-8") as f:
        prt = json.load(f)
    lab = np.load(os.path.join(out, "r7_02_labels.npz"))["labels"]
    with open(os.path.join(out, "r7_02_anime_eyevis.json"), encoding="utf-8") as f:
        vis = json.load(f)
    L.open_blend(A["blend"])
    ob = L.mesh_object()[0]
    cow, tris, uvs, mi = L.mesh_arrays(ob)
    cen, nrm, area = L.face_frames(cow, tris)
    rgb, tex = L.face_rgb(ob, uvs, tris, mi)
    rgb = np.nan_to_num(rgb, nan=0.5)
    hue, sat, val = L.to_hsv(rgb)
    nv, nf = len(cow), len(tris)
    chin = float(prt["landmarks"]["chin_z"])
    hh = float(prt["landmarks"]["head_height"])
    hhw = float(prt["landmarks"]["head_half_width"])
    rules = prt["rules"]
    face_oval = ((nrm[:, 0] > 0.20)
                 & (np.abs(cen[:, 1]) <= rules["face_absy_frac"] * hhw)
                 & (cen[:, 2] >= chin - 0.005)
                 & (cen[:, 2] <= chin + rules["face_top_frac"] * hh))
    frac = (cen[:, 2] - chin) / hh
    sl = face_oval & (lab == 0) & (frac <= 0.30)
    skin_ref = np.median(rgb[sl], axis=0) if sl.sum() > 500 else np.array([0.84, .78, .76])
    d_skin = np.linalg.norm(rgb - skin_ref[None, :], axis=1)

    indptr, indices = L.face_adjacency(tris, nv)
    st = indptr[:-1]

    def grow(seed_face, allowed):
        """BFS over the face graph inside `allowed`, starting at one face."""
        seen = np.zeros(nf, dtype=bool)
        if not allowed[seed_face]:
            return seen
        seen[seed_face] = True
        frontier = np.array([seed_face], dtype=np.int64)
        while frontier.size:
            cnt = indptr[frontier + 1] - indptr[frontier]
            if cnt.sum() == 0:
                break
            rep = np.repeat(np.arange(frontier.size), cnt)
            off = np.concatenate([np.arange(c) for c in cnt]) if cnt.sum() else \
                np.zeros(0, dtype=np.int64)
            nb = indices[st[frontier][rep] + off]
            nb = nb[allowed[nb] & ~seen[nb]]
            nb = np.unique(nb)
            if nb.size == 0:
                break
            seen[nb] = True
            frontier = nb.astype(np.int64)
        return seen

    rec = {"schema": "r7_02_anime_eyegrow.v1", "blend": A["blend"],
           "blend_sha256": L.fsha(A["blend"]),
           "skin_ref_rgb": [round(float(v), 4) for v in skin_ref],
           "chin_z": chin, "head_height": hh,
           "anchors": {}, "per_side": {}}

    for side, rc in (vis.get("eye_band", {}).get("per_side", {}) or {}).items():
        if not rc.get("detected"):
            continue
        ay = float(rc["center_y_mm"]) / 1000.0
        az = float(rc["center_z_mm"]) / 1000.0
        rec["anchors"][side] = [round(ay * 1000, 2), round(az * 1000, 2)]
        d2 = (cen[:, 1] - ay) ** 2 + (cen[:, 2] - az) ** 2
        seed = int(np.argmin(np.where(lab == 0, d2, np.inf)))
        side_rec = {"seed_face": seed,
                    "seed_center_mm": [round(float(cen[seed, 1]) * 1000, 2),
                                       round(float(cen[seed, 2]) * 1000, 2)],
                    "seed_rgb": [round(float(x), 3) for x in rgb[seed]],
                    "seed_d_skin": round(float(d_skin[seed]), 4)}
        for thr in (0.12, 0.16, 0.20, 0.25, 0.30):
            allowed = (lab == 0) & (d_skin > thr) & (d2 < 0.030 ** 2)
            m = grow(seed, allowed)
            ys, zs = cen[m, 1], cen[m, 2]
            if len(ys) < 20:
                side_rec["thr_%.2f" % thr] = {"faces": int(len(ys))}
                continue
            side_rec["thr_%.2f" % thr] = {
                "faces": int(len(ys)),
                "y_range_mm": [round(float(ys.min()) * 1000, 2),
                               round(float(ys.max()) * 1000, 2)],
                "z_range_mm": [round(float(zs.min()) * 1000, 2),
                               round(float(zs.max()) * 1000, 2)],
                "width_mm": round(float(ys.max() - ys.min()) * 1000, 2),
                "height_mm": round(float(zs.max() - zs.min()) * 1000, 2),
                "width_frac_head": round(float((ys.max() - ys.min()) / hh), 4),
                "height_frac_head": round(float((zs.max() - zs.min()) / hh), 4),
                "area_mm2": round(float(area[m].sum()) * 1e6, 2),
            }
        # x depth of the painted region vs the surrounding pale face, so the cap can be
        # pushed behind the plate by a measured amount
        allowed = (lab == 0) & (d_skin > 0.20) & (d2 < 0.030 ** 2)
        m = grow(seed, allowed)
        pale = (lab == 0) & (d_skin < 0.10) & (d2 < 0.030 ** 2)
        side_rec["depth"] = {
            "paint_x_mm": [round(float(np.quantile(cen[m, 0], q)) * 1000, 2)
                           for q in (0.05, 0.5, 0.95)] if m.sum() else None,
            "pale_x_mm": [round(float(np.quantile(cen[pale, 0], q)) * 1000, 2)
                          for q in (0.05, 0.5, 0.95)] if pale.sum() else None,
            "paint_faces": int(m.sum()), "pale_faces": int(pale.sum()),
        }
        rec["per_side"][side] = side_rec

    with open(os.path.join(out, "r7_02_anime_eyegrow.json"), "w",
              encoding="utf-8") as f:
        json.dump(rec, f, indent=1, default=float)
    L.log("EYEGROW_OK", json.dumps({
        "anchors": rec["anchors"],
        "size": {s: rec["per_side"][s].get("thr_0.20") for s in rec["per_side"]},
        "depth": {s: rec["per_side"][s]["depth"] for s in rec["per_side"]}},
        default=float))
    sys.stdout.flush()
    os._exit(0)


main()

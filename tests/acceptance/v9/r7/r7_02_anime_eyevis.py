"""R7-02-ANIME-FIX: which mesh faces are actually VISIBLE at the eyes?

The projection route (r7_02_anime_eyepix.py) is geometric: it tints every pixel that a
SKIN face projects onto, including skin hidden behind the fringe.  On this asset the
orange fringe hangs over both eyes, so a projected-skin restriction still lets fringe
pixels into the classification and the "iris" blob then merges with the hair.

This probe removes the ambiguity the only way that cannot be argued with: it ray-casts
the close-up camera through every pixel of the eye band and records the FIRST HIT face.
Only faces that win the depth test are visible, so what the render shows is exactly what
this returns.  Per visible face it reports the partition label, the sampled Base Color and
the rendered pixel colour, so the painted iris can be located on the mesh with the hair
provably excluded (hair faces lose the depth test, or carry label HAIR).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_anime_eyevis.py -- \
      --blend <merged.blend> --out <evidence dir> --run <run dir> [--res 512]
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
    d = {"res": "512"}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            d[a[i][2:].replace("-", "_")] = a[i + 1]
            i += 2
        else:
            i += 1
    return d


def wjson(p, o):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, indent=1, default=float)


def main():
    A = args()
    out, run = A["out"], A["run"]
    res = int(A["res"])
    with open(os.path.join(out, "r7_02_partition.json"), encoding="utf-8") as f:
        prt = json.load(f)
    lab = np.load(os.path.join(out, "r7_02_labels.npz"))["labels"]
    with open(os.path.join(out, "r7_02_anime_eyescan.json"), encoding="utf-8") as f:
        scan = json.load(f)
    cam = scan["closeup_camera"]
    ortho = float(cam["ortho_scale"])
    ccen = [float(v) for v in cam["center"]]

    L.open_blend(A["blend"])
    ob = L.mesh_object()[0]
    cow, tris, uvs, mi = L.mesh_arrays(ob)
    cen, nrm, area = L.face_frames(cow, tris)
    rgb, tex = L.face_rgb(ob, uvs, tris, mi)
    rgb = np.nan_to_num(rgb, nan=0.5)
    hue, sat, val = L.to_hsv(rgb)
    nf = len(tris)
    if len(lab) != nf:
        raise RuntimeError("labels %d != faces %d" % (len(lab), nf))
    chin = float(prt["landmarks"]["chin_z"])
    head_h = float(prt["landmarks"]["head_height"])
    names = {v: k for k, v in (("SKIN", 0), ("HAIR", 1), ("CLOTHING", 2),
                               ("SHOES", 3), ("ORNAMENT", 4))}

    # camera basis, identical to the front view used for closeup_front.png
    from mathutils import Vector
    loc = Vector([ccen[0] + 0.5, ccen[1], ccen[2]])
    fwd = (Vector(ccen) - loc).normalized()
    right = fwd.cross(Vector((0.0, 0.0, 1.0))).normalized()
    up = right.cross(fwd).normalized()
    mpp = ortho / float(res)

    band = ((cen[:, 2] - chin) / head_h >= 0.10) & ((cen[:, 2] - chin) / head_h <= 0.85)
    band |= (np.abs(cen[:, 2] - ccen[2]) <= 0.5 * ortho)
    vids = np.unique(tris[band].ravel())
    sub_co = cow[vids].astype(np.float64)
    pc = np.stack([(sub_co - np.array(loc)) @ np.array(right),
                   (sub_co - np.array(loc)) @ np.array(up)], axis=1)

    # only cast inside the projected band of candidate vertices (plus margin)
    u0 = int(np.floor(np.min(pc[:, 0] / mpp) + res / 2.0)) - 4
    u1 = int(np.ceil(np.max(pc[:, 0] / mpp) + res / 2.0)) + 4
    v0 = int(np.floor(res / 2.0 - np.max(pc[:, 1] / mpp))) - 4
    v1 = int(np.ceil(res / 2.0 - np.min(pc[:, 1] / mpp))) + 4
    u0, u1 = max(0, u0), min(res - 1, u1)
    v0, v1 = max(0, v0), min(res - 1, v1)

    dg = bpy.context.evaluated_depsgraph_get()
    sc = bpy.context.scene
    rows = np.arange(v0, v1 + 1)
    cols = np.arange(u0, u1 + 1)
    hits = np.full((len(rows), len(cols)), -1, dtype=np.int64)
    hit_pt = np.zeros((len(rows), len(cols), 3), dtype=np.float64)
    for i, r in enumerate(rows):
        dv = (res / 2.0 - (r + 0.5)) * mpp
        for j, c in enumerate(cols):
            du = ((c + 0.5) - res / 2.0) * mpp
            origin = loc + right * du + up * dv
            ok, pos, nor, idx, obj, mat = sc.ray_cast(dg, origin, fwd)
            if ok:
                hits[i, j] = idx
                hit_pt[i, j] = [pos.x, pos.y, pos.z]
    n_hit = int((hits >= 0).sum())
    vis = hits[hits >= 0]
    uu, vv = np.meshgrid(cols, rows)
    Y = (uu[hits >= 0] + 0.5 - res / 2.0) * mpp + ccen[1]
    Z = (res / 2.0 - (vv[hits >= 0] + 0.5)) * mpp + ccen[2]

    rec = {"schema": "r7_02_anime_eyevis.v1", "blend": A["blend"],
           "blend_sha256": L.fsha(A["blend"]),
           "res": res, "ortho_scale": ortho, "mpp_mm": round(mpp * 1000, 5),
           "camera_center": ccen, "cast_window": [int(u0), int(u1), int(v0), int(v1)],
           "rays": int((u1 - u0 + 1) * (v1 - v0 + 1)), "hits": n_hit,
           "texture_sources": tex}

    # ---- per-label visible pixel counts ------------------------------------
    lab_vis = lab[vis]
    rec["visible_by_label"] = {names[k]: int((lab_vis == k).sum())
                               for k in sorted(names)}
    rec["visible_faces"] = int(len(np.unique(vis)))

    # ---- the eye band: what is visible there, and what colour is it --------
    frac = (Z - chin) / head_h
    eye_band = (frac >= 0.25) & (frac <= 0.75) & (np.abs(Y) > 0.006) & (np.abs(Y) < 0.050)
    bi = np.where(eye_band)[0]
    rec["eye_band"] = {"pixels": int(len(bi))}
    if len(bi):
        l_ = lab_vis[bi]
        f_ = vis[bi]
        rec["eye_band"]["by_label"] = {names[k]: int((l_ == k).sum())
                                       for k in sorted(names)}
        rec["eye_band"]["y_range_mm"] = [round(float(Y[bi].min()) * 1000, 2),
                                         round(float(Y[bi].max()) * 1000, 2)]
        rec["eye_band"]["z_range_mm"] = [round(float(Z[bi].min()) * 1000, 2),
                                         round(float(Z[bi].max()) * 1000, 2)]
        # colour classes over VISIBLE SKIN faces only
        sk = l_ == 0
        rec["eye_band"]["skin_pixels"] = int(sk.sum())
        if sk.sum():
            cols_rgb = rgb[f_[sk]]
            v2 = val[f_[sk]]
            s2 = sat[f_[sk]]
            rec["eye_band"]["skin_rgb_med"] = [round(float(x), 4) for x in
                                               np.median(cols_rgb, axis=0)]
            rec["eye_band"]["skin_rgb_p05"] = [round(float(x), 4) for x in
                                               np.quantile(cols_rgb, 0.05, axis=0)]
            rec["eye_band"]["skin_val_med"] = round(float(np.median(v2)), 4)
            rec["eye_band"]["skin_sat_med"] = round(float(np.median(s2)), 4)
            for lo, hi, tag in ((0.0, 0.15, "dark"), (0.15, 0.35, "dim"),
                                (0.35, 0.60, "mid"), (0.60, 1.01, "bright")):
                m = (v2 >= lo) & (v2 < hi)
                rec["eye_band"]["val_%s_px" % tag] = int(m.sum())
            # the iris is the DARK, SATURATED part of the visible skin in the eye band
            pale = np.median(cols_rgb[v2 > 0.65], axis=0) if (v2 > 0.65).sum() > 50 \
                else np.median(cols_rgb, axis=0)
            rec["eye_band"]["pale_visible_skin_rgb"] = [round(float(x), 4) for x in pale]
            d_pale = np.linalg.norm(cols_rgb - pale[None, :], axis=1)
            iris = (d_pale > 0.20) & (v2 < 0.62) & (s2 > 0.30)
            rec["eye_band"]["iris_rule"] = {"d_pale_min": 0.20, "val_max": 0.62,
                                            "sat_min": 0.30}
            rec["eye_band"]["iris_pixels"] = int(iris.sum())
            # `iris` is indexed over the VISIBLE SKIN pixels only, so the coordinates
            # have to be subset the same way before they can be compared.
            Ys, Zs = Y[bi][sk], Z[bi][sk]
            per_side = {}
            for side, sgn in (("L", -1.0), ("R", 1.0)):
                m = iris & (np.sign(Ys) == sgn)
                if m.sum() < 30:
                    per_side[side] = {"pixels": int(m.sum()), "detected": False}
                    continue
                ys, zs = Ys[m], Zs[m]
                per_side[side] = {
                    "pixels": int(m.sum()), "detected": True,
                    "center_y_mm": round(float(ys.mean()) * 1000, 2),
                    "center_z_mm": round(float(zs.mean()) * 1000, 2),
                    "y_range_mm": [round(float(ys.min()) * 1000, 2),
                                   round(float(ys.max()) * 1000, 2)],
                    "z_range_mm": [round(float(zs.min()) * 1000, 2),
                                   round(float(zs.max()) * 1000, 2)],
                    "width_mm": round(float(ys.max() - ys.min()) * 1000, 2),
                    "height_mm": round(float(zs.max() - zs.min()) * 1000, 2),
                    "frac_z": round(float((zs.mean() - chin) / head_h), 4),
                    "frac_z_range": [round(float((zs.min() - chin) / head_h), 4),
                                     round(float((zs.max() - chin) / head_h), 4)],
                }
            rec["eye_band"]["per_side"] = per_side

    # ---- dump the visibility map so it can be drawn on the close-up --------
    np.savez_compressed(os.path.join(run, "eyescan", "visibility.npz"),
                        hits=hits.astype(np.int32),
                        rows=rows.astype(np.int32), cols=cols.astype(np.int32),
                        hit_pt=hit_pt.astype(np.float32))
    rec["visibility_npz"] = os.path.join(run, "eyescan", "visibility.npz")
    wjson(os.path.join(out, "r7_02_anime_eyevis.json"), rec)
    L.log("EYEVIS_OK", json.dumps({
        "rays": rec["rays"], "hits": n_hit,
        "visible_by_label": rec["visible_by_label"],
        "eye_band": rec.get("eye_band", {}).get("per_side")}, default=float))
    sys.stdout.flush()
    os._exit(0)


main()

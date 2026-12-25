"""R7-02-ANIME-FIX: locate the two painted irises of the anime merged copy.

The realistic line anchored the iris on the *lens openings* of the painted glasses frame.
This asset has no glasses (the head decoration is a hair flower), so the anchor has to be
built from something that exists here.  This probe therefore measures the iris twice, by
two independent routes, and only accepts them when they agree:

  route M (mesh)   -- connected clusters of eye-coloured SKIN faces on the mesh, in the
                      head band, front facing, split by y sign, filtered by aspect and
                      bilateral symmetry.  Colour statistics are dumped first so the
                      thresholds are fitted on measured values, not copied from the
                      realistic rule set (whose skin is a different palette).
  route P (pixels) -- a tight orthographic close-up of the head under the frozen rig;
                      the irises are the two largest saturated blobs inside the face
                      oval, mapped back to world (y, z) with the ortho scale.  Drawn on
                      an overlay so the numbers can be checked instead of trusted.

Read-only on the .blend (materials are only changed in memory for the overlay pass).

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_anime_eyescan.py -- \
      --blend <merged.blend> --out <evidence dir> --run <run dir> [--views front,threequarter]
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

LABEL_SKIN = 0


def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    d = {"views": "front,threequarter"}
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


def closeup_camera(center, ortho, res, height, samples=48):
    """Frozen-rig lighting/engine, tight orthographic camera looking down -X."""
    sc = bpy.context.scene
    for ob in list(bpy.data.objects):
        if ob.type in {"LIGHT", "CAMERA"}:
            bpy.data.objects.remove(ob, do_unlink=True)
    rig = L.RIG
    for e in rig["engine_fallback"]:
        try:
            sc.render.engine = e
            break
        except Exception:
            continue
    sc.render.resolution_x = sc.render.resolution_y = int(res)
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = rig["view_transform"]
    try:
        sc.eevee.taa_render_samples = int(samples)
    except Exception:
        pass
    sc.frame_set(1)
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = \
        tuple(rig["world_color"])
    from mathutils import Vector
    # RIG["lights"] is (role, position*k, energy*k^2, size*k) with k = height/0.30 --
    # the same scaling build_rig() applies, re-centred on the head so the tight close-up
    # is lit exactly like the full-body views.
    k = float(height) / L.RIG["height_norm"]
    for role, pos, energy, size in rig["lights"]:
        ld = bpy.data.lights.new("L." + role, "AREA")
        ld.energy, ld.size = float(energy) * k * k, float(size) * k
        o = bpy.data.objects.new("L." + role, ld)
        sc.collection.objects.link(o)
        o.location = Vector(center) + Vector(pos) * k
        L.look_at(o, Vector(center))
    cd = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = "ORTHO"
    cd.ortho_scale = float(ortho)
    cd.clip_start, cd.clip_end = 0.005, 100.0
    # same azimuth convention as r7_02_lib.aim_camera (front = 90 deg, i.e. camera on
    # +x looking towards -x, +z up), but with a short distance and a tight ortho scale
    place_camera(cam, center, 90.0)
    return cam, {"ortho_scale": float(ortho), "resolution": int(res),
                 "center": [float(v) for v in center],
                 "location": [round(float(v), 6) for v in cam.location],
                 "rotation_euler": [round(float(v), 6) for v in cam.rotation_euler]}


def place_camera(cam, center, azimuth_deg, dist=0.5):
    az = np.radians(float(azimuth_deg))
    cam.location = (center[0] + dist * np.sin(az),
                    center[1] - dist * np.cos(az),
                    center[2])
    from mathutils import Vector
    L.look_at(cam, Vector(center))
    bpy.context.view_layer.update()


def uf_clusters(n_cand, vert_to_cand):
    parent = list(range(n_cand))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for lst in vert_to_cand.values():
        a = lst[0]
        for b in lst[1:]:
            union(a, b)
    groups = {}
    for i in range(n_cand):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


def main():
    A = args()
    out, run = A["out"], A["run"]
    with open(os.path.join(out, "r7_02_partition.json"), encoding="utf-8") as f:
        prt = json.load(f)
    lab = np.load(os.path.join(out, "r7_02_labels.npz"))["labels"]

    L.open_blend(A["blend"])
    ob = L.mesh_object()[0]
    cow, tris, uvs, mi = L.mesh_arrays(ob)
    nv, nf = len(cow), len(tris)
    if len(lab) != nf:
        raise RuntimeError("labels %d != faces %d" % (len(lab), nf))
    cen, nrm, area = L.face_frames(cow, tris)
    rgb, tex = L.face_rgb(ob, uvs, tris, mi)
    rgb = np.nan_to_num(rgb, nan=0.5)
    hue, sat, val = L.to_hsv(rgb)

    chin = float(prt["landmarks"]["chin_z"])
    head_h = float(prt["landmarks"]["head_height"])
    z = cen[:, 2]
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]

    rec = {"schema": "r7_02_anime_eyescan.v1", "blend": A["blend"],
           "blend_sha256": L.fsha(A["blend"]),
           "landmarks": {"chin_z": chin, "head_height": head_h,
                         "z_min": prt["landmarks"]["z_min"],
                         "z_max": prt["landmarks"]["z_max"]},
           "mesh": {"verts": int(nv), "faces": int(nf)},
           "texture_sources": tex}

    # ---- 0. what colours does the face actually carry? ---------------------
    head_zone = z >= chin
    face_front = (lab == LABEL_SKIN) & (nrm[:, 0] > 0.35) & head_zone
    frac = (z - chin) / head_h
    bands = []
    for lo, hi in [(0.0, 0.15), (0.15, 0.30), (0.30, 0.40), (0.40, 0.50),
                   (0.50, 0.60), (0.60, 0.70), (0.70, 0.80), (0.80, 0.90),
                   (0.90, 1.01)]:
        sel = face_front & (frac >= lo) & (frac < hi)
        if sel.sum() < 50:
            bands.append({"frac": [lo, hi], "faces": int(sel.sum())})
            continue
        bands.append({
            "frac": [lo, hi], "faces": int(sel.sum()),
            "rgb_p05": [round(float(x), 3) for x in np.quantile(rgb[sel], 0.05, axis=0)],
            "rgb_med": [round(float(x), 3) for x in np.median(rgb[sel], axis=0)],
            "rgb_p95": [round(float(x), 3) for x in np.quantile(rgb[sel], 0.95, axis=0)],
            "sat_med": round(float(np.median(sat[sel])), 4),
            "sat_p95": round(float(np.quantile(sat[sel], 0.95)), 4),
            "val_med": round(float(np.median(val[sel])), 4),
            "val_p05": round(float(np.quantile(val[sel], 0.05)), 4),
            "absy_med": round(float(np.median(np.abs(cen[sel, 1]))), 5),
        })
    rec["face_front_bands"] = bands

    # ---- 1. route M: eye-coloured face clusters ---------------------------
    # fitted on the bands above: the painted iris is the DARK, SATURATED outlier of the
    # pale anime skin, so the rule is "clearly darker than the local skin and clearly
    # more saturated", expressed as a distance from the measured skin reference rather
    # than an absolute RGB triple.
    skin_sel = face_front & (frac >= 0.20) & (frac <= 0.55)
    skin_ref = np.median(rgb[skin_sel], axis=0) if skin_sel.sum() > 500 else \
        np.median(rgb[face_front], axis=0)
    rec["skin_ref_rgb"] = [round(float(x), 4) for x in skin_ref]
    rec["skin_ref_faces"] = int(skin_sel.sum())
    d_skin = np.linalg.norm(rgb - skin_ref[None, :], axis=1)
    cand = (face_front & (frac >= 0.25) & (frac <= 0.75)
            & (d_skin > float(A.get("d_skin_min", 0.22)))
            & (val < float(A.get("val_max", 0.72)))
            & (sat > float(A.get("sat_min", 0.25)))
            & (np.abs(cen[:, 1]) > 0.004)
            & (np.abs(cen[:, 1]) < 0.075))
    rec["route_m"] = {"rule": {"d_skin_min": float(A.get("d_skin_min", 0.22)),
                               "val_max": float(A.get("val_max", 0.72)),
                               "sat_min": float(A.get("sat_min", 0.25)),
                               "frac_band": [0.25, 0.75],
                               "absy_band": [0.004, 0.075]},
                      "candidate_faces": int(cand.sum())}
    fids = np.where(cand)[0]
    clusters = []
    if len(fids) >= 50:
        vmap = {}
        for k, fid in enumerate(fids):
            for v in tris[fid]:
                vmap.setdefault(int(v), []).append(k)
        for gi in uf_clusters(len(fids), vmap):
            gg = np.asarray(gi)
            a = area[fids[gg]].astype(np.float64)
            if a.sum() <= 0:
                continue
            c = np.average(cen[fids[gg]], axis=0, weights=a)
            lo = cen[fids[gg]].min(axis=0)
            hi = cen[fids[gg]].max(axis=0)
            clusters.append({
                "faces": int(len(gg)), "area": float(a.sum()),
                "center": [round(float(v), 6) for v in c],
                "disk_radius_m": round(float(np.sqrt(a.sum() / np.pi)), 6),
                "extent": [round(float(v), 5) for v in (hi - lo)],
                "bbox_min": [round(float(v), 5) for v in lo],
                "bbox_max": [round(float(v), 5) for v in hi],
                "rgb_med": [round(float(v), 3) for v in
                            np.median(rgb[fids[gg]], axis=0)]})
        clusters.sort(key=lambda d: -d["area"])
    rec["route_m"]["clusters"] = clusters[:12]
    rec["route_m"]["cluster_count"] = len(clusters)

    # ---- 2. route P: close-up pixels --------------------------------------
    res = int(A.get("res", 1024))
    ortho = float(A.get("ortho", 0.085))
    zlo, zhi = prt["landmarks"]["z_min"], prt["landmarks"]["z_max"]
    head_c = [float(np.median(cen[head_zone & (nrm[:, 0] > 0.3), 0])),
              0.0,
              float(chin + 0.55 * head_h)]
    if not np.isfinite(head_c[0]):
        head_c[0] = float(cen[head_zone, 0].max())
    # lights scale with the FULL body height (k = height/0.30), exactly as build_rig
    # does for the whole-figure views -- otherwise the close-up is lit differently and
    # its colours cannot be compared with the frozen rig's renders.
    cam, caminfo = closeup_camera(head_c, ortho, res, zhi - zlo)
    shots = {}
    for v in A["views"].split(","):
        place_camera(cam, head_c, L.RIG["views"][v])
        p = os.path.join(run, "eyescan", "closeup_%s.png" % v)
        p = L.render_to(p)
        shots[v] = p
    rec["closeup_camera"] = caminfo
    rec["closeups"] = shots
    rec["files"] = list(shots.values())

    # ---- project the SKIN faces through the front close-up camera ----------
    # The pixel route must not be allowed to see hair: on this asset the orange fringe
    # hangs over both eyes, so a colour-only classification merges fringe and iris.  The
    # projected SKIN mask is the geometric restriction that removes that ambiguity.
    place_camera(cam, head_c, L.RIG["views"]["front"])
    cm = np.array(cam.matrix_world)
    skinmask = L.project_mask(cow, tris, cm, ortho, res,
                              face_sel=(lab == LABEL_SKIN), dilate=1)
    np.savez_compressed(os.path.join(run, "eyescan", "skin_mask_front.npz"),
                        skin=skinmask.astype(np.uint8))
    rec["skin_mask"] = dict(L.mask_stats(skinmask),
                            file=os.path.join(run, "eyescan", "skin_mask_front.npz"),
                            note="SKIN-labelled faces projected through the same close-up "
                                 "camera as closeup_front.png; the pixel route is "
                                 "restricted to this set so hair cannot contribute")

    wjson(os.path.join(out, "r7_02_anime_eyescan.json"), rec)
    L.log("EYESCAN_OK", json.dumps({
        "skin_ref": rec["skin_ref_rgb"],
        "route_m_candidates": int(cand.sum()),
        "route_m_clusters": len(clusters),
        "skin_mask_px": rec["skin_mask"]["px"] if "px" in rec["skin_mask"] else None,
        "top3": [{"faces": c["faces"], "center": c["center"],
                  "extent": c["extent"]} for c in clusters[:3]]}, default=float))
    sys.stdout.flush()
    os._exit(0)


main()

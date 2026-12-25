"""R7-02 eye probe: measure the local face surface and the painted eye/frame
footprint on the merged working copy (read-only).

This is the measurement pass that fixes the *rules* for the eye-socket carve and the
surface-conforming frame.  It never writes the .blend; it prints numbers, saves a
small npz with the surface height grid (so the carve stage does not have to re-sample
the 8192^2 textures) and renders two close-ups under the frozen rig for visual check.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_eyeprobe.py -- \
      <merged.blend> <partition.json> <labels.npz> <freeze.json> <out.json> <out.npz> <run dir>

Per side it measures:
  * surface_x(y,z): max-x of SKIN face centroids on a 0.4 mm grid around the texture
    eye centre (the BVH ray hit the lead measured, but restricted to SKIN labels so
    bangs/fringe cannot masquerade as the face);
  * the radius histogram of dark skin faces -> painted iris + painted frame ring;
  * for candidate (globe radius, aperture) the centre depth that keeps the sphere
    behind the skin everywhere outside the aperture, and the resulting cornea
    protrusion (this is what decides the frozen eye rule).
The close-up render is classified as well, so the aperture rule can be tied to the
painted eye in pixels as well as to the anatomy ratio.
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
CELL = 0.0004          # 0.4 mm surface grid
SPAN = 0.026           # +-26 mm around the eye centre


def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    d = {}
    keys = ["blend", "part_json", "lab_npz", "freeze", "out", "outnpz", "run"]
    for k, v in zip(keys, a):
        d[k] = v
    return d


def apply_frozen_rig(frz, cam_center, ortho_scale, res):
    """Frozen lights/world/engine, but a tight camera for the eye close-up."""
    sc = bpy.context.scene
    for ob in list(bpy.data.objects):
        if ob.type in {"LIGHT", "CAMERA"}:
            bpy.data.objects.remove(ob, do_unlink=True)
    for e in L.RIG["engine_fallback"]:
        try:
            sc.render.engine = e
            break
        except Exception:
            continue
    sc.render.resolution_x = sc.render.resolution_y = int(res)
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = bool(frz["film_transparent"])
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = frz["view_transform"]
    try:
        sc.eevee.taa_render_samples = int(frz["samples"])
    except Exception:
        pass
    sc.frame_set(1)
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = tuple(frz["world_color"])
    from mathutils import Vector
    for lg in frz["lights"]:
        ld = bpy.data.lights.new("L." + lg["role"], "AREA")
        ld.energy, ld.size = float(lg["energy"]), float(lg["size"])
        o = bpy.data.objects.new("L." + lg["role"], ld)
        sc.collection.objects.link(o)
        o.location = Vector(lg["location"])
        L.look_at(o, Vector(frz["camera_center"]))
    cd = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = "ORTHO"
    cd.ortho_scale = float(ortho_scale)
    cd.clip_start, cd.clip_end = 0.005, 100.0
    cam.location = (float(cam_center[0]) + 3.0, float(cam_center[1]), float(cam_center[2]))
    L.look_at(cam, Vector(cam_center))
    bpy.context.view_layer.update()
    return cam, cd


def main():
    A = args()
    with open(A["part_json"], encoding="utf-8") as f:
        part = json.load(f)
    with open(A["freeze"], encoding="utf-8") as f:
        frz = json.load(f)
    lab = np.load(A["lab_npz"])["labels"]

    L.open_blend(A["blend"])
    obs = L.mesh_object()
    ob = obs[0]
    M = np.array(ob.matrix_world, dtype=np.float64)
    rec = {
        "schema": "r7_02_eyeprobe.v1",
        "blend": A["blend"], "blend_sha256": L.fsha(A["blend"]),
        "objects": [{"name": o.name, "faces": len(o.data.polygons)} for o in obs],
        "object": ob.name,
        "matrix_is_identity": bool(np.allclose(M, np.eye(4), atol=1e-9)),
        "labels_npz": A["lab_npz"], "labels_npz_sha256": L.fsha(A["lab_npz"]),
        "freeze_json": A["freeze"], "freeze_rig_sha256": frz["rig_sha256"],
        "grid": {"cell_m": CELL, "span_m": SPAN},
        "eyes": {},
    }

    cow, tris, uvs, mi = L.mesh_arrays(ob)
    cen, nrm, area = L.face_frames(cow, tris)
    if len(lab) != len(tris):
        raise RuntimeError("label/mesh face count mismatch %d != %d" % (len(lab), len(tris)))
    rgb, tex = L.face_rgb(ob, uvs, tris, mi)
    hue, sat, val = L.to_hsv(np.nan_to_num(rgb, nan=0.5))
    rec["texture_sources"] = tex
    rec["mesh"] = {"verts": int(len(cow)), "tris": int(len(tris))}

    skin = (lab == LABEL_SKIN) & (nrm[:, 0] > 0.15) & (cen[:, 0] > 0.02)
    n_cell = int(round(2 * SPAN / CELL)) + 1
    grids, surf_fns = {}, {}
    for side in ("L", "R"):
        e = part["eyes"][side]
        cy, cz = float(e["center"][1]), float(e["center"][2])
        dy = cen[:, 1] - cy
        dz = cen[:, 2] - cz
        in_box = skin & (np.abs(dy) <= SPAN) & (np.abs(dz) <= SPAN)
        idx_y = np.clip(np.round((dy[in_box] + SPAN) / CELL).astype(np.int64), 0, n_cell - 1)
        idx_z = np.clip(np.round((dz[in_box] + SPAN) / CELL).astype(np.int64), 0, n_cell - 1)
        # NOTE: np.maximum.at propagates NaN, so the grid starts at -inf and is
        # converted to NaN afterwards.
        g = np.full((n_cell, n_cell), -np.inf)
        np.maximum.at(g, (idx_z, idx_y), cen[in_box, 0])
        g[~np.isfinite(g)] = np.nan
        grids[side] = g
        cx_axis = g[n_cell // 2, n_cell // 2]
        if not np.isfinite(cx_axis):
            d2 = (np.abs(dy) <= 0.002) & (np.abs(dz) <= 0.002) & skin
            cx_axis = float(np.median(cen[d2, 0]))
        rec["eyes"][side] = {
            "texture_center": [round(float(v), 6) for v in e["center"]],
            "px_radius_from_texture": round(float(e["radius"]), 6),
            "surface_x_at_axis": round(float(cx_axis), 6),
            "skin_faces_in_box": int(in_box.sum()),
            "grid_fill_frac": round(float(np.mean(np.isfinite(g))), 4),
        }
        # radial extent of the skin surface: how far must the globe go to stay hidden
        prof = []
        for dz_mm in range(-16, 17, 2):
            row = []
            for dy_mm in range(-16, 17, 2):
                iy = int(round((dy_mm / 1000.0 + SPAN) / CELL))
                iz = int(round((dz_mm / 1000.0 + SPAN) / CELL))
                v = g[iz, iy] if (0 <= iy < n_cell and 0 <= iz < n_cell) else np.nan
                row.append(None if not np.isfinite(v) else round((v - cx_axis) * 1000, 2))
            prof.append(row)
        rec["eyes"][side]["surface_profile_dx_mm"] = {
            "dz_mm": list(range(-16, 17, 2)), "dy_mm": list(range(-16, 17, 2)),
            "rows": prof}

        # ---- dark faces: painted iris + painted frame ring (front skin only)
        box_all = (np.abs(dy) <= SPAN) & (np.abs(dz) <= SPAN) & (nrm[:, 0] > 0.15) \
            & (cen[:, 0] > 0.02)
        for tag, vmax in (("dark30", 0.30), ("dark18", 0.18), ("dark10", 0.10)):
            sel = box_all & (val < vmax)
            rad = np.sqrt(dy[sel] ** 2 + dz[sel] ** 2) * 1000.0
            hist, _edges = np.histogram(rad, bins=np.arange(0, SPAN * 1000 + 1, 1.0))
            rec["eyes"][side][tag] = {
                "faces": int(sel.sum()),
                "r90_mm": round(float(np.percentile(rad, 90)), 3) if sel.sum() else None,
                "r50_mm": round(float(np.percentile(rad, 50)), 3) if sel.sum() else None,
                "counts_per_mm": [int(x) for x in hist],
            }
        # bright + desaturated = painted sclera
        sel = box_all & (val > 0.45) & (sat < 0.22)
        rad = np.sqrt(dy[sel] ** 2 + dz[sel] ** 2) * 1000.0
        hist, _edges = np.histogram(rad, bins=np.arange(0, SPAN * 1000 + 1, 1.0))
        rec["eyes"][side]["sclera"] = {
            "faces": int(sel.sum()),
            "r90_mm": round(float(np.percentile(rad, 90)), 3) if sel.sum() else None,
            "r50_mm": round(float(np.percentile(rad, 50)), 3) if sel.sum() else None,
            "counts_per_mm": [int(x) for x in hist],
        }

        # ---- globe placement candidates ------------------------------------
        def surf_x(dy_mm, dz_mm):
            iy = int(round((dy_mm / 1000.0 + SPAN) / CELL))
            iz = int(round((dz_mm / 1000.0 + SPAN) / CELL))
            if 0 <= iy < n_cell and 0 <= iz < n_cell and np.isfinite(g[iz, iy]):
                return g[iz, iy]
            return None

        surf_fns[side] = surf_x
        res = []
        offs = np.arange(-24, 24 + 1e-9, 1.0)
        for r_mm in (7.0, 7.8, 8.4, 9.0, 10.0, 11.237):
            for aw_mm, ah_mm in ((8.0, 3.2), (8.75, 3.6), (9.0, 3.6), (9.75, 3.6),
                                 (9.75, 4.0), (10.5, 4.0)):
                need, at = -1e9, None
                for dzv in offs:
                    for dyv in offs:
                        if (dyv / aw_mm) ** 2 + (dzv / ah_mm) ** 2 < 1.0:
                            continue
                        rr2 = dyv ** 2 + dzv ** 2
                        if rr2 >= r_mm ** 2:
                            continue
                        xs = surf_x(dyv, dzv)
                        if xs is None:
                            continue
                        d_need = (cx_axis - xs) * 1000.0 + np.sqrt(r_mm ** 2 - rr2) + 0.20
                        if d_need > need:
                            need, at = d_need, (round(float(dyv), 2), round(float(dzv), 2))
                if need < -1e8:
                    continue
                res.append({
                    "globe_radius_mm": r_mm,
                    "aperture_half_w_mm": aw_mm, "aperture_half_h_mm": ah_mm,
                    "required_centre_depth_mm": round(float(need), 3),
                    "binding_point_dy_dz_mm": at,
                    "cornea_apex_mm_beyond_axis_surface": round(float(r_mm - need), 3),
                    "vertical_globe_depth_at_rim_mm": round(
                        float(r_mm - np.sqrt(max(r_mm ** 2 - ah_mm ** 2, 0.0))), 3),
                    "canthus_gap_mm": round(float(aw_mm - r_mm), 3),
                })
        rec["eyes"][side]["globe_placement_candidates"] = res
        L.log("EYEPROBE", side, "surface_x", round(float(cx_axis), 6),
              "skin_faces", int(in_box.sum()), "fill", rec["eyes"][side]["grid_fill_frac"],
              "candidates", len(res))

    np.savez_compressed(A["outnpz"],
                        **{("grid_" + k): v.astype(np.float32) for k, v in grids.items()},
                        cell_m=np.float64(CELL), span_m=np.float64(SPAN))

    # ---- close-up renders (frozen rig, tight camera) -----------------------
    head_lo = float(part["landmarks"]["chin_z"])
    head_hi = float(part["landmarks"]["z_max"])
    cz_head = (head_lo + head_hi) / 2.0
    cy_head = float(part["eyes"]["L"]["center"][1] + part["eyes"]["R"]["center"][1]) / 2.0
    cx_head = float(part["eyes"]["L"]["center"][0] + part["eyes"]["R"]["center"][0]) / 2.0
    res = 1024
    ortho = 0.105
    cam, cd = apply_frozen_rig(frz, [cx_head, cy_head, cz_head], ortho, res)
    shots = {}
    for view, az in (("front", 90.0), ("threequarter", 135.0)):
        import math
        from mathutils import Vector
        a = math.radians(az)
        cam.location = (cx_head + 3.0 * math.sin(a), cy_head - 3.0 * math.cos(a), cz_head)
        L.look_at(cam, Vector([cx_head, cy_head, cz_head]))
        bpy.context.view_layer.update()
        p = L.render_to(os.path.join(A["run"], "eyeprobe", "closeup_%s.png" % view))
        shots[view] = p
    rec["closeups"] = shots
    rec["closeup_camera"] = {"ortho_scale": ortho, "resolution": res,
                             "center": [round(cx_head, 6), round(cy_head, 6),
                                        round(cz_head, 6)]}

    # ---- classify the front close-up: painted eye extents in mm ------------
    img = L.load_png(shots["front"])
    mm_per_px = ortho / res
    # ortho camera looks down -Z in camera space with (u right, v up); the image row 0
    # is the top after load_png's flip, so v_mm = (res/2 - row) * mm_per_px
    for side in ("L", "R"):
        ey = float(part["eyes"][side]["center"][1])
        ez = float(part["eyes"][side]["center"][2])
        # pixel position of the eye centre at the face plane
        uy = (ey - cy_head) / mm_per_px + res / 2.0
        uz = res / 2.0 - (ez - cz_head) / mm_per_px
        half = int(round(0.020 / mm_per_px))
        iy0, iy1 = int(uy) - half, int(uy) + half
        iz0, iz1 = int(uz) - half, int(uz) + half
        crop = img[max(iz0, 0):max(iz1, 0), max(iy0, 0):max(iy1, 0)]
        if crop.size == 0:
            continue
        lum = crop.mean(axis=2)
        mx = crop.max(axis=2)
        mn = crop.min(axis=2)
        sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
        dark = lum < 0.35
        sclera = (lum > 0.45) & (sat < 0.22)
        yy = (np.arange(crop.shape[1]) + (max(iy0, 0) - uy)) * mm_per_px
        zz = (uz - (np.arange(crop.shape[0]) + max(iz0, 0))) * mm_per_px
        rec["eyes"][side]["front_closeup"] = {
            "crop_px": [int(crop.shape[1]), int(crop.shape[0])],
            "mm_per_px": round(mm_per_px, 5),
            "dark_px": int(dark.sum()), "sclera_px": int(sclera.sum()),
            "eye_union_px": int((dark | sclera).sum()),
        }
        for tag, m in (("dark", dark), ("sclera", sclera), ("union", dark | sclera),
                       ("dark_or_sclera_dark_dominant", dark)):
            if not m.any():
                continue
            rs = np.sqrt(yy[None, :] ** 2 + zz[:, None] ** 2)[m]
            gy = np.repeat(yy[None, :], crop.shape[0], axis=0)[m]
            gz = np.repeat(zz[:, None], crop.shape[1], axis=1)[m]
            rec["eyes"][side]["front_closeup"][tag] = {
                "width_mm": round(float(np.ptp(gy)), 2),
                "height_mm": round(float(np.ptp(gz)), 2),
                "r90_mm": round(float(np.percentile(rs, 90)), 2),
                "r_max_mm": round(float(rs.max()), 2),
                "y_span_mm": [round(float(gy.min()), 2), round(float(gy.max()), 2)],
                "z_span_mm": [round(float(gz.min()), 2), round(float(gz.max()), 2)],
            }
        L.log("EYECLOSEUP", side, rec["eyes"][side]["front_closeup"].get(
            "union", {}).get("width_mm"), rec["eyes"][side]["front_closeup"].get(
            "union", {}).get("height_mm"))

    os.makedirs(os.path.dirname(os.path.abspath(A["out"])), exist_ok=True)
    with open(A["out"], "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, default=float)
    L.log("EYEPROBE_OK", A["out"])
    sys.stdout.flush()
    os._exit(0)


main()

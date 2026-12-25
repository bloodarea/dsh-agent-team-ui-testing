"""R7-02: split the R7-01 merged character working copy into replaceable parts.

Three stages, run in this order (each is a separate Blender process):

  probe     -> structure + colour-band dump (r7_02_probe.py, kept separate)
  partition -> joint spatial/normal/texture/multi-view region labelling of every face;
               writes labels, per-part stats, partition diagnostics and the frozen
               rule set (hash).  Runs BEFORE any geometry is modified.
  freeze    -> frozen camera/light/engine/seed record + N>=3 repeat renders of the
               *unmodified* merged copy, baseline MAE on the pre-registered
               non-modified region, threshold = max baseline MAE + 1 code value,
               P99, over-threshold area, exclusion-mask hashes.
  split     -> build the part objects + the continuous skin object (part faces removed,
               boundaries capped), parent/origin/material/provenance records;
               save the working copy.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_split.py -- \
      <stage> --blend <merged.blend> --out <evidence dir> --run <run dir> \
      [--tag realistic] [--rules <rules.json>] [--repeats 4]

The source .blend is only ever opened read-only.
"""
import hashlib
import json
import math
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy
import numpy as np

import r7_02_lib as L
import r7_02_carve as C


def rules_for(part, A):
    """The frozen rule set with the measured landmarks spliced in."""
    rules = dict(DEFAULT_RULES)
    if part.get("rules"):
        # The eye / glasses sections are owned by r7_02_carve.py and are always taken
        # from DEFAULT_RULES, so a partition.json written by an older run cannot
        # silently shadow a newer eye rule.  Everything else comes from the partition.
        owned = ("eye", "glasses", "eye_band_crosscheck")
        for k in DEFAULT_RULES:
            if k in part["rules"] and k not in owned:
                rules[k] = part["rules"][k]
    for k in ("eye", "glasses", "eye_band_crosscheck"):
        rules[k] = dict(DEFAULT_RULES[k])
    if A.get("rules"):
        with open(A["rules"], encoding="utf-8") as f:
            rules.update(json.load(f))
    lm = part["landmarks"]
    rules["head_height"] = float(lm["head_height"])
    rules["chin_z"] = float(lm["chin_z"])
    rules["z_min"] = float(lm["z_min"])
    rules["z_max"] = float(lm["z_max"])
    return rules

# ---------------------------------------------------------------------------
# FROZEN partition rules.  Every threshold below is fixed *before* any split and
# is echoed (with a hash) into the partition evidence.  Values are relative to
# landmarks measured on the merged copy, never to the post-split result.
# ---------------------------------------------------------------------------
DEFAULT_RULES = {
    "schema": "r7_02_partition_rules.v1",
    "up_axis": "z",
    "facing": "+x",
    # vertical landmarks (world units); chin/cut come from the R7-01 merge report
    "chin_z": 0.345,
    "cut_z": 0.310,
    "head_top_pad": 0.0,
    # body landmarks expressed as fractions of the total height
    "hip_frac": 0.455,
    "shoe_frac": 0.085,
    # colour classification (linear RGB sampled from the Base Color texture)
    "cloth_dist_min": 0.190,
    # skin reference sample: the LOWER face (cheeks/mouth/chin), front facing.
    # Sampling a higher band lands on the hair-covered forehead: on this asset the
    # blonde hair sits within ~0.1 RGB of the skin, so the reference must come from
    # the bare face or the whole head inverts (observed in the first label render).
    "skin_ref": {"normal_front_min": 0.55, "z_lo_frac": 0.06, "z_hi_frac": 0.40,
                 "absy_frac": 0.45},
    # the hands sit in the shade of the arms and read ~0.1 darker than the face, so a
    # second skin reference is taken from the lateral extremity band (bare hands);
    # skin = the nearer of the two references.
    "hand_ref": {"absy_frac": 0.80, "z_lo": -0.10, "z_hi": 0.06, "normal_front_min": 0.20},
    # hair reference sample: the crown band, which is unambiguously hair
    "hair_ref": {"depth_frac": 0.18, "normal_front_min": 0.20},
    # the face oval can never be hair (protects brows / eyes / lips which are dark)
    "face_absy_frac": 0.62,
    "face_top_frac": 0.72,
    # hair falls in front of the shoulders; the curtain may extend below the cut
    "hair_curtain_drop": 0.12,
    "hair_margin": 0.030,
    # ornament = the belt, auto-located as the brightest narrow z band on the body
    "ornament_band_half": 0.014,
    "ornament_val_min": 0.42,
    "ornament_bright_val": 0.45,
    "ornament_min_frac": 0.25,
    # majority-vote smoothing passes over face adjacency
    "smooth_iters": 3,
    # ---- eye work (implemented in r7_02_carve.py) ---------------------------
    # The merged head carries no eyeball geometry: the eyes exist only in the Base
    # Color texture.  So the eyes are (a) located as brown face clusters on the mesh
    # and (b) given a real socket cut into the skin plus a real globe.
    # Every length below is a fraction of the measured head height (0.149823 m here)
    # except the explicitly metric ones.
    #   iris location : front-of-head SKIN faces whose Base Color is brown, saturated
    #                   and mid-dark; the two largest compact clusters either side of
    #                   y = 0 are the irises
    #   fissure       : measured from the close-up, the painted opening is 15 x 8 mm
    #                   => 0.100 / 0.053 of head height
    #   globe         : 24 mm on a 230 mm head => 0.104 (15.6 mm here); the globe fills
    #                   the fissure width, as an eyeball does
    #   cornea apex   : 0.4 mm proud of the face surface (measured after the carve)
    "eye": {
        "normal_front_min": 0.35,
        "brown_rg": 0.060, "brown_gb": 0.040,
        "sat_min": 0.50, "val_lo": 0.045, "val_hi": 0.38,
        # vertical band measured from the painted irises (z 0.4070 / 0.4072 with
        # chin 0.345 and head height 0.149823): 0.360-0.460 of head height above the
        # chin.  The old partition band (0.50-0.78) sat entirely ABOVE this and locked
        # onto the eyebrows -- the R7-02 root cause.
        "z_lo_frac": 0.360, "z_hi_frac": 0.460,
        "aspect_min": 0.60, "aspect_max": 2.40, "max_asymmetry_m": 0.006,
        "surface_grid_m": 0.0004, "surface_span_m": 0.028,
        "fissure_w_frac": 0.1000, "fissure_h_frac": 0.0530,
        "globe_dia_frac": 0.104,
        # protrusion measured from the LID PLANE (highest skin around the aperture),
        # because this asset's eye plate is recessed ~10 mm behind the lids
        # (globe fields are still measured and reported, but the eye parts are a
        #  geometric SPLIT of the painted eye region, not a rebuilt sphere)
        "cornea_protrusion_m": 0.0025,
        "lid_rim_margin": 1.15,
        "patch_scale": 1.18,
        # fix B: eyelid/lash cards are skin appendages -- HAIR components fully inside
        # this box around an eye are relabelled SKIN, which removes the loop that
        # encircled the eye
        # fix B (eyelid/lash cards -> SKIN) is measured and available, but NOT shipped:
        # it reaches 0.00442 vs 0.00447 for the closure-only fix while changing the HAIR
        # face count by 26,163 and the pre-existing skin border count from 351,257 to
        # 345,514.  Set to 2.6 to enable.
        "lid_relabel_scale": 0.0,
        "cap_recess_m": 0.0018,
        # MEASURED CLOSURE CHOICE.  Three closures were built and measured on the
        # eye-disc MAE against the pre-rework merged copy (lower is better):
        #   plain fan, 1.8 mm recess       0.03834   (z-fights with the curved plate)
        #   rim collar (fix A)             0.00558   but +68 open / +53 nm edges
        #   fan pushed 8 mm behind         0.00447   topology unchanged  <-- shipped
        # The collar was rejected on topology, not on appearance.
        "cap_collar": False,
        "cap_back_m": 0.0080,
        "cap_collar_inset_m": 0.0006,
        "cap_collar_back_m": 0.0008,
        # loops of skin that encircle an eye get their fan centre pushed this far back
        "cap_eye_radius_m": 0.016,
        "cap_eye_depth_m": 0.030,
        # The socket cap is a fan from the aperture rim to ONE recessed centre.  It has
        # to sit BEHIND the globe over the whole opening, otherwise the skin cap hides
        # the eye (measured: with a 5 mm recess the cap covered the globe completely).
        # 14 mm puts the fan behind the globe except for a thin sliver at the rim, which
        # is what the lid edge looks like anyway.
        "socket_depth_m": 0.0140,
        "iris_deg": 33.0, "pupil_deg": 14.0,
        "iris_rgb": [0.165, 0.082, 0.036],
        "pupil_rgb": [0.012, 0.010, 0.009],
        "sclera_rgb": [0.760, 0.735, 0.705],
    },
    # The frame's rim follows the PAINTED frame, measured from the close-up: the lens
    # opening is 28.2 x 23.2 mm and its centre sits 1.4 mm outboard and 4.4 mm below
    # the iris centre.  The tube path is snapped onto the measured face surface plus a
    # normal offset, so the frame is in front of the face instead of inside it.
    "glasses": {"rim_half_w_frac": 0.0941, "rim_half_h_frac": 0.0774,
                "outboard_offset_frac": 0.00924, "down_offset_frac": -0.02910,
                "rim_samples": 72, "tube_radius_m": 0.0012, "tube_segments": 8,
                "surface_offset_m": 0.0026, "temple_len_m": 0.068,
                "frame_rgb": [0.045, 0.042, 0.038],
                "metallic": 0.70, "roughness": 0.32},
    # The partition's own eye guess is kept only as a labelled cross-check; the
    # authoritative eye spec is r7_02_carve.json.  Its z band is corrected here
    # because the old band (0.50-0.78 of head height) sat entirely ABOVE the painted
    # eyes and therefore locked onto the eyebrows -- that is the R7-02 root cause.
    "eye_band_crosscheck": {"z_lo_frac": 0.36, "z_hi_frac": 0.50,
                            "absy_lo_frac": 0.08, "absy_hi_frac": 0.42,
                            "dark_val_max": 0.30},
}

PART_ORDER = ["HAIR", "CLOTHING", "SHOES", "ORNAMENT"]
LABEL = {"SKIN": 0, "HAIR": 1, "CLOTHING": 2, "SHOES": 3, "ORNAMENT": 4}
def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    d = {"stage": a[0], "repeats": 4, "tag": "realistic"}
    i = 1
    while i < len(a):
        if a[i].startswith("--"):
            k = a[i][2:].replace("-", "_")
            v = a[i + 1] if i + 1 < len(a) and not a[i + 1].startswith("--") else "1"
            d[k] = v
            i += 2
        else:
            i += 1
    d["repeats"] = int(d["repeats"])
    return d


def wjson(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, default=float)


# ===========================================================================
# partition
# ===========================================================================
def stage_partition(A):
    rules = dict(DEFAULT_RULES)
    if A.get("rules"):
        with open(A["rules"], encoding="utf-8") as f:
            rules.update(json.load(f))
    rr = dict(rules)          # round-trip through JSON to normalise before hashing
    rr = json.loads(json.dumps(rr))
    rules_hash = L.sha(rr)

    L.open_blend(A["blend"])
    ob = L.mesh_object()[0]
    cow, tris, uvs, mi = L.mesh_arrays(ob)
    cen, nrm, area = L.face_frames(cow, tris)
    rgb, tex_info = L.face_rgb(ob, uvs, tris, mi)
    hue, sat, val = L.to_hsv(np.nan_to_num(rgb, nan=0.5))
    nf, nv = len(tris), len(cow)

    z = cen[:, 2]
    z_min, z_max = float(cow[:, 2].min()), float(cow[:, 2].max())
    height = z_max - z_min
    chin = float(rules["chin_z"])
    cut = float(rules["cut_z"])
    head_h = z_max - chin
    hip = z_min + rules["hip_frac"] * height
    shoe_top = z_min + rules["shoe_frac"] * height

    # ---- reference colours -------------------------------------------------
    head_half_width = float(np.abs(cow[cow[:, 2] > chin][:, 1]).max())
    sr = rules["skin_ref"]
    sr_sel = ((nrm[:, 0] >= sr["normal_front_min"])
              & (z >= chin + sr["z_lo_frac"] * head_h)
              & (z <= chin + sr["z_hi_frac"] * head_h)
              & (np.abs(cen[:, 1]) <= sr["absy_frac"] * head_half_width))
    if sr_sel.sum() < 2000:
        sr_sel = (nrm[:, 0] >= 0.4) & (z >= chin) & (z <= chin + 0.5 * head_h)
    skin_ref = np.median(rgb[sr_sel], axis=0).astype(np.float32)
    hr2 = rules["hand_ref"]
    absy_body = float(np.abs(cow[:, 1]).max())
    hd_sel = ((np.abs(cen[:, 1]) >= hr2["absy_frac"] * absy_body)
              & (z >= hr2["z_lo"]) & (z <= hr2["z_hi"])
              & (nrm[:, 0] >= hr2["normal_front_min"]))
    if hd_sel.sum() < 2000:
        hd_sel = np.zeros(nf, dtype=bool)
        hand_ref = skin_ref
    else:
        hand_ref = np.median(rgb[hd_sel], axis=0).astype(np.float32)
    hr = rules["hair_ref"]
    hr_sel = (z >= z_max - hr["depth_frac"] * head_h) & (nrm[:, 0] >= hr["normal_front_min"])
    if hr_sel.sum() < 500:
        hr_sel = z >= z_max - 0.12 * head_h
    hair_ref = np.median(rgb[hr_sel], axis=0).astype(np.float32)
    d_face_skin = np.linalg.norm(rgb - skin_ref[None, :], axis=1).astype(np.float32)
    d_hand_skin = np.linalg.norm(rgb - hand_ref[None, :], axis=1).astype(np.float32)
    d_skin = np.minimum(d_face_skin, d_hand_skin).astype(np.float32)
    d_hair = np.linalg.norm(rgb - hair_ref[None, :], axis=1).astype(np.float32)
    dist = d_skin

    # ---- zones -------------------------------------------------------------
    head_zone = z >= cut
    face_oval = ((nrm[:, 0] > 0.20)
                 & (np.abs(cen[:, 1]) <= rules["face_absy_frac"] * head_half_width)
                 & (z >= chin - 0.005) & (z <= chin + rules["face_top_frac"] * head_h))
    hair_curtain_top = cut - rules["hair_curtain_drop"] * height

    # ---- ornament: belt auto-located as the brightest narrow band on the body
    body_cand = (~head_zone) & (z < 0.25) & (z > 0.0) & (d_skin > rules["cloth_dist_min"])
    zs = np.arange(0.0, 0.25, 0.004)
    prof = np.full(len(zs), -1.0)
    for i, zz in enumerate(zs):
        sel = body_cand & (np.abs(z - zz) <= 0.012)
        if sel.sum() > 200:
            prof[i] = float((val[sel] >= rules["ornament_bright_val"]).mean())
    belt = {"z_center": None, "band": None, "bright_frac": None, "detected": False}
    if len(prof) and prof.max() >= rules["ornament_min_frac"]:
        i = int(np.argmax(prof))
        hb = rules["ornament_band_half"]
        belt = {"z_center": round(float(zs[i]), 5),
                "band": [round(float(zs[i] - hb), 5), round(float(zs[i] + hb), 5)],
                "bright_frac": round(float(prof[i]), 4), "detected": True}

    # ---- raw labels (base: skin / hair / clothing) --------------------------
    lab = np.full(nf, LABEL["SKIN"], dtype=np.int8)
    hair_cand = (z >= chin - 0.005) & (d_hair < d_skin) & (~face_oval)
    hair_cand |= (z >= hair_curtain_top) & (d_hair + rules["hair_margin"] < d_skin)
    lab[hair_cand] = LABEL["HAIR"]
    cloth = ((lab != LABEL["HAIR"]) & (z < chin) & (z > shoe_top)
             & (d_skin >= rules["cloth_dist_min"]))
    lab[cloth] = LABEL["CLOTHING"]

    # ---- majority-vote smoothing over the face adjacency graph --------------
    indptr, indices = L.face_adjacency(tris, nv)
    nlab = 3
    for _ in range(int(rules["smooth_iters"])):
        cnt = np.zeros((nf, nlab), dtype=np.int16)
        rows = np.repeat(np.arange(nf, dtype=np.int64), indptr[1:] - indptr[:-1])
        cnt[rows, lab[indices]] += 1
        cnt[np.arange(nf), lab] += 1
        lab = np.argmax(cnt, axis=1).astype(np.int8)

    # hard constraints are authoritative AFTER smoothing
    lab[face_oval & (lab == LABEL["HAIR"])] = LABEL["SKIN"]
    if belt["detected"]:
        orn = ((z >= belt["band"][0]) & (z <= belt["band"][1])
               & (val >= rules["ornament_val_min"]) & (lab == LABEL["CLOTHING"]))
        lab[orn] = LABEL["ORNAMENT"]
    lab[z <= shoe_top] = LABEL["SHOES"]

    # ---- per-part statistics ------------------------------------------------
    names = {v: k for k, v in LABEL.items()}
    parts = {}
    for lid, name in names.items():
        sel = lab == lid
        if not sel.any():
            parts[name] = {"label": lid, "faces": 0, "source": "absent"}
            continue
        parts[name] = {
            "label": lid, "faces": int(sel.sum()),
            "area": round(float(area[sel].sum()), 8),
            "area_frac": round(float(area[sel].sum() / max(area.sum(), 1e-12)), 8),
            "bbox_world": {"min": [round(float(x), 5) for x in cen[sel].min(axis=0)],
                           "max": [round(float(x), 5) for x in cen[sel].max(axis=0)]},
            "rgb_med": [round(float(x), 4) for x in np.median(rgb[sel], axis=0)],
            "dist_med": round(float(np.median(dist[sel])), 4),
            "parts_of_connected_region": None,
        }

    # ---- eye sockets (for the local eyeball rebuild) ------------------------
    er = rules["eye_band_crosscheck"]
    absy_max = float(np.abs(cow[cow[:, 2] > chin][:, 1]).max())
    eye_sel = (head_zone & (nrm[:, 0] > 0.15)
               & (z >= chin + er["z_lo_frac"] * head_h) & (z <= chin + er["z_hi_frac"] * head_h)
               & (np.abs(cen[:, 1]) >= er["absy_lo_frac"] * absy_max)
               & (np.abs(cen[:, 1]) <= er["absy_hi_frac"] * absy_max)
               & (val <= er["dark_val_max"]))
    eyes = {}
    for side, sgn in (("L", -1.0), ("R", 1.0)):
        s = eye_sel & (np.sign(cen[:, 1]) == sgn)
        if s.sum() >= 20:
            c = np.median(cen[s], axis=0)
            ext = float(np.percentile(np.linalg.norm(cen[s] - c[None, :], axis=1), 90))
            eyes[side] = {"detected": True, "samples": int(s.sum()),
                          "center": [round(float(x), 5) for x in c],
                          "radius": round(max(ext, 1e-4), 5),
                          "role": "cross-check only: the authoritative eye axis is "
                                  "measured in r7_02_carve.json from the painted iris"}
        else:
            eyes[side] = {
                "detected": False, "samples": int(s.sum()),
                "center": [round(float(np.median(cen[nrm[:, 0] > 0.3][:, 0])), 5),
                           round(sgn * er["fallback_absy_frac"] * absy_max, 5),
                           round(chin + 0.412 * head_h, 5)],
                "radius": round(0.075 * head_h, 5),
                "role": "cross-check only"}

    out = {
        "schema": "r7_02_partition.v1",
        "blend": A["blend"], "blend_sha256": L.fsha(A["blend"]),
        "object": ob.name,
        "rules": rules, "rules_sha256": rules_hash,
        "landmarks": {
            "z_min": round(z_min, 6), "z_max": round(z_max, 6), "height": round(height, 6),
            "chin_z": chin, "cut_z": cut, "head_height": round(head_h, 6),
            "hip_z": round(float(hip), 6), "shoe_top_z": round(float(shoe_top), 6),
            "head_half_width": round(absy_max, 6),
            "skin_ref_rgb": [round(float(x), 4) for x in skin_ref],
            "skin_ref_faces": int(sr_sel.sum()),
            "hand_ref_rgb": [round(float(x), 4) for x in hand_ref],
            "hand_ref_faces": int(hd_sel.sum()),
            "hair_ref_rgb": [round(float(x), 4) for x in hair_ref],
            "hair_ref_faces": int(hr_sel.sum()),
            "face_oval_faces": int(face_oval.sum()),
            "hair_curtain_top_z": round(float(hair_curtain_top), 6),
            "belt": belt,
        },
        "texture_sources": tex_info,
        "parts": parts, "eyes": eyes,
        "label_face_counts": {names[k]: int((lab == k).sum()) for k in names},
        "mesh": {"verts": int(nv), "tris": int(nf)},
        "eye_method": "split original textured eye surfaces, close socket rims",
    }
    os.makedirs(A["out"], exist_ok=True)
    np.savez_compressed(os.path.join(A["out"], "r7_02_labels.npz"),
                        labels=lab, face_area=area.astype(np.float32),
                        eye_l=np.array(eyes["L"]["center"] + [eyes["L"]["radius"]]),
                        eye_r=np.array(eyes["R"]["center"] + [eyes["R"]["radius"]]))
    wjson(os.path.join(A["out"], "r7_02_partition.json"), out)

    # mask PNG-ish dumps as npz (small) so the partition can be inspected later
    np.savez_compressed(os.path.join(A["out"], "r7_02_partition_masks.npz"),
                        labels=lab)
    L.log("PARTITION_OK", {k: v["faces"] for k, v in parts.items()},
          "skin_ref", [round(float(x), 3) for x in skin_ref])
    return 0


# ===========================================================================
# freeze
# ===========================================================================
def stage_freeze(A):
    """Freeze TWO baselines and both thresholds.

    The lead's requirement: B must be judged against the ORIGINAL merged copy's
    baseline (that is what "before the split" means), and the cost the cut itself has on
    the face must stay visible.  So this stage renders
      * repeatability_original : the untouched merged copy (sha of the source),
      * repeatability_carved   : the copy after the eye regions were split off and the
                                 frame was added, i.e. the actual pre-split state.
    B is gated on the carved baseline (it isolates the split); the original baseline is
    reported alongside it.
    """
    with open(os.path.join(A["out"], "r7_02_partition.json"), encoding="utf-8") as f:
        part = json.load(f)
    rules = rules_for(part, A)
    labels = os.path.join(A["out"], "r7_02_labels.npz")
    # measure + cut the eye regions WITHOUT installing them yet, so the original copy
    # can be rendered first from the very same measurement
    cut = C.measure_and_cut(A["blend"], rules, labels)
    ob = cut["object"]
    cow, tris, lab = cut["src_co"], cut["src_tris"], cut["src_lab"]
    rig = L.build_rig(part["landmarks"]["z_min"], part["landmarks"]["z_max"])
    rig["blend_sha256"] = L.fsha(A["blend"])
    rig["two_baselines"] = {
        "original": "untouched merged copy (the 'before the split' reference)",
        "carved": "eye regions separated, prior to separating the other parts",
    }
    rig["carve"] = cut["carve"]
    rig["eye_measure"] = C.strip_private(cut["eye_spec"])
    res = rig["resolution"]

    # ---- exclusion mask: every face that is not head skin in the ORIGINAL copy,
    # plus the two eye patches that become parts, plus the frame. ---------------
    part_faces = lab != LABEL["SKIN"]
    patch_sel = np.zeros(len(tris), dtype=bool)
    for side, rec in cut["eye_spec"]["sides"].items():
        pat = cut["patches"][side]
        patch_sel[pat["face_ids"]] = True
    gco, gtr, grec = C.build_glasses(cut["eye_spec"], rules)
    rig["glasses"] = grec
    masks, views = {}, {}
    for name in ("front", "side", "threequarter", "back"):
        views[name] = L.aim_camera(name, rig["camera_center"])
        cm = np.array(bpy.context.scene.camera.matrix_world)
        m = L.project_mask(cow, tris, cm, rig["ortho_scale"], res,
                           face_sel=part_faces | patch_sel, dilate=3)
        if gco is not None and len(gco):
            m |= L.project_mask(np.asarray(gco, dtype=np.float32), gtr, cm,
                                rig["ortho_scale"], res, face_sel=None, dilate=3)
        masks[name] = m
    np.savez_compressed(os.path.join(A["out"], "r7_02_exclusion_masks.npz"),
                        **masks)
    rig["exclusion_masks"] = {k: dict(L.mask_stats(v),
                                      sha256=L.sha(np.packbits(v).tolist()))
                              for k, v in masks.items()}
    rig["views_cameras"] = views
    if A['repeats'] < 3:
        raise ValueError('at least three frozen repeat renders required')
    rig['repeat_count'] = A['repeats']
    rig["rig_sha256"] = L.sha({k: v for k, v in rig.items()
                               if k not in ("blend_sha256",)})

    def do_baseline(tag):
        runs = {}
        for view in views:
            cams = L.aim_camera(view, rig["camera_center"])
            paths = []
            for i in range(A["repeats"]):
                p = os.path.join(A["run"], "freeze_%s" % tag,
                                 "%s_%02d.png" % (view, i))
                paths.append(L.render_to(p))
            imgs = [L.load_png(p) for p in paths]
            pairs = []
            keep = ~masks[view]
            for i in range(len(imgs)):
                for j in range(i + 1, len(imgs)):
                    pairs.append(dict(L.diff_metrics(imgs[i], imgs[j], mask=keep),
                                      pair=[i, j]))
            base = max(p["mae"] for p in pairs)
            area = max(p["frac_gt_1q"] for p in pairs)
            runs[view] = {
                "render_paths": paths, "camera": cams,
                "pairwise_nonmodified": pairs,
                "baseline_max_mae": base, "baseline_max_frac_gt_1q": area,
                "threshold_mae": round(base + L.QUANT_LEVEL, 8),
                "kept_pixels": int((~masks[view]).sum()),
            }
        return runs

    # ---- 1. the untouched merged copy -------------------------------------
    del cow, tris, lab
    for key in ('src_mi', 'src_uvs', 'src_lab', 'src_tris'):
        cut.pop(key, None)
    rig["repeatability_original"] = do_baseline("orig")
    # ---- 2. the cut copy (split the eye regions off, add the frame) --------
    cut["objects"] = C.install_cut(ob, cut, rules, make_objects=True)
    del cut
    rig["repeatability_carved"] = do_baseline("cut")
    # backward-compatible alias used by the rest of the pipeline
    rig["repeatability"] = rig["repeatability_carved"]
    rig["threshold_rule"] = (
        "per view and per baseline: MAE threshold = max_{i<j} MAE(render_i, render_j) "
        "restricted to non-modified pixels + one 8-bit code value (1/255). "
        "B requires both the CARVED and ORIGINAL baselines.")
    wjson(os.path.join(A["out"], "r7_02_freeze.json"), rig)
    L.log("FREEZE_OK", json.dumps({
        t: {k: {"thr": v["threshold_mae"], "base": v["baseline_max_mae"]}
            for k, v in rig["repeatability_%s" % t].items()}
        for t in ("original", "carved")}))
    return 0


# ===========================================================================
# split
# ===========================================================================
def make_uv_sphere(center, radius, seg=48, ring=24):
    th = np.linspace(0, np.pi, ring + 1)[1:-1]
    ph = np.linspace(0, 2 * np.pi, seg, endpoint=False)
    verts = [[0.0, 0.0, radius]]
    for t in th:
        for p in ph:
            verts.append([radius * np.sin(t) * np.cos(p),
                          radius * np.sin(t) * np.sin(p),
                          radius * np.cos(t)])
    verts.append([0.0, 0.0, -radius])
    verts = np.array(verts, dtype=np.float32) + np.asarray(center, dtype=np.float32)[None, :]
    tris = []
    for j in range(seg):
        tris.append([0, 1 + j, 1 + (j + 1) % seg])
    for i in range(ring - 2):
        for j in range(seg):
            a = 1 + i * seg + j
            b = 1 + i * seg + (j + 1) % seg
            c = a + seg
            d = b + seg
            tris.append([a, c, b])
            tris.append([b, c, d])
    last = len(verts) - 1
    base = 1 + (ring - 2) * seg
    for j in range(seg):
        tris.append([base + j, last, base + (j + 1) % seg])
    return verts, np.array(tris, dtype=np.int32)


def make_torus(center, axis, R, r, seg=64, ring=12):
    """Ring lying in the plane normal to `axis`."""
    axis = np.asarray(axis, dtype=np.float64)
    axis = axis / max(np.linalg.norm(axis), 1e-9)
    up = np.array([0.0, 0.0, 1.0]) if abs(axis[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e1 = np.cross(axis, up)
    e1 /= max(np.linalg.norm(e1), 1e-9)
    e2 = np.cross(axis, e1)
    verts, tris = [], []
    for i in range(seg):
        a = 2 * np.pi * i / seg
        cdir = np.cos(a) * e1 + np.sin(a) * e2
        for j in range(ring):
            b = 2 * np.pi * j / ring
            verts.append(center + (R + r * np.cos(b)) * cdir + r * np.sin(b) * axis)
    for i in range(seg):
        for j in range(ring):
            a = i * ring + j
            b = i * ring + (j + 1) % ring
            c = ((i + 1) % seg) * ring + j
            d = ((i + 1) % seg) * ring + (j + 1) % ring
            tris.append([a, c, b])
            tris.append([b, c, d])
    return np.array(verts, dtype=np.float32), np.array(tris, dtype=np.int32)


def make_tube(p0, p1, radius, seg=10):
    p0, p1 = np.asarray(p0, np.float64), np.asarray(p1, np.float64)
    d = p1 - p0
    ln = np.linalg.norm(d)
    if ln < 1e-9:
        return None, None
    d = d / ln
    up = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e1 = np.cross(d, up); e1 /= np.linalg.norm(e1)
    e2 = np.cross(d, e1)
    verts, tris = [], []
    for base in (p0, p1):
        for i in range(seg):
            a = 2 * np.pi * i / seg
            verts.append(base + radius * (np.cos(a) * e1 + np.sin(a) * e2))
    for i in range(seg):
        a, b = i, (i + 1) % seg
        c, dd = seg + i, seg + (i + 1) % seg
        tris.append([a, c, b]); tris.append([b, c, dd])
    return np.array(verts, dtype=np.float32), np.array(tris, dtype=np.int32)


def merge_geo(pieces):
    co, tr, off = [], [], 0
    for c, t in pieces:
        if c is None:
            continue
        co.append(c)
        tr.append(t + off)
        off += len(c)
    if not co:
        return None, None
    return np.concatenate(co), np.concatenate(tr)


def stage_split(A):
    with open(os.path.join(A["out"], "r7_02_partition.json"), encoding="utf-8") as f:
        part = json.load(f)
    rules = rules_for(part, A)
    # Same deterministic eye work the freeze stage used, so the baseline B compares
    # against is the appearance of exactly this copy before the split.
    cv = C.apply_eye_work(A["blend"], rules, os.path.join(A["out"], "r7_02_labels.npz"),
                          make_objects=True)
    src = cv["object"]
    cow, tris, uvs, mi = cv["co"], cv["tris"], cv["uvs"], cv["mi"]
    lab = cv["lab"]
    for key in ('src_co', 'src_mi', 'src_uvs', 'src_lab', 'src_tris'):
        cv.pop(key, None)
    cen, nrm, area = L.face_frames(cow, tris)
    del nrm
    src_mats = [m for m in src.data.materials]
    nv, nf = len(cow), len(tris)
    if len(lab) != nf:
        raise RuntimeError("label/blend mismatch %d != %d" % (len(lab), nf))
    carve = cv["carve"]
    eye_spec = cv["eye_spec"]

    sc = bpy.context.scene
    from mathutils import Vector
    root = bpy.data.objects.new("R7_02_ROOT", None)
    root.empty_display_type = "PLAIN_AXES"
    sc.collection.objects.link(root)

    provenance_path = os.path.join(A["out"], "r7_02_provenance.npz")
    # cut_eye_patches compacts the face table, then appends socket caps. Map
    # through that compaction, not just into the intermediate cut mesh.
    prov = {'EYE_' + side: np.asarray(cv['patches'][side]['face_ids'], dtype=np.int32)
            for side in ('L', 'R')}
    original = np.ones(carve['faces_before'], dtype=bool)
    for ids in prov.values():
        original[ids] = False
    face_map = np.full(nf, -1, dtype=np.int32)
    n_original = int(original.sum())
    n_frame = int(carve.get('frame_cap_faces', 0))
    if n_original + carve['cap_faces'] + n_frame != nf:
        raise ValueError('generated triangles not accounted for')
    face_map[:n_original] = np.flatnonzero(original)
    if n_frame:
        face_map[-n_frame:] = -4
    if sum(map(len, prov.values())) != int((~original).sum()):
        raise ValueError('overlapping eye patches')
    parts = {}

    def build_part(name, face_sel, rebuilt=None):
        fids = np.where(face_sel)[0]
        if fids.size == 0:
            return None
        t = tris[fids]
        uv_s = uvs.reshape(-1, 3, 2)[fids].reshape(-1, 2) if uvs is not None else None
        used = np.unique(t.ravel())
        remap = np.full(nv, -1, dtype=np.int64)
        remap[used] = np.arange(used.size)
        tl = remap[t].astype(np.int32)
        mi_src = mi[fids]
        slots_used = np.unique(mi_src)
        mi_new = np.searchsorted(slots_used, mi_src).astype(np.int32)
        org = cen[fids].mean(axis=0).astype(np.float64)
        if rebuilt:
            co_l = cow[used].astype(np.float32)
            UV = uv_s
        else:
            co_l = (cow[used].astype(np.float64) - org[None, :]).astype(np.float32)
            UV = uv_s
        ob = L.new_mesh_object(name, co_l, tl, UV,
                               materials=[src_mats[int(s)] for s in slots_used])
        ob.data.polygons.foreach_set("material_index", mi_new)
        ob.data.update()
        ob.location = Vector(org.tolist())
        ob.parent = root
        ob.matrix_parent_inverse = root.matrix_world.inverted()
        prov[name] = face_map[fids]
        parts[name] = {
            "object": name, "source": rebuilt or "split",
            "faces": int(fids.size), "verts": int(used.size),
            "area": round(float(area[fids].sum()), 8),
            "area_frac": round(float(area[fids].sum() / area.sum()), 8),
            "materials": [src_mats[int(s)].name for s in slots_used],
            "origin_world": [round(float(x), 6) for x in org],
            "source_face_ids_range": [int(prov[name][prov[name] >= 0].min()), int(prov[name].max())],
            "bbox_world": {"min": [round(float(x), 5) for x in cen[fids].min(axis=0)],
                           "max": [round(float(x), 5) for x in cen[fids].max(axis=0)]},
            "parent": root.name,
        }
        L.log("PART", name, parts[name]["faces"], parts[name]["materials"])
        return ob

    for name in PART_ORDER:
        lid = LABEL[name]
        sel = lab == lid
        if sel.sum() == 0:
            parts[name] = {"object": name, "source": "absent", "faces": 0}
            continue
        build_part(name, sel)

    # ---- adopt the objects the carve stage built --------------------------
    # EYE_L / EYE_R / GLASSES already exist in this scene: the same deterministic
    # call (r7_02_carve.apply_eye_work) created them for the freeze baseline, and it
    # created them again here.  They are re-parented, not rebuilt, so the split cannot
    # change their geometry -- which is exactly what B measures.
    reb_parts = {}
    bpy.context.view_layer.update()
    for name in ("EYE_L", "EYE_R", "GLASSES"):
        if name in parts:
            continue  # a native frame harvested in the partition stage
        ob = bpy.context.scene.objects.get(name)
        if ob is None:
            parts[name] = {"object": name, "source": "absent", "faces": 0}
            continue
        org = list(ob.location)
        ob.parent = root
        ob.matrix_parent_inverse = root.matrix_world.inverted()
        co_w = np.empty(len(ob.data.vertices) * 3, dtype=np.float64)
        ob.data.vertices.foreach_get("co", co_w)
        co_w = co_w.reshape(-1, 3)
        M = np.array(ob.matrix_world, dtype=np.float64)
        bb = (co_w @ M[:3, :3].T + M[:3, 3])
        parts[name] = {
            "object": name,
            "source": ("split (geometric: original faces, UVs and material kept)"
                       if name.startswith("EYE_") else "built (surface-conforming tube)"),
            "faces": int(len(ob.data.polygons)),
            "verts": int(len(ob.data.vertices)),
            "area": None,
            "materials": [m.name if m else None for m in ob.data.materials],
            "origin_world": [round(float(x), 6) for x in org],
            "bbox_world": {"min": [round(float(x), 6) for x in bb.min(axis=0)],
                           "max": [round(float(x), 6) for x in bb.max(axis=0)]},
            "parent": root.name,
        }
    # per-side measurement record for the two eyes
    for side in ("L", "R"):
        rs = eye_spec["sides"][side]
        parts["EYE_" + side]["eye"] = {
            "iris_center_world": rs["iris_center"],
            "surface_x_at_axis": rs["surface_x_at_axis"],
            "globe_center": rs["globe_center"],
            "globe_radius_m": rs["globe_radius_m"],
            "cornea_apex_x": rs["cornea_apex_x"],
            "cornea_protrusion_past_face_m": round(
                float(rs["cornea_apex_x"] - rs["surface_x_at_axis"]), 6),
            "min_skin_clearance_outside_aperture_m":
                rs["min_skin_clearance_outside_aperture_m"],
            "aperture_half_w_m": rs["aperture_half_w_m"],
            "aperture_half_h_m": rs["aperture_half_h_m"],
            "provenance": "original textured eye patch; globe dimensions are fit proxies only",
        }
    g = cv["glasses"]
    if g is not None and 'GLASSES' not in prov and parts['GLASSES']['faces']:
        prov['GLASSES'] = np.full(parts['GLASSES']['faces'], -3, dtype=np.int32)
        parts["GLASSES"]["glasses"] = g
        parts["GLASSES"]["provenance"] = {
            "why_rebuilt": "the frame is baked into the same single surface; no "
                           "separable shell exists",
            "how_placed": "tube path snapped onto the measured face surface plus a "
                          "normal offset, so the frame is in front of the face",
        }
        reb_parts["GLASSES"] = g
    # ---- skin: original object, part faces removed, boundaries capped -------
    skin_sel = lab == LABEL["SKIN"]
    # every boundary edge of the skin subset gets exactly one cap triangle (one fan
    # centre per boundary-vertex component): closure is unconditional, no loop walk
    cap_co, cap_tris, cap_meta = L.boundary_cap(tris, skin_sel, cow, nv)
    # The eyelid/lash cards are labelled HAIR, so the skin around each eye is bounded by
    # a loop that encircles the eye.  Capping it with the default few-mm recess makes a
    # shallow sail that sits IN FRONT of the recessed painted eye plate (measured: SKIN
    # hit at x=0.06427 while the eye plate is at x=0.05681), which hid the whole eye.
    # Those loops are pushed far behind the face instead, so the fan becomes a deep
    # cone and only a thin rim of it stays in front of the plate.
    if cap_co is not None and len(cap_co):
        eye_yz = []
        for rs in (cv["eye_spec"]["sides"].values() if "eye_spec" in cv else []):
            eye_yz.append((rs["iris_center"][1], rs["iris_center"][2]))
        moved = 0
        by_hub = cap_tris[np.argsort(cap_tris[:, 2], kind='stable')]
        bounds = np.searchsorted(by_hub[:, 2], nv + np.arange(len(cap_co) + 1))
        for k in range(len(cap_co)):
            rows = by_hub[bounds[k]:bounds[k + 1]]
            if len(rows) == 0:
                continue
            vv = np.unique(rows[:, :2])
            m = cow[vv].mean(axis=0)
            d = min([math.hypot(m[1] - ey, m[2] - ez) for ey, ez in eye_yz],
                    default=1e9)
            if d <= float(rules["eye"].get("cap_eye_radius_m", 0.016)):
                cap_co[k] = np.array([m[0] - float(rules["eye"].get(
                    "cap_eye_depth_m", 0.030)), m[1], m[2]], dtype=np.float32)
                moved += 1
        cap_meta["eye_loops_pushed_back"] = moved
        if A.get('skin_cap_hook'):
            cap_co, cap_tris, cap_meta = A['skin_cap_hook'](cow, cap_co, cap_tris, cap_meta)

    keep = np.where(skin_sel)[0]
    t = tris[keep]
    uv_s = uvs.reshape(-1, 3, 2)[keep].reshape(-1, 2)
    if cap_tris is not None and len(cap_tris):
        t = np.concatenate([t, cap_tris], axis=0)
        uv_s = np.concatenate([uv_s, np.zeros((len(cap_tris) * 3, 2), np.float32)], axis=0)
        co_full = np.concatenate([cow, cap_co], axis=0)
        mi_new = np.concatenate([mi[keep],
                                 np.zeros(len(cap_tris), dtype=np.int32)])
    else:
        co_full, mi_new = cow, mi[keep]
    src.name = "SKIN"
    newme = L.new_mesh_object("SKIN_TMP", co_full, t, uv_s, materials=src_mats,
                              )
    newme.data.polygons.foreach_set("material_index", mi_new.astype(np.int32))
    newme.data.update()
    old = src.data
    src.data = newme.data
    src.data.name = "SKIN_MESH"
    bpy.data.objects.remove(newme, do_unlink=True)
    if old.users == 0:
        bpy.data.meshes.remove(old)
    src.parent = root
    src.matrix_parent_inverse = root.matrix_world.inverted()
    parts["SKIN"] = {
        "object": "SKIN", "source": "skin-base (continuous)",
        "faces": int(len(t)), "verts": int(len(co_full)),
        "materials": [m.name for m in src_mats],
        "origin_world": [round(float(x), 6) for x in src.location],
        "removed_part_faces": int((~skin_sel).sum()),
        "cap_loops": cap_meta.get("components", 0),
        "cap_tris": int(len(cap_tris)) if cap_tris is not None else 0,
        "cap_boundary_edges": cap_meta.get("boundary_edges", 0),
        "cap_area": cap_meta.get("cap_area"),
        "cap_area_max_tri": cap_meta.get("cap_area_max_tri"),
        "cap_link_tris": cap_meta.get("link_tris"),
        "cap_degree_hist": cap_meta.get("degree_hist"),
        "cap_dup_fin_pairs_at_degree2": cap_meta.get("dup_fin_pairs_at_degree2"),
        "cap_meta": cap_meta,
        "parent": root.name,
        "provenance": {
            "cap_faces": "newly created fan triangles: one new centre vertex per "
                         "boundary loop (appended after the source vertices), fanned "
                         "over that loop's boundary edges, centre recessed into the "
                         "volume so the lid cannot z-fight with the part it replaced",
        },
    }

    prov['SKIN'] = np.full(len(t), -2, dtype=np.int32)
    prov['SKIN'][:len(keep)] = face_map[keep]
    for name, ids in prov.items():
        if len(ids) != parts[name]['faces']:
            raise ValueError('source face count mismatch: ' + name)
        parts[name]['source_faces_sha256'] = hashlib.sha256(ids).hexdigest()
    # ---- save -------------------------------------------------------------
    os.makedirs(os.path.dirname(A["blend_out"]), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(A["blend_out"]), compress=True)
    np.savez_compressed(provenance_path, **{k: v for k, v in prov.items()})
    out = {
        "schema": "r7_02_split.v1",
        "source_blend": A["blend"], "source_sha256": L.fsha(A["blend"]),
        "out_blend": A["blend_out"], "out_sha256": L.fsha(A["blend_out"]),
        "custom_split_normals": {
            "source_has_custom_normals": cv.get('source_has_custom_normals'),
            "transferred": False,
            "reason": ("Mesh.normals_split_custom_set() on these mesh sizes "
                       "(3.5-2.9 M faces, 10-24 M loops) terminates Blender 5.3 with "
                       "EXCEPTION_ACCESS_VIOLATION, so the rebuilt meshes carry "
                       "smooth-shaded normals instead. The consequence is measured, "
                       "not assumed: see r7_02_verify.json checks.B_rig_identity, which "
                       "compares the split working copy against the pre-split baseline "
                       "in the same frozen rig."),
        },
        "partition_json_sha256": L.fsha(os.path.join(A["out"], "r7_02_partition.json")),
        "parts": parts, "root": root.name,
        "provenance_npz": provenance_path,
        "provenance_sha256": L.fsha(provenance_path),
        "face_id_space": "int32 per output polygon: original merged face id, -1 socket cap, -2 part cap, -3 generated frame, -4 native frame closure",
        "rebuilt": reb_parts,
        "carve": carve,
        "eye_measure": C.strip_private(eye_spec),
    }
    wjson(os.path.join(A["out"], "r7_02_split.json"), out)
    L.log("SPLIT_OK", A["blend_out"],
          "parts=%d" % len(parts),
          "skin_caps=%d" % (int(len(cap_tris)) if cap_tris is not None else 0))
    return 0


STAGES = {"partition": stage_partition, "freeze": stage_freeze, "split": stage_split}


def main():
    A = args()
    stage = A["stage"]
    if stage not in STAGES:
        raise SystemExit("unknown stage %r (expected one of %s)"
                         % (stage, sorted(STAGES)))
    os.makedirs(A.get("out", "."), exist_ok=True)
    os.makedirs(A.get("run", "."), exist_ok=True)
    iv = {
        "stage": stage, "blend": A["blend"], "out": A["out"], "run": A["run"],
        "tag": A["tag"], "repeats": A["repeats"],
        "blend_sha256": L.fsha(A["blend"]) if os.path.exists(A["blend"]) else None,
        "argv": sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [],
    }
    wjson(os.path.join(A["out"], "invocation_%s.json" % stage), iv)
    try:
        rc = STAGES[stage](A)
    except Exception:
        wjson(os.path.join(A["out"], "error_%s.json" % stage),
              {"stage": stage, "error": traceback.format_exc(), "invocation": iv})
        L.log("STAGE_FAILED", stage)
        traceback.print_exc()
        sys.stdout.flush()
        os._exit(1)
    L.log("STAGE_OK", stage, rc)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()

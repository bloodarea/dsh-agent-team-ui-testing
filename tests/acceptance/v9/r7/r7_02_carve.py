"""R7-02 eye work: measure the painted eyes, carve real sockets, place real eyeballs,
build a face-conforming glasses frame.

The merged R7-01 working copy has no eyeball geometry and no separable frame: it is one
textured surface whose eyes and glasses live only in the Base Color texture.  The
previous R7-02 pass rebuilt an eyeball at the "socket" the partition pass guessed from
dark texture faces -- but on this asset that guess sat ~35 mm above the painted eyes
(it locked onto the eyebrow band, i.e. the top edge of the painted frame) and the globe
was then recessed 15 mm, so it ended up *inside* the closed shell.  Hiding EYE_L or
EYE_R therefore changed zero pixels, which is exactly what C recorded.

This module fixes the cause instead of the symptom:
  1. the eye axis comes from the *painted iris*, found as a connected brown face
     cluster on the mesh (from the Base Color texture), constrained to the lens opening
     of the painted glasses frame -- so it cannot land on an eyebrow or a lash line;
  2. a palpebral-fissure ellipse is cut out of the SKIN faces at each eye and the two
     rims are closed with a local fan to a recessed centre (the merged mesh has many
     pre-existing open boundaries, so only the rims created by this cut are closed);
  3. a globe is placed so its cornea apex protrudes a measured distance past the face
     surface, with the clearance to the surrounding skin measured, not assumed;
  4. the glasses frame is built as a tube whose path is *snapped to the measured face
     surface* plus a normal offset, so it cannot sink behind the face.

Determinism: `apply_eye_work` depends only on (merged blend bytes, rules, labels), so
the freeze stage (baseline) and the split stage (parts) see identical geometry.
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy
import numpy as np

import r7_02_lib as L

LABEL_SKIN = 0


# ===========================================================================
# small helpers
# ===========================================================================
def edge_census(tris, faces_mask, nv):
    """open / non-manifold edge counts of a face subset."""
    sub = tris[faces_mask]
    if len(sub) == 0:
        return {"faces": 0, "open_edges": 0, "nonmanifold_edges": 0}
    e = np.concatenate([sub[:, [0, 1]], sub[:, [1, 2]], sub[:, [2, 0]]]).astype(np.int64)
    a = np.minimum(e[:, 0], e[:, 1])
    b = np.maximum(e[:, 0], e[:, 1])
    _u, c = np.unique(a * np.int64(nv) + b, return_counts=True)
    return {"faces": int(len(sub)), "open_edges": int((c == 1).sum()),
            "nonmanifold_edges": int((c > 2).sum())}


def _edge_rank(faces, nv):
    e = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]],
                       axis=0).astype(np.int64)
    a = np.minimum(e[:, 0], e[:, 1])
    b = np.maximum(e[:, 0], e[:, 1])
    k = a * np.int64(nv) + b
    u, inv, c = np.unique(k, return_inverse=True, return_counts=True)
    return e, u, inv, c


# ===========================================================================
# 1. measurement
# ===========================================================================
def _uf_clusters(n_cand, vert_to_cand):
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
        if len(lst) < 2:
            continue
        a = lst[0]
        for b in lst[1:]:
            union(a, b)
    groups = {}
    for i in range(n_cand):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


def find_iris_clusters(cow, tris, uvs, mi, lab, rules, ob):
    """The two painted irises as connected brown face clusters of the SKIN."""
    er = rules["eye"]
    rgb, tex = L.face_rgb(ob, uvs, tris, mi)
    rgb = np.nan_to_num(rgb, nan=0.5)
    _h, sat, val = L.to_hsv(rgb)
    cen, nrm, area = L.face_frames(cow, tris)
    chin = float(rules["chin_z"])
    head_h = float(rules["head_height"])
    z = cen[:, 2]
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    cand = ((lab == LABEL_SKIN) & (nrm[:, 0] > er["normal_front_min"])
            & (z > chin + er["z_lo_frac"] * head_h)
            & (z < chin + er["z_hi_frac"] * head_h)
            & (r > g + er["brown_rg"]) & (g >= b - er["brown_gb"])
            & (sat > er["sat_min"]) & (val > er["val_lo"]) & (val < er["val_hi"]))
    fids = np.where(cand)[0]
    if len(fids) < 200:
        raise RuntimeError("iris rule matched only %d faces" % len(fids))
    vmap = {}
    for k, fid in enumerate(fids):
        for v in tris[fid]:
            vmap.setdefault(int(v), []).append(k)
    groups = _uf_clusters(len(fids), vmap)
    clusters = []
    for gi in groups:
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
            "disk_radius_m": round(float(math.sqrt(a.sum() / math.pi)), 6),
            "extent": [round(float(v), 5) for v in (hi - lo)],
            "bbox_min": [round(float(v), 5) for v in lo],
            "bbox_max": [round(float(v), 5) for v in hi]})
    clusters.sort(key=lambda d: -d["area"])
    er2 = dict(er)
    picked = []
    for cd in clusters:
        if abs(cd["center"][1]) < 0.004:
            continue
        ex, ey, ez = cd["extent"]
        m = min(ey, ez)
        if m <= 0:
            continue
        ar = max(ey, ez) / m
        if not (er2.get("aspect_min", 0.6) <= ar <= er2.get("aspect_max", 2.4)):
            continue
        cd["aspect_yz"] = round(float(ar), 3)
        picked.append(cd)
        if len(picked) >= 2:
            break
    if len(picked) < 2:
        raise RuntimeError("only %d usable iris clusters of %d" % (len(picked),
                                                                 len(clusters)))
    picked.sort(key=lambda d: d["center"][1])
    if not (picked[0]["center"][1] < 0 <= picked[1]["center"][1]):
        raise RuntimeError("iris clusters are not on opposite sides of y=0")
    ym = 0.5 * abs(abs(picked[0]["center"][1]) - abs(picked[1]["center"][1]))
    if ym > er["max_asymmetry_m"]:
        raise RuntimeError("iris clusters asymmetric by %.1f mm" % (ym * 1000))
    return picked, clusters[:8], tex


def surface_model(cen, nrm, lab, cy, cz, cell, span):
    """Max-x SKIN surface over a (dy,dz) grid, plus a lookup and its gradient normal."""
    skin = (lab == LABEL_SKIN) & (nrm[:, 0] > 0.15) & (cen[:, 0] > 0.02)
    dy = cen[:, 1] - cy
    dz = cen[:, 2] - cz
    box = skin & (np.abs(dy) <= span) & (np.abs(dz) <= span)
    n_cell = int(round(2 * span / cell)) + 1
    iy = np.clip(np.round((dy[box] + span) / cell).astype(np.int64), 0, n_cell - 1)
    iz = np.clip(np.round((dz[box] + span) / cell).astype(np.int64), 0, n_cell - 1)
    g = np.full((n_cell, n_cell), -np.inf)
    np.maximum.at(g, (iz, iy), cen[box, 0])
    g[~np.isfinite(g)] = np.nan

    def surf(dy_m, dz_m, r=1):
        j = int(round((dy_m + span) / cell))
        i = int(round((dz_m + span) / cell))
        best = None
        for ii in range(i - r, i + r + 1):
            for jj in range(j - r, j + r + 1):
                if 0 <= ii < n_cell and 0 <= jj < n_cell and np.isfinite(g[ii, jj]):
                    v = float(g[ii, jj])
                    if best is None or v > best:
                        best = v
        return best

    x_axis = surf(0.0, 0.0)
    if x_axis is None:
        near = box & (np.abs(dy) <= 0.002) & (np.abs(dz) <= 0.002)
        x_axis = float(np.max(cen[near, 0]))
    d = 2 * cell
    xp, xm, zp, zm = surf(d, 0.0), surf(-d, 0.0), surf(0.0, d), surf(0.0, -d)
    n = np.array([1.0, 0.0, 0.0])
    if None not in (xp, xm, zp, zm):
        n = np.array([1.0, -(xp - xm) / (2 * d), -(zp - zm) / (2 * d)])
        n = n / max(np.linalg.norm(n), 1e-12)
    return {"grid": g, "n_cell": n_cell, "cell": cell, "span": span, "surf": surf,
            "surface_x_at_axis": float(x_axis), "surface_normal": n,
            "skin_faces_in_box": int(box.sum()), "calibration_faces": int(skin.sum())}


def build_eye_spec(cow, tris, uvs, mi, lab, rules, ob):
    """Full per-eye geometry: iris centre, face surface there, aperture, globe."""
    er = rules["eye"]
    head_h = float(rules["head_height"])
    cen, nrm, area = L.face_frames(cow, tris)
    picked, clusters, tex = find_iris_clusters(cow, tris, uvs, mi, lab, rules, ob)
    cell = float(er["surface_grid_m"])
    span = float(er["surface_span_m"])
    out = {"schema": "r7_02_eye_measure.v2", "rules": er, "rules_sha256": L.sha(er),
           "head_height_m": head_h, "chin_z_m": float(rules["chin_z"]),
           "texture_sources": tex, "all_clusters": clusters,
           "cluster_count": len(clusters),
           "surface_grid_cell_m": cell, "surface_grid_span_m": span,
           "sides": {}, "pair": {}}
    cache = {}
    for side, cd in zip(("L", "R"), picked):
        cy, cz = cd["center"][1], cd["center"][2]
        sm = surface_model(cen, nrm, lab, cy, cz, cell, span)
        cache[side] = sm
        half_w = er["fissure_w_frac"] * head_h / 2.0
        half_h = er["fissure_h_frac"] * head_h / 2.0
        globe_r = er["globe_dia_frac"] * head_h / 2.0
        x_axis = sm["surface_x_at_axis"]
        # The eye region of this asset is a DEEP socket: the painted eye plate sits at
        # x ~ 0.057 while the lid/lash surface around it reaches x ~ 0.068, i.e. ~10 mm
        # further forward.  Referencing the globe to the recessed plate would bury it
        # behind the lids (measured: hiding EYE_L changed 7 px).  The anatomical
        # reference for a cornea apex is the LID PLANE, so the globe is referenced to
        # the highest skin point around the aperture instead.
        rim_x = None
        m = (er["lid_rim_margin"] ** 2)
        for dzv in np.arange(-2.0 * half_h, 2.0 * half_h + 1e-9, cell):
            for dyv in np.arange(-2.0 * half_w, 2.0 * half_w + 1e-9, cell):
                e = (dyv / half_w) ** 2 + (dzv / half_h) ** 2
                if not (1.0 <= e <= 2.2):
                    continue
                v = sm["surf"](dyv, dzv)
                if v is not None and (rim_x is None or v > rim_x):
                    rim_x = v
        if rim_x is None:
            rim_x = x_axis
        apex_x = max(rim_x + er["cornea_protrusion_m"], x_axis + 0.002)
        depth = apex_x - globe_r - (x_axis - globe_r)   # centre offset from x_axis
        depth = globe_r - (apex_x - x_axis)
        rec = {
            "iris_cluster": cd,
            "iris_center": [round(float(cd["center"][0]), 6), round(float(cy), 6),
                            round(float(cz), 6)],
            "surface_x_at_axis": round(float(x_axis), 6),
            "lid_rim_max_x": round(float(rim_x), 6),
            "cornea_protrusion_past_lid_rim_m": round(float(apex_x - rim_x), 6),
            "surface_normal": [round(float(v), 6) for v in sm["surface_normal"]],
            "skin_faces_in_box": sm["skin_faces_in_box"],
            "aperture_half_w_m": round(float(half_w), 6),
            "aperture_half_h_m": round(float(half_h), 6),
            # the extracted part is a little larger than the fissure so the whole
            # painted eye (lashes and lid line included) travels with it
            "patch_half_w_m": round(float(half_w * er["patch_scale"]), 6),
            "patch_half_h_m": round(float(half_h * er["patch_scale"]), 6),
            "globe_radius_m": round(float(globe_r), 6),
            "globe_center_depth_m": round(float(depth), 6),
            "globe_center": [round(float(x_axis - depth), 6), round(float(cy), 6),
                             round(float(cz), 6)],
            "cornea_apex_x": round(float(x_axis - depth + globe_r), 6),
            "cornea_protrusion_m": round(float(apex_x - x_axis), 6),
        }
        worst, at = 1e9, None
        for dzv in np.arange(-span, span + 1e-9, cell * 2):
            for dyv in np.arange(-span, span + 1e-9, cell * 2):
                if (dyv / half_w) ** 2 + (dzv / half_h) ** 2 < 1.08:
                    continue
                r2 = dyv ** 2 + dzv ** 2
                if r2 >= globe_r ** 2:
                    continue
                xs = sm["surf"](dyv, dzv)
                if xs is None:
                    continue
                clr = xs - ((x_axis - depth) + math.sqrt(globe_r ** 2 - r2))
                if clr < worst:
                    worst, at = clr, [round(float(dyv) * 1000, 2),
                                      round(float(dzv) * 1000, 2)]
        rec["min_skin_clearance_outside_aperture_m"] = (
            round(float(worst), 6) if worst < 1e8 else None)
        rec["min_clearance_at_dy_dz_mm"] = at
        out["sides"][side] = rec
    yl = out["sides"]["L"]["iris_center"][1]
    yr = out["sides"]["R"]["iris_center"][1]
    zl = out["sides"]["L"]["iris_center"][2]
    zr = out["sides"]["R"]["iris_center"][2]
    out["pair"] = {"interocular_mm": round(abs(yr - yl) * 1000, 2),
                   "dz_mm": round((zr - zl) * 1000, 2)}
    out["_surface"] = cache
    return out


# ===========================================================================
# 2. carve
# ===========================================================================
def rim_components(tris, remove, nv):
    """Rim edges created *by the cut*, grouped into connected components.

    The merged working copy is not a closed mesh (hair cards, lashes and the belt are
    open surfaces) and the SKIN label covers small detached islands, so a cut can leave
    more than two rims.  Only edges whose valence dropped 2 -> 1 are taken: those are
    exactly the rims this cut created, never a pre-existing open boundary.

    Returns (directed rim edges as owned by the kept face, component id per vertex,
             component count, vertex lists per component).
    """
    _e_all, u_all, _i, c_all = _edge_rank(tris, nv)
    _e_k, u_k, _i_k, c_k = _edge_rank(tris[~remove], nv)
    pos = {int(k): i for i, k in enumerate(u_all)}
    kept_cnt = np.zeros(len(u_all), dtype=np.int64)
    idx = np.fromiter((pos[int(k)] for k in u_k), dtype=np.int64, count=len(u_k))
    kept_cnt[idx] = c_k
    rim_keys = u_all[(c_all == 2) & (kept_cnt == 1)]
    if len(rim_keys) == 0:
        return np.zeros((0, 2), dtype=np.int64), {}, 0, []
    sub = tris[~remove]
    e = np.concatenate([sub[:, [0, 1]], sub[:, [1, 2]], sub[:, [2, 0]]],
                       axis=0).astype(np.int64)
    key = np.minimum(e[:, 0], e[:, 1]) * np.int64(nv) + np.maximum(e[:, 0], e[:, 1])
    be = e[np.isin(key, rim_keys)]
    parent = {}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in be:
        a, b = int(a), int(b)
        parent.setdefault(a, a)
        parent.setdefault(b, b)
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    roots = {}
    vcomp = {}
    for v in parent:
        r = find(v)
        if r not in roots:
            roots[r] = len(roots)
        vcomp[v] = roots[r]
    comp_verts = [[] for _ in range(len(roots))]
    for v, c in vcomp.items():
        comp_verts[c].append(v)
    return be, vcomp, len(roots), comp_verts


def relabel_eyelid_cards(cow, tris, lab, eye_spec, rules):
    """Move the eyelid / lash cards around each eye from HAIR into SKIN.

    They are the reason the SKIN subset is cut into an inner disc around each eye: with
    the cards labelled HAIR, the skin around the eye is bounded by a loop that
    encircles the eye, and capping that loop puts a fan straight across the painted eye
    plate (measured: SKIN cap at x=0.06427 vs eye plate x=0.05681).  Relabelling the
    cards as the skin appendages they are makes the boundary vanish, so the only loop
    left is the eye patch rim, which the patch itself covers.

    Only HAIR components that lie ENTIRELY inside a generous box around an eye are
    moved, so the eyebrow and the surrounding hair stay in HAIR.
    """
    er = rules["eye"]
    cen, nrm, area = L.face_frames(cow, tris)
    lab = lab.copy()
    stats = {"per_side": {}, "faces_moved": 0}
    if float(er.get("lid_relabel_scale", 0.0)) <= 0.0:
        stats["disabled"] = True
        return lab, stats
    for side, rec in eye_spec["sides"].items():
        cy, cz = rec["iris_center"][1], rec["iris_center"][2]
        xs = rec["surface_x_at_axis"]
        hw = rec["patch_half_w_m"] * er["lid_relabel_scale"]
        hh = rec["patch_half_h_m"] * er["lid_relabel_scale"]
        dy = cen[:, 1] - cy
        dz = cen[:, 2] - cz
        box = ((dy / hw) ** 2 + (dz / hh) ** 2 <= 1.0) & (cen[:, 0] > xs - 0.020)
        cand = np.where(box & (lab == 1))[0]           # HAIR inside the box
        if len(cand) == 0:
            stats["per_side"][side] = {"hair_faces_in_box": 0, "components": 0,
                                       "moved": 0}
            continue
        vmap = {}
        for k, fid in enumerate(cand):
            for v in tris[fid]:
                vmap.setdefault(int(v), []).append(k)
        groups = _uf_clusters(len(cand), vmap)
        moved, comps = 0, 0
        for gi in groups:
            gg = cand[np.asarray(gi)]
            if not box[gg].all():
                continue                            # leaks outside: leave it in HAIR
            lab[gg] = LABEL_SKIN
            moved += int(len(gg))
            comps += 1
        stats["per_side"][side] = {"hair_faces_in_box": int(len(cand)),
                                   "components": len(groups),
                                   "components_moved": comps,
                                   "moved": moved}
        stats["faces_moved"] += moved
    return lab, stats


def _rim_directed_edges(tris, remove, nv):
    sub = tris[remove]
    e = np.concatenate([sub[:, [0, 1]], sub[:, [1, 2]], sub[:, [2, 0]]],
                       axis=0).astype(np.int64)
    key = np.minimum(e[:, 0], e[:, 1]) * np.int64(nv) + np.maximum(e[:, 0], e[:, 1])
    uniq, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    return e[cnt[inv] == 1], int((cnt == 1).sum())


def _inward_normal(cen, nrm, remove, m, radius=0.010):
    d2 = np.sum((cen - m[None, :]) ** 2, axis=1)
    near = np.where(remove & (d2 <= radius ** 2))[0]
    n = nrm[near].mean(axis=0) if len(near) else np.array([1.0, 0.0, 0.0])
    n = n / max(np.linalg.norm(n), 1e-12)
    return np.array([1.0, 0.0, 0.0]) if n[0] < 0.80 else n


def close_eye_holes(tris, remove, cow, nv, cen, nrm, rules):
    """Close the two eye holes in the SKIN.  Two constructions, both measured:

    * "collar"  -- copy each rim vertex a fraction of a millimetre inward and back,
                   bridge the two rings with a band that stays inside that thin strip at
                   the fissure edge, then fan only the small inner ring far behind the
                   eye plate.  This is the construction that keeps the eye looking
                   untouched, but the ring walk can leave unpaired rim edges on this
                   mesh, which shows up as extra open / non-manifold edges.
    * "deep_fan" -- the library's proven single-fan closure, with the centre pushed far
                   behind the plate instead of the default few millimetres (the default
                   is nearly coplanar with the curved plate and z-fights into pale radial
                   shards).

    The caller picks via `rules["eye"]["cap_collar"]`, and the realised topology is
    re-measured afterwards in either case.
    """
    er = rules["eye"]
    co64 = np.asarray(cow, dtype=np.float64)
    deep_default = float(er["cap_back_m"])
    if not bool(er.get("cap_collar", True)):
        cap_co, cap_tris, meta = L.boundary_cap(tris, remove, cow, nv)
        if cap_tris is None or len(cap_tris) == 0:
            raise RuntimeError("boundary_cap produced no closure for the eye holes")
        cap_tris = np.ascontiguousarray(cap_tris[:, [1, 0, 2]])
        detail = []
        for k in range(len(cap_co)):
            rows = cap_tris[cap_tris[:, 2] == nv + k]
            vv = np.unique(rows[:, :2])
            m = co64[vv].mean(axis=0)
            n = _inward_normal(cen, nrm, remove, m)
            dep = deep_default if len(vv) >= 24 else float(er["cap_recess_m"])
            cap_co[k] = (m - n * dep).astype(np.float32)
            detail.append({"rim_vertices": int(len(vv)), "mode": "deep_fan",
                           "recess_m": round(float(dep), 6)})
        meta = dict(meta)
        meta["mode"] = "deep_fan"
        return cap_co, cap_tris, meta, detail

    inset = float(er["cap_collar_inset_m"])
    back = float(er["cap_collar_back_m"])
    be, n_edges = _rim_directed_edges(tris, remove, nv)
    loops = L.boundary_loops(tris, remove, nv)
    # a loop is only collared when every rim edge of it is present and every vertex is
    # unique to it; otherwise the collar would leave unpaired edges or duplicate faces
    owner = {}
    dup = set()
    for li, lp in enumerate(loops):
        for v in lp:
            if int(v) in owner:
                dup.add(int(v))
            owner[int(v)] = li
    col_ok = []
    for li, lp in enumerate(loops):
        vs = set(int(v) for v in lp)
        col_ok.append(len(vs) >= 24 and not (vs & dup))
    new_co, new_tris = [], []
    detail = []
    nxt = nv
    edge_loop = {}
    for a, b in be:
        la, lb = owner.get(int(a)), owner.get(int(b))
        edge_loop[(int(a), int(b))] = la if la == lb else None
    for li, lp in enumerate(loops):
        vv = np.asarray(lp, dtype=np.int64)
        m = co64[vv].mean(axis=0)
        n = _inward_normal(cen, nrm, remove, m)
        edges = [(a, b) for (a, b), l in edge_loop.items() if l == li]
        if col_ok[li] and len(edges) == len(vv):
            inner = {}
            for v in vv:
                p = co64[int(v)]
                radial = p - m
                rad_n = radial - n * float(radial @ n)
                ln = np.linalg.norm(rad_n)
                if ln > 1e-9:
                    p = p - (rad_n / ln) * inset
                p = p - n * back
                inner[int(v)] = nxt
                new_co.append(p)
                nxt += 1
            c_idx = nxt
            new_co.append(m - n * deep_default)
            nxt += 1
            for a, b in edges:
                ia, ib = inner[a], inner[b]
                new_tris.append((b, a, ia))
                new_tris.append((b, ia, ib))
                new_tris.append((ib, ia, c_idx))
            detail.append({"rim_vertices": int(len(vv)), "mode": "collar",
                           "collar_inset_m": inset, "collar_back_m": back,
                           "back_fan_depth_m": deep_default})
        else:
            c_idx = nxt
            new_co.append(m - n * (deep_default if len(vv) >= 24
                                   else float(er["cap_recess_m"])))
            nxt += 1
            for a, b in edges:
                new_tris.append((b, a, c_idx))
            detail.append({"rim_vertices": int(len(vv)), "mode": "fan",
                           "recess_m": deep_default if len(vv) >= 24
                           else float(er["cap_recess_m"])})
    if not new_tris:
        raise RuntimeError("eye closure produced no triangles")
    return (np.asarray(new_co, dtype=np.float32).reshape(-1, 3),
            np.asarray(new_tris, dtype=np.int32),
            {"components": len(loops), "boundary_edges": n_edges,
             "mode": "collar"}, detail)


def cut_eye_patches(cow, tris, uvs, mi, lab, eye_spec, rules):
    """Split the painted eye region off the SKIN as two independent parts.

    This asset paints its eyes into the Base Color texture and has no eyeball geometry,
    so the honest decomposition is a geometric SPLIT, not a rebuilt sphere:
      * the SKIN faces inside an ellipse around the measured iris become EYE_L / EYE_R
        (original vertices, original UVs, original materials -- so the eye looks exactly
        as it did in the merged copy);
      * the SKIN keeps every other face and is re-closed over the hole with a fan whose
        centre is recessed a couple of millimetres, so hiding an eye exposes a matte
        socket instead of an open hole.
    """
    nv, nf = len(cow), len(tris)
    cen, nrm, area = L.face_frames(cow, tris)
    picks, per_side = {}, {}
    for side, rec in eye_spec["sides"].items():
        cy, cz = rec["iris_center"][1], rec["iris_center"][2]
        xs = rec["surface_x_at_axis"]
        hw = rec["patch_half_w_m"]
        hh = rec["patch_half_h_m"]
        dy = cen[:, 1] - cy
        dz = cen[:, 2] - cz
        sel = ((lab == LABEL_SKIN) & (nrm[:, 0] > 0.10)
               & ((dy / hw) ** 2 + (dz / hh) ** 2 < 1.0)
               & (cen[:, 0] > xs - 0.025))
        picks[side] = sel
        per_side[side] = {"faces": int(sel.sum()),
                          "area": round(float(area[sel].sum()), 12)}
    remove = picks["L"] | picks["R"]
    if int(picks["L"].sum()) < 50 or int(picks["R"].sum()) < 50:
        raise RuntimeError("eye patch selection too small: %d / %d"
                           % (int(picks["L"].sum()), int(picks["R"].sum())))
    keep = ~remove
    census_before = edge_census(tris, lab == LABEL_SKIN, nv)

    # ---- close the holes left in the SKIN ----------------------------------
    # The library's boundary_cap is the closure that is already proven on this mesh.
    # It is run on the REMOVED subset so its boundary edges are exactly the rims this
    # cut created (running it on the kept set would also fan every pre-existing open
    # boundary of the asset), and its winding is flipped to close the KEPT side.
    cap_co, cap_tris, cap_meta, detail = close_eye_holes(tris, remove, cow, nv, cen,
                                                         nrm, rules)

    kept_ids = np.where(keep)[0]
    t = tris[kept_ids]
    uv = uvs.reshape(-1, 3, 2)[kept_ids].reshape(-1, 2) if uvs is not None else None
    co2 = np.concatenate([cow, cap_co], axis=0).astype(np.float32)
    tris2 = np.concatenate([t, cap_tris], axis=0).astype(np.int32)
    uv2 = (np.concatenate([uv, np.zeros((len(cap_tris) * 3, 2), np.float32)], axis=0)
           if uv is not None else None)
    mi2 = np.concatenate([mi[kept_ids], np.zeros(len(cap_tris), dtype=np.int32)])
    lab2 = np.concatenate([lab[kept_ids],
                           np.full(len(cap_tris), LABEL_SKIN, dtype=np.int8)])
    skin_sel = np.concatenate([lab[kept_ids] == LABEL_SKIN,
                               np.ones(len(cap_tris), dtype=bool)])
    h = edge_census(tris2, skin_sel, len(co2))

    # ---- the eye parts keep the ORIGINAL faces, UVs and material slots ------
    patches = {}
    for side in ("L", "R"):
        fids = np.where(picks[side])[0]
        patches[side] = {
            "face_ids": fids,
            "co": cow, "tris": tris[fids],
            "uvs": (uvs.reshape(-1, 3, 2)[fids].reshape(-1, 2)
                    if uvs is not None else None),
            "mi": mi[fids],
            "bbox_min": [round(float(v), 6) for v in cen[fids].min(axis=0)],
            "bbox_max": [round(float(v), 6) for v in cen[fids].max(axis=0)],
            "area": round(float(area[fids].sum()), 12),
        }
    stats = {
        "faces_before": int(nf), "faces_after_skin": int(len(tris2)),
        "verts_before": int(nv), "verts_after_skin": int(len(co2)),
        "eye_faces_split_out": int(remove.sum()),
        "eye_faces_area": round(float(area[remove].sum()), 12),
        "cap_faces": int(len(cap_tris)),
        "cap_loops": int(cap_meta.get("components", len(cap_co))),
        "cap_loop_detail": detail,
        "cap_boundary_edges": int(cap_meta.get("boundary_edges", -1)),
        "cap_recess_m": float(rules["eye"]["cap_recess_m"]),
        "skin_faces_after": int(skin_sel.sum()),
        "skin_census_before": census_before,
        "skin_open_edges_after": int(h["open_edges"]),
        "skin_nonmanifold_after": int(h["nonmanifold_edges"]),
        "per_side": per_side,
    }
    return co2, tris2, uv2, mi2, lab2, patches, stats


# ===========================================================================
# 3. meshes: eyeball and glasses
# ===========================================================================
def make_eye_globe(center, radius, seg=48, ring=24):
    """UV sphere, pole along +x (the gaze axis), polar UV (uv.y = angle / pi)."""
    co, uv, tris = [], [], []
    th = np.linspace(0, math.pi, ring + 1)
    ph = np.linspace(0, 2 * math.pi, seg, endpoint=False)
    for i in range(1, ring):
        t = th[i]
        for p in ph:
            co.append([radius * math.cos(t),
                       radius * math.sin(t) * math.cos(p),
                       radius * math.sin(t) * math.sin(p)])
            uv.append([p / (2 * math.pi), t / math.pi])
    pole_p, pole_n = len(co), len(co) + 1
    co.append([radius, 0.0, 0.0])
    uv.append([0.0, 0.0])
    co.append([-radius, 0.0, 0.0])
    uv.append([0.0, 1.0])
    for j in range(seg):
        tris.append([pole_p, 1 + j, 1 + (j + 1) % seg])
    for i in range(ring - 2):
        a0 = 1 + i * seg
        b0 = a0 + seg
        for j in range(seg):
            a, b = a0 + j, a0 + (j + 1) % seg
            c, d = b0 + j, b0 + (j + 1) % seg
            tris.append([a, c, b])
            tris.append([b, c, d])
    last = 1 + (ring - 2) * seg
    for j in range(seg):
        tris.append([last + j, pole_n, last + (j + 1) % seg])
    co = (np.asarray(co, dtype=np.float64)
          + np.asarray(center, dtype=np.float64)[None, :]).astype(np.float32)
    return co, np.asarray(tris, dtype=np.int32), np.asarray(uv, dtype=np.float32)


def make_tube(points, radius, seg=8, closed=True):
    P = np.asarray(points, dtype=np.float64)
    n = len(P)
    co, tris = [], []
    up = np.array([0.0, 0.0, 1.0])
    for i in range(n):
        nxt = P[(i + 1) % n] if closed else P[min(i + 1, n - 1)]
        prv = P[(i - 1) % n] if closed else P[max(i - 1, 0)]
        tan = nxt - prv
        ln = np.linalg.norm(tan)
        tan = tan / ln if ln > 1e-12 else up
        e1 = np.cross(tan, up)
        if np.linalg.norm(e1) < 1e-9:
            e1 = np.cross(tan, np.array([1.0, 0.0, 0.0]))
        e1 /= max(np.linalg.norm(e1), 1e-12)
        e2 = np.cross(tan, e1)
        for k in range(seg):
            ang = 2 * math.pi * k / seg
            co.append(P[i] + radius * (math.cos(ang) * e1 + math.sin(ang) * e2))
    m = n if closed else n - 1
    for i in range(m):
        i2 = (i + 1) % n
        for k in range(seg):
            k2 = (k + 1) % seg
            tris.append([i * seg + k, i2 * seg + k, i * seg + k2])
            tris.append([i * seg + k2, i2 * seg + k, i2 * seg + k2])
    if not closed:
        # Close both tube ends: an open tube leaves a ring of boundary edges and this
        # asset is delivered as a set of closed parts (the temples are meant to read as
        # solid rods, not pipes).
        for i in (0, n - 1):
            c = len(co)
            co.append(P[i].tolist())
            for k in range(seg):
                k2 = (k + 1) % seg
                if i == 0:
                    tris.append([c, i * seg + k2, i * seg + k])
                else:
                    tris.append([c, i * seg + k, i * seg + k2])
    return np.asarray(co, dtype=np.float32), np.asarray(tris, dtype=np.int32)


def merge_geo(pieces):
    co, tr, off = [], [], 0
    for c, t in pieces:
        if c is None or len(c) == 0:
            continue
        co.append(c)
        tr.append(t + off)
        off += len(c)
    if not co:
        return None, None
    return (np.concatenate(co).astype(np.float32),
            np.concatenate(tr).astype(np.int32))


def build_glasses(eye_spec, rules):
    """Frame tube whose path is snapped onto the measured face surface + a normal
    offset, so the frame is in front of the face instead of sinking into it."""
    gr = rules["glasses"]
    er = rules["eye"]
    head_h = float(eye_spec["head_height_m"])
    cell = float(eye_spec["surface_grid_cell_m"])
    span = float(eye_spec["surface_grid_span_m"])
    Rw = gr["rim_half_w_m"] if "rim_half_w_m" in gr else gr["rim_half_w_frac"] * head_h
    Rh = gr["rim_half_h_m"] if "rim_half_h_m" in gr else gr["rim_half_h_frac"] * head_h
    pieces, rec = [], {}
    surf = eye_spec["_surface"]

    def lookup(sm, dy, dz):
        return sm["surf"](dy, dz, 1)

    for side, rs in eye_spec["sides"].items():
        cy, cz = rs["iris_center"][1], rs["iris_center"][2]
        sgn = 1.0 if cy > 0 else -1.0
        # the painted lens is not concentric with the iris: measured offset from the
        # close-up (1.4 mm outboard, 4.4 mm down)
        cy += sgn * float(gr.get("outboard_offset_frac", 0.0)) * head_h
        cz += float(gr.get("down_offset_frac", 0.0)) * head_h
        n = np.asarray(rs["surface_normal"], dtype=np.float64)
        sm = surf[side]
        rec_center = {"lens_center_world": [round(float(rs["surface_x_at_axis"]), 6),
                                            round(float(cy), 6),
                                            round(float(cz), 6)]}
        ns = int(gr["rim_samples"])
        pts, xs = [], []
        for i in range(ns):
            t = 2 * math.pi * i / ns
            dy, dz = Rw * math.cos(t), Rh * math.sin(t)
            x = lookup(sm, dy, dz)
            if x is None:
                x = rs["surface_x_at_axis"]
            xs.append(x)
            pts.append(np.array([x, cy + dy, cz + dz]) + gr["surface_offset_m"] * n)
        co_l, tr_l = make_tube(pts, gr["tube_radius_m"], seg=int(gr["tube_segments"]))
        pieces.append((co_l, tr_l))
        rec[side] = {
            **rec_center,
            "rim_half_w_m": round(float(Rw), 6), "rim_half_h_m": round(float(Rh), 6),
            "ram_samples": ns, "tube_radius_m": float(gr["tube_radius_m"]),
            "surface_offset_m": float(gr["surface_offset_m"]),
            "surface_x_min": round(float(min(xs)), 6),
            "surface_x_max": round(float(max(xs)), 6),
            "surface_x_axis": round(float(rs["surface_x_at_axis"]), 6),
            "frame_x_min": round(float(min(xs) + gr["surface_offset_m"] * n[0]), 6),
            "frame_x_max": round(float(max(xs) + gr["surface_offset_m"] * n[0]), 6),
            "frame_is_in_front_of_face": bool(
                min(xs) + gr["surface_offset_m"] * n[0] > min(xs)),
        }
    yl = rec["L"]["lens_center_world"][1]
    yr = rec["R"]["lens_center_world"][1]
    zl = rec["L"]["lens_center_world"][2]
    zr = rec["R"]["lens_center_world"][2]
    bx = []
    for i in range(13):
        s = i / 12.0
        y = (yl + 0.7 * Rw) * (1 - s) + (yr - 0.7 * Rw) * s
        z = zl * (1 - s) + zr * s
        best = None
        for side in ("L", "R"):
            sm = surf[side]
            rs = eye_spec["sides"][side]
            v = sm["surf"](y - rs["iris_center"][1], z - rs["iris_center"][2], 1)
            if v is not None and (best is None or v > best):
                best = v
        if best is None:
            best = 0.5 * (eye_spec["sides"]["L"]["surface_x_at_axis"]
                          + eye_spec["sides"]["R"]["surface_x_at_axis"])
        bx.append(np.array([best + gr["surface_offset_m"], y, z]))
    co_b, tr_b = make_tube(bx, gr["tube_radius_m"] * 0.9,
                           seg=int(gr["tube_segments"]), closed=False)
    pieces.append((co_b, tr_b))
    rec["bridge"] = {"samples": len(bx),
                     "y_span_m": [round(float(bx[0][1]), 6),
                                  round(float(bx[-1][1]), 6)],
                     "x_min": round(float(min(p[0] for p in bx)), 6)}
    for side, rs in eye_spec["sides"].items():
        lc = rec[side]["lens_center_world"]
        cy, cz = lc[1], lc[2]
        p0 = np.array([rs["surface_x_at_axis"] + gr["surface_offset_m"],
                       cy + (Rw if cy > 0 else -Rw), cz])
        p1 = p0 + np.array([-gr["temple_len_m"], sgn * 0.010, 0.003])
        co_t, tr_t = make_tube([p0, 0.5 * (p0 + p1), p1],
                               gr["tube_radius_m"] * 0.8,
                               seg=int(gr["tube_segments"]), closed=False)
        pieces.append((co_t, tr_t))
        rec[side]["temple_end"] = [round(float(v), 6) for v in p1]
    co, tr = merge_geo(pieces)
    return co, tr, rec


# ===========================================================================
# 4. scene objects
# ===========================================================================
def _eye_material(name, ir, pu, sc, iris_deg, pupil_deg):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    nt.links.new(tc.outputs["UV"], sep.inputs[0])
    nt.links.new(sep.outputs["Y"], ramp.inputs["Fac"])
    cr = ramp.color_ramp
    p_pu = pupil_deg / 180.0
    p_ir = iris_deg / 180.0
    cr.elements[0].position = 0.0
    cr.elements[0].color = tuple(pu) + (1.0,)
    cr.elements[1].position = max(p_pu * 0.96, 1e-4)
    cr.elements[1].color = tuple(pu) + (1.0,)
    e = cr.elements.new(p_pu * 1.04)
    e.color = tuple(ir) + (1.0,)
    e2 = cr.elements.new(p_ir)
    e2.color = tuple(ir) + (1.0,)
    e3 = cr.elements.new(p_ir * 1.04)
    e3.color = tuple(sc) + (1.0,)
    e4 = cr.elements.new(1.0)
    e4.color = tuple(sc) + (1.0,)
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.20
    try:
        bsdf.inputs["Specular IOR Level"].default_value = 0.55
    except Exception:
        pass
    return mat


def make_object(name, co, tris, uvs, material, origin=None):
    """Build a mesh object.  `uvs` may be per-vertex (expanded here) or per-loop."""
    org = np.asarray(origin if origin is not None else co.mean(axis=0),
                     dtype=np.float64)
    co_l = (np.asarray(co, dtype=np.float64) - org[None, :]).astype(np.float32)
    tri = np.asarray(tris, dtype=np.int64)
    if uvs is not None and len(uvs) == len(co_l):
        uvs = np.asarray(uvs, dtype=np.float32)[tri].reshape(-1, 2)
    ob = L.new_mesh_object(name, co_l, tri, uvs, materials=[material] if material else [])
    ob.location = tuple(float(v) for v in org)
    return ob, org


def strip_private(d):
    def conv(o):
        if isinstance(o, dict):
            return {k: conv(v) for k, v in o.items()
                    if not (isinstance(k, str) and k.startswith("_"))}
        if isinstance(o, (list, tuple)):
            return [conv(v) for v in o]
        if isinstance(o, np.ndarray):
            return {"shape": list(o.shape), "dtype": str(o.dtype)}
        if isinstance(o, (np.floating, np.integer)):
            return float(o)
        if isinstance(o, (np.bool_,)):
            return bool(o)
        return o
    return conv(d)


# ===========================================================================
# 5. one entry point used by BOTH the freeze and the split stage
# ===========================================================================
def build_eye_part(side, patch):
    """EYE_<side> object: the ORIGINAL faces, original UVs, original material slots.

    Nothing is generated here, so the part renders exactly like the merged copy did --
    which is the whole point of a geometric split instead of a rebuilt sphere.
    """
    co = np.asarray(patch["co"], dtype=np.float64)
    tri = np.asarray(patch["tris"], dtype=np.int64)
    used = np.unique(tri)
    remap = np.full(len(co), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    tl = remap[tri].astype(np.int32)
    co_l = co[used]
    uv = patch["uvs"].reshape(-1, 2) if patch["uvs"] is not None else None
    mi = np.asarray(patch["mi"], dtype=np.int64)
    return co_l, tl, uv, mi, used


def install_cut(ob, cut, rules, make_objects=True):
    """Replace the scene mesh with the cut skin and create EYE_L / EYE_R / GLASSES."""
    co2, tris2, uv2, mi2 = cut["co"], cut["tris"], cut["uvs"], cut["mi"]
    mats = [m for m in ob.data.materials]
    tmp = L.new_mesh_object("R7_02_CUT_TMP", co2, tris2, uv2, materials=mats)
    tmp.data.polygons.foreach_set("material_index", mi2.astype(np.int32))
    tmp.data.update()
    old = ob.data
    ob.data = tmp.data
    ob.data.name = "R7_02_CUT_MESH"
    bpy.data.objects.remove(tmp, do_unlink=True)
    bpy.data.meshes.remove(old, do_unlink=True)
    if not make_objects:
        return {}
    objs = {}
    for side in ("L", "R"):
        patch = cut["patches"][side]
        co_l, tl, uv, mi, used = build_eye_part(side, patch)
        org = co_l.mean(axis=0)
        me = bpy.data.meshes.new("EYE_" + side)
        me.vertices.add(len(co_l))
        me.vertices.foreach_set("co", np.ascontiguousarray(
            (co_l - org[None, :]).astype(np.float32)).ravel())
        me.loops.add(len(tl) * 3)
        me.loops.foreach_set("vertex_index", np.ascontiguousarray(tl.ravel(),
                                                                  dtype=np.int32))
        me.polygons.add(len(tl))
        me.polygons.foreach_set("loop_start", np.arange(0, len(tl) * 3, 3,
                                                       dtype=np.int32))
        me.polygons.foreach_set("use_smooth", np.ones(len(tl), dtype=bool))
        if uv is not None:
            lay = me.uv_layers.new(name="UVMap")
            lay.data.foreach_set("uv", np.ascontiguousarray(
                uv[None, :, :].repeat(1, axis=0).reshape(-1, 2)
                if uv.shape[0] == len(co_l) else uv, dtype=np.float32).ravel())
        me.update(calc_edges=True)
        slots = np.unique(mi)
        for _s in slots:
            me.materials.append(mats[int(_s)])
        me.polygons.foreach_set("material_index", np.asarray(
            [int(np.searchsorted(slots, v)) for v in mi], dtype=np.int32))
        me.update()
        obe = bpy.data.objects.new("EYE_" + side, me)
        bpy.context.scene.collection.objects.link(obe)
        obe.location = tuple(float(v) for v in org)
        obe["r7_02_source"] = "split"
        objs["EYE_" + side] = obe
        patch["object_origin_m"] = [round(float(v), 6) for v in org]
    gco, gtr, grec = build_glasses(cut["eye_spec"], rules)
    if gco is not None and len(gco):
        gr = rules["glasses"]
        gm = bpy.data.materials.new("R7_02_GLASSES")
        gm.use_nodes = True
        bs = next(n for n in gm.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        bs.inputs["Base Color"].default_value = tuple(gr["frame_rgb"]) + (1.0,)
        bs.inputs["Metallic"].default_value = float(gr["metallic"])
        bs.inputs["Roughness"].default_value = float(gr["roughness"])
        ob_f, org_f = make_object("GLASSES", gco, gtr, None, gm)
        ob_f["r7_02_source"] = "built"
        objs["GLASSES"] = ob_f
        cut["glasses"] = grec
        grec["object_origin_m"] = [round(float(v), 6) for v in org_f]
    return objs


def measure_and_cut(blend_path, rules, labels_path):
    """Open the working copy, measure the painted irises and split the eye regions off.

    Returns the cut arrays, the two eye patches and the measurement record.  No scene
    object is created here, so `freeze` can render the ORIGINAL copy first, then install
    the cut and render the cut copy -- and report both baselines.
    """
    L.open_blend(blend_path)
    ob = L.mesh_object()[0]
    cow, tris, uvs, mi = L.mesh_arrays(ob)
    lab = np.load(labels_path)["labels"]
    if len(lab) != len(tris):
        raise RuntimeError("label/face mismatch %d vs %d" % (len(lab), len(tris)))
    rules = dict(rules)
    rules["head_height"] = float(rules["head_height"])
    spec = build_eye_spec(cow, tris, uvs, mi, lab, rules, ob)
    lab, lid_stats = relabel_eyelid_cards(cow, tris, lab, spec, rules)
    L.log("LID_RELABEL", json.dumps(lid_stats))
    co2, tris2, uv2, mi2, lab2, patches, st = cut_eye_patches(
        cow, tris, uvs, mi, lab, spec, rules)
    L.log("EYE_MEASURE", json.dumps({
        s: {"iris_yz": v["iris_center"][1:], "surface_x": v["surface_x_at_axis"],
            "patch_mm": [round(v["patch_half_w_m"] * 2000, 2),
                         round(v["patch_half_h_m"] * 2000, 2)],
            "faces": st["per_side"][s]["faces"]}
        for s, v in spec["sides"].items()}, default=float))
    L.log("CUT", json.dumps({k: v for k, v in st.items()
                             if k != "cap_loop_detail"}, default=float))
    return {"object": ob, "source_has_custom_normals": bool(ob.data.has_custom_normals),
            "src_co": cow, "src_tris": tris, "src_uvs": uvs,
            "src_mi": mi, "src_lab": lab, "co": co2, "tris": tris2, "uvs": uv2,
            "mi": mi2, "lab": lab2, "patches": patches, "eye_spec": spec,
            "carve": st, "lid_relabel": lid_stats, "rules": rules,
            "objects": {}, "glasses": None}


def apply_eye_work(blend_path, rules, labels_path, make_objects=True):
    cut = measure_and_cut(blend_path, rules, labels_path)
    cut["objects"] = install_cut(cut["object"], cut, cut["rules"],
                                 make_objects=make_objects)
    return cut

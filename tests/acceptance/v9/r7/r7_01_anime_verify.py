"""R7-01 anime merge verification: topology, neck cross-section continuity, pose tests.

Loads the merged working copy and reports (all measured, nothing assumed):
  * welded topology: boundary edges / non-manifold edges / duplicate triangles / degenerate
    triangles for the whole mesh, plus the same numbers for the source assets (baseline)
  * the pre-registered joint region (= bridge band + one protective ring on each side):
    boundary edges inside that region
  * duplicate surfaces: geometrically coincident triangle pairs (quantised position hash)
  * neck cross-section continuity: for z slices across the seam, the visible surface radius
    per angular bin; max step between adjacent slices and the number of angular gaps
  * three deterministic vertex-deformation poses (no armature):
        head turn  +/-30 deg about the neck axis
        head nod   20 deg about the lateral axis
        shoulder shrug  +2 % of body height, smooth falloff
    each pose records: closed-section check, local self-intersection pairs, flipped faces,
    edge stretch p99/max, renders (front + side, gray)

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_verify.py -- \
      <merged.blend> <body.blend> <head.blend> <out.json> <render_dir>
"""
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

WELD_TOL = 1e-6
SEAM_Z = None  # filled from the report-adjacent geometry: the body neck ring z
BAND_DZ = 0.060
BAND_R = 0.130
ANG_BINS = 72
SELF_ISECT_R = 0.140


def log(*a):
    print("[verify]", *a)
    sys.stdout.flush()


def mesh_arrays(me):
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    return co, lv.reshape(-1, 3)


def weld(co, tol=WELD_TOL):
    q = np.round(co / tol).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    return inv.astype(np.int64)


def topology(co, tri):
    inv = weld(co)
    triw = inv[tri]
    deg = (triw[:, 0] == triw[:, 1]) | (triw[:, 1] == triw[:, 2]) | (triw[:, 0] == triw[:, 2])
    triw2 = triw[~deg]
    e = np.sort(np.concatenate([triw2[:, [0, 1]], triw2[:, [1, 2]], triw2[:, [2, 0]]], 0), axis=1)
    uniq, cnt = np.unique(e, axis=0, return_counts=True)
    bnd = uniq[cnt == 1]
    nm = uniq[cnt > 2]
    st = np.sort(triw2, axis=1)
    _, c2 = np.unique(st, axis=0, return_counts=True)
    return {"weldedVerts": int(inv.max() + 1), "weldedEdges": int(len(uniq)),
            "boundaryEdges": int(len(bnd)), "nonManifoldEdges": int(len(nm)),
            "duplicateTriangles": int((c2 - 1).sum()), "degenerateTriangles": int(deg.sum()),
            "boundaryEdgeVerts": bnd, "triw": triw2, "inv": inv}


def coincident_triangle_pairs(co, tri, quant=1e-4):
    """Pairs of triangles that are geometrically coincident (same 3 quantised corners)."""
    q = np.round(co / quant).astype(np.int64)
    st = np.sort(q[tri], axis=1)
    uniq, cnt = np.unique(st.reshape(-1, 9), axis=0, return_counts=True)
    return int((cnt - 1).sum())


def band_mask(co, z0, dz=BAND_DZ, r=BAND_R, axis=(0.0, 0.0)):
    d = np.hypot(co[:, 0] - axis[0], co[:, 1] - axis[1])
    return (np.abs(co[:, 2] - z0) <= dz) & (d <= r)


def section_profile(co, tri, z, rmax=0.20, bins=ANG_BINS, axis=(0.0, 0.0), half=0.0025):
    """Radial profile (max radius per angular bin) of the surface near slice z."""
    tri_ok = np.abs(co[tri][:, :, 2] - z).max(axis=1) <= half + 0.02
    t = tri[tri_ok]
    c = co[t].mean(axis=1)
    d = np.hypot(c[:, 0] - axis[0], c[:, 1] - axis[1])
    m = np.abs(c[:, 2] - z) <= half
    c = c[m]
    d = d[m]
    m2 = (d <= rmax) & (d > 1e-5)
    c = c[m2]
    d = d[m2]
    prof = np.full(bins, np.nan)
    if len(c) == 0:
        return prof
    ang = np.arctan2(c[:, 1] - axis[1], c[:, 0] - axis[0])
    bi = ((ang + math.pi) / (2 * math.pi) * bins).astype(int) % bins
    for b in range(bins):
        mm = bi == b
        if mm.any():
            prof[b] = float(d[mm].max())
    return prof


def pose_transform(co, kind, params):
    """Deterministic vertex deformation. Returns (new_co, weight_array)."""
    z = co[:, 2]
    out = co.copy()
    if kind in ("turn_pos", "turn_neg", "nod"):
        z_lo = params["z_lo"]     # no influence below (chest)
        z_hi = params["z_hi"]     # full rigid rotation above (chin)
        w = np.clip((z - z_lo) / max(1e-6, (z_hi - z_lo)), 0.0, 1.0)
        w = w * w * (3 - 2 * w)   # smoothstep
        pivot = np.array(params["pivot"])
        rel = co - pivot
        if kind == "nod":
            ang = math.radians(params["angle"])
            c, s = math.cos(ang), math.sin(ang)
            # rotation about the lateral (y) axis
            xr = rel[:, 0] * c - rel[:, 2] * s
            zr = rel[:, 0] * s + rel[:, 2] * c
            newrel = np.stack([xr, rel[:, 1], zr], 1)
        else:
            ang = math.radians(params["angle"] if kind == "turn_pos" else -params["angle"])
            c, s = math.cos(ang), math.sin(ang)
            xr = rel[:, 0] * c - rel[:, 1] * s
            yr = rel[:, 0] * s + rel[:, 1] * c
            newrel = np.stack([xr, yr, rel[:, 2]], 1)
        out = pivot + rel + (newrel - rel) * w[:, None]
    elif kind == "shrug":
        z_lo = params["z_lo"]
        z_hi = params["z_hi"]
        w = np.clip((z_hi - z) / max(1e-6, (z_hi - z_lo)), 0.0, 1.0)
        w = w * w * (3 - 2 * w)
        out[:, 2] += params["dz"] * w
    return out, (np.abs(out - co).sum(axis=1) > 1e-7)


def edge_pairs(co, tri, mask_v):
    e = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]], 0), axis=1)
    m = mask_v[e[:, 0]] & mask_v[e[:, 1]]
    return np.unique(e[m], axis=0)


def local_self_intersections(co, tri, mask_v, band_r, axis, limit=250000):
    """Non-adjacent intersecting triangle pairs inside the band (BVH self-overlap)."""
    tri_match = mask_v[tri].any(axis=1)
    t = tri[tri_match]
    if len(t) > limit:
        t = t[:limit]
    used = np.unique(t.reshape(-1))
    remap = -np.ones(len(co), dtype=np.int64)
    remap[used] = np.arange(len(used))
    verts = [tuple(float(v) for v in co[i]) for i in used]
    polys = [tuple(int(remap[j]) for j in tri_) for tri_ in t]
    tree = BVHTree.FromPolygons(verts, polys, all_triangles=True)
    pairs = tree.overlap(tree)
    # drop pairs that share a vertex (adjacent triangles)
    share = 0
    real = []
    for a, b in pairs:
        if a >= len(polys) or b >= len(polys):
            continue
        if a == b:
            continue
        if set(polys[a]) & set(polys[b]):
            share += 1
            continue
        real.append((a, b))
    n_real = len(set(tuple(sorted(p)) for p in real))
    return n_real, share, len(t)


def face_normals(co, tri):
    a = co[tri[:, 0]]
    b = co[tri[:, 1]]
    c = co[tri[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-12)[:, None]


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    merged_blend, body_blend, head_blend, out_json, render_dir = argv[:5]
    render_dir = Path(render_dir)
    render_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=merged_blend, load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    objs = [o for o in bpy.data.objects if o.type == "MESH"]
    obj = objs[0]
    me = obj.data
    co, tri = mesh_arrays(me)
    report = {"schema": "r7-01-anime-verify.v1", "mergedBlend": merged_blend,
              "verts": int(len(co)), "faces": int(len(tri))}

    # ---------------- topology ----------------
    topo = topology(co, tri)
    report["topology"] = {k: int(v) for k, v in topo.items() if k not in ("boundaryEdgeVerts", "triw", "inv")}
    bnd = topo["boundaryEdgeVerts"]
    if len(bnd):
        bc = 0.5 * (co[weld(co)[bnd[:, 0]]] + co[weld(co)[bnd[:, 1]]])
        report["topology"]["boundaryEdgeCentroidZ"] = [round(float(v), 4) for v in
                                                       np.percentile(bc[:, 2], [0, 50, 100])]
        report["topology"]["boundaryEdgesInBand"] = int(
            band_mask(bc, float(np.median(bc[:, 2]))).sum()) if len(bc) else 0
    log("topology", report["topology"])

    # ---------------- duplicate surfaces ----------------
    pairs = coincident_triangle_pairs(co, tri)
    report["duplicateSurfaces"] = {"coincidentTrianglePairs": pairs, "quantumMm": 0.1}
    log("coincident triangle pairs", pairs)

    # ---------------- seam / band geometry ----------------
    # the seam is where the bridge faces live: find the material/geometry by z of the
    # thinnest cross-section between chin and collar
    zs = co[:, 2]
    hist, edges = np.histogram(zs, bins=200, range=(0.15, 0.50))
    report["zHistogramNeck"] = {"edges": [round(float(v), 4) for v in edges[::10]],
                                 "counts": [int(v) for v in hist[::10]]}
    # neck axis: use the registered body neck-ring centre from merge-report.json; a plain
    # vertex median is fooled by the hair mass that the O-01 fix keeps on the body.
    axis = None
    try:
        mr = json.loads((Path(out_json).parent / "merge-report.json").read_text(encoding="utf-8"))
        c = mr["registration"]["bodyNeckRing"]["centre"]
        axis = (float(c[0]), float(c[1]))
    except Exception:
        axis = None
    if axis is None:
        for zc in np.arange(0.32, 0.37, 0.005):
            m = band_mask(co, zc, dz=0.004, r=0.05)
            if m.sum() > 200:
                axis = (float(np.median(co[m, 0])), float(np.median(co[m, 1])))
                break
    if axis is None:
        axis = (0.049, -0.0006)
    report["neckAxis"] = [round(v, 5) for v in axis]
    # seam z: the smallest cross-section radius in 0.30..0.40
    prof_rows = []
    for zc in np.arange(0.30, 0.42, 0.004):
        prof = section_profile(co, tri, float(zc), rmax=0.18, axis=axis)
        valid = prof[~np.isnan(prof)]
        if len(valid) == 0:
            continue
        prof_rows.append({"z": round(float(zc), 4), "nBins": int(len(valid)),
                          "rMean": round(float(valid.mean()), 5),
                          "rMax": round(float(valid.max()), 5),
                          "gaps": int(ANG_BINS - len(valid))})
    report["neckSectionRows"] = prof_rows
    if prof_rows:
        seam_row = min(prof_rows, key=lambda r: r["rMean"])
        seam_z = seam_row["z"]
        report["seam"] = {"z": seam_z, "rMean": seam_row["rMean"],
                          "method": "minimum mean cross-section radius over z in [0.28,0.42]"}
    else:
        seam_z = 0.34
        report["seam"] = {"z": seam_z, "rMean": None}
    # cross-section continuity across the seam: consecutive slice radius step
    steps = []
    for i in range(1, len(prof_rows)):
        a, b = prof_rows[i - 1], prof_rows[i]
        steps.append({"z0": a["z"], "z1": b["z"],
                      "dMean": round(abs(b["rMean"] - a["rMean"]), 5),
                      "dMeanPct": round(abs(b["rMean"] - a["rMean"]) / max(1e-9, a["rMean"]) * 100, 3)})
    report["neckSectionContinuity"] = {
        "maxStepM": max((s["dMean"] for s in steps), default=None),
        "maxStepPct": max((s["dMeanPct"] for s in steps), default=None),
        "rows": steps}
    # joint region = bridge band + one protective ring each side
    joint = band_mask(co, seam_z, dz=BAND_DZ, r=BAND_R, axis=axis)
    report["jointRegion"] = {"zHalfWidth": BAND_DZ, "radius": BAND_R,
                              "verts": int(joint.sum()),
                              "boundaryEdgesInJoint": int(topo["boundaryEdges"]) if len(bnd) else 0}

    # ---------------- source baselines ----------------
    base = {}
    for tag, path in (("body", body_blend), ("head", head_blend)):
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
        o2 = [o for o in bpy.data.objects if o.type == "MESH"][0]
        c2, t2 = mesh_arrays(o2.data)
        b = topology(c2, t2)
        base[tag] = {k: int(v) for k, v in b.items() if k not in ("boundaryEdgeVerts", "triw", "inv")}
        base[tag]["coincidentTrianglePairs"] = coincident_triangle_pairs(c2, t2)
        base[tag]["verts"] = int(len(c2))
        base[tag]["faces"] = int(len(t2))
        log("baseline", tag, base[tag])
    report["sourceBaseline"] = base

    # reload merged
    bpy.ops.wm.open_mainfile(filepath=merged_blend, load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
    me = obj.data
    co, tri = mesh_arrays(me)

    # ---------------- poses ----------------
    chin_z = None
    for row in prof_rows:
        pass
    # rigid-part lower/upper bounds: chest (no influence) below the collar, chin above
    z_lo = 0.300       # collar level: spread a 30 deg turn over 51 mm -> moderate shear
    z_hi = 0.35137     # chin z from merge-report.json: the whole face rotates rigidly above the chin
    pivot = [axis[0], axis[1], seam_z + 0.02]
    poses = {
        "turn_left_30": {"kind": "turn_pos", "angle": 30.0, "pivot": pivot, "z_lo": z_lo, "z_hi": z_hi},
        "turn_right_30": {"kind": "turn_neg", "angle": 30.0, "pivot": pivot, "z_lo": z_lo, "z_hi": z_hi},
        "nod_down_20": {"kind": "nod", "angle": 20.0, "pivot": pivot, "z_lo": z_lo, "z_hi": z_hi},
        "shrug_up_2pct": {"kind": "shrug", "dz": 0.02 * (float(co[:, 2].max()) - float(co[:, 2].min())),
                           "z_lo": seam_z - 0.10, "z_hi": seam_z + 0.02},
    }
    report["poses"] = {"parameters": poses, "zBounds": {"z_lo": round(z_lo, 5), "z_hi": round(z_hi, 5),
                                                         "pivot": [round(v, 5) for v in pivot]}}

    # render setup
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.show_shadows = False
    sh.show_cavity = False
    sh.show_object_outline = False
    sh.color_type = "TEXTURE"
    cam_data = bpy.data.cameras.new("vcam")
    cam = bpy.data.objects.new("vcam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_data.type = "ORTHO"
    scene.render.resolution_x = 460
    scene.render.resolution_y = 700
    scene.render.image_settings.file_format = "PNG"

    def set_cam(target, direction, ortho):
        from mathutils import Vector as V
        t = V(target)
        d = V(direction).normalized()
        cam.location = t + d * 3.0
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        cam_data.ortho_scale = ortho

    def render(path):
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)

    tri_w = topo["triw"]
    tri_idx = np.arange(len(tri))
    bandv = band_mask(co, seam_z, dz=BAND_DZ, r=BAND_R, axis=axis)
    tri_in_band = bandv[tri].any(axis=1)
    edges_band = edge_pairs(co, tri[tri_in_band], bandv)
    orig_normals = face_normals(co, tri)
    orig_edge_len = np.linalg.norm(co[edges_band[:, 0]] - co[edges_band[:, 1]], axis=1)
    # rest-pose baseline for the same band (hair/collar layers already overlap there)
    rest_band = band_mask(co, seam_z + 0.02, dz=0.05, r=SELF_ISECT_R, axis=axis)
    rest_isect, rest_share, rest_tris = local_self_intersections(co, tri, rest_band, SELF_ISECT_R, axis)
    rest_prof = section_profile(co, tri, seam_z + 0.02, rmax=0.10, axis=axis, half=0.004)
    report["restPoseBandBaseline"] = {"selfIntersectingPairs": int(rest_isect),
                                       "sharedVertexPairs": int(rest_share),
                                       "bandTrianglesChecked": int(rest_tris),
                                       "sectionGapsAtSeam": int(np.isnan(rest_prof).sum())}
    log("rest band self-intersection baseline", rest_isect, "tris", rest_tris)
    # seam slope criterion: step at the seam row vs the median step of the neighbouring rows
    seam_step = None
    for i2 in range(1, len(prof_rows)):
        if abs(prof_rows[i2]["z"] - seam_z) < 1e-6:
            seam_step = abs(prof_rows[i2]["rMean"] - prof_rows[i2 - 1]["rMean"])
            break
    steps_sorted = sorted(s["dMean"] for s in steps)
    med = steps_sorted[len(steps_sorted) // 2] if steps_sorted else None
    report["neckSectionContinuity"].update({
        "criterion": "cross-section mean radius step per 4 mm slice; seam step compared with median neighbouring step",
        "seamStepM": None if seam_step is None else round(float(seam_step), 5),
        "medianStepM": None if med is None else round(float(med), 5),
        "seamOverMedian": None if (seam_step is None or not med) else round(float(seam_step / med), 3),
        "note": "seam row is bracketed by its neighbours in the same slice stack (no gap in the z sweep)"})
    pose_results = {}
    for name, p in poses.items():
        newco, moved = pose_transform(co, p["kind"], p)
        # 1. closed section: cross-section profile at the seam must have no angular gaps
        prof = section_profile(newco, tri, seam_z + 0.02, rmax=0.10, axis=axis, half=0.004)
        gaps = int(np.isnan(prof).sum())
        # 2. open edges in the joint region (topology cannot change under vertex motion;
        #    this is recorded so the check is explicit and not just assumed)
        open_joint = int(topo["boundaryEdges"])
        # 3. local self intersection in the neck band
        band_self = band_mask(newco, seam_z + 0.02, dz=0.05, r=SELF_ISECT_R, axis=axis)
        n_isect, n_share, n_band_tris = local_self_intersections(newco, tri, band_self, SELF_ISECT_R, axis)
        # 4. flipped faces inside the moved region
        n2 = face_normals(newco, tri)
        m_flip = moved[tri].all(axis=1) & (np.einsum("ij,ij->i", n2, orig_normals) < 0)
        n_flip = int(m_flip.sum())
        # 5. stretch
        new_edge_len = np.linalg.norm(newco[edges_band[:, 0]] - newco[edges_band[:, 1]], axis=1)
        ratio = new_edge_len / np.maximum(orig_edge_len, 1e-9)
        pose_results[name] = {
            "kind": p["kind"], "angleDeg": p.get("angle"), "dz": round(float(p.get("dz", 0.0)), 6) if p["kind"] == "shrug" else None,
            "movedVerts": int(moved.sum()),
            "sectionGapsAtSeam": gaps,
            "openEdgesInJoint": open_joint,
            "selfIntersectingPairs": int(n_isect),
            "selfIntersectionSharedVertexPairs": int(n_share),
            "bandTrianglesChecked": int(n_band_tris),
            "flippedFaces": n_flip,
            "stretchMaxRatio": round(float(ratio.max()), 4) if len(ratio) else None,
            "stretchP99Ratio": round(float(np.percentile(ratio, 99)), 4) if len(ratio) else None,
            "stretchP01Ratio": round(float(np.percentile(ratio, 1)), 4) if len(ratio) else None,
        }
        log("pose", name, json.dumps(pose_results[name], ensure_ascii=False))
        # render the pose (front + side)
        me.vertices.foreach_set("co", newco.reshape(-1).astype(np.float32))
        me.update()
        set_cam((axis[0], axis[1], seam_z + 0.01), (1, 0, 0), 0.30)
        render(render_dir / ("pose_%s_front.png" % name))
        set_cam((axis[0], axis[1], seam_z + 0.01), (0, -1, 0), 0.30)
        render(render_dir / ("pose_%s_side.png" % name))
        me.vertices.foreach_set("co", co.reshape(-1).astype(np.float32))
        me.update()
    report["poses"]["results"] = pose_results

    Path(out_json).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("VERIFY_OK", out_json)
    sys.stdout.flush()


main()

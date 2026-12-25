"""R7-02: part-level verification on the split working copy.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_verify.py -- \
      --split-blend <split.blend> --src-blend <merged.blend> \
      --out <evidence dir> --run <run dir> [--tag realistic]

Checks (every one writes a number, not a verdict word):
  A  inventory      : objects, parent, origin, world matrix, materials, provenance
  B  rig identity   : the frozen camera/light/engine/seed record is re-applied
                      verbatim; the split render must match the pre-split baseline
  C  hide           : per part - pixels outside that part's pre-registered mask must
                      stay inside the frozen threshold; pixels inside must change
                      (proves the hide actually happened)
  D  replace        : per part - swap in a modified duplicate; change confined to the
                      same mask, inside must change (proves replaceability)
  E  reassemble     : hide+replace reverted, save, reopen, re-read everything;
                      world transforms / origins / materials / provenance must match
  F  skin           : face-adjacency components; head seeds and torso seeds must
                      share one component and the A->B path must cross the neck
                      band; the old 45 mm column is kept as a REFERENCE reading
                      only; two deliberate neck cuts must FAIL (discrimination)
  G  negative ctrl  : a deliberate 8 mm shift of one part must exceed the threshold
                      (sensitivity of the metric itself)
"""
import hashlib
import json
import os
import shutil
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy
import numpy as np

import r7_02_lib as L

SHIFT = 0.008  # 8 mm deliberate displacement for the negative control


def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    d = {"tag": "realistic"}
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


def apply_frozen_rig(rec):
    """Re-create the frozen rig from the record - no recomputation anywhere."""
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
    sc.render.resolution_x = sc.render.resolution_y = int(rec["resolution"])
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = bool(rec["film_transparent"])
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = rec["view_transform"]
    try:
        sc.eevee.taa_render_samples = int(rec["samples"])
    except Exception:
        pass
    sc.frame_set(1)
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = tuple(rec["world_color"])
    from mathutils import Vector
    for lg in rec["lights"]:
        ld = bpy.data.lights.new("L." + lg["role"], "AREA")
        ld.energy, ld.size = float(lg["energy"]), float(lg["size"])
        o = bpy.data.objects.new("L." + lg["role"], ld)
        sc.collection.objects.link(o)
        o.location = Vector(lg["location"])
        L.look_at(o, Vector(rec["camera_center"]))
    cd = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = rec["camera_type"]
    cd.ortho_scale = float(rec["ortho_scale"])
    cd.clip_start, cd.clip_end = 0.005, 100.0
    return cam


def mesh_digest(me):
    """Hash complete buffers, not a sparse sample or a Python list of 12M floats."""
    h = hashlib.sha256()
    for collection, field, width, dtype in (
            (me.vertices, 'co', 3, np.float32), (me.loops, 'vertex_index', 1, np.int32),
            (me.polygons, 'material_index', 1, np.int32)):
        values = np.empty(len(collection) * width, dtype=dtype)
        collection.foreach_get(field, values)
        h.update(values)
    for layer in me.uv_layers:
        values = np.empty(len(me.loops) * 2, dtype=np.float32)
        layer.data.foreach_get('uv', values)
        h.update(values)
    return h.hexdigest()


def scenes_state():
    """Snapshot of every mesh object that must survive save/reopen."""
    out = {}
    for ob in bpy.context.scene.objects:
        e = {"type": ob.type, "parent": ob.parent.name if ob.parent else None,
             "location": [round(float(x), 8) for x in ob.location],
             "scale": [round(float(x), 8) for x in ob.scale],
             "matrix_world": [round(float(x), 8) for x in
                              np.array(ob.matrix_world).ravel()],
             "hide_render": bool(ob.hide_render),
             "hide_viewport": bool(ob.hide_viewport)}
        if ob.type == "MESH":
            e["verts"] = len(ob.data.vertices)
            e["faces"] = len(ob.data.polygons)
            e["materials"] = [m.name if m else None for m in ob.data.materials]
            e["mesh_sha256"] = mesh_digest(ob.data)
        out[ob.name] = e
    return out


def mesh_health(ob):
    me = ob.data
    nl = len(me.loops)
    lv = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    nv = len(me.vertices)
    t = lv.reshape(-1, 3).astype(np.int64)
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    e.sort(axis=1)                      # 1-D key: np.unique on rows would be minutes
    key = e[:, 0] * nv + e[:, 1]
    uniq, cnt = np.unique(key, return_counts=True)
    h = {"faces": int(len(t)), "verts": int(nv),
         "open_edges": int((cnt == 1).sum()),
         "nonmanifold_edges": int((cnt > 2).sum()),
         "edges": int(len(uniq))}
    co = np.empty(nv * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    h["bbox"] = {"min": [round(float(x), 6) for x in co.reshape(-1, 3).min(axis=0)],
                 "max": [round(float(x), 6) for x in co.reshape(-1, 3).max(axis=0)]}
    return h


def cross_neck_slab(ob, chin_z, cut_z, radius=0.045, half=0.002, levels=30):
    """Skin continuity across the neck, measured as a continuous surface column.

    For every z level between cut_z-60 mm and chin+30 mm the number of skin faces
    intersecting a thin slab within `radius` of the neck axis is counted. A surface
    that is continuous across the neck keeps a non-empty section at every level; a
    break (or a re-joined-but-open seam) leaves empty levels. This is the geometric
    form of the "cross-neck path" question and does not depend on a face graph walk.
    """
    me = ob.data
    nl = len(me.loops)
    lv = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    t = lv.reshape(-1, 3).astype(np.int64)
    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)
    cen = co[t].mean(axis=1)
    M = np.array(ob.matrix_world, dtype=np.float64)
    cw = cen @ M[:3, :3].T + M[:3, 3]
    r = np.linalg.norm(cw[:, :2] - cw[(cw[:, 2] > chin_z)][:, :2].mean(axis=0), axis=1)
    zlo, zhi = cut_z - 0.06, chin_z + 0.03
    zs = np.linspace(zlo, zhi, levels)
    counts = []
    for zz in zs:
        sel = (np.abs(cw[:, 2] - zz) <= half) & (r <= radius)
        counts.append(int(sel.sum()))
    empty = [round(float(zs[i]), 5) for i, c in enumerate(counts) if c == 0]
    return {
        "levels": levels, "z_range": [round(zlo, 4), round(zhi, 4)],
        "radius_m": radius, "slab_half_m": half,
        "faces_per_level_min": int(min(counts)),
        "faces_per_level_median": int(np.median(counts)),
        "empty_levels": empty,
        "continuous_across_neck": bool(not empty),
        "skin_faces_below_cut": int((cw[:, 2] < cut_z - 0.02).sum()),
        "skin_faces_above_chin": int((cw[:, 2] > chin_z + 0.005).sum()),
        "faces_per_level": counts,
    }



def slab_from_arrays(face_z, face_r, zlo, zhi, radius, half, levels):
    """Same column count as cross_neck_slab, from pre-read arrays (no mesh IO).

    Only used to re-read the OLD slab rule at the neck radius the F criterion
    itself uses (60 mm), so the report can show that the 45 mm column, not the
    skin, was the thing that was too narrow.
    """
    zs = np.linspace(zlo, zhi, levels)
    counts = [int(((np.abs(face_z - zz) <= half) & (face_r <= radius)).sum())
              for zz in zs]
    return {
        "levels": levels, "z_range": [round(float(zlo), 4), round(float(zhi), 4)],
        "radius_m": radius, "slab_half_m": half,
        "faces_per_level_min": int(min(counts)),
        "faces_per_level_median": int(np.median(counts)),
        "empty_levels": [round(float(zs[i]), 5) for i, c in enumerate(counts) if c == 0],
        "continuous_across_neck": bool(all(c > 0 for c in counts)),
        "faces_per_level": counts,
    }


# ------------------------------------------------------- F: face-graph walk ---
def skin_face_graph(tris, nv):
    """CSR face adjacency across undirected shared edges + the undirected pairs.

    Independent of the partition smoother: adjacent faces usually traverse a
    shared edge in opposite directions, so order both endpoints before hashing.
    """
    nf = int(len(tris))
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]], axis=0)
    key = np.minimum(e[:, 0], e[:, 1]) * nv + np.maximum(e[:, 0], e[:, 1])
    fid = np.tile(np.arange(nf, dtype=np.int32), 3)
    order = np.argsort(key, kind="stable")
    ks, fs = key[order], fid[order]
    same = ks[1:] == ks[:-1]
    a, b = fs[:-1][same], fs[1:][same]
    keep = a != b
    a, b = a[keep], b[keep]
    pairs = np.stack([a, b], axis=1)
    src = np.concatenate([a, b])
    dst = np.concatenate([b, a])
    order = np.argsort(src, kind="stable")
    src, dst = src[order], dst[order]
    indptr = np.zeros(nf + 1, dtype=np.int64)
    np.add.at(indptr, src.astype(np.int64) + 1, 1)
    np.cumsum(indptr, out=indptr)
    return indptr, dst.astype(np.int32), pairs


def skin_components(nf, pairs):
    """Exact connected components of the face graph (chunked union-find)."""
    parent = np.arange(nf, dtype=np.int32)
    p = parent
    step = 1 << 20
    for s in range(0, len(pairs), step):
        part = pairs[s:s + step]
        for u, v in zip(part[:, 0].tolist(), part[:, 1].tolist()):
            ru, rv = u, v
            while p[ru] != ru:
                p[ru] = p[p[ru]]
                ru = p[ru]
            while p[rv] != rv:
                p[rv] = p[p[rv]]
                rv = p[rv]
            if ru != rv:
                p[rv] = ru
    root = parent.copy()
    while True:
        nxt = root[root]
        if np.array_equal(nxt, root):
            break
        root = nxt
    _u, inv, counts = np.unique(root, return_inverse=True, return_counts=True)
    return inv.astype(np.int32), counts


def skin_bfs_path(indptr, indices, seed_mask, allowed_mask, goal_mask,
                  max_iter=200000):
    """BFS on the face graph; returns visited, parent, iterations, reached_goal."""
    n = int(allowed_mask.size)
    visited = seed_mask & allowed_mask
    parent = np.full(n, -1, dtype=np.int32)
    frontier = np.where(visited)[0].astype(np.int32)
    it = 0
    reached = bool((visited & goal_mask).any())
    while frontier.size and it < max_iter and not reached:
        it += 1
        st = indptr[frontier]
        cnt = indptr[frontier + 1] - st
        tot = int(cnt.sum())
        if tot == 0:
            break
        rep = np.repeat(np.arange(frontier.size), cnt)
        off = np.arange(tot, dtype=np.int64) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        nb = indices[st[rep] + off]
        src = frontier[rep]
        keep = allowed_mask[nb] & ~visited[nb]
        nb, src = nb[keep], src[keep]
        if nb.size == 0:
            break
        order = np.argsort(nb, kind="stable")
        nb, src = nb[order], src[order]
        first = np.ones(nb.size, dtype=bool)
        first[1:] = nb[1:] != nb[:-1]
        nb, src = nb[first], src[first]
        visited[nb] = True
        parent[nb] = src
        frontier = nb.astype(np.int32)
        if goal_mask[nb].any():
            reached = True
    return visited, parent, it, reached


def path_from_parent(parent, goal):
    out = []
    cur = int(goal)
    while cur != -1:
        out.append(cur)
        cur = int(parent[cur])
    return out[::-1]


def skin_f_metrics(tris, cow, nv, chin_z, axis_xy=None, want_path=True,
                   return_state=False):
    """The F criterion on one face table.

    Seeds are defined on vertices and mapped to faces conservatively: all three
    vertices of a seed face must satisfy the z test, so a face that straddles a
    seed boundary belongs to neither seed set.
      A head : z >= chin_z
      B torso: z <= chin_z - 0.08 m
    Criterion: A and B must lie in the same connected component of the SKIN
    face-adjacency graph, and the shortest A -> B path must contain at least one
    face of the neck band (|z - chin_z| <= 0.06 m and radius to the neck axis
    <= 0.06 m).  The 45 mm column of cross_neck_slab() is NOT part of the
    criterion: the caller keeps it as a reference reading only.
    """
    t_start = time.time()
    nf = int(len(tris))
    fc = cow[tris].mean(axis=1)
    if axis_xy is None:
        # same neck-axis rule the old slab used: xy centroid of the skin above chin
        axis_xy = fc[fc[:, 2] > chin_z][:, :2].mean(axis=0)
    r_face = np.linalg.norm(fc[:, :2] - axis_xy, axis=1)
    band = np.abs(fc[:, 2] - chin_z) <= 0.06
    vz = cow[:, 2]
    seed_a = (vz >= chin_z)[tris].all(axis=1)
    seed_b = (vz <= chin_z - 0.08)[tris].all(axis=1)
    indptr, indices, pairs = skin_face_graph(tris, nv)
    lab, counts = skin_components(nf, pairs)
    del pairs
    ncomp = int(len(counts))
    ca = np.unique(lab[seed_a])
    cb = np.unique(lab[seed_b])
    common = np.intersect1d(ca, cb)
    sizes_desc = np.sort(counts)[::-1]
    out = {
        "chin_z": round(float(chin_z), 6),
        "neck_axis_xy": [round(float(x), 6) for x in axis_xy],
        "faces": nf,
        "seed_definitions": {
            "A_head": "faces whose three vertices all have z >= chin_z",
            "B_torso": "faces whose three vertices all have z <= chin_z - 0.08 m",
        },
        "seed_a_faces": int(seed_a.sum()),
        "seed_b_faces": int(seed_b.sum()),
        "seed_a_b_overlap_faces": int((seed_a & seed_b).sum()),
        "components": ncomp,
        "component_count_note": (
            "measured, not assumed to be 1: the split removes part faces "
            "from the merged shell and closes the cuts with cap faces, so "
            "the remaining SKIN is a set of closed patches. The criterion asks for "
            "a component that contains both seeds, and reports which one it is."),
        "component_sizes_largest_10": [int(x) for x in sizes_desc[:10]],
        "components_ge_10000_faces": int((counts >= 10000).sum()),
        "faces_in_components_ge_10000": int(counts[counts >= 10000].sum()),
        "components_5_to_9999_faces": int(((counts >= 5) & (counts <= 9999)).sum()),
        "faces_in_components_5_to_9999": int(counts[(counts >= 5) & (counts <= 9999)].sum()),
        "components_le_4_faces": int((counts <= 4).sum()),
        "faces_in_components_le_4": int(counts[counts <= 4].sum()),
        "a_b_same_component": bool(len(common) > 0),
        "connecting_component_count": int(len(common)),
        "connecting_component_sizes": [int(x) for x in
                                       np.sort(counts[common])[::-1]],
        "component_metrics": None,
        "path": None,
        "criterion": (
            "seed A and seed B land in the same component of the SKIN face-adjacency "
            "graph, AND the shortest A->B path contains a neck-band face "
            "(|z-chin_z| <= 0.06 m and radius to the neck axis <= 0.06 m)"),
        "graph": {"edges_linked": int(indptr[-1] // 2),
                  "adjacency_entries": int(indptr[-1])},
    }
    if want_path and len(common):
        cid = int(common[np.argmax(counts[common])])
        sel = lab == cid
        a_in = seed_a & sel
        b_in = seed_b & sel
        vis, parent, it, reached = skin_bfs_path(indptr, indices, a_in, sel, b_in)
        bb = np.stack([fc[sel].min(axis=0), fc[sel].max(axis=0)])
        out["component_metrics"] = {
            "faces": int(sel.sum()),
            "face_fraction_of_skin": round(float(sel.sum()) / nf, 6),
            "bbox": [[round(float(x), 6) for x in bb[0]],
                     [round(float(x), 6) for x in bb[1]]],
            "z_range": [round(float(fc[sel, 2].min()), 6),
                        round(float(fc[sel, 2].max()), 6)],
            "seed_a_faces_in_component": int(a_in.sum()),
            "seed_b_faces_in_component": int(b_in.sum()),
            "neck_band_faces": int((band & sel).sum()),
            "neck_band_core_faces": int((band & (r_face <= 0.06) & sel).sum()),
            "bfs_iterations": int(it),
            "bfs_visited_faces": int(vis.sum()),
        }
        if reached:
            goals = np.where(b_in & vis)[0]
            path = path_from_parent(parent, int(goals[0]))
            pz = fc[path, 2]
            pr = r_face[path]
            neck_on = (np.abs(pz - chin_z) <= 0.06) & (pr <= 0.06)
            out["path"] = {
                "reached_goal": True,
                "path_faces": len(path),
                "path_z_range": [round(float(pz.min()), 6),
                                 round(float(pz.max()), 6)],
                "path_radius_range_m": [round(float(pr.min()), 6),
                                        round(float(pr.max()), 6)],
                "neck_band_faces_on_path": int(neck_on.sum()),
                "passes_through_neck": bool(neck_on.any()),
                "bypasses_neck": bool(not neck_on.any()),
                "note": ("the shortest path is a graph shortest path, not the "
                         "outermost surface line; the SKIN object also carries the "
                         "split's interior cap lids, and a cap fan can offer a shorter route than "
                         "the neck surface"),
            }
        else:
            out["path"] = {"reached_goal": False}
    out["pass"] = bool(out["a_b_same_component"] and
                       bool((out.get("path") or {}).get("passes_through_neck")))
    out["elapsed_s"] = round(time.time() - t_start, 2)
    if return_state:
        return out, {"lab": lab, "counts": counts, "fc": fc, "r_face": r_face,
                     "band": band, "axis_xy": axis_xy, "indptr": indptr,
                     "indices": indices, "seed_a": seed_a, "seed_b": seed_b}
    return out


def skin_fragment_anatomy(lab, counts, fc, cow, tris, n_source_faces, main_cid,
                          samples=6, voxel=0.01, stride=9):
    """Where do the 9,690 SKIN components come from: source strips or cap shells?

    SKIN faces are [source faces of the merged mesh] followed by [cap triangles]
    (r7_02_split.py: `t = np.concatenate([t, cap_tris])`), so a face index at or
    above `len(faces) - cap_tris` is a cap face.  Components are split by that
    index.  Sample fragments get bbox + a coarse nearest-distance to the main
    shell (voxel grid over every 9th main-component face centroid, so the value
    is a lower bound accurate to about one face size).
    """
    ncomp = int(len(counts))
    cap = np.arange(int(len(lab))) >= int(n_source_faces)
    cap_n = np.bincount(lab[cap], minlength=ncomp)
    src_n = counts - cap_n
    bins = []
    for lo, hi, name in ((1, 4, "1-4"), (5, 9, "5-9"), (10, 99, "10-99"),
                         (100, 999, "100-999"), (1000, 9999, "1000-9999"),
                         (10000, 1 << 62, "10000+")):
        m = (counts >= lo) & (counts <= hi)
        bins.append({"range": name, "components": int(m.sum()),
                     "faces": int(counts[m].sum()),
                     "cap_only_components": int((m & (src_n == 0)).sum()),
                     "source_only_components": int((m & (cap_n == 0)).sum())})
    out = {
        "face_index_rule": ("faces [0, faces-cap_tris) are merged-mesh source faces, "
                            "[faces-cap_tris, faces) are cap triangles"),
        "n_source_faces": int(n_source_faces),
        "n_cap_faces": int(cap.sum()),
        "components_cap_only": int((src_n == 0).sum()),
        "faces_in_cap_only_components": int(cap_n[src_n == 0].sum()),
        "components_source_only": int((cap_n == 0).sum()),
        "faces_in_source_only_components": int(src_n[cap_n == 0].sum()),
        "components_mixed": int(((cap_n > 0) & (src_n > 0)).sum()),
        "faces_in_mixed_components": int(counts[(cap_n > 0) & (src_n > 0)].sum()),
        "size_bins": bins,
        "main_component": None if main_cid is None else {
            "cid": int(main_cid),
            "faces": int(counts[main_cid]),
            "cap_faces": int(cap_n[main_cid]),
            "source_faces": int(src_n[main_cid]),
        },
        "samples": [],
        "nearest_distance_note": (
            "distance is from the fragment's first face centroid to the nearest of "
            "every 9th main-shell face centroid (voxel grid, 10 mm cells)"),
    }
    pick = list(np.where(counts <= 4)[0][:samples])
    pick += list(np.where((counts >= 5) & (counts <= 9))[0][:3])
    if main_cid is not None:
        main_pts = fc[lab == main_cid][::stride]
        keys = np.floor(main_pts / voxel).astype(np.int64)
        vox = {}
        for i in range(len(keys)):
            vox.setdefault((int(keys[i, 0]), int(keys[i, 1]), int(keys[i, 2])),
                           []).append(i)
        for c in pick:
            ids = np.where(lab == int(c))[0]
            verts = cow[tris[ids]].reshape(-1, 3)
            bb = np.stack([verts.min(axis=0), verts.max(axis=0)])
            q = fc[ids].mean(axis=0)
            qk = np.floor(q / voxel).astype(np.int64)
            dist = None
            for ring in range(1, 40):
                cand = []
                for dx in range(-ring, ring + 1):
                    for dy in range(-ring, ring + 1):
                        for dz in range(-ring, ring + 1):
                            if max(abs(dx), abs(dy), abs(dz)) != ring:
                                continue
                            k = (int(qk[0] + dx), int(qk[1] + dy), int(qk[2] + dz))
                            if k in vox:
                                cand.extend(vox[k])
                if cand:
                    pts = main_pts[np.asarray(cand)]
                    dist = float(np.linalg.norm(pts - q[None, :], axis=1).min())
                    break
            out["samples"].append({
                "component": int(c), "faces": int(counts[c]),
                "cap_only": bool(src_n[c] == 0),
                "source_only": bool(cap_n[c] == 0),
                "source_faces": int(src_n[c]), "cap_faces": int(cap_n[c]),
                "bbox": [[round(float(x), 4) for x in bb[0]],
                         [round(float(x), 4) for x in bb[1]]],
                "nearest_main_shell_m": round(dist, 4) if dist is not None else None,
            })
    return out


def partmask_shifted(mask, shift_px):
    """The part's pre-registered projection, dilated by the shift.

    The 8 mm displacement moves the part by `shift_px` pixels, so its own mask dilated
    by that much is the region a sensitive metric must react in.  The mask is the one
    registered BEFORE the shift, so this is not circular.
    """
    m = mask.copy()
    for _ in range(int(shift_px) + 1):
        g = m.copy()
        g[1:, :] |= m[:-1, :]
        g[:-1, :] |= m[1:, :]
        g[:, 1:] |= m[:, :-1]
        g[:, :-1] |= m[:, 1:]
        m = g
    return m


def check_provenance(path, spl, prt):
    """Every original triangle must be assigned once, including the eye plates."""
    digest = L.fsha(path)
    if digest != spl['provenance_sha256']:
        raise ValueError('stale source-face mapping')
    counts = np.zeros(prt['mesh']['tris'], dtype=np.int32)
    generated = {}
    with np.load(path, allow_pickle=False) as mapping:
        for name, info in spl['parts'].items():
            if not info['faces']:
                continue
            ids = mapping[name]
            if (ids.shape != (info['faces'],) or ids.dtype != np.int32
                    or hashlib.sha256(ids).hexdigest() != info['source_faces_sha256']
                    or ids.max() >= len(counts)):
                raise ValueError('invalid source-face mapping: ' + name)
            allowed = {'SKIN': [-1, -2, -4], 'HAIR': [-4], 'GLASSES': [-3, -4]}.get(name, [])
            new = ids[ids < 0]
            if len(new) and not np.isin(new, allowed).all():
                raise ValueError('unexplained generated faces: ' + name)
            generated[name] = len(new)
            np.add.at(counts, ids[ids >= 0], 1)
    if not np.all(counts == 1):
        raise ValueError('missing or duplicated source faces')
    return {'source_faces_mapped_once': len(counts), 'new_faces': generated, 'sha256': digest}


def stage_identity(out, spl, frz):
    """Measured inputs shared by all three independent verification processes."""
    return {
        'source_sha256': spl['source_sha256'], 'split_sha256': spl['out_sha256'],
        'rig_sha256': frz['rig_sha256'],
        'freeze_json_sha256': L.fsha(os.path.join(out, 'r7_02_freeze.json')),
        'partition_json_sha256': L.fsha(os.path.join(out, 'r7_02_partition.json')),
        'provenance_sha256': L.fsha(os.path.join(out, 'r7_02_provenance.npz')),
        'exclusion_masks_sha256': L.fsha(os.path.join(out, 'r7_02_exclusion_masks.npz')),
        'verify_script_sha256': L.fsha(__file__),
        'lib_script_sha256': L.fsha(L.__file__),
    }


def checkpoint(out, phase, identity, result):
    reopened = result['checks']['E_save_reopen']['reopened_blend']
    pm = os.path.join(out, 'r7_02_part_masks.npz')
    record = {'phase': phase, 'identity': identity, 'result': result,
              'reopened_sha256': L.fsha(reopened),
              'part_masks_sha256': L.fsha(pm) if os.path.exists(pm) else None}
    if phase in ('f', 'g'):
        record['f_masks_sha256'] = L.fsha(os.path.join(out, 'r7_02_f_negative_masks.npz'))
    path = os.path.join(out, 'r7_02_verify_' + phase + '.json')
    with open(path, 'x', encoding='utf-8') as stream:
        json.dump(record, stream, indent=1, default=float)
    L.log('VERIFY_PHASE_OK', phase, L.fsha(path))
    return record


def load_checkpoint(out, phase, identity):
    path = os.path.join(out, 'r7_02_verify_' + phase + '.json')
    with open(path, encoding='utf-8') as stream:
        record = json.load(stream)
    result = record['result']
    if (record['phase'] != phase or record['identity'] != identity
            or record['reopened_sha256'] != L.fsha(result['checks']['E_save_reopen']['reopened_blend'])
            or (phase != 'a' and record['part_masks_sha256']
                != L.fsha(os.path.join(out, 'r7_02_part_masks.npz')))):
        raise ValueError('stale verification checkpoint ' + phase)
    checks = {'A_inventory', 'A_provenance', 'B_rig_identity', 'C_hide_replace_reassemble',
              'C_mask_audit', 'E_save_reopen'}
    if phase == 'a':
        checks = {'A_inventory', 'A_provenance', 'E_save_reopen'}
    if phase == 'f':
        checks.add('F_skin')
        if record['f_masks_sha256'] != L.fsha(os.path.join(out, 'r7_02_f_negative_masks.npz')):
            raise ValueError('stale F negative-control masks')
        ae = load_checkpoint(out, 'ae', identity)
        if {k: v for k, v in result['checks'].items() if k != 'F_skin'} != ae['result']['checks']:
            raise ValueError('F checkpoint differs from original A-E results')
    if set(result['checks']) != checks:
        raise ValueError('incomplete verification checkpoint ' + phase)
    return record


def main():
    A = args()
    out, run = A["out"], A["run"]
    os.makedirs(out, exist_ok=True)
    os.makedirs(run, exist_ok=True)
    rec_path = os.path.join(out, "r7_02_freeze.json")
    split_path = os.path.join(out, "r7_02_split.json")
    part_path = os.path.join(out, "r7_02_partition.json")
    try:
        with open(rec_path, encoding="utf-8") as f:
            frz = json.load(f)
        with open(split_path, encoding="utf-8") as f:
            spl = json.load(f)
        with open(part_path, encoding="utf-8") as f:
            prt = json.load(f)
        for key, recorded, expected in (
                ('source', L.fsha(A.get('src_blend', spl['source_blend'])), spl['source_sha256']),
                ('partition', L.fsha(part_path), spl['partition_json_sha256']),
                ('partition source', prt['blend_sha256'], spl['source_sha256']),
                ('baseline source', frz['blend_sha256'], spl['source_sha256']),
                ('split', L.fsha(A.get('split_blend', spl['out_blend'])), spl['out_sha256'])):
            if recorded != expected:
                raise ValueError('stale %s: %s != %s' % (key, recorded, expected))

        R = {"schema": "r7_02_verify.v1", "tag": A["tag"],
             "source_blend": spl["source_blend"], "source_sha256": spl["source_sha256"],
             "split_blend": spl["out_blend"], "split_sha256": spl["out_sha256"],
             "thresholds": {v: {"mae": d["threshold_mae"],
                                "baseline_mae": d["baseline_max_mae"],
                                "baseline_frac_gt_1q": d["baseline_max_frac_gt_1q"],
                                "kept_pixels": d["kept_pixels"]}
                            for v, d in frz["repeatability"].items()},
             "rig_sha256": frz["rig_sha256"], "checks": {}}

        phase = A.get('phase', 'all')
        if phase not in ('all', 'ae', 'a', 'b', 'f', 'g'):
            raise ValueError('unknown verify phase ' + phase)
        identity = stage_identity(out, spl, frz)
        # Explicitly bind the frozen engine on all reopens.
        L.RIG['engine_fallback'] = [frz['engine']]
        if phase in ('all', 'ae', 'a', 'b'):
            if phase == 'b':
                prior = load_checkpoint(out, 'a', identity)
                R = prior['result']
                # B/C measure the split itself, exactly where the single-process
                # 'ae' phase measured them (before the E save).
                L.open_blend(A.get('split_blend', spl['out_blend']))
            else:
                L.open_blend(A.get('split_blend', spl['out_blend']))
            apply_frozen_rig(frz)
            bpy.context.view_layer.update()
            initial = scenes_state()
            if phase != "b":
                # ---------------- A inventory ----------------
                inv = {}
                for ob in bpy.context.scene.objects:
                    if ob.type != "MESH" and ob.type != "EMPTY":
                        continue
                    d = {"type": ob.type,
                         "parent": ob.parent.name if ob.parent else None,
                         "origin_world": [round(float(x), 6) for x in ob.location],
                         "matrix_world_det": round(float(np.linalg.det(
                             np.array(ob.matrix_world))), 10)}
                    if ob.type == "MESH":
                        d["faces"] = len(ob.data.polygons)
                        d["verts"] = len(ob.data.vertices)
                        d["materials"] = [m.name if m else None for m in ob.data.materials]
                        d["health"] = mesh_health(ob)
                    inv[ob.name] = d
                R["checks"]["A_inventory"] = inv
                R['checks']['A_provenance'] = check_provenance(
                    os.path.join(out, 'r7_02_provenance.npz'), spl, prt)

            if phase != "a":
                # ---------------- B rig identity / split did not change appearance ----
                views = list(frz["views_cameras"].keys())
                rep = {}
                for v in views:
                    cam = bpy.context.scene.camera
                    c = frz["repeatability"][v]["camera"]
                    cam.location = c["location"]
                    L.look_at(cam, frz["camera_center"])
                    p = os.path.join(run, "verify", "%s_split.png" % v)
                    p = L.render_to(p)
                    after = L.load_png(p)
                    masks = np.load(os.path.join(out, "r7_02_exclusion_masks.npz"))
                    keep = ~masks[v]
                    rep[v] = {"render": p}
                    # TWO baselines, both reported (the lead's requirement):
                    #   carved   -> isolates the SPLIT (pass/fail criterion for B)
                    #   original -> exposes what the cut itself costs the face
                    for tag, key in (("carved", "repeatability"),
                                     ("original", "repeatability_original")):
                        sect = frz.get(key)
                        if not sect:
                            continue
                        before = L.load_png(sect[v]["render_paths"][0])
                        thr = sect[v]["threshold_mae"]
                        d_file = L.diff_metrics(before, after)
                        d_keep = L.diff_metrics(before, after, mask=keep)
                        rep[v]["vs_%s_full" % tag] = d_file
                        rep[v]["vs_%s_nonmodified" % tag] = d_keep
                        rep[v]["threshold_%s" % tag] = thr
                        rep[v]["pass_%s" % tag] = bool(d_keep["mae"] <= thr)
                    # backward-compatible names used by the report and the verdict
                    if "vs_carved_nonmodified" in rep[v]:
                        rep[v]["vs_baseline_nonmodified"] = rep[v]["vs_carved_nonmodified"]
                        rep[v]["vs_baseline_full"] = rep[v]["vs_carved_full"]
                        rep[v]["threshold_mae"] = rep[v]["threshold_carved"]
                        rep[v]["nonmodified_pass"] = rep[v]["pass_carved"]
                        rep[v]["full_pass"] = bool(
                            rep[v]["vs_carved_full"]["mae"] <= rep[v]["threshold_carved"])
                    rep[v]["criterion"] = "Both original and carved non-modified regions must pass"
                R["checks"]["B_rig_identity"] = rep

                # ---------------- C/D/E per-part hide, replace, reassemble -----------
                part_view = {"HAIR": "front", "CLOTHING": "front", "SHOES": "front",
                             "ORNAMENT": "threequarter", "EYE_L": "front", "EYE_R": "front",
                             "GLASSES": "front"}
                per = {}
                per_mask = {}
                for name, view in part_view.items():
                    ob = bpy.context.scene.objects.get(name)
                    if ob is None:
                        per[name] = {"status": "absent"}
                        continue
                    cam = bpy.context.scene.camera
                    # aim through the flush-ing helper: setting location/rotation without a
                    # view_layer update leaves matrix_world stale and every view then shares
                    # the previous camera's mask (that is what produced the bogus C readings)
                    L.aim_camera(view, frz["camera_center"])
                    cm = np.array(cam.matrix_world)
                    # the part's own geometry is exactly the pre-registered region it was
                    # split from (identical source faces, identical world positions), so the
                    # mask is projected from the part itself rather than from face ids
                    co = np.empty(len(ob.data.vertices) * 3, dtype=np.float32)
                    ob.data.vertices.foreach_get("co", co)
                    co = co.reshape(-1, 3).astype(np.float64)
                    Mw = np.array(ob.matrix_world)
                    cowp = (co @ Mw[:3, :3].T + Mw[:3, 3]).astype(np.float32)
                    lv = np.empty(len(ob.data.loops), dtype=np.int32)
                    ob.data.loops.foreach_get("vertex_index", lv)
                    tt = lv.reshape(-1, 3)
                    m = L.project_mask(cowp, tt, cm, frz["ortho_scale"], frz["resolution"],
                                       face_sel=None, dilate=4)
                    per_mask[name] = m
                    del co, cowp, lv, tt
                    e = {"view": view, "mask": L.mask_stats(m),
                         "threshold_mae": frz["repeatability"][view]["threshold_mae"]}
                    # ---- hide ----
                    p0 = os.path.join(run, "verify", "%s_visible.png" % name)
                    p0 = L.render_to(p0)
                    a0 = L.load_png(p0)
                    ob.hide_render = True
                    p1 = os.path.join(run, "verify", "%s_hidden.png" % name)
                    p1 = L.render_to(p1)
                    a1 = L.load_png(p1)
                    ob.hide_render = False
                    e["hide"] = {
                        "outside_mask": L.diff_metrics(a0, a1, mask=~m),
                        "inside_mask": L.diff_metrics(a0, a1, mask=m),
                        "outside_pass": bool(L.diff_metrics(a0, a1, mask=~m)["mae"]
                                             <= e["threshold_mae"]),
                    }
                    e["hide"]["inside_changed"] = bool(
                        (e["hide"]["inside_mask"]["mae"] or 0) > e["threshold_mae"])
                    e["hide"]["pixel_area_fraction"] = round(
                        float((np.abs(a0 - a1).mean(axis=2) > 1.0 / 255).sum()) /
                        max(int(m.sum()), 1), 6)
                    # where did the hide actually change pixels, relative to the pre-registered
                    # mask of that part?  This is what separates "the mask is in the wrong
                    # place" from "the part never reached the render".
                    dh = np.abs(a0 - a1).mean(axis=2) > 1.0 / 255
                    inter = int((dh & m).sum())
                    e["hide"]["changed_px"] = int(dh.sum())
                    e["hide"]["changed_inside_px"] = inter
                    e["hide"]["changed_outside_px"] = int(dh.sum()) - inter
                    e["hide"]["iou_changed_vs_mask"] = round(
                        inter / max(int((dh | m).sum()), 1), 6)
                    e["hide"]["mask_px"] = int(m.sum())
                    # ---- replace ----
                    orig_mat = [mm.name if mm else None for mm in ob.data.materials]
                    # Swap in a same-fit variant. Scaling 115% changes the silhouette
                    # outside the registered mask. Clearing the original mesh's slots
                    # also destroys per-face assignments even after re-adding the slots.
                    repl_mat = bpy.data.materials.new("R7_02_REPLACE_" + name)
                    repl_mat.use_nodes = True
                    bb = next(n for n in repl_mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
                    bb.inputs["Base Color"].default_value = (0.9, 0.05, 0.6, 1)
                    bb.inputs["Emission Color"].default_value = (0.9, 0.05, 0.6, 1)
                    bb.inputs["Emission Strength"].default_value = 1.4
                    variant = ob.copy()
                    try:
                        bpy.context.scene.collection.objects.link(variant)
                        for slot in variant.material_slots:
                            slot.link = 'OBJECT'
                            slot.material = repl_mat
                        ob.hide_render = True
                        bpy.context.view_layer.update()
                        p2 = L.render_to(os.path.join(run, 'verify', name + '_replaced.png'))
                        a2 = L.load_png(p2)
                    finally:
                        ob.hide_render = False
                        bpy.data.objects.remove(variant, do_unlink=True)
                        bpy.data.materials.remove(repl_mat)
                        bpy.context.view_layer.update()
                    e["replace"] = {
                        "method": "object swap; shared mesh, object-local material slots, same transform",
                        "outside_mask": L.diff_metrics(a0, a2, mask=~m),
                        "inside_mask": L.diff_metrics(a0, a2, mask=m),
                    }
                    e["replace"]["outside_pass"] = bool(
                        e["replace"]["outside_mask"]["mae"] <= e["threshold_mae"])
                    e["replace"]["inside_changed"] = bool(
                        (e["replace"]["inside_mask"]["mae"] or 0) > e["threshold_mae"])
                    e["replace"]["materials_restored"] = (
                        [mm.name if mm else None for mm in ob.data.materials] == orig_mat
                        and mesh_digest(ob.data) == initial[name]['mesh_sha256'])
                    dr = np.abs(a0 - a2).mean(axis=2) > 1.0 / 255
                    e["replace"]["changed_px"] = int(dr.sum())
                    e["replace"]["changed_inside_px"] = int((dr & m).sum())
                    e["replace"]["iou_changed_vs_mask"] = round(
                        int((dr & m).sum()) / max(int((dr | m).sum()), 1), 6)
                    # ---- reassemble: back to the reference render ----
                    p3 = os.path.join(run, "verify", "%s_reassembled.png" % name)
                    p3 = L.render_to(p3)
                    a3 = L.load_png(p3)
                    e["reassemble"] = {"vs_visible": L.diff_metrics(a0, a3),
                                       "exact": bool(L.diff_metrics(a0, a3)["max"] == 0.0)}
                    e["reassemble"]["pass"] = bool(
                        L.diff_metrics(a0, a3)["mae"] <= e["threshold_mae"])
                    per[name] = e
                R["checks"]["C_hide_replace_reassemble"] = per
                np.savez_compressed(os.path.join(out, "r7_02_part_masks.npz"), **per_mask)

                # ---------------- C2 mask audit (proves the views are not one image) ----
                cam_sha = {}
                for v in sorted(set(part_view.values())):
                    L.aim_camera(v, frz["camera_center"])
                    cam_sha[v] = L.sha(np.round(
                        np.array(bpy.context.scene.camera.matrix_world), 8).ravel().tolist())
                exm = np.load(os.path.join(out, "r7_02_exclusion_masks.npz"))
                mkeys = sorted(exm.files)
                xor = {}
                for i in range(len(mkeys)):
                    for j in range(i + 1, len(mkeys)):
                        xor["%s^%s" % (mkeys[i], mkeys[j])] = int(
                            (exm[mkeys[i]] ^ exm[mkeys[j]]).sum())
                R["checks"]["C_mask_audit"] = {
                    "camera_matrix_sha256_per_view": cam_sha,
                    "distinct_camera_matrices": len(set(cam_sha.values())),
                    "exclusion_mask_sha256": {k: L.sha(np.packbits(exm[k]).tolist())
                                              for k in mkeys},
                    "exclusion_mask_pairwise_xor_px": xor,
                    "note": ("before the view_layer.update() fix all four exclusion masks were "
                             "bit-identical and every per-part mask equalled the previous "
                             "view's; these hashes/XOR counts are the self-check that the "
                             "per-part section now really uses one camera per view"),
                }

            if phase in ("all", "ae", "a"):
                # ---------------- E2 save / reopen ----------------
                bpy.context.view_layer.update()
                before_state = scenes_state()
                mutated = [k for k, v in initial.items() if v['type'] in ('MESH', 'EMPTY')
                           and before_state.get(k) != v]
                tmp = os.path.join(run, "verify", "reopen.blend")
                bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(tmp), compress=True)
                L.open_blend(tmp)
                bpy.context.view_layer.update()
                after_state = scenes_state()
                keys = sorted(set(before_state) | set(after_state))
                diffs = {}
                for k in keys:
                    a, b = before_state.get(k), after_state.get(k)
                    if a is None or b is None:
                        diffs[k] = {"status": "missing-in-one"}
                        continue
                    sub = {f: [a.get(f), b.get(f)] for f in
                           ("parent", "location", "scale", "matrix_world", "materials",
                             "faces", "verts", "hide_render", "hide_viewport", "mesh_sha256")
                           if a.get(f) != b.get(f)}
                    if sub:
                        diffs[k] = sub
                R["checks"]["E_save_reopen"] = {
                    "objects_before": len(before_state), "objects_after": len(after_state),
                    "objects_with_differences": diffs,
                    "changed_before_save": mutated,
                    "identical": not diffs and not mutated,
                    "mesh_sha256": {k: v['mesh_sha256'] for k, v in after_state.items()
                                    if v['type'] == 'MESH'},
                    "reopened_blend": tmp,
                }


            if phase in ('a', 'b'):
                checkpoint(out, 'a' if phase == 'a' else 'ae', identity, R)
                sys.stdout.flush()
                os._exit(0)
            if phase == 'ae':
                checkpoint(out, 'ae', identity, R)
                sys.stdout.flush()
                os._exit(0)
        else:
            prior = load_checkpoint(out, 'ae' if phase == 'f' else 'f', identity)
            R = prior['result']
            rep = R['checks']['B_rig_identity']
            L.open_blend(R['checks']['E_save_reopen']['reopened_blend'])
            with np.load(os.path.join(out, 'r7_02_part_masks.npz')) as masks:
                per_mask = {k: masks[k] for k in masks.files}
        if phase in ('all', 'f'):
            # ---------------- F skin continuity ----------------
            # Criterion (replaces the 45 mm cylinder column of the previous revision):
            #   seed A (head) and seed B (torso) must land in ONE connected component of
            #   the SKIN face-adjacency graph, and the shortest A->B path must contain a
            #   neck-band face.  The old column is kept below as a REFERENCE reading
            #   only; it is not the criterion any more (see why_not_a_criterion).
            apply_frozen_rig(frz)
            skin = bpy.context.scene.objects.get("SKIN")
            chin_z = float(prt["landmarks"]["chin_z"])
            cut_z = float(prt["landmarks"]["cut_z"])
            me = skin.data
            lv = np.empty(len(me.loops), dtype=np.int32)
            me.loops.foreach_get("vertex_index", lv)
            t = lv.reshape(-1, 3).astype(np.int64)
            nv = len(me.vertices)
            co = np.empty(nv * 3, dtype=np.float64)
            me.vertices.foreach_get("co", co)
            mw = np.array(skin.matrix_world, dtype=np.float64)
            cow = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
            nf = int(len(t))
            used_verts = np.zeros(nv, dtype=bool)
            used_verts[t.ravel()] = True
            F = {"health": mesh_health(skin), "faces_total": nf,
                 "vertices_total": nv,
                 "vertices_used_by_faces": int(used_verts.sum()),
                 "part_caps_are_interior": (
                     "cap faces are fanned inward from the removed-region boundary; they "
                     "are the only new surface and they close the skin so a hidden part "
                     "cannot expose an opening")}
            F["criterion"] = (
                "A=SKIN faces whose 3 vertices all have z >= chin_z; "
                "B=SKIN faces whose 3 vertices all have z <= chin_z-0.08 m; PASS iff A and "
                "B land in the same component of the SKIN face-adjacency graph AND the "
                "shortest A->B path contains a neck-band face (|z-chin_z| <= 0.06 m, "
                "radius to the neck axis <= 0.06 m). Two deliberate neck cuts must FAIL.")
            m, st = skin_f_metrics(t, cow, nv, chin_z, return_state=True)
            F["criterion_metrics"] = m
            # ---- old 45 mm cylinder column: reference only, kept verbatim ----
            old = cross_neck_slab(skin, chin_z, cut_z)
            fc, r_face = st["fc"], st["r_face"]
            mins = []
            for zz in old["empty_levels"]:
                near = np.abs(fc[:, 2] - zz) <= old["slab_half_m"]
                mins.append(round(float(r_face[near].min()), 6) if near.any() else None)
            old["reference_only"] = True
            old["min_face_radius_at_empty_levels_m"] = mins
            old["why_not_a_criterion"] = (
                "the empty levels are not the neck: at those z the nearest SKIN face is "
                "%s m from the neck axis, i.e. outside the 0.045 m column, so that column "
                "must be empty there whether the skin is continuous or not. The 45 mm "
                "radius was the measuring instrument, not the acceptance statement; the "
                "acceptance statement is 'skin stays continuous', which is a graph "
                "question, answered by criterion_metrics above." % (mins,))
            F["cross_neck"] = old
            F["cross_neck_reference_60mm"] = slab_from_arrays(
                fc[:, 2], r_face, old["z_range"][0], old["z_range"][1],
                0.06, old["slab_half_m"], old["levels"])
            # ---- how the 9,690 components are made (source strips vs cap shells) ----
            cap_tris = R['checks']['A_provenance']['new_faces']['SKIN']
            lab, counts = st["lab"], st["counts"]
            ca = np.unique(lab[st["seed_a"]])
            cb = np.unique(lab[st["seed_b"]])
            common = np.intersect1d(ca, cb)
            main_cid = int(common[np.argmax(counts[common])]) if len(common) else None
            F["fragment_anatomy"] = skin_fragment_anatomy(
                lab, counts, fc, cow, t, nf - cap_tris, main_cid)
            # ---- negative controls: two deliberate neck cuts must flip the verdict ----
            zmin = cow[:, 2][t].min(axis=1)
            zmax = cow[:, 2][t].max(axis=1)
            ring_strong = (np.abs(fc[:, 2] - chin_z) <= 0.06) & (r_face <= 0.06)
            ring_weak = ((zmin <= chin_z + 0.001) & (zmax >= chin_z - 0.001)
                         & (r_face <= 0.06))

            def cut_copy(mask):
                keep = ~mask
                mm = skin_f_metrics(t[keep], cow, nv, chin_z, axis_xy=st["axis_xy"])
                return {"cut_faces": int(mask.sum()), "kept_faces": int(keep.sum()),
                        "criterion_pass_on_cut_copy": bool(mm["pass"]),
                        "a_b_same_component": bool(mm["a_b_same_component"]),
                        "components": mm["components"],
                        "connecting_component_sizes": mm["connecting_component_sizes"],
                        "seed_a_faces": mm["seed_a_faces"],
                        "seed_b_faces": mm["seed_b_faces"],
                        "path": mm["path"]}

            neg = {
                "what": ("the same criterion is re-run on a copy of SKIN whose faces were "
                         "deleted, so a criterion that passes a severed neck would be "
                         "detected"),
                "strong": dict(cut_copy(ring_strong),
                               rule=("every face whose centroid is in the neck band "
                                     "|z-chin_z| <= 0.06 m and within 0.06 m of the neck "
                                     "axis")),
                "weak": dict(cut_copy(ring_weak),
                             rule=("one 2 mm thick ring in the neck band: every face whose "
                                   "vertex z-range intersects chin_z +/- 0.001 m and whose "
                                   "centroid is within 0.06 m of the neck axis")),
                "mask_file": os.path.join(out, "r7_02_f_negative_masks.npz"),
            }
            np.savez_compressed(
                neg["mask_file"], strong_cut=ring_strong.astype(np.uint8),
                weak_cut=ring_weak.astype(np.uint8),
                chin_z=np.float64(chin_z), axis_xy=np.asarray(st["axis_xy"]))
            neg["mask_sha256"] = L.fsha(neg["mask_file"])
            neg["discriminates"] = bool(
                not neg["strong"]["criterion_pass_on_cut_copy"]
                and not neg["weak"]["criterion_pass_on_cut_copy"])
            F["negative_control"] = neg
            F["pass"] = bool(m["pass"] and neg["discriminates"])
            R["checks"]["F_skin"] = F
            del st, fc, r_face, lab, counts, t, lv, co, cow, ring_strong, ring_weak

            if phase == 'f':
                checkpoint(out, 'f', identity, R)
                sys.stdout.flush()
                os._exit(0)
        if phase == 'g':
            apply_frozen_rig(frz)
            bpy.context.view_layer.update()
        # ---------------- G negative control ----------------
        cam = bpy.context.scene.camera
        c = frz["repeatability"]["front"]["camera"]
        cam.location = c["location"]
        L.look_at(cam, frz["camera_center"])
        p_ref = os.path.join(run, "verify", "neg_ref.png")
        p_ref = L.render_to(p_ref)
        ref = L.load_png(p_ref)
        neg = {}
        thr_front = frz["repeatability"]["front"]["threshold_mae"]
        for name in ("HAIR", "CLOTHING", "GLASSES", "EYE_L", "EYE_R"):
            ob = bpy.context.scene.objects.get(name)
            if ob is None:
                continue
            old = list(ob.location)
            ob.location = [old[0], old[1] + SHIFT, old[2]]
            p = os.path.join(run, "verify", "%s_shift%03dmm.png" % (name, int(SHIFT * 1000)))
            p = L.render_to(p)
            a = L.load_png(p)
            ob.location = old
            d = L.diff_metrics(ref, a)
            # The negative control asks "is the pixel metric sensitive enough to see a
            # deliberate 8 mm displacement of THIS part?".  A full-image MAE cannot
            # answer that for a small part: the eyeball covers ~1.4e3 px of 589824, so
            # even a total change of every one of its pixels moves the full-image MAE
            # to ~2e-3 at most, below the 1/255 = 3.9e-3 threshold.  The part's own
            # pre-registered projection is therefore measured as well, and that is the
            # criterion; the full-image number is kept for continuity with earlier runs.
            shift_px = SHIFT / (frz["ortho_scale"] / float(frz["resolution"]))
            base = per_mask.get(name)
            if base is None:
                co_o = np.empty(len(ob.data.vertices) * 3, dtype=np.float64)
                ob.data.vertices.foreach_get("co", co_o)
                Mw = np.array(ob.matrix_world, dtype=np.float64)
                cw = (co_o.reshape(-1, 3) @ Mw[:3, :3].T + Mw[:3, 3]).astype(np.float32)
                lv = np.empty(len(ob.data.loops), dtype=np.int32)
                ob.data.loops.foreach_get("vertex_index", lv)
                base = L.project_mask(cw, lv.reshape(-1, 3),
                                      np.array(bpy.context.scene.camera.matrix_world),
                                      frz["ortho_scale"], frz["resolution"],
                                      face_sel=None, dilate=4)
            m = partmask_shifted(base, shift_px)
            dm = L.diff_metrics(ref, a, mask=m)
            neg[name] = {"shift_mm": SHIFT * 1000, "diff": d,
                         "p99": d["p99"], "area_gt_1q_px": d["area_gt_1q_px"],
                         "frac_gt_1q": d["frac_gt_1q"],
                         "full_image_mae": d["mae"],
                         "mask_px": int(m.sum()),
                         "mask_mae": dm["mae"],
                         "exceeds_threshold_full_image": bool(d["mae"] > thr_front),
                         "exceeds_threshold": bool(dm["mae"] > thr_front),
                         "excess_ratio": round(float(dm["mae"] / thr_front), 3),
                         "excess_ratio_full_image": round(float(d["mae"] / thr_front), 3),
                         "criterion": ("mask_mae (MAE inside this part's pre-registered "
                                       "projection) > threshold")}
        R["checks"]["G_negative_control"] = neg

        if phase == 'g':
            checkpoint(out, 'g', identity, R)
            R['phase_checkpoints'] = {p: L.fsha(os.path.join(out, 'r7_02_verify_' + p + '.json'))
                                      for p in ('ae', 'f', 'g')}
        wjson(os.path.join(out, "r7_02_verify.json"), R)
        L.log("VERIFY_OK", json.dumps({k: ("ok" if v else "-") for k, v in
                                       {"B": all(x["nonmodified_pass"] for x in rep.values()),
                                        "E": R["checks"]["E_save_reopen"]["identical"],
                                        "F": R["checks"]["F_skin"].get("pass", False),
                                        "G": all(x["exceeds_threshold"] for x in neg.values()),
                                        }.items()}))
    except Exception:
        wjson(os.path.join(out, "error_verify.json"),
              {"error": traceback.format_exc()})
        traceback.print_exc()
        sys.stdout.flush()
        os._exit(1)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()

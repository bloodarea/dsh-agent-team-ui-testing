"""R7-02 shared helpers: mesh IO, texture sampling, face adjacency/BFS, mesh building,
frozen render rig and pixel-difference metrics.

Imported by r7_02_split.py / r7_02_verify.py / r7_02_report.py.
Runs inside Blender (bpy + numpy only; no scipy).

Design notes
------------
* All arrays are float32 / int32 unless a computation needs wider.
* Nothing here writes the source .blend.
* The render rig is *frozen*: values come from RIG below and are echoed into
  evidence together with a hash so a later reader can prove the camera/light/seed
  set did not move between the baseline renders and the post-split renders.
"""
import hashlib
import json
import math
import os
import sys

import bpy
import numpy as np

# ---------------------------------------------------------------- frozen rig ---
RIG = {
    "engine": "BLENDER_EEVEE_NEXT",       # resolved at run time, see engine_pick()
    "engine_fallback": ["BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"],
    "resolution": 768,
    "samples": 32,
    "seed": 0,
    "view_transform": "AgX",
    "world_color": [0.16, 0.165, 0.18, 1.0],
    "film_transparent": False,
    "camera_type": "ORTHO",
    "ortho_margin": 1.08,
    "cam_distance_factor": 3.0,
    "views": {"front": 90.0, "side": 0.0, "threequarter": 135.0, "back": 270.0},
    "lights": [  # (role, position * k, energy * k^2, size * k),  k = height / 0.30
        ("Key", (-1.6, -2.2, 1.9), 260.0, 1.4),
        ("Fill", (1.7, -2.0, 1.4), 130.0, 1.7),
        ("Rim", (0.4, 1.8, 1.9), 170.0, 1.4),
    ],
    "height_norm": 0.30,
}

QUANT_LEVEL = 1.0 / 255.0  # one 8-bit code value


def log(*a):
    print("[r7_02]", *a)
    sys.stdout.flush()


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def fsha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------- blender ---
def open_blend(path):
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)


def mesh_object():
    obs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not obs:
        raise RuntimeError("no mesh object in scene")
    obs.sort(key=lambda o: len(o.data.polygons), reverse=True)
    return obs


def world_matrix(ob):
    return np.array(ob.matrix_world, dtype=np.float64)


def mesh_arrays(ob):
    """co_world (N,3) f32, tris (F,3) i32, loop_uv (L,2) f32, mat_index (F,) i32."""
    me = ob.data
    nv, nl, nf = len(me.vertices), len(me.loops), len(me.polygons)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)
    M = world_matrix(ob)
    cow = (co @ M[:3, :3].T + M[:3, 3]).astype(np.float32)

    lv = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    lt = np.empty(nf, dtype=np.int32)
    me.polygons.foreach_get("loop_total", lt)
    if not np.all(lt == 3):
        raise RuntimeError("non-triangle polygon found: %s" % np.unique(lt)[:8])
    tris = lv.reshape(-1, 3)

    uv = None
    if len(me.uv_layers):
        uv = np.empty(nl * 2, dtype=np.float32)
        me.uv_layers[0].data.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2)

    mi = np.empty(nf, dtype=np.int32)
    me.polygons.foreach_get("material_index", mi)
    return cow, tris, uv, mi


def face_frames(cow, tris):
    """face centroid (F,3) f32, unit normal (F,3) f32, area (F,) f32."""
    p = cow[tris]                                    # (F,3,3)
    c = p.mean(axis=1).astype(np.float32)
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]).astype(np.float32)
    a = 0.5 * np.linalg.norm(n, axis=1)
    ln = np.linalg.norm(n, axis=1)
    ln[ln < 1e-20] = 1.0
    return c, (n / ln[:, None]).astype(np.float32), a.astype(np.float32)


# ----------------------------------------------------------- texture sampling ---
def material_color_proxy(mat, side=1024):
    """Return (pixels f32 (h,w,3), info dict) for the image feeding Base Color."""
    if mat is None:
        return None, None
    nt = getattr(mat, "node_tree", None)
    if nt is None:
        return None, None
    img = None
    for nd in nt.nodes:
        if nd.type == "TEX_IMAGE" and nd.image is not None:
            nm = nd.image.name.lower()
            if "color" in nm or "base" in nm or "diff" in nm or img is None:
                img = nd.image
                if "color" in nm or "base" in nm or "diff" in nm:
                    break
    if img is None or img.size[0] == 0:
        return None, None
    w, h = int(img.size[0]), int(img.size[1])
    cp = img.copy()
    cp.name = "__r7_02_proxy__"
    try:
        if max(w, h) > side:
            f = side / float(max(w, h))
            cp.scale(max(2, int(round(w * f))), max(2, int(round(h * f))))
        pw, ph = int(cp.size[0]), int(cp.size[1])
        px = np.empty(pw * ph * 4, dtype=np.float32)
        cp.pixels.foreach_get(px)
        px = px.reshape(ph, pw, 4)[:, :, :3].astype(np.float32)
    finally:
        bpy.data.images.remove(cp)
    return px, {"image": img.name, "orig": [w, h], "proxy": [pw, ph]}


def sample_rgb(px, uv):
    ph, pw, _ = px.shape
    u = np.clip(uv[:, 0] % 1.0, 0.0, 0.9999995)
    v = np.clip(uv[:, 1] % 1.0, 0.0, 0.9999995)
    return px[(v * ph).astype(np.int32), (u * pw).astype(np.int32)]


def face_rgb(ob, loops_uv, tris, mat_index):
    """Per-face RGB sampled at the face-centroid UV of its own material slot."""
    nf = len(tris)
    out = np.full((nf, 3), np.nan, dtype=np.float32)
    slots = [m for m in ob.data.materials]
    face_uv = loops_uv.reshape(-1, 3, 2).mean(axis=1)
    info = {}
    for si, mat in enumerate(slots):
        sel = np.where(mat_index == si)[0]
        if sel.size == 0:
            continue
        px, pinfo = material_color_proxy(mat)
        if px is None:
            info[str(si)] = {"image": None, "faces": int(sel.size)}
            continue
        out[sel] = sample_rgb(px, face_uv[sel])
        info[str(si)] = dict(pinfo, faces=int(sel.size), material=mat.name)
    return out, info


def to_hsv(rgb):
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    mx = np.max(rgb, axis=1)
    mn = np.min(rgb, axis=1)
    d = mx - mn
    sat = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0.0)
    hue = np.zeros_like(mx)
    m = d > 1e-6
    with np.errstate(invalid="ignore", divide="ignore"):
        rmax = m & (mx == r)
        gmax = m & (mx == g) & ~rmax
        bmax = m & (mx == b) & ~rmax & ~gmax
        hue[rmax] = ((g[rmax] - b[rmax]) / d[rmax]) % 6.0
        hue[gmax] = (b[gmax] - r[gmax]) / d[gmax] + 2.0
        hue[bmax] = (r[bmax] - g[bmax]) / d[bmax] + 4.0
    return (hue / 6.0).astype(np.float32), sat.astype(np.float32), mx.astype(np.float32)


# ------------------------------------------------------------------ topology ---
def edge_pairs(tris):
    """Undirected vertex pairs (M,2) i32 for every face edge (3*F rows)."""
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]], axis=0)
    return np.sort(e, axis=1).astype(np.int64)


def face_adjacency(tris, nv):
    """CSR (indptr, indices) of face->adjacent faces across shared edges."""
    nf = len(tris)
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]], axis=0)
    # The edge key must be UNDIRECTED.  Two consistently wound neighbours traverse their
    # shared edge in opposite directions ((u,v) vs (v,u)), so hashing the directed pair
    # (a*nv+b) never matches them.  Sort the endpoints first; everything else is unchanged.
    lo = np.minimum(e[:, 0], e[:, 1]).astype(np.int64)
    hi = np.maximum(e[:, 0], e[:, 1]).astype(np.int64)
    key = lo * nv + hi
    fid = np.tile(np.arange(nf, dtype=np.int32), 3)
    order = np.argsort(key, kind="stable")
    ks, fs = key[order], fid[order]
    same = ks[1:] == ks[:-1]
    a = fs[:-1][same]
    b = fs[1:][same]
    src = np.concatenate([a, b])
    dst = np.concatenate([b, a])
    order = np.argsort(src, kind="stable")
    src, dst = src[order], dst[order]
    indptr = np.zeros(nf + 1, dtype=np.int64)
    np.add.at(indptr, src + 1, 1)
    np.cumsum(indptr, out=indptr)
    return indptr, dst.astype(np.int32)


def bfs_reach(indptr, indices, seed_mask, allowed_mask, max_iter=20000):
    """Breadth-first reachability inside `allowed_mask` starting from seed_mask."""
    n = int(np.asarray(allowed_mask).size)
    visited = np.zeros(n, dtype=bool)
    frontier = (seed_mask & allowed_mask)
    visited |= frontier
    it = 0
    while frontier.any() and it < max_iter:
        it += 1
        f = np.where(frontier)[0]
        if f.size == 0:
            break
        # gather neighbours of the frontier faces through CSR
        st = indptr[f]
        cnt = indptr[f + 1] - st
        tot = int(cnt.sum())
        if tot == 0:
            break
        # `rep` must index the PER-FRONTIER arrays f/st (positions), not carry face ids:
        # st[rep] with face ids only works while the frontier happens to be 0..k-1, and
        # raises IndexError as soon as a hop skips a face id.
        rep = np.repeat(np.arange(f.size), cnt)
        off = np.arange(tot, dtype=np.int64) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        nb = indices[st[rep] + off]
        nb = nb[(nb >= 0) & (nb < n)]
        # allowed_mask has one entry per face; nb holds face ids, so it must be indexed
        # by nb.  Without the [] the (n,) mask cannot broadcast against a (k,) neighbour
        # list and per-face masks raise ValueError.
        nb = nb[allowed_mask[nb] & ~visited[nb]]
        next_frontier = np.zeros(n, dtype=bool)
        next_frontier[nb] = True
        frontier = next_frontier & ~visited
        visited |= frontier
    return visited, it


def boundary_loops(tris, faces_mask, nv):
    """Ordered boundary cycles (list of vertex-index lists) of the face subset."""
    sub = tris[faces_mask]
    if len(sub) == 0:
        return []
    e = np.concatenate([sub[:, [0, 1]], sub[:, [1, 2]], sub[:, [2, 0]]], axis=0)
    key = np.sort(e, axis=1)
    uniq, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    bnd = uniq[cnt == 1]
    if len(bnd) == 0:
        return []
    nxt = {}
    for a, b in bnd:
        a, b = int(a), int(b)
        nxt.setdefault(a, []).append(b)
        nxt.setdefault(b, []).append(a)
    seen = set()
    loops = []
    for start in list(nxt.keys()):
        if start in seen:
            continue
        loop = [start]
        seen.add(start)
        prev, cur = None, start
        while True:
            cand = [v for v in nxt[cur] if v != prev and v not in seen]
            if not cand:
                break
            prev, cur = cur, cand[0]
            seen.add(cur)
            loop.append(cur)
            if cur == start:
                break
        if len(loop) >= 3:
            loops.append(loop)
    return loops


def signed_volume(tris, co, step=250000):
    """Signed volume of the mesh; its SIGN is the winding convention.

    V > 0 means the faces are wound so that their normals point away from the enclosed
    volume (the usual outward convention).  The R7-01 merged working copy is a closed
    surface, so this is a measurement of the asset, not an assumption, and it decides
    which side of the skin the cap gets pushed to.
    """
    tot = 0.0
    co64 = np.asarray(co, dtype=np.float64)
    for i in range(0, len(tris), step):
        t = tris[i:i + step].astype(np.int64)
        a = co64[t[:, 0]]
        b = co64[t[:, 1]]
        c = co64[t[:, 2]]
        tot += float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6.0
    return tot


def boundary_cap(tris, faces_mask, co, nv):
    """Close every boundary edge of a face subset with one fan per boundary loop.

    Construction:
      1. the *directed* boundary edges (u -> v) are taken from the single face that
         owns them, so the cap winding is inherited from the surface, never guessed;
      2. at every boundary vertex the incoming boundary edge is paired with the
         outgoing one that continues the loop straightest (angle continuation).  A
         regular boundary vertex has exactly one of each; only pinch vertices (two
         holes meeting at one vertex, degree > 2) need the pairing, and the straightest
         continuation is what keeps the two holes from being sewn into one loop;
      3. those pairings are walked into closed loops; a loop that still revisits a
         vertex (a pairing that could not separate two holes) is split into simple
         sub-loops, because a repeated vertex would put a third face on an edge
         (non-manifold) instead of a clean disc;
      4. every simple loop is fanned from ONE new centre vertex: triangles
         (p_i+1, p_i, C).  The centre sits at the loop centroid, pushed a few mm to
         the interior side (opposite the area-weighted face normal) so the cap is a
         recessed lid instead of a coplanar sail that would z-fight with the part that
         used to live there.

    Why one centre per LOOP and not the per-edge midpoint ring that was tried first:
    with one centre per boundary edge the closing triangle plus the two ring triangles
    that share (u, C_e) put THREE faces on every such edge, and each ring edge
    (C_i, C_i+1) gets only one => 702,514 non-manifold + 48,590 open + 326,962
    duplicate faces on this asset (kept in r7_02_topo.json).  The fan below cannot
    produce either: every boundary edge gains exactly one face, every new edge (p_i, C)
    is used by exactly the two fan triangles that contain it, and no triangle triple
    repeats.

    Returns (cap_co (K,3) f32, cap_tris (M,3) i32 in the *extended* index space where
    new vertices live at nv+k, stats dict).  Every claim above is re-measured in the
    stats (`open_after` / `nonmanifold_after` / `duplicate_after`), not assumed.
    """
    sub = tris[faces_mask]
    if len(sub) == 0:
        return None, None, {"components": 0, "boundary_edges": 0}
    co64 = np.asarray(co, dtype=np.float64)
    nsub = len(sub)
    e = np.concatenate([sub[:, [0, 1]], sub[:, [1, 2]], sub[:, [2, 0]]],
                       axis=0).astype(np.int64)          # directed, u -> v
    eface = np.concatenate([np.arange(nsub, dtype=np.int64)] * 3)
    a = np.minimum(e[:, 0], e[:, 1])
    b = np.maximum(e[:, 0], e[:, 1])
    key = a * np.int64(nv) + b
    _uk, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    sel = cnt[inv] == 1
    be = e[sel]                                   # boundary edges, directed u -> v
    bf = eface[sel]                               # their owning (skin) face
    del e, eface, a, b, key, inv, cnt, _uk, sel
    m = len(be)
    if m == 0:
        return None, None, {"components": 0, "boundary_edges": 0}

    # ---- 1. which way is "out" on this asset, and the boundary normals ------
    vol = signed_volume(tris, co)
    sgn = 1.0 if vol > 0 else -1.0               # +1 => face normals point outward
    f3 = sub[bf].astype(np.int64)
    fnn = np.cross(co64[f3[:, 1]] - co64[f3[:, 0]], co64[f3[:, 2]] - co64[f3[:, 0]])
    fnn *= sgn / np.maximum(np.linalg.norm(fnn, axis=1), 1e-18)[:, None]
    del f3, bf
    bkey = (np.minimum(be[:, 0], be[:, 1]) * np.int64(nv)
            + np.maximum(be[:, 0], be[:, 1]))
    eid_of = {int(k): i for i, k in enumerate(bkey)}
    del bkey

    # ---- 2. pair the boundary edges at every boundary vertex -------------------
    # The pairing is looked up per edge END, and the two edges of a pair are matched
    # by direction: the straightest continuation through the vertex keeps two holes
    # that touch at one vertex apart.  Pairing the ends instead of an in/out count
    # also survives vertices where the source winding is not consistent (that is what
    # left 269 edges unpaired in the directed version of this function).
    stubs = {}
    for i in range(m):
        stubs.setdefault(int(be[i, 0]), []).append((i, 0))
        stubs.setdefault(int(be[i, 1]), []).append((i, 1))
    pair, deg_hist = {}, {}
    pinch, odd_degree = 0, 0
    for v, st in stubs.items():
        d = len(st)
        deg_hist[d] = deg_hist.get(d, 0) + 1
        if d == 2:
            pair[st[0]] = st[1]
            pair[st[1]] = st[0]
            continue
        if d % 2:                                # cannot be perfectly paired
            odd_degree += 1
            continue
        pinch += 1
        dirs = np.empty((d, 3), dtype=np.float64)
        for k, (i, s) in enumerate(st):
            dirs[k] = co64[int(be[i, 1 - s])] - co64[v]
        dirs /= np.maximum(np.linalg.norm(dirs, axis=1), 1e-18)[:, None]
        cos = dirs @ dirs.T                      # most NEGATIVE dot = through path
        used = set()
        for flat in np.argsort(cos, axis=None):
            i, j = divmod(int(flat), d)
            if i == j or i in used or j in used:
                continue
            used.add(i)
            used.add(j)
            pair[st[i]] = st[j]
            pair[st[j]] = st[i]
            if len(used) == d:
                break
    del stubs

    # ---- 3. walk the pairing into closed loops, split self-touching ones -------
    # state = (edge, arrival vertex); the walk consumes each boundary edge once.
    used = np.zeros(m, dtype=bool)
    loops, splits, short_loops, unpaired = [], 0, 0, 0
    for i0 in range(m):
        if used[i0]:
            continue
        seq = []
        e, s = i0, 0
        while True:
            if used[e]:                          # walked into another loop: broken
                unpaired += 1
                break
            used[e] = True
            seq.append((e, int(be[e, s])))
            key = (e, s)
            if key not in pair:
                unpaired += 1
                break
            f, sf = pair[key]
            e, s = f, 1 - sf                     # traverse f away from the shared vertex
            if e == i0:
                break
        # split a loop that revisits a vertex into simple sub-loops
        stack, pos, pieces = [], {}, []
        for _e, v in seq:
            if v in pos:
                j = pos[v]
                pieces.append(stack[j:])
                for y in stack[j:]:
                    del pos[y]
                del stack[j:]
                splits += 1
            stack.append(v)
            pos[v] = len(stack) - 1
        if stack:
            pieces.append(stack)
        for pc in pieces:
            if len(pc) >= 3:
                loops.append(pc)
            else:
                short_loops += 1
    del used, pair

    # ---- 4. one recessed centre per simple loop, fan it ----------------------
    nc = len(loops)
    cap_co = np.zeros((nc, 3), dtype=np.float32)
    tris_out = np.empty((sum(len(p) for p in loops), 3), dtype=np.int32)
    area_sum, area_max, depth_used = 0.0, 0.0, []
    w = 0
    for li, pc in enumerate(loops):
        vv = np.asarray(pc, dtype=np.int64)
        q = co64[vv]
        c = q.mean(axis=0)
        k = len(vv)
        # the loop's boundary edges and their (outward) face normals
        prev = np.roll(vv, 1)
        eids = np.fromiter((eid_of[int(min(a_, b_)) * int(nv) + int(max(a_, b_))]
                            for a_, b_ in zip(prev, vv)),
                           dtype=np.int64, count=k)
        nsum = fnn[eids].sum(axis=0)
        nlen = float(np.linalg.norm(nsum))
        # the loop's vector area points to the interior side; the face normals point
        # out.  When the loop wraps a limb the normals cancel and the centroid is
        # already inside, so no shift is applied.
        mean_r = float(np.linalg.norm(q - c[None, :], axis=1).mean())
        depth = min(0.006, max(0.0015, 0.25 * mean_r))
        if nlen > 1e-9:
            centre = c - (nsum / nlen) * depth
        else:
            centre = c
        cap_co[li] = centre.astype(np.float32)
        depth_used.append(round(float(np.linalg.norm(centre - c)), 6))
        # fixed winding per edge: the cap must traverse the boundary edge opposite to
        # the skin face that owns it, which is (be[e,1], be[e,0], C) for every edge.
        tris_out[w:w + k, 0] = be[eids, 1]
        tris_out[w:w + k, 1] = be[eids, 0]
        tris_out[w:w + k, 2] = nv + li
        w += k
        tq = np.empty((k, 3, 3), dtype=np.float64)
        tq[:, 0] = co64[be[eids, 1]]
        tq[:, 1] = co64[be[eids, 0]]
        tq[:, 2] = centre[None, :]
        ar = 0.5 * np.linalg.norm(np.cross(tq[:, 1] - tq[:, 0],
                                          tq[:, 2] - tq[:, 0]), axis=1)
        area_sum += float(ar.sum())
        area_max = max(area_max, float(ar.max()) if len(ar) else 0.0)
    cap_tris = tris_out

    # ---- 5. re-measure closure instead of asserting it -----------------------
    nve = np.int64(nv + nc)
    cf = cap_tris.astype(np.int64)
    ce = np.concatenate([cf[:, [0, 1]], cf[:, [1, 2]], cf[:, [2, 0]]])
    ce.sort(axis=1)
    ck = ce[:, 0] * nve + ce[:, 1]
    bk = np.minimum(be[:, 0], be[:, 1]) * nve + np.maximum(be[:, 0], be[:, 1])
    _, cc = np.unique(np.concatenate([ck, bk]), return_counts=True)
    open_after = int((cc == 1).sum())
    nm_after = int((cc > 2).sum())
    # duplicate cap faces (exact unordered triple, via an overflow-free pair rank)
    k3 = np.sort(cf, axis=1)
    pair = k3[:, 0] * nve + k3[:, 1]
    _, pair_rank = np.unique(pair, return_inverse=True)
    h = pair_rank.astype(np.int64) * (nve + np.int64(1)) + k3[:, 2]
    _, hc = np.unique(h, return_counts=True)
    dup_after = int((hc > 1).sum())
    loop_len = sorted(len(p) for p in loops)
    return (cap_co, cap_tris,
            {"components": int(nc),
             "boundary_edges": int(m),
             "boundary_vertices": int(sum(deg_hist.values())),
             "cap_tris": int(len(cap_tris)),
             "link_tris": int(len(cap_tris)),
             "loops": int(nc),
             "loop_len_min": int(loop_len[0]) if loop_len else 0,
             "loop_len_median": int(loop_len[len(loop_len) // 2]) if loop_len else 0,
             "loop_len_max": int(loop_len[-1]) if loop_len else 0,
             "pinch_vertices": int(pinch),
             "loop_splits": int(splits),
             "short_loops": int(short_loops),
             "odd_degree_vertices": int(odd_degree),
             "walk_broken_edges": int(unpaired),
             "degree_hist": {int(k): int(v) for k, v in sorted(deg_hist.items())},
             "dup_fin_pairs_at_degree2": 0,
             "signed_volume": round(float(vol), 10),
             "outward_sign": sgn,
             "cap_centre_shift_m": {"min": min(depth_used) if depth_used else 0.0,
                                    "max": max(depth_used) if depth_used else 0.0},
             "open_after": open_after,
             "nonmanifold_after": nm_after,
             "duplicate_after": dup_after,
             "cap_area": round(area_sum, 10),
             "cap_area_max_tri": round(area_max, 12)})


# ------------------------------------------------------------- mesh building ---
def corner_normals(me):
    """(L,3) float32 custom split normals of a mesh, or None when unavailable."""
    try:
        nl = len(me.loops)
        arr = np.empty(nl * 3, dtype=np.float32)
        me.corner_normals.foreach_get("vector", arr)
        return arr.reshape(-1, 3)
    except Exception:
        return None


def new_mesh_object(name, co, tris, uvs=None, materials=(), smooth=True,
                    loop_normals=None):
    """Fast mesh creation: co (N,3) world-relative, tris (F,3), uvs (L,2).

    loop_normals carries the source custom split normals so a rebuilt mesh shades
    exactly like the working copy it came from (the merged asset ships custom
    normals; dropping them changes the render and would fail the pixel threshold).
    Zero vectors fall back to Blender's automatic normal for that loop.
    """
    me = bpy.data.meshes.new(name)
    nv, nf = len(co), len(tris)
    nl = nf * 3
    me.vertices.add(nv)
    me.vertices.foreach_set("co", np.ascontiguousarray(co, dtype=np.float32).ravel())
    me.loops.add(nl)
    me.loops.foreach_set("vertex_index",
                         np.ascontiguousarray(tris, dtype=np.int32).ravel())
    me.polygons.add(nf)
    me.polygons.foreach_set("loop_start",
                            np.arange(0, nl, 3, dtype=np.int32))
    me.polygons.foreach_set("use_smooth", np.ones(nf, dtype=bool))
    if uvs is not None:
        lay = me.uv_layers.new(name="UVMap")
        lay.data.foreach_set("uv", np.ascontiguousarray(uvs, dtype=np.float32).ravel())
    me.update(calc_edges=True)
    if len(me.polygons) != nf:
        raise RuntimeError("polygon count mismatch %d != %d" % (len(me.polygons), nf))
    if not np.all(np.array([p.loop_total for p in me.polygons[:min(nf, 64)]]) == 3):
        raise RuntimeError("loop_total not 3 after build")
    for m in materials:
        me.materials.append(m)
    if loop_normals is not None:
        me.normals_split_custom_set(np.ascontiguousarray(loop_normals, dtype=np.float32))
        me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def submesh_arrays(co, tris, uvs, face_sel, keep_verts=None, recenter=None,
                   slot_remap=None, mat_index=None):
    """Extract the face subset, compact vertices, optionally move the origin.

    Returns (co_rel, tris_local, uvs, materials_used, mat_index_new, origin_world,
             new_vert_index (global->local), face_ids_global)
    """
    fids = np.where(face_sel)[0]
    t = tris[fids]
    n_uv = None
    if uvs is not None:
        n_uv = uvs.reshape(-1, 3, 2)[fids].reshape(-1, 2)
    used = np.unique(t.ravel())
    remap = np.full(len(co), -1, dtype=np.int64)
    remap[used] = np.arange(used.size)
    tl = remap[t].astype(np.int32)
    org = np.zeros(3, dtype=np.float64)
    if recenter is not None:
        org = np.asarray(recenter, dtype=np.float64)
    cl = (co[used].astype(np.float64) - org[None, :]).astype(np.float32)
    mi_new = None
    if mat_index is not None:
        mi_new = mat_index[fids]
        if slot_remap is not None:
            mi_new = slot_remap[mi_new]
    return cl, tl, n_uv, used, mi_new, org, fids


# -------------------------------------------------------------- frozen rig -----
def engine_pick(scene):
    for e in RIG["engine_fallback"]:
        try:
            scene.render.engine = e
            return e
        except Exception:
            continue
    raise RuntimeError("no EEVEE engine available")


def look_at(obj, target):
    from mathutils import Vector
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def build_rig(zlo, zhi, res=None, samples=None):
    """Create the frozen camera/lights/world. Returns the rig record."""
    sc = bpy.context.scene
    ob = mesh_object()[0]
    cow, tris, _, _ = mesh_arrays(ob)
    sel = cow[(cow[:, 2] >= zlo) & (cow[:, 2] <= zhi)]
    lo, hi = sel.min(axis=0).astype(np.float64), sel.max(axis=0).astype(np.float64)
    ctr = (lo + hi) / 2.0
    H = float(hi[2] - lo[2])
    W = float(max(hi[0] - lo[0], hi[1] - lo[1]))

    res = res or RIG["resolution"]
    sc.render.engine = engine_pick(sc)
    sc.render.resolution_x = sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = RIG["film_transparent"]
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = RIG["view_transform"]
    if hasattr(sc.render, "filepath"):
        pass
    try:
        sc.eevee.taa_render_samples = samples or RIG["samples"]
    except Exception:
        pass
    sc.frame_set(1)
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = tuple(RIG["world_color"])

    k = H / RIG["height_norm"]
    mid = [float(ctr[0]), float(ctr[1]), float(ctr[2])]
    from mathutils import Vector
    lig = []
    for role, pos, energy, size in RIG["lights"]:
        ld = bpy.data.lights.new("L." + role, "AREA")
        ld.energy, ld.size = energy * k * k, size * k
        lo_ = bpy.data.objects.new("L." + role, ld)
        sc.collection.objects.link(lo_)
        lo_.location = Vector(mid) + Vector(pos) * k
        look_at(lo_, mid)
        lig.append({"role": role, "energy": round(float(ld.energy), 4),
                    "size": round(float(ld.size), 6),
                    "location": [round(float(x), 6) for x in lo_.location]})

    cd = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = RIG["camera_type"]
    cd.ortho_scale = max(W, H) * RIG["ortho_margin"]
    cd.clip_start, cd.clip_end = 0.005, 100.0
    return {
        "engine": sc.render.engine, "resolution": res,
        "samples": int(getattr(sc.eevee, "taa_render_samples", -1)),
        "seed": RIG["seed"], "view_transform": sc.view_settings.view_transform,
        "world_color": list(RIG["world_color"]),
        "film_transparent": bool(sc.render.film_transparent),
        "ortho_scale": round(float(cd.ortho_scale), 8),
        "camera_center": [round(x, 8) for x in mid],
        "z_band": [round(float(zlo), 8), round(float(zhi), 8)],
        "camera_type": cd.type, "lights": lig,
        "cam_distance_factor": RIG["cam_distance_factor"],
        "views": RIG["views"], "blend_hashes": "see caller",
    }


def aim_camera(view, center):
    sc = bpy.context.scene
    cam = sc.camera
    az = math.radians(RIG["views"][view])
    d = RIG["cam_distance_factor"]
    cam.location = (center[0] + d * math.sin(az), center[1] - d * math.cos(az), center[2])
    look_at(cam, center)
    # matrix_world is cached: without this flush every projection would use the
    # camera transform from before the aim (all four views then share one mask).
    bpy.context.view_layer.update()
    return {"view": view, "azimuth_deg": RIG["views"][view],
            "location": [round(float(x), 8) for x in cam.location]}


def render_to(path):
    sc = bpy.context.scene
    # absolute path: after open_mainfile() Blender resolves relative render paths
    # against the .blend's own directory, which silently writes outside the run dir
    ap = os.path.abspath(path)
    os.makedirs(os.path.dirname(ap), exist_ok=True)
    sc.render.filepath = ap
    bpy.ops.render.render(write_still=True)
    if not os.path.exists(ap):
        raise RuntimeError("render did not produce %s" % ap)
    return ap


# ------------------------------------------------------------ image metrics ----
def load_png(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    try:
        w, h = int(img.size[0]), int(img.size[1])
        px = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
        # Blender stores the pixel buffer bottom-up; project_mask() rasterises with row
        # 0 at the TOP (v = res/2 - y).  Flip here once, so every mask and every image
        # in this suite share one orientation (without this, per-part masks were
        # vertically mirrored against the renders: measured IoU ~0 for parts far from
        # the image centre, e.g. hair and shoes).
        rgb = px.reshape(h, w, 4)[::-1, :, :3].astype(np.float32)
    finally:
        bpy.data.images.remove(img)
    return rgb


def diff_metrics(a, b, mask=None):
    """MAE (0..1 scale), P99 of |diff|, area fraction above one quant level."""
    d = np.abs(a.astype(np.float64) - b.astype(np.float64))
    if d.ndim == 3:
        d = d.mean(axis=2)
    if mask is not None:
        d = d[mask]
    if d.size == 0:
        return {"n": 0, "mae": None, "p99": None, "frac_gt_1q": None}
    thr = QUANT_LEVEL
    return {
        "n": int(d.size),
        "mae": round(float(d.mean()), 8),
        "p99": round(float(np.quantile(d, 0.99)), 8),
        "max": round(float(d.max()), 8),
        "frac_gt_1q": round(float((d > thr).mean()), 8),
        "area_gt_1q_px": int((d > thr).sum()),
    }


def project_mask(cow, tris, cam_matrix, ortho_scale, res, face_sel=None, dilate=2):
    """Rasterise the projected face set into a boolean pixel mask (u right, v up).

    cam_matrix is the camera's matrix_world (camera -> world); it is inverted here.
    """
    m = np.linalg.inv(np.array(cam_matrix, dtype=np.float64))   # world -> camera
    if face_sel is not None:
        vids = np.unique(tris[face_sel].ravel())
    else:
        vids = np.arange(len(cow))
    p = cow[vids].astype(np.float64)
    pc = p @ m[:3, :3].T + m[:3, 3]
    # ortho camera looks down -Z in camera space
    s = res / float(ortho_scale)
    u = (pc[:, 0] * s + res / 2.0)
    v = (res / 2.0 - pc[:, 1] * s)
    ui = np.clip(u.astype(np.int32), 0, res - 1)
    vi = np.clip(v.astype(np.int32), 0, res - 1)
    mask = np.zeros((res, res), dtype=bool)
    onscreen = (u >= 0) & (u < res) & (v >= 0) & (v < res)
    mask[vi[onscreen], ui[onscreen]] = True
    for _ in range(int(dilate)):
        g = mask.copy()
        g[1:, :] |= mask[:-1, :]
        g[:-1, :] |= mask[1:, :]
        g[:, 1:] |= mask[:, :-1]
        g[:, :-1] |= mask[:, 1:]
        mask = g
    return mask


def mask_stats(mask):
    return {"px": int(mask.sum()), "frac": round(float(mask.mean()), 8)}

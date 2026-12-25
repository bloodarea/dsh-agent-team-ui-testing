"""Self-test for the two r7_02_lib topology fixes (R7-02-LIBFIX).

Covered defects
---------------
Bug 1  r7_02_lib.face_adjacency(tris, nv) hashed the DIRECTED edge (a, b) without
       sorting its ends.  Two consistently wound neighbouring faces traverse their
       shared edge in opposite directions ((u,v) vs (v,u)), so the keys never matched
       and the returned CSR was almost empty.  Fix: sort the endpoints before hashing.
Bug 2  r7_02_lib.bfs_reach(...) wrote `allowed_mask & ~visited[nb]` although
       `allowed_mask` has one entry per face while `nb` is the neighbour-id list, so a
       per-face mask raised `ValueError: operands could not be broadcast together`
       (F,) (k,).  Fix: `allowed_mask[nb]`.
Bug 3  (found while writing this self-test, same function) `bfs_reach` gathered the CSR
       rows with `indices[st[rep] + off]` where `rep = np.repeat(f, cnt)` repeats the
       frontier FACE IDS, while `st` holds one entry per frontier face.  `st[rep]` is
       therefore only in range while the frontier happens to be 0..k-1; the second hop
       of any real graph raises IndexError.  Fix: `rep` repeats the POSITIONS
       (`np.arange(f.size)`), as r7_02_verify.skin_bfs_path already did.
       This function has no caller in the R7-02 pipeline, so fixing it cannot move any
       R7-02 number - it is repaired because the acceptance case "bfs_reach must not
       raise under a per-face mask and must be correct" is otherwise unreachable.

Usage
-----
  python -B r7_02_lib_selftest.py
      synthetic cases only (no bpy needed: a stub is installed before importing the lib).

  blender -b --factory-startup --python-exit-code 1 --python r7_02_lib_selftest.py -- \
      --blend <merged_or_parts.blend> [--object SKIN] [--out <report.json>]
      synthetic cases + the before/after adjacency + component comparison on a REAL
      mesh, which is the whole point: the lib numbers have to come from an asset.

Exit code is 0 only when every assertion holds.
"""
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# `r7_02_lib` starts with `import bpy`, and this file has to be runnable by plain
# python too.  A stub module keeps the import side-effect free: the lib only calls
# bpy inside functions this self-test does not use.
try:                                       # pragma: no cover - depends on the runner
    import bpy                              # noqa: F401  (real Blender)
    HAVE_BPY = True
except Exception:                           # pragma: no cover
    import types
    sys.modules.setdefault("bpy", types.ModuleType("bpy"))
    HAVE_BPY = False

import numpy as np                          # noqa: E402

import r7_02_lib as L                       # noqa: E402


# --------------------------------------------------------------------------- io ---
def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    d = {}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            k = a[i][2:].replace("-", "_")
            d[k] = a[i + 1] if i + 1 < len(a) and not a[i + 1].startswith("--") else "1"
            i += 2
        else:
            i += 1
    return d


# ------------------------------------------------------- the pre-fix reference ---
def face_adjacency_prefix(tris, nv):
    """BUGGY reference: the exact body r7_02_lib had before the fix.

    Kept here (not in the lib) so the self-test can print `before` and `after` numbers
    from one process on one mesh.
    """
    nf = len(tris)
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]], axis=0)
    key = e[:, 0].astype(np.int64) * nv + e[:, 1].astype(np.int64)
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


def bfs_reach_prefix(indptr, indices, seed_mask, allowed_mask, max_iter=20000):
    """BUGGY reference for bfs_reach: `allowed_mask & ~visited[nb]` (broadcast error)."""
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
        st = indptr[f]
        cnt = indptr[f + 1] - st
        tot = int(cnt.sum())
        if tot == 0:
            break
        rep = np.repeat(f, cnt)
        off = np.arange(tot, dtype=np.int64) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        nb = indices[st[rep] + off]
        nb = nb[(nb >= 0) & (nb < n)]
        nb = nb[allowed_mask & ~visited[nb]]          # <- the defect, verbatim
        next_frontier = np.zeros(n, dtype=bool)
        next_frontier[nb] = True
        frontier = next_frontier & ~visited
        visited |= frontier
    return visited, it


def bfs_reach_mask_only(indptr, indices, seed_mask, allowed_mask, max_iter=20000):
    """THIRD defect reference: mask indexing fixed, `st[rep]` still indexed by face id.

    `rep` repeats the frontier FACE IDS, so `st[rep]` is only in range while the
    frontier is exactly 0..k-1.  One hop that skips an id raises IndexError.
    """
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
        st = indptr[f]
        cnt = indptr[f + 1] - st
        tot = int(cnt.sum())
        if tot == 0:
            break
        rep = np.repeat(f, cnt)                       # <- face ids, not positions
        off = np.arange(tot, dtype=np.int64) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        nb = indices[st[rep] + off]                   # <- IndexError once f skips an id
        nb = nb[(nb >= 0) & (nb < n)]
        nb = nb[allowed_mask[nb] & ~visited[nb]]
        next_frontier = np.zeros(n, dtype=bool)
        next_frontier[nb] = True
        frontier = next_frontier & ~visited
        visited |= frontier
    return visited, it


# ------------------------------------------------------------------- helpers ---
def neighbours(indptr, indices, f):
    return sorted(int(v) for v in indices[indptr[f]:indptr[f + 1]])


def degree_stats(indptr):
    return np.diff(indptr)


def adjacency_pairs(indptr, indices):
    """Undirected face pairs implied by the CSR, each pair exactly once.

    face_adjacency emits both directions, so keeping only the records with row < col
    yields every pair once without a sort/unique (which matters at 8 M faces).
    """
    nf = len(indptr) - 1
    rows = np.repeat(np.arange(nf, dtype=np.int64), np.diff(indptr))
    cols = np.asarray(indices, dtype=np.int64)
    if len(rows) == 0:
        return np.zeros((0, 2), dtype=np.int64)
    sel = rows < cols
    # sanity: the CSR must be symmetric, otherwise the row<col trick would drop pairs
    span = np.int64(nf + 1)
    if not np.array_equal(np.sort(rows * span + cols), np.sort(cols * span + rows)):
        lo = np.minimum(rows, cols)
        hi = np.maximum(rows, cols)
        return np.unique(np.stack([lo, hi], axis=1), axis=0)
    return np.stack([rows[sel], cols[sel]], axis=1)


def edges_census(tris, nv):
    """Independent per-edge face counts straight from the triangle list."""
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]], axis=0)
    lo = np.minimum(e[:, 0], e[:, 1]).astype(np.int64)
    hi = np.maximum(e[:, 0], e[:, 1]).astype(np.int64)
    _u, cnt = np.unique(lo * int(nv) + hi, return_counts=True)
    return cnt


def components(nf, pairs):
    """Exact connected components of the face graph (union-find, path halving)."""
    parent = np.arange(nf, dtype=np.int64)
    p = parent
    for u, v in pairs.tolist():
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
    return inv.astype(np.int64), counts


SIZE_BINS = [
    ("10000+", 10000, None),
    ("1000-9999", 1000, 9999),
    ("100-999", 100, 999),
    ("10-99", 10, 99),
    ("5-9", 5, 9),
    ("1-4", 1, 4),
]


def size_bin_table(counts):
    out = []
    for label, lo, hi in SIZE_BINS:
        if hi is None:
            sel = counts >= lo
        else:
            sel = (counts >= lo) & (counts <= hi)
        out.append({"range": label, "components": int(sel.sum()),
                    "faces": int(counts[sel].sum())})
    return out


# -------------------------------------------------------------------- checks ---
CHECKS = []


def check(cid, what, ok, detail):
    CHECKS.append({"id": cid, "what": what, "pass": bool(ok), "detail": detail})
    print("[selftest] %-34s %s  %s" % (cid, "PASS" if ok else "FAIL", what))
    sys.stdout.flush()
    return ok


# ---- 1. two triangles, one shared edge, CONSISTENT winding -------------------
def case_consistent():
    tris = np.array([[0, 1, 2], [1, 0, 3]], dtype=np.int32)
    nv = 4
    ip, ix = L.face_adjacency(tris, nv)
    pairs = adjacency_pairs(ip, ix)
    d = {"tris": tris.tolist(), "pairs": int(len(pairs)),
         "records": int(len(ix)), "adjacency": [neighbours(ip, ix, f) for f in range(2)]}
    ok = (len(pairs) == 1 and len(ix) == 2
          and neighbours(ip, ix, 0) == [1] and neighbours(ip, ix, 1) == [0])
    check("consistent_winding_1pair",
          "two tris sharing one edge, SAME winding -> 1 pair / 2 directed records", ok, d)


# ---- 2. two triangles, one shared edge, INCONSISTENT winding -----------------
def case_inconsistent():
    # face0 walks the shared edge (0,1); face1 also walks it (0,1) -> wrong winding
    tris = np.array([[0, 1, 2], [0, 1, 3]], dtype=np.int32)
    nv = 4
    ip, ix = L.face_adjacency(tris, nv)
    pairs = adjacency_pairs(ip, ix)
    ip0, ix0 = face_adjacency_prefix(tris, nv)
    d = {"tris": tris.tolist(), "pairs": int(len(pairs)), "records": int(len(ix)),
         "prefix_pairs": int(len(adjacency_pairs(ip0, ix0))),
         "adjacency": [neighbours(ip, ix, f) for f in range(2)]}
    ok = (len(pairs) == 1 and len(ix) == 2
          and neighbours(ip, ix, 0) == [1] and neighbours(ip, ix, 1) == [0])
    check("inconsistent_winding_1pair",
          "two tris sharing one edge, OPPOSITE winding -> still 1 pair / 2 records", ok, d)


# ---- 3. non-manifold: four faces around one edge -----------------------------
def case_four_around_edge():
    # edge (0,1) carries faces 0,1,2,3; every face is an independent fan spoke
    tris = np.array([[0, 1, 4], [0, 1, 5], [0, 1, 6], [0, 1, 7]], dtype=np.int32)
    nv = 8
    ip, ix = L.face_adjacency(tris, nv)
    pairs = adjacency_pairs(ip, ix)
    deg = degree_stats(ip)
    d = {"tris": tris.tolist(), "pairs": int(len(pairs)), "records": int(len(ix)),
         "degrees": deg.tolist(),
         "adjacency": [neighbours(ip, ix, f) for f in range(4)],
         "expected": "the CSR chains s faces on one edge into s-1 consecutive pairs "
                     "(ordered by face id), so 4 faces -> 3 pairs / 6 records; it is a "
                     "chain, NOT the 6-pair complete graph"}
    ok = (len(pairs) == 3 and len(ix) == 6
          and deg.tolist() == [1, 2, 2, 1]
          and neighbours(ip, ix, 0) == [1] and neighbours(ip, ix, 1) == [0, 2]
          and neighbours(ip, ix, 2) == [1, 3] and neighbours(ip, ix, 3) == [2])
    check("nonmanifold_4_around_edge", "4 faces on one edge -> 3 chained pairs / 6 records",
          ok, d)


# ---- 4. closed tetrahedron: every face touches its 3 neighbours --------------
def case_tetrahedron():
    tris = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]], dtype=np.int32)
    nv = 4
    ip, ix = L.face_adjacency(tris, nv)
    pairs = adjacency_pairs(ip, ix)
    deg = degree_stats(ip)
    comp, counts = components(4, pairs)
    d = {"tris": tris.tolist(), "pairs": int(len(pairs)), "records": int(len(ix)),
         "degrees": deg.tolist(), "components": int(len(counts)),
         "component_sizes": sorted(int(x) for x in counts),
         "adjacency": [neighbours(ip, ix, f) for f in range(4)]}
    ok = (len(pairs) == 6 and len(ix) == 12 and deg.tolist() == [3, 3, 3, 3]
          and len(counts) == 1 and int(counts[0]) == 4)
    check("closed_tetrahedron_degree3",
          "closed tetrahedron -> 6 pairs, every face has exactly 3 neighbours", ok, d)


# ---- 5. disjoint islands are NOT linked (the fixed code must not over-link) --
def case_two_islands():
    tris = np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int32)
    ip, ix = L.face_adjacency(tris, 6)
    pairs = adjacency_pairs(ip, ix)
    comp, counts = components(2, pairs)
    d = {"pairs": int(len(pairs)), "components": int(len(counts)),
         "degrees": degree_stats(ip).tolist()}
    ok = len(pairs) == 0 and len(counts) == 2
    check("disjoint_islands_stay_apart",
          "two triangles with no shared edge -> 0 pairs, 2 components", ok, d)


# ---- 6. bfs_reach under a PER-FACE mask (the broadcast crash) ----------------
def case_bfs_per_face_mask():
    tris = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]], dtype=np.int32)
    ip, ix = L.face_adjacency(tris, 4)
    nf = 4

    def run(seed, allowed, max_iter=20000):
        return L.bfs_reach(ip, ix, np.array(seed, bool), np.array(allowed, bool), max_iter)

    out = {}
    # (a) fully allowed -> whole tetrahedron, whatever the seed
    v, it = run([True, False, False, False], [True] * nf)
    out["all_allowed"] = {"visited": np.where(v)[0].tolist(), "iters": it}
    ok_a = v.tolist() == [True] * nf

    # (b) face 3 forbidden: seeds {0} must reach {0,1,2} and stop (3 is the only
    #     route between the others, so 1 and 2 are reachable directly from 0)
    v, it = run([True, False, False, False], [True, True, True, False])
    out["face3_forbidden"] = {"visited": np.where(v)[0].tolist(), "iters": it}
    ok_b = v.tolist() == [True, True, True, False]

    # (c) only face 1 allowed besides the seed: the seed stays alone
    v, it = run([True, False, False, False], [True, True, False, False])
    out["gate"] = {"visited": np.where(v)[0].tolist(), "iters": it}
    ok_c = v.tolist() == [True, True, False, False]

    # (d) seed OUTSIDE the allowed set -> nothing is visited
    v, it = run([True, False, False, False], [False, True, True, True])
    out["seed_masked_out"] = {"visited": np.where(v)[0].tolist(), "iters": it}
    ok_d = v.tolist() == [False] * nf

    # (e) max_iter is respected (allowed but capped at 0 iterations)
    v, it = run([True, False, False, False], [True] * nf, max_iter=0)
    out["max_iter_0"] = {"visited_count": int(v.sum()), "iters": it}
    ok_e = it == 0

    # (f) the pre-fix body must actually raise on a per-face mask -> proves the case
    #     is a real regression test rather than a tautology
    raised = None
    try:
        bfs_reach_prefix(ip, ix, np.array([True, False, False, False]),
                         np.array([True, True, True, False]))
    except Exception as ex:                                  # noqa: BLE001
        raised = "%s: %s" % (type(ex).__name__, ex)
    out["prefix_raises"] = raised
    ok_f = raised is not None and "ValueError" in raised

    # (g) a THIRD defect lives in the same function: `st[rep]` is indexed with frontier
    #     FACE IDS although it holds one row per frontier face.  It survives the mask fix
    #     and only fires on the second hop.  Recorded here so the fix is auditable.
    raised3 = None
    try:
        bfs_reach_mask_only(ip, ix, np.array([True, False, False, False]),
                            np.array([True] * nf))
    except Exception as ex:                                  # noqa: BLE001
        raised3 = "%s: %s" % (type(ex).__name__, ex)
    out["mask_only_reference_raises"] = raised3
    ok_g = raised3 is not None and "IndexError" in raised3
    check("bfs_per_face_mask", "bfs_reach obeys a per-face allowed mask without raising",
          ok_a and ok_b and ok_c and ok_d and ok_e and ok_f and ok_g, out)


# ---- 7. the fixed face_adjacency is a superset of the buggy one --------------
def case_prefix_is_subset(tris, nv, tag):
    """Every pair the buggy hash found must also be found by the fixed one."""
    ip, ix = L.face_adjacency(tris, nv)
    ip0, ix0 = face_adjacency_prefix(tris, nv)
    fixed = adjacency_pairs(ip, ix)
    buggy = adjacency_pairs(ip0, ix0)
    fixed_set = set(map(tuple, fixed.tolist()))
    missing = [p for p in map(tuple, buggy.tolist()) if p not in fixed_set]
    d = {"tag": tag, "faces": int(len(tris)),
         "prefix_pairs": int(len(buggy)), "fixed_pairs": int(len(fixed)),
         "prefix_pairs_missing_from_fixed": len(missing), "examples": missing[:5]}
    ok = len(missing) == 0 and len(fixed) >= len(buggy)
    check("prefix_is_subset_%s" % tag,
          "fixed adjacency links every pair the buggy hash found (%s)" % tag, ok, d)
    return fixed, buggy


# ------------------------------------------------------- real-mesh comparison ---
def real_mesh_report(tris, nv, tag):
    """Before/after adjacency + component counts on one real mesh."""
    out = {"tag": tag, "faces": int(len(tris)), "verts": int(nv)}
    ip0, ix0 = face_adjacency_prefix(tris, nv)
    ip, ix = L.face_adjacency(tris, nv)
    buggy = adjacency_pairs(ip0, ix0)
    fixed = adjacency_pairs(ip, ix)

    # independent edge census: how many undirected edges does the mesh really have?
    cnt = edges_census(tris, nv)
    shared = int((cnt >= 2).sum())
    # a manifold edge with s faces contributes s-1 chained pairs to the CSR
    expected_pairs = int((cnt[cnt >= 2] - 1).sum())

    out["real_undirected_edges"] = int(len(cnt))
    out["open_edges_single_face"] = int((cnt == 1).sum())
    out["nonmanifold_edges_gt2_faces"] = int((cnt > 2).sum())
    out["max_faces_per_edge"] = int(cnt.max())
    out["real_shared_edges"] = shared
    out["real_shared_slot_excess"] = int((cnt[cnt >= 2] - 2).sum())
    out["expected_pairs_from_edge_census"] = expected_pairs
    out["prefix_adjacency_records"] = int(len(ix0))
    out["fixed_adjacency_records"] = int(len(ix))
    out["prefix_pairs"] = int(len(buggy))
    out["fixed_pairs"] = int(len(fixed))
    out["adjacency_records_ratio"] = (round(len(ix) / max(len(ix0), 1), 2)
                                      if len(ix0) else None)
    if len(fixed) == expected_pairs and len(buggy) != expected_pairs:
        out["edge_census_agreement"] = ("EXACT: the fixed CSR links %d pairs, equal to the "
                                        "independent edge census" % expected_pairs)
        ok = True
    else:
        out["edge_census_agreement"] = "MISMATCH"
        ok = False
    print("[selftest] REAL %s  faces=%d  buggy_records=%d  fixed_records=%d  "
          "census_shared_edges=%d expected_pairs=%d"
          % (tag, len(tris), len(ix0), len(ix), shared, expected_pairs))
    sys.stdout.flush()
    check("real_mesh_edge_census_%s" % tag,
          "fixed adjacency on the real mesh equals the independent shared-edge census",
          ok, dict(out))

    # components: the number that matters for the SKIN fragment question
    for name, pairs in (("prefix", buggy), ("fixed", fixed)):
        comp, counts = components(len(tris), pairs)
        sizes = np.sort(counts)[::-1]
        out["components_" + name] = int(len(counts))
        out["component_bins_" + name] = size_bin_table(counts)
        out["largest_components_" + name] = [int(x) for x in sizes[:10]]
    check("real_mesh_components_%s" % tag,
          "fixed adjacency merges the mesh into far fewer components than the buggy one",
          out["components_fixed"] < out["components_prefix"],
          {"prefix": out["components_prefix"], "fixed": out["components_fixed"]})
    return out


def load_mesh_from_blend(blend, object_name=None):
    import bpy
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    obs = [ob for ob in bpy.context.scene.objects if ob.type == "MESH"]
    if object_name:
        obs = [ob for ob in obs if ob.name == object_name]
    if not obs:
        raise SystemExit("no mesh object %r in %s" % (object_name, blend))
    tris, names, nv_total = [], [], 0
    for ob in obs:
        me = ob.data
        nl, nf, nv = len(me.loops), len(me.polygons), len(me.vertices)
        lt = np.empty(nf, dtype=np.int32)
        me.polygons.foreach_get("loop_total", lt)
        if not bool(np.all(lt == 3)):
            raise SystemExit("object %r is not triangular" % ob.name)
        lv = np.empty(nl, dtype=np.int32)
        me.loops.foreach_get("vertex_index", lv)
        tris.append(lv.reshape(-1, 3).astype(np.int32) + np.int32(nv_total))
        names.append({"object": ob.name, "faces": int(nf), "verts": int(nv)})
        nv_total += nv
    return np.concatenate(tris, axis=0), nv_total, names


# ---------------------------------------------------------------------- main ---
def main():
    A = args()
    print("[selftest] lib=%s  numpy=%s  bpy=%s"
          % (os.path.abspath(L.__file__), np.__version__, HAVE_BPY))
    sys.stdout.flush()
    report = {"schema": "r7_02_lib_selftest.v1",
              "lib": os.path.abspath(L.__file__),
              "lib_sha256": L.fsha(os.path.abspath(L.__file__)),
              "numpy": np.__version__, "have_bpy": HAVE_BPY,
              "fixes": {
                  "face_adjacency": "edge key now hashes sorted endpoints "
                                    "(lo*nv+hi) instead of the directed pair (a*nv+b)",
                  "bfs_reach": "allowed_mask indexed by the neighbour ids "
                               "(allowed_mask[nb]) instead of broadcast against them",
              },
              "cases": {}, "real_mesh": []}

    case_consistent()
    case_inconsistent()
    case_four_around_edge()
    case_tetrahedron()
    case_two_islands()
    case_bfs_per_face_mask()

    # a small regular strip: a 6-triangle row sharing 5 interior edges, plus the
    # buggy-vs-fixed superset relation on a non-trivial mesh
    strip = []
    for i in range(6):
        a, b = 2 * i, 2 * i + 1
        strip.append([a, b, b + 1])
        strip.append([a, b + 1, b + 2])
    strip = np.array(strip, dtype=np.int32)
    case_prefix_is_subset(strip, int(strip.max()) + 1, "strip12")
    rng = np.random.default_rng(20261218)
    nv_rand = 400
    grid = np.stack([rng.integers(0, nv_rand, 900),
                     rng.integers(0, nv_rand, 900),
                     rng.integers(0, nv_rand, 900)], axis=1).astype(np.int32)
    # drop degenerate faces so the census stays clean
    good = ((grid[:, 0] != grid[:, 1]) & (grid[:, 1] != grid[:, 2])
            & (grid[:, 0] != grid[:, 2]))
    grid = grid[good]
    case_prefix_is_subset(grid, nv_rand, "random900")

    if A.get("blend") and HAVE_BPY:
        obj = A.get("object") or None
        tris, nv, names = load_mesh_from_blend(A["blend"], obj)
        print("[selftest] real mesh: %s  objects=%s  faces=%d  verts=%d"
              % (A["blend"], [n["object"] for n in names], len(tris), nv))
        sys.stdout.flush()
        report["real_mesh"].append(real_mesh_report(tris, nv, obj or "all"))
        report["real_mesh"][-1]["source"] = {
            "blend": A["blend"], "blend_sha256": L.fsha(A["blend"]),
            "objects": names}
    else:
        print("[selftest] SKIP real-mesh comparison (pass --blend under Blender)")

    report["cases"] = CHECKS
    failed = [c["id"] for c in CHECKS if not c["pass"]]
    report["n_checks"] = len(CHECKS)
    report["n_failed"] = len(failed)
    report["failed"] = failed
    report["pass"] = not failed
    if A.get("out"):
        os.makedirs(os.path.dirname(os.path.abspath(A["out"])), exist_ok=True)
        with open(A["out"], "w", encoding="utf-8") as f:
            json.dump(report, f, indent=1, default=float)
        print("[selftest] wrote %s" % A["out"])
    print("[selftest] RESULT %s  checks=%d failed=%d"
          % ("PASS" if not failed else "FAIL", len(CHECKS), len(failed)))
    if failed:
        print("[selftest] failed ids: %s" % failed)
    sys.stdout.flush()
    return 0 if not failed else 1


if __name__ == "__main__":
    try:
        rc = main()
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
        if HAVE_BPY:
            os._exit(2)
        raise
    if HAVE_BPY:
        sys.stdout.flush()
        os._exit(rc)
    sys.exit(rc)

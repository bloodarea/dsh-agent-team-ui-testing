"""R7-03 shared measurement library for the six campus scenes.

Imported inside Blender by ``r7_03_probe.py``; the pure-python half
(``scale_checks`` / ``panel_table``) is also used by ``r7_03_verify.py``.

The R6-08 AABB screening is deliberately *not* reused as a verdict. Three
measurements replace it, per the R7-PLAN review:

``contact_graph``
    Real surface distances between meshes (BVH nearest distance on sampled
    vertices, prefiltered by AABB distance) build a contact graph. An object is
    "floating" only when it has **no contact chain to the scene structure** --
    thin legs, interpenetrating joints and wall mounts all count as support.
    A downward footprint ray cast additionally reports the true gap under each
    object (``gapBelow_m``), so a slab that extends below z=0 is reported as
    foundation depth rather than as a defect.

``passage_report``
    Continuous passable path: 2D occupancy grid at pedestrian height, clearance
    field, and the largest clearance at which the two ends of the walkable floor
    remain 4-connected, plus the actual path. Replaces the 11-station AABB gap.

``scale_checks``
    Per-panel aggregate size against the R4-04 record using the *same*
    aggregation rule R4 used (all prefix-matched objects), plus per-object
    dimensions and per-repeated-name consistency. Comparing a single instance
    against an aggregate reference is what inflated the R6-08 classroom caveat;
    it is not done here.
"""
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]

SCENES = {
    "dorm-interior": "tests/acceptance/runs/v9-dorm-interior-I01/candidate.blend",
    "dorm-building": "tests/acceptance/runs/v9-dorm-building-I01/candidate.blend",
    "classroom": "tests/acceptance/runs/v9-classroom-I02/candidate.blend",
    "canteen": "tests/acceptance/runs/v9-canteen-I01/candidate.blend",
    "sports-field": "tests/acceptance/runs/v9-sports-field-I01/candidate.blend",
    "teaching-building": "tests/acceptance/runs/v9-teaching-building-I01/candidate.blend",
}
PANEL_PATH = ROOT / "tests/acceptance/evidence/v9/panels/panel-inventory.json"
R4_PATH = ROOT / "tests/acceptance/runs/v9-r4-modules-all-v1/module_batch_all.json"
MAP_PATH = ROOT / "tests/acceptance/v9/modeling/panel_module_map.json"

# Pre-registered before any fixed blend exists. Never tuned after seeing results.
TOL = {
    "contact_m": 0.02,            # surface distance at or below this = in contact
    "contact_range_m": 0.30,      # search radius for nearest-surface distance
    "assembly_range_m": 0.05,     # parts of one assembly: real contact within this
    "sunk_below_floor_m": 0.02,   # placed item bottom this far under the floor = sunk
    "sink_report_m": 0.10,        # underside this far under the walkable floor = sunk
    "scale_rel_error": 0.10,      # checklist R7-03 hard limit
    "instance_consistency_m": 0.01,
    "walk_band_m": (0.05, 1.80),  # pedestrian body band above the floor surface
    "grid_step_m": 0.10,
    "clearance_target_m": 0.80,   # same conservative target R6-08 used
    "float_report_min_m": 0.02,
    "attach_overlap_min": 0.20,   # rigid-join test: projected overlap / smaller footprint
    "support_patch_min": 0.10,    # downward support must cover this share of the footprint
    "attach_host_volume_ratio": 8.0,  # a part may hang off a host at most this much smaller
}
STRUCTURE_TOKENS = ("slab", "floor", "wall", "ceiling", "roof", "ground", "soil", "pavement")
# A cutaway candidate deliberately omits a plane (the classroom has no ceiling), so
# fixtures that would hang from it have nothing to attach to by design.  They are
# reported as NOT ASSESSABLE, never as a defect.
CUTAWAY_HOST_TOKENS = ("ceiling.", "ceilingprojector")
INSTANCE_RE = re.compile(r"^(.*?)\.(\d+)$")


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def panel_entries():
    return load_json(PANEL_PATH)["entries"]


def panel_map():
    return {row["panelId"]: row.get("prefixes", []) for row in load_json(MAP_PATH)["entries"]}


def r4_modules():
    return {row["panelId"]: row for row in load_json(R4_PATH)["modules"]}


def scene_panel_rows(scene_name):
    """Panel entries for one scene joined with the R4-04 single-module size record."""
    r4 = r4_modules()
    pmap = panel_map()
    rows = []
    for entry in panel_entries():
        if entry["scene"] != scene_name:
            continue
        rows.append({
            "panelId": entry["id"],
            "label": entry["manifestLabel"],
            "referenceStatus": entry.get("sceneInstance", "unknown"),
            "prefixes": pmap.get(entry["id"], []),
            "r4Size_m": r4.get(entry["id"], {}).get("sizeBefore"),
            "r4Ok": r4.get(entry["id"], {}).get("ok"),
            "referenceEvidence": entry.get("evidence", {}),
            "visibleFeatures": entry.get("panelVisibleFeatures", ""),
        })
    return rows


def is_structure(name):
    """Scene shell only: an object of the ``Scene.``/``Room.`` family whose name
    carries a structure word.

    Matching the structure token anywhere in the name is wrong: ``Ceiling.Projector``
    and ``Ceiling.Fluorescent.0`` are fixtures, not the ceiling, and a cutaway
    deliberately has no ceiling plane, so treating them as structure would both
    hide a real gap and invent a grounding path that does not exist.
    """
    low = name.lower()
    if not (low.startswith("scene.") or low.startswith("room.")):
        return False
    return any(t in low for t in STRUCTURE_TOKENS)


def is_cutaway_host(name):
    """A fixture whose host plane the cutaway deliberately omits (ceiling)."""
    low = name.lower()
    return low.startswith("ceiling.")


def normalise_instance(name):
    """``Chair.3.2.Seat`` -> ``Chair.Seat``; ``CanteenLeg.0.001`` -> ``CanteenLeg``."""
    parts = name.split(".")
    kept = [p for p in parts if not p.lstrip("+-").isdigit()]
    return ".".join(kept)


# --------------------------------------------------------------------------- #
# Blender-side measurement
# --------------------------------------------------------------------------- #
def mesh_snapshot(obj):
    """World-space vertices + triangles + BVH + AABB for one evaluated object."""
    import bpy
    import bmesh
    from mathutils.bvhtree import BVHTree

    dg = bpy.context.evaluated_depsgraph_get()
    eobj = obj.evaluated_get(dg)
    me = eobj.to_mesh()
    try:
        me.transform(obj.matrix_world)
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        verts = [v.co.copy() for v in bm.verts]
        tris = [tuple(v.index for v in f.verts) for f in bm.faces]
        bm.free()
    finally:
        eobj.to_mesh_clear()
    bvh = BVHTree.FromPolygons(verts, tris, all_triangles=True, epsilon=0.0)
    xs = [v.x for v in verts]
    ys = [v.y for v in verts]
    zs = [v.z for v in verts]
    return {"bvh": bvh, "verts": verts, "count": len(verts),
            "aabb": ([min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)])}


def aabb_distance(a, b):
    d = [max(0.0, max(a[0][i] - b[1][i], b[0][i] - a[1][i])) for i in range(3)]
    return math.sqrt(sum(v * v for v in d))


def _sample(items, limit):
    if len(items) <= limit:
        return list(items)
    stride = len(items) / float(limit)
    return [items[int(i * stride)] for i in range(limit)]


def scene_objects(scene):
    return [o for o in scene.objects if o.type == "MESH"]


def floor_surface(scene, objs):
    """Top surface of the walkable floor (falls back to the slab stack)."""
    from mathutils import Vector

    def top_of(obj):
        return max((obj.matrix_world @ Vector(c)).z for c in obj.bound_box)

    for token in ("floor", "pavement", "ground", "slab", "soil"):
        cands = [o for o in objs if token in o.name.lower()]
        if cands:
            best = max(cands, key=top_of)
            return float(top_of(best)), best.name
    return 0.0, None


def _mesh_distance(sa, sb, samples=48, range_m=0.30):
    """Real minimum surface distance between two meshes (0 when interpenetrating)."""
    lo_a, hi_a = sa["aabb"]
    lo_b, hi_b = sb["aabb"]
    pad = range_m
    cand = [v for v in _sample(sa["verts"], 400)
            if lo_b[0] - pad <= v.x <= hi_b[0] + pad
            and lo_b[1] - pad <= v.y <= hi_b[1] + pad
            and lo_b[2] - pad <= v.z <= hi_b[2] + pad]
    best = None
    for v in _sample(cand, samples):
        hit = sb["bvh"].find_nearest(v, range_m + 0.01)
        if hit[0] is not None and (best is None or hit[3] < best):
            best = hit[3]
            if best <= 1e-6:
                return 0.0
    cand_b = [v for v in _sample(sb["verts"], 400)
              if lo_a[0] - pad <= v.x <= hi_a[0] + pad
              and lo_a[1] - pad <= v.y <= hi_a[1] + pad
              and lo_a[2] - pad <= v.z <= hi_a[2] + pad]
    for v in _sample(cand_b, samples):
        hit = sa["bvh"].find_nearest(v, range_m + 0.01)
        if hit[0] is not None and (best is None or hit[3] < best):
            best = hit[3]
            if best <= 1e-6:
                return 0.0
    return best


def _mesh_contact(sa, sb, range_m=None):
    """Real contact test between two meshes.

    Returns ``(kind, distance)`` where kind is ``"overlap"`` (surfaces actually
    interpenetrate -- the normal way a leg is anchored in a floor or a shelf sits
    on a rail), ``"touch"`` (minimum surface distance <= contact tolerance),
    ``"near"`` (distance <= ``range_m``: still rigidly part of one assembly, but
    not touching), or ``None`` when the two meshes are further apart.  The
    ``"near"`` band is what keeps normal furniture joins together: a chair back
    sits 1.9 cm above its seat, which is a modelling tolerance, not a defect.
    """
    range_m = range_m if range_m is not None else TOL["contact_range_m"]
    try:
        if sa["bvh"].overlap(sb["bvh"]):
            return "overlap", 0.0
    except Exception:  # pragma: no cover - BVH overlap is available in 5.3
        pass
    d = _mesh_distance(sa, sb, range_m=range_m)
    if d is None:
        return None, None
    if d <= TOL["contact_m"]:
        return "touch", d
    if d <= range_m:
        return "near", d
    return None, d


def gap_below(scene, snaps, name, others, floor_z, samples=10):
    """True air gap under one object, from a dense footprint sample.

    A support must **extend clearly below** the object's own underside: a
    candidate whose AABB bottom is not below ``lo[2] - contact_m`` is skipped, so
    a sibling at the same height (three parallel bars at z 0.925-0.995) is never
    mistaken for a support.

    The ray starts at ``lo[2] + contact_m``, i.e. at the highest point that can
    still count as a support surface.  That window is what makes both real cases
    come out right:

    * a chair leg whose top reaches 11 mm into the seat is the thing holding the
      seat up -- the origin sits above the leg top, so the leg is found;
    * a decal panel embedded in a larger panel (``Lectern.ScreenFace`` inside
      ``Lectern.Screen``) must **not** report the enclosing object's top surface
      as its support, which is what produced a nonsensical ``gapBelow`` of
      -0.265 m when the ray started above the whole bounding box.

    ``gapBelow_m`` is the smallest such gap (0 when resting on a support, may be
    negative when the support penetrates the object, or when the object itself
    reaches below the floor surface).
    ``gapBelowNeighbour`` names the support object (``"floor_surface"`` when the
    walkable floor is the first thing below).
    """
    from mathutils import Vector

    s = snaps[name]
    lo, hi = s["aabb"]
    nx = max(2, min(samples, int(math.ceil((hi[0] - lo[0]) / 0.05)) + 1))
    ny = max(2, min(samples, int(math.ceil((hi[1] - lo[1]) / 0.05)) + 1))
    best = None
    best_hit = None
    covered = 0
    total = 0
    for i in range(nx):
        x = lo[0] + (i + 0.5) * (hi[0] - lo[0]) / nx
        for j in range(ny):
            y = lo[1] + (j + 0.5) * (hi[1] - lo[1]) / ny
            total += 1
            local = None
            local_hit = None
            for other in others:
                obox = snaps[other]["aabb"]
                if not (obox[0][0] - 1e-6 <= x <= obox[1][0] + 1e-6):
                    continue
                if not (obox[0][1] - 1e-6 <= y <= obox[1][1] + 1e-6):
                    continue
                # a real support must extend below this object's underside
                if obox[0][2] > lo[2] - TOL["contact_m"]:
                    continue
                z_from = lo[2] + TOL["contact_m"]
                origin = Vector((x, y, z_from))
                hit = snaps[other]["bvh"].ray_cast(origin, Vector((0, 0, -1)),
                                                   z_from - (lo[2] - 12.0))
                if hit[0] is None:
                    continue
                surface_z = hit[0].z
                dist = lo[2] - surface_z
                if local is None or dist < local:
                    local, local_hit = dist, other
            if local is None:
                local, local_hit = lo[2] - floor_z, "floor_surface"
            if best is None or local < best:
                best, best_hit = local, local_hit
            if local <= TOL["contact_m"]:
                covered += 1
    return {"gapBelow_m": None if best is None else round(best, 4),
            "gapBelowNeighbour": best_hit,
            "footprintSamples": total,
            "supportedSampleFraction": round(covered / float(total), 4) if total else None}


def contact_graph(scene, snaps, objects, floor_z):
    """Real contact graph -> supported assemblies -> genuine floating verdicts.

    The verdict is per **assembly** (a connected component of the contact graph),
    not per single mesh: a chair back is bolted to its seat and a tap sits on its
    basin, so judging meshes one by one would call normal furniture floating.

    Grounding is decided only by support that comes from **outside the assembly**:

    * the assembly contains a scene-structure object (slab/floor/wall/...), or
    * some member has a real surface at or below its own underside within
      ``contact_m`` and that surface belongs to another assembly or the floor.

    Support *between two members of the same assembly* is not grounding -- a
    stack of parts that only holds itself up is still floating.  This is the
    failure mode the R6-08 AABB screen could not see: three parallel bars that
    overlap each other, or a cart plate interpenetrating the balls on top of it,
    are mutually "supported" while the whole assembly hangs in the air.
    """
    names = [o.name for o in objects]
    pairs = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if aabb_distance(snaps[a]["aabb"], snaps[b]["aabb"]) <= TOL["assembly_range_m"]:
                pairs.append((a, b))
    edges = {}
    for a, b in pairs:
        kind, d = _mesh_contact(snaps[a], snaps[b], range_m=TOL["assembly_range_m"])
        if kind is None:
            continue
        edges.setdefault(a, {})[b] = {"kind": kind, "distance_m": round(d, 5)}
        edges.setdefault(b, {})[a] = {"kind": kind, "distance_m": round(d, 5)}
    parent = {n: n for n in names}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    for a, nbrs in edges.items():
        for b in nbrs:
            union(a, b)

    gaps = {}
    for obj in objects:
        gaps[obj.name] = gap_below(scene, snaps, obj.name,
                                   [n for n in names if n != obj.name], floor_z)

    components = {}
    for obj in objects:
        components.setdefault(find(obj.name), []).append(obj.name)
    struct_names = [n for n in names if is_structure(n)]
    struct_roots = {find(n) for n in struct_names}

    def external_support(member):
        """True when the gap under ``member`` is closed by something outside its
        own assembly (or by the walkable floor)."""
        gap = gaps[member]
        if gap["gapBelow_m"] is None or gap["gapBelow_m"] > TOL["contact_m"]:
            return False
        support = gap["gapBelowNeighbour"]
        if support in (None, "floor_surface"):
            return True
        return find(support) != find(member)

    # --- support-chain reachability ------------------------------------- #
    # Grounding is a two-relation reachability problem, because real furniture is
    # held in two different ways and a model that only knows one of them produces
    # false positives:
    #
    # ``rests on``  -- the classic downward support: the footprint ray finds a
    #                  surface at or just below the underside, and that surface
    #                  covers at least ``support_patch_min`` of the footprint.
    #                  The area test is what stops a 34 cm waste bin from
    #                  "grounding" a 7.95 m tier slab it happens to touch at one
    #                  corner.
    # ``joined to`` -- a rigid joint: two parts of one object, in real contact or
    #                  within ``assembly_range_m``, whose projected footprints
    #                  overlap at least ``attach_overlap_min`` of the smaller one.
    #                  A chair back 1.9 cm above its seat, a keyboard 2.2 cm above
    #                  the lectern top and a monitor panel 8 cm above it are all
    #                  this case: modelling tolerance in a bolted assembly, not a
    #                  floating object.
    #
    # Reachability from the scene structure over either relation is what grounds a
    # part.  Merely sharing a connected component with a wall is not enough: the
    # classroom walls, floor and all four tiers are one component, and only the
    # tiers that really stand on the floor may be grounded by it.
    def joint_area_fraction(a, b):
        """Best joint face between two parts, as a fraction of the smaller face.

        The joint plane is not necessarily horizontal, so all three axis-aligned
        planes are tried and the best one wins.  Both boxes are inflated by
        ``contact_m`` first, so a part that touches its host over a face counts as
        fully joined even when the modelled flush face has a millimetre of air
        (a chalk stroke 1.5 mm off the board, a window sash sitting in a wall
        reveal).  This is what makes the test orientation-free: a wall-mounted
        plaque joins over its XZ face, a shelf joins over its XY face.
        """
        pad = TOL["contact_m"]
        la = [v - pad for v in snaps[a]["aabb"][0]]
        ha = [v + pad for v in snaps[a]["aabb"][1]]
        lb = [v - pad for v in snaps[b]["aabb"][0]]
        hb = [v + pad for v in snaps[b]["aabb"][1]]
        best = 0.0
        for i, j in ((0, 1), (0, 2), (1, 2)):
            wi = min(ha[i], hb[i]) - max(la[i], lb[i])
            wj = min(ha[j], hb[j]) - max(la[j], lb[j])
            if wi <= 0 or wj <= 0:
                continue
            inter = wi * wj
            area_a = max(1e-9, (ha[i] - la[i]) * (ha[j] - la[j]))
            area_b = max(1e-9, (hb[i] - lb[i]) * (hb[j] - lb[j]))
            best = max(best, inter / min(area_a, area_b))
        return best

    def support_target(member):
        """Object that really carries ``member`` from below, or ``floor_surface``.

        Requires both proximity of the surface and a real patch of the footprint:
        a one-corner touch does not carry a slab.
        """
        gap = gaps[member]
        if gap["gapBelow_m"] is None or gap["gapBelow_m"] > TOL["contact_m"]:
            return None
        if (gap["supportedSampleFraction"] or 0.0) < TOL["support_patch_min"]:
            return None
        support = gap["gapBelowNeighbour"]
        if support in (None, "floor_surface"):
            return "floor_surface"
        return support

    # Volumetric clashes are measured and reported separately.  They are NOT
    # excluded from the joint test here: a shelf tenoned fully inside its frame
    # and a window sash seated inside its wall reveal are both deep volume
    # overlaps and both perfectly legitimate joins, so excluding every clash
    # would turn those into false "floating" verdicts.  Clash pairs that also
    # mask a floating part (the canteen table tops passing through the condiment
    # counter) are listed in ``clashes`` and are re-checked after the repair,
    # when the misplaced object has been moved off the floating one.
    clash_pairs = set()
    for a, nbrs in edges.items():
        for b in nbrs:
            if a >= b:
                continue
            la, ha = snaps[a]["aabb"]
            lb, hb = snaps[b]["aabb"]
            depth, volume = 1.0, 1.0
            for k in range(3):
                ov = min(ha[k], hb[k]) - max(la[k], lb[k])
                span = min(ha[k] - la[k], hb[k] - lb[k])
                if span <= 1e-9:
                    depth = 0.0
                    break
                depth = min(depth, ov / span)
                volume *= max(1e-9, ov)
            if depth <= 0.30:
                continue
            vol_a = max(1e-9, (ha[0] - la[0]) * (ha[1] - la[1]) * (ha[2] - la[2]))
            vol_b = max(1e-9, (hb[0] - lb[0]) * (hb[1] - lb[1]) * (hb[2] - lb[2]))
            if volume / min(vol_a, vol_b) >= 0.50:
                clash_pairs.add((a, b))

    joined = {n: {} for n in names}
    for a, nbrs in edges.items():
        for b, info in nbrs.items():
            if info["kind"] not in ("overlap", "touch", "near"):
                continue
            frac = joint_area_fraction(a, b)
            if frac < TOL["attach_overlap_min"]:
                continue
            joined[a][b] = {"fraction": round(frac, 4),
                            "distance_m": info["distance_m"], "kind": info["kind"]}

    reach = set(struct_names)
    reach.add("floor_surface")
    reason = {n: "structure" for n in struct_names}
    reason["floor_surface"] = "floor"

    changed = True
    while changed:
        changed = False
        for n in names:
            if n in reach:
                continue
            tgt = support_target(n)
            if tgt is not None and tgt in reach:
                reach.add(n)
                reason[n] = "rests on %s" % tgt
                changed = True
                continue
            for other, info in sorted(joined[n].items()):
                if other in reach:
                    reach.add(n)
                    reason[n] = "joined to %s (%.3f m, overlap %.2f)" % (
                        other, info["distance_m"], info["fraction"])
                    changed = True
                    break

    def grounded_by_chain(member):
        """Walk ``rests on`` edges to structure; the list of steps, or None.

        This is the *physical* support chain and is reported for every object.
        It is deliberately not the same as the reachability above: a bolted part
        (chair back) has no rest-on chain at all, and is grounded through its
        joint instead, which ``jointPath`` reports.
        """
        chain = [member]
        seen = {member}
        cur = member
        for _ in range(64):
            tgt = support_target(cur)
            if tgt is None:
                return None
            chain.append(tgt)
            if tgt == "floor_surface" or is_structure(tgt):
                return chain
            if tgt in seen:
                return None
            seen.add(tgt)
            cur = tgt
        return None

    comp_rows = []
    floating_comps = []
    for root, members in components.items():
        grounded_members = [m for m in members if m in reach]
        min_z = min(snaps[m]["aabb"][0][2] for m in members)
        max_z = max(snaps[m]["aabb"][1][2] for m in members)
        best_gap = min((gaps[m]["gapBelow_m"] for m in members
                        if gaps[m]["gapBelow_m"] is not None), default=None)
        is_struct = bool(struct_roots & {root})
        grounded_by = [{"member": m, "why": reason.get(m)} for m in grounded_members[:6]]
        if is_struct:
            cls = "structure_assembly"
        elif grounded_members:
            cls = "grounded_assembly"
        else:
            cls = "floating_assembly"
        row = {
            "assemblyId": "asm%02d" % len(comp_rows),
            "memberCount": len(members),
            "members": sorted(members),
            "minZ_m": round(min_z, 4),
            "maxZ_m": round(max_z, 4),
            "groundedMemberCount": len(grounded_members),
            "groundedMembers": sorted(grounded_members)[:6],
            "groundedBy": grounded_by[:6],
            "minGapBelow_m": None if best_gap is None else round(best_gap, 4),
            "class": cls,
        }
        comp_rows.append(row)
        if cls == "floating_assembly":
            floating_comps.append(row)

    rows = []
    comp_of = {}
    for row in comp_rows:
        for m in row["members"]:
            comp_of[m] = row

    # Report the clashes found above, skipping structure-vs-structure: the walls,
    # floor and slab are modelled as abutting boxes by design.
    clashes = []
    for a, b in sorted(clash_pairs):
        if is_structure(a) and is_structure(b):
            continue
        la, ha = snaps[a]["aabb"]
        lb, hb = snaps[b]["aabb"]
        depth, volume = 1.0, 1.0
        for k in range(3):
            ov = min(ha[k], hb[k]) - max(la[k], lb[k])
            span = min(ha[k] - la[k], hb[k] - lb[k])
            depth = min(depth, ov / span)
            volume *= max(1e-9, ov)
        vol_a = max(1e-9, (ha[0] - la[0]) * (ha[1] - la[1]) * (ha[2] - la[2]))
        vol_b = max(1e-9, (hb[0] - lb[0]) * (hb[1] - lb[1]) * (hb[2] - lb[2]))
        clashes.append({"objectA": a, "objectB": b,
                        "minAxisOverlapFraction": round(depth, 3),
                        "smallerVolumeFraction": round(volume / min(vol_a, vol_b), 3),
                        "overlapExtent_m": [round(min(ha[k], hb[k]) - max(la[k], lb[k]), 4)
                                            for k in range(3)]})

    for obj in objects:
        name = obj.name
        s = snaps[name]
        lo, hi = s["aabb"]
        nbrs = edges.get(name, {})
        comp = comp_of[name]
        height = hi[2] - lo[2]
        buried = max(0.0, floor_z - lo[2])
        buried_frac = (buried / height) if height > 1e-6 else 0.0
        if is_structure(name):
            cls = "structure"
        elif is_cutaway_host(name) and name not in reach:
            # Ceiling-mounted fixture in a cutaway: its host plane is deliberately
            # absent, so there is nothing it could attach to.  Not assessable, and
            # not a defect.
            cls = "not_assessable"
        elif hi[2] < floor_z - TOL["sunk_below_floor_m"]:
            cls = "buried"
        elif buried > TOL["sink_report_m"]:
            cls = "sunk"
        elif name not in reach:
            cls = "floating"
        else:
            cls = "supported"
        rows.append({
            "object": name,
            "assemblyId": comp["assemblyId"],
            "assemblyClass": comp["class"],
            "minZ_m": round(lo[2], 4),
            "maxZ_m": round(hi[2], 4),
            "size_m": [round(hi[i] - lo[i], 4) for i in range(3)],
            "contactNeighbourCount": len(nbrs),
            "contactNeighbours": sorted(nbrs)[:8],
            "contactKinds": sorted({v["kind"] for v in nbrs.values()}),
            "minContactDistance_m": min((v["distance_m"] for v in nbrs.values()), default=None),
            "connectedToStructure": name in reach,
            "groundingReason": reason.get(name),
            "supportChain": grounded_by_chain(name),
            "jointPath": (None if name not in reach
                          else [{"object": name, "via": reason.get(name)}]),
            "gapBelow_m": gaps[name]["gapBelow_m"],
            "gapBelowNeighbour": gaps[name]["gapBelowNeighbour"],
            "supportedSampleFraction": gaps[name]["supportedSampleFraction"],
            "buriedBelowFloor_m": round(buried, 4),
            "buriedFraction": round(buried_frac, 4),
            "contactClass": cls,
            "structure": is_structure(name),
            "cutawayHostOmitted": is_cutaway_host(name),
        })
    counts = {}
    for r in rows:
        counts[r["contactClass"]] = counts.get(r["contactClass"], 0) + 1
    comp_counts = {}
    for r in comp_rows:
        comp_counts[r["class"]] = comp_counts.get(r["class"], 0) + 1
    return {
        "method": "real-geometry support model. Two relations are measured on the meshes: "
                  "'rests on' (downward footprint ray from the part underside to the first "
                  "surface below, requiring the support to cover >= %.0f%% of the footprint) and "
                  "'joined to' (real contact or <= %.3f m apart, with projected footprints "
                  "overlapping >= %.0f%% of the smaller one). A part is grounded iff the scene "
                  "structure is reachable from it over those two relations. Contact alone, or "
                  "merely sharing a connected component with a wall, is never grounding."
                  % (TOL["support_patch_min"] * 100, TOL["assembly_range_m"],
                     TOL["attach_overlap_min"] * 100),
        "tolerances": TOL,
        "groundingRule": "structure = Scene.*/Room.* object carrying a structure word (slab/floor/"
                         "wall/ceiling/roof/ground/soil/pavement). A part is grounded iff scene "
                         "structure or the walkable floor is reachable from it over 'rests on' or "
                         "'joined to' edges. 'rests on' needs the surface within %.3f m AND the "
                         "patch to cover >= %.0f%% of the footprint, so a slab merely touching a "
                         "small object at one corner is not carried by it. 'joined to' allows "
                         "bolted/side/overhead mounting, so a chair back 1.9 cm above its seat is "
                         "supported, not floating. Classes: supported / floating (no path) / "
                         "sunk, buried (part reaches below the walkable floor, > %.2f m) / "
                         "not_assessable (ceiling fixture whose host plane the cutaway omits) / "
                         "structure"
                         % (TOL["contact_m"], TOL["support_patch_min"] * 100, TOL["sink_report_m"]),
        "floorSurfaceZ_m": round(floor_z, 4),
        "pairCandidates": len(pairs),
        "contactEdges": sum(len(v) for v in edges.values()) // 2,
        "assemblyCount": len(comp_rows),
        "assemblyClassCounts": comp_counts,
        "classCounts": counts,
        "assemblies": comp_rows,
        "floatingAssemblies": floating_comps,
        "floatingObjects": [r["object"] for r in rows if r["contactClass"] == "floating"],
        "sunkObjects": [r["object"] for r in rows if r["contactClass"] in ("sunk", "buried")],
        "notAssessableObjects": [r["object"] for r in rows
                                 if r["contactClass"] == "not_assessable"],
        "clashes": clashes,
        "belowWorldZero": [{"object": r["object"], "minZ_m": r["minZ_m"],
                            "note": "negative world z: slab/foundation depth is legitimate, "
                                    "a placed item here would be a defect"}
                           for r in rows if r["minZ_m"] < -1e-3],
        "objects": rows,
    }


def _cell_blocked(snaps, names, x, y, z_lo, z_hi):
    for name in names:
        box = snaps[name]["aabb"]
        if box[1][2] < z_lo or box[0][2] > z_hi:
            continue
        if box[0][0] <= x <= box[1][0] and box[0][1] <= y <= box[1][1]:
            return True
    return False


def passage_report(scene, snaps, objects, floor_z, step=None, band=None, target=None):
    """Continuous passable path over a 2D occupancy grid at pedestrian height."""
    step = step or TOL["grid_step_m"]
    band = band or TOL["walk_band_m"]
    target = target or TOL["clearance_target_m"]
    xs = [snaps[o.name]["aabb"][0][0] for o in objects]
    xe = [snaps[o.name]["aabb"][1][0] for o in objects]
    ys = [snaps[o.name]["aabb"][0][1] for o in objects]
    ye = [snaps[o.name]["aabb"][1][1] for o in objects]
    x0, x1, y0, y1 = min(xs), max(xe), min(ys), max(ye)
    nx = max(2, int(math.ceil((x1 - x0) / step)))
    ny = max(2, int(math.ceil((y1 - y0) / step)))
    z_lo, z_hi = floor_z + band[0], floor_z + band[1]
    walkers = [o.name for o in objects if not is_structure(o.name)]
    free = [[not _cell_blocked(snaps, walkers, x0 + (i + 0.5) * step, y0 + (j + 0.5) * step,
                              z_lo, z_hi)
             for j in range(ny)] for i in range(nx)]
    INF = 10 ** 9
    dist = [[0 if not free[i][j] else INF for j in range(ny)] for i in range(nx)]
    queue = [(i, j) for i in range(nx) for j in range(ny) if not free[i][j]]
    head = 0
    while head < len(queue):
        i, j = queue[head]
        head += 1
        d = dist[i][j] + step
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            a, b = i + di, j + dj
            if 0 <= a < nx and 0 <= b < ny and dist[a][b] > d:
                dist[a][b] = d
                queue.append((a, b))
    major = 0 if (x1 - x0) >= (y1 - y0) else 1
    n_major, n_minor = (nx, ny) if major == 0 else (ny, nx)
    edge = max(1, int(round(0.10 * n_major)))

    def cell_of(k, m):
        return (k, m) if major == 0 else (m, k)

    def connected_at(threshold):
        from collections import deque
        seen = [[False] * ny for _ in range(nx)]
        dq = deque()
        for k in range(edge):
            for m in range(n_minor):
                i, j = cell_of(k, m)
                if free[i][j] and dist[i][j] >= threshold and not seen[i][j]:
                    seen[i][j] = True
                    dq.append((i, j))
        goal = set()
        for k in range(n_major - edge, n_major):
            for m in range(n_minor):
                i, j = cell_of(k, m)
                if free[i][j] and dist[i][j] >= threshold:
                    goal.add((i, j))
        if not dq or not goal:
            return None
        parent = {}
        hit = None
        while dq:
            i, j = dq.popleft()
            if (i, j) in goal:
                hit = (i, j)
                break
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                a, b = i + di, j + dj
                if 0 <= a < nx and 0 <= b < ny and not seen[a][b] and free[a][b] \
                        and dist[a][b] >= threshold:
                    seen[a][b] = True
                    parent[(a, b)] = (i, j)
                    dq.append((a, b))
        if hit is None:
            return None
        path = [hit]
        while path[-1] in parent:
            path.append(parent[path[-1]])
        path.reverse()
        return path

    lo_t, hi_t, best_t, best_path = 0.0, max(2.0, target * 2), 0.0, None
    for _ in range(14):
        mid = (lo_t + hi_t) / 2.0
        path = connected_at(mid)
        if path is not None:
            best_t, best_path, lo_t = mid, path, mid
        else:
            hi_t = mid
    path_at_target = connected_at(target)
    min_clear = None
    if best_path:
        min_clear = min(dist[i][j] for i, j in best_path)
    return {
        "method": "2D occupancy grid at pedestrian band (floor+%.2f..+%.2f m), %.2f m cells; "
                  "clearance = 2D distance to the nearest blocked cell; passable width = largest "
                  "clearance at which both ends of the walkable floor stay 4-connected; path = BFS"
                  % (band[0], band[1], step),
        "floorSpan_m": [[round(x0, 4), round(y0, 4)], [round(x1, 4), round(y1, 4)]],
        "grid": {"nx": nx, "ny": ny, "step_m": step},
        "travelAxis": "X" if major == 0 else "Y",
        "clearanceTarget_m": target,
        "maxContinuousClearance_m": round(best_t, 4),
        "continuousPathAtTarget": path_at_target is not None,
        "pathLengthAtMaxClearance_m": None if not best_path else round((len(best_path) - 1) * step, 4),
        "minClearanceAlongPath_m": None if min_clear is None else round(min_clear, 4),
        "pathSample": [] if not best_path else [
            [round(x0 + (i + 0.5) * step, 3), round(y0 + (j + 0.5) * step, 3)]
            for i, j in _sample(best_path, 12)],
        "status": "pass" if best_t >= target else "insufficient",
    }


def panel_aggregates(scene, snaps, panel_rows):
    """Per-panel aggregate bbox (the R4-04 aggregation rule) + per-object dims."""
    names = [o.name for o in scene_objects(scene)]
    out = []
    for row in panel_rows:
        hits = [n for n in names if any(n.startswith(p) for p in row["prefixes"])]
        pts = []
        for n in hits:
            lo, hi = snaps[n]["aabb"]
            for x in (lo[0], hi[0]):
                for y in (lo[1], hi[1]):
                    for z in (lo[2], hi[2]):
                        pts.append((x, y, z))
        agg = None
        if pts:
            lo = [min(p[i] for p in pts) for i in range(3)]
            hi = [max(p[i] for p in pts) for i in range(3)]
            agg = {"min": [round(v, 4) for v in lo], "max": [round(v, 4) for v in hi],
                   "size_m": [round(hi[i] - lo[i], 4) for i in range(3)]}
        ref = row["r4Size_m"]
        err = None
        if agg and ref:
            err = [round(abs(agg["size_m"][i] - ref[i]) / ref[i], 4) if ref[i] else None
                   for i in range(3)]
        out.append({
            "panelId": row["panelId"], "label": row["label"],
            "referenceStatus": row["referenceStatus"],
            "prefixes": row["prefixes"],
            "matchedObjectCount": len(hits),
            "matchedObjectNames": hits,
            "aggregate": agg,
            "r4Size_m": ref,
            "r4AggregationRule": "R4-04 sizeBefore = world bbox of all prefix-matched objects "
                                 "in the source scene; the same rule is applied here so the "
                                 "comparison is like-for-like",
            "aggregateRelativeError": err,
            "aggregateMaxRelativeError": None if err is None else max(v for v in err if v is not None),
            "r4Ok": row["r4Ok"],
        })
    return out


def object_dims(scene, snaps):
    return {o.name: {"size_m": [round(snaps[o.name]["aabb"][1][i] - snaps[o.name]["aabb"][0][i], 4)
                                for i in range(3)],
                     "minZ_m": round(snaps[o.name]["aabb"][0][2], 4),
                     "aabb": [[round(v, 4) for v in snaps[o.name]["aabb"][0]],
                              [round(v, 4) for v in snaps[o.name]["aabb"][1]]]}
            for o in scene_objects(scene)}


# --------------------------------------------------------------------------- #
# pure-python half (no bpy) -- used by r7_03_verify.py
# --------------------------------------------------------------------------- #
def panel_table(panel_rows, baseline, fixed):
    """30-entry panel status table for one scene (5 entries per scene)."""
    base_by = {p["panelId"]: p for p in baseline["panels"]}
    fix_by = {p["panelId"]: p for p in fixed["panels"]}
    rows = []
    for row in panel_rows:
        pid = row["panelId"]
        b, f = base_by.get(pid), fix_by.get(pid)
        if not b or not f:
            rows.append({"panelId": pid, "label": row["label"], "status": "unmeasured"})
            continue
        reasons = []
        status = "pass"
        if f["matchedObjectCount"] == 0:
            status, _ = "missing", reasons.append("no prefix-matched object in the fixed scene")
        if row["referenceStatus"] in ("partial", "not_confirmed"):
            status = "reference_unconfirmed"
            reasons.append("panel inventory sceneInstance=%s; crop review recorded separately"
                           % row["referenceStatus"])
        err = f["aggregateMaxRelativeError"]
        if err is not None and err > TOL["scale_rel_error"]:
            status = "scale_fail"
            reasons.append("aggregate relative error %.4f > %.2f" % (err, TOL["scale_rel_error"]))
        rows.append({
            "panelId": pid, "label": row["label"],
            "referenceStatus": row["referenceStatus"],
            "matchedObjectCount": f["matchedObjectCount"],
            "aggregateSize_m": (f["aggregate"] or {}).get("size_m"),
            "r4Size_m": f["r4Size_m"],
            "aggregateRelativeError": f["aggregateRelativeError"],
            "aggregateMaxRelativeError": err,
            "scaleWithin10pct": (None if err is None else err <= TOL["scale_rel_error"]),
            "baselineMatchedObjectCount": b["matchedObjectCount"],
            "status": status, "reasons": reasons,
        })
    return rows


def scale_checks(panel_rows, baseline, fixed):
    """Scale verification: panel aggregate vs R4, per-object vs baseline, consistency."""
    base_dims = baseline.get("objectDims", {})
    fix_dims = fixed.get("objectDims", {})
    per_panel = []
    for row in panel_rows:
        base = next((p for p in baseline["panels"] if p["panelId"] == row["panelId"]), None)
        fix = next((p for p in fixed["panels"] if p["panelId"] == row["panelId"]), None)
        if not base or not fix:
            continue
        per_panel.append({
            "panelId": row["panelId"],
            "label": row["label"],
            "baselineSize_m": (base["aggregate"] or {}).get("size_m"),
            "fixedSize_m": (fix["aggregate"] or {}).get("size_m"),
            "r4Size_m": fix["r4Size_m"],
            "aggregateRelativeError": fix["aggregateRelativeError"],
            "aggregateMaxRelativeError": fix["aggregateMaxRelativeError"],
            "within10pct": (None if fix["aggregateMaxRelativeError"] is None
                            else fix["aggregateMaxRelativeError"] <= TOL["scale_rel_error"]),
            "deltaVsBaseline_m": (None if not (base["aggregate"] and fix["aggregate"])
                                  else [round(fix["aggregate"]["size_m"][i]
                                              - base["aggregate"]["size_m"][i], 4)
                                        for i in range(3)]),
        })
    # per-object dims vs baseline, grouped by normalised name for consistency
    changed = []
    for name, dim in fix_dims.items():
        b = base_dims.get(name)
        if b is None:
            changed.append({"object": name, "change": "added", "fixedSize_m": dim["size_m"]})
            continue
        delta = [round(dim["size_m"][i] - b["size_m"][i], 4) for i in range(3)]
        if any(abs(v) > 1e-4 for v in delta):
            changed.append({"object": name, "change": "resized",
                            "baselineSize_m": b["size_m"], "fixedSize_m": dim["size_m"],
                            "delta_m": delta})
    removed = [{"object": n, "change": "removed", "baselineSize_m": d["size_m"]}
               for n, d in base_dims.items() if n not in fix_dims]
    groups = {}
    for name, dim in fix_dims.items():
        groups.setdefault(normalise_instance(name), []).append((name, dim["size_m"]))
    consistency = []
    for key, members in sorted(groups.items()):
        if len(members) < 2:
            continue
        spread = [round(max(m[1][i] for m in members) - min(m[1][i] for m in members), 4)
                  for i in range(3)]
        consistency.append({"normalisedName": key, "instances": len(members),
                            "sizeSpread_m": spread,
                            "consistent": max(spread) <= TOL["instance_consistency_m"]})
    bad = [c for c in consistency if not c["consistent"]]
    return {
        "definition": "aggregate: same rule as R4-04 (world bbox over all prefix-matched objects), "
                      "so repeated placements are not compared against a single module; "
                      "perObject: fixed vs baseline dimensions (any intentional resize is listed); "
                      "consistency: repeated instances of one normalised name must share dimensions",
        "tolerances": {k: TOL[k] for k in ("scale_rel_error", "instance_consistency_m")},
        "perPanel": per_panel,
        "perObjectChanges": changed,
        "removedObjects": removed,
        "instanceConsistency": consistency,
        "instanceConsistencyFailures": bad,
        "allPanelsWithin10pct": all(p["within10pct"] in (True, None) for p in per_panel),
        "worstAggregateRelativeError": max([p["aggregateMaxRelativeError"] for p in per_panel
                                            if p["aggregateMaxRelativeError"] is not None],
                                           default=None),
    }


def contact_delta(baseline, fixed):
    base = {r["object"]: r for r in baseline["contact"]["objects"]}
    fix = {r["object"]: r for r in fixed["contact"]["objects"]}
    changes = []
    for name, f in fix.items():
        b = base.get(name)
        if b is None:
            changes.append({"object": name, "change": "added", "class": f["contactClass"]})
            continue
        if b["contactClass"] != f["contactClass"]:
            changes.append({"object": name, "change": "reclassified",
                            "from": b["contactClass"], "to": f["contactClass"],
                            "baselineGapBelow_m": b["gapBelow_m"], "fixedGapBelow_m": f["gapBelow_m"]})
        elif b.get("sunkBelowFloor_m") and f.get("sunkBelowFloor_m") is not None \
                and abs(b["sunkBelowFloor_m"] - f["sunkBelowFloor_m"]) > 1e-3:
            changes.append({"object": name, "change": "sunk_depth_changed",
                            "from": b["sunkBelowFloor_m"], "to": f["sunkBelowFloor_m"]})
    removed = [{"object": n, "change": "removed", "class": d["contactClass"]}
               for n, d in base.items() if n not in fix]
    return {
        "baselineClassCounts": baseline["contact"]["classCounts"],
        "fixedClassCounts": fixed["contact"]["classCounts"],
        "changes": changes,
        "removed": removed,
        "floatingBaseline": baseline["contact"]["floatingObjects"],
        "floatingFixed": fixed["contact"]["floatingObjects"],
        "sunkBaseline": baseline["contact"]["sunkObjects"],
        "sunkFixed": fixed["contact"]["sunkObjects"],
    }

"""Export welded Skin(Body/Body2/Head) arrays from the quad candidate for CPU wire/heat figures."""
import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np


SKIN = {"Body", "Body2", "Head"}


def welded_skin(mesh, obj, world_coords, mi, loops, starts, totals, keep_slots, decimals=6):
    sel = np.isin(mi, list(keep_slots))
    face_ids = np.where(sel)[0]
    # Flatten selected polygons.
    new_loops = []
    new_counts = []
    for s, n in zip(starts[face_ids].tolist(), totals[face_ids].tolist()):
        new_loops.extend(loops[s:s + n].tolist()); new_counts.append(n)
    new_loops = np.array(new_loops, dtype=np.int32)
    new_counts = np.array(new_counts, dtype=np.int32)
    _, weld = np.unique(np.round(world_coords, decimals), axis=0, return_inverse=True)
    wv = int(weld.max()) + 1
    wp = np.zeros((wv, 3), dtype=np.float64)
    wp[weld] = world_coords
    wl = weld[new_loops].astype(np.int32)
    starts2 = np.r_[0, np.cumsum(new_counts[:-1])].astype(np.int32)
    keep_face = np.ones(len(new_counts), dtype=bool)
    # Remove faces collapsed by the weld (degenerate at shared seam vertices).
    for fi in range(len(new_counts)):
        fs = wl[starts2[fi]:starts2[fi] + new_counts[fi]]
        if len(np.unique(fs)) != len(fs):
            keep_face[fi] = False
    wl2, nc2 = [], []
    for fi in np.where(keep_face)[0]:
        wl2.extend(wl[starts2[fi]:starts2[fi] + new_counts[fi]].tolist()); nc2.append(new_counts[fi])
    wl2 = np.array(wl2, dtype=np.int32); nc2 = np.array(nc2, dtype=np.int32)
    starts2 = np.r_[0, np.cumsum(nc2[:-1])].astype(np.int32)
    # Compact to used vertices.
    used = np.unique(wl2)
    remap = np.full(wv, -1, dtype=np.int32); remap[used] = np.arange(len(used), dtype=np.int32)
    wl2 = remap[wl2]; wp2 = wp[used]
    # Unique welded undirected edges from polygon sides.
    edges = []
    for fi in range(len(nc2)):
        vs = wl2[starts2[fi]:starts2[fi] + nc2[fi]]
        for a, b in zip(vs.tolist(), np.roll(vs, -1).tolist()):
            edges.append((a, b) if a < b else (b, a))
    edges = np.array(sorted(set(edges)), dtype=np.int32)
    val = np.bincount(edges.reshape(-1), minlength=len(wp2))
    # Edge face count from actual polygons.
    counts = {}
    for fi in range(len(nc2)):
        vs = wl2[starts2[fi]:starts2[fi] + nc2[fi]]
        for a, b in zip(vs.tolist(), np.roll(vs, -1).tolist()):
            k = (a, b) if a < b else (b, a)
            counts[k] = counts.get(k, 0) + 1
    efc = {}
    for k, v in counts.items():
        efc[v] = efc.get(v, 0) + 1
    stats = {"sourceFaces": len(face_ids), "weldedVertices": int(len(wp2)),
             "keptFaces": int(len(nc2)), "collapsedFacesRemoved": int((~keep_face).sum()),
             "faceSizes": {str(k): int((nc2 == k).sum()) for k in np.unique(nc2)},
             "quadRatio": float((nc2 == 4).sum() / len(nc2)) if len(nc2) else 0.0,
             "edges": int(len(edges)), "edgeFaceCounts": {str(k): v for k, v in efc.items()},
             "vertexDegree": {str(k): int(v) for k, v in zip(*np.unique(val, return_counts=True))},
             "degreeOver5": int((val > 5).sum()), "degreeNot4": int((val != 4).sum()),
             "boundsMin": wp2.min(0).tolist(), "boundsMax": wp2.max(0).tolist()}
    return {"vertices": wp2.astype(np.float32), "loops": wl2, "counts": nc2, "starts": starts2,
            "edges": edges, "full_valence": val.astype(np.int32)}, stats


def read_poly_arrays(mesh):
    mi = np.empty(len(mesh.polygons), dtype=np.int32); mesh.polygons.foreach_get("material_index", mi)
    loops = np.empty(len(mesh.loops), dtype=np.int32); mesh.loops.foreach_get("vertex_index", loops)
    starts = np.empty(len(mesh.polygons), dtype=np.int32); mesh.polygons.foreach_get("loop_start", starts)
    totals = np.empty(len(mesh.polygons), dtype=np.int32); mesh.polygons.foreach_get("loop_total", totals)
    co = np.empty(len(mesh.vertices) * 3, dtype=np.float32); mesh.vertices.foreach_get("co", co)
    return co.reshape(-1, 3), mi, loops, starts, totals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    obj = bpy.data.objects["Kanade-Original-Skin-Base_mesh"]; me = obj.data
    # Geometric figures use rest pose for both the cage and the evaluated subdivision
    # so the two arrays share one coordinate frame.
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if arm is not None:
        arm.data.pose_position = "REST"
        bpy.context.view_layer.update()
    mats = [s.material.name if s.material else "" for s in obj.material_slots]
    slots = {i for i, n in enumerate(mats) if n in SKIN}
    mw = np.array(obj.matrix_world, dtype=np.float64)
    world = (read_poly_arrays(me)[0].astype(np.float64) @ mw[:3, :3].T + mw[:3, 3])
    co, mi, loops, starts, totals = read_poly_arrays(me)
    report = {"source": bpy.data.filepath, "materials": [mats[i] for i in sorted(slots)], "base": {}}
    data, stats = welded_skin(me, obj, world, mi, loops, starts, totals, slots)
    report["base"] = stats
    np.savez_compressed(out / "body_skin_low.npz", **data)
    # Catmull-Clark level 1 (evaluated only; never saved to the blend).
    mod = obj.modifiers.new("wire_visual_subdiv", "SUBSURF")
    mod.levels = 1; mod.subdivision_type = "CATMULL_CLARK"
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get(); ev = obj.evaluated_get(deps); em = ev.to_mesh()
    eco = np.empty(len(em.vertices) * 3, dtype=np.float32); em.vertices.foreach_get("co", eco)
    emw = np.array(ev.matrix_world, dtype=np.float64)
    eworld = eco.reshape(-1, 3).astype(np.float64) @ emw[:3, :3].T + emw[:3, 3]
    mi2 = np.empty(len(em.polygons), dtype=np.int32); em.polygons.foreach_get("material_index", mi2)
    l2 = np.empty(len(em.loops), dtype=np.int32); em.loops.foreach_get("vertex_index", l2)
    s2 = np.empty(len(em.polygons), dtype=np.int32); em.polygons.foreach_get("loop_start", s2)
    t2 = np.empty(len(em.polygons), dtype=np.int32); em.polygons.foreach_get("loop_total", t2)
    data_sub, stats_sub = welded_skin(em, obj, eworld, mi2, l2, s2, t2, slots)
    ev.to_mesh_clear()
    report["subdiv1"] = stats_sub
    np.savez_compressed(out / "body_skin_subdiv.npz", **data_sub)
    (out / "visual-arrays.json").write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    print("KANADE_VISUAL_ARRAYS", json.dumps({"base": stats, "subdiv1": stats_sub}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()

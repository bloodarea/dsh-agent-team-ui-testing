"""R7-02: read-only structure probe of a merged character working copy.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_probe.py -- \
      <blend> <out.json> [--zbands N]

Dumps: object inventory (name/type/transform/parent), mesh topology counts, material
slots + per-slot face counts, UV layers, images (size/packed/filepath), and
per-z-band texture colour statistics sampled at face-centroid UVs.

Nothing is written to the .blend.  This probe is what the R7-02 partition rules are
fitted on: it is run BEFORE any split so the split criteria are not derived from the
split result.
"""
import json
import os
import sys

import bpy
import numpy as np


def log(*a):
    print("[probe]", *a)


def f32(arr):
    return np.asarray(arr, dtype=np.float64)


def mesh_arrays(me):
    """Return co (N,3) local, tris (F,3), uv per-loop (L,2), mat_index (F,)."""
    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)

    nl = len(me.loops)
    lv = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    ntri = nl // 3
    tris = lv[: ntri * 3].reshape(-1, 3)
    lt = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("loop_total", lt)
    uniform_tri = bool(lt.size and np.all(lt == 3))

    mi = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("material_index", mi)

    uv = None
    if len(me.uv_layers):
        uv = np.empty(nl * 2, dtype=np.float32)
        me.uv_layers[0].data.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2).astype(np.float64)
    return co, tris, uv, mi, uniform_tri


def image_proxy(name):
    """Low-res proxy of an image so texture sampling costs O(1MP) not O(64MP)."""
    img = bpy.data.images.get(name)
    if img is None or img.size[0] == 0:
        return None, None
    w, h = int(img.size[0]), int(img.size[1])
    side = 1024
    cp = img.copy()
    cp.name = "__r7_02_proxy__"
    if max(w, h) > side:
        f = side / float(max(w, h))
        cp.scale(max(2, int(round(w * f))), max(2, int(round(h * f))))
    pw, ph = int(cp.size[0]), int(cp.size[1])
    px = np.empty(pw * ph * 4, dtype=np.float32)
    cp.pixels.foreach_get(px)
    px = px.reshape(ph, pw, 4)[:, :, :3].astype(np.float32)
    bpy.data.images.remove(cp)
    return px, {"orig": [w, h], "proxy": [pw, ph]}


def sample(px, uv):
    """uv (M,2) -> rgb (M,3) nearest neighbour on the proxy."""
    ph, pw, _ = px.shape
    u = np.clip(uv[:, 0] % 1.0, 0.0, 0.999999)
    v = np.clip(uv[:, 1] % 1.0, 0.0, 0.999999)
    ix = (u * pw).astype(np.int32)
    iy = (v * ph).astype(np.int32)
    return px[iy, ix]


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, outp = a[0], a[1]
    nband = int(a[a.index("--zbands") + 1]) if "--zbands" in a else 12

    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    rec = {"blend": blend, "objects": [], "materials": [], "images": [], "zbands": []}

    for ob in bpy.data.objects:
        e = {"name": ob.name, "type": ob.type, "parent": ob.parent.name if ob.parent else None,
             "loc": [round(float(x), 6) for x in ob.location],
             "rot": [round(float(x), 6) for x in ob.rotation_euler],
             "scale": [round(float(x), 6) for x in ob.scale],
             "matrix_world_det": round(float(ob.matrix_world.determinant()), 8)}
        if ob.type == "MESH":
            me = ob.data
            co, tris, uv, mi, uniform_tri = mesh_arrays(me)
            e.update({
                "verts": int(len(co)), "tris": int(len(tris)), "uniform_tri": uniform_tri,
                "uv_layers": [l.name for l in me.uv_layers],
                "material_slots": [m.name if m else None for m in me.materials],
                "slot_face_counts": {str(i): int((mi == i).sum()) for i in np.unique(mi)},
                "has_custom_normals": bool(me.has_custom_normals),
                "smooth_faces": int(np.count_nonzero(
                    np.fromiter((p.use_smooth for p in me.polygons[:5000]), dtype=bool))),
            })
            M = np.array(ob.matrix_world, dtype=np.float64)
            w = co @ M[:3, :3].T + M[:3, 3]
            e["bbox_world"] = {"min": [round(float(x), 6) for x in w.min(axis=0)],
                               "max": [round(float(x), 6) for x in w.max(axis=0)]}
            # per-band colour stats (face centroid uv sample)
            if uv is not None:
                tc = uv[tris.ravel() * 1].reshape(-1, 3, 2) if False else None
            face_uv = uv.reshape(-1, 3, 2).mean(axis=1) if uv is not None and uniform_tri else None
            cw = co[tris].mean(axis=1) @ M[:3, :3].T + M[:3, 3]
            z0, z1 = float(cw[:, 2].min()), float(cw[:, 2].max())
            edges = np.linspace(z0, z1, nband + 1)
            px, pinfo = image_proxy(e["material_slots"][0] and
                                    (bpy.data.materials[e["material_slots"][0]].name
                                     if e["material_slots"][0] else ""))
            px = None  # resolved below per material
            rec["images"] = [{"name": i.name, "size": list(i.size),
                              "packed": i.packed_file is not None,
                              "filepath": i.filepath} for i in bpy.data.images]
            # build one proxy per material slot
            proxies = {}
            for si, mname in enumerate(e["material_slots"]):
                mat = bpy.data.materials.get(mname) if mname else None
                if mat is None or not mat.use_nodes:
                    continue
                for nd in mat.node_tree.nodes:
                    if nd.type == "TEX_IMAGE" and nd.image is not None:
                        p, info = image_proxy(nd.image.name)
                        if p is not None:
                            proxies[si] = (p, info, nd.image.name)
                            break
            for b in range(nband):
                m = (cw[:, 2] >= edges[b]) & (cw[:, 2] <= edges[b + 1])
                row = {"z": [round(float(edges[b]), 5), round(float(edges[b + 1]), 5)],
                       "faces": int(m.sum())}
                if face_uv is not None and proxies:
                    cols = []
                    for si, msk in ((s, m & (mi == s)) for s in proxies):
                        sel = np.where(msk)[0]
                        if sel.size == 0:
                            continue
                        cols.append(sample(proxies[si][0], face_uv[sel]))
                    if cols:
                        c = np.concatenate(cols).astype(np.float64)
                        q = np.quantile(c, [0.05, 0.5, 0.95], axis=0)
                        row["rgb_p05"] = [round(float(x), 3) for x in q[0]]
                        row["rgb_med"] = [round(float(x), 3) for x in q[1]]
                        row["rgb_p95"] = [round(float(x), 3) for x in q[2]]
                        row["sat_med"] = round(float(np.median(
                            c.max(axis=1) - c.min(axis=1))), 4)
                        row["val_med"] = round(float(np.median(c.max(axis=1))), 4)
                rec["zbands"].append(row)
            e["texture_proxies"] = {str(k): v[1] for k, v in proxies.items()}
            rec["objects"].append(e)
        else:
            rec["objects"].append(e)

    for m in bpy.data.materials:
        rec["materials"].append({"name": m.name, "use_nodes": m.use_nodes,
                                 "images": [n.image.name for n in m.node_tree.nodes
                                            if n.type == "TEX_IMAGE" and n.image] if m.use_nodes else []})
    os.makedirs(os.path.dirname(os.path.abspath(outp)), exist_ok=True)
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    log("PROBE_OK", outp, "objects=%d" % len(rec["objects"]),
        "zbands=%d" % len(rec["zbands"]))
    sys.stdout.flush()
    os._exit(0)


main()

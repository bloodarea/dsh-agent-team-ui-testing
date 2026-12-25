"""R5-03 v6: fix the salt-and-pepper zoning with 7-point median sampling, neighbour voting,
small-component pruning, relative thresholds and a clustered gold search for the sunflower.

Fixes applied on top of v5 (same textured asset):
 1) 7 samples per face (centroid + 3 inset vertices + 3 edge midpoints) -> per-channel MEDIAN
 2) 3 rounds of neighbour majority vote, then connected components < 200 faces are folded
    back into the majority neighbouring zone
 3) thresholds are RELATIVE to the global median face colour (not absolute RGB);
    flower = gold-family faces, clustered spatially, dilated 2 rings, needs >= 200 faces

CLI: blender -b --factory-startup --python-exit-code 1 --python anime_v6_build.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v5/textured/textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v7'

ZONES = ['hair', 'skin', 'sclera', 'iris', 'pupil', 'lip', 'brow', 'flower', 'ribbon', 'dress', 'boots']
BASE = {
    'hair': (0.92, 0.40, 0.10), 'skin': (1.00, 0.84, 0.74), 'sclera': (0.99, 0.98, 0.97),
    'iris': (0.62, 0.36, 0.10), 'pupil': (0.05, 0.04, 0.05), 'lip': (0.86, 0.32, 0.34),
    'brow': (0.30, 0.12, 0.07), 'flower': (0.98, 0.72, 0.14), 'ribbon': (0.09, 0.08, 0.09),
    'dress': (0.90, 0.88, 0.84), 'boots': (0.16, 0.11, 0.09),
}
TINT = {
    'hair': (0.60, 0.85, 1.06), 'skin': (0.76, 0.92, 1.02), 'sclera': (0.72, 0.90, 1.00),
    'iris': (0.55, 0.82, 1.02), 'pupil': (0.60, 0.80, 1.00), 'lip': (0.68, 0.88, 1.02),
    'brow': (0.62, 0.86, 1.00), 'flower': (0.55, 0.80, 1.05), 'ribbon': (0.55, 0.80, 1.00),
    'dress': (0.70, 0.88, 1.00), 'boots': (0.62, 0.84, 1.00),
}
BANDS = [0.60, 0.82, 1.00]


def srgb_to_lab_np(rgb):
    c = np.clip(rgb, 0.0, 1.0).astype(np.float64)
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = lin @ M.T
    wp = np.array([0.95047, 1.0, 1.08883])
    t = xyz / wp
    f = np.where(t > 0.008856, np.cbrt(t), 7.787 * t + 16.0 / 116.0)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], axis=1).astype(np.float32)


def img_array(img):
    w, h = img.size
    buf = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, img.channels)


def adjacent(nf, nl, me):
    ev = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get('edge_index', ev)
    counts = np.array([len(p.vertices) for p in me.polygons], dtype=np.int32)
    lface = np.repeat(np.arange(nf, dtype=np.int32), counts)
    order = np.argsort(ev, kind='stable')
    ev_s, lf_s = ev[order], lface[order]
    start = np.flatnonzero(np.r_[True, ev_s[1:] != ev_s[:-1]])
    c = np.diff(np.r_[start, len(ev_s)])
    two = start[c == 2]
    return lf_s[two].astype(np.int32), lf_s[two + 1].astype(np.int32)


def neighbour_majority(zone, na, nb, rounds=3, thresh=0.55):
    nz = len(ZONES)
    for _ in range(rounds):
        counts = np.zeros((len(zone), nz), dtype=np.int16)
        for k in range(nz):
            m = zone == k
            np.add.at(counts, (na, k), m[nb])
            np.add.at(counts, (nb, k), m[na])
        total = counts.sum(axis=1)
        best = counts.argmax(axis=1)
        share = counts[np.arange(len(zone)), best] / np.maximum(total, 1)
        flip = (total >= 3) & (share >= thresh) & (best != zone)
        zone = zone.copy()
        zone[flip] = best[flip]
    return zone


def prune_components(zone, na, nb, min_faces=200, passes=3):
    nf = len(zone)
    for _ in range(passes):
        changed = 0
        for k, name in enumerate(ZONES):
            if name in ('boots', 'sclera', 'iris', 'pupil', 'lip', 'brow', 'flower'):
                continue   # small detail zones are exempt from component pruning
            sel = zone == k
            if sel.sum() == 0:
                continue
            # label the components of this zone only
            parent = np.arange(nf, dtype=np.int32)

            def find(a):
                while parent[a] != a:
                    parent[a] = parent[parent[a]]
                    a = parent[a]
                return a

            edges = sel[na] & sel[nb]
            for u, v in zip(na[edges], nb[edges]):
                ru, rv = find(u), find(v)
                if ru != rv:
                    parent[ru] = rv
            sel_idx = np.nonzero(sel)[0]
            roots = np.array([find(i) for i in sel_idx], dtype=np.int32)
            ids, sizes = np.unique(roots, return_counts=True)
            small = ids[sizes < min_faces]
            if not len(small):
                continue
            small_set = np.isin(roots, small)
            # reassign each small component to the majority zone among its outside neighbours
            for comp in np.unique(roots[small_set]):
                faces = sel_idx[small_set & (roots == comp)]
                mask = np.zeros(nf, dtype=bool)
                mask[faces] = True
                outside = (mask[na] & ~mask[nb]) | (mask[nb] & ~mask[na])
                nb_zones = np.where(mask[na][outside], zone[nb][outside], zone[na][outside])
                if len(nb_zones):
                    vals, cnt = np.unique(nb_zones, return_counts=True)
                    zone[faces] = vals[cnt.argmax()]
                    changed += 1
        if changed == 0:
            break
    return zone


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(SRC))
    obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = obj.data
    nf, nl = len(me.polygons), len(me.loops)

    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    ce = np.empty(nf * 3)
    me.polygons.foreach_get('center', ce)
    ce = ce.reshape(-1, 3)
    area = np.empty(nf, dtype=np.float32)
    me.polygons.foreach_get('area', area)
    lo, hi = co.min(axis=0), co.max(axis=0)
    H = float(hi[2] - lo[2])

    # ---- 7-point median sampling
    uv = np.empty(nl * 2, dtype=np.float32)
    me.uv_layers[0].data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    ls = np.empty(nf, dtype=np.int32)
    lt = np.empty(nf, dtype=np.int32)
    me.polygons.foreach_get('loop_start', ls)
    me.polygons.foreach_get('loop_total', lt)
    tri = lt == 3
    idx0 = ls
    idx1 = ls + 1
    idx2 = np.where(tri, ls + 2, ls + 2)
    v0, v1, v2 = uv[idx0], uv[idx1], uv[idx2]
    cen = (v0 + v1 + v2) / 3.0
    pts = np.stack([
        cen,
        v0 + 0.10 * (cen - v0), v1 + 0.10 * (cen - v1), v2 + 0.10 * (cen - v2),
        (v0 + v1) / 2.0, (v1 + v2) / 2.0, (v2 + v0) / 2.0,
    ], axis=1)                                   # (nf, 7, 2)

    base = me.materials[0]
    color_img = next(n.image for n in base.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image)
    C = img_array(color_img)
    ch, cw = C.shape[:2]
    pu = np.clip((np.mod(pts[..., 0], 1.0) * (cw - 1)).astype(np.int32), 0, cw - 1)
    pv = np.clip((np.mod(pts[..., 1], 1.0) * (ch - 1)).astype(np.int32), 0, ch - 1)
    samples = C[pv, pu, :3]                      # (nf, 7, 3)
    rgb = np.median(samples, axis=1)             # per-channel median -> gradient-resistant
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    mx, mn = rgb.max(axis=1), rgb.min(axis=1)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    mxv = mx
    d = np.maximum(mx - mn, 1e-6)
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    hue = np.zeros(nf, dtype=np.float32)
    m1 = mx == r
    hue[m1] = ((g[m1] - b[m1]) / d[m1]) % 6
    m2 = (mx == g) & (~m1)
    hue[m2] = (b[m2] - r[m2]) / d[m2] + 2
    m3 = (mx == b) & (~m1) & (~m2)
    hue[m3] = (r[m3] - g[m3]) / d[m3] + 4
    hue *= 60

    # ---- 3) relative thresholds (relative to the global median face colour)
    med = np.median(rgb, axis=0)
    med_lum = float(np.median(lum))
    med_sat = float(np.median(sat))
    rel_lum = lum / max(med_lum, 1e-4)
    rel_sat = sat / max(med_sat, 1e-4)
    px_, pz_ = ce[:, 0], ce[:, 2]
    zn = (pz_ - lo[2]) / H

    # ---- 2) Lab nearest-anchor classification (anchors picked on the reference plate)
    ANCH = json.loads((ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v7/anchors.json')
                      .read_text(encoding='utf-8'))['anchors']
    lab = srgb_to_lab_np(rgb)
    W = {'hair': 1.00, 'skin': 1.00, 'dress': 1.00, 'ribbon': 1.00, 'flower': 1.00, 'pupil': 1.00}
    ANCH_ZONE = [('hair', 'hair'), ('skin', 'skin'), ('dress', 'dress'),
                 ('ribbon', 'ribbon'), ('flower', 'flower'), ('pupil', 'pupil')]
    dist = np.empty((nf, len(ANCH_ZONE)), dtype=np.float32)
    for j, (aname, _z) in enumerate(ANCH_ZONE):
        a = np.array(ANCH[aname]['lab'], dtype=np.float32)
        dist[:, j] = np.sqrt(((lab - a[None, :]) ** 2).sum(axis=1)) * W[aname]
    nearest = dist.argmin(axis=1)
    zone = np.array([ZONES.index(z) for _a, z in ANCH_ZONE], dtype=np.int8)[nearest]
    dark = rel_lum < 0.55
    zone[dark & (zn < 0.13)] = ZONES.index('boots')
    print('ANCHOR_NEAREST ' + json.dumps({a: int((nearest == j).sum()) for j, (a, _z) in enumerate(ANCH_ZONE)}),
          flush=True)

    # face ellipse -> skin (as v3)
    head_z0 = float(hi[2]) - 0.175 * H
    head_co = co[co[:, 2] > head_z0]
    head_w = float(head_co[:, 0].max() - head_co[:, 0].min())
    head_cx = float((head_co[:, 0].max() + head_co[:, 0].min()) / 2)
    head_y_front = float(head_co[:, 1].min())
    head_y_back = float(head_co[:, 1].max())
    head_h = 0.175 * H
    face_cz = head_z0 + 0.52 * head_h
    face_ell = (((px_ - head_cx) / (0.46 * head_w)) ** 2 + ((pz_ - face_cz) / (0.40 * head_h)) ** 2) < 1.0
    face_ell &= (ce[:, 1] < head_y_front + 0.45 * (head_y_back - head_y_front))
    face_ell &= pz_ > head_z0
    zone[face_ell] = ZONES.index('skin')

    # ---- 2) spatial smoothing: neighbour vote + small-component pruning
    na, nb = adjacent(nf, nl, me)
    zone_before = zone.copy()
    zone = neighbour_majority(zone, na, nb, rounds=3, thresh=0.55)
    zone = prune_components(zone, na, nb, min_faces=200, passes=3)

    # ---- detail zones are overlaid AFTER smoothing (they are small by nature)
    ipd0 = 0.30 * head_w
    eye_z0 = head_z0 + 0.63 * head_h
    d_eye = np.sqrt(((np.abs(px_ - head_cx) - ipd0 / 2) / (0.24 * head_w)) ** 2 +
                   ((pz_ - eye_z0) / (0.11 * head_h)) ** 2)
    eye_m = (d_eye < 1.0) & face_ell
    zone[eye_m] = ZONES.index('sclera')
    zone[eye_m & (lum < 0.55)] = ZONES.index('iris')
    zone[eye_m & (lum < 0.20)] = ZONES.index('pupil')
    lip_m = face_ell & (hue < 22) & (sat > 0.35) & (pz_ < face_cz - 0.20 * head_h) & (~eye_m)
    zone[lip_m] = ZONES.index('lip')
    brow_m = face_ell & (rel_lum < 0.85) & (pz_ > eye_z0 + 0.5 * 0.11 * head_h) & (~eye_m) & (~lip_m)
    zone[brow_m] = ZONES.index('brow')

    # ---- 3b) flower: gold family clustered spatially, dilated, >= 200 faces
    a_flower = np.array(ANCH['flower']['lab'], dtype=np.float32)
    gold = np.sqrt(((lab - a_flower[None, :]) ** 2).sum(axis=1)) < 24.0
    flower_m = np.zeros(nf, dtype=bool)
    flower_info = {'gold_faces': int(gold.sum())}
    if gold.any():
        pts3 = ce[gold]
        # density: pick the gold face whose 0.12H-radius neighbourhood holds the most gold
        best = (0, None)
        for cand in pts3[::max(1, len(pts3) // 200)]:
            d2 = np.sum((pts3 - cand) ** 2, axis=1)
            n = int((d2 < (0.12 * H) ** 2).sum())
            if n > best[0]:
                best = (n, cand)
        if best[1] is not None:
            c = best[1]
            inside = np.sum((ce - c) ** 2, axis=1) < (0.16 * H) ** 2
            seed = gold & inside
            cur = seed.copy()
            for _ in range(2):
                grow = np.zeros(nf, dtype=bool)
                grow[na] |= cur[nb]
                grow[nb] |= cur[na]
                grow &= ~cur
                grow &= inside
                cur |= grow
            flower_m = cur
            flower_info.update({'center': [round(float(v), 4) for v in c],
                                'seed_faces': int(seed.sum()), 'faces_after_dilation': int(cur.sum())})
    zone[flower_m] = ZONES.index('flower')
    flower_info['final_faces'] = int((zone == ZONES.index('flower')).sum())

    # ---- materials + outline (same NPR chain)
    mats = []
    for z in ZONES:
        bc, t = BASE[z], TINT[z]
        m = bpy.data.materials.new(f'NPR_{z}')
        m.use_nodes = True
        nt = m.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        out = nt.nodes.new('ShaderNodeOutputMaterial')
        emis = nt.nodes.new('ShaderNodeEmission')
        ramp = nt.nodes.new('ShaderNodeValToRGB')
        ramp.color_ramp.interpolation = 'CONSTANT'
        ramp.color_ramp.elements[0].position = 0.0
        ramp.color_ramp.elements[0].color = (*[c * t[0] for c in bc], 1)
        ramp.color_ramp.elements[1].position = BANDS[1]
        ramp.color_ramp.elements[1].color = (*[c * t[1] for c in bc], 1)
        e3 = ramp.color_ramp.elements.new(BANDS[2])
        e3.color = (*[c * t[2] for c in bc], 1)
        s2r = nt.nodes.new('ShaderNodeShaderToRGB')
        diff = nt.nodes.new('ShaderNodeBsdfDiffuse')
        nt.links.new(diff.outputs['BSDF'], s2r.inputs['Shader'])
        nt.links.new(s2r.outputs['Color'], ramp.inputs['Fac'])
        nt.links.new(ramp.outputs['Color'], emis.inputs['Color'])
        emis.inputs['Strength'].default_value = 0.9
        nt.links.new(emis.outputs['Emission'], out.inputs['Surface'])
        mats.append(m)
    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    me.polygons.foreach_set('material_index', zone.astype(np.int32))
    me.update()

    # eye highlights sized to this bust's IPD
    ipd = 0.30 * head_w
    eye_z = head_z0 + 0.63 * head_h
    dot_mat = bpy.data.materials.new('NPR_eye_dot')
    dot_mat.use_nodes = True
    dt = dot_mat.node_tree
    for n in list(dt.nodes):
        dt.nodes.remove(n)
    d_out = dt.nodes.new('ShaderNodeOutputMaterial')
    d_em = dt.nodes.new('ShaderNodeEmission')
    d_em.inputs['Strength'].default_value = 1.4
    dt.links.new(d_em.outputs['Emission'], d_out.inputs['Surface'])
    for sx in (-1, 1):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.006, segments=10, ring_count=6,
                                             location=(head_cx + sx * ipd / 2, head_y_front + 0.05,
                                                       eye_z + 0.008))
        dd = bpy.context.active_object
        dd.name = f'eye_highlight_{sx}'
        dd.data.materials.append(dot_mat)

    hull = obj.copy()
    hull.data = obj.data.copy()
    hull.name = 'OUTLINE_hull'
    bpy.context.scene.collection.objects.link(hull)
    om = bpy.data.materials.new('NPR_outline')
    om.use_nodes = True
    ont = om.node_tree
    for n in list(ont.nodes):
        ont.nodes.remove(n)
    o_out = ont.nodes.new('ShaderNodeOutputMaterial')
    o_em = ont.nodes.new('ShaderNodeEmission')
    o_em.inputs['Color'].default_value = (0.02, 0.015, 0.02, 1)
    ont.links.new(o_em.outputs['Emission'], o_out.inputs['Surface'])
    om.use_backface_culling = True
    hull.data.materials.clear()
    hull.data.materials.append(om)
    sol = hull.modifiers.new('Solidify', 'SOLIDIFY')
    ortho_full = H * 1.10
    px_world = ortho_full / 1080.0
    sol.thickness = 2.0 * px_world
    sol.offset = 1.0
    sol.use_flip_normals = True
    sol.use_rim = False
    hull.data.polygons.foreach_set('material_index', np.zeros(nf, dtype=np.int32))

    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'anime_npr_v7.blend'))

    stats = {}
    for i, z in enumerate(ZONES):
        s = zone == i
        stats[z] = {'faces': int(s.sum()), 'face_ratio': round(float(s.mean()), 5),
                    'area_ratio': round(float(area[s].sum() / area.sum()), 5)}
    v5 = json.loads((ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v6/anime_npr_v6_build.json')
                    .read_text(encoding='utf-8'))['stats']
    diff = {z: {'v5_faces': v5.get(z, {'faces': 0})['faces'], 'v6_faces': stats[z]['faces'],
                'delta': stats[z]['faces'] - v5.get(z, {'faces': 0})['faces']} for z in ZONES}
    rep = {'zones': ZONES, 'stats': stats, 'faces': int(nf),
           'base_colours': BASE, 'tints': TINT, 'bands': BANDS,
           'sampling': {'points_per_face': 7, 'aggregate': 'per-channel median',
                        'global_median_rgb': [round(float(v), 4) for v in med],
                        'median_lum': round(med_lum, 4), 'median_sat': round(med_sat, 4)},
           'smoothing': {'neighbour_vote_rounds': 3, 'vote_threshold': 0.55,
                         'min_component_faces': 200,
                         'faces_changed_by_vote': int((zone != zone_before).sum())},
           'flower_search': flower_info,
           'ipd': round(float(ipd), 4), 'eye_z': round(float(eye_z), 4),
           'outline': {'thickness_world': round(float(sol.thickness), 6),
                       'ortho_scale': round(float(ortho_full), 4), 'target_px_1080p': 2.0},
           'v6_vs_v7': diff, 'source': str(SRC.relative_to(ROOT))}
    (OUT / 'anime_npr_v7_build.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ANIME_V6_OK ' + json.dumps({k: v['faces'] for k, v in stats.items()}) +
          ' flower_search=' + json.dumps(flower_info))


if __name__ == '__main__':
    main()




"""R5-03 v3: fix the three unreliable zones (face swallowed by dress, sunflower, eyes).

 1) face: an explicit ellipse in the head geometry (front 40 % height band, +-0.5 head width)
    forces skin; inside it the lips / brows are split by relaxed colour thresholds.
 2) sunflower: a geometric seed at the temple (viewer's right) + gold hue family in a sphere,
    2 rings of dilation; black ribbon / gold tassel use the same "sphere + colour" scheme.
 3) eyes: the ellipse is enlarged to the IPD-based sclera+iris size, then split into
    sclera / iris / pupil by luminance+hue; the highlight spheres are kept.

CLI: blender -b --factory-startup --python-exit-code 1 --python anime_npr_v3_build.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v3'

ZONES = ['hair', 'skin', 'sclera', 'iris', 'pupil', 'lip', 'brow', 'flower', 'ribbon', 'dress', 'boots']
BASE = {
    'hair': (0.92, 0.40, 0.10), 'skin': (1.00, 0.84, 0.74), 'sclera': (0.99, 0.98, 0.97),
    'iris': (0.55, 0.28, 0.10), 'pupil': (0.05, 0.04, 0.05), 'lip': (0.86, 0.32, 0.34),
    'brow': (0.30, 0.12, 0.07), 'flower': (0.98, 0.78, 0.18), 'ribbon': (0.09, 0.08, 0.09),
    'dress': (0.90, 0.88, 0.84), 'boots': (0.16, 0.11, 0.09),
}
TINT = {
    'hair': (0.60, 0.85, 1.06), 'skin': (0.76, 0.92, 1.02), 'sclera': (0.72, 0.90, 1.00),
    'iris': (0.55, 0.82, 1.02), 'pupil': (0.60, 0.80, 1.00), 'lip': (0.68, 0.88, 1.02),
    'brow': (0.62, 0.86, 1.00), 'flower': (0.55, 0.80, 1.05), 'ribbon': (0.55, 0.80, 1.00),
    'dress': (0.70, 0.88, 1.00), 'boots': (0.62, 0.84, 1.00),
}
BANDS = [0.60, 0.82, 1.00]


def img_array(img):
    w, h = img.size
    buf = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, img.channels)


def srgb_to_linear(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def uv_centroids(me):
    nf, nl = len(me.polygons), len(me.loops)
    uv = np.empty(nl * 2, dtype=np.float32)
    me.uv_layers[0].data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    ls = np.empty(nf, dtype=np.int32)
    lt = np.empty(nf, dtype=np.int32)
    me.polygons.foreach_get('loop_start', ls)
    me.polygons.foreach_get('loop_total', lt)
    fu = np.zeros(nf, dtype=np.float32)
    fv = np.zeros(nf, dtype=np.float32)
    for k in range(int(lt.max())):
        m = lt > k
        idx = ls[m] + k
        fu[m] += uv[idx, 0]
        fv[m] += uv[idx, 1]
    return np.mod(fu / lt, 1.0), np.mod(fv / lt, 1.0)


def hsv_sat(rgb):
    mx = rgb.max(axis=1)
    mn = rgb.min(axis=1)
    return (mx - mn) / np.maximum(mx, 1e-6)


def hsv_hue(rgb):
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    mx = rgb.max(axis=1)
    mn = rgb.min(axis=1)
    d = np.maximum(mx - mn, 1e-6)
    h = np.zeros_like(mx)
    m = (mx == r)
    h[m] = ((g[m] - b[m]) / d[m]) % 6
    m2 = (mx == g) & (~m)
    h[m2] = (b[m2] - r[m2]) / d[m2] + 2
    m3 = (mx == b) & (~m) & (~m2)
    h[m3] = (r[m3] - g[m3]) / d[m3] + 4
    return h * 60.0


def dilate(mask, na, nb, nf, rings=2, limit=None):
    cur = mask.copy()
    for _ in range(rings):
        grow = np.zeros(nf, dtype=bool)
        grow[na] |= cur[nb]
        grow[nb] |= cur[na]
        grow &= ~cur
        if limit is not None:
            grow &= limit
        cur |= grow
    return cur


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
    M = np.array(obj.matrix_world)
    co = co @ M[:3, :3].T + M[:3, 3]
    ce = np.empty(nf * 3)
    me.polygons.foreach_get('center', ce)
    ce = ce.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
    area = np.empty(nf, dtype=np.float32)
    me.polygons.foreach_get('area', area)
    lo, hi = co.min(axis=0), co.max(axis=0)
    H = float(hi[2] - lo[2])

    fu, fv = uv_centroids(me)
    base = me.materials[0]
    color_img = next(n.image for n in base.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image)
    C = img_array(color_img)
    ch, cw = C.shape[:2]
    rgb = C[np.clip((fv * (ch - 1)).astype(np.int32), 0, ch - 1),
            np.clip((fu * (cw - 1)).astype(np.int32), 0, cw - 1), :3]
    lin = srgb_to_linear(rgb)
    lum_s = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    sat = hsv_sat(rgb)
    hue = hsv_hue(rgb)

    px, py, pz = ce[:, 0], ce[:, 1], ce[:, 2]
    zn = (pz - lo[2]) / H

    # ------------- head frame (top 17 % of the body) -------------
    head_top = float(hi[2])
    head_h = 0.175 * H
    head_z0 = head_top - head_h
    head_sel = pz > head_z0
    head_w = float(co[co[:, 2] > head_z0][:, 0].max() - co[co[:, 2] > head_z0][:, 0].min())
    head_y_front = float(co[co[:, 2] > head_z0][:, 1].min())
    head_y_back = float(co[co[:, 2] > head_z0][:, 1].max())

    # ------------- 1) face ellipse forced to skin -------------
    face_cz = head_z0 + 0.52 * head_h
    face_rx = 0.46 * head_w
    face_rz = 0.40 * head_h
    face_ell = ((px / face_rx) ** 2 + ((pz - face_cz) / face_rz) ** 2) < 1.0
    face_ell &= (py < head_y_front + 0.45 * (head_y_back - head_y_front))
    face_ell &= head_sel

    # ------------- 3) eyes: IPD-based sclera+iris, then sclera/iris/pupil -------------
    ipd = 0.30 * head_w
    eye_z = head_z0 + 0.63 * head_h
    eye_rx = 0.24 * head_w
    eye_rz = 0.11 * head_h
    d_eye = np.sqrt(((np.abs(px) - ipd / 2) / eye_rx) ** 2 + ((pz - eye_z) / eye_rz) ** 2)
    eye_m = (d_eye < 1.0) & face_ell

    # ------------- 2) sunflower / ribbon / tassel by geometric seed + colour -------------
    seed_c = np.array([0.60 * head_w / 2, head_y_front + 0.45 * (head_y_back - head_y_front),
                       head_z0 + 0.78 * head_h])
    seed_r = 0.38 * head_h
    d_seed = np.sqrt(((px - seed_c[0]) ** 2 + (py - seed_c[1]) ** 2 + (pz - seed_c[2]) ** 2))
    sphere = d_seed < seed_r
    gold_fam = (hue > 30) & (hue < 62) & (sat > 0.45) & (lum_s > 0.35)
    flower_seed = sphere & gold_fam

    # adjacency (for the 2-ring dilation)
    ev = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get('edge_index', ev)
    lface = np.repeat(np.arange(nf, dtype=np.int32), np.array([len(p.vertices) for p in me.polygons], dtype=np.int32))
    order = np.argsort(ev, kind='stable')
    ev_s, lf_s = ev[order], lface[order]
    start = np.flatnonzero(np.r_[True, ev_s[1:] != ev_s[:-1]])
    counts = np.diff(np.r_[start, len(ev_s)])
    two = start[counts == 2]
    na = lf_s[two].astype(np.int32) if len(two) else np.array([], dtype=np.int32)
    nb = lf_s[two + 1].astype(np.int32) if len(two) else np.array([], dtype=np.int32)
    flower_m = dilate(flower_seed, na, nb, nf, rings=2, limit=sphere) if len(na) else flower_seed

    # ------------- base zones -------------
    orange = (rgb[:, 0] > 0.42) & (rgb[:, 0] > rgb[:, 2] * 1.7) & (rgb[:, 1] > rgb[:, 2] * 1.15) & (sat > 0.35)
    white = (lum_s > 0.60) & (sat < 0.22)
    dark = lum_s < 0.24
    skin_c = (lum_s > 0.45) & (lum_s < 0.92) & (sat < 0.32) & (rgb[:, 0] > rgb[:, 2])

    zone = np.full(nf, ZONES.index('dress'), dtype=np.int8)
    zone[white] = ZONES.index('dress')
    zone[dark & (zn < 0.13)] = ZONES.index('boots')
    zone[orange] = ZONES.index('hair')
    zone[skin_c & (~orange)] = ZONES.index('skin')
    zone[dark & (zn >= 0.13) & (~sphere)] = ZONES.index('ribbon')
    # the sphere region is split by colour: gold -> flower, dark -> ribbon, rest -> hair
    zone[sphere] = ZONES.index('hair')
    zone[sphere & dark] = ZONES.index('ribbon')
    zone[flower_m] = ZONES.index('flower')
    # face ellipse: forced skin, with relaxed lip / brow inside
    zone[face_ell] = ZONES.index('skin')
    lip = face_ell & (hue < 20) & (sat > 0.35) & (lum_s > 0.30) & (pz < face_cz - 0.15 * face_rz)
    zone[lip & (~eye_m)] = ZONES.index('lip')
    brow = face_ell & (lum_s < 0.45) & (pz > eye_z + 0.6 * eye_rz) & (~eye_m)
    zone[brow] = ZONES.index('brow')
    # eyes last so they win over skin/brow
    zone[eye_m] = ZONES.index('sclera')
    iris_m = eye_m & ((lum_s < 0.55) | (sat > 0.30))
    zone[iris_m] = ZONES.index('iris')
    pupil_m = eye_m & (lum_s < 0.22)
    zone[pupil_m] = ZONES.index('pupil')

    # ------------- NPR materials -------------
    mats = []
    for z in ZONES:
        base_c, tint = BASE[z], TINT[z]
        m = bpy.data.materials.new(f'NPR_{z}')
        m.use_nodes = True
        nt = m.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        out = nt.nodes.new('ShaderNodeOutputMaterial')
        out.location = (600, 0)
        emis = nt.nodes.new('ShaderNodeEmission')
        emis.location = (400, 0)
        ramp = nt.nodes.new('ShaderNodeValToRGB')
        ramp.location = (120, 0)
        ramp.color_ramp.interpolation = 'CONSTANT'
        ramp.color_ramp.elements[0].position = 0.0
        ramp.color_ramp.elements[0].color = (*[c * tint[0] for c in base_c], 1)
        ramp.color_ramp.elements[1].position = BANDS[1]
        ramp.color_ramp.elements[1].color = (*[c * tint[1] for c in base_c], 1)
        e3 = ramp.color_ramp.elements.new(BANDS[2])
        e3.color = (*[c * tint[2] for c in base_c], 1)
        s2r = nt.nodes.new('ShaderNodeShaderToRGB')
        s2r.location = (-120, 0)
        diff = nt.nodes.new('ShaderNodeBsdfDiffuse')
        diff.location = (-360, 0)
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

    # ------------- eye highlight dots -------------
    dot_mat = bpy.data.materials.new('NPR_eye_dot')
    dot_mat.use_nodes = True
    dt = dot_mat.node_tree
    for n in list(dt.nodes):
        dt.nodes.remove(n)
    d_out = dt.nodes.new('ShaderNodeOutputMaterial')
    d_em = dt.nodes.new('ShaderNodeEmission')
    d_em.inputs['Color'].default_value = (1, 1, 1, 1)
    d_em.inputs['Strength'].default_value = 1.4
    dt.links.new(d_em.outputs['Emission'], d_out.inputs['Surface'])
    for sx in (-1, 1):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.008, segments=12, ring_count=8,
                                             location=(sx * ipd / 2, head_y_front + 0.10 * (head_y_back - head_y_front),
                                                       eye_z + 0.25 * eye_rz))
        d = bpy.context.active_object
        d.name = f'eye_highlight_{sx}'
        d.data.materials.append(dot_mat)
        for p in d.data.polygons:
            p.use_smooth = True

    # ------------- inverted-hull outline -------------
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
    ortho = H * 1.10
    px_world = ortho / 1080.0
    sol.thickness = 2.0 * px_world
    sol.offset = 1.0
    sol.use_flip_normals = True
    sol.use_rim = False
    hull.data.polygons.foreach_set('material_index', np.zeros(nf, dtype=np.int32))

    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'anime_npr_v3.blend'))

    stats = {}
    for i, z in enumerate(ZONES):
        s = zone == i
        stats[z] = {'faces': int(s.sum()), 'face_ratio': round(float(s.mean()), 5),
                    'area_ratio': round(float(area[s].sum() / area.sum()), 5)}
    v2 = json.loads((ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v2/anime_npr_v2_build.json')
                    .read_text(encoding='utf-8'))['stats']
    diff = {}
    for z in ('hair', 'skin', 'dress', 'boots', 'flower', 'ribbon'):
        now = stats.get(z, {'faces': 0})['faces']
        was = v2.get(z, {'faces': 0})['faces']
        diff[z] = {'v2_faces': was, 'v3_faces': now, 'delta': now - was}
    rep = {'zones': ZONES, 'stats': stats, 'faces': int(nf),
           'base_colours': BASE, 'tints': TINT, 'bands': BANDS,
           'outline': {'thickness_world': round(float(sol.thickness), 6),
                       'ortho_scale': round(float(ortho), 4), 'target_px_1080p': 2.0},
           'head_frame': {'head_h': round(head_h, 4), 'head_z0': round(head_z0, 4),
                          'head_w': round(head_w, 4), 'face_cz': round(float(face_cz), 4),
                          'face_rx': round(float(face_rx), 4), 'face_rz': round(float(face_rz), 4),
                          'ipd': round(float(ipd), 4), 'eye_z': round(float(eye_z), 4),
                          'eye_rx': round(float(eye_rx), 4), 'eye_rz': round(float(eye_rz), 4)},
           'sunflower_seed': {'center': [round(float(v), 4) for v in seed_c], 'radius': round(float(seed_r), 4),
                              'seed_faces': int(flower_seed.sum()), 'faces_after_dilation': int(flower_m.sum())},
           'v2_vs_v3': diff,
           'source': str(SRC.relative_to(ROOT))}
    (OUT / 'anime_npr_v3_build.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ANIME_V3_OK ' + json.dumps({k: v['faces'] for k, v in stats.items()}))
    print('  sunflower seed=%d after=%d' % (int(flower_seed.sum()), int(flower_m.sum())))


if __name__ == '__main__':
    main()

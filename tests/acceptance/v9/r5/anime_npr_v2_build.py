"""R5-03 v2 anime NPR: textured anime body -> colour+height zones, 3-band toon, outline.

Source has 1 UV layer and a 2048^2 diffuse (verified), so zones CAN come from texture colour
(unlike the previous head asset).

Zones: hair / skin / eye / ornament (sunflower+ribbon+tassel) / dress / boots.

CLI: blender -b --factory-startup --python-exit-code 1 --python anime_npr_v2_build.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v2'

ZONES = ['hair', 'skin', 'eye', 'flower', 'ribbon', 'dress', 'boots']
BASE = {
    'hair': (0.92, 0.40, 0.10), 'skin': (1.00, 0.86, 0.76), 'eye': (1.00, 0.99, 0.98),
    'flower': (0.98, 0.78, 0.18), 'ribbon': (0.09, 0.08, 0.09), 'dress': (0.90, 0.88, 0.84),
    'boots': (0.16, 0.11, 0.09),
}
TINT = {
    'hair': (0.60, 0.85, 1.06), 'skin': (0.76, 0.92, 1.02), 'eye': (0.55, 0.82, 1.00),
    'flower': (0.55, 0.80, 1.05), 'ribbon': (0.55, 0.80, 1.00), 'dress': (0.70, 0.88, 1.00),
    'boots': (0.62, 0.84, 1.00),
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


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(SRC))
    obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = obj.data
    nf = len(me.polygons)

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
    lum = lin @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    mx, mn = lin.max(axis=1), lin.min(axis=1)
    sat = (mx - mn) / np.maximum(mx, 1e-6)

    px, py, pz = ce[:, 0], ce[:, 1], ce[:, 2]
    zn = (pz - lo[2]) / H

    # thresholds are in sRGB space (intuitive 0-1); the linear values are only used for shading
    lum_s = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    orange = (rgb[:, 0] > 0.42) & (rgb[:, 0] > rgb[:, 2] * 1.7) & (rgb[:, 1] > rgb[:, 2] * 1.15) & (sat > 0.35)
    white = (lum_s > 0.60) & (sat < 0.22)
    dark = lum_s < 0.24
    gold = (rgb[:, 0] > 0.55) & (rgb[:, 1] > 0.40) & (rgb[:, 2] < 0.35) & (sat > 0.40) & (~dark) & (~orange)
    skin_c = (lum_s > 0.45) & (lum_s < 0.92) & (sat < 0.32) & (rgb[:, 0] > rgb[:, 2]) & (~white) & (~orange)

    zone = np.full(nf, ZONES.index('dress'), dtype=np.int8)
    zone[white] = ZONES.index('dress')
    zone[dark & (zn < 0.13)] = ZONES.index('boots')      # boots win at the very bottom
    zone[orange] = ZONES.index('hair')                   # orange is distinctive over the whole body
    zone[skin_c & (~orange)] = ZONES.index('skin')
    zone[gold] = ZONES.index('flower')
    zone[dark & (zn >= 0.13)] = ZONES.index('ribbon')  # corset / bows / black skirt panels
    # eyes: two ellipses on the face (front, head band)
    ey = 0.885
    d_eye = np.sqrt(((np.abs(px) - 0.055) / 0.030) ** 2 + ((zn - ey) / 0.014) ** 2)
    zone[(d_eye < 1.0) & (py < 0.0)] = ZONES.index('eye')

    # ---------------- NPR materials ----------------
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

    # ---------------- eye highlight dots (deterministic geometry) ----------------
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

    eye_z = lo[2] + ey * H
    for sx in (-1, 1):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.012, segments=12, ring_count=8,
                                             location=(sx * 0.045, float(lo[1]) + 0.26 * (hi[1] - lo[1]), eye_z + 0.012))
        d = bpy.context.active_object
        d.name = f'eye_highlight_{sx}'
        d.data.materials.append(dot_mat)
        for p in d.data.polygons:
            p.use_smooth = True

    # ---------------- inverted-hull outline ----------------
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

    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'anime_npr_v2.blend'))

    stats = {}
    for i, z in enumerate(ZONES):
        s = zone == i
        stats[z] = {'faces': int(s.sum()), 'face_ratio': round(float(s.mean()), 5),
                    'area_ratio': round(float(area[s].sum() / area.sum()), 5)}
    rep = {'zones': ZONES, 'stats': stats, 'faces': int(nf),
           'base_colours': BASE, 'tints': TINT, 'bands': BANDS,
           'outline': {'thickness_world': round(float(sol.thickness), 6),
                       'ortho_scale': round(float(ortho), 4), 'px_world': round(float(px_world), 7),
                       'target_px_1080p': 2.0},
           'eye_dots': {'radius': 0.012, 'z': round(float(eye_z), 4),
                        'y': round(float(lo[1] + 0.26 * (hi[1] - lo[1])), 4)},
           'source': str(SRC.relative_to(ROOT)),
           'asset': {'uv_layers': len(me.uv_layers), 'images': [[i.name, list(i.size)] for i in bpy.data.images if i.size[0] > 0],
                     'bbox': [[round(float(v), 3) for v in lo], [round(float(v), 3) for v in hi]]}}
    (OUT / 'anime_npr_v2_build.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ANIME_V2_OK ' + json.dumps({k: v['faces'] for k, v in stats.items()}) +
          ' outline=%.6f px_world=%.7f' % (sol.thickness, px_world))


if __name__ == '__main__':
    main()




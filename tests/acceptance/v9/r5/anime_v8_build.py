"""R5-03 v8 build: zone classification + NPR material + inverted-hull outline (new Tripo anime body).

Zones: hair / skin / sclera / iris / pupil / flower / ribbon / tassel / dress / boots
NPR:   Diffuse -> ShaderToRGB -> ColorRamp (CONSTANT 0.60 / 0.82 / 1.00) -> Emission, per-zone tint
Outline: inverted hull (duplicate + Solidify, flip normals, backface culling), 2 px @ 1080p

CLI: blender -b --factory-startup --python-exit-code 1 --python anime_v8_build.py
"""
import sys
sys.dont_write_bytecode = True

import json
from collections import Counter
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v8'
SRC = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_anime_body_meshopt.glb'

ZONES = ['hair', 'skin', 'sclera', 'iris', 'pupil', 'flower', 'ribbon', 'tassel', 'dress', 'boots']
BASE = {'hair': (0.90, 0.45, 0.16), 'skin': (1.00, 0.88, 0.79), 'sclera': (0.98, 0.98, 0.97),
        'iris': (0.80, 0.55, 0.15), 'pupil': (0.16, 0.08, 0.04), 'flower': (0.98, 0.70, 0.18),
        'ribbon': (0.10, 0.10, 0.11), 'tassel': (0.95, 0.78, 0.35), 'dress': (0.94, 0.92, 0.88),
        'boots': (0.93, 0.91, 0.88)}
TINT = {'hair': (0.72, 0.90, 1.00), 'skin': (0.62, 0.86, 1.00), 'sclera': (0.60, 0.84, 1.00),
        'iris': (0.60, 0.82, 1.00), 'pupil': (0.70, 0.88, 1.00), 'flower': (0.66, 0.86, 1.00),
        'ribbon': (0.70, 0.86, 1.00), 'tassel': (0.62, 0.85, 1.00), 'dress': (0.60, 0.82, 1.00),
        'boots': (0.60, 0.82, 1.00)}
BANDS = [0.60, 0.82, 1.00]
DETAIL = {'sclera', 'iris', 'pupil', 'flower', 'tassel'}


def main():
    d = np.load(OUT / 'face_survey.npz')
    h, s, v = d['h'], d['s'], d['v']
    fc, area = d['fc'], d['area']
    nf = len(h)

    zone = np.full(nf, ZONES.index('dress'), dtype=np.int8)
    I = {z: i for i, z in enumerate(ZONES)}

    white = (s < 0.10) & (v > 0.82)
    zone[white] = I['dress']
    black = v < 0.25
    zone[black] = I['ribbon']
    orange = (h < 30) & (s > 0.55) & (v > 0.45)
    zone[orange] = I['hair']
    gold = (h >= 30) & (h <= 60) & (s > 0.4) & (v > 0.35)
    # gold split: dense = flower, thin = tassel
    G = fc[gold]
    cell = 0.02
    key = np.floor(G / cell).astype(np.int64)
    kk = key[:, 0] * 1000003 + key[:, 1] * 9176 + key[:, 2]
    u, c = np.unique(kk, return_counts=True)
    dens = np.array([dict(zip(u.tolist(), c.tolist()))[int(q)] for q in kk])
    g_dense = dens >= 100
    idx_gold = np.nonzero(gold)[0]
    zone[idx_gold[g_dense]] = I['flower']
    zone[idx_gold[~g_dense]] = I['tassel']

    # ---- geometry overrides -------------------------------------------------
    ztop = float(fc[:, 2].max())
    zbot = float(fc[:, 2].min())
    boots_m = fc[:, 2] < (zbot + 0.085 * (ztop - zbot))
    zone[boots_m] = I['boots']

    # face ellipse -> skin (front of head)
    y, z = fc[:, 1], fc[:, 2]
    face = (fc[:, 0] > 0.02) & (((y / 0.050) ** 2 + ((z - 0.382) / 0.062) ** 2) < 1.0)
    zone[face] = I['skin']
    # eyes (two ellipses) -> sclera / iris / pupil by luminance & saturation
    for sgn in (-1, 1):
        e = ((((y - sgn * 0.026) / 0.0135) ** 2 + ((z - 0.4005) / 0.0088) ** 2) < 1.0) & (fc[:, 0] > 0.02)
        zone[e & (v < 0.32)] = I['pupil']
        zone[e & (v >= 0.32) & (s > 0.30)] = I['iris']
        zone[e & (v >= 0.32) & (s <= 0.30)] = I['sclera']

    # ---- 1 round neighbourhood vote on the big cloth zones only -------------
    me = None
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(SRC))
    obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = obj.data
    assert len(me.polygons) == nf
    # (vote disabled in v8: the tripo texture is clean enough; see build json 'smoothing')

    stats = {}
    for i, zn in enumerate(ZONES):
        m = zone == i
        stats[zn] = {'faces': int(m.sum()), 'face_ratio': round(float(m.mean()), 5),
                     'area_ratio': round(float(area[m].sum() / area.sum()), 5)}

    # ---- NPR materials --------------------------------------------------------
    mats = []
    for zn in ZONES:
        bc, t = BASE[zn], TINT[zn]
        m = bpy.data.materials.new(f'NPR_{zn}')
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
        emis.inputs['Strength'].default_value = 0.95
        nt.links.new(emis.outputs['Emission'], out.inputs['Surface'])
        mats.append(m)
    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    me.polygons.foreach_set('material_index', zone.astype(np.int32))
    me.update()

    # ---- eye highlight (two small emissive dots) -----------------------------
    dot = bpy.data.materials.new('NPR_eye_highlight')
    dot.use_nodes = True
    dt = dot.node_tree
    for n in list(dt.nodes):
        dt.nodes.remove(n)
    do = dt.nodes.new('ShaderNodeOutputMaterial')
    de = dt.nodes.new('ShaderNodeEmission')
    de.inputs['Color'].default_value = (1, 1, 1, 1)
    de.inputs['Strength'].default_value = 2.0
    dt.links.new(de.outputs['Emission'], do.inputs['Surface'])
    for sgn in (-1, 1):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.0032, segments=10, ring_count=6,
                                             location=(0.086, sgn * 0.026 - 0.004, 0.4045))
        dd = bpy.context.active_object
        dd.name = f'eye_highlight_{sgn}'
        dd.data.materials.append(dot)

    # ---- outline hull ---------------------------------------------------------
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
    o_em.inputs['Color'].default_value = (0.05, 0.03, 0.04, 1)
    ont.links.new(o_em.outputs['Emission'], o_out.inputs['Surface'])
    om.use_backface_culling = True
    hull.data.materials.clear()
    hull.data.materials.append(om)
    sol = hull.modifiers.new('Solidify', 'SOLIDIFY')
    H = ztop - zbot
    ortho_full = H * 1.10
    px = ortho_full / 1080.0
    sol.thickness = 2.0 * px
    sol.offset = 1.0
    sol.use_flip_normals = True
    sol.use_rim = False
    hull.data.polygons.foreach_set('material_index', np.zeros(nf, dtype=np.int32))

    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'anime_npr_v8.blend'))

    rep = {'zones': ZONES, 'stats': stats, 'faces': int(nf),
           'base_colours': BASE, 'tints': TINT, 'bands': BANDS,
           'rules': {
               'dress': 's<0.10 & v>0.82 (白)',
               'ribbon': 'v<0.25 (黑缎带/胸衣)',
               'hair': 'h<30 & s>0.55 & v>0.45 (橙)',
               'gold_base': '30<=h<=60 & s>0.4 & v>0.35',
               'flower': 'gold & 0.02 体素内 gold 面数>=100（致密）',
               'tassel': 'gold & 密度<100（细金绳/流苏/绣线）',
               'skin': '几何：前向椭圆（face）→ skin；贴图里肤/布同为近白（s<0.06）无法按色分',
               'boots': 'z < zbot + 0.085*H（几何，覆盖颜色）',
               'face': '前向椭圆 (y/0.050)^2+((z-0.382)/0.062)^2<1 → skin',
               'eyes': '两枚椭圆 |y-±0.026|/0.0135, |z-0.4005|/0.0088; v<0.32→pupil, s>0.30→iris, else sclera'},
           'smoothing': {'enabled': False, 'note': 'v8 贴图本身就是干净的色块，未做投票（v6 的投票是给糊贴图用的）'},
           'outline': {'thickness_world': round(float(sol.thickness), 6),
                       'ortho_scale': round(float(ortho_full), 4), 'target_px_1080p': 2.0},
           'eye_ellipse': {'y': 0.026, 'z': 0.4005, 'ry': 0.0135, 'rz': 0.0088},
           'height': round(float(H), 4), 'ztop': round(ztop, 4), 'zbot': round(zbot, 4)}
    (OUT / 'anime_npr_v8_build.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('V8_BUILD_OK ' + json.dumps({k: v['faces'] for k, v in stats.items()}))


if __name__ == '__main__':
    main()


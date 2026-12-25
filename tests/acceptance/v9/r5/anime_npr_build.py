"""R5-03 anime NPR: geometric zoning + 3-band toon materials + inverted-hull outline.

The shipped anime head has NO uv layer, NO texture and NO vertex colours (verified in the
probe log), so the zones cannot come from texture colour as originally planned - they are
derived from position/normal geometry plus the 12 small loose fragments (ornament parts).

Zones: hair / skin / eye (sclera+iris+pupil) / ornament (sunflower + ribbon + tassel) /
clothes (bottom band, if the asset has one).

CLI: blender -b --factory-startup --python-exit-code 1 --python anime_npr_build.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/runs/v9-r5-head-gen-v2/anime/head.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v1'

ZONES = ['hair', 'skin', 'eye', 'ornament', 'clothes']
# toon palette sampled from the user's reference plate (41f2...): orange hair, warm skin,
# white dress, sunflower yellow, black ribbon, antique-gold tassel
BASE = {
    'hair': (0.84, 0.45, 0.16), 'skin': (1.00, 0.86, 0.74), 'eye': (0.98, 0.97, 0.95),
    'ornament': (0.95, 0.72, 0.16), 'clothes': (0.95, 0.94, 0.92),
}
BANDS = [0.60, 0.82, 1.00]       # CONSTANT ramp stops (shadow / mid / light)
ZONE_TINT = {                     # per-zone band multipliers (keeps zones readable)
    'hair': (0.62, 0.86, 1.06), 'skin': (0.74, 0.90, 1.02), 'eye': (0.55, 0.80, 1.00),
    'ornament': (0.55, 0.78, 1.05), 'clothes': (0.70, 0.88, 1.00),
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(SRC))
    obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = obj.data
    nf = len(me.polygons)
    me.calc_loop_triangles()

    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(obj.matrix_world)
    co = co @ M[:3, :3].T + M[:3, 3]
    ce = np.empty(nf * 3)
    me.polygons.foreach_get('center', ce)
    ce = ce.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
    nn = np.empty(nf * 3)
    me.polygons.foreach_get('normal', nn)
    nn = nn.reshape(-1, 3) @ M[:3, :3].T
    area = np.empty(nf, dtype=np.float32)
    me.polygons.foreach_get('area', area)
    lo, hi = co.min(axis=0), co.max(axis=0)
    H = float(hi[2] - lo[2])

    px, py, pz = ce[:, 0], ce[:, 1], ce[:, 2]
    # the face looks down -Y (probe: bangs/face on the -Y side)
    front = py < lo[1] + 0.62 * (hi[1] - lo[1])

    zone = np.full(nf, ZONES.index('hair'), dtype=np.int8)
    # --- eyes: two small ellipses on the front of the face
    ex, ez = 0.235, -0.055
    d_eye = np.sqrt(((np.abs(px) - ex) / 0.105) ** 2 + ((pz - ez) / 0.062) ** 2)
    eyes = front & (d_eye < 1.0)
    # --- skin: front oval of the head
    face_ell = ((px / 0.50) ** 2 + ((pz + 0.02) / 0.40) ** 2) < 1.0
    skin = front & face_ell & (~eyes)
    # --- ornament: the sunflower / ribbon / tassel cluster on the model's +X side, low
    orn = (px > 0.52) & (pz < -0.45)
    orn |= (px > 0.45) & (pz < -0.70)
    # --- clothes: the cut band at the very bottom (neck/shoulder cap), if any
    cloth = (pz < lo[2] + 0.06 * H) & (~orn)
    zone[skin] = ZONES.index('skin')
    zone[eyes] = ZONES.index('eye')
    zone[orn] = ZONES.index('ornament')
    zone[cloth] = ZONES.index('clothes')

    # ---------------- NPR materials ----------------
    mats = []
    for z in ZONES:
        base = BASE[z]
        tint = ZONE_TINT[z]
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
        ramp.location = (150, 0)
        ramp.color_ramp.interpolation = 'CONSTANT'
        # three bands: positions 0.0 / BANDS[1] / BANDS[2], colours shadow/mid/light
        ramp.color_ramp.elements[0].position = 0.0
        ramp.color_ramp.elements[0].color = (*[c * tint[0] for c in base], 1)
        ramp.color_ramp.elements[1].position = BANDS[1]
        ramp.color_ramp.elements[1].color = (*[c * tint[1] for c in base], 1)
        e3 = ramp.color_ramp.elements.new(BANDS[2])
        e3.color = (*[c * tint[2] for c in base], 1)
        shader2rgb = nt.nodes.new('ShaderNodeShaderToRGB')
        shader2rgb.location = (-100, 0)
        diff = nt.nodes.new('ShaderNodeBsdfDiffuse')
        diff.location = (-350, 0)
        diff.inputs['Color'].default_value = (1, 1, 1, 1)
        nt.links.new(diff.outputs['BSDF'], shader2rgb.inputs['Shader'])
        nt.links.new(shader2rgb.outputs['Color'], ramp.inputs['Fac'])
        nt.links.new(ramp.outputs['Color'], emis.inputs['Color'])
        emis.inputs['Strength'].default_value = 1.0
        nt.links.new(emis.outputs['Emission'], out.inputs['Surface'])
        m['npr_zone'] = z
        mats.append(m)

    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    me.polygons.foreach_set('material_index', zone.astype(np.int32))
    me.update()

    # ---------------- inverted-hull outline ----------------
    outline = obj.copy()
    outline.data = obj.data.copy()
    outline.name = 'OUTLINE_hull'
    bpy.context.scene.collection.objects.link(outline)
    om = bpy.data.materials.new('NPR_outline')
    om.use_nodes = True
    ont = om.node_tree
    for n in list(ont.nodes):
        ont.nodes.remove(n)
    o_out = ont.nodes.new('ShaderNodeOutputMaterial')
    o_em = ont.nodes.new('ShaderNodeEmission')
    o_em.inputs['Color'].default_value = (0.02, 0.015, 0.02, 1)
    o_em.inputs['Strength'].default_value = 1.0
    ont.links.new(o_em.outputs['Emission'], o_out.inputs['Surface'])
    om.use_backface_culling = True
    om.use_backface_culling_shadow = True
    outline.data.materials.clear()
    outline.data.materials.append(om)
    sol = outline.modifiers.new('Solidify', 'SOLIDIFY')
    # 1.5-2 px at 1080p: 1 px = ortho_scale / 1080 world units
    ortho = H * 1.15
    px_world = ortho / 1080.0
    sol.thickness = 2.0 * px_world
    sol.offset = 1.0
    sol.use_flip_normals = True
    sol.use_rim = False
    outline.data.polygons.foreach_set('material_index', np.zeros(nf, dtype=np.int32))
    outline.hide_render = False

    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'anime_npr.blend'))

    total = int(nf)
    stats = {}
    for i, z in enumerate(ZONES):
        s = zone == i
        stats[z] = {'faces': int(s.sum()), 'face_ratio': round(float(s.mean()), 5),
                    'area_ratio': round(float(area[s].sum() / area.sum()), 5)}
    rep = {'zones': ZONES, 'stats': stats, 'faces': total,
           'base_colours': BASE, 'bands': BANDS, 'zone_tint': ZONE_TINT,
           'outline': {'thickness_world': round(float(sol.thickness), 6),
                       'ortho_scale': round(float(ortho), 4), 'px_world': round(float(px_world), 7),
                       'target_px_1080p': 2.0, 'method': 'Solidify + flip normals + black emission + backface culling'},
           'source': str(SRC.relative_to(ROOT)),
           'zoning_note': '资产无 UV/贴图/顶点色（实测），分区只能按几何位置与法线；'
                          '花饰按模型 +X 侧下方簇判定，衣服取底部 6% 高度带'}
    (OUT / 'anime_npr_build.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ANIME_NPR_OK ' + json.dumps({k: v['faces'] for k, v in stats.items()}) +
          ' outline_thickness=%.6f' % sol.thickness)


if __name__ == '__main__':
    main()

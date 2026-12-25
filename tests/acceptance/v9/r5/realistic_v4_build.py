"""R5-02 v3 build: six-class zone split + per-class PBR on tripo realistic body & head.

Classes (six): 皮肤 / 针织(开衫+衬衫) / 牛仔(短裙) / 皮革(靴) / 金属(腰带扣) / 眼镜(头部镜框+镜片)
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
V3 = ROOT / 'tests/acceptance/runs/v9-r5-realistic-materials-v3'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-realistic-materials-v4'
SRC = {'body': ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_realistic_body_meshopt.glb',
       'head': ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head_meshopt.glb'}

BODY_ZONES = ['skin', 'knit_cardigan', 'knit_shirt', 'denim', 'leather_boots', 'metal_buckle', 'tights', 'hair', 'other']
HEAD_ZONES = ['skin', 'hair', 'glasses_frame', 'glasses_lens', 'eye', 'other']


def classify_body(d):
    h, s, v, fc = d['h'], d['s'], d['v'], d['fc']
    nf = len(h)
    zone = np.full(nf, BODY_ZONES.index('other'), dtype=np.int8)
    z = fc[:, 2]
    H = float(z.max() - z.min())
    zb = float(z.min())

    blue = (h > 200) & (h < 270) & (s > 0.08) & (v < 0.5)
    white = (s < 0.12) & (v > 0.62)
    burg = ((h > 330) | (h < 8)) & (s > 0.30) & (v > 0.12)
    skin = (h >= 8) & (h < 35) & (s >= 0.10) & (s < 0.40) & (v > 0.58)
    brown = (h >= 5) & (h < 45) & (s > 0.20) & (v <= 0.58)

    zone[blue] = BODY_ZONES.index('denim')
    zone[white] = BODY_ZONES.index('knit_shirt')
    zone[burg] = BODY_ZONES.index('knit_cardigan')
    zone[skin] = BODY_ZONES.index('skin')
    zone[brown] = BODY_ZONES.index('tights')

    boots = z < (zb + 0.085 * H)
    zone[boots] = BODY_ZONES.index('leather_boots')
    hair_z = z > (zb + 0.80 * H)
    zone[hair_z & brown] = BODY_ZONES.index('hair')
    # metal belt buckle: reference plate 8b7d6bcd (BELT BUCKLE: METALLIC HARDWARE)
    buckle = (fc[:, 0] > 0.045) & (fc[:, 1] > -0.02) & (fc[:, 1] < 0.04) & (fc[:, 2] > 0.08) & (fc[:, 2] < 0.12) & (fc[:, 0] > 0.062)
    zone[buckle] = BODY_ZONES.index('metal_buckle')
    return zone


def classify_head(d):
    h, s, v, fc = d['h'], d['s'], d['v'], d['fc']
    nf = len(h)
    zone = np.full(nf, HEAD_ZONES.index('other'), dtype=np.int8)
    z, y = fc[:, 2], fc[:, 1]
    skin = (h >= 8) & (h < 45) & (s >= 0.08) & (s < 0.45) & (v > 0.55)
    hair = (h >= 5) & (h < 50) & (s >= 0.15) & (v <= 0.60)
    zone[skin] = HEAD_ZONES.index('skin')
    zone[hair] = HEAD_ZONES.index('hair')
    # glasses: dark frame + clear lens band in front of the eyes
    frame = (v < 0.22) & (z > 0.34) & (z < 0.47) & (fc[:, 0] > 0.02)
    lens = (s < 0.12) & (v > 0.45) & (z > 0.355) & (z < 0.455) & (fc[:, 0] > 0.05) & (np.abs(y) < 0.11)
    zone[frame] = HEAD_ZONES.index('glasses_frame')
    zone[lens] = HEAD_ZONES.index('glasses_lens')
    eye = (z > 0.36) & (z < 0.46) & (np.abs(y) < 0.09) & (h >= 10) & (h < 50) & (s > 0.35) & (v < 0.5) & ~frame
    zone[eye] = HEAD_ZONES.index('eye')
    return zone


def make_materials(tag, zones, orig):
    """copy the original glTF material (Color/ORM/Normal) per zone, then apply class overrides"""
    out = {}
    for zn in zones:
        m = orig.copy()
        m.name = f'{tag}_{zn}'
        b = next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if b is None:
            out[zn] = m
            continue
        if zn == 'knit_cardigan':
            b.inputs['Sheen Weight'].default_value = 0.35
            b.inputs['Sheen Roughness'].default_value = 0.4
        elif zn == 'knit_shirt':
            b.inputs['Sheen Weight'].default_value = 0.25
        elif zn == 'denim':
            b.inputs['Anisotropic'].default_value = 0.6
        elif zn == 'leather_boots':
            b.inputs['Coat Weight'].default_value = 0.1
        elif zn == 'glasses_lens':
            b.inputs['Transmission Weight'].default_value = 1.0
            b.inputs['IOR'].default_value = 1.5
            b.inputs['Roughness'].default_value = 0.05
        elif zn == 'metal_buckle':
            for l in list(b.inputs['Base Color'].links): m.node_tree.links.remove(l)
            for l in list(b.inputs['Metallic'].links): m.node_tree.links.remove(l)
            for l in list(b.inputs['Roughness'].links): m.node_tree.links.remove(l)
            b.inputs['Base Color'].default_value = (0.62, 0.64, 0.68, 1)
            b.inputs['Metallic'].default_value = 1.0
            b.inputs['Roughness'].default_value = 0.25
        elif zn == 'glasses_frame':
            b.inputs['Roughness'].default_value = 0.25
        elif zn == 'skin':
            b.inputs['Subsurface Weight'].default_value = 0.05
        out[zn] = m
    return out


def main():
    rep = {}
    for tag, src, zones in (('body', SRC['body'], BODY_ZONES), ('head', SRC['head'], HEAD_ZONES)):
        d = np.load(V3 / f'face_{tag}.npz')
        nf = len(d['h'])
        zone = classify_body(d) if tag == 'body' else classify_head(d)

        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(src))
        obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
        me = obj.data
        assert len(me.polygons) == nf
        orig = me.materials[0]
        mats = make_materials(tag, zones, orig)
        me.materials.clear()
        for zn in zones:
            me.materials.append(mats[zn])
        me.polygons.foreach_set('material_index', zone.astype(np.int32))
        me.update()

        stats = {}
        area = d['area']
        for i, zn in enumerate(zones):
            msk = zone == i
            stats[zn] = {'faces': int(msk.sum()), 'face_ratio': round(float(msk.mean()), 5),
                         'area_ratio': round(float(area[msk].sum() / area.sum()), 5)}
        bpy.ops.wm.save_as_mainfile(filepath=str(OUT / f'realistic_v3_{tag}.blend'))
        rep[tag] = {'faces': int(nf), 'zones': zones, 'stats': stats}
        print('BUILD', tag, json.dumps({k: v['faces'] for k, v in stats.items()}))
    (OUT / 'build_v4.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()


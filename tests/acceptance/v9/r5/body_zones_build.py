"""R5-02 body: zone the R3 body asset (textured.glb) by texture colour + height, then
give every zone its own PBR material.

Zones: skin / hair / knit (cardigan+shirt) / denim (skirt+shorts) / leather (boots+belt) /
metal (buttons+buckles, taken from the metallic map when present).

CLI: blender -b --factory-startup --python-exit-code 1 --python body_zones_build.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-body-zones-v1'

ZONES = ['skin', 'hair', 'knit', 'denim', 'leather', 'metal']
PARAMS = {
    'skin':    {'roughness': 0.45, 'metallic': 0.0, 'sheen': 0.0, 'aniso': 0.0, 'sss': 0.05},
    'hair':    {'roughness': 0.40, 'metallic': 0.0, 'sheen': 0.25, 'aniso': 0.5, 'sss': 0.0},
    'knit':    {'roughness': 0.78, 'metallic': 0.0, 'sheen': 0.25, 'aniso': 0.0, 'sss': 0.0},
    'denim':   {'roughness': 0.68, 'metallic': 0.0, 'sheen': 0.10, 'aniso': 0.15, 'sss': 0.0},
    'leather': {'roughness': 0.38, 'metallic': 0.0, 'sheen': 0.05, 'aniso': 0.0, 'sss': 0.0},
    'metal':   {'roughness': 0.25, 'metallic': 0.9, 'sheen': 0.0, 'aniso': 0.0, 'sss': 0.0},
}


def img_array(img):
    w, h = img.size
    buf = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, img.channels)


def srgb_to_linear(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def face_uv_centroids(me):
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
    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    all_pts = []
    for o in objs:
        mw = np.array(o.matrix_world)
        co = np.empty(len(o.data.vertices) * 3)
        o.data.vertices.foreach_get('co', co)
        all_pts.append(co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3])
    P = np.vstack(all_pts)
    lo, hi = P.min(axis=0), P.max(axis=0)
    H = float(hi[2] - lo[2])

    stats = {z: {'faces': 0, 'area': 0.0} for z in ZONES}
    report_objects = []
    for o in objs:
        me = o.data
        nf = len(me.polygons)
        ce = np.empty(nf * 3)
        me.polygons.foreach_get('center', ce)
        ce = ce.reshape(-1, 3) @ np.array(o.matrix_world)[:3, :3].T + np.array(o.matrix_world)[:3, 3]
        area = np.empty(nf, dtype=np.float32)
        me.polygons.foreach_get('area', area)
        fu, fv = face_uv_centroids(me)

        mats = [m for m in me.materials if m and m.use_nodes]
        color_img = None
        metal_img = None
        for m in mats:
            for n in m.node_tree.nodes:
                if n.type == 'TEX_IMAGE' and n.image:
                    nm = n.image.name.lower()
                    if 'metallic' in nm:
                        metal_img = n.image
                    elif color_img is None:
                        color_img = n.image
        if color_img is None:
            raise RuntimeError('no colour texture on ' + o.name)
        C = img_array(color_img)
        ch, cw = C.shape[:2]
        rgb = C[np.clip((fv * (ch - 1)).astype(np.int32), 0, ch - 1),
                np.clip((fu * (cw - 1)).astype(np.int32), 0, cw - 1), :3]
        lin = srgb_to_linear(rgb)
        lum = lin @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
        mx, mn = lin.max(axis=1), lin.min(axis=1)
        sat = (mx - mn) / np.maximum(mx, 1e-6)

        metal = np.zeros(nf, dtype=np.float32)
        if metal_img is not None:
            Mt = img_array(metal_img)
            mh, mw = Mt.shape[:2]
            metal = Mt[np.clip((fv * (mh - 1)).astype(np.int32), 0, mh - 1),
                       np.clip((fu * (mw - 1)).astype(np.int32), 0, mw - 1), 0]

        zn = (ce[:, 2] - lo[2]) / max(H, 1e-6)          # 0 = feet, 1 = crown
        blue = lin[:, 2] - lin[:, 0]
        warm = lin[:, 0] - lin[:, 2]

        # height priors measured on this asset: boots < 0.10, tights 0.10-0.30, skirt 0.30-0.47,
        # top 0.47-0.80, neck/face 0.80-0.92, hair 0.92+
        zone = np.full(nf, ZONES.index('knit'), dtype=np.int8)
        zone[metal > 0.5] = ZONES.index('metal')                       # metallic map (absent in this asset)
        gold = (lin[:, 0] > 0.35) & (lin[:, 0] > lin[:, 2] * 2.2) & (lin[:, 1] > lin[:, 2] * 1.6) & (sat > 0.35)
        zone[gold] = ZONES.index('metal')                             # painted buttons / buckles
        zone[zn > 0.92] = ZONES.index('hair')
        skin = (warm > 0.03) & (lum > 0.22) & (sat > 0.10) & (sat < 0.50) & (blue < -0.01)
        zone[skin & (zn > 0.55)] = ZONES.index('skin')                 # face, neck, forearms, hands
        zone[zn < 0.10] = ZONES.index('leather')                       # boots
        zone[(zn >= 0.30) & (zn < 0.47)] = ZONES.index('denim')        # skirt
        zone[(zn >= 0.10) & (zn < 0.30)] = ZONES.index('knit')         # tights
        zone[(zn >= 0.47) & (zn < 0.92)] = ZONES.index('knit')         # top
        zone[skin & (zn >= 0.47)] = ZONES.index('skin')                # skin wins over cloth
        # belt band: the brightest neutral strip right under the top
        belt = (zn >= 0.455) & (zn < 0.485) & (lum > 0.45) & (sat < 0.22)
        zone[belt] = ZONES.index('leather')

        # materials
        base = me.materials[0]
        nrm = next((n.image for n in base.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image
                    and 'normal' in n.image.name.lower()), None)
        uvname = me.uv_layers[0].name
        new_mats = []
        for z in ZONES:
            p = PARAMS[z]
            m = bpy.data.materials.new(f'BZ_{z}')
            m.use_nodes = True
            nt = m.node_tree
            for n in list(nt.nodes):
                if n.type != 'OUTPUT_MATERIAL':
                    nt.nodes.remove(n)
            out = next(n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL')
            b = nt.nodes.new('ShaderNodeBsdfPrincipled')
            nt.links.new(b.outputs['BSDF'], out.inputs['Surface'])
            tex = nt.nodes.new('ShaderNodeTexImage')
            tex.image = color_img
            uvn = nt.nodes.new('ShaderNodeUVMap')
            uvn.uv_map = uvname
            nt.links.new(uvn.outputs['UV'], tex.inputs['Vector'])
            nt.links.new(tex.outputs['Color'], b.inputs['Base Color'])
            b.inputs['Roughness'].default_value = p['roughness']
            b.inputs['Metallic'].default_value = p['metallic']
            if p['sheen']:
                for key in ('Sheen Weight', 'Sheen'):
                    if key in b.inputs:
                        b.inputs[key].default_value = p['sheen']
                        break
            if p['aniso'] and 'Anisotropic' in b.inputs:
                b.inputs['Anisotropic'].default_value = p['aniso']
            if p['sss']:
                for key in ('Subsurface Weight', 'Subsurface'):
                    if key in b.inputs:
                        b.inputs[key].default_value = p['sss']
                        break
            if nrm is not None and z in ('skin', 'leather', 'denim'):
                nm = nt.nodes.new('ShaderNodeNormalMap')
                t2 = nt.nodes.new('ShaderNodeTexImage')
                t2.image = nrm
                nt.links.new(uvn.outputs['UV'], t2.inputs['Vector'])
                nt.links.new(t2.outputs['Color'], nm.inputs['Color'])
                nt.links.new(nm.outputs['Normal'], b.inputs['Normal'])
            new_mats.append(m)
        me.materials.clear()
        for m in new_mats:
            me.materials.append(m)
        me.polygons.foreach_set('material_index', zone.astype(np.int32))
        me.update()

        for i, z in enumerate(ZONES):
            s = zone == i
            stats[z]['faces'] += int(s.sum())
            stats[z]['area'] += float(area[s].sum())
        report_objects.append({'name': o.name, 'faces': int(nf),
                               'slots': [m.name for m in me.materials]})

    total_faces = sum(r['faces'] for r in report_objects)
    total_area = sum(v['area'] for v in stats.values())
    for z in ZONES:
        print('BODY_ZONE %-8s faces %7d (%.2f%%)  area %.3f%%' % (
            z, stats[z]['faces'], 100 * stats[z]['faces'] / total_faces,
            100 * stats[z]['area'] / total_area))
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'body_zones.blend'))
    rep = {'zones': ZONES, 'params': PARAMS,
           'objects': report_objects, 'faces': total_faces,
           'stats': {z: {'faces': stats[z]['faces'],
                         'face_ratio': round(stats[z]['faces'] / total_faces, 5),
                         'area_ratio': round(stats[z]['area'] / total_area, 5)} for z in ZONES},
           'bbox': {'min': [round(float(v), 3) for v in lo], 'max': [round(float(v), 3) for v in hi],
                    'height': round(H, 3)},
           'source': str(SRC.relative_to(ROOT))}
    (OUT / 'body_zones.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('BODY_ZONES_OK ' + json.dumps({k: v['faces'] for k, v in rep['stats'].items()}))


if __name__ == '__main__':
    main()



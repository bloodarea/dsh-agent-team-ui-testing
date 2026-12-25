"""R5-02 head: semantic zoning on the single Tripo UV + one material per zone.

Zoning basis (documented in the evidence JSON):
  * per-face sample of the Color (8192^2 sRGB -> linear) and ORM (4096^2) at the face's
    UV centroid  -> base colour, luminance, saturation, roughness, metallic
  * geometry masks: eyewear shell sits IN FRONT of the face surface around the eye
    line; eyes / brows / mouth are handled with ellipses in the (y,z) face plane that
    are anchored on the calibrated eye line (z = 0.070, IPD = 0.19 along +-Y, front +X)
  * rule order: lens / frame (eyewear shell) -> eye (pupil, iris, sclera) -> lip ->
    brow/lash -> hair -> skin (default)

CLI:
  blender -b --factory-startup --python-exit-code 1 --python tripo_zones_build.py
"""
import sys
sys.dont_write_bytecode = True

import json
import math
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v1'

ZONES = ['skin', 'hair', 'frame', 'lens', 'sclera', 'iris', 'pupil', 'lip', 'brow_lash']
ZONE_COLORS = {           # flat colours for the zone-map render / debugging
    'skin': (0.85, 0.62, 0.52), 'hair': (0.22, 0.12, 0.06), 'frame': (0.05, 0.05, 0.06),
    'lens': (0.35, 0.65, 0.85), 'sclera': (0.95, 0.95, 0.92), 'iris': (0.55, 0.30, 0.08),
    'pupil': (0.02, 0.02, 0.02), 'lip': (0.70, 0.25, 0.28), 'brow_lash': (0.10, 0.06, 0.04),
}
MAT_PARAMS = {
    'skin':      {'roughness': 0.48, 'metallic': 0.0, 'sss': 0.12, 'transmission': 0.0, 'sheen': 0.0},
    'hair':      {'roughness': 0.38, 'metallic': 0.0, 'sss': 0.0, 'transmission': 0.0, 'sheen': 0.35, 'anisotropy': 0.6},
    'frame':     {'roughness': 0.25, 'metallic': 0.9, 'sss': 0.0, 'transmission': 0.0, 'sheen': 0.0},
    'lens':      {'roughness': 0.03, 'metallic': 0.0, 'sss': 0.0, 'transmission': 1.0, 'ior': 1.5, 'sheen': 0.0},
    'sclera':    {'roughness': 0.08, 'metallic': 0.0, 'sss': 0.0, 'transmission': 0.0, 'sheen': 0.0},
    'iris':      {'roughness': 0.06, 'metallic': 0.0, 'sss': 0.0, 'transmission': 0.0, 'sheen': 0.0},
    'pupil':     {'roughness': 0.05, 'metallic': 0.0, 'sss': 0.0, 'transmission': 0.0, 'sheen': 0.0},
    'lip':       {'roughness': 0.40, 'metallic': 0.0, 'sss': 0.0, 'transmission': 0.0, 'sheen': 0.0},
    'brow_lash': {'roughness': 0.45, 'metallic': 0.0, 'sss': 0.0, 'transmission': 0.0, 'sheen': 0.0},
}
EYE_Z, IPD = 0.070, 0.19
FRONT_X = None   # filled from bbox


def img_array(img):
    w, h = img.size
    buf = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, img.channels)


def srgb_to_linear(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(SRC))
    obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = obj.data
    nf, nl = len(me.polygons), len(me.loops)

    # ---- geometry: face centres, areas, normals
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(obj.matrix_world)
    co = co @ M[:3, :3].T + M[:3, 3]
    lv = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get('vertex_index', lv)
    ls = np.empty(nf, dtype=np.int32)
    lt = np.empty(nf, dtype=np.int32)
    me.polygons.foreach_get('loop_start', ls)
    me.polygons.foreach_get('loop_total', lt)
    area = np.empty(nf, dtype=np.float32)
    me.polygons.foreach_get('area', area)
    lcent = np.empty(nf * 3, dtype=np.float64)
    me.polygons.foreach_get('center', lcent)
    lcent = lcent.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]

    # ---- per-face UV centroid -> colour / ORM
    uv = np.empty(nl * 2, dtype=np.float32)
    me.uv_layers[0].data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    fu = np.zeros(nf, dtype=np.float32)
    fv = np.zeros(nf, dtype=np.float32)
    for k in range(int(lt.max())):
        m = lt > k
        idx = ls[m] + k
        fu[m] += uv[idx, 0]
        fv[m] += uv[idx, 1]
    fu /= lt
    fv /= lt
    fu = np.mod(fu, 1.0)
    fv = np.mod(fv, 1.0)

    C = img_array(bpy.data.images['Color_20b5c646-9306-4972-91ba-9f683e855b3a'])
    O = img_array(bpy.data.images['ORM_20b5c646-9306-4972-91ba-9f683e855b3a'])
    ch, cw = C.shape[:2]
    oh, ow = O.shape[:2]
    rgb = C[np.clip((fv * (ch - 1)).astype(np.int32), 0, ch - 1),
            np.clip((fu * (cw - 1)).astype(np.int32), 0, cw - 1), :3]
    lin = srgb_to_linear(rgb)
    lum = lin @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    mx = lin.max(axis=1)
    mn = lin.min(axis=1)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    rough_tex = O[np.clip((fv * (oh - 1)).astype(np.int32), 0, oh - 1),
                  np.clip((fu * (ow - 1)).astype(np.int32), 0, ow - 1), 1]

    lo, hi = co.min(axis=0), co.max(axis=0)
    FX = float(hi[0])
    cx = float((lo[0] + hi[0]) / 2)

    # ---- masks
    px, py, pz = lcent[:, 0], lcent[:, 1], lcent[:, 2]
    ex = IPD / 2.0
    # eyewear shell: in front of the face surface, inside the two lens discs
    d_eye = np.sqrt((np.abs(py) - ex) ** 2 + (pz - EYE_Z) ** 2)
    # elliptical eyewear mask: wide in y, short in z so the forehead is excluded
    ell_eye = np.sqrt(((np.abs(py) - ex) / 0.078) ** 2 + ((pz - EYE_Z) / 0.062) ** 2)
    eyewear = ((px > FX - 0.065) & (d_eye < 0.105) & (np.abs(pz - EYE_Z) < 0.070)
               & (np.abs(py) > 0.035) & (px > cx + 0.02))   # |y|>0.035 keeps the bridge out of the lens zone
    # eye ellipse on the head surface (inside the lens opening, behind the shell)
    eye_rim = (np.sqrt((np.abs(py) - ex) ** 2 + (pz - EYE_Z) ** 2) < 0.058) & (px < FX - 0.005)
    eye_rim &= (px > cx + 0.10)
    mouth = (pz > EYE_Z - 0.270) & (pz < EYE_Z - 0.165) & (np.abs(py) < 0.095) & (px > cx + 0.14)
    brow_band = (pz > EYE_Z + 0.004) & (pz < EYE_Z + 0.090) & (np.abs(py) > 0.02) & (np.abs(py) < 0.14) \
                & (px > cx + 0.10) & (~eye_rim)

    zone = np.full(nf, ZONES.index('skin'), dtype=np.int8)

    # 1) eyewear: dark -> frame, light -> lens
    zone[eyewear & (lum < 0.055)] = ZONES.index('frame')
    zone[eyewear & (lum >= 0.055)] = ZONES.index('lens')
    # 2) eyes (on the head surface, inside the lid opening)
    zone[eye_rim & (lum < 0.012)] = ZONES.index('pupil')
    zone[eye_rim & (lum >= 0.012) & (lum < 0.090) & (sat > 0.35)] = ZONES.index('iris')
    zone[eye_rim & (lum >= 0.090)] = ZONES.index('sclera')
    zone[eye_rim & (lum >= 0.012) & (lum < 0.090) & (sat <= 0.35)] = ZONES.index('iris')
    # 3) lips: warm red in the mouth ellipse
    lip = mouth & (lin[:, 0] > lin[:, 1] * 1.45) & (lin[:, 0] > lin[:, 2] * 1.30) & (lum > 0.02)
    zone[lip] = ZONES.index('lip')
    # 4) brow / lash: very dark, warm-dark, in the brow band
    zone[brow_band & (lum < 0.075) & (sat > 0.12)] = ZONES.index('brow_lash')
    # 5) hair: dark and outside the face area (or dark hair colour anywhere not yet zoned)
    hair = (~eyewear) & (~eye_rim) & (~mouth) & (((lum < 0.055) & (sat > 0.10)) | (np.abs(py) > 0.30) | (pz > EYE_Z + 0.20))
    zone[hair] = ZONES.index('hair')

    # ---- materials
    base = me.materials[0]
    tex_nodes = [n for n in base.node_tree.nodes if n.type == 'TEX_IMAGE']
    color_img = next(n.image for n in tex_nodes if n.image and n.image.name.startswith('Color'))
    orm_img = next((n.image for n in tex_nodes if n.image and n.image.name.startswith('ORM')), None)
    nrm_img = next((n.image for n in tex_nodes if n.image and n.image.name.startswith('Normal')), None)
    uvname = me.uv_layers[0].name

    mats = []
    for z in ZONES:
        p = MAT_PARAMS[z]
        name = f'TZ_{z}'
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        nt = m.node_tree
        for n in list(nt.nodes):
            if n.type != 'OUTPUT_MATERIAL':
                nt.nodes.remove(n)
        out = next(n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL')
        bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
        bsdf.location = (-300, 0)
        nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = color_img
        tex.location = (-800, 200)
        uvn = nt.nodes.new('ShaderNodeUVMap')
        uvn.uv_map = uvname
        uvn.location = (-1000, 200)
        nt.links.new(uvn.outputs['UV'], tex.inputs['Vector'])
        nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
        bsdf.inputs['Roughness'].default_value = p['roughness']
        bsdf.inputs['Metallic'].default_value = p['metallic']
        if 'IOR' in bsdf.inputs:
            bsdf.inputs['IOR'].default_value = p.get('ior', 1.45)
        if 'Transmission Weight' in bsdf.inputs:
            bsdf.inputs['Transmission Weight'].default_value = p['transmission']
        elif 'Transmission' in bsdf.inputs:
            bsdf.inputs['Transmission'].default_value = p['transmission']
        if p.get('sss'):
            for key in ('Subsurface Weight', 'Subsurface'):
                if key in bsdf.inputs:
                    bsdf.inputs[key].default_value = p['sss']
                    break
            if 'Subsurface Radius' in bsdf.inputs:
                bsdf.inputs['Subsurface Radius'].default_value = (0.02, 0.008, 0.005)
        if p.get('sheen'):
            for key in ('Sheen Weight', 'Sheen'):
                if key in bsdf.inputs:
                    bsdf.inputs[key].default_value = p['sheen']
                    break
        if p.get('anisotropy') and 'Anisotropic' in bsdf.inputs:
            bsdf.inputs['Anisotropic'].default_value = p['anisotropy']
        if nrm_img is not None and z in ('skin', 'hair', 'lip', 'frame'):
            nm = nt.nodes.new('ShaderNodeNormalMap')
            nt2 = nt.nodes.new('ShaderNodeTexImage')
            nt2.image = nrm_img
            nt2.location = (-800, -250)
            nm.location = (-450, -250)
            nt.links.new(uvn.outputs['UV'], nt2.inputs['Vector'])
            nt.links.new(nt2.outputs['Color'], nm.inputs['Color'])
            nt.links.new(nm.outputs['Normal'], bsdf.inputs['Normal'])
        m.blend_method = 'BLEND' if z == 'lens' else 'OPAQUE'
        mats.append(m)

    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    mi = np.empty(nf, dtype=np.int32)
    me.polygons.foreach_get('material_index', mi)
    me.polygons.foreach_set('material_index', zone.astype(np.int32))
    me.update()

    # ---- stats
    stats = {}
    for i, z in enumerate(ZONES):
        sel = zone == i
        stats[z] = {'faces': int(sel.sum()),
                    'face_ratio': round(float(sel.mean()), 5),
                    'area': round(float(area[sel].sum()), 6),
                    'area_ratio': round(float(area[sel].sum() / area.sum()), 5),
                    'median_roughness_from_texture': round(float(np.median(rough_tex[sel])), 4) if sel.any() else None}
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'head_zones.blend'))

    # ---- zone-map materials (flat emission) for visual verification
    zm = []
    for i, z in enumerate(ZONES):
        m = bpy.data.materials.new(f'ZMAP_{z}')
        m.use_nodes = True
        nt = m.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        c = ZONE_COLORS[z]
        bsdf.inputs['Base Color'].default_value = (*c, 1)
        bsdf.inputs['Roughness'].default_value = 0.8
        bsdf.inputs['Emission Color'].default_value = (*c, 1)
        bsdf.inputs['Emission Strength'].default_value = 0.55
        zm.append(m)

    rep = {'zones': ZONES, 'stats': stats, 'material_params': MAT_PARAMS,
           'anchor': {'eye_line_z': EYE_Z, 'ipd': IPD, 'front_axis': '+X', 'front_x': round(FX, 4)},
           'faces': int(nf), 'material_slots': [m.name for m in me.materials]}
    (OUT / 'zones_build.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')

    # save the zone-map variant as a second file
    me.materials.clear()
    for m in zm:
        me.materials.append(m)
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'head_zonemap.blend'))
    print('ZONES_OK ' + json.dumps({'stats': {k: v['face_ratio'] for k, v in stats.items()},
                                    'slots': rep['material_slots']}))


if __name__ == '__main__':
    main()









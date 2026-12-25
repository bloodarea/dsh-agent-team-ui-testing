"""R5-03 v4: deterministic zones by 2D reference masks -> ortho projection -> BVH front hit.

The reference portrait is registered to the model's head with an affine map built from two
landmarks (eye line and head width); masks are geometric annotations on the plate (ellipses
/ rectangles), never generated images.  For every mask pixel a ray is cast into a BVH and
the FRONTMOST hit face is selected, so the zone is exactly what is visible through the mask.

Zones from masks: sunflower / eyeL / eyeR / ribbon / tassel.
Everything else keeps the v3 colour+height rules (hair/skin/dress/boots/ribbon).

CLI: blender -b --factory-startup --python-exit-code 1 --python anime_npr_v4_build.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v4'

ZONES = ['hair', 'skin', 'sclera', 'iris', 'pupil', 'lip', 'flower', 'ribbon', 'tassel', 'dress', 'boots']
BASE = {
    'hair': (0.92, 0.40, 0.10), 'skin': (1.00, 0.84, 0.74), 'sclera': (0.99, 0.98, 0.97),
    'iris': (0.62, 0.36, 0.10), 'pupil': (0.05, 0.04, 0.05), 'lip': (0.86, 0.32, 0.34),
    'flower': (0.98, 0.72, 0.14), 'ribbon': (0.09, 0.08, 0.09), 'tassel': (0.85, 0.64, 0.18),
    'dress': (0.90, 0.88, 0.84), 'boots': (0.16, 0.11, 0.09),
}
TINT = {
    'hair': (0.60, 0.85, 1.06), 'skin': (0.76, 0.92, 1.02), 'sclera': (0.72, 0.90, 1.00),
    'iris': (0.55, 0.82, 1.02), 'pupil': (0.60, 0.80, 1.00), 'lip': (0.68, 0.88, 1.02),
    'flower': (0.55, 0.80, 1.05), 'ribbon': (0.55, 0.80, 1.00), 'tassel': (0.55, 0.80, 1.05),
    'dress': (0.70, 0.88, 1.00), 'boots': (0.62, 0.84, 1.00),
}
BANDS = [0.60, 0.82, 1.00]

# reference plate is 1752 x 2336; masks are given in image fractions (u right, v down)
MASKS = {
    'flower': {'kind': 'ellipse', 'c': (0.883, 0.245), 'r': (0.090, 0.088)},
    'eyeL': {'kind': 'ellipse', 'c': (0.352, 0.448), 'r': (0.082, 0.045)},
    'eyeR': {'kind': 'ellipse', 'c': (0.657, 0.448), 'r': (0.082, 0.045)},
    'ribbon': {'kind': 'rect', 'c': (0.925, 0.435), 'r': (0.070, 0.105)},
    'tassel': {'kind': 'rect', 'c': (0.885, 0.640), 'r': (0.045, 0.080)},
}
REF_LANDMARKS = {'eye_v': 0.448, 'face_u': 0.505, 'head_half_u': 0.46, 'eye_to_crown_v': 0.42}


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

    # head frame
    head_z0 = float(hi[2]) - 0.175 * H
    head_co = co[co[:, 2] > head_z0]
    head_w = float(head_co[:, 0].max() - head_co[:, 0].min())
    head_cx = float((head_co[:, 0].max() + head_co[:, 0].min()) / 2)
    head_y_front = float(head_co[:, 1].min())
    head_h = 0.175 * H
    eye_z = head_z0 + 0.63 * head_h

    # ---- BVH + ortho camera that frames the head
    verts = [Vector(v) for v in co]
    faces = [tuple(p.vertices) for p in me.polygons]
    bvh = BVHTree.FromPolygons(verts, faces, all_triangles=False, epsilon=0.0)
    RES = 900
    ortho = head_w * 1.20
    cam_z = head_z0 + 0.50 * head_h
    cam_loc = Vector((head_cx, head_y_front - 3.0, cam_z))

    def screen_to_world(sx, sy):
        # ortho camera looking +Y, up +Z, square frame of size `ortho`
        wx = head_cx + (sx / RES - 0.5) * ortho
        wz = cam_z - (sy / RES - 0.5) * ortho
        return Vector((wx, cam_loc.y, wz))

    # reference -> screen mapping: eye line + head width landmarks
    def ref_to_screen(u, v):
        du = (u - REF_LANDMARKS['face_u']) / REF_LANDMARKS['head_half_u']     # -1..1 across the head
        dv = (v - REF_LANDMARKS['eye_v']) / REF_LANDMARKS['eye_to_crown_v']
        sx = RES / 2 + du * (head_w * 0.5) / ortho * RES
        sy = RES / 2 + dv * (head_h * 0.42) / ortho * RES
        return sx, sy

    zone_face = {k: np.zeros(nf, dtype=bool) for k in ('flower', 'eyeL', 'eyeR', 'ribbon', 'tassel')}
    hits_report = {}
    for name, m in MASKS.items():
        cu, cv = m['c']
        ru, rv = m['r']
        scx, scy = ref_to_screen(cu, cv)
        srx = ru / REF_LANDMARKS['head_half_u'] * (head_w * 0.5) / ortho * RES
        sry = rv / REF_LANDMARKS['eye_to_crown_v'] * (head_h * 0.42) / ortho * RES
        x0, x1 = int(max(0, scx - srx)), int(min(RES - 1, scx + srx))
        y0, y1 = int(max(0, scy - sry)), int(min(RES - 1, scy + sry))
        hit_faces = set()
        rays = 0
        for py in range(y0, y1 + 1, 2):
            for px in range(x0, x1 + 1, 2):
                if m['kind'] == 'ellipse':
                    if ((px - scx) / max(srx, 1e-6)) ** 2 + ((py - scy) / max(sry, 1e-6)) ** 2 > 1.0:
                        continue
                origin = screen_to_world(px, py)
                direction = Vector((0.0, 1.0, 0.0))
                loc, nrm, idx, dist = bvh.ray_cast(origin, direction)
                rays += 1
                if idx is not None:
                    hit_faces.add(int(idx))
        if hit_faces:
            zone_face[name][list(hit_faces)] = True
        hits_report[name] = {'rays': rays, 'faces': len(hit_faces),
                             'screen_center': [round(float(scx), 1), round(float(scy), 1)],
                             'screen_radii': [round(float(srx), 1), round(float(sry), 1)]}

    # ---- base zones (v3 colour+height rules)
    fu, fv = uv_centroids(me)
    base = me.materials[0]
    color_img = next(n.image for n in base.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image)
    C = img_array(color_img)
    ch, cw = C.shape[:2]
    rgb = C[np.clip((fv * (ch - 1)).astype(np.int32), 0, ch - 1),
            np.clip((fu * (cw - 1)).astype(np.int32), 0, cw - 1), :3]
    lum_s = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    mx, mn = rgb.max(axis=1), rgb.min(axis=1)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    px_, py_, pz_ = ce[:, 0], ce[:, 1], ce[:, 2]
    zn = (pz_ - lo[2]) / H

    orange = (rgb[:, 0] > 0.42) & (rgb[:, 0] > rgb[:, 2] * 1.7) & (rgb[:, 1] > rgb[:, 2] * 1.15) & (sat > 0.35)
    white = (lum_s > 0.60) & (sat < 0.22)
    dark = lum_s < 0.24
    skin_c = (lum_s > 0.45) & (lum_s < 0.92) & (sat < 0.32) & (rgb[:, 0] > rgb[:, 2])

    face_rx = 0.46 * head_w
    face_rz = 0.40 * head_h
    face_cz = head_z0 + 0.52 * head_h
    face_ell = (((px_ - head_cx) / face_rx) ** 2 + ((pz_ - face_cz) / face_rz) ** 2) < 1.0
    face_ell &= (py_ < head_y_front + 0.45 * (float(head_co[:, 1].max()) - head_y_front))
    face_ell &= pz_ > head_z0

    zone = np.full(nf, ZONES.index('dress'), dtype=np.int8)
    zone[white] = ZONES.index('dress')
    zone[dark & (zn < 0.13)] = ZONES.index('boots')
    zone[orange] = ZONES.index('hair')
    zone[skin_c & (~orange)] = ZONES.index('skin')
    zone[dark & (zn >= 0.13)] = ZONES.index('ribbon')
    zone[face_ell] = ZONES.index('skin')
    # mask-driven zones win over everything
    zone[zone_face['ribbon']] = ZONES.index('ribbon')
    zone[zone_face['tassel']] = ZONES.index('tassel')
    zone[zone_face['flower']] = ZONES.index('flower')
    eye_sel = zone_face['eyeL'] | zone_face['eyeR']
    zone[eye_sel] = ZONES.index('sclera')
    zone[eye_sel & (lum_s < 0.55)] = ZONES.index('iris')
    zone[eye_sel & (lum_s < 0.20)] = ZONES.index('pupil')

    # ---- materials (same NPR chain as v3)
    mats = []
    for z in ZONES:
        b, t = BASE[z], TINT[z]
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
        ramp.color_ramp.elements[0].color = (*[c * t[0] for c in b], 1)
        ramp.color_ramp.elements[1].position = BANDS[1]
        ramp.color_ramp.elements[1].color = (*[c * t[1] for c in b], 1)
        e3 = ramp.color_ramp.elements.new(BANDS[2])
        e3.color = (*[c * t[2] for c in b], 1)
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

    # eye highlights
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
                                             location=(head_cx + sx * 0.030, head_y_front + 0.02,
                                                       eye_z + 0.010))
        d = bpy.context.active_object
        d.name = f'eye_highlight_{sx}'
        d.data.materials.append(dot_mat)

    # outline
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

    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'anime_npr_v4.blend'))

    stats = {}
    for i, z in enumerate(ZONES):
        s = zone == i
        stats[z] = {'faces': int(s.sum()), 'face_ratio': round(float(s.mean()), 5),
                    'area_ratio': round(float(area[s].sum() / area.sum()), 5)}
    thresholds = {'flower': 300, 'eyeL': 300, 'eyeR': 300, 'ribbon': 500}
    counts = {'flower': stats['flower']['faces'],
              'eyeL': int((zone_face['eyeL']).sum()), 'eyeR': int((zone_face['eyeR']).sum()),
              'ribbon': stats['ribbon']['faces'], 'tassel': stats['tassel']['faces']}
    passed = {k: counts[k] >= v for k, v in thresholds.items()}
    rep = {'zones': ZONES, 'stats': stats, 'faces': int(nf),
           'base_colours': BASE, 'tints': TINT, 'bands': BANDS,
           'masks': MASKS, 'ref_landmarks': REF_LANDMARKS,
           'registration': {'mode': 'affine landmarks: eye line + head half width',
                            'head_w': round(head_w, 4), 'head_h': round(head_h, 4),
                            'head_z0': round(head_z0, 4), 'head_cx': round(head_cx, 4),
                            'eye_z': round(eye_z, 4), 'ortho': round(ortho, 4), 'res': RES},
           'hits': hits_report, 'mask_counts': counts, 'thresholds': thresholds, 'passed': passed,
           'outline': {'thickness_world': round(float(sol.thickness), 6),
                       'ortho_scale': round(float(ortho_full), 4), 'target_px_1080p': 2.0},
           'source': str(SRC.relative_to(ROOT))}
    (OUT / 'anime_npr_v4_build.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ANIME_V4_OK ' + json.dumps(counts) + ' passed=' + json.dumps(passed))


if __name__ == '__main__':
    main()

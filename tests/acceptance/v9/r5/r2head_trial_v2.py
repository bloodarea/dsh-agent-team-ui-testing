"""R5 trial v2: neck-anchored multi-scale fit of the R2 head onto the R3 C body."""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import bmesh
import numpy as np
import math
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
R2 = ROOT / 'tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb'
R3 = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-r2head-trial-v2'

C_NECK = 0.72
R2_CUT = 0.30


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def slice_stats(xyz, z0, z1):
    m = (xyz[:, 2] >= z0) & (xyz[:, 2] < z1)
    if not m.any():
        return None
    x = xyz[m, 0]; y = xyz[m, 1]
    return {'wx': float(x.max() - x.min()), 'wy': float(y.max() - y.min()),
            'cx': float((x.max() + x.min()) / 2), 'cy': float((y.max() + y.min()) / 2),
            'n': int(m.sum())}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(R2))
    r2 = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
    me = r2.data
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    seen = set(); keep = set()
    for f in bm.faces:
        if f.index in seen:
            continue
        st = [f]; comp = [f]; seen.add(f.index)
        while st:
            c = st.pop()
            for e in c.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index); st.append(nf); comp.append(nf)
        keep.update(x.index for x in comp)  # keep all components (no cleanup: bm.faces.remove mangles indices)
    for f in [f for f in bm.faces if f.index not in keep]:
        bm.faces.remove(f)
    bm.to_mesh(me); bm.free(); me.update()
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.calc_center_median().z < R2_CUT - 0.01], context='FACES')
    bm.to_mesh(me); bm.free(); me.update()

    print('DBG2', len(me.polygons), min(v.co.z for v in me.vertices), max(v.co.z for v in me.vertices))
    xyz = np.array([list(r2.matrix_world @ v.co) for v in me.vertices])
    r2_top = float(xyz[:, 2].max())
    r2_bot = float(xyz[:, 2].min())
    head_h_r2 = r2_top - r2_bot
    r2_sl = slice_stats(xyz, R2_CUT, R2_CUT + 0.06)
    gray = bpy.data.materials.new('V2GrayR2')
    gray.use_nodes = True
    b = next(n for n in gray.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.60, 0.58, 0.56, 1)
    me.materials.clear(); me.materials.append(gray)
    for p in me.polygons:
        p.use_smooth = True

    # R3 body
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(R3))
    body = next(o for o in bpy.context.scene.objects if o not in before and o.type == 'MESH')
    mb = body.data
    bm = bmesh.new(); bm.from_mesh(mb); bm.verts.ensure_lookup_table()
    bv = [v for v in bm.verts if any(e.is_boundary for e in v.link_edges)]
    bmesh.ops.remove_doubles(bm, verts=bv, dist=1e-6)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(mb); bm.free(); mb.update()
    xyzc = np.array([list(body.matrix_world @ v.co) for v in mb.vertices])
    c_top = float(xyzc[:, 2].max())
    c_sl = slice_stats(xyzc, C_NECK - 0.04, C_NECK)
    c_head_h = c_top - C_NECK

    # delete C head
    bm = bmesh.new(); bm.from_mesh(mb); bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.calc_center_median().z > C_NECK], context='FACES')
    bm.to_mesh(mb); bm.free(); mb.update()
    grabc = bpy.data.materials.new('V2GrayBody')
    grabc.use_nodes = True
    b2 = next(n for n in grabc.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b2.inputs['Base Color'].default_value = (0.52, 0.52, 0.55, 1)
    mb.materials.clear(); mb.materials.append(grabc)

    # multi-scale search
    search = []
    for s in [round(0.32 + 0.02 * i, 2) for i in range(15)]:  # 0.32 .. 0.60
        wx = s * r2_sl['wx']; wy = s * r2_sl['wy']
        row = {'s': s, 'neckWidthRatioX': round(wx / c_sl['wx'], 3),
               'neckWidthRatioY': round(wy / c_sl['wy'], 3),
               'headHeightRatio': round(s * head_h_r2 / c_head_h, 3)}
        search.append(row)

    s_head = c_head_h / head_h_r2
    # choose best by neck-width match (mean abs deviation from 1)
    best = min(search, key=lambda r: abs(r['neckWidthRatioX'] - 1) + abs(r['neckWidthRatioY'] - 1))
    s = best['s']
    tx = c_sl['cx'] - s * r2_sl['cx']
    ty = c_sl['cy'] - s * r2_sl['cy']
    tz = C_NECK - s * r2_bot
    r2.scale = (s, s, s)
    r2.location = (tx, ty, tz)
    bpy.context.view_layer.update()
    xyz2 = np.array([list(r2.matrix_world @ v.co) for v in me.vertices])

    fit = {'s_headHeightMatch': round(s_head, 4), 's_bestNeckWidth': s,
           'tx': round(tx, 4), 'ty': round(ty, 4), 'tz': round(tz, 4),
           'r2HeadHeightBefore': round(head_h_r2, 4), 'r2NeckWidthBefore': round(r2_sl['wx'], 4),
           'cNeckWidth': round(c_sl['wx'], 4), 'cHeadHeight': round(c_head_h, 4),
           'afterScale_r2HeadHeight': round(head_h_r2 * s, 4), 'afterScale_neckWidth': round(r2_sl['wx'] * s, 4),
           'afterScale_top': round(float(xyz2[:, 2].max()), 4)}

    # render
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('V2W')
    scene.world.use_nodes = True
    scene.world.node_tree.nodes['Background'].inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    H = 1.991
    k = H / 1.68
    for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                              ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                              ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('V2.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('V2.' + role, ld)
        scene.collection.objects.link(o)
        o.location = pos
        look_at(o, (0, 0, H / 2))
    cd = bpy.data.cameras.new('V2Cam'); cam = bpy.data.objects.new('V2Cam', cd)
    scene.collection.objects.link(cam); scene.camera = cam; cd.type = 'ORTHO'

    def shoot(name, center, scale, az):
        rad = math.radians(az)
        cam.location = (center[0] + 4 * math.sin(rad), center[1] - 4 * math.cos(rad), center[2])
        look_at(cam, center); cd.ortho_scale = scale
        scene.render.filepath = str(OUT / name)
        bpy.ops.render.render(write_still=True)

    for nm, az in [('front', 0), ('45deg', 45), ('side', 90), ('back', 180)]:
        shoot(f'full_{nm}.png', (0, 0, H / 2), H * 1.08, az)
    hc = (0, 0, 0.80)
    for nm, az in [('front', 0), ('45deg', 45), ('side', 90), ('back', 180)]:
        shoot(f'head_{nm}.png', hc, 0.62, az)

    out = {'schema': 'v9_r5_r2head_trial_v2.v1', 'cNeck': C_NECK, 'r2Cut': R2_CUT,
           'r2HeadHeight': round(head_h_r2, 4), 'cHeadHeight': round(c_head_h, 4),
           'search': search, 'fit': fit,
           'headBodyRatio': round(c_head_h / H, 4)}
    (OUT / 'trial-stats.json').write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                          encoding='utf-8')
    print('TRIAL2_OK', json.dumps({'fit': fit, 'headBodyRatio': out['headBodyRatio']}))


if __name__ == '__main__':
    main()

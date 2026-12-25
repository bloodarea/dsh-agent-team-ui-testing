"""R5: neck bridge experiment at s=0.40 trial fit (C neck opening <-> R2 head bottom)."""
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
OUT = ROOT / 'tests/acceptance/runs/v9-r5-r2head-bridge-v1'

C_NECK = 0.72
R2_CUT = 0.30


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def boundary_loops(bm):
    """connected components over boundary edges"""
    be = [e for e in bm.edges if len(e.link_faces) == 1]
    seen = set()
    loops = []
    for e in be:
        if e.index in seen:
            continue
        st = [e]; comp = []
        seen.add(e.index)
        while st:
            cur = st.pop()
            comp.append(cur)
            for v in cur.verts:
                for ne in v.link_edges:
                    if ne.index not in seen and len(ne.link_faces) == 1:
                        seen.add(ne.index); st.append(ne)
        loops.append(comp)
    return loops


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(R2))
    r2 = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
    me = r2.data
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.calc_center_median().z < R2_CUT - 0.01],
                     context='FACES')
    bm.to_mesh(me); bm.free(); me.update()

    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(R3))
    body = next(o for o in bpy.context.scene.objects if o not in before and o.type == 'MESH')
    mb = body.data
    bm = bmesh.new(); bm.from_mesh(mb); bm.verts.ensure_lookup_table()
    bv = [v for v in bm.verts if any(e.is_boundary for e in v.link_edges)]
    bmesh.ops.remove_doubles(bm, verts=bv, dist=1e-6)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mb); bm.free(); mb.update()

    bm = bmesh.new(); bm.from_mesh(mb); bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.calc_center_median().z > C_NECK], context='FACES')
    bm.to_mesh(mb); bm.free(); mb.update()

    # apply s=0.40 fit (from trial v2 numbers)
    s = 0.40
    r2.scale = (s, s, s)
    r2.location = (-0.0007, 0.0088, 0.6049)
    bpy.context.view_layer.update()

    # join into one object
    bpy.ops.object.select_all(action='DESELECT')
    r2.select_set(True); body.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active

    bm = bmesh.new(); bm.from_mesh(obj.data)
    loops = boundary_loops(bm)
    info = []
    for i, comp in enumerate(loops):
        vs = {v for e in comp for v in e.verts}
        xs = [v.co.x for v in vs]; zs = [v.co.z for v in vs]
        info.append({'i': i, 'edges': len(comp), 'verts': len(vs),
                     'centerZ': round(float(sum(zs) / len(zs)), 3),
                     'widthX': round(max(xs) - min(xs), 3)})
    print('LOOPS', json.dumps(info))
    # pick the two largest boundary loops (neck rings); tiny loop holes ignored
    cand = sorted([l for l in info if 0.50 < l['centerZ'] < 0.95], key=lambda r: -r['edges'])[:2]
    print('CAND', cand)

    if len(cand) != 2:
        (OUT / 'bridge-status.json').write_text(json.dumps(
            {'status': 'blocked', 'reason': 'loops near neck != 2', 'loops': info}, indent=2))
        print('BRIDGE_BLOCKED loops', info)
        return

    # choose the one with smaller width as R2 (0.26) and larger as C (0.269)
    loop_r2 = loops[cand[0]['i']]
    loop_c = loops[cand[1]['i']]
    edges = [e for e in loop_r2 + loop_c]

    res = bmesh.ops.bridge_loops(bm, edges=edges)
    print('BRIDGE op returned', type(res), list(res)[:2] if isinstance(res, dict) else res)

    bm.normal_update()
    boundary_after = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    nonman = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    faces_after = len(bm.faces)
    bm.to_mesh(obj.data); bm.free(); obj.data.update()

    stats = {'s': s, 'loopsBefore': info, 'facesAfter': faces_after,
             'boundaryEdgesAfter': boundary_after, 'nonManifoldEdgesAfter': nonman}
    print('BRIDGE_STATS', json.dumps(stats))

    # gray + render
    gm = bpy.data.materials.new('BridgeGray')
    gm.use_nodes = True
    b = next(n for n in gm.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.58, 0.57, 0.55, 1)
    obj.data.materials.clear(); obj.data.materials.append(gm)
    for p in obj.data.polygons:
        p.use_smooth = True

    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('BridgeW')
    scene.world.use_nodes = True
    scene.world.node_tree.nodes['Background'].inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    H = 1.991
    k = H / 1.68
    for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                              ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                              ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('B.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('B.' + role, ld)
        scene.collection.objects.link(o); o.location = pos
        look_at(o, (0, 0, H / 2))
    cd = bpy.data.cameras.new('BCam'); cam = bpy.data.objects.new('BCam', cd)
    scene.collection.objects.link(cam); scene.camera = cam; cd.type = 'ORTHO'

    def shoot(name, center, scale, az):
        rad = math.radians(az)
        cam.location = (center[0] + 4 * math.sin(rad), center[1] - 4 * math.cos(rad), center[2])
        look_at(cam, center); cd.ortho_scale = scale
        scene.render.filepath = str(OUT / name)
        bpy.ops.render.render(write_still=True)

    for nm, az in [('front', 0), ('45deg', 45), ('side', 90), ('back', 180)]:
        shoot(f'full_{nm}.png', (0, 0, H / 2), H * 1.08, az)
    for nm, az in [('front', 0), ('45deg', 45), ('side', 90), ('back', 180)]:
        shoot(f'head_{nm}.png', (0, 0, 0.80), 0.62, az)

    (OUT / 'bridge-status.json').write_text(json.dumps(
        {'status': 'bridged', 'stats': stats}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('BRIDGE_OK')


if __name__ == '__main__':
    main()

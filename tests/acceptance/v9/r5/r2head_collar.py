"""R5: independent head/neck assembly (R2 head kept separate, neck tucked into C collar)."""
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
OUT = ROOT / 'tests/acceptance/runs/v9-r5-r2head-collar-v1'
C_NECK = 0.72
S = 0.40


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(R2))
    r2 = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
    me = r2.data

    # rule-based separation: head+hair above z=0.36; neck cylinder 0.22..0.36 (r<0.085);
    # hair kept below 0.36 when radial dist > 0.13 and behind (y>0)
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    cx = 0.0
    kill = []
    for f in bm.faces:
        c = f.calc_center_median()
        r = math.hypot(c.x - cx, c.y)
        keep = (c.z >= 0.36) or (0.22 <= c.z < 0.36 and r < 0.085) \
               or (0.20 <= c.z < 0.36 and r > 0.13 and c.y > 0.02)
        if not keep:
            kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    bm.to_mesh(me); bm.free(); me.update()
    kept_faces = len(me.polygons)

    r2.scale = (S, S, S)
    bpy.context.view_layer.update()
    xyz = np.array([list(r2.matrix_world @ v.co) for v in me.vertices])
    # after scale: centre x/y on the neck-centre of the bottom neck ring
    nm = (xyz[:, 2] < xyz[:, 2].min() + 0.02)
    ncx = float((xyz[nm, 0].max() + xyz[nm, 0].min()) / 2)
    ncy = float((xyz[nm, 1].max() + xyz[nm, 1].min()) / 2)
    r2.location = (-ncx, -ncy, 0.0)
    tz_needed = 0.66 - float(xyz[:, 2].min())   # put neck bottom at z=0.66 (inside collar)
    r2.location.z = tz_needed
    bpy.context.view_layer.update()
    xyz2 = np.array([list(r2.matrix_world @ v.co) for v in me.vertices])

    # --- C body: remove head above the collar line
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
    body_faces = len(mb.polygons)

    # gray mats
    g1 = bpy.data.materials.new('AsmHeadGray'); g1.use_nodes = True
    b = next(n for n in g1.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.60, 0.58, 0.56, 1)
    me.materials.clear(); me.materials.append(g1)
    for p in me.polygons:
        p.use_smooth = True
    g2 = bpy.data.materials.new('AsmBodyGray'); g2.use_nodes = True
    b2 = next(n for n in g2.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b2.inputs['Base Color'].default_value = (0.52, 0.52, 0.55, 1)
    mb.materials.clear(); mb.materials.append(g2)

    # intersection check between head and body (BVH)
    from mathutils.bvhtree import BVHTree
    hv = [r2.matrix_world @ v.co for v in me.vertices]
    bt = BVHTree.FromPolygons(hv, [tuple(p.vertices) for p in me.polygons])
    bb = BVHTree.FromPolygons([body.matrix_world @ v.co for v in mb.vertices],
                              [tuple(p.vertices) for p in mb.polygons])
    pairs = len(bt.overlap(bb))

    # ---- diagnose: where do the 176 head/body intersections sit?
    hits = bt.overlap(bb)
    hz = [float(hv[i].z) for i, _ in hits if i < len(hv)]
    hx = [float(hv[i].x) for i, _ in hits if i < len(hv)]

    diag = {'pairs': len(hits),
            'headSideZmin': round(min(hz), 3) if hz else None,
            'headSideZmax': round(max(hz), 3) if hz else None,
            'headSideAbsXmax': round(max(abs(v) for v in hx), 3) if hx else None,
            'collarLineZ': C_NECK}
    print('DIAG', json.dumps(diag))
    # ---- fix: widen the head neck to plug the collar opening (no hole visible)
    bmc = bmesh.new(); bmc.from_mesh(mb)
    ring = [v for v in bmc.verts if any(e.is_boundary for e in v.link_edges) and v.co.z > 0.5]
    collar_r = sum(math.hypot(v.co.x, v.co.y) for v in ring) / max(1, len(ring))
    bmc.free()
    bmh = bmesh.new(); bmh.from_mesh(me)
    r_target = collar_r + 0.004
    widened = 0
    for v in bmh.verts:
        w = r2.matrix_world @ v.co
        if 0.655 <= w.z <= 0.748:
            rr = math.hypot(w.x, w.y)
            if 0.0 < rr < r_target:
                k = r_target / rr
                v.co.x *= k
                v.co.y *= k
                widened += 1
    bmh.to_mesh(me); bmh.free(); me.update()
    hv3 = [r2.matrix_world @ v.co for v in me.vertices]
    bt3 = BVHTree.FromPolygons(hv3, [tuple(p.vertices) for p in me.polygons])
    pairs_after = len(bt3.overlap(bb))
    nsnap = widened
    print('COLLAR_FIX', 'collarR=%.4f' % collar_r, widened, diag['pairs'], '->', pairs_after)
    # render
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('AsmW')
    scene.world.use_nodes = True
    scene.world.node_tree.nodes['Background'].inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    H = 1.991
    k = H / 1.68
    for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                              ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                              ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('A.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('A.' + role, ld)
        scene.collection.objects.link(o); o.location = pos
        look_at(o, (0, 0, H / 2))
    cd = bpy.data.cameras.new('ACam'); cam = bpy.data.objects.new('ACam', cd)
    scene.collection.objects.link(cam); scene.camera = cam; cd.type = 'ORTHO'

    def shoot(name, center, scale, az):
        rad = math.radians(az)
        cam.location = (center[0] + 4 * math.sin(rad), center[1] - 4 * math.cos(rad), center[2])
        look_at(cam, center); cd.ortho_scale = scale
        scene.render.filepath = str(OUT / name)
        bpy.ops.render.render(write_still=True)

    for nm, az in [('front', 0), ('left45', -45), ('right45', 45),
                   ('left90', -90), ('right90', 90), ('back', 180)]:
        shoot(f'full_{nm}.png', (0, 0, H / 2), H * 1.08, az)
    for nm, az in [('front', 0), ('left45', -45), ('right45', 45),
                   ('left90', -90), ('right90', 90), ('back', 180)]:
        shoot(f'head_{nm}.png', (0, 0, 0.80), 0.62, az)
    shoot('neck_closeup.png', (0, 0, 0.70), 0.30, 0)

    stats = {'S': S, 'r2KeptFaces': kept_faces, 'r2TopAfter': round(float(xyz2[:, 2].max()), 4),
             'r2NeckBottomZ': round(float(xyz2[:, 2].min()), 4),
             'r2HeadHeight': round(float(xyz2[:, 2].max() - xyz2[:, 2].min()), 4),
             'cBodyFaces': body_faces, 'cNeckLine': C_NECK,
             'bvhpairsHeadBody': pairs, 'bvhpairsAfterCollarSnap': pairs_after, 'neckVertsWidened': nsnap, 'collarRingRadius': round(collar_r, 4),
             'headBodyRatio': round((float(xyz2[:, 2].max()) - C_NECK) / H, 4)}
    (OUT / 'asm-stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding='utf-8')
    print('COLLAR_OK', json.dumps(stats))


if __name__ == '__main__':
    main()

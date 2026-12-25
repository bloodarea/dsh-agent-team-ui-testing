"""R5-02 mask attempt: delete Body vertices covered by clothing (nearest-cloth < 10 mm),
re-measure body/cloth BVH overlap, re-render neutral+target front.

Run:
  blender -b --factory-startup --python-exit-code 1 --python masked_cloth_render.py -- \
      --blend <candidate.blend> --out <new run dir>
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

THRESH_M = 0.010


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def mesh(obj, dg):
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    v = [mw @ x.co for x in me.vertices]
    f = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return v, f


def cloth_union(scene, dg):
    allv, allf = [], []
    for o in scene.objects:
        if o.type == 'MESH' and o.name.startswith('Cloth.'):
            v, f = mesh(o, dg)
            off = len(allv)
            allv += v
            allf += [tuple(i + off for i in face) for face in f]
    return BVHTree.FromPolygons(allv, allf), allv, allf


def set_lights(scene, mode):
    table = {
        'neutral': {'Studio.Key': (420, (1.0, 1.0, 1.0)),
                    'Studio.Fill': (220, (1.0, 1.0, 1.0)),
                    'Studio.Rim': (300, (1.0, 1.0, 1.0))},
        'target': {'Studio.Key': (520, (1.0, 0.82, 0.62)),
                   'Studio.Fill': (120, (0.72, 0.80, 1.0)),
                   'Studio.Rim': (260, (0.9, 0.9, 1.0))},
    }[mode]
    for obj in scene.objects:
        if obj.type == 'LIGHT' and obj.name in table:
            e, c = table[obj.name]
            obj.data.energy = e
            obj.data.color = c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--blend', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)

    bpy.ops.wm.open_mainfile(filepath=str(opt.blend.resolve()))
    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    body = bpy.data.objects['Body']

    bt, cv, cf = cloth_union(scene, dg)
    bv = [body.matrix_world @ v.co for v in body.data.vertices]
    bf = [tuple(p.vertices) for p in body.data.polygons]
    pairs_before = len(BVHTree.FromPolygons(bv, bf).overlap(bt))
    dists = []
    for v in bv:
        hit = bt.find_nearest(v)
        dists.append(hit[3] if hit and hit[0] is not None else 1e9)

    # remove covered vertices
    bm = bmesh.new()
    bm.from_mesh(body.data)
    bm.verts.ensure_lookup_table()
    covered = [v for v in bm.verts if v.index < len(dists) and dists[v.index] <= THRESH_M]
    n_cov = len(covered)
    bmesh.ops.delete(bm, geom=covered, context='VERTS')
    n_v_after = len(bm.verts)
    n_f_after = len(bm.faces)
    bm.to_mesh(body.data)
    bm.free()
    body.data.update()
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()

    # re-measure BVH overlap body (masked) vs clothing union
    bv2, bf2 = mesh(body, dg)
    bt2 = BVHTree.FromPolygons(bv2, bf2)
    pairs_after = len(bt2.overlap(bt))

    # render neutral + target front
    cam = next(o for o in scene.objects if o.type == 'CAMERA')
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = 1.68 * 1.10
    cam.location = (0, -5, 0.84)
    look_at(cam, (0, 0, 0.84))
    renders = {}
    for mode in ('neutral', 'target'):
        set_lights(scene, mode)
        fp = out / f'masked_{mode}_front.png'
        scene.render.filepath = str(fp)
        bpy.ops.render.render(write_still=True)
        renders[mode] = fp.name

    rep = {'schema': 'v9_r5_realistic_mask.v1', 'blend': str(opt.blend),
           'thresholdM': THRESH_M,
           'bodyVertsBefore': len(bv), 'bodyVertsRemoved': n_cov,
           'bodyVertsAfter': n_v_after, 'bodyFacesAfter': n_f_after,
           'bvhPairsBefore': pairs_before, 'bvhPairsAfter': pairs_after,
           'renders': renders}
    (out / 'mask-report.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2),
                                           encoding='utf-8')
    print('MASK_RENDER_OK', json.dumps(rep, ensure_ascii=False))


if __name__ == '__main__':
    main()

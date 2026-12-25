"""R4-04: declared reusable classroom modules -> independent project load + instances.

Run (background Blender):
  blender -b --factory-startup --python module_instance_batch.py -- --source classroom.blend --out DIR

For each reusable panel entry declared for the classroom scene (panel-inventory P11..P15):
  1. collect the module's objects from the source scene;
  2. write them to their own module .blend (library);
  3. reset to an empty project and load the module library there;
  4. place an instance, then clone a second instance (shared mesh) moved/rotated;
  5. compare object count, triangles, world bbox, materials, dimensions.
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
from mathutils import Vector, Euler

MODULES = [
    ('P11', '阶梯连排塑料座椅', 'Chair.'),
    ('P12', '多媒体讲台', 'Lectern.'),
    ('P13', '推拉黑板与投影幕', 'Board.'),
    ('P14', '多媒体投影仪', 'Ceiling.Projector'),
    ('P15', '防盗铁窗', 'Window.'),
]


def world_bbox(objs):
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for o in objs:
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            lo.x, lo.y, lo.z = min(lo.x, w.x), min(lo.y, w.y), min(lo.z, w.z)
            hi.x, hi.y, hi.z = max(hi.x, w.x), max(hi.y, w.y), max(hi.z, w.z)
    return [round(v, 4) for v in (*lo, *hi)]


def signature(objs):
    tris = 0
    mats = set()
    for o in objs:
        o.data.calc_loop_triangles()
        tris += len(o.data.loop_triangles)
        for m in o.data.materials:
            if m:
                mats.add(m.name)
    return {'objects': len(objs), 'triangles': tris,
            'bboxWorld': world_bbox(objs), 'materials': sorted(mats)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--source', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)

    bpy.ops.wm.open_mainfile(filepath=str(opt.source))
    scene_objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    results = []
    for pid, label, prefix in MODULES:
        entry = {'panelId': pid, 'label': label, 'objectPrefix': prefix}
        objs = [o for o in scene_objs if o.name.startswith(prefix)]
        if not objs:
            entry.update({'ok': False, 'reason': 'no objects with prefix in source scene'})
            results.append(entry)
            continue
        entry['sourceObjects'] = len(objs)
        sig_before = signature(objs)
        entry['sourceSignature'] = sig_before

        lib = out / f'{pid}_module.blend'
        data = set(objs) | {o.data for o in objs} | {m for o in objs for m in o.data.materials if m}
        bpy.data.libraries.write(str(lib), data, path_remap='NONE', fake_user=True)
        entry['moduleBlend'] = lib.name

        # fresh empty project -> load the module library
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with bpy.data.libraries.load(str(lib)) as (data_from, data_to):
            data_to.objects = list(data_from.objects)
        loaded = [o for o in data_to.objects if o is not None]
        for o in loaded:
            bpy.context.scene.collection.objects.link(o)
        bpy.context.view_layer.update()
        sig_after = signature(loaded)

        # instance placement: move the loaded instance, then clone a second one
        root = Vector((0, 0, 0))
        for o in loaded:
            o.location = Vector((o.location.x + 2.0, o.location.y + 1.0, o.location.z))
        bpy.context.view_layer.update()
        moved = signature(loaded)
        clones = []
        for o in loaded:
            c = o.copy()
            c.data = o.data
            bpy.context.scene.collection.objects.link(c)
            clones.append(c)
        for c in clones:
            c.location = Vector((c.location.x + 1.5, c.location.y, c.location.z))
            c.rotation_euler = Euler((0, 0, 0.5), 'XYZ')
        bpy.context.view_layer.update()
        clone_sig = signature(clones)

        same_mesh = all(c.data is o.data for c, o in zip(clones, loaded))
        bbox_same_after_move = moved['bboxWorld'] == sig_after['bboxWorld']
        # moving by +2,+1 shifts the bbox; sizes must be preserved
        size_before = [round(sig_before['bboxWorld'][i + 3] - sig_before['bboxWorld'][i], 4) for i in range(3)]
        size_after = [round(moved['bboxWorld'][i + 3] - moved['bboxWorld'][i], 4) for i in range(3)]
        ok = (sig_after['objects'] == sig_before['objects']
              and sig_after['triangles'] == sig_before['triangles']
              and sig_after['materials'] == sig_before['materials']
              and size_after == size_before
              and same_mesh
              and clone_sig['objects'] == sig_before['objects']
              and clone_sig['materials'] == sig_before['materials'])
        entry.update({'ok': ok, 'loadedSignature': sig_after,
                      'movedBbox': moved['bboxWorld'], 'cloneBBox': clone_sig['bboxWorld'],
                      'sameMeshShared': same_mesh, 'sizeBefore': size_before,
                      'sizeAfter': size_after})
        results.append(entry)
        # back to the source file for the next module
        bpy.ops.wm.open_mainfile(filepath=str(opt.source))
        scene_objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']

    report = {'schema': 'module_instance_batch.v1', 'source': str(opt.source),
              'blender': bpy.app.version_string,
              'modules': results,
              'passed': sum(1 for r in results if r.get('ok')),
              'total': len(results)}
    (out / 'module_instance_batch.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('MODULE_BATCH_OK', report['passed'], '/', report['total'],
          [r['panelId'] for r in results if r.get('ok')])


if __name__ == '__main__':
    main()

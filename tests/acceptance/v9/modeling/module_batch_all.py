"""R4-04: all 30 declared reusable campus components, each in an independent project.

Run (background Blender):
  blender -b --factory-startup --python module_batch_all.py -- --map panel_module_map.json --out DIR

For each panel-inventory entry (P01..P30) the declared component's objects are
located in its source scene blend by name prefix, written to a standalone
module .blend (library), then loaded in an empty project, moved, and cloned as a
shared-mesh instance; object count / triangles / materials / size are compared.
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
from mathutils import Vector, Euler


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
    ap.add_argument('--map', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    mp = json.loads(opt.map.read_text(encoding='utf-8'))
    scenes = mp['scenes']
    results = []
    current_scene = None

    for entry in mp['entries']:
        src = scenes[entry['scene']]
        if current_scene != src:
            bpy.ops.wm.open_mainfile(filepath=str(Path(src).resolve()))
            current_scene = src
        scene_objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
        objs = [o for o in scene_objs
                if any(o.name.startswith(p) for p in entry['prefixes'])]
        rec = {'panelId': entry['panelId'], 'scene': entry['scene'], 'label': entry['label']}
        if not objs:
            rec.update({'ok': False, 'reason': 'no objects matched prefixes ' + ','.join(entry['prefixes'])})
            results.append(rec)
            continue
        sig_before = signature(objs)
        rec['sourceObjects'] = len(objs)
        rec['sourceSignature'] = sig_before

        lib = out / f"{entry['panelId']}_module.blend"
        data = set(objs) | {o.data for o in objs} | {m for o in objs for m in o.data.materials if m}
        bpy.data.libraries.write(str(lib), data, path_remap='NONE', fake_user=True)
        rec['moduleBlend'] = lib.name

        bpy.ops.wm.read_factory_settings(use_empty=True)
        with bpy.data.libraries.load(str(lib)) as (data_from, data_to):
            data_to.objects = list(data_from.objects)
        loaded = [o for o in data_to.objects if o is not None]
        for o in loaded:
            bpy.context.scene.collection.objects.link(o)
        bpy.context.view_layer.update()
        sig_after = signature(loaded)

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
        size_before = [round(sig_before['bboxWorld'][i + 3] - sig_before['bboxWorld'][i], 4) for i in range(3)]
        size_after = [round(moved['bboxWorld'][i + 3] - moved['bboxWorld'][i], 4) for i in range(3)]
        ok = (sig_after['objects'] == sig_before['objects']
              and sig_after['triangles'] == sig_before['triangles']
              and sig_after['materials'] == sig_before['materials']
              and size_after == size_before
              and same_mesh
              and clone_sig['objects'] == sig_before['objects']
              and clone_sig['materials'] == sig_before['materials'])
        rec.update({'ok': ok, 'loadedSignature': sig_after, 'sameMeshShared': same_mesh,
                    'sizeBefore': size_before, 'sizeAfter': size_after})
        results.append(rec)
        current_scene = None  # factory reset dropped the opened scene

    report = {'schema': 'module_batch_all.v1', 'blender': bpy.app.version_string,
              'map': str(opt.map),
              'modules': results,
              'passed': sum(1 for r in results if r.get('ok')),
              'failed': [r['panelId'] for r in results if not r.get('ok')],
              'total': len(results)}
    (out / 'module_batch_all.json').write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                               encoding='utf-8')
    print('MODULE_BATCH_ALL_OK', report['passed'], '/', report['total'], report['failed'])


if __name__ == '__main__':
    main()

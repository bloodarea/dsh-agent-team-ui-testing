"""Native Blender UV rewrap variants on a saved R8-02 low mesh. No rebake here."""
import argparse
import json
import sys
import time
from pathlib import Path

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).parent))
from r8_02_bake import clear_selection, dump_low


def unwrap(ob, method, degrees, margin):
    for layer in list(ob.data.uv_layers):
        ob.data.uv_layers.remove(layer)
    ob.data.uv_layers.new(name='BakeUV')
    clear_selection(ob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    if method == 'smart':
        result = bpy.ops.uv.smart_project(angle_limit=degrees * 3.141592653589793 / 180,
                                          island_margin=margin, margin_method='FRACTION',
                                          area_weight=0.2, correct_aspect=False, scale_to_bounds=True)
    else:
        bm = bmesh.from_edit_mesh(ob.data)
        for edge in bm.edges:
            edge.seam = not edge.is_manifold or edge.calc_face_angle(0) > degrees * 3.141592653589793 / 180
        bmesh.update_edit_mesh(ob.data)
        result = bpy.ops.uv.unwrap(method=method, margin=margin, margin_method='FRACTION',
                                   correct_aspect=False)
    bpy.ops.uv.select_all(action='SELECT')
    packed = bpy.ops.uv.pack_islands(rotate=True, margin_method='FRACTION', margin=margin,
                                     shape_method='CONCAVE', scale=True)
    bpy.ops.object.mode_set(mode='OBJECT')
    return sorted(result), sorted(packed)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('blend', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--preset', choices=('first', 'second'), default='second')
    a = p.parse_args(sys.argv[sys.argv.index('--') + 1:])
    bpy.ops.wm.open_mainfile(filepath=str(a.blend), load_ui=False, use_scripts=False)
    source = bpy.data.objects['LOW_HEAD']
    for ob in list(bpy.context.scene.objects):
        if ob != source:
            bpy.data.objects.remove(ob, do_unlink=True)
    if a.preset == 'first':
        trials = [('smart89', 'smart', 89, .001), ('smart75', 'smart', 75, .001),
                  ('angle75', 'ANGLE_BASED', 75, .001), ('angle55', 'ANGLE_BASED', 55, .001),
                  ('conformal75', 'CONFORMAL', 75, .001)]
    else:
        trials = [('smart60', 'smart', 60, .0005), ('smart45', 'smart', 45, .0005),
                  ('smart30', 'smart', 30, .0005), ('smart75', 'smart', 75, .0005),
                  ('angle45', 'ANGLE_BASED', 45, .0005), ('angle30', 'ANGLE_BASED', 30, .0005)]
    report = []
    for name, method, degrees, margin in trials:
        ob = source.copy()
        ob.data = source.data.copy()
        ob.name = name
        bpy.context.scene.collection.objects.link(ob)
        started = time.monotonic()
        row = {'name': name, 'method': method, 'degrees': degrees, 'margin': margin}
        print('TRIAL', row, flush=True)
        try:
            result, packed = unwrap(ob, method, degrees, margin)
            row.update({'unwrapResult': result, 'packResult': packed})
            dump_low(ob, a.output / name, None)
            row['status'] = 'finished'
        except Exception as exc:
            row.update({'status': 'failed', 'error': repr(exc)})
            if bpy.context.mode == 'EDIT_MESH':
                bpy.ops.object.mode_set(mode='OBJECT')
        row['seconds'] = time.monotonic() - started
        report.append(row)
        (a.output / 'trial-status.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    bpy.data.objects.remove(source, do_unlink=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(a.output / 'trials.blend'), compress=True)


if __name__ == '__main__':
    main()

"""R5 combo experiment - asset probe.

Read-only structural probe of the three input assets:
  r2   : tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb
  gen  : tests/acceptance/runs/v9-r5-r2head-gen-v1/generated_head.glb
  body : tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb

Prints one JSON blob (marker COMBO_PROBE_JSON) so the caller can capture it.

CLI:
  blender -b --factory-startup --python-exit-code 1 --python combo_probe.py -- --target all
"""
import sys
sys.dont_write_bytecode = True

import json
import argparse
from pathlib import Path

import bpy
import bmesh
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
R2 = ROOT / 'tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb'
GEN = ROOT / 'tests/acceptance/runs/v9-r5-r2head-gen-v1/generated_head.glb'
BODY = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb'


def world_coords(obj):
    me = obj.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(n, 3)
    M = np.array(obj.matrix_world)
    return co @ M[:3, :3].T + M[:3, 3]


def bbox_of(co):
    return [[round(float(x), 4) for x in co.min(axis=0)],
            [round(float(x), 4) for x in co.max(axis=0)]]


def obj_stats(obj):
    me = obj.data
    co = world_coords(obj)
    return {
        'name': obj.name,
        'faces': len(me.polygons),
        'verts': len(me.vertices),
        'bbox': bbox_of(co),
        'materials': [m.name if m else None for m in me.materials],
    }


def zprofile(obj, bands=40):
    co = world_coords(obj)
    z0, z1 = float(co[:, 2].min()), float(co[:, 2].max())
    rows = []
    for i in range(bands):
        a = z0 + (z1 - z0) * i / bands
        b = z0 + (z1 - z0) * (i + 1) / bands
        m = (co[:, 2] >= a) & (co[:, 2] < b)
        if not m.any():
            rows.append({'z': [round(a, 4), round(b, 4)], 'n': 0})
            continue
        sub = co[m]
        rows.append({
            'z': [round(a, 4), round(b, 4)],
            'n': int(m.sum()),
            'x': [round(float(sub[:, 0].min()), 4), round(float(sub[:, 0].max()), 4)],
            'y': [round(float(sub[:, 1].min()), 4), round(float(sub[:, 1].max()), 4)],
        })
    return {'z0': round(z0, 4), 'z1': round(z1, 4), 'bands': rows}


def loose_parts(obj, top=12):
    """Native loose-part separation; returns island stats (mesh is consumed)."""
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.separate(type='LOOSE')
    bpy.ops.object.mode_set(mode='OBJECT')
    parts = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    out = []
    for o in parts:
        st = obj_stats(o)
        out.append(st)
    out.sort(key=lambda r: r['faces'], reverse=True)
    return {'count': len(parts), 'top': out[:top],
            'totalFaces': int(sum(p['faces'] for p in out))}


def load(path):
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    new = [o for o in bpy.context.scene.objects if o not in before]
    return new


def probe_asset(path, tag, do_parts, bands=40):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = load(path)
    meshes = [o for o in objs if o.type == 'MESH']
    root = {
        'path': str(path.relative_to(ROOT)),
        'objects': [obj_stats(o) for o in objs if o.type == 'MESH'],
        'nonMesh': [{'name': o.name, 'type': o.type} for o in objs if o.type != 'MESH'],
    }
    main = max(meshes, key=lambda o: len(o.data.polygons))
    root['zprofile'] = zprofile(main, bands)
    if do_parts:
        root['parts'] = loose_parts(main)
    return {tag: root}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--target', default='all')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    out = {'blender': bpy.app.version_string}
    if args.target in ('all', 'r2'):
        out.update(probe_asset(R2, 'r2', True))
    if args.target in ('all', 'gen'):
        out.update(probe_asset(GEN, 'gen', True, bands=48))
    if args.target in ('all', 'body'):
        out.update(probe_asset(BODY, 'body', True))
    print('COMBO_PROBE_JSON ' + json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    main()

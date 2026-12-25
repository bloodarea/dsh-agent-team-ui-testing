"""R5 target inspection - Tripo head base model, structural pass.

Reads tests/acceptance/evidence/v9/tripo-input/tripo_head.blend and reports:
  objects / material slots / textures (size + colour space + packing)
  vertex-triangle counts, UV sets, bbox, head-to-body scale
  smooth-shading ratio
  connected components (loose parts) with their bboxes -> are eyes / glasses separate?

Writes runs/v9-r5-tripo-inspect-v1/structure.json

CLI:
  blender -b --factory-startup --python-exit-code 1 --python tripo_inspect.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-tripo-inspect-v1'


def world_coords(obj):
    me = obj.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(obj.matrix_world)
    return co @ M[:3, :3].T + M[:3, 3]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(SRC))
    sc = bpy.context.scene
    meshes = [o for o in sc.objects if o.type == 'MESH']
    report = {
        'source': str(SRC.relative_to(ROOT)),
        'scene': {
            'objects_total': len(sc.objects),
            'objects': [{'name': o.name, 'type': o.type,
                         'parent': o.parent.name if o.parent else None} for o in sc.objects],
            'mesh_objects': [o.name for o in meshes],
            'cameras': [o.name for o in sc.objects if o.type == 'CAMERA'],
            'lights': [o.name for o in sc.objects if o.type == 'LIGHT'],
        },
        'images': [], 'materials': [], 'meshes': [],
    }
    for im in bpy.data.images:
        report['images'].append({
            'name': im.name, 'size': list(im.size), 'colorspace': im.colorspace_settings.name,
            'packed': bool(im.packed_file), 'channels': im.channels, 'depth': im.depth,
            'bytes_in_mem': round(float(im.size[0] * im.size[1] * im.channels * 4) / 2 ** 20, 1),
        })
    for m in bpy.data.materials:
        nodes = []
        if m.use_nodes:
            for n in m.node_tree.nodes:
                d = {'type': n.type}
                if n.type == 'TEX_IMAGE' and n.image:
                    d['image'] = n.image.name
                    d['colorspace'] = n.image.colorspace_settings.name
                nodes.append(d)
        report['materials'].append({'name': m.name, 'use_nodes': m.use_nodes, 'nodes': nodes,
                                    'slots_on_meshes': sum(1 for o in meshes if m.name in [x.name for x in o.data.materials if x])})

    total_v = total_t = 0
    for o in meshes:
        me = o.data
        sm = np.empty(len(me.polygons), dtype=bool)
        me.polygons.foreach_get('use_smooth', sm)
        co = world_coords(o)
        lo, hi = co.min(axis=0), co.max(axis=0)
        total_v += len(me.vertices)
        total_t += len(me.polygons)
        report['meshes'].append({
            'object': o.name,
            'verts': len(me.vertices), 'polys': len(me.polygons),
            'uv_layers': [u.name for u in me.uv_layers],
            'vertex_colors': [c.name for c in me.color_attributes] if hasattr(me, 'color_attributes') else [],
            'material_slots': [s.material.name if s.material else None for s in o.material_slots],
            'bbox_world': [[round(float(v), 4) for v in lo], [round(float(v), 4) for v in hi]],
            'size': [round(float(v), 4) for v in (hi - lo)],
            'smooth_faces': int(sm.sum()), 'smooth_ratio': round(float(sm.mean()), 4),
            'shade_flat_faces': int((~sm).sum()),
            'has_custom_normals': bool(me.has_custom_normals),
        })
    report['totals'] = {'verts': total_v, 'tris': total_t}

    # head-to-body scale: treat the asset height as one head and compare with a 1.99 m figure
    if report['meshes']:
        h = report['meshes'][0]['size'][2]
        report['scale'] = {'asset_height': h,
                           'head_over_body_if_1p99m': round(h / 1.99, 4),
                           'note': 'Tripo 资产按自身高度归一；与 1.99 m 参考人对比仅作尺度参照'}

    # connected components (loose parts) on a duplicate, so the source is untouched
    dup = meshes[0].copy()
    dup.data = meshes[0].data.copy()
    sc.collection.objects.link(dup)
    for o in list(sc.objects):
        o.select_set(False)
    dup.select_set(True)
    bpy.context.view_layer.objects.active = dup
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.separate(type='LOOSE')
    bpy.ops.object.mode_set(mode='OBJECT')
    parts = [o for o in sc.objects if o.type == 'MESH' and o.name.startswith(dup.name)]
    rows = []
    for p in parts:
        co = world_coords(p)
        lo, hi = co.min(axis=0), co.max(axis=0)
        rows.append({'faces': len(p.data.polygons),
                     'bbox': [[round(float(v), 4) for v in lo], [round(float(v), 4) for v in hi]],
                     'center': [round(float(v), 4) for v in ((lo + hi) / 2)]})
    rows.sort(key=lambda r: r['faces'], reverse=True)
    report['islands'] = {'count': len(rows), 'top': rows[:20],
                         'note': '按 loose parts 拆分；>1 表示网格不是单连通'}

    (OUT / 'structure.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('TRIPO_STRUCT_OK ' + json.dumps({
        'objects': report['scene']['objects_total'], 'verts': total_v, 'tris': total_t,
        'images': [(i['name'].split('_')[0], i['size'], i['colorspace']) for i in report['images']],
        'smooth_ratio': report['meshes'][0]['smooth_ratio'],
        'size': report['meshes'][0]['size'], 'islands': report['islands']['count'],
    }))


if __name__ == '__main__':
    main()

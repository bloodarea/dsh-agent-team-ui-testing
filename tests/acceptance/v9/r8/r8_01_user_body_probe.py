"""Read-only inventory of the user-supplied bare-body MMD/Blender package.

Separates skin-like material candidates from the rest of the 261k-triangle
character mesh so the team can decide whether it is a usable bare-body truth
source, a quad template, or neither. Does not alter the supplied source.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = Path(args.out)
    obj = bpy.data.objects['Kanade-Original-Skin-Base_mesh']
    mesh = obj.data
    mats = [s.material.name if s.material else None for s in obj.material_slots]
    idx = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get('material_index', idx)
    counts = {mats[i] if i < len(mats) else str(i): int((idx == i).sum()) for i in sorted(set(idx.tolist()))}
    report = {'source': bpy.data.filepath, 'blender': bpy.app.version_string, 'object': obj.name,
              'vertices': len(mesh.vertices), 'edges': len(mesh.edges), 'polygons': len(mesh.polygons),
              'polygonTypes': {str(int(k)): int(v) for k, v in zip(*np.unique(
                  [len(p.vertices) for p in mesh.polygons], return_counts=True))},
              'materialSlots': len(mats), 'polygonsByMaterial': counts,
              'modifiers': [{'name': m.name, 'type': m.type, 'object': getattr(getattr(m, 'object', None), 'name', None),
                             'levels': getattr(m, 'levels', None)} for m in obj.modifiers],
              'armature': [o.name for o in bpy.data.objects if o.type == 'ARMATURE'],
              'armaturePosePosition': [o.data.pose_position for o in bpy.data.objects if o.type == 'ARMATURE'],
              'shapeKeyCount': len(mesh.shape_keys.key_blocks) if mesh.shape_keys else 0,
              'shapeKeyValues': {k.name: k.value for k in mesh.shape_keys.key_blocks if abs(k.value) > 1e-6} if mesh.shape_keys else {},
              'uvLayers': [x.name for x in mesh.uv_layers],
              'vertexGroups': len(obj.vertex_groups),
              'worldDimensions': list(obj.dimensions),
              'worldMatrix': [list(r) for r in obj.matrix_world]}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('USER_BODY_PROBE', json.dumps({k: report[k] for k in ('vertices', 'edges', 'polygons', 'materialSlots',
                                                                'modifiers', 'shapeKeyCount', 'uvLayers',
                                                                'vertexGroups', 'worldDimensions')}, ensure_ascii=False))


if __name__ == '__main__':
    main()

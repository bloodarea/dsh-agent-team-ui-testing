"""In-memory test: recover quads from the full supplied MMD character mesh.

The opened user copy is not saved by this script. Reports counts before/after
and optionally saves a derived working blend only under E:/DSH-R8-20261222.
This is a feasibility probe, not an R8-01 pass.
"""
import argparse
import json
from pathlib import Path
import sys

import bmesh
import bpy


def stat(mesh):
    counts = {3: 0, 4: 0, 'ngon': 0}
    for p in mesh.polygons:
        k = len(p.vertices)
        if k == 3: counts[3] += 1
        elif k == 4: counts[4] += 1
        else: counts['ngon'] += 1
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        edge_counts = {}
        for e in bm.edges: edge_counts[len(e.link_faces)] = edge_counts.get(len(e.link_faces), 0) + 1
        val = {}
        for v in bm.verts:
            k = len(v.link_edges); val[k] = val.get(k, 0) + 1
    finally:
        bm.free()
    return {'verts': len(mesh.vertices), 'edges': len(mesh.edges), 'faces': len(mesh.polygons),
            'faceSizes': counts, 'quadRatio': counts[4] / max(1, counts[4] + counts[3] + counts['ngon']),
            'edgeFaceCounts': edge_counts, 'valence': val}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--save-blend', default='')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    obj = bpy.data.objects['Kanade-Original-Skin-Base_mesh']
    before = stat(obj.data)
    for o in bpy.context.selected_objects:
        o.select_set(False)
    obj.select_set(True); bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    returned = bpy.ops.mesh.tris_convert_to_quads(face_threshold=.9, shape_threshold=1.2)
    bpy.ops.object.mode_set(mode='OBJECT')
    after = stat(obj.data)
    report = {'phase': 'in-memory tri-to-quad recovery on full supplied MMD mesh; not R8-01 acceptance',
              'source': bpy.data.filepath, 'object': obj.name, 'thresholds': [.9, 1.2],
              'returned': list(returned), 'before': before, 'after': after,
              'hasShapeKeys': bool(obj.data.shape_keys), 'shapeKeyCount': len(obj.data.shape_keys.key_blocks) if obj.data.shape_keys else 0,
              'armatureModifiers': [m.name for m in obj.modifiers if m.type == 'ARMATURE'],
              'vertexGroups': len(obj.vertex_groups)}
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('FULL_QUAD_TEST', json.dumps({'beforeFaces': before['faces'], 'afterFaces': after['faces'],
          'faceSizes': after['faceSizes'], 'quadRatio': after['quadRatio'], 'edgeFaceCounts': after['edgeFaceCounts'],
          'shapeKeyCount': report['shapeKeyCount'], 'vertexGroups': report['vertexGroups']}, ensure_ascii=False))
    if args.save_blend:
        bpy.ops.wm.save_as_mainfile(filepath=args.save_blend, compress=True)
        print('SAVED', args.save_blend)


if __name__ == '__main__':
    main()

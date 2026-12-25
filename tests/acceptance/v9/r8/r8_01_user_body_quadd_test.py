"""Test whether the supplied MMD bare-body triangle mesh recovers quads cleanly.

In-memory test on the extracted skin-like material subset; no supplied file is
modified. If original quads were triangulated for PMX, tris_to_quads may recover
structured loops. Reports raw topology before/after; not acceptance.
"""
import argparse
import json
from pathlib import Path
import sys

import bmesh
import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
E = ROOT / 'tests/acceptance/evidence/v9/r8/r8-01/user-body-probe'


def stats(mesh):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        edges = {}
        for e in bm.edges:
            edges[len(e.link_faces)] = edges.get(len(e.link_faces), 0) + 1
        faces = {}
        for f in bm.faces:
            faces[len(f.verts)] = faces.get(len(f.verts), 0) + 1
        return {'vertices': len(bm.verts), 'edges': len(bm.edges), 'faces': len(bm.faces), 'faceSizes': faces,
                'edgeFaceCounts': edges}
    finally:
        bm.free()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    a = np.load(E / 'body-skin.npz')
    v = a['vertices'].astype(np.float32)
    f = a['triangles'].astype(np.int32)
    mesh = bpy.data.meshes.new('KanadeSkinProbe')
    mesh.from_pydata([tuple(p) for p in v], [], [tuple(int(x) for x in tri) for tri in f])
    mesh.update()
    obj = bpy.data.objects.new('KanadeSkinProbe', mesh)
    bpy.context.collection.objects.link(obj)
    before = stats(mesh)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    results = []
    for th in [(.70, 1.05), (.9, 1.2), (1.0, 1.3)]:
        # recreate mesh for each fresh run, because tris_convert modifies in place
        mesh2 = bpy.data.meshes.new('KanadeSkinProbeTrial')
        mesh2.from_pydata([tuple(p) for p in v], [], [tuple(int(x) for x in tri) for tri in f])
        mesh2.update()
        o2 = bpy.data.objects.new('KanadeSkinProbeTrial', mesh2)
        bpy.context.collection.objects.link(o2)
        bpy.context.view_layer.objects.active = o2
        obj.select_set(False); o2.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        returned = bpy.ops.mesh.tris_convert_to_quads(face_threshold=th[0], shape_threshold=th[1])
        bpy.ops.object.mode_set(mode='OBJECT')
        st = stats(mesh2)
        st.update(thresholds=list(th), returned=list(returned))
        results.append(st)
        print('QUAD_TEST', json.dumps(st, ensure_ascii=False), flush=True)
        bpy.data.objects.remove(o2, do_unlink=True); bpy.data.meshes.remove(mesh2)
    report = {'phase': 'in-memory tri-to-quad recovery test on supplied MMD skin material subset; not acceptance',
              'sourceArrays': str(E / 'body-skin.npz'), 'before': before, 'trials': results}
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()

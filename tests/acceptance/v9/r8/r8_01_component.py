"""Analyze and retopologize the principal closed source component without whole-body voxel remesh."""
import argparse
import json
from pathlib import Path
import sys
import time
import traceback

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_01_retopo import (arrays, decimate, edge_flow, export_mesh, low_qa, mesh_stats,
                          normalize_seed, project, space, try_qf, write_json)


def labels(n, edges):
    parent = np.arange(n, dtype=np.int32)
    while len(edges):
        a, b = parent[edges[:, 0]], parent[edges[:, 1]]
        mask = a != b
        if not mask.any():
            break
        a, b = a[mask], b[mask]
        np.minimum.at(parent, np.maximum(a, b), np.minimum(a, b))
        while not np.array_equal(parent, parent[parent]):
            parent = parent[parent]
    return parent


def make(name, vertices, faces, matrix):
    mesh = bpy.data.meshes.new(name + '_Mesh')
    mesh.vertices.add(len(vertices))
    mesh.vertices.foreach_set('co', np.ascontiguousarray(vertices, dtype=np.float32).ravel())
    mesh.loops.add(len(faces)*3)
    mesh.loops.foreach_set('vertex_index', np.ascontiguousarray(faces, dtype=np.int32).ravel())
    mesh.polygons.add(len(faces))
    mesh.polygons.foreach_set('loop_start', np.arange(len(faces), dtype=np.int32)*3)
    mesh.polygons.foreach_set('loop_total', np.full(len(faces), 3, dtype=np.int32))
    mesh.update(calc_edges=True)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.matrix_world = matrix.copy()
    bpy.context.view_layer.update()
    return obj


def process(high, part, out, report):
    vertices, edges, loops, starts, counts = arrays(high.data)
    if not np.all(counts == 3):
        raise ValueError('Expected locked R7 triangle mesh')
    membership = labels(len(vertices), edges)
    roots, sizes = np.unique(membership, return_counts=True)
    order = np.argsort(sizes)[::-1]
    faces = loops.reshape(-1, 3)
    face_root = membership[faces[:, 0]]
    records = []
    for i in order[:10]:
        mask = membership == roots[i]
        world = space(vertices[mask], high.matrix_world)
        records.append({'vertices': int(sizes[i]), 'faces': int((face_root == roots[i]).sum()),
                        'boundsMinWorld': world.min(axis=0).tolist(), 'boundsMaxWorld': world.max(axis=0).tolist()})
    report['source'] = {'vertices': len(vertices), 'faces': len(faces), 'components': len(roots),
                        'largestComponents': records}
    root = roots[order[0]]
    mask = membership == root
    mapping = np.cumsum(mask, dtype=np.int32)-1
    selected_faces = mapping[faces[face_root == root]]
    component = make('R8_high_largest_' + part, vertices[mask], selected_faces, high.matrix_world)
    report['largestComponent'] = mesh_stats(component.data, component.matrix_world)
    report['largestFaceCoverageFraction'] = len(selected_faces)/len(faces)
    del vertices, edges, loops, starts, counts, membership, faces, face_root, mask, mapping, selected_faces
    obj = bpy.data.objects.new('R8_' + part + '_principal', component.data.copy())
    bpy.context.scene.collection.objects.link(obj)
    obj.matrix_world = high.matrix_world.copy()
    target = 8000 if part == 'SKIN' else 1200
    report['decimate'] = decimate(obj, target*5)
    report['seed'] = mesh_stats(obj.data, obj.matrix_world)
    report['seedNormalRepair'] = normalize_seed(obj)
    report['status'] = 'normal-repaired-seed'
    write_json(out / f'{part}_principal.json', report)
    export_mesh(obj.data, obj.matrix_world, out / f'{part}_principal_seed.npz')
    report['quadriFlow'] = try_qf(obj, target)
    write_json(out / f'{part}_principal.json', report)
    if not report['quadriFlow']['candidateProduced']:
        report['status'] = 'qf-failed'
        return
    report['projection'] = project(component, obj)
    report['result'] = mesh_stats(obj.data, obj.matrix_world)
    report['adapterQA'] = low_qa(obj)
    report['edgeFlow'] = edge_flow(obj.data, obj.matrix_world)
    export_mesh(obj.data, obj.matrix_world, out / f'{part}_principal_low.npz')
    sub = obj.modifiers.new('R8 subdivision preview', 'SUBSURF')
    sub.levels = 1
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    try:
        export_mesh(mesh, obj.matrix_world, out / f'{part}_principal_subdiv.npz')
    finally:
        evaluated.to_mesh_clear()
    obj.modifiers.remove(sub)
    obj['r8_source_sha256'] = report['sourceSha256']
    obj['r8_source_part'] = part
    scene = bpy.data.scenes.new('R8_principal_candidate')
    scene.collection.objects.link(obj)
    bpy.data.libraries.write(str(out / f'{part}_principal_candidate.blend'), {scene}, compress=True)
    bpy.data.scenes.remove(scene)
    report['status'] = 'partial-component-measured'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--asset', required=True)
    parser.add_argument('--parts', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--source-sha', required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    for part in args.parts.split(','):
        report = {'asset': args.asset, 'part': part+'_principal', 'sourceSha256': args.source_sha,
                  'status': 'started', 'scope': 'largest connected component only; other source parts unchanged'}
        start = time.perf_counter()
        try:
            process(bpy.data.objects[part], part, args.out, report)
        except Exception as exc:
            report.update(status='failed', error=str(exc), traceback=traceback.format_exc())
        report['elapsedSeconds'] = time.perf_counter()-start
        write_json(args.out / f'{part}_principal.json', report)
        print(json.dumps({'part': part, 'status': report['status'], 'error': report.get('error'),
                          'coverage': report.get('largestFaceCoverageFraction'),
                          'quadriFlow': report.get('quadriFlow')}), flush=True)


if __name__ == '__main__':
    main()

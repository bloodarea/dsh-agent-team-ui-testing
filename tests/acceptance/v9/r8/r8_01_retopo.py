"""R8-01 native Blender trial on locked R7 part work copies (background only)."""
import argparse
import gc
import json
from pathlib import Path
import sys
import time
import traceback

import bpy
import bmesh
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'tests' / 'acceptance' / 'v9' / '_internal_tools'))
import retopo_adapter as qa


PARTS = ['EYE_L', 'EYE_R', 'GLASSES', 'ORNAMENT', 'SHOES', 'CLOTHING', 'HAIR', 'SKIN']
TARGET = {'EYE_L': 500, 'EYE_R': 500, 'GLASSES': 1200, 'ORNAMENT': 1500,
          'SHOES': 3500, 'CLOTHING': 9000, 'HAIR': 10000, 'SKIN': 16000}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def flat(collection, prop, width, dtype):
    arr = np.empty(len(collection) * width, dtype=dtype)
    collection.foreach_get(prop, arr)
    return arr.reshape(-1, width) if width > 1 else arr


def arrays(mesh):
    return (flat(mesh.vertices, 'co', 3, np.float32), flat(mesh.edges, 'vertices', 2, np.int32),
            flat(mesh.loops, 'vertex_index', 1, np.int32), flat(mesh.polygons, 'loop_start', 1, np.int32),
            flat(mesh.polygons, 'loop_total', 1, np.int32))


def space(points, matrix):
    m = np.array(matrix, dtype=np.float64)
    return points @ m[:3, :3].T + m[:3, 3]


def components(n, edges):
    """Exact undirected connected components by parallel root hooking."""
    parent = np.arange(n, dtype=np.int32)
    while len(edges):
        a, b = parent[edges[:, 0]], parent[edges[:, 1]]
        mask = a != b
        if not mask.any():
            break
        a, b = a[mask], b[mask]
        np.minimum.at(parent, np.maximum(a, b), np.minimum(a, b))
        while True:
            compressed = parent[parent]
            if np.array_equal(compressed, parent):
                break
            parent = compressed
    return int(np.count_nonzero(parent == np.arange(n)))


def mesh_stats(mesh, matrix):
    v, edges, loops, starts, counts = arrays(mesh)
    edge_incidence = np.bincount(flat(mesh.loops, 'edge_index', 1, np.int32), minlength=len(edges))
    valence = np.bincount(edges.reshape(-1), minlength=len(v))
    world = space(v, matrix)
    hist = np.bincount(valence)
    f = len(counts)
    return {'vertexCount': len(v), 'faceCount': f, 'edgeCount': len(edges),
            'quadCount': int((counts == 4).sum()), 'quadRatio': float((counts == 4).sum() / f) if f else 0,
            'triangleCount': int((counts == 3).sum()), 'ngonCount': int((counts > 4).sum()),
            'boundaryEdges': int((edge_incidence == 1).sum()),
            'nonManifoldEdgesOverTwoFaces': int((edge_incidence > 2).sum()),
            'looseEdges': int((edge_incidence == 0).sum()), 'looseVertices': int((valence == 0).sum()),
            'connectedComponentsIncludingIsolated': components(len(v), edges),
            'valenceHistogram': {str(i): int(n) for i, n in enumerate(hist) if n},
            'nonFourValenceVertices': int((valence != 4).sum()), 'valence3': int((valence == 3).sum()),
            'valence5': int((valence == 5).sum()), 'valenceAbove5': int((valence > 5).sum()),
            'boundsMinWorld': world.min(axis=0).tolist(), 'boundsMaxWorld': world.max(axis=0).tolist()}


def quantiles(a):
    a = np.asarray(a)
    if not len(a):
        return None
    return {'min': float(a.min()), 'p50': float(np.quantile(a, 0.5)),
            'p95': float(np.quantile(a, 0.95)), 'max': float(a.max()), 'mean': float(a.mean())}


def edge_flow(mesh, matrix):
    v, edges, loops, starts, counts = arrays(mesh)
    v = space(v, matrix)
    adjacency = [[] for _ in v]
    for a, b in edges:
        adjacency[a].append(b)
        adjacency[b].append(a)
    opposition = []
    for i, neighbors in enumerate(adjacency):
        if len(neighbors) != 4:
            continue
        directions = v[neighbors] - v[i]
        norms = np.linalg.norm(directions, axis=1)
        if (norms <= 1e-12).any():
            continue
        directions /= norms[:, None]
        angles = np.degrees(np.arccos(np.clip(directions @ directions.T, -1, 1)))
        pairing = max((angles[0, a] + angles[b, c], min(angles[0, a], angles[b, c]))
                      for a, b, c in ((1, 2, 3), (2, 1, 3), (3, 1, 2)))
        opposition.append(180 - pairing[1])
    edge_index = flat(mesh.loops, 'edge_index', 1, np.int32)
    links = [[] for _ in edges]
    for start in starts[counts == 4]:
        e = edge_index[start:start+4]
        for a, b in ((e[0], e[2]), (e[1], e[3])):
            links[a].append(b)
            links[b].append(a)
    seen = set()
    closed, opened, branched = [], [], []
    for start, neighbors in enumerate(links):
        if not neighbors or start in seen:
            continue
        stack = [start]
        seen.add(start)
        group = []
        while stack:
            a = stack.pop()
            group.append(a)
            for b in links[a]:
                if b not in seen:
                    seen.add(b)
                    stack.append(b)
        degrees = [len(links[a]) for a in group]
        if all(d == 2 for d in degrees):
            closed.append(len(group))
        elif max(degrees) > 2:
            branched.append(len(group))
        else:
            opened.append(len(group))
    normals = flat(mesh.polygons, 'normal', 3, np.float32)
    incidence = [[] for _ in edges]
    for face_i, (start, count) in enumerate(zip(starts, counts)):
        for edge in edge_index[start:start+count]:
            incidence[edge].append(face_i)
    dihedrals = [np.degrees(np.arccos(np.clip(np.dot(normals[a], normals[b]), -1, 1)))
                 for f in incidence if len(f) == 2 for a, b in [f]]
    return {'regularVertexOppositeDirectionDeviationDegrees': quantiles(opposition),
            'regularVertexSamples': len(opposition), 'adjacentFaceNormalAngleDegrees': quantiles(dihedrals),
            'quadOppositeEdgeClosedRingCount': len(closed), 'closedRingEdgeCounts': quantiles(closed),
            'openQuadRingCount': len(opened), 'openRingEdgeCounts': quantiles(opened),
            'branchedQuadRingCount': len(branched), 'edgesInAnyQuadRing': len(seen),
            'definition': 'Opposition minimizes deviation from straight continuation at valence-4 vertices; '
                          'opposite-edge graph crosses each quad. Rings are geometric candidates, not anatomy labels.'}


def select(obj):
    bpy.ops.object.select_all(action='DESELECT')
    obj.hide_set(False)
    obj.hide_viewport = False
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def clone(high, name):
    obj = bpy.data.objects.new(name, high.data.copy())
    bpy.context.scene.collection.objects.link(obj)
    obj.matrix_world = high.matrix_world.copy()
    obj.data.materials.clear()
    for uv in list(obj.data.uv_layers):
        obj.data.uv_layers.remove(uv)
    return obj


def delete_mesh(obj):
    mesh = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if mesh.users == 0:
        bpy.data.meshes.remove(mesh)


def decimate(obj, desired):
    start = time.perf_counter()
    before = len(obj.data.polygons)
    if before > desired:
        select(obj)
        mod = obj.modifiers.new('R8 decimate seed', 'DECIMATE')
        mod.ratio = max(0.001, min(1.0, desired / before))
        mod.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=mod.name)
    return {'inputFaces': before, 'outputFaces': len(obj.data.polygons), 'target': desired,
            'seconds': time.perf_counter() - start}


def try_qf(obj, target):
    select(obj)
    start = time.perf_counter()
    before = len(obj.data.polygons)
    try:
        result = bpy.ops.object.quadriflow_remesh(use_mesh_symmetry=False, use_preserve_sharp=False,
                                                use_preserve_boundary=True, target_faces=target,
                                                seed=0)
        response = sorted(result)
        count = len(obj.data.polygons)
        direct_quads = sum(p.loop_total == 4 for p in obj.data.polygons)
        ok = 'FINISHED' in result and count > 0 and direct_quads / count >= 0.9
        return {'returned': response, 'inputFaces': before, 'outputFaces': count,
                'quadCount': direct_quads, 'candidateProduced': ok,
                'seconds': time.perf_counter() - start}
    except RuntimeError as exc:
        return {'error': str(exc), 'candidateProduced': False, 'inputFaces': before,
                'seconds': time.perf_counter() - start}


def normalize_seed(obj):
    """Diagnose the manifold-vertex and face-winding gate on a seed only."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    before = {'nonManifoldVertices': sum(not v.is_manifold for v in bm.verts),
              'nonContiguousTwoFaceEdges': sum(e.is_manifold and not e.is_contiguous for e in bm.edges),
              'wireEdges': sum(e.is_wire for e in bm.edges)}
    loose = [e for e in bm.edges if e.is_wire]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='EDGES')
    isolated = [v for v in bm.verts if not v.link_edges]
    if isolated:
        bmesh.ops.delete(bm, geom=isolated, context='VERTS')
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    after = {'nonManifoldVertices': sum(not v.is_manifold for v in bm.verts),
             'nonContiguousTwoFaceEdges': sum(e.is_manifold and not e.is_contiguous for e in bm.edges),
             'wireEdges': sum(e.is_wire for e in bm.edges)}
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    bpy.context.view_layer.update()
    return {'before': before, 'after': after, 'method': 'delete wire/isolated data, recalculate face winding on seed'}


def bmesh_manifold(mesh):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        return {'nonManifoldVertices': sum(not v.is_manifold for v in bm.verts),
                'nonContiguousTwoFaceEdges': sum(e.is_manifold and not e.is_contiguous for e in bm.edges),
                'nonManifoldEdgesIncludingBoundaryAndWire': sum(not e.is_manifold for e in bm.edges),
                'wireEdges': sum(e.is_wire for e in bm.edges)}
    finally:
        bm.free()


def tri_join(obj):
    select(obj)
    start = time.perf_counter()
    before = len(obj.data.polygons)
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        bpy.ops.mesh.select_all(action='SELECT')
        result = bpy.ops.mesh.tris_convert_to_quads(face_threshold=0.70, shape_threshold=1.05)
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    return {'returned': sorted(result), 'inputFaces': before, 'outputFaces': len(obj.data.polygons),
            'seconds': time.perf_counter() - start}


def project(high, low):
    start = time.perf_counter()
    deps = bpy.context.evaluated_depsgraph_get()
    high_tree = BVHTree.FromObject(high, deps)
    matrix = np.array(high.matrix_world, dtype=np.float64)[:3, :3]
    pre = []
    for vert in low.data.vertices:
        hit, _, _, _ = high_tree.find_nearest(vert.co)
        if hit is not None:
            pre.append(np.linalg.norm(matrix @ np.array(hit - vert.co)))
            vert.co = hit
    low.data.update()
    bpy.context.view_layer.update()
    post = []
    for vert in low.data.vertices:
        hit, _, _, _ = high_tree.find_nearest(vert.co)
        if hit is not None:
            post.append(np.linalg.norm(matrix @ np.array(hit - vert.co)))
    del high_tree
    gc.collect()
    low_tree = BVHTree.FromObject(low, bpy.context.evaluated_depsgraph_get())
    reverse = []
    stride = max(1, len(high.data.vertices) // 15000)
    for i in range(0, len(high.data.vertices), stride):
        co = high.data.vertices[i].co
        hit, _, _, _ = low_tree.find_nearest(co)
        if hit is not None:
            reverse.append(np.linalg.norm(matrix @ np.array(hit - co)))
    return {'nearestHighSurfaceBeforeWorldUnits': quantiles(pre),
            'nearestHighSurfaceAfterWorldUnits': quantiles(post),
            'sampledHighVertexToLowSurfaceWorldUnits': quantiles(reverse),
            'projectedVertices': len(pre), 'lowVertexCount': len(low.data.vertices),
            'reverseSamples': len(reverse), 'reverseStride': stride,
            'seconds': time.perf_counter() - start,
            'method': 'nearest_point BVH on unchanged high part; reverse samples every stride-th high vertex'}


def export_mesh(mesh, matrix, filename):
    v, edges, loops, starts, counts = arrays(mesh)
    np.savez_compressed(filename, vertices=space(v, matrix).astype(np.float32), edges=edges,
                        loops=loops, starts=starts, counts=counts)


def low_qa(obj):
    v, _, _, _, _ = arrays(obj.data)
    faces = [list(face.vertices) for face in obj.data.polygons]
    return qa.mesh_qa(space(v, obj.matrix_world), faces)


def process_part(high, part, out, report):
    report['sourceObject'] = high.name
    report['sourceMatrixWorld'] = [list(row) for row in high.matrix_world]
    report['source'] = mesh_stats(high.data, high.matrix_world)
    print(f'PART {part} SOURCE {report["source"]["faceCount"]}', flush=True)
    write_json(out / f'{part}.json', report)
    target = TARGET[part]
    low = clone(high, f'R8_{part}')
    report['seedDecimate'] = decimate(low, target * 5)
    report['seed'] = mesh_stats(low.data, low.matrix_world)
    export_mesh(low.data, low.matrix_world, out / f'{part}_seed.npz')
    qf = try_qf(low, target)
    report['quadriFlow'] = qf
    print(f'PART {part} QF {qf}', flush=True)
    write_json(out / f'{part}.json', report)
    if not qf['candidateProduced'] and report['seed']['boundaryEdges'] == 0:
        report['seedNormalRepair'] = normalize_seed(low)
        report['quadriFlowAfterNormalRepair'] = try_qf(low, target)
        qf = report['quadriFlowAfterNormalRepair']
    if qf['candidateProduced']:
        report['route'] = 'Decimate + QuadriFlow' if 'seedNormalRepair' not in report else 'Decimate + normal repair + QuadriFlow'
    else:
        # Retry on actual small part with native voxel remesh only. Full skin is never voxel-remeshed.
        if part in {'EYE_L', 'EYE_R', 'GLASSES', 'ORNAMENT'}:
            delete_mesh(low)
            low = clone(high, f'R8_{part}')
            stage = time.perf_counter()
            local_v = flat(low.data.vertices, 'co', 3, np.float32)
            diagonal = float(np.linalg.norm(local_v.max(axis=0) - local_v.min(axis=0)))
            low.data.remesh_voxel_size = diagonal / 100
            select(low)
            try:
                result = bpy.ops.object.voxel_remesh()
                report['localVoxelTrial'] = {'returned': sorted(result), 'voxelSizeLocal': diagonal / 100,
                                             'seconds': time.perf_counter() - stage,
                                             'mesh': mesh_stats(low.data, low.matrix_world)}
                report['localVoxelNormalRepair'] = normalize_seed(low)
                report['localVoxelQuadriFlow'] = try_qf(low, target)
            except RuntimeError as exc:
                report['localVoxelTrial'] = {'error': str(exc), 'seconds': time.perf_counter() - stage}
        if report.get('localVoxelQuadriFlow', {}).get('candidateProduced'):
            report['route'] = 'local separate-part voxel + QuadriFlow (reconstruction risk)'
        else:
            delete_mesh(low)
            low = clone(high, f'R8_{part}')
            report['fallbackDecimate'] = decimate(low, target * 2)
            report['fallbackTriJoin'] = tri_join(low)
            report['route'] = 'Decimate + triangle joining (fallback; no authored anatomical flow)'
    report['beforeProjection'] = mesh_stats(low.data, low.matrix_world)
    report['projection'] = project(high, low)
    report['afterProjection'] = mesh_stats(low.data, low.matrix_world)
    report['afterProjection']['bmeshManifold'] = bmesh_manifold(low.data)
    report['adapterQA'] = low_qa(low)
    report['edgeFlow'] = edge_flow(low.data, low.matrix_world)
    export_mesh(low.data, low.matrix_world, out / f'{part}_low.npz')
    low['r8_source_part'] = high.name
    low['r8_route'] = report['route']
    low['r8_source_sha256'] = report['sourceSha256']
    for face in low.data.polygons:
        face.use_smooth = True
    sub = low.modifiers.new('R8 subdivision preview', 'SUBSURF')
    sub.levels = 1
    evaluated = low.evaluated_get(bpy.context.evaluated_depsgraph_get())
    submesh = evaluated.to_mesh()
    try:
        export_mesh(submesh, low.matrix_world, out / f'{part}_subdiv.npz')
        report['subdivisionPreview'] = {'vertices': len(submesh.vertices), 'faces': len(submesh.polygons),
                                        'levels': 1, 'method': 'Catmull-Clark evaluated copy'}
    finally:
        evaluated.to_mesh_clear()
    low.modifiers.remove(sub)
    # Save individual result as a standalone scene. Original high stays in its immutable input copy.
    scene = bpy.data.scenes.new(f'R8_{part}_candidate')
    scene.collection.objects.link(low)
    bpy.data.libraries.write(str(out / f'{part}_candidate.blend'), {scene}, compress=True)
    bpy.data.scenes.remove(scene)
    report['candidateBlend'] = str(out / f'{part}_candidate.blend')
    report['status'] = 'candidate-measured'
    write_json(out / f'{part}.json', report)
    print(f'PART {part} DONE route={report["route"]} quads={report["afterProjection"]["quadRatio"]}', flush=True)
    return low


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--asset', required=True)
    parser.add_argument('--parts', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--source-sha', required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    objects = [obj for obj in bpy.context.scene.objects if obj.type == 'MESH']
    inventory = [{'name': obj.name, 'vertices': len(obj.data.vertices), 'faces': len(obj.data.polygons),
                  'matrixWorld': [list(row) for row in obj.matrix_world]} for obj in objects]
    operators = {}
    for name, op in [('quadriflow', bpy.ops.object.quadriflow_remesh),
                     ('voxel', bpy.ops.object.voxel_remesh), ('triJoin', bpy.ops.mesh.tris_convert_to_quads)]:
        rna = op.get_rna_type()
        operators[name] = [p.identifier for p in rna.properties]
    report = {'asset': args.asset, 'sourceCopy': bpy.data.filepath, 'sourceSha256': args.source_sha,
              'blender': bpy.app.version_string, 'operators': operators,
              'modifierTypes': [p.identifier for p in bpy.types.Modifier.bl_rna.properties['type'].enum_items
                                if p.identifier in {'DECIMATE', 'REMESH', 'SHRINKWRAP', 'SUBSURF'}],
              'objects': inventory, 'parts': {}}
    write_json(args.out / 'inventory.json', report)
    print(json.dumps(inventory), flush=True)
    requested = PARTS if args.parts == 'all' else args.parts.split(',')
    outputs = []
    for part in requested:
        matches = [obj for obj in objects if obj.name.upper() == part or
                   obj.name.upper().endswith('_' + part) or obj.name.upper().startswith(part + '_')]
        part_report = {'part': part, 'asset': args.asset, 'sourceSha256': args.source_sha, 'status': 'started'}
        if len(matches) != 1:
            part_report.update(status='unresolved', matchedObjects=[obj.name for obj in matches])
        else:
            try:
                result = process_part(matches[0], part, args.out, part_report)
                outputs.append(result)
            except Exception as exc:
                part_report.update(status='failed', error=str(exc), traceback=traceback.format_exc())
                print(part_report['traceback'], flush=True)
        write_json(args.out / f'{part}.json', part_report)
        report['parts'][part] = {'status': part_report['status'], 'report': f'{part}.json'}
        write_json(args.out / 'inventory.json', report)
        gc.collect()
    if outputs:
        scene = bpy.data.scenes.new('R8_low_candidates')
        for obj in outputs:
            scene.collection.objects.link(obj)
        bpy.data.libraries.write(str(args.out / 'candidate_parts.blend'), {scene}, compress=True)
        bpy.data.scenes.remove(scene)
    print(json.dumps(report['parts']), flush=True)


if __name__ == '__main__':
    main()

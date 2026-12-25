"""Explicit ring retopology of real R7 skin cross sections and local deformation.

Each vertex is ray-projected onto the unchanged R7 source. The patches have
intentionally open ends and are not welded into the full skin candidate.
"""
import argparse
import json
import math
from pathlib import Path
import sys
import time
import traceback

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_01_retopo import arrays, edge_flow, export_mesh, mesh_stats, qa, quantiles, space, write_json


def rotate(vectors, angle, axis):
    axis = np.asarray(axis, dtype=float)
    return vectors * np.cos(angle)[..., None] + np.cross(axis, vectors) * np.sin(angle)[..., None] + (
        vectors @ axis)[..., None] * axis * (1 - np.cos(angle)[..., None])


def deform(points, faces, pivot, axis, degrees, halfblend, upper):
    angle = math.radians(degrees)
    height = points[:, 2] - pivot[2]
    t = np.clip((height if upper else -height) / (2*halfblend) + 0.5, 0, 1)
    weights = t*t*(3-2*t)
    bent = points + weights[:, None] * (rotate(points-pivot, angle, axis) + pivot - points)
    result = qa.deformation_stats(points, bent, faces.tolist())
    tris = np.concatenate((faces[:, [0, 1, 2]], faces[:, [0, 2, 3]]), axis=0)
    base = points[tris]
    changed = bent[tris]
    normal = np.cross(base[:, 1]-base[:, 0], base[:, 2]-base[:, 0])
    current = np.cross(changed[:, 1]-changed[:, 0], changed[:, 2]-changed[:, 0])
    # Compare with the expected direction under the local rotation field, not the rest normal.
    expected = rotate(normal, weights[tris].mean(axis=1)*angle, axis)
    denominator = np.linalg.norm(current, axis=1)*np.linalg.norm(expected, axis=1)
    alignment = np.divide(np.sum(current*expected, axis=1), denominator,
                          out=np.zeros(len(tris)), where=denominator > 1e-20)
    ratio = np.linalg.norm(current, axis=1) / np.maximum(np.linalg.norm(normal, axis=1), 1e-20)
    result.update({'test': 'two-transform linear-blend local deformation with smoothstep weights',
                   'angleDegrees': degrees, 'axisWorld': list(axis), 'pivotWorld': pivot.tolist(),
                   'halfBlendWidthWorld': halfblend, 'movingSide': 'upper' if upper else 'lower',
                   'triangleAreaRatio': quantiles(ratio), 'triangleNormalAlignment': quantiles(alignment),
                   'flippedTriangles': int((alignment <= 0).sum()),
                   'collapsedTrianglesBelow20PercentArea': int((ratio < 0.2).sum()),
                   'triangleCount': len(tris)})
    return bent, result


def intersection(tree, matrix, center, direction, max_distance):
    inverse = matrix.inverted()
    local_origin = inverse @ Vector(center)
    local_dir = inverse.to_3x3() @ Vector(direction)
    hit, _, _, distance = tree.ray_cast(local_origin, local_dir.normalized(), max_distance*local_dir.length)
    if hit is None:
        return None
    return np.array(matrix @ hit), float(distance)


def nearest_distance(tree, matrix, world):
    local = matrix.inverted() @ Vector(world)
    hit, _, _, _ = tree.find_nearest(local)
    return float(np.linalg.norm(np.asarray(matrix @ hit)-world)) if hit is not None else None


def mesh_object(name, points, faces):
    mesh = bpy.data.meshes.new(name + '_Mesh')
    mesh.from_pydata(points.tolist(), [], faces.tolist())
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def build_patch(name, high, high_world, tree, heights, selection, n, out, report, angle, axis, upper):
    matrix = high.matrix_world
    rings, centers, sections = [], [], []
    for z in heights:
        choose = (np.abs(high_world[:, 2]-z) < 0.0012) & selection
        sample = high_world[choose]
        if len(sample) < 12:
            raise ValueError(f'Insufficient high skin vertices near z={z:.5f}: {len(sample)}')
        xy_bounds = np.quantile(sample[:, :2], [0.01, 0.99], axis=0)
        center = np.array([*xy_bounds.mean(axis=0), z])
        max_dist = float(np.linalg.norm(xy_bounds[1]-xy_bounds[0]))
        ring = []
        for i in range(n):
            theta = 2*math.pi*i/n
            direction = (math.cos(theta), math.sin(theta), 0.)
            hit = intersection(tree, matrix, center, direction, max_dist)
            if hit is None:
                raise ValueError(f'No radial high-surface intersection at z={z:.5f}, angle={i*360/n:.1f}')
            world, distance = hit
            if not (xy_bounds[0] - 0.006 <= world[:2]).all() or not (world[:2] <= xy_bounds[1] + 0.006).all():
                raise ValueError(f'Ray escaped local cross-section at z={z:.5f}')
            ring.append(world)
        ring = np.asarray(ring)
        radius = np.linalg.norm(ring-center, axis=1)
        sections.append({'zWorld': float(z), 'sampledHighVertices': len(sample),
                         'centerWorld': center.tolist(), 'radiusWorld': quantiles(radius),
                         'xyBoundsP01P99': xy_bounds.tolist()})
        rings.append(ring)
        centers.append(center)
    points = np.concatenate(rings)
    faces = np.array([(j*n+i, j*n+(i+1)%n, (j+1)*n+(i+1)%n, (j+1)*n+i)
                      for j in range(len(heights)-1) for i in range(n)], dtype=np.int32)
    obj = mesh_object(name, points, faces)
    for j in range(len(heights)):
        group = obj.vertex_groups.new(name=f'LOOP_{name}_{j:02d}')
        group.add(list(range(j*n, (j+1)*n)), 1, 'REPLACE')
    group = obj.vertex_groups.new(name='RG_' + name)
    group.add(list(range(len(points))), 1, 'REPLACE')
    obj['r8_source_sha256'] = report['sourceSha256']
    obj['r8_source_part'] = 'SKIN'
    for face in obj.data.polygons:
        face.use_smooth = True
    report['crossSections'] = sections
    report['mesh'] = mesh_stats(obj.data, obj.matrix_world)
    report['adapterQA'] = qa.mesh_qa(points, faces.tolist())
    report['edgeFlow'] = edge_flow(obj.data, obj.matrix_world)
    report['authoredRings'] = {'count': len(rings), 'verticesPerRing': n, 'boundaryRings': 2,
                               'interiorPoleCount': 0 if report['mesh']['valenceHistogram'].get('4') ==
                               (len(rings)-2)*n else None}
    after = [nearest_distance(tree, matrix, p) for p in points]
    low_tree = BVHTree.FromPolygons(points.tolist(), faces.tolist(), all_triangles=False)
    crop = high_world[selection & (high_world[:, 2] > heights[0]) & (high_world[:, 2] < heights[-1])]
    stride = max(1, len(crop)//20000)
    reverse = [low_tree.find_nearest(Vector(p))[3] for p in crop[::stride]]
    report['projection'] = {'projectedLowVertices': len(points), 'lowVertexToHighSurfaceWorldUnits': quantiles(after),
                            'highCropVertices': len(crop), 'reverseSamples': len(reverse),
                            'reverseStride': stride, 'sampledHighCropToLowSurfaceWorldUnits': quantiles(reverse)}
    export_mesh(obj.data, obj.matrix_world, out / f'{name}_low.npz')
    sub = obj.modifiers.new('R8 subdivision preview', 'SUBSURF')
    sub.levels = 1
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    submesh = evaluated.to_mesh()
    try:
        export_mesh(submesh, obj.matrix_world, out / f'{name}_subdiv.npz')
        sub_v = space(arrays(submesh)[0], obj.matrix_world)
        report['subdivisionPreview'] = {'vertices': len(sub_v), 'faces': len(submesh.polygons),
            'subdividedVertexToHighSurfaceWorldUnits': quantiles([nearest_distance(tree, matrix, v) for v in sub_v])}
    finally:
        evaluated.to_mesh_clear()
    obj.modifiers.remove(sub)
    pivot = centers[len(centers)//2]
    bent, deformation = deform(points, faces, pivot, axis, angle, (heights[-1]-heights[0])*0.3, upper)
    report['deformation'] = deformation
    bent_object = mesh_object(name + '_BENT', bent, faces)
    export_mesh(bent_object.data, bent_object.matrix_world, out / f'{name}_bent.npz')
    scene = bpy.data.scenes.new(name + '_local')
    scene.collection.objects.link(obj)
    scene.collection.objects.link(bent_object)
    bent_object.hide_render = True
    bent_object.hide_viewport = True
    bpy.data.libraries.write(str(out / f'{name}_candidate.blend'), {scene}, compress=True)
    bpy.data.scenes.remove(scene)
    report['status'] = 'local-patch-measured'
    report['candidateBlend'] = str(out / f'{name}_candidate.blend')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--asset', required=True)
    parser.add_argument('--parts', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--source-sha', required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    high = bpy.data.objects['SKIN']
    world = space(arrays(high.data)[0], high.matrix_world)
    eye = bpy.data.objects['EYE_L']
    eye_z = float(space(arrays(eye.data)[0], eye.matrix_world)[:, 2].mean())
    tree = BVHTree.FromObject(high, bpy.context.evaluated_depsgraph_get())
    center_y = float((world[:, 1].min()+world[:, 1].max())/2)
    definitions = {
        'KNEE_L': (np.linspace(-0.205, -0.105, 11), world[:, 1] > center_y, 24, 45, (0., 1., 0.), False),
        'KNEE_R': (np.linspace(-0.205, -0.105, 11), world[:, 1] < center_y, 24, 45, (0., 1., 0.), False),
        'NECK': (np.linspace(eye_z-0.082, eye_z-0.052, 9), np.abs(world[:, 1]-center_y) < 0.042,
                 24, 35, (0., 0., 1.), True),
    }
    for name in args.parts.split(','):
        start = time.perf_counter()
        heights, mask, n, angle, axis, upper = definitions[name]
        report = {'asset': args.asset, 'part': name, 'sourceSha256': args.source_sha,
                  'sourceObject': high.name, 'sourceVertices': len(high.data.vertices),
                  'sourceFaces': len(high.data.polygons), 'sourceBoundsWorld': [world.min(axis=0).tolist(),
                  world.max(axis=0).tolist()], 'eyeCenterZWorld': eye_z, 'centerYWorld': center_y,
                  'requestHeightsWorld': heights.tolist(), 'status': 'started',
                  'regionBasis': 'Knee approximate height from verified R7 front silhouette; neck relative to actual eye Z. '
                                 'Actual cross-sections subsequently measured from high skin. Open ends deliberate.'}
        try:
            build_patch(name, high, world, tree, heights, mask, n, args.out, report, angle, axis, upper)
        except Exception as exc:
            report.update(status='failed', error=str(exc), traceback=traceback.format_exc())
        report['elapsedSeconds'] = time.perf_counter()-start
        write_json(args.out / f'{name}.json', report)
        print(json.dumps({'part': name, 'status': report['status'], 'error': report.get('error')}), flush=True)


if __name__ == '__main__':
    main()

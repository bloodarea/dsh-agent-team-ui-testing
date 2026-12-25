"""Internal, read-only evaluated motion diagnostics. See the motion fixture README."""

import csv
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np

# Use the kit's bounded candidate stream and its local SAT depth definition.
# The aggregate report alone cannot identify a witness point or loose part.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'targets/three-d'))
try:
    from dsh_blender_kit import qa
finally:
    sys.path.pop(0)


def _parts(faces, count):
    """Connected by shared vertex INDEX, never by nearby world positions."""
    parent = list(range(count))

    def root(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for face in faces:
        for i in face[1:]:
            a, b = root(face[0]), root(i)
            parent[max(a, b)] = min(a, b)
    return [root(f[0]) for f in faces]


def _witnesses(a, b, na, nb, eps):
    """Interior samples of the common interval of the two plane cuts."""
    axis = np.cross(na, nb)
    size = np.linalg.norm(axis)
    if size < 1e-10:
        return []
    axis /= size

    def cut(tri, origin, normal):
        signed = (tri - origin) @ normal
        points = [p for p, d in zip(tri, signed) if abs(d) <= eps]
        for i, d in enumerate(signed):
            if d * signed[i-1] < 0:
                points.append(tri[i] + (tri[i-1] - tri[i]) * d / (d - signed[i-1]))
        return points

    x, y = cut(a, b[0], nb), cut(b, a[0], na)
    if not x or not y:
        return []
    u, v = (np.asarray(c) - x[0] for c in (x, y))
    s, t = u @ axis, v @ axis
    lo, hi = max(s.min(), t.min()), min(s.max(), t.max())
    if hi - lo <= eps:
        return []
    return [x[0] + axis * (lo + (hi-lo)*f) for f in (.5, .1, .9)]


def _collisions(vertices, faces, ids, polygons, parts, locate):
    """Unique original polygon pairs; no self+cross aggregate or visibility waiver."""
    triangles = vertices[faces]
    edges = np.roll(triangles, -1, axis=1) - triangles
    normals = np.cross(edges[:, 0], -edges[:, 2])
    lengths = np.linalg.norm(edges, axis=2)
    areas = np.linalg.norm(normals, axis=1)
    eps = max(1e-12, float(np.ptp(vertices, axis=0).max() * np.finfo(float).eps * 64))
    if np.any(areas <= eps * lengths.max(axis=1)) or np.any(lengths <= eps):
        raise ValueError('degenerate evaluated triangle; collision coverage unavailable')
    normals /= areas[:, None]
    edges /= lengths[:, :, None]
    rows = {'self': {}, 'cross': {}}
    rank = ['contact', 'outside', 'occluded', 'unresolved', 'visible']
    tests = 0
    stream = qa._self_aabb_pairs(triangles.min(axis=1), triangles.max(axis=1), eps)
    for n, (i, j) in enumerate(stream, 1):
        if n > qa._SELF_MAX_CANDIDATES:
            raise RuntimeError('AABB candidate budget exceeded')
        p, q = ids[i], ids[j]
        if not polygons[p].isdisjoint(polygons[q]):
            continue
        tests += 1
        if tests > qa._SELF_MAX_NARROW_PHASE:
            raise RuntimeError('SAT test budget exceeded')
        a, b = triangles[i], triangles[j]
        depth = qa._self_triangle_depth(a, b, edges[i], edges[j], normals[i], normals[j], eps)
        if depth is None:
            continue
        kind = 'self' if parts[p] == parts[q] else 'cross'
        row = rows[kind].setdefault((p, q), {
            'polygons': [p, q], 'parts': [parts[p], parts[q]], 'depthBU': 0.,
            'visibility': 'contact', 'sample': None})
        row['depthBU'] = max(row['depthBU'], depth)
        if not depth or row['visibility'] == 'visible':
            continue
        points = _witnesses(a, b, normals[i], normals[j], eps)
        for point in points or [None]:
            sample = locate(point) if point is not None else {'visibility': 'unresolved'}
            if rank.index(sample['visibility']) > rank.index(row['visibility']):
                row.update(visibility=sample['visibility'], sample=sample)
    result = {}
    for kind, pairs in rows.items():
        hits = list(pairs.values())
        result[kind] = {key: sum(h['visibility'] == key for h in hits) for key in rank}
        result[kind].update(penetrations=sum(h['depthBU'] > 0 for h in hits), pairs=hits)
    return result


def _mesh(obj, graph):
    ev = obj.evaluated_get(graph)
    mesh = ev.to_mesh()
    try:
        mesh.calc_loop_triangles()
        if not mesh.loop_triangles or len(mesh.loop_triangles) > qa._SELF_MAX_TRIANGLES:
            raise ValueError(f'{obj.name}: empty mesh or triangle budget exceeded')
        if len(mesh.vertices) > qa._SELF_MAX_VERTICES:
            raise ValueError(f'{obj.name}: vertex budget exceeded')
        world = ev.matrix_world
        vertices = np.array([tuple(world @ v.co) for v in mesh.vertices], dtype=float)
        if not np.isfinite(vertices).all():
            raise ValueError(f'{obj.name}: non-finite geometry')
        return (vertices, [tuple(f.vertices) for f in mesh.polygons],
                [tuple(t.vertices) for t in mesh.loop_triangles],
                [t.polygon_index for t in mesh.loop_triangles])
    finally:
        ev.to_mesh_clear()


def _project(vertices, view, projection, near, far):
    local = vertices @ view[:3, :3].T + view[:3, 3]
    clip = local @ projection[:, :3].T + projection[:, 3]
    depth = -local[:, 2]
    valid = (clip[:, 3] > 0) & (depth >= near) & (depth <= far)
    ndc = clip[valid, :2] / clip[valid, 3:4]
    if not np.isfinite(ndc).all():
        raise ValueError('invalid camera projection')
    maximum = float(np.abs(ndc).max()) if len(ndc) else None
    return {'maxAbsNDC': maximum, 'depthClipped': int((~valid).sum()),
            'outsideXY': int(np.any(np.abs(ndc) > 1., axis=1).sum()),
            'inFrame': bool(valid.all() and maximum is not None and maximum <= 1.)}


def _camera(camera, graph, render, surfaces):
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    ev = camera.evaluated_get(graph)
    data = ev.data
    if data.type not in ('PERSP', 'ORTHO') or render.use_border:
        raise ValueError('requires a perspective or orthographic camera without render border')
    world = np.array(ev.matrix_world.normalized())
    view = np.linalg.inv(world)
    projection = np.array(ev.calc_matrix_camera(
        graph, x=render.resolution_x, y=render.resolution_y,
        scale_x=render.pixel_aspect_x, scale_y=render.pixel_aspect_y))
    near, far = data.clip_start, data.clip_end
    trees = [(name, BVHTree.FromPolygons(v.tolist(), triangles, all_triangles=True))
             for name, (v, _, triangles, _) in surfaces.items()]

    def locate(point):
        sample = {'world': point.tolist(), 'visibility': 'outside'}
        if not _project(point[None], view, projection, near, far)['inFrame']:
            return sample
        forward = -world[:3, 2]
        delta = point - world[:3, 3]
        depth = delta @ forward
        ray = forward if data.type == 'ORTHO' else delta / depth
        origin = point - (depth-near)*ray
        length = np.linalg.norm(point-origin)
        # Ignore the seam hit itself, not a nearer occluder on the same mesh.
        slack = max(1e-6, length*1e-5)
        if length <= slack:
            return dict(sample, visibility='unresolved')
        for name, tree in trees:
            hit = tree.ray_cast(Vector(origin), Vector(ray).normalized(), float(length-slack))
            if hit[0] is not None:
                return dict(sample, visibility='occluded', blocker=name)
        return dict(sample, visibility='visible')

    info = {'name': camera.name, 'type': data.type, 'view': view.tolist(),
            'projection': projection.tolist(), 'clip': [near, far],
            'resolution': [render.resolution_x, render.resolution_y, render.resolution_percentage]}
    return info, locate, lambda v: _project(v, view, projection, near, far)


def _geometry(subjects, surfaces, baseline, project):
    vertices, faces, ids, polygons, parts = [], [], [], {}, {}
    metrics = {}
    offset = 0
    for name in subjects:
        v, poly, tri, original = surfaces[name]
        if offset + len(v) > qa._SELF_MAX_VERTICES or len(faces)+len(tri) > qa._SELF_MAX_TRIANGLES:
            raise RuntimeError('combined subject geometry budget exceeded')
        roots = _parts(poly, len(v))
        for k, face in enumerate(poly):
            polygons[name, k] = {offset+i for i in face}
            parts[name, k] = (name, roots[k])
        vertices.append(v)
        faces.extend(tuple(offset+i for i in t) for t in tri)
        ids.extend((name, k) for k in original)
        offset += len(v)
        a, b, c = v[np.asarray(tri)].transpose(1, 0, 2)
        area = np.bincount(original, np.linalg.norm(np.cross(b-a, c-a), axis=1)/2,
                           minlength=len(poly))
        edges = np.array([(i, f[k-1]) for f in poly for k, i in enumerate(f)])
        lengths = np.linalg.norm(v[edges[:, 0]]-v[edges[:, 1]], axis=1)
        if name not in baseline:
            if area.min() <= 0 or lengths.min() <= 0:
                raise ValueError(f'{name}: degenerate baseline')
            baseline[name] = (v, poly, area, lengths)
        previous, old_poly, old_area, old_lengths = baseline[name]
        if previous.shape != v.shape or old_poly != poly:
            raise ValueError(f'{name}: topology changed; cannot compare to baseline')
        metrics[name] = {**project(v), 'parts': len(set(roots)),
                         'minAreaRatio': float((area/old_area).min()),
                         'maxEdgeRatio': float((lengths/old_lengths).max()),
                         'maxDisplacementBU': float(np.linalg.norm(v-previous, axis=1).max()),
                         'geometrySha256': hashlib.sha256(v.astype('<f8').tobytes() +
                             json.dumps(poly, separators=(',', ':')).encode()).hexdigest()}
    return metrics, (np.concatenate(vertices), np.array(faces), ids, polygons, parts)


def _joint_angle(rig, bone, graph):
    ev = rig.evaluated_get(graph)
    child = ev.pose.bones[bone]
    if not child.parent:
        raise ValueError(f'{bone}: joint needs a parent')
    world = ev.matrix_world.to_3x3()
    a, b = (world @ (p.tail-p.head) for p in (child.parent, child))
    return math.degrees(a.angle(b))


def probe(subjects, poses, camera, *, occluders=(), joints=(), min_area=.05, max_edge=3.):
    """Sample [(integer frame, pose name), ...] in order. First pose is reference.

    Objects, camera and optional (armature object, child bone name) tuples are
    supplied by the caller. All declared meshes are opaque double-sided blockers;
    only subjects are checked for collisions and cropping. No implicit scene sweep.
    Invalid input, missing samples, budget overflow and evaluation errors raise.
    """
    import bpy

    scene = bpy.context.scene
    subjects, occluders, poses, joints = map(list, (subjects, occluders, poses, joints))
    objects = subjects + occluders
    names = [obj.name for obj in subjects]
    if not names or len({o.name for o in objects}) != len(objects):
        raise ValueError('requires subjects and distinct subjects/occluders')
    if any(o.type != 'MESH' for o in objects) or camera.type != 'CAMERA':
        raise ValueError('requires mesh objects and a camera')
    # Linking several newly created fixture objects does not refresh the
    # view-layer name table until evaluation; refresh before validating inputs.
    bpy.context.view_layer.update()
    missing = [o.name for o in objects+[camera]+[r for r, _ in joints]
               if o.name not in bpy.context.view_layer.objects]
    if missing:
        raise ValueError('all inputs must be in current view layer: ' + ', '.join(missing))
    if not (2 <= len(poses) <= 250 and len({f for f, _ in poses}) == len(poses)) or any(
            type(f) is not int or not scene.frame_start <= f <= scene.frame_end or
            not isinstance(label, str) or not label.strip() for f, label in poses):
        raise ValueError('requires 2..250 distinct in-range integer frames with pose labels')
    if not 0 < min_area <= 1 or not 1 <= max_edge < math.inf:
        raise ValueError('invalid deformation thresholds')
    samples, baseline = [], {}
    original, subframe = scene.frame_current, scene.frame_subframe
    try:
        for frame, label in poses:
            scene.frame_set(frame)
            bpy.context.view_layer.update()
            if scene.frame_current != frame or scene.frame_subframe != 0:
                raise RuntimeError(f'failed to sample frame {frame}')
            graph = bpy.context.evaluated_depsgraph_get()
            surfaces = {o.name: _mesh(o, graph) for o in objects}
            info, locate, project = _camera(camera, graph, scene.render, surfaces)
            metrics, geometry = _geometry(names, surfaces, baseline, project)
            collisions = _collisions(*geometry, locate)
            checks = {'inFrame': all(m['inFrame'] for m in metrics.values()),
                      'area': all(m['minAreaRatio'] >= min_area for m in metrics.values()),
                      'stretch': all(m['maxEdgeRatio'] <= max_edge for m in metrics.values()),
                      'self': not collisions['self']['penetrations'],
                      'cross': not collisions['cross']['penetrations']}
            angles = [{'rig': rig.name, 'bone': bone, 'angleDeg': _joint_angle(rig, bone, graph)}
                      for rig, bone in joints]
            samples.append({'frame': frame, 'pose': label, 'camera': info, 'meshes': metrics,
                            'joints': angles, **collisions, 'checks': checks, 'ok': all(checks.values())})
    finally:
        scene.frame_set(original, subframe=subframe)
        bpy.context.view_layer.update()
    moving = any(m['maxDisplacementBU'] > 1e-7 for s in samples for m in s['meshes'].values())
    return {'schema': 'deformation_probe.v1', 'blender': bpy.app.version_string,
            'toolSha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'subjects': names, 'occluders': [o.name for o in occluders],
            'thresholds': {'minAreaRatio': min_area, 'maxEdgeRatio': max_edge},
            'sampledMotion': moving, 'samples': samples,
            'ok': moving and all(s['ok'] for s in samples)}


def write_report(report, directory):
    """Write new evidence only. JSON is authoritative; CSV/SVG are diagnostics."""
    path = Path(directory)
    text = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)
    path.mkdir(parents=True, exist_ok=False)
    (path/'report.json').write_text(text, encoding='utf-8')
    kinds = ('self', 'cross')
    columns = ('penetrations', 'visible', 'occluded', 'outside', 'unresolved', 'contact')
    samples = report['samples']
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="860" height="{64+28*len(samples)}">',
           '<rect width="100%" height="100%" fill="#fafafa"/>',
           '<g font-family="monospace" font-size="14" fill="#253545">',
           '<text x="12" y="24">Frame   Self (visible/occluded)   Cross (visible/occluded)   Max |NDC|    Checks</text>']
    with (path/'frames.csv').open('x', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['frame', 'maxAbsNDC', 'depthClipped', 'minAreaRatio', 'maxEdgeRatio'] +
                        [kind+'_'+col for kind in kinds for col in columns] + ['failed'])
        for i, s in enumerate(samples):
            metrics = s['meshes'].values()
            ndc = max((m['maxAbsNDC'] for m in metrics if m['maxAbsNDC'] is not None), default=None)
            failed = ','.join(key for key, ok in s['checks'].items() if not ok)
            writer.writerow([s['frame'], ndc, sum(m['depthClipped'] for m in metrics),
                             min(m['minAreaRatio'] for m in metrics), max(m['maxEdgeRatio'] for m in metrics)] +
                            [s[k][col] for k in kinds for col in columns] + [failed])
            values = [s['frame']] + [f"{s[k]['penetrations']} ({s[k]['visible']}/{s[k]['occluded']})"
                                      for k in kinds] + ['n/a' if ndc is None else f'{ndc:.4f}', failed or 'OK']
            y = 52+28*i
            color = '#167254' if s['ok'] else '#b03532'
            svg.append(f'<circle cx="8" cy="{y-5}" r="4" fill="{color}"/>')
            for x, value in zip((18, 80, 300, 520, 620), values):
                svg.append(f'<text x="{x}" y="{y}">{value}</text>')
    (path/'frames.svg').write_text('\n'.join(svg+['</g></svg>']), encoding='utf-8')

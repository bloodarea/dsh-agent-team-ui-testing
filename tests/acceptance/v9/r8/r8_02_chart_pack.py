"""Non-overlapping planar charts on real decimated triangles, packed with pixel gutters.

Adjacent triangles are grown into a chart only while their normals agree with
the projection plane and their projected interiors are pairwise disjoint.
Chart bounding rectangles are packed without intersection. This is a fallback
when the native Blender atlas and xatlas trials fail their measured UV checks.
"""
import argparse
from collections import defaultdict, deque
import hashlib
import json
from pathlib import Path
import sys
import time

from numba import njit
import numpy as np
from scipy.spatial import ConvexHull, QhullError


@njit
def triangle_overlap(a, b):
    for triangle in (a, b):
        for i in range(3):
            dx = triangle[(i + 1) % 3, 0] - triangle[i, 0]
            dy = triangle[(i + 1) % 3, 1] - triangle[i, 1]
            length = np.sqrt(dx * dx + dy * dy)
            if length < 1e-15:
                continue
            av = (a[:, 0] * dy - a[:, 1] * dx) / length
            bv = (b[:, 0] * dy - b[:, 1] * dx) / length
            if min(av.max(), bv.max()) - max(av.min(), bv.min()) <= 1e-12:
                return False
    return True


def geometry(dump):
    co = np.load(dump / 'mesh00_co.npy')
    faces = np.load(dump / 'mesh00_verts.npy')
    points = co[faces].astype(np.float64)
    original_area = np.linalg.norm(np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]), axis=1) / 2
    keys = np.sort(faces, axis=1)
    unique = np.sort(np.unique(keys, axis=0, return_index=True)[1])
    faces = faces[unique]
    areas = original_area[unique]
    valid = areas > 1e-14
    faces = faces[valid]
    used, inverse = np.unique(faces.ravel(), return_inverse=True)
    info = {'sourceFaceCount': len(points), 'duplicateFacesRemoved': len(points) - len(unique),
            'tinyFacesRemoved': int((~valid).sum()), 'tinyFacesAreaM2': float(areas[~valid].sum()),
            'sourceAreaM2': float(original_area.sum()), 'cleanedAreaM2': float(areas[valid].sum()),
            'cleanedFaceCount': len(faces), 'cleanedVertexCount': len(used)}
    return co[used], inverse.reshape(-1, 3).astype(np.int32), info


def tighten_rectangles(result, uv):
    """Select a minimum-area bounding rectangle orientation of each chart's convex hull."""
    tightened = []
    for indices, _ in result:
        points = np.unique(uv[indices].reshape(-1, 2), axis=0)
        if len(points) > 3:
            try:
                hull = points[ConvexHull(points).vertices]
            except QhullError:
                hull = points
        else:
            hull = points
        edges = np.roll(hull, -1, axis=0) - hull
        lengths = np.linalg.norm(edges, axis=1)
        axes = edges[lengths > 0] / lengths[lengths > 0, None]
        # x-axis is parallel to a convex hull edge for a minimum-area oriented rectangle.
        axes = np.concatenate((np.array([[1., 0.]]), axes), axis=0)
        perpendicular = np.stack([-axes[:, 1], axes[:, 0]], axis=1)
        x = hull @ axes.T
        y = hull @ perpendicular.T
        best = np.argmin(np.ptp(x, axis=0) * np.ptp(y, axis=0))
        basis = np.stack([axes[best], perpendicular[best]], axis=1)
        values = uv[indices] @ basis
        origin = values.min(axis=(0, 1))
        size = values.max(axis=(0, 1)) - origin
        uv[indices] = values - origin
        tightened.append((indices, size))
    return tightened, uv


def charts(co, faces, max_angle):
    p = co[faces].astype(np.float64)
    cross = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    area2 = np.linalg.norm(cross, axis=1)
    normal = cross / area2[:, None]
    neighbors = [[] for _ in faces]
    edge_to_faces = defaultdict(list)
    for f, tri in enumerate(faces):
        for i in range(3):
            edge_to_faces[tuple(sorted((int(tri[i]), int(tri[(i + 1) % 3]))))].append(f)
    for linked in edge_to_faces.values():
        if len(linked) == 2:
            a, b = linked
            neighbors[a].append(b)
            neighbors[b].append(a)
    assigned = np.zeros(len(faces), dtype=bool)
    all_uv = np.zeros((len(faces), 3, 2), dtype=np.float64)
    result = []
    cell_size = max(1e-5, float(np.median(np.sqrt(area2))))
    threshold = np.cos(np.radians(max_angle))
    rejected_overlap = 0
    for seed in np.argsort(-area2):
        if assigned[seed]:
            continue
        n = normal[seed]
        anchor = p[seed, 0]
        u = p[seed, 1] - anchor
        u /= np.linalg.norm(u)
        v = np.cross(n, u)
        basis = np.stack([u, v], axis=1)
        grid = defaultdict(list)
        visited = {int(seed)}
        queue = deque([int(seed)])
        local_faces = []
        while queue:
            face = queue.popleft()
            if assigned[face] or np.dot(normal[face], n) < threshold:
                continue
            projected = (p[face] - anchor) @ basis
            lo = np.floor(projected.min(axis=0) / cell_size).astype(int)
            hi = np.floor(projected.max(axis=0) / cell_size).astype(int)
            cells = [(x, y) for x in range(lo[0], hi[0] + 1) for y in range(lo[1], hi[1] + 1)]
            candidates = {a for cell in cells for a in grid[cell]}
            if any(triangle_overlap(projected, all_uv[a]) for a in candidates):
                rejected_overlap += 1
                continue
            assigned[face] = True
            all_uv[face] = projected
            local_faces.append(face)
            for cell in cells:
                grid[cell].append(face)
            for adj in neighbors[face]:
                if adj not in visited and not assigned[adj]:
                    visited.add(adj)
                    queue.append(adj)
        if not local_faces:
            raise RuntimeError('seed triangle was not charted')
        indices = np.asarray(local_faces, dtype=np.int32)
        uv = all_uv[indices]
        origin = uv.min(axis=(0, 1))
        size = uv.max(axis=(0, 1)) - origin
        all_uv[indices] -= origin
        result.append((indices, size))
    return result, all_uv, rejected_overlap


@njit
def shelf_pack(dims, order, resolution):
    """Best-fit shelves, rectangles placed at disjoint integer-pixel coordinates."""
    n = len(dims)
    shelf_y = np.zeros(n, np.int32)
    shelf_height = np.zeros(n, np.int32)
    shelf_x = np.zeros(n, np.int32)
    ns = 0
    height = 0
    placed = np.zeros((n, 2), np.int32)
    for i in order:
        w, h = dims[i]
        if w > resolution or h > resolution:
            return False, placed
        best = -1
        best_remaining = resolution + 1
        for s in range(ns):
            remaining = resolution - shelf_x[s] - w
            if remaining >= 0 and h <= shelf_height[s] and remaining < best_remaining:
                best = s
                best_remaining = remaining
        if best == -1:
            if height + h > resolution:
                return False, placed
            best = ns
            ns += 1
            shelf_y[best] = height
            shelf_height[best] = h
            height += h
        placed[i, 0] = shelf_x[best]
        placed[i, 1] = shelf_y[best]
        shelf_x[best] += w
    return True, placed


def pack_charts(result, uv, resolution, padding):
    sizes = np.array([size for _, size in result])
    rotate = sizes[:, 1] > sizes[:, 0]
    rotated_sizes = sizes.copy()
    rotated_sizes[rotate] = rotated_sizes[rotate, ::-1]

    def pack(scale):
        dims = np.maximum(1, np.ceil(rotated_sizes * scale).astype(np.int32)) + 2 * padding
        order = np.lexsort((-dims[:, 0], -dims[:, 1]))
        ok, coords = shelf_pack(dims, order, resolution)
        return ok, coords, dims

    lo = 0.0
    area = float(np.prod(sizes, axis=1).sum())
    hi = resolution / np.sqrt(area)
    best = None
    for _ in range(14):
        scale = (hi + lo) / 2
        ok, coords, dims = pack(scale)
        if ok:
            best = scale, coords, dims
            lo = scale
        else:
            hi = scale
    if best is None:
        raise RuntimeError('all charts do not fit at requested resolution and padding')
    scale, coords, dims = best
    packed_uv = np.zeros_like(uv)
    for i, (x, y) in enumerate(coords):
        indices, size = result[i]
        values = uv[indices] * scale
        if rotate[i]:
            # 90 degree rotation preserves winding.
            values = np.stack([size[1] * scale - values[..., 1], values[..., 0]], axis=-1)
        values += np.array([x + padding, y + padding])
        packed_uv[indices] = values / resolution
    return packed_uv.astype(np.float32), scale, float(np.prod(dims, axis=1).sum()) / resolution ** 2


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dump', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--resolution', type=int, default=2048)
    p.add_argument('--padding', type=int, default=4)
    p.add_argument('--angle', type=float, default=65)
    p.add_argument('--tighten-rectangles', action='store_true')
    p.add_argument('--preflight-bake-size', type=int, help='also measure UV coverage, seam count and SAT overlap independently at the desired bake size')
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    t = time.monotonic()
    co, faces, report = geometry(a.dump)
    print('geometry', report, flush=True)
    result, uv, rejected = charts(co, faces, a.angle)
    if a.tighten_rectangles:
        result, uv = tighten_rectangles(result, uv)
    print('charts', len(result), 'overlap-rejected', rejected, flush=True)
    chart_seconds = time.monotonic() - t
    packed, scale, rect_area = pack_charts(result, uv, a.resolution, a.padding)
    for key, arr in [('co', co), ('faces', faces), ('uv', packed)]:
        path = a.output / f'{key}.npy'
        np.save(path, arr)
        with path.open('rb') as f:
            report[key + 'Sha256'] = hashlib.file_digest(f, 'sha256').hexdigest()
    sizes = np.array([len(indices) for indices, _ in result], dtype=np.int32)
    report.update({'method': 'planar chart adjacency + pairwise convex SAT interior disjointness + integer-pixel disjoint best-fit shelves',
                   'sourceDump': str(a.dump), 'maxProjectionNormalDeviationDegrees': a.angle,
                   'minimumAreaChartRectangles': a.tighten_rectangles,
                   'chartCount': len(result), 'singleFaceCharts': int((sizes == 1).sum()),
                   'largestChartFaces': int(sizes.max()), 'rejectedCandidateOverlaps': rejected,
                   'resolution': a.resolution, 'paddingPixels': a.padding, 'worldToPixelScale': scale,
                   'packedRectAreaFraction': rect_area, 'chartSeconds': chart_seconds,
                   'elapsedSeconds': time.monotonic() - t, 'status': 'finished',
                   'limitations': ['planar projection distorts oblique faces', 'original geometry unchanged except duplicate and tiny invalid faces removed']})
    (a.output / 'atlas.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2), flush=True)
    if a.preflight_bake_size:
        from r8_02_uv_stats import stats
        from r8_02_overlap import measure

        edge_vertices = np.sort(np.stack((faces, np.roll(faces, -1, axis=1)), axis=-1).reshape(-1, 2), axis=1)
        unique_edges, inverse = np.unique(edge_vertices, axis=0, return_inverse=True)
        size = a.preflight_bake_size
        provisional = [{'texels': size * size, 'material': 'provisional', 'baseColorImages': [],
                        'size': [size, size]}]
        uv_stats = stats(co, faces, inverse.reshape(-1, 3).astype(np.int32), packed,
                         np.ones(len(faces), np.bool_), np.zeros(len(unique_edges), np.bool_),
                         np.zeros(len(faces), np.int32), provisional, size, 1e-6)
        (a.output / 'preflight-uv.json').write_text(json.dumps(uv_stats, indent=2), encoding='utf-8')
        sat = measure(packed, 1e-8, 128)
        sat['input'] = str(a.output / 'uv.npy')
        (a.output / 'exact-overlap.json').write_text(json.dumps(sat, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()

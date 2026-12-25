"""Measure topology-aware UV seams/islands and finite-resolution UV occupancy offline.

Requires NumPy and Numba. Input is a dump made by r8_02_dump.py. The overlap
test is explicitly sampled (not an exact triangle-intersection test).
"""
import argparse
import json
from pathlib import Path
import time

import numpy as np
from numba import njit


@njit
def root(parent, index):
    while parent[index] >= 0:
        p = parent[index]
        if parent[p] >= 0:
            parent[index] = parent[p]
        index = p
    return index


@njit
def join(parent, a, b):
    a = root(parent, a)
    b = root(parent, b)
    if a != b:
        if parent[a] > parent[b]:
            a, b = b, a
        parent[a] += parent[b]
        parent[b] = a


@njit
def continuity(verts, edges, uv, count_edges, included, eps):
    n = len(verts)
    parent = np.full(n, -1, np.int32)
    first = np.full(count_edges, -1, np.int32)
    prev = np.full(3 * n, -1, np.int32)
    incidence = np.zeros(count_edges, np.uint8)
    broken = np.zeros(count_edges, np.bool_)
    for f in range(n):
        if not included[f]:
            continue
        for j in range(3):
            edge = edges[f, j]
            v0, v1 = verts[f, j], verts[f, (j + 1) % 3]
            a, b = uv[f, j], uv[f, (j + 1) % 3]
            previous = first[edge]
            while previous >= 0:
                g, k = previous // 3, previous % 3
                if verts[g, k] == v0 and verts[g, (k + 1) % 3] == v1:
                    c, d = uv[g, k], uv[g, (k + 1) % 3]
                else:
                    d, c = uv[g, k], uv[g, (k + 1) % 3]
                match = True
                for t in range(2):
                    if not (abs(a[t] - c[t]) <= eps and abs(b[t] - d[t]) <= eps):
                        match = False
                if match:
                    join(parent, f, g)
                else:
                    broken[edge] = True
                previous = prev[previous]
            prev[3 * f + j] = first[edge]
            first[edge] = 3 * f + j
            if incidence[edge] < 255:
                incidence[edge] += 1
    sizes = np.empty(n, np.int32)
    i = 0
    for f in range(n):
        if included[f] and parent[f] < 0:
            sizes[i] = -parent[f]
            i += 1
    return sizes[:i], incidence, broken


@njit
def inside_head(co, verts, z):
    selected = np.empty(len(verts), np.bool_)
    centroid = np.empty(len(verts), np.bool_)
    for i in range(len(verts)):
        a, b, c = co[verts[i, 0], 2], co[verts[i, 1], 2], co[verts[i, 2], 2]
        selected[i] = a >= z and b >= z and c >= z
        centroid[i] = (a + b + c) / 3 >= z
    return selected, centroid


@njit
def measure_area_and_raster(co, verts, uv, included, material, gridside, texture_sizes):
    # A shifted grid of sample points avoids exactly hitting mesh diagonals.
    # A continuous face pair with a shared boundary does not double count that boundary.
    grid = np.zeros((gridside, gridside), np.uint32)
    material_count = len(texture_sizes)
    uv_area = np.zeros(material_count, np.float64)
    world_area = np.zeros(material_count, np.float64)
    flags = np.zeros(4, np.int64)  # flipped, degenerate, out of unit, nonfinite
    density = np.empty(len(verts), np.float64)
    den_count = 0
    for i in range(len(verts)):
        if not included[i]:
            continue
        mat = material[i]
        if not 0 <= mat < material_count:
            mat = 0
        a, b, c = co[verts[i, 0]], co[verts[i, 1]], co[verts[i, 2]]
        cross = np.cross((b - a).astype(np.float64), (c - a).astype(np.float64))
        geo_area = 0.5 * np.sqrt(np.dot(cross, cross))
        world_area[mat] += geo_area
        u0, v0 = uv[i, 0]
        u1, v1 = uv[i, 1]
        u2, v2 = uv[i, 2]
        if not (np.isfinite(u0) and np.isfinite(v0) and np.isfinite(u1) and np.isfinite(v1)
                and np.isfinite(u2) and np.isfinite(v2)):
            flags[3] += 1
            continue
        umin, umax = min(u0, u1, u2), max(u0, u1, u2)
        vmin, vmax = min(v0, v1, v2), max(v0, v1, v2)
        if umin < 0 or umax > 1 or vmin < 0 or vmax > 1:
            flags[2] += 1
        det = (np.float64(u1) - u0) * (np.float64(v2) - v0) - (np.float64(v1) - v0) * (np.float64(u2) - u0)
        area = abs(det) / 2.0
        uv_area[mat] += area
        if geo_area > 0 and texture_sizes[mat] > 0:
            density[den_count] = np.sqrt(area * texture_sizes[mat] / geo_area)
            den_count += 1
        if abs(det) <= 1e-16:
            flags[1] += 1
            continue
        if det < 0:
            flags[0] += 1
        # Strict interior test; fractional offsets also avoid ambiguous shared-edge centers.
        dx, dy = 0.500173, 0.500317
        ix0 = max(0, int(np.ceil(umin * gridside - dx)))
        ix1 = min(gridside - 1, int(np.floor(umax * gridside - dx)))
        iy0 = max(0, int(np.ceil(vmin * gridside - dy)))
        iy1 = min(gridside - 1, int(np.floor(vmax * gridside - dy)))
        for y in range(iy0, iy1 + 1):
            py = (y + dy) / gridside - v0
            for x in range(ix0, ix1 + 1):
                px = (x + dx) / gridside - u0
                s = (px * (v2 - v0) - py * (u2 - u0)) / det
                t = ((u1 - u0) * py - (v1 - v0) * px) / det
                if s > 0 and t > 0 and s + t < 1:
                    grid[y, x] += 1
    return grid, world_area, uv_area, flags, density[:den_count]


def texture_areas(manifest, obj):
    images = {i['name']: i for i in manifest['images']}
    materials = {m['name']: m for m in manifest['materials'] if m}
    rows = []
    for name in obj['materialSlots'] or [None]:
        mat = materials.get(name, {})
        nodes = {n['name']: n for n in mat.get('nodes', [])}
        # Walk inputs back from all Base Color sockets, and only use a uniquely
        # identified source image. No guess for multiply textured graphs.
        pending = [l[0] for l in mat.get('links', []) if l[3] == 'Base Color'
                   and nodes.get(l[2], {}).get('type') == 'BSDF_PRINCIPLED']
        seen, candidates = set(), set()
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            node = nodes.get(key, {})
            if node.get('image'):
                candidates.add(node['image'])
            pending.extend(l[0] for l in mat.get('links', []) if l[2] == key)
        if len(candidates) == 1:
            image = images.get(next(iter(candidates)), {})
            size = image.get('size', [0, 0])
        else:
            size = [0, 0]
        rows.append({'material': name, 'baseColorImages': sorted(candidates), 'size': size,
                     'texels': size[0] * size[1]})
    return rows


def stats(co, verts, edges, uv, included, seamflags, mat, texrows, gridside, eps):
    faces = int(included.sum())
    sizes, incidence, broken = continuity(verts, edges, uv, len(seamflags), included, eps)
    texture_sizes = np.array([row['texels'] for row in texrows], dtype=np.float64)
    grid, world_area, uv_area, flags, density = measure_area_and_raster(
        co, verts, uv, included, mat, gridside, texture_sizes)
    occupied = int((grid > 0).sum())
    overlapped = int((grid > 1).sum())
    rows = []
    for i, row in enumerate(texrows):
        area = float(world_area[i])
        uarea = float(uv_area[i])
        atlas_mask = included & (mat == i)
        if len(texrows) == 1:
            atlas_grid = grid
        else:
            atlas_grid, _, _, _, _ = measure_area_and_raster(
                co, verts, uv, atlas_mask, mat, gridside, texture_sizes)
        atlas_occupied = int((atlas_grid > 0).sum())
        atlas_overlapped = int((atlas_grid > 1).sum())
        rows.append({**row, 'worldAreaM2': area, 'summedUvArea': uarea,
                     'faces': int(atlas_mask.sum()),
                     'atlasCoverage': {'unionAreaFraction': atlas_occupied / atlas_grid.size,
                                       'overlappedAreaFraction': atlas_overlapped / atlas_grid.size,
                                       'overlapWithinOccupiedFraction': atlas_overlapped / atlas_occupied if atlas_occupied else None,
                                       'maxMultiplicity': int(atlas_grid.max())},
                     'areaWeightedDensityPixelsPerM': float(np.sqrt(uarea * row['texels'] / area))
                     if area > 0 and row['texels'] > 0 else None})
    return {'faces': faces, 'incidentGeometricEdges': int((incidence > 0).sum()),
            'geometricBoundaryEdges': int((incidence == 1).sum()),
            'nonManifoldEdges': int((incidence > 2).sum()),
            'uvDiscontinuousEdges': int(broken.sum()),
            'uvDiscontinuousManifoldEdges': int((broken & (incidence == 2)).sum()),
            'markedSeamEdges': int((seamflags & (incidence > 0)).sum()),
            'uvIslandCount': len(sizes), 'singleFaceIslands': int((sizes == 1).sum()),
            'largestIslandFaces': int(sizes.max()) if len(sizes) else 0,
            'negativeSignedUvFaces': int(flags[0]), 'degenerateUvFaces': int(flags[1]),
            'outOfUnitUvFaces': int(flags[2]), 'nonfiniteUvFaces': int(flags[3]),
            'worldAreaM2': float(world_area.sum()), 'summedAbsoluteUvArea': float(uv_area.sum()),
            'sampledCoverage': {'resolution': [gridside, gridside], 'occupiedSamples': occupied,
                                'overlappedSamples': overlapped, 'maxMultiplicity': int(grid.max()),
                                'unionAreaFraction': occupied / grid.size,
                                'overlappedAreaFraction': overlapped / grid.size,
                                'overlapWithinOccupiedFraction': overlapped / occupied if occupied else None},
            'density': {'perFaceSamplesWithKnownBaseColorSize': len(density),
                        'p05_p50_p95PixelsPerM': np.percentile(density, [5, 50, 95]).tolist() if len(density) else None,
                        'byMaterial': rows}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dump', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--grid', type=int, default=2048)
    parser.add_argument('--epsilon', type=float, default=1e-6)
    args = parser.parse_args()
    manifest = json.loads((args.dump / 'manifest.json').read_text(encoding='utf-8'))
    report = {**manifest, 'method': {
        'uvSeam': 'unique geometric edge with at least two scoped face incidences; compare UV at both geometric endpoints, componentwise tolerance',
        'island': 'face connected component through UV-continuous geometric edges',
        'epsilonUv': args.epsilon,
        'head': 'SKIN triangles whose three world vertices have z >= chinZ (R7-02 landmarker); centroid alternative reported separately',
        'overlap': 'strict triangle-interior multiplicity on shifted uniform sample grid in unit UV square; misses subpixel overlap; aggregates all material slots sharing UV coordinates',
        'flip': 'negative signed UV face area; island-wide mirroring may be intentional',
        'density': 'sqrt(absolute UV triangle area × uniquely resolved baseColor image width × height / triangle world area); world units interpreted as meters',
    }}
    start = time.monotonic()
    for obj in report['objects']:
        prefix = obj['prefix']
        def load(suffix):
            return np.load(args.dump / f'{prefix}_{suffix}.npy', mmap_mode='r')
        co, verts, edges, seamflags, mat = [load(key) for key in ('co', 'verts', 'edges', 'seams', 'material')]
        texrows = texture_areas(manifest, obj)
        masks = [('whole', np.ones(len(verts), dtype=bool))]
        if 'SKIN' in obj['name'].upper() and manifest['chinZ'] is not None:
            head, centroid = inside_head(co, verts, manifest['chinZ'])
            masks.extend([('head_all_vertices', head), ('head_centroid', centroid)])
        for layer in obj['uvLayers']:
            uv = np.load(args.dump / layer['path'], mmap_mode='r')
            layer['measurements'] = {}
            for name, mask in masks:
                if not np.any(mask):
                    layer['measurements'][name] = {'faces': 0}
                    continue
                measurement = stats(co, verts, edges, uv, mask, seamflags, mat, texrows, args.grid, args.epsilon)
                layer['measurements'][name] = measurement
                print(obj['name'], layer['name'], name, measurement['faces'],
                      measurement['uvIslandCount'], measurement['uvDiscontinuousEdges'], flush=True)
        # Persist incrementally; all per-object measurements completed to here survive later errors.
        args.out.write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')
    report['elapsedSeconds'] = time.monotonic() - start
    report['complete'] = True
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')


if __name__ == '__main__':
    main()

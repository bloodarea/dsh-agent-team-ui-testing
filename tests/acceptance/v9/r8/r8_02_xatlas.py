"""Chart and pack the real decimated source mesh using xatlas in an isolated Python env."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dump', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--dependency-root', type=Path, required=True)
    p.add_argument('--resolution', type=int, default=2048)
    p.add_argument('--padding', type=int, default=6)
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.dependency_root))
    import xatlas
    started = time.monotonic()
    co = np.load(args.dump / 'mesh00_co.npy')
    faces = np.load(args.dump / 'mesh00_verts.npy')
    source_face_count = len(faces)
    keys = np.sort(faces, axis=1)
    unique = np.sort(np.unique(keys, axis=0, return_index=True)[1])
    faces = faces[unique]
    points = co[faces]
    areas = np.linalg.norm(np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]), axis=1) / 2
    valid = (areas > 1e-14) & (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 2] != faces[:, 0])
    faces = faces[valid]
    used, inverse = np.unique(faces.ravel(), return_inverse=True)
    co = np.ascontiguousarray(co[used], dtype=np.float32)
    faces = np.ascontiguousarray(inverse.reshape(-1, 3), dtype=np.uint32)
    metadata = {'sourceDump': str(args.dump), 'sourceFaceCount': source_face_count,
                'duplicateFacesRemoved': source_face_count - len(unique),
                'tinyOrInvalidFacesRemoved': int((~valid).sum()), 'tinyAreaRemovedM2': float(areas[~valid].sum()),
                'cleanedFaceCount': len(faces), 'cleanedVertexCount': len(co),
                'version': xatlas.__version__, 'dependencySha256': hashlib.file_digest(Path(xatlas.__file__).open('rb'), 'sha256').hexdigest(),
                'paddingPixels': args.padding, 'requestedResolution': args.resolution}
    print('validated input', metadata, flush=True)
    atlas = xatlas.Atlas()
    atlas.add_mesh(co, faces)
    print('added mesh', flush=True)
    chart = xatlas.ChartOptions()
    chart.max_iterations = 2
    pack = xatlas.PackOptions()
    pack.resolution = args.resolution
    pack.padding = args.padding
    pack.bilinear = True
    pack.bruteForce = False
    atlas.generate(chart, pack)
    remap, output_faces, uv = atlas[0]
    mapped = remap[output_faces]
    metadata.update({'atlasCount': atlas.atlas_count, 'chartCount': atlas.chart_count,
                     'atlasWidth': atlas.width, 'atlasHeight': atlas.height,
                     'utilization': atlas.utilization, 'outputVertexCount': len(remap),
                     'triangleMappingIdentity': bool(np.array_equal(mapped, faces))})
    if atlas.atlas_count != 1 or not np.array_equal(mapped, faces):
        metadata['status'] = 'failed: expected single atlas and same input face/loop order'
    else:
        np.save(args.output / 'co.npy', co)
        np.save(args.output / 'faces.npy', faces.astype(np.int32))
        np.save(args.output / 'uv.npy', np.asarray(uv[output_faces], dtype=np.float32))
        metadata['status'] = 'finished'
        for name in ('co', 'faces', 'uv'):
            with (args.output / f'{name}.npy').open('rb') as f:
                metadata[name + 'Sha256'] = hashlib.file_digest(f, 'sha256').hexdigest()
    metadata['seconds'] = time.monotonic() - started
    (args.output / 'atlas.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    print(json.dumps(metadata, indent=2))


if __name__ == '__main__':
    main()

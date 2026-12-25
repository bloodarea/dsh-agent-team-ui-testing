"""CPU UV line kit for the Tripo assets (no GPU, no Blender needed).

Reads TEXCOORD_0 + indices straight from the GLB and writes, per asset:
  <key>_uv_boundary_2048.png    UV island boundary (seam) edges only, transparent bg
  <key>_uv_all_2048.png         all UV edges (may be dense) at 2048
  <key>_uv_stats.json           uv islands estimate, coverage, edge counts
"""
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[4]
TRI = ROOT / 'tests/acceptance/evidence/v9/tripo-input'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-uv-repair-kit'

ASSETS = {
    'tripo-real-head': TRI / 'tripo_head_meshopt.glb',
    'tripo-real-body': TRI / 'tripo_realistic_body_meshopt.glb',
    'tripo-anime-head': TRI / 'tripo_anime_head_meshopt.glb',
    'tripo-anime-body': TRI / 'tripo_anime_body_meshopt.glb',
}


def read_glb(path):
    data = Path(path).read_bytes()
    clen, _ = struct.unpack_from('<II', data, 12)
    js = json.loads(data[20:20 + clen].decode('utf-8'))
    off = 20 + clen + 8
    return js, data[off:]


def accessor(js, binc, idx):
    a = js['accessors'][idx]
    bv = js['bufferViews'][a['bufferView']]
    start = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    ct = a['componentType']
    ncomp = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}[a['type']]
    dt = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16,
          5125: np.uint32, 5126: np.float32}[ct]
    count = a['count']
    isz = np.dtype(dt).itemsize
    stride = bv.get('byteStride', ncomp * isz)
    if stride == ncomp * isz:
        arr = np.frombuffer(binc, dtype=dt, count=count * ncomp, offset=start).reshape(count, ncomp)
    else:
        arr = np.ndarray(shape=(count, ncomp), dtype=dt, buffer=binc,
                         offset=start, strides=(stride, isz))
    arr = np.array(arr, copy=True)
    if a.get('normalized'):
        if dt == np.uint16:
            arr = arr.astype(np.float32) / 65535.0
        elif dt == np.uint8:
            arr = arr.astype(np.float32) / 255.0
    return arr


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    summary = {}
    for key, glb in ASSETS.items():
        js, binc = read_glb(glb)
        prim = js['meshes'][0]['primitives'][0]
        uv = accessor(js, binc, prim['attributes']['TEXCOORD_0']).astype(np.float32)
        idx = accessor(js, binc, prim['indices']).astype(np.int64).reshape(-1)
        tri = idx.reshape(-1, 3)
        uvt = uv[tri]  # (T,3,2)

        # quantise uv to build edge keys
        q = np.round(uvt.astype(np.float64) * 200000).astype(np.int64)
        k = q[..., 0] * 4000000 + q[..., 1]
        e0 = np.sort(np.stack([k[:, 0], k[:, 1]], 1), 1)
        e1 = np.sort(np.stack([k[:, 1], k[:, 2]], 1), 1)
        e2 = np.sort(np.stack([k[:, 2], k[:, 0]], 1), 1)
        E = np.concatenate([e0, e1, e2], 0)
        keys = E[:, 0] * 10 ** 12 + E[:, 1]
        uniq, cnt = np.unique(keys, return_counts=True)
        boundary = uniq[cnt == 1]
        summary[key] = {
            'uvLoops': int(len(uv)), 'tris': int(len(tri)),
            'uniqueUvEdges': int(len(uniq)), 'boundaryUvEdges': int(len(boundary)),
            'boundaryFraction': round(float(len(boundary)) / max(len(uniq), 1), 4),
            'uvMin': [round(float(v), 4) for v in uv.min(0)],
            'uvMax': [round(float(v), 4) for v in uv.max(0)],
        }
        print('UV', key, summary[key])

        # draw boundary edges (seams)
        for tag, sel in (('boundary', boundary),):
            img = Image.new('L', (2048, 2048), 0)
            d = ImageDraw.Draw(img)
            # map keys back to endpoints via a dict-free approach: rebuild from E
            uniq2, first = np.unique(keys, return_index=True)
            pos = np.searchsorted(uniq2, sel)
            ei = first[pos]
            pair = E[ei]
            a = (pair[:, 0] // 4000000).astype(np.float64) / 200000.0
            b = (pair[:, 0] % 4000000).astype(np.float64) / 200000.0
            c = (pair[:, 1] // 4000000).astype(np.float64) / 200000.0
            d2 = (pair[:, 1] % 4000000).astype(np.float64) / 200000.0
            # uv v -> image row (flip v)
            xs = np.clip(a * 2047, 0, 2047).astype(np.int32)
            ys = np.clip((1 - b) * 2047, 0, 2047).astype(np.int32)
            xe = np.clip(c * 2047, 0, 2047).astype(np.int32)
            ye = np.clip((1 - d2) * 2047, 0, 2047).astype(np.int32)
            for i in range(len(xs)):
                d.line([int(xs[i]), int(ys[i]), int(xe[i]), int(ye[i])], fill=255, width=1)
            p = OUT / f'{key}_uv_{tag}_2048.png'
            img.save(p)
            summary[key][f'{tag}Image'] = p.name
            # coverage estimate: fraction of pixels touched
            arr = np.asarray(img)
            summary[key][f'{tag}CoveragePct'] = round(float((arr > 0).mean()) * 100, 2)
            print('  drew', tag, summary[key][f'{tag}CoveragePct'])

    (OUT / 'uv_lines_stats.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print('UV_LINES_DONE')


if __name__ == '__main__':
    main()

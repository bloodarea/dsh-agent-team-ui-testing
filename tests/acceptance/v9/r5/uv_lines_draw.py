"""Draw UV island-boundary (seam) lines for the Tripo assets from the dumped UV arrays."""
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-uv-repair-kit'
KEYS = ['tripo-real-head', 'tripo-real-body', 'tripo-anime-head', 'tripo-anime-body']

SIZE = 2048
stats = {}

for key in KEYS:
    uv = np.load(OUT / f'{key}_uv.npy').astype(np.float64)
    ntri = len(uv) // 3
    uvt = uv.reshape(ntri, 3, 2)

    q = np.round(uvt * 200000).astype(np.int64)
    k = q[..., 0] * 4000000 + q[..., 1]
    e0 = np.sort(np.stack([k[:, 0], k[:, 1]], 1), 1)
    e1 = np.sort(np.stack([k[:, 1], k[:, 2]], 1), 1)
    e2 = np.sort(np.stack([k[:, 2], k[:, 0]], 1), 1)
    E = np.concatenate([e0, e1, e2], 0)
    keys = E[:, 0] * 10 ** 12 + E[:, 1]
    uniq, first, cnt = np.unique(keys, return_index=True, return_counts=True)

    boundary = uniq[cnt == 1]
    bi = first[cnt == 1]
    pair = E[bi]

    a = (pair[:, 0] // 4000000).astype(np.float64) / 200000.0
    b = (pair[:, 0] % 4000000).astype(np.float64) / 200000.0
    c = (pair[:, 1] // 4000000).astype(np.float64) / 200000.0
    d = (pair[:, 1] % 4000000).astype(np.float64) / 200000.0

    xs = np.clip(a * (SIZE - 1), 0, SIZE - 1).astype(np.int32)
    ys = np.clip((1 - b) * (SIZE - 1), 0, SIZE - 1).astype(np.int32)
    xe = np.clip(c * (SIZE - 1), 0, SIZE - 1).astype(np.int32)
    ye = np.clip((1 - d) * (SIZE - 1), 0, SIZE - 1).astype(np.int32)

    img = Image.new('L', (SIZE, SIZE), 0)
    drw = ImageDraw.Draw(img)
    for i in range(len(xs)):
        drw.line([int(xs[i]), int(ys[i]), int(xe[i]), int(ye[i])], fill=255, width=1)
    p = OUT / f'{key}_uv_boundary_{SIZE}.png'
    img.save(p)

    arr = np.asarray(img)
    stats[key] = {
        'tris': int(ntri),
        'uniqueUvEdges': int(len(uniq)),
        'boundaryEdges': int(len(boundary)),
        'boundaryFraction': round(float(len(boundary)) / max(len(uniq), 1), 4),
        'boundaryPixelCoveragePct': round(float((arr > 0).mean()) * 100, 2),
        'uvMin': [round(float(v), 4) for v in uv.min(0)],
        'uvMax': [round(float(v), 4) for v in uv.max(0)],
        'image': p.name,
    }
    print('UVLINES', key, stats[key])
    uv = uvt = None

(OUT / 'uv_lines_stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding='utf-8')
print('UVLINES_DONE')

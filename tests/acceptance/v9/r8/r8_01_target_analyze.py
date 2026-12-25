"""Rasterize the SKIN vertex cloud and report vertical cross-section extents."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


def render(pts, axis_h, filename, size=(900, 1100), lo=None, hi=None):
    h = pts[:, axis_h]
    z = pts[:, 2]
    if lo is None:
        lo = [float(h.min()), float(z.min())]
    if hi is None:
        hi = [float(h.max()), float(z.max())]
    width, height = size
    xs = np.clip(((h - lo[0]) / (hi[0] - lo[0]) * (width - 1)).astype(np.int32), 0, width - 1)
    ys = np.clip(((hi[1] - z) / (hi[1] - lo[1]) * (height - 1)).astype(np.int32), 0, height - 1)
    canvas = np.zeros((height, width), dtype=np.uint16)
    np.add.at(canvas, (ys, xs), 1)
    occ = canvas > 0
    # Darken by occupancy on a light background, preserving silhouette holes.
    gray = np.where(occ, 45 + np.minimum(canvas, 20) * 7, 248).clip(0, 255).astype(np.uint8)
    img = Image.fromarray(gray, mode='L').convert('RGB')
    d = ImageDraw.Draw(img)
    d.text((8, 7), f'{filename}  axes={axis_h}/z  bounds={lo},{hi}', fill=(0, 0, 0))
    img.save(filename, optimize=True)
    return {'file': filename.name, 'size': [width, height], 'occupiedPixels': int(occ.sum())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--npy', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--name', default='r7-realistic-skin')
    a = ap.parse_args()
    out = Path(a.out)
    pts = np.load(a.npy).astype(np.float64)
    out.mkdir(parents=True, exist_ok=True)
    y = pts[:, 1]
    x = pts[:, 0]
    z = pts[:, 2]
    z0, z1 = float(z.min()), float(z.max())
    images = []
    images.append(render(pts, 1, out / 'skin-front-yz.png'))
    images.append(render(pts, 0, out / 'skin-side-xz.png'))
    rows = []
    for i in range(25):
        bl, bh = z0 + (z1 - z0) * i / 25, z0 + (z1 - z0) * (i + 1) / 25
        m = (z >= bl) & (z < bh)
        if not m.any():
            continue
        row = {'zLo': bl, 'zHi': bh, 'n': int(m.sum()),
               'y01': float(np.quantile(y[m], .01)), 'y99': float(np.quantile(y[m], .99)),
               'x01': float(np.quantile(x[m], .01)), 'x99': float(np.quantile(x[m], .99))}
        rows.append(row)
    report = {'source': a.npy, 'vertices': int(len(pts)), 'boundsMin': pts.min(0).tolist(),
              'boundsMax': pts.max(0).tolist(), 'images': images, 'zSlices': rows}
    (out / (a.name + '-slices.json')).write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k not in ('zSlices', 'images')}, ensure_ascii=False))
    for row in rows:
        print(f"z=[{row['zLo']:.4f},{row['zHi']:.4f}) n={row['n']} y=[{row['y01']:.4f},{row['y99']:.4f}] x=[{row['x01']:.4f},{row['x99']:.4f}]")


if __name__ == '__main__':
    main()

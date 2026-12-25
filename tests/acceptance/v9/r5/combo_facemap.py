"""R5 combo experiment - frontal depth map probe (ASCII).

Builds a front-facing heightmap (min y per (x,z) cell) for a head asset and prints
an ASCII rendering so the eye/glasses/chin/shoulder structure can be read as numbers.

CLI:
  blender -b --factory-startup --python-exit-code 1 --python combo_facemap.py -- \
      --asset gen --cols 56 --rows 30 [--zlo 0.5] [--zhi 1.0] [--xw 0.8]
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
ASSETS = {
    'r2': ROOT / 'tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb',
    'gen': ROOT / 'tests/acceptance/runs/v9-r5-r2head-gen-v1/generated_head.glb',
    'body': ROOT / 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb',
}


def load_one(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    new = [o for o in bpy.context.scene.objects if o not in before and o.type == 'MESH']
    return max(new, key=lambda o: len(o.data.polygons))


def world_coords(obj):
    me = obj.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(n, 3)
    M = np.array(obj.matrix_world)
    return co @ M[:3, :3].T + M[:3, 3]


def heightmap(co, nr, xlo, xhi, zlo, zhi, frac):
    """min-y per cell over the fraction `frac` of points closest to the camera."""
    m = (co[:, 0] >= xlo) & (co[:, 0] <= xhi) & (co[:, 2] >= zlo) & (co[:, 2] <= zhi) & (co[:, 1] < 0)
    sub = co[m]
    ix = np.clip(((sub[:, 0] - xlo) / (xhi - xlo) * nr).astype(int), 0, nr - 1)
    iz = np.clip(((sub[:, 2] - zlo) / (zhi - zlo) * frac).astype(int), 0, frac - 1)
    h = np.full((frac, nr), np.nan)
    np.minimum.at(h, (iz, ix), sub[:, 1])
    return h


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--asset', required=True)
    ap.add_argument('--cols', type=int, default=56)
    ap.add_argument('--rows', type=int, default=30)
    ap.add_argument('--zlo', type=float, default=None)
    ap.add_argument('--zhi', type=float, default=None)
    ap.add_argument('--xw', type=float, default=None)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    obj = load_one(ASSETS[args.asset])
    co = world_coords(obj)
    lo, hi = co.min(axis=0), co.max(axis=0)
    W, H = float(hi[0] - lo[0]), float(hi[2] - lo[2])
    xw = args.xw if args.xw is not None else 0.42 * W
    zhi = args.zhi if args.zhi is not None else float(hi[2])
    zlo = args.zlo if args.zlo is not None else zhi - 0.65 * H

    h = heightmap(co, args.cols, -xw, xw, zlo, zhi, args.rows)
    fin = h[~np.isnan(h)]
    ramp = ' .:-=+*#%@'
    lo_y, hi_y = float(fin.min()), float(fin.max())
    lines = []
    for r in range(args.rows - 1, -1, -1):
        zc = zlo + (r + 0.5) * (zhi - zlo) / args.rows
        s = ''
        for c in range(args.cols):
            v = h[r, c]
            if np.isnan(v):
                s += ' '
            else:
                t = (v - lo_y) / (hi_y - lo_y + 1e-12)
                s += ramp[min(len(ramp) - 1, int(round(t * (len(ramp) - 1))))]
        lines.append('z=%7.3f |%s|' % (zc, s))
    hdr = '        ' + ''.join(
        '|' if c in (0, args.cols // 2, args.cols - 1) else ' '
        for c in range(args.cols))
    xs = [-xw + c * (2 * xw) / args.cols for c in (0, args.cols // 2, args.cols - 1)]

    print('FACEMAP_BEGIN asset=%s bbox=%s x=[%.3f..%.3f] z=[%.3f..%.3f] depth=[%.3f..%.3f] @=nearest'
          % (args.asset, json.dumps([[round(float(v), 3) for v in lo], [round(float(v), 3) for v in hi]]),
             -xw, xw, zlo, zhi, lo_y, hi_y))
    print(hdr + '   x=%7.3f..%7.3f' % (xs[0], xs[-1]))
    for ln in lines:
        print(ln)
    print('FACEMAP_END')


if __name__ == '__main__':
    main()

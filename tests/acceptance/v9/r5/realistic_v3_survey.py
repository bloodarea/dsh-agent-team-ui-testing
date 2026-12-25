"""R5-02 v3 face survey: per-face texture colour + ORM + centroid for realistic body & head.

Writes face_body.npz / face_head.npz and a small json summary.
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-realistic-materials-v3'
TEX = OUT / 'tex'
SRC = {'body': ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_realistic_body_meshopt.glb',
       'head': ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head_meshopt.glb'}


def hsv(a):
    mx = a.max(-1); mn = a.min(-1); df = mx - mn
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    m = df > 1e-6
    rc = np.where(m, (mx - r) / np.where(df == 0, 1, df), 0)
    gc = np.where(m, (mx - g) / np.where(df == 0, 1, df), 0)
    bc = np.where(m, (mx - b) / np.where(df == 0, 1, df), 0)
    h = np.where(mx == r, bc - gc, np.where(mx == g, 2 + rc - bc, 4 + gc - rc))
    return (h / 6.0) % 1.0 * 360.0, np.where(mx > 1e-6, df / np.where(mx == 0, 1, mx), 0), mx


def main():
    for tag, src in SRC.items():
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(src))
        o = [x for x in bpy.context.scene.objects if x.type == 'MESH'][0]
        me = o.data
        nf = len(me.polygons); nl = len(me.loops)
        uv = np.empty(nl * 2, np.float32); me.uv_layers.active.data.foreach_get('uv', uv)
        uv = uv.reshape(-1, 2)
        lt = np.empty(nf, np.int32); me.polygons.foreach_get('loop_total', lt)
        ls = np.empty(nf, np.int32); me.polygons.foreach_get('loop_start', ls)
        assert (lt == 3).all()
        cu = (uv[ls] + uv[ls + 1] + uv[ls + 2]) / 3.0
        co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3)
        M = np.array(o.matrix_world); co = co @ M[:3, :3].T + M[:3, 3]
        lv = np.empty(nl, np.int32); me.loops.foreach_get('vertex_index', lv)
        fc = (co[lv[ls]] + co[lv[ls + 1]] + co[lv[ls + 2]]) / 3.0
        area = np.empty(nf, np.float32); me.polygons.foreach_get('area', area)

        def load(p):
            img = bpy.data.images.load(str(p))
            img.colorspace_settings.name = 'Non-Color'
            W, H = img.size
            buf = np.empty(W * H * img.channels, np.float32)
            img.pixels.foreach_get(buf)
            a = buf.reshape(H, W, img.channels)[..., :3][::-1]
            bpy.data.images.remove(img)
            return a, W, H

        cpath = next(TEX.glob(f'{tag}_Color_*.png'))
        opath = next(TEX.glob(f'{tag}_ORM_*.png'))
        col_img, W, H = load(cpath)
        orm_img, Wo, Ho = load(opath)
        ix = np.clip((cu[:, 0] % 1.0 * W).astype(np.int32), 0, W - 1)
        iy = np.clip(((1.0 - cu[:, 1] % 1.0) * H).astype(np.int32), 0, H - 1)
        col = col_img[iy, ix]
        ixo = np.clip((cu[:, 0] % 1.0 * Wo).astype(np.int32), 0, Wo - 1)
        iyo = np.clip(((1.0 - cu[:, 1] % 1.0) * Ho).astype(np.int32), 0, Ho - 1)
        orm = orm_img[iyo, ixo]
        h, s, v = hsv(col)
        np.savez(OUT / f'face_{tag}.npz', col=col, h=h, s=s, v=v, fc=fc, area=area,
                 orm=orm, cu=cu)
        print('SURVEY', tag, 'nf', nf, 'col mean', col.mean(0).round(3),
              'rough p50', float(np.median(orm[:, 1])).__round__(3),
              'metal p50', float(np.median(orm[:, 2])).__round__(3),
              'metal max', float(orm[:, 2].max()).__round__(3),
              'metal>.5', float((orm[:, 2] > 0.5).mean()).__round__(4))


if __name__ == '__main__':
    main()


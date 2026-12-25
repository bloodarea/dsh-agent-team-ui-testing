"""R5-03 v8 face colour survey: per-face texture colour (UV centroid) + HSV census.

Writes runs/v9-r5-anime-npr-v8/face_survey.json (+ face_colours.npz with per-face fields).
CLI: blender -b --factory-startup --python-exit-code 1 --python anime_v8_survey.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v8'
SRC = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_anime_body_meshopt.glb'


def hsv(a):
    mx = a.max(-1); mn = a.min(-1); df = mx - mn
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    m = df > 1e-6
    rc = np.where(m, (mx - r) / np.where(df == 0, 1, df), 0)
    gc = np.where(m, (mx - g) / np.where(df == 0, 1, df), 0)
    bc = np.where(m, (mx - b) / np.where(df == 0, 1, df), 0)
    h = np.where(mx == r, bc - gc, np.where(mx == g, 2 + rc - bc, 4 + gc - rc))
    h = (h / 6.0) % 1.0 * 360.0
    s = np.where(mx > 1e-6, df / np.where(mx == 0, 1, mx), 0)
    return h, s, mx


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(SRC))
    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    o = objs[0]
    me = o.data
    nf = len(me.polygons)
    nl = len(me.loops)
    uv = np.empty(nl * 2, np.float32)
    me.uv_layers.active.data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    lt = np.empty(nf, np.int32); me.polygons.foreach_get('loop_total', lt)
    ls = np.empty(nf, np.int32); me.polygons.foreach_get('loop_start', ls)
    assert (lt == 3).all(), lt[:10]
    cu = (uv[ls] + uv[ls + 1] + uv[ls + 2]) / 3.0

    # face centroid (world)
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(o.matrix_world)
    co = co @ M[:3, :3].T + M[:3, 3]
    lv = np.empty(nl, np.int32); me.loops.foreach_get('vertex_index', lv)
    fc = (co[lv[ls]] + co[lv[ls + 1]] + co[lv[ls + 2]]) / 3.0

    # face areas
    me.calc_loop_triangles()
    area = np.empty(nf, np.float32)
    me.polygons.foreach_get('area', area)

    # texture
    timg = bpy.data.images.load(str(OUT / 'tex' / 'Color_fa45f324-3901-4e95-8fa1-f0bea511e3c7.png'))
    timg.colorspace_settings.name = 'Non-Color'
    W, H = timg.size
    buf = np.empty(W * H * timg.channels, np.float32)
    timg.pixels.foreach_get(buf)
    tex = buf.reshape(H, W, timg.channels)[..., :3][::-1]   # row 0 = top
    ix = np.clip((cu[:, 0] % 1.0 * W).astype(np.int32), 0, W - 1)
    iy = np.clip(((1.0 - cu[:, 1] % 1.0) * H).astype(np.int32), 0, H - 1)
    col = tex[iy, ix]

    h, s, v = hsv(col)
    np.savez(OUT / 'face_survey.npz', col=col.astype(np.float32), h=h, s=s, v=v,
             fc=fc, area=area, cu=cu)
    rep = {'nf': int(nf), 'texture': [int(W), int(H)]}
    # area-weighted hue histogram
    hist, edges = np.histogram(h, bins=36, range=(0, 360), weights=area)
    rep['hue_hist_area' if False else 'hue_hist_area_w'] = [round(float(x), 4) for x in hist]
    rep['hue_hist_top'] = [(int(edges[i]), round(float(hist[i] / area.sum()), 4))
                           for i in np.argsort(hist)[::-1][:8]]
    for nm, m in [('dark v<0.2', v < 0.2), ('grey s<0.15', s < 0.15),
                  ('orange h5-25 s>.5', (h >= 5) & (h <= 25) & (s > 0.5)),
                  ('gold h30-62 s>.45 v>.35', (h >= 30) & (h <= 62) & (s > 0.45) & (v > 0.35)),
                  ('gold h30-62 s>.35 v>.35', (h >= 30) & (h <= 62) & (s > 0.35) & (v > 0.35))]:
        rep[nm] = {'faces': int(m.sum()), 'face_ratio': round(float(m.mean()), 5),
                   'area_ratio': round(float(area[m].sum() / area.sum()), 5)}
    (OUT / 'face_survey.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('SURVEY_OK ' + json.dumps(rep['hue_hist_top']))
    print('DARK', rep['dark v<0.2'], 'GREY', rep['grey s<0.15'])
    print('ORANGE', rep['orange h5-25 s>.5'], 'GOLD', rep['gold h30-62 s>.45 v>.35'])


if __name__ == '__main__':
    main()

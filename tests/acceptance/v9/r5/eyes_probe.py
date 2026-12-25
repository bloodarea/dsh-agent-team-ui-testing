"""R5 eyes experiment - step 1: geometry diagnostics of the generated eye region.

For one generated head this script answers "is the eye a real hollow, a closed lid,
or a convex bulge?" with numbers, and writes the visual evidence:

  closeup_<view>.png   高倍特写（正面 / 斜侧）
  wire_<view>.png      同一取景的线框（裁到眼部窗口后加 Wireframe 修改器）
  depthmap.png         面部前表面深度图（min-y 网格，伪彩色）
  profile.json         眼平面的水平剖面 + 竖直剖面 + 候选眼线行

Eye-line / eye-centre detection is geometric (no eyeballing): for every z row of the
face depth map we score the two symmetric local extrema (a recess for the realistic
closed lids, a bulge for the anime eyes) and pick the best-scoring row.

CLI:
  blender -b --factory-startup --python-exit-code 1 --python eyes_probe.py -- --style realistic
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
import math
from pathlib import Path

import bpy
import bmesh
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/runs/v9-r5-head-gen-v2'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-eyes-v1'


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def obj_world_co(obj):
    me = obj.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(obj.matrix_world)
    return co @ M[:3, :3].T + M[:3, 3]


def load(style):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    glb = SRC / style / 'head.glb'
    bpy.ops.import_scene.gltf(filepath=str(glb))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    main = max(meshes, key=lambda o: len(o.data.polygons))
    for o in meshes:
        if o is not main:
            o.select_set(True)
    bpy.context.view_layer.objects.active = main
    if len(meshes) > 1:
        bpy.ops.object.join()
    return main


def front_depthmap(co, xr, zr, nx, nz):
    """min y (frontmost surface) per (x,z) cell, only front half (y<0)."""
    m = (co[:, 0] >= xr[0]) & (co[:, 0] <= xr[1]) & (co[:, 2] >= zr[0]) & (co[:, 2] <= zr[1]) & (co[:, 1] < 0)
    sub = co[m]
    ix = np.clip(((sub[:, 0] - xr[0]) / (xr[1] - xr[0]) * nx).astype(int), 0, nx - 1)
    iz = np.clip(((sub[:, 2] - zr[0]) / (zr[1] - zr[0]) * nz).astype(int), 0, nz - 1)
    d = np.full((nz, nx), np.inf)          # NaN would poison np.minimum.at
    np.minimum.at(d, (iz, ix), sub[:, 1])
    d[~np.isfinite(d)] = np.nan
    return d


def save_depth_png(d, path, scale=6):
    """Write the depth grid as a grayscale PNG through bpy (no PIL in Blender)."""
    h, w = d.shape
    v = d.copy()
    fin = ~np.isnan(v)
    if not fin.any():
        return
    lo, hi = float(np.nanmin(v)), float(np.nanmax(v))
    v = np.where(fin, 1.0 - (v - lo) / max(1e-9, (hi - lo)), 1.0)   # near = bright
    img = bpy.data.images.new('depth', width=w, height=h, alpha=False)
    rgba = np.zeros((h, w, 4), dtype=np.float32)
    rgba[..., 0] = rgba[..., 1] = rgba[..., 2] = v
    rgba[..., 3] = 1.0
    img.pixels = rgba.reshape(-1).tolist()
    img.filepath_raw = str(path)
    img.file_format = 'PNG'
    img.save()
    bpy.data.images.remove(img)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--style', required=True, choices=['realistic', 'anime'])
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    out = OUT / args.style
    out.mkdir(parents=True, exist_ok=True)
    obj = load(args.style)
    co = obj_world_co(obj)
    lo, hi = co.min(axis=0), co.max(axis=0)
    w, dth, h = (hi - lo)

    # face window: central band, upper half of the head
    head_h = float(h) * 0.52
    zhi = float(hi[2])
    zlo = zhi - head_h
    xr = (-0.16 * float(w), 0.16 * float(w))

    dm = front_depthmap(co, xr, (zlo, zhi), 200, 140)
    ymin_tip = float(np.nanmin(dm))
    zrow = np.where(np.nanmin(dm, axis=1) <= ymin_tip + 0.02 * float(dth))[0]
    nose_z = float(zlo + (float(np.median(zrow)) + 0.5) * (zhi - zlo) / 140) if len(zrow) else (zlo + zhi) / 2

    # ---- eye-line search: symmetric extrema score per row
    def row_profile(r, half=0.55):
        xs = np.linspace(-1, 1, dm.shape[1])
        v = dm[r]
        fin = ~np.isnan(v)
        if fin.sum() < 20:
            return None
        v = np.interp(xs, xs[fin], v[fin])
        # smooth
        k = np.ones(7) / 7
        v = np.convolve(v, k, mode='same')
        return xs, v

    # ---- symmetric bump search (2D): eye regions are a mirrored pair of local
    #      surface deviations (recessed lids for the realistic model, bulges for anime)
    D = dm.copy()
    fin = np.isfinite(D)
    if not fin.any():
        raise SystemExit('empty face window')
    D = np.where(fin, D, np.nanmedian(D))
    ker = 9
    pad = np.pad(D, ker // 2, mode='edge')
    blur = np.zeros_like(D)
    for i in range(ker):
        for j in range(ker):
            blur += pad[i:i + D.shape[0], j:j + D.shape[1]]
    blur /= ker * ker
    bump = np.abs(D - blur)
    bump /= (bump.max() + 1e-9)
    # kill the silhouette rim (where the surface depth jumps) and the NaN margins
    gz = np.abs(np.gradient(D, axis=0))
    gx = np.abs(np.gradient(D, axis=1))
    grad = (gx + gz)
    grad /= (grad.max() + 1e-9)
    valid = fin.astype(np.float32)
    for _ in range(4):
        valid = np.minimum.reduce([valid,
                                   np.roll(valid, 1, 0), np.roll(valid, -1, 0),
                                   np.roll(valid, 1, 1), np.roll(valid, -1, 1)])
    bump = bump * valid * (grad < 0.25)
    nx = dm.shape[1]
    c = nx // 2
    half = min(c - 4, int(nx * 0.42))
    S = np.full((dm.shape[0], half), -1.0)
    for xo in range(6, half):
        S[:, xo] = bump[:, c + xo] * bump[:, c - xo]
    # search band: from just above the nose tip up to 55% of the way to the crown
    zlo_r = int(max(0, (nose_z - zlo) / (zhi - zlo) * dm.shape[0] + 1))
    zhi_r = int(min(dm.shape[0] - 1, (nose_z - zlo) / (zhi - zlo) * dm.shape[0]
                    + 0.55 * (zhi - nose_z) / (zhi - zlo) * dm.shape[0]))
    S[:zlo_r] = -1
    S[zhi_r:] = -1
    S[:zlo_r] = -1
    r_best, x_best = np.unravel_index(np.argmax(S), S.shape)
    best = (float(S[r_best, x_best]), None, None)
    eye_row = int(r_best)
    eye_x_model = xr[0] + (c + x_best + 0.5) * (xr[1] - xr[0]) / nx
    eye_z = zlo + (eye_row + 0.5) * (zhi - zlo) / dm.shape[0]

    xs = v = None
    for off in range(0, dm.shape[0] // 3):
        for r in (eye_row - off, eye_row + off):
            if 0 <= r < dm.shape[0]:
                pr = row_profile(r)
                if pr is not None:
                    eye_row, (xs, v) = r, pr
                    break
        if xs is not None:
            break
    eye_z = zlo + (eye_row + 0.5) * (zhi - zlo) / dm.shape[0]
    if xs is None:
        raise SystemExit('no usable depth rows in the face window')
    prof = [{'x': round(float(x), 4), 'y': round(float(y), 4)} for x, y in zip(xs[::5], v[::5])]

    # local extrema on that row -> candidate eye centres
    d1 = np.diff(v)
    ext = []
    for i in range(2, len(v) - 2):
        if (d1[i - 1] > 0 > d1[i]) or (d1[i - 1] < 0 < d1[i]):
            ext.append((float(xs[i]), float(v[i]), 'bulge' if v[i] < np.median(v) else 'recess'))
    # keep the strongest |x| ~ 0.2..0.5 extrema on both sides
    left = [e for e in ext if -0.55 < e[0] < -0.10]
    right = [e for e in ext if 0.10 < e[0] < 0.55]
    pick = {'right_eye_x': round(float(eye_x_model), 4),
            'left_eye_x': round(float(-eye_x_model), 4),
            'symmetric_bump_score': round(float(S[r_best, x_best]), 5)}

    # ---- renders
    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.view_settings.view_transform = 'AgX'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.05, 0.05, 0.055, 1)

    g = bpy.data.materials.new('Gray')
    g.use_nodes = True
    b = next(n for n in g.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.6, 0.59, 0.57, 1)
    b.inputs['Roughness'].default_value = 0.5
    obj.data.materials.clear()
    obj.data.materials.append(g)
    for p in obj.data.polygons:
        p.use_smooth = True

    H = max(w, h)
    k = H / 1.7
    mid = Vector((0.0, 0.0, eye_z))
    for role, pos, energy in [('Key', (-2.4 * k, -3.4 * k, 3.0 * k), 420 * k * k),
                              ('Fill', (2.4 * k, -3.0 * k, 2.2 * k), 220 * k * k),
                              ('Rim', (0.6 * k, 2.6 * k, 3.0 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('L.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('L.' + role, ld)
        sc.collection.objects.link(o)
        o.location = mid + Vector(pos)
        look_at(o, mid)

    cd = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'
    cd.ortho_scale = 0.62 * float(w)        # tight on the eyes
    R = 6.0 * k
    sc.render.resolution_x = 1000
    sc.render.resolution_y = 620

    shots = {}
    for name, az in (('closeup_front', 0.0), ('closeup_oblique', -28.0)):
        a = math.radians(az)
        cam.location = (R * math.sin(a), -R * math.cos(a), eye_z)
        look_at(cam, (0, 0, eye_z))
        sc.render.filepath = str(out / f'{name}.png')
        bpy.ops.render.render(write_still=True)
        shots[name] = f'{name}.png'

    # ---- wireframe of the same crop (crop mesh first, then Wireframe modifier)
    bpy.ops.object.duplicate()
    wf = bpy.context.view_layer.objects.active
    bm = bmesh.new()
    bm.from_mesh(wf.data)
    half = cd.ortho_scale * 0.5
    kill = []
    for f in bm.faces:
        c = f.calc_center_median()
        if abs(c.x) > half or abs(c.z - eye_z) > half * 620 / 1000 * 1.05:
            kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    bm.to_mesh(wf.data)
    bm.free()
    wf.data.update()
    mw = bpy.data.materials.new('Wire')
    mw.use_nodes = True
    wf.data.materials.clear()
    wf.data.materials.append(mw)
    mod = wf.modifiers.new('wf', 'WIREFRAME')
    mod.thickness = 0.0016 * float(w)
    mod.use_replace = True
    sc.render.filepath = str(out / 'wire_front.png')
    bpy.ops.render.render(write_still=True)
    shots['wire_front'] = 'wire_front.png'

    save_depth_png(dm, out / 'depthmap.png')
    shots['depthmap'] = 'depthmap.png'

    rep = {
        'style': args.style,
        'source_glb': str((SRC / args.style / 'head.glb').relative_to(ROOT)),
        'bbox_zup': [[round(float(v), 4) for v in lo], [round(float(v), 4) for v in hi]],
        'face_window': {'x': [round(xr[0], 4), round(xr[1], 4)], 'z': [round(zlo, 4), round(zhi, 4)]},
        'nose_tip_z': round(nose_z, 4),
        'eye_line': {'z': round(eye_z, 4), 'row': int(eye_row),
                     'score': round(float(best[0]), 5) if best else None,
                     'symmetric_extrema_magnitude': best[2] if best else None},
        'eye_candidates': pick,
        'profile_x_y': prof,
        'profile_extrema_all': [[round(a, 4), round(b, 4), c] for a, b, c in ext],
        'shots': shots,
    }
    (out / 'probe.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('EYEPROBE_OK ' + json.dumps({kk: rep[kk] for kk in
                                       ('style', 'nose_tip_z', 'eye_line', 'eye_candidates', 'face_window')}))


if __name__ == '__main__':
    main()

"""R5 asset review v3: TRUE edge projection wireframe (route B).

No decimation, no proxy, no wireframe modifier: the real mesh.edges are projected with the
camera matrix, depth-tested against the rendered depth buffer, and only visible edges are
drawn as thin dark lines over the clay render.  Anti-aliased with 2x supersampling.

CLI: blender -b --factory-startup --python-exit-code 1 --python edge_wire.py -- \
        --key K --path P --mode {eye|face|full} [--out NAME]
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
import math
from collections import Counter
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-asset-review-v3'
FRONT_AZ = {'tripo-real-head': 90.0, 'tripo-real-body': 90.0, 'tripo-anime-head': 90.0,
            'tripo-anime-body': 90.0, 'hunyuan-real-head': 0.0, 'hunyuan-anime-head': 0.0,
            'hunyuan-anime-painted': 0.0, 'r3-real-painted': 0.0, 'r3-anime-painted': 0.0,
            'r2-head-bust': 0.0, 'proc-real': 0.0, 'proc-anime': 0.0}
# eye / mouth / nose anchors in normalised head space (fraction of the head box)
MODES = {
    'full': {'res': (1200, 1800), 'zoom': 1.0, 'ss': 2},
    'face': {'res': (2048, 2048), 'zoom': 2.5, 'ss': 2},
    'eye': {'res': (1536, 1536), 'zoom': 3.7, 'ss': 2},
}


def census(objs):
    tri = quad = ngon = 0
    for o in objs:
        counts = Counter(p.loop_total for p in o.data.polygons)
        t, q = counts.get(3, 0), counts.get(4, 0)
        n = sum(v for k, v in counts.items() if k > 4)
        assert t + q + n == len(o.data.polygons), (t, q, n, len(o.data.polygons))
        tri += t
        quad += q
        ngon += n
    return tri, quad, ngon


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--key', required=True)
    ap.add_argument('--path', required=True)
    ap.add_argument('--mode', default='eye', choices=list(MODES))
    ap.add_argument('--out', default='')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
    key, path, mode = args.key, Path(args.path), args.mode
    cfg = MODES[mode]
    W, H = cfg['res']
    SS = cfg['ss']
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'cells').mkdir(exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.suffix.lower() == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(path))
    else:
        bpy.ops.import_scene.gltf(filepath=str(path))
    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    tri, quad, ngon = census(objs)
    tot = max(1, tri + quad + ngon)
    rec = {'key': key, 'path': str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
           'mode': mode, 'decimate': False, 'proxy': False,
           'topology': {'tri': tri, 'quad': quad, 'ngon': ngon,
                        'quad_ratio': round(quad / tot, 4),
                        'verdict': ('三角面汤' if quad / tot < 0.2 else
                                    ('四边面为主' if quad / tot > 0.7 else '混合'))}}

    # ---- normalise: bbox height -> 1.0, centred at origin (matrix based, no shared-data issue)
    pts = []
    for o in objs:
        c = np.empty(len(o.data.vertices) * 3)
        o.data.vertices.foreach_get('co', c)
        c = c.reshape(-1, 3)
        M = np.array(o.matrix_world)
        pts.append(c @ M[:3, :3].T + M[:3, 3])
    P = np.vstack(pts)
    lo = np.percentile(P, 0.5, axis=0)
    hi = np.percentile(P, 99.5, axis=0)
    h = float(hi[2] - lo[2])
    w = float(hi[0] - lo[0])
    s = 1.0 / max(h, 1e-6)
    ctr = (lo + hi) * 0.5
    T = Matrix.Translation(-Vector(ctr))
    S = Matrix.Scale(s, 4)
    for o in objs:
        o.matrix_world = S @ T @ o.matrix_world
    bpy.context.view_layer.update()

    # ---- camera: ortho, framed on the head, zoomed to the requested part
    ratio = h / max(w, 1e-6)
    full_body = ratio > 1.9
    head_h = 0.16 if full_body else 0.60
    head_z = 0.5 - 0.5 * head_h - 0.06
    base_ortho = head_h * 1.35 if full_body else head_h * 0.95
    ortho = base_ortho / cfg['zoom']

    cd = bpy.data.cameras.new('ECam')
    cam = bpy.data.objects.new('ECam', cd)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    cd.type = 'ORTHO'
    cd.ortho_scale = ortho
    az = math.radians(FRONT_AZ.get(key, 0.0))
    # view direction (camera -> target) for this azimuth
    fwd = Vector((-math.sin(az), math.cos(az), 0.0))
    right = Vector((math.cos(az), math.sin(az), 0.0))     # screen-right for that view
    up = Vector((0.0, 0.0, 1.0))
    # anchor: eye objects if the asset has them (procedural characters ship EyeWhite/Iris),
    # otherwise the centroid of the top 12 % band of the (normalised) model = the head.
    eye_names = ('eye', 'iris', 'pupil')
    eye_pts = []
    for o in objs:
        if any(k in o.name.lower() for k in eye_names):
            c = np.empty(len(o.data.vertices) * 3)
            o.data.vertices.foreach_get('co', c)
            c = c.reshape(-1, 3)
            M = np.array(o.matrix_world)
            eye_pts.append(c @ M[:3, :3].T + M[:3, 3])
    top_band = P[P[:, 2] > 0.5 - 0.06 * head_h - 0.02]
    if eye_pts:
        E = np.vstack(eye_pts)
        anchor_v = Vector((float(E[:, 0].mean()), float(E[:, 1].mean()), float(E[:, 2].mean())))
        eye_half = float((E[:, 0].max() - E[:, 0].min()) * 0.5)
    else:
        anchor_v = Vector((float(P[:, 0].mean()), float(P[:, 1].mean()), float(top_band[:, 2].mean())))
        eye_half = 0.05
    if mode == 'full':
        tgt = Vector((0.0, 0.0, 0.0))
    elif mode == 'face':
        tgt = anchor_v.copy()
    else:                                                  # eye: one side of the eye midpoint
        tgt = anchor_v + right * eye_half
    cam.location = tgt - fwd * 4.0
    cam.rotation_euler = (tgt - cam.location).to_track_quat('-Z', 'Y').to_euler()

    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.eevee.taa_render_samples = 4
    sc.render.resolution_x = W * SS
    sc.render.resolution_y = H * SS
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = 'PNG'
    sc.view_settings.view_transform = 'Standard'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.86, 0.86, 0.86, 1)
    clay = bpy.data.materials.new('ECLAY')
    clay.use_nodes = True
    b = next(n for n in clay.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.62, 0.62, 0.62, 1)
    b.inputs['Roughness'].default_value = 0.85
    for o in objs:
        o.data.materials.clear()
        o.data.materials.append(clay)
    for role, off, en, sz in (('Key', (-1.4, -2.0, 1.4), 180.0, 2.4),
                              ('Fill', (1.6, -1.6, 0.6), 90.0, 2.8)):
        ld = bpy.data.lights.new(role, 'AREA')
        ld.energy = en
        ld.size = sz
        o = bpy.data.objects.new(role, ld)
        sc.collection.objects.link(o)
        o.location = off
        o.rotation_euler = (Vector((0, 0, 0)) - Vector(off)).to_track_quat('-Z', 'Y').to_euler()

    # ---- 1) clay render + a camera-space depth render (EEVEE has no Z pass, so bake
    #         view_z_depth into an emission shader; the map is linear in world units)
    sc.render.filepath = str(OUT / 'cells' / f'{key}_{mode}_clay.png')
    bpy.ops.render.render(write_still=True)
    depth_far = max(0.4, ortho * 3.0)
    dmat = bpy.data.materials.new('EDEPTH')
    dmat.use_nodes = True
    dnt = dmat.node_tree
    for n in list(dnt.nodes):
        dnt.nodes.remove(n)
    d_out = dnt.nodes.new('ShaderNodeOutputMaterial')
    d_em = dnt.nodes.new('ShaderNodeEmission')
    d_cd = dnt.nodes.new('ShaderNodeCameraData')
    d_map = dnt.nodes.new('ShaderNodeMapRange')
    CAM_DIST = 4.0
    d_map.inputs['From Min'].default_value = CAM_DIST - depth_far * 0.5
    d_map.inputs['From Max'].default_value = CAM_DIST + depth_far * 0.5
    d_map.inputs['To Min'].default_value = 0.0
    d_map.inputs['To Max'].default_value = 1.0
    dnt.links.new(d_cd.outputs['View Z Depth'], d_map.inputs['Value'])
    dnt.links.new(d_map.outputs['Result'], d_em.inputs['Color'])
    dnt.links.new(d_em.outputs['Emission'], d_out.inputs['Surface'])
    for o in objs:
        o.data.materials.clear()
        o.data.materials.append(dmat)
    sc.view_settings.view_transform = 'Standard'
    sc.render.image_settings.color_depth = '16'
    sc.render.filepath = str(OUT / 'cells' / f'{key}_{mode}_depth.png')
    bpy.ops.render.render(write_still=True)
    for o in objs:
        o.data.materials.clear()
        o.data.materials.append(clay)
    sc.render.image_settings.color_depth = '8'

    def load_pixels(path):
        img = bpy.data.images.load(str(path), check_existing=False)
        w, h = img.size
        buf = np.empty(w * h * img.channels, dtype=np.float32)
        img.pixels.foreach_get(buf)
        a = buf.reshape(h, w, img.channels)
        bpy.data.images.remove(img)
        return a[::-1]           # Blender stores bottom-up

    depth_rgba = load_pixels(OUT / 'cells' / f'{key}_{mode}_depth.png')
    depth = (CAM_DIST - depth_far * 0.5) + depth_rgba[..., 0] * depth_far
    depth_ok = True

    # ---- 2) project the REAL edges (all of them, no decimation)
    # orthographic projection built by hand (Camera.calc_matrix_camera is 4.x only)
    cam_mw = cam.matrix_world
    view = np.array(cam_mw.inverted())
    RW, RH = W * SS, H * SS
    if RW >= RH:
        view_w = ortho
        view_h = ortho * RH / RW
    else:
        view_h = ortho
        view_w = ortho * RW / RH
    segs = []
    depth_min = float(depth.min())
    depth_max = float(depth.max())
    for o in objs:
        me = o.data
        mw = np.array(o.matrix_world)
        nv = len(me.vertices)
        co = np.empty(nv * 3)
        me.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3)
        wco = co @ mw[:3, :3].T + mw[:3, 3]
        hom = np.c_[wco, np.ones(len(wco))]
        vco = hom @ view.T                     # view space
        view_z = -vco[:, 2]                    # camera-space depth (positive in front)
        sx = (vco[:, 0] / (view_w * 0.5) * 0.5 + 0.5) * RW
        sy = (0.5 - vco[:, 1] / (view_h * 0.5) * 0.5) * RH
        ne = len(me.edges)
        ev = np.empty(ne * 2, dtype=np.int32)
        me.edges.foreach_get('vertices', ev)
        ev = ev.reshape(-1, 2)
        segs.append(np.c_[sx[ev[:, 0]], sy[ev[:, 0]], view_z[ev[:, 0]],
                          sx[ev[:, 1]], sy[ev[:, 1]], view_z[ev[:, 1]]])
    S_all = np.vstack(segs)
    # clip to frame
    inb = ((S_all[:, 0] > -20) & (S_all[:, 0] < W * SS + 20) & (S_all[:, 2] > 0))
    inb &= ((S_all[:, 3] > -20) & (S_all[:, 3] < W * SS + 20) & (S_all[:, 5] > 0))
    S_all = S_all[inb]
    rec['edges_total'] = int(len(S_all))

    # ---- 3) draw visible edges on the clay render (2x SS then downscale)
    clay_rgba = load_pixels(OUT / 'cells' / f'{key}_{mode}_clay.png')
    arr = (np.clip(clay_rgba[..., :3], 0, 1) * 255).astype(np.uint8)
    Hh, Ww = arr.shape[:2]
    line = np.array([38, 38, 42], dtype=np.float32)
    drawn = 0
    lens = []
    for x0, y0, z0, x1, y1, z1 in S_all:
        n = max(2, int(max(abs(x1 - x0), abs(y1 - y0))))
        if n > 400:
            continue
        ts = np.linspace(0.0, 1.0, n)
        xs = (x0 + (x1 - x0) * ts)
        ys = (y0 + (y1 - y0) * ts)
        zs = (z0 + (z1 - z0) * ts)
        ok = np.zeros(n, dtype=bool)
        for i in range(n):
            px, py = int(xs[i]), int(ys[i])
            if not (0 <= px < Ww and 0 <= py < Hh):
                continue
            d = depth[py, px]
            # visible if the edge sample is not behind the recorded depth
            zmap = zs[i]                        # already camera-space depth
            ok[i] = d > 0 and zmap <= d + 0.02
        if not ok.any():
            continue
        drawn += 1
        lens.append(float(np.hypot(x1 - x0, y1 - y0)) / SS)
        for i in np.nonzero(ok)[0]:
            px, py = int(xs[i]), int(ys[i])
            for dy in (0, 1):
                for dx in (0, 1):
                    yy, xx = py + dy, px + dx
                    if 0 <= yy < Hh and 0 <= xx < Ww:
                        arr[yy, xx] = (arr[yy, xx] * 0.25 + line * 0.75).astype(np.uint8)
    # 2x supersampled -> downscale by averaging 2x2 blocks
    hh, ww = (Hh // 2) * 2, (Ww // 2) * 2
    small = arr[:hh, :ww].astype(np.float32).reshape(hh // 2, 2, ww // 2, 2, 3).mean(axis=(1, 3))
    out_arr = small.astype(np.uint8)
    name = args.out or f'{key}_{mode}_wire.png'
    out_img = bpy.data.images.new('wire_out', width=out_arr.shape[1], height=out_arr.shape[0], alpha=False)
    flip = out_arr[::-1].astype(np.float32) / 255.0
    rgba = np.concatenate([flip, np.ones((*flip.shape[:2], 1), dtype=np.float32)], axis=2)
    out_img.pixels.foreach_set(rgba.ravel())
    out_img.filepath_raw = str(OUT / 'cells' / name)
    out_img.file_format = 'PNG'
    out_img.save()
    bpy.data.images.remove(out_img)

    rec['edges_visible'] = drawn
    rec['edge_len_px_median'] = round(float(np.median(lens)), 2) if lens else None
    rec['line_width_px'] = 1.0
    rec['resolution'] = [W, H]
    rec['ortho_scale'] = round(float(ortho), 4)
    rec['zoom'] = cfg['zoom']
    (OUT / f'edge_{key}_{mode}.json').write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding='utf-8')
    print('EDGE_OK ' + json.dumps({k: rec[k] for k in ('key', 'mode', 'edges_total', 'edges_visible',
                                                      'edge_len_px_median', 'line_width_px')}))


if __name__ == '__main__':
    main()





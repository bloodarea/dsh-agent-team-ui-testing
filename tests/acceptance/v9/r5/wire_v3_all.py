"""R5 asset review v3: full wire pass for the 12 review assets (route B: true edge projection).

Per asset: 4 views -> full (1200x1800), face (2048^2), eye (1536^2), joint (1536^2).
  decimate = False, proxy = False  (all original mesh.edges, depth-tested)
  eye / joint: auto-zoom until visible-edge median length is within 6..12 px (max 3 tries)
  full / face: composition kept intact (no px target)

CLI: blender -b --factory-startup --python-exit-code 1 --python wire_v3_all.py -- --key K --path P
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
CELLS = OUT / 'cells'
FRONT_AZ = {'tripo-real-head': 90.0, 'tripo-real-body': 90.0, 'tripo-anime-head': 90.0,
            'tripo-anime-body': 90.0, 'hunyuan-real-head': 0.0, 'hunyuan-anime-head': 0.0,
            'hunyuan-anime-painted': 0.0, 'r3-real-painted': 0.0, 'r3-anime-painted': 0.0,
            'r2-head-bust': 0.0, 'proc-real': 0.0, 'proc-anime': 0.0}

VIEWS = {
    'full': {'res': (1200, 1800)},
    'face': {'res': (2048, 2048)},
    'eye': {'res': (1536, 1536), 'target_px': (6.0, 12.0), 'aim': 9.0},
    'joint': {'res': (1536, 1536), 'target_px': (6.0, 12.0), 'aim': 9.0},
}
SS = 2
CAM_DIST = 4.0


def census(objs):
    tri = quad = ngon = 0
    for o in objs:
        c = Counter(p.loop_total for p in o.data.polygons)
        t, q = c.get(3, 0), c.get(4, 0)
        n = sum(v for k, v in c.items() if k > 4)
        assert t + q + n == len(o.data.polygons), (t, q, n, len(o.data.polygons))
        tri += t; quad += q; ngon += n
    return tri, quad, ngon


def load_pixels(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(buf)
    a = buf.reshape(h, w, img.channels)[::-1]
    bpy.data.images.remove(img)
    return a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--key', required=True)
    ap.add_argument('--path', required=True)
    ap.add_argument('--views', default='full,face,eye,joint')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
    key, path = args.key, Path(args.path)
    want = args.views.split(',')

    CELLS.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.suffix.lower() == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(path))
    else:
        bpy.ops.import_scene.gltf(filepath=str(path))
    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    tri, quad, ngon = census(objs)

    # ---- normalise to bbox height 1.0 (robust 0.5-99.5 pct), centred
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
    h = float(hi[2] - lo[2]); w = float(hi[0] - lo[0])
    s = 1.0 / max(h, 1e-6)
    T = Matrix.Translation(-Vector((lo + hi) * 0.5))
    S = Matrix.Scale(s, 4)
    for o in objs:
        o.matrix_world = S @ T @ o.matrix_world
    bpy.context.view_layer.update()

    ratio = h / max(w, 1e-6)
    full_body = ratio > 1.9
    head_h = 0.16 if full_body else 0.60          # assumed head extent in normalised units

    # ---- anchors ---------------------------------------------------------
    anchors = json.loads((OUT / 'anchors_eye.json').read_text(encoding='utf-8'))
    a = anchors.get(key, {})

    # eye objects (procedural characters) give exact eye centres
    eye_pts = [o for o in objs if any(k in o.name.lower() for k in ('eye', 'iris', 'pupil'))]
    if eye_pts:
        E = []
        for o in eye_pts:
            c = np.empty(len(o.data.vertices) * 3)
            o.data.vertices.foreach_get('co', c)
            c = c.reshape(-1, 3)
            M = np.array(o.matrix_world)
            E.append(c @ M[:3, :3].T + M[:3, 3])
        E = np.vstack(E)
        anchor = Vector((float(E[:, 0].mean()), float(E[:, 1].mean()), float(E[:, 2].mean())))
        eye_half = float((E[:, 0].max() - E[:, 0].min()) * 0.5)
        anchors_src = 'eye objects'
    else:
        anchor = Vector((float(a.get('eye_x', 0.0)), 0.0, float(a.get('eye_z', 0.07))))
        eye_half = float(a.get('eye_half', 0.09))
        anchors_src = 'anchors_eye.json'

    az = math.radians(FRONT_AZ.get(key, 0.0))
    fwd = Vector((-math.sin(az), math.cos(az), 0.0))
    right = Vector((math.cos(az), math.sin(az), 0.0))
    up = Vector((0.0, 0.0, 1.0))

    # ---- scene ------------------------------------------------------------
    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.eevee.taa_render_samples = 4
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = 'PNG'
    sc.view_settings.view_transform = 'Standard'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.55, 0.55, 0.55, 1)
    clay = bpy.data.materials.new('ECLAY')
    clay.use_nodes = True
    b = next(n for n in clay.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.42, 0.42, 0.42, 1)
    b.inputs['Roughness'].default_value = 0.85
    for o in objs:
        o.data.materials.clear()
        o.data.materials.append(clay)
    for role, off, en, sz in (('Key', (-1.4, -2.0, 1.4), 40.0, 2.4),
                              ('Fill', (1.6, -1.6, 0.6), 18.0, 2.8)):
        ld = bpy.data.lights.new(role, 'AREA')
        ld.energy = en; ld.size = sz
        o = bpy.data.objects.new(role, ld)
        sc.collection.objects.link(o)
        o.location = off
        o.rotation_euler = (Vector((0, 0, 0)) - Vector(off)).to_track_quat('-Z', 'Y').to_euler()

    dmat = bpy.data.materials.new('EDEPTH')
    dmat.use_nodes = True
    dn = dmat.node_tree
    for n in list(dn.nodes):
        dn.nodes.remove(n)
    d_out = dn.nodes.new('ShaderNodeOutputMaterial')
    d_em = dn.nodes.new('ShaderNodeEmission')
    d_cd = dn.nodes.new('ShaderNodeCameraData')
    d_map = dn.nodes.new('ShaderNodeMapRange')
    dn.links.new(d_cd.outputs['View Z Depth'], d_map.inputs['Value'])
    dn.links.new(d_map.outputs['Result'], d_em.inputs['Color'])
    dn.links.new(d_em.outputs['Emission'], d_out.inputs['Surface'])

    cd = bpy.data.cameras.new('ECam')
    cam = bpy.data.objects.new('ECam', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'

    # edge coords per object (world after normalise), cached
    obj_cache = []
    for o in objs:
        me = o.data
        nv = len(me.vertices); ne = len(me.edges)
        co = np.empty(nv * 3); me.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3)
        mw = np.array(o.matrix_world)
        wco = co @ mw[:3, :3].T + mw[:3, 3]
        ev = np.empty(ne * 2, dtype=np.int32); me.edges.foreach_get('vertices', ev)
        obj_cache.append((wco, ev.reshape(-1, 2)))

    def set_cam(tgt, ortho):
        cd.ortho_scale = ortho
        cam.location = tgt - fwd * CAM_DIST
        cam.rotation_euler = (tgt - cam.location).to_track_quat('-Z', 'Y').to_euler()

    def shoot(view, zoom=1.0):
        cfg = VIEWS[view]
        W, H = cfg['res']
        sc.render.resolution_x = W * SS
        sc.render.resolution_y = H * SS
        RW, RH = W * SS, H * SS
        if RW >= RH:
            view_w, view_h = ortho, ortho * RH / RW
        else:
            view_h, view_w = ortho, ortho * RW / RH
        # ---- clay
        for o in objs:
            o.data.materials.clear(); o.data.materials.append(clay)
        sc.render.image_settings.color_depth = '8'
        clay_path = CELLS / f'{key}_{view}_clay.png'
        sc.render.filepath = str(clay_path)
        bpy.ops.render.render(write_still=True)
        # ---- depth
        depth_far = max(0.4, ortho * 3.0)
        d_map.inputs['From Min'].default_value = CAM_DIST - depth_far * 0.5
        d_map.inputs['From Max'].default_value = CAM_DIST + depth_far * 0.5
        for o in objs:
            o.data.materials.clear(); o.data.materials.append(dmat)
        sc.render.image_settings.color_depth = '16'
        sc.render.filepath = str(CELLS / f'{key}_{view}_depth.png')
        bpy.ops.render.render(write_still=True)
        for o in objs:
            o.data.materials.clear(); o.data.materials.append(clay)
        sc.render.image_settings.color_depth = '8'
        # ---- read back
        dep = load_pixels(CELLS / f'{key}_{view}_depth.png')[..., 0]
        depth = (CAM_DIST - depth_far * 0.5) + dep * depth_far
        base = load_pixels(clay_path)
        arr = (np.clip(base[..., :3], 0, 1) * 255).astype(np.uint8)
        Hh, Ww = arr.shape[:2]
        # ---- project edges
        vm = np.array(cam.matrix_world.inverted())
        sx_parts = []; sy_parts = []; sz_parts = []
        for wco, ev in obj_cache:
            vco = np.c_[wco, np.ones(len(wco))] @ vm.T
            vz = -vco[:, 2]
            sx = (vco[:, 0] / (view_w * 0.5) * 0.5 + 0.5) * RW
            sy = (0.5 - vco[:, 1] / (view_h * 0.5) * 0.5) * RH
            sx_parts.append(sx); sy_parts.append(sy); sz_parts.append(vz)
        # per-object edges with index into concatenated vertex arrays
        off = 0
        e_list = []
        for i, (wco, ev) in enumerate(obj_cache):
            e_list.append(ev + off)
            off += len(wco)
        SX = np.concatenate(sx_parts); SY = np.concatenate(sy_parts); SZ = np.concatenate(sz_parts)
        EV = np.vstack(e_list)
        x0 = SX[EV[:, 0]]; y0 = SY[EV[:, 0]]; z0 = SZ[EV[:, 0]]
        x1 = SX[EV[:, 1]]; y1 = SY[EV[:, 1]]; z1 = SZ[EV[:, 1]]
        inb = ((x0 > -20) & (x0 < RW + 20) & (y0 > -20) & (y0 < RH + 20) & (z0 > 0) &
               (x1 > -20) & (x1 < RW + 20) & (y1 > -20) & (y1 < RH + 20) & (z1 > 0))
        x0, y0, z0, x1, y1, z1 = x0[inb], y0[inb], z0[inb], x1[inb], y1[inb], z1[inb]
        edges_total = int(len(x0))
        # ---- visibility + drawing: 1 sample per supersampled pixel along every edge
        E = len(x0)
        L = np.hypot(x1 - x0, y1 - y0)
        n = np.maximum(2, np.ceil(L).astype(np.int32))
        tot = int(n.sum())
        if tot > 40_000_000:                 # memory guard: thin the sampling density
            n = np.maximum(2, n // 2)
            tot = int(n.sum())
        idx = np.repeat(np.arange(E), n)
        starts = np.cumsum(n) - n
        t = (np.arange(tot, dtype=np.float32) - np.repeat(starts, n)) / np.repeat(n - 1, n)
        xs = x0[idx] + (x1 - x0)[idx] * t
        ys = y0[idx] + (y1 - y0)[idx] * t
        zs = z0[idx] + (z1 - z0)[idx] * t
        px = np.clip(xs, 0, Ww - 1).astype(np.int32)
        py = np.clip(ys, 0, Hh - 1).astype(np.int32)
        dv = depth[py, px]
        vis = (zs <= dv + 0.02) & (dv > 0) & (xs >= 0) & (xs < Ww) & (ys >= 0) & (ys < Hh)
        any_vis = np.zeros(E, dtype=bool)
        any_vis[np.unique(idx[vis])] = True
        n_vis = int(any_vis.sum())
        # ---- draw
        ss = SS
        ys_v = py[vis]; xs_v = px[vis]
        for dy in (0, 1):
            for dx in (0, 1):
                yy = np.clip(ys_v + dy, 0, Hh - 1); xx = np.clip(xs_v + dx, 0, Ww - 1)
                arr[yy, xx] = (arr[yy, xx].astype(np.float32) * 0.25 + np.array([38., 38., 42.]) * 0.75).astype(np.uint8)
        # ---- downsample 2x
        hh, ww = (Hh // 2) * 2, (Ww // 2) * 2
        small = arr[:hh, :ww].astype(np.float32).reshape(hh // 2, 2, ww // 2, 2, 3).mean(axis=(1, 3))
        out_arr = small.astype(np.uint8)
        out_path = CELLS / f'{key}_{view}_wire.png'
        im = bpy.data.images.new('wire_out', width=out_arr.shape[1], height=out_arr.shape[0], alpha=False)
        flip = out_arr[::-1].astype(np.float32) / 255.0
        rgba = np.concatenate([flip, np.ones((*flip.shape[:2], 1), dtype=np.float32)], axis=2)
        im.pixels.foreach_set(rgba.ravel())
        im.filepath_raw = str(out_path)
        im.file_format = 'PNG'
        im.save()
        bpy.data.images.remove(im)
        # ---- stats
        lex = L / SS
        med = float(np.median(lex[any_vis])) if n_vis else None
        rec = {'key': key, 'view': view, 'resolution': [W, H],
               'ortho_scale': round(float(ortho), 4),
               'zoom': round(float(zoom), 2),
               'edges_total': edges_total, 'edges_visible': n_vis,
               'edge_len_px_median': None if med is None else round(med, 2),
               'line_width_px': 1.0,
               'decimate': False, 'proxy': False,
               'target_px': VIEWS[view].get('target_px'),
               'target_met': (VIEWS[view].get('target_px') is None) or
                             (med is not None and 6.0 <= med <= 12.0)}
        return rec

    # ---- base framing per view -------------------------------------------
    # base ortho: full = whole model (1.05 tall), face = head box, eye/joint start from a guess
    base = {}
    base['full'] = (Vector((0, 0, 0)), 1.05)
    # face: head box
    face_c = Vector((0.0, 0.0, anchor.z + (0.03 if not full_body else 0.01)))
    face_ortho = head_h * 0.95 if not full_body else head_h * 1.35
    base['face'] = (face_c, face_ortho)
    # eye: centred on ONE eye (half IPD to the right of the eye midpoint)
    eye_tgt = anchor + right * eye_half
    base['eye'] = (eye_tgt, head_h * 0.20)
    # joint: shoulder / neck-shoulder
    a2 = anchors.get(key, {})
    if full_body:
        joint_c = Vector((float(a2.get('joint_x', 0.10)), 0.0, float(a2.get('joint_z', 0.30))))
    else:
        joint_c = Vector((float(a2.get('joint_x', 0.12)), 0.0, float(a2.get('joint_z', -0.30))))
    base['joint'] = (joint_c, head_h * 0.30)

    results = {}
    for view in want:
        tgt, ortho = base[view]
        zoom = 1.0
        rec = None
        tries = 0
        ortho_limit = face_ortho if view in ('eye', 'joint') else None
        while tries < 3:
            set_cam(tgt, ortho)
            rec = shoot(view, zoom=zoom)
            tries += 1
            if VIEWS[view].get('target_px') is None:
                break
            lo_t, hi_t = VIEWS[view]['target_px']
            m = rec['edge_len_px_median']
            if m is None or lo_t <= m <= hi_t:
                break
            factor = VIEWS[view]['aim'] / max(m, 1e-3)
            new_ortho = ortho / factor
            if ortho_limit and new_ortho > ortho_limit:
                # zooming out to reach 6-12 px would throw the close-up away (coarse mesh):
                # keep the close framing and say so
                rec['zoom_note'] = ('median %.2f px outside 6-12: zoom-out blocked at face framing '
                                    '(coarse mesh)' % m)
                break
            zoom *= factor
            ortho = new_ortho
        rec['tries'] = tries
        rec['decimate'] = False
        rec['proxy'] = False
        (OUT / f'edge_{key}_{view}.json').write_text(json.dumps(rec, ensure_ascii=False, indent=2),
                                                     encoding='utf-8')
        results[view] = rec
        print('WIRE_OK ' + json.dumps({'key': key, 'view': view, 'median': rec['edge_len_px_median'],
                                       'zoom': rec['zoom'], 'tries': tries,
                                       'vis': rec['edges_visible']}), flush=True)

    (OUT / f'edge_{key}_all.json').write_text(json.dumps(
        {'key': key, 'anchors_src': anchors_src, 'full_body': full_body, 'ratio': round(ratio, 3),
         'topology': {'tri': tri, 'quad': quad, 'ngon': ngon,
                      'quad_ratio': round(quad / max(1, tri + quad + ngon), 4)},
         'views': results}, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()


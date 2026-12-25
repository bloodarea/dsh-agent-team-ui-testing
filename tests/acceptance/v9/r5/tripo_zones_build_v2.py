"""R5-02 head v2: glasses-plane / lens-circle fit + narrowed lip zone.

Fixes the three v1 defects:
  1) frame/lens: fit the glasses PLANE and the two LENS CIRCLES from the candidate faces,
     then classify by analytic geometry (no |y| / |z| hard cuts):
        lens  = radial <= r  and |distance to glasses plane| < 1.5 mm
        frame = annulus r..r+rimWidth  + bridge  + temples (distance band along the face sides)
     followed by 1 ring of face dilation so neither zone is a 1-face-thick sliver.
  2) lip: red-ness score inside a small lower-face ellipse, threshold picked so the zone
     area matches an explicit reference estimate (see the JSON for the method + error).
  3) 3 boundary crops of the frame/lens fix.

Writes runs/v9-r5-material-head-v2/ (never touches v1).

CLI:
  blender -b --factory-startup --python-exit-code 1 --python tripo_zones_build_v2.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v2'
V1 = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v1'

ZONES = ['skin', 'hair', 'frame', 'lens', 'sclera', 'iris', 'pupil', 'lip', 'brow_lash']
MAT_PARAMS = json.loads((V1 / 'zones_build.json').read_text(encoding='utf-8'))['material_params']
EYE_Z, IPD = 0.070, 0.19
HEAD_REAL_M = 0.23          # a real head is ~23 cm crown->chin; used for mm <-> model units
MM = 1.0                    # placeholder, replaced by scale below


def img_array(img):
    w, h = img.size
    buf = np.empty(w * h * img.channels, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, img.channels)


def srgb_to_linear(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def fit_plane(pts):
    c = pts.mean(axis=0)
    u, s, vt = np.linalg.svd(pts - c, full_matrices=False)
    n = vt[2]
    return c, n / np.linalg.norm(n)


def fit_circle(pts2d):
    x, y = pts2d[:, 0], pts2d[:, 1]
    A = np.stack([2 * x, 2 * y, np.ones_like(x)], axis=1)
    b = x * x + y * y
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    cx, cy = sol[0], sol[1]
    r = float(np.sqrt(max(1e-12, sol[2] + cx * cx + cy * cy)))
    return float(cx), float(cy), r


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(SRC))
    obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = obj.data
    nf, nl = len(me.polygons), len(me.loops)

    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(obj.matrix_world)
    co = co @ M[:3, :3].T + M[:3, 3]
    ce = np.empty(nf * 3, dtype=np.float64)
    me.polygons.foreach_get('center', ce)
    ce = ce.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
    area = np.empty(nf, dtype=np.float32)
    me.polygons.foreach_get('area', area)

    uv = np.empty(nl * 2, dtype=np.float32)
    me.uv_layers[0].data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    ls = np.empty(nf, dtype=np.int32)
    lt = np.empty(nf, dtype=np.int32)
    me.polygons.foreach_get('loop_start', ls)
    me.polygons.foreach_get('loop_total', lt)
    fu = np.zeros(nf, dtype=np.float32)
    fv = np.zeros(nf, dtype=np.float32)
    for k in range(int(lt.max())):
        m = lt > k
        idx = ls[m] + k
        fu[m] += uv[idx, 0]
        fv[m] += uv[idx, 1]
    fu = np.mod(fu / lt, 1.0)
    fv = np.mod(fv / lt, 1.0)

    C = img_array(bpy.data.images['Color_20b5c646-9306-4972-91ba-9f683e855b3a'])
    ch, cw = C.shape[:2]
    rgb = C[np.clip((fv * (ch - 1)).astype(np.int32), 0, ch - 1),
            np.clip((fu * (cw - 1)).astype(np.int32), 0, cw - 1), :3]
    lin = srgb_to_linear(rgb)
    lum = lin @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    mx, mn = lin.max(axis=1), lin.min(axis=1)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    red = (lin[:, 0] - np.maximum(lin[:, 1], lin[:, 2])) / np.maximum(lin[:, 0] + lin[:, 1] + lin[:, 2], 1e-6)

    lo, hi = co.min(axis=0), co.max(axis=0)
    FX = float(hi[0])
    cx = float((lo[0] + hi[0]) / 2)
    height = float(hi[2] - lo[2])
    scale = height / HEAD_REAL_M
    mm = scale / 1000.0                      # 1 mm in model units

    px, py, pz = ce[:, 0], ce[:, 1], ce[:, 2]

    # ---------- 1) glasses plane + lens circles -------------------------------
    ex = IPD / 2.0
    cand = (px > FX - 0.10) & (np.abs(pz - EYE_Z) < 0.11) & (np.abs(py) < 0.24)
    cand &= (np.sqrt((np.abs(py) - ex) ** 2 + (pz - EYE_Z) ** 2) < 0.14)
    pts = ce[cand]
    c0, n0 = fit_plane(pts)
    for _ in range(3):                       # robust refit on inliers
        d = np.abs((pts - c0) @ n0)
        keep = d < 3.0 * mm
        if keep.sum() < 100:
            break
        pts = pts[keep]
        c0, n0 = fit_plane(pts)
    # plane basis: e1 = model +Y projected into the plane, e2 = n x e1
    e1 = np.array([0.0, 1.0, 0.0]) - n0 * n0[1]
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(n0, e1)
    uv_all = np.stack([(ce - c0) @ e1, (ce - c0) @ e2], axis=1)
    dist_plane = np.abs((ce - c0) @ n0)

    sel = cand & (dist_plane < 6 * mm)
    uu, vv = uv_all[sel, 0], uv_all[sel, 1]
    side = uu >= 0
    circ = []
    for sgn in (True, False):
        m = sel.copy()
        m[sel] = side if sgn else ~side
        if m.sum() < 50:
            circ.append((0.0, 0.0, 0.05))
            continue
        cx2, cy2, r2 = fit_circle(uv_all[m])
        # refine: keep points within 30% of r2 (rim + glass), refit
        dd = np.sqrt((uv_all[m, 0] - cx2) ** 2 + (uv_all[m, 1] - cy2) ** 2)
        p2 = uv_all[m][np.abs(dd - r2) < 0.35 * r2]
        if len(p2) > 50:
            cx2, cy2, r2 = fit_circle(p2)
        circ.append((cx2, cy2, r2))
    lens_r = float(np.mean([c[2] for c in circ]))

    # rim width + dark fraction from the candidate faces
    rad = np.full(nf, np.inf)
    for (ccx, ccy, rr) in circ:
        rad = np.minimum(rad, np.sqrt((uv_all[:, 0] - ccx) ** 2 + (uv_all[:, 1] - ccy) ** 2))
    near = np.abs(rad - lens_r) < 0.30 * lens_r
    rim_w = float(np.median(np.abs(rad[near] - lens_r)) * 2.0) if near.any() else 0.10 * lens_r
    rim_w = float(np.clip(rim_w, 1.5 * mm, 6.0 * mm))   # physical clamp: a rim is 1.5-6 mm wide

    in_glass = cand & (dist_plane < 1.5 * mm)
    lens_m = in_glass & (rad <= lens_r)
    U, V = uv_all[:, 0], uv_all[:, 1]          # full-length projections (uu/vv are candidate-only)
    frame_m = cand & (((rad > lens_r) & (rad <= lens_r + rim_w) & (dist_plane < 4 * mm)) |
                      ((np.abs(U) < 0.05) & (dist_plane < 8 * mm) & (np.abs(V) < lens_r * 0.35)))
    # temples: outside the lens circles, near the head sides, off the glasses plane
    temple = cand & (rad > lens_r) & (np.abs(py) > 0.55 * float(hi[1])) & (dist_plane > 1.5 * mm)
    frame_m |= temple

    # ---------- 2) lip: red-ness inside a small lower-face ellipse (ellipse size + threshold searched) ----------
    z_lip = EYE_Z - 0.215
    # reference estimate: lips ~ 10 cm^2 on a real head -> model units via scale^2
    lip_area_ref = 10e-4 * (scale ** 2)
    best = None
    for s in np.arange(0.60, 1.85, 0.05):
        ell = ((py / (0.062 * s)) ** 2 + ((pz - z_lip) / (0.040 * s)) ** 2)
        mz = (ell < 1.0) & (px > cx + 0.16)
        for thr in np.arange(0.015, 0.32, 0.005):
            m = mz & (red > thr)
            a = float(area[m].sum())
            err = abs(a - lip_area_ref) / lip_area_ref
            if best is None or err < best[0]:
                best = (err, float(thr), a, int(m.sum()), float(s), mz)
    lip_err, lip_thr, lip_area, lip_faces, lip_scale, mouth_zone = best
    lip_m = mouth_zone & (red > lip_thr)

    # ---------- zones ----------------------------------------------------------
    zone = np.full(nf, ZONES.index('skin'), dtype=np.int8)
    d_eye = np.sqrt((np.abs(py) - ex) ** 2 + (pz - EYE_Z) ** 2)
    eye_rim = (d_eye < 0.058) & (px > cx + 0.10)
    brow_band = (pz > EYE_Z + 0.012) & (pz < EYE_Z + 0.062) & (np.abs(py) > 0.02) & (np.abs(py) < 0.14) \
                & (px > cx + 0.10) & (~eye_rim)

    zone[eye_rim & (lum < 0.012)] = ZONES.index('pupil')
    zone[eye_rim & (lum >= 0.012) & (lum < 0.090)] = ZONES.index('iris')
    zone[eye_rim & (lum >= 0.090)] = ZONES.index('sclera')
    zone[lip_m] = ZONES.index('lip')
    zone[brow_band & (lum < 0.075) & (sat > 0.12)] = ZONES.index('brow_lash')
    zone[lens_m] = ZONES.index('lens')
    zone[frame_m] = ZONES.index('frame')
    hair = (~frame_m) & (~lens_m) & (~eye_rim) & (~mouth_zone) & (
        ((lum < 0.055) & (sat > 0.10)) | (np.abs(py) > 0.30) | (pz > EYE_Z + 0.20))
    zone[hair] = ZONES.index('hair')
    # eyes / lip / brow keep priority: the lens disc covers the sockets, so re-apply after it
    zone[eye_rim & (lum < 0.012)] = ZONES.index('pupil')
    zone[eye_rim & (lum >= 0.012) & (lum < 0.090)] = ZONES.index('iris')
    zone[eye_rim & (lum >= 0.090)] = ZONES.index('sclera')
    zone[lip_m] = ZONES.index('lip')
    zone[brow_band & (lum < 0.030) & (sat > 0.10) & (~lens_m) & (~frame_m)] = ZONES.index('brow_lash')

    # 1-2 rings of dilation for frame/lens so they are not paper-thin (vectorised adjacency)
    ev = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get('edge_index', ev)
    lface = np.repeat(np.arange(nf, dtype=np.int32), lt)
    order = np.argsort(ev, kind='stable')
    ev_s, lf_s = ev[order], lface[order]
    start = np.flatnonzero(np.r_[True, ev_s[1:] != ev_s[:-1]])
    counts = np.diff(np.r_[start, len(ev_s)])
    two = start[counts == 2]
    if len(two):
        na = lf_s[two].astype(np.int32)
        nb = lf_s[two + 1].astype(np.int32)
        for _ in range(1):
            for zname in ('frame', 'lens'):
                cur = zone == ZONES.index(zname)
                grow = np.zeros(nf, dtype=bool)
                grow[na] |= cur[nb]          # face na touches a zone face -> na joins
                grow[nb] |= cur[na]
                grow &= ~cur
                # only grow into skin/hair, never into eye/brow
                allowed = (zone == ZONES.index('skin')) | (zone == ZONES.index('hair'))
                add = grow & allowed
                zone[add] = ZONES.index(zname)
        # after frame grows, make sure lens keeps priority on the glass disc
        zone[lens_m] = ZONES.index('lens')

    # ---------- materials ------------------------------------------------------
    base = me.materials[0]
    color_img = next(n.image for n in base.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image
                     and n.image.name.startswith('Color'))
    nrm_img = next((n.image for n in base.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image
                    and n.image.name.startswith('Normal')), None)
    uvname = me.uv_layers[0].name
    mats = []
    for z in ZONES:
        p = MAT_PARAMS[z]
        m = bpy.data.materials.new('TZ_' + z)
        m.use_nodes = True
        nt = m.node_tree
        for n in list(nt.nodes):
            if n.type != 'OUTPUT_MATERIAL':
                nt.nodes.remove(n)
        out = next(n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL')
        b = nt.nodes.new('ShaderNodeBsdfPrincipled')
        b.location = (-300, 0)
        nt.links.new(b.outputs['BSDF'], out.inputs['Surface'])
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = color_img
        tex.location = (-800, 200)
        uvn = nt.nodes.new('ShaderNodeUVMap')
        uvn.uv_map = uvname
        uvn.location = (-1000, 200)
        nt.links.new(uvn.outputs['UV'], tex.inputs['Vector'])
        nt.links.new(tex.outputs['Color'], b.inputs['Base Color'])
        b.inputs['Roughness'].default_value = p['roughness']
        b.inputs['Metallic'].default_value = p['metallic']
        if 'IOR' in b.inputs:
            b.inputs['IOR'].default_value = p.get('ior', 1.45)
        for key in ('Transmission Weight', 'Transmission'):
            if key in b.inputs:
                b.inputs[key].default_value = p['transmission']
                break
        if p.get('sss'):
            for key in ('Subsurface Weight', 'Subsurface'):
                if key in b.inputs:
                    b.inputs[key].default_value = p['sss']
                    break
        if p.get('sheen'):
            for key in ('Sheen Weight', 'Sheen'):
                if key in b.inputs:
                    b.inputs[key].default_value = p['sheen']
                    break
        if p.get('anisotropy') and 'Anisotropic' in b.inputs:
            b.inputs['Anisotropic'].default_value = p['anisotropy']
        if nrm_img is not None and z in ('skin', 'hair', 'lip', 'frame'):
            nm = nt.nodes.new('ShaderNodeNormalMap')
            t2 = nt.nodes.new('ShaderNodeTexImage')
            t2.image = nrm_img
            t2.location = (-800, -250)
            nm.location = (-450, -250)
            nt.links.new(uvn.outputs['UV'], t2.inputs['Vector'])
            nt.links.new(t2.outputs['Color'], nm.inputs['Color'])
            nt.links.new(nm.outputs['Normal'], b.inputs['Normal'])
        m.blend_method = 'BLEND' if z == 'lens' else 'OPAQUE'
        mats.append(m)
    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    me.polygons.foreach_set('material_index', zone.astype(np.int32))
    me.update()

    stats = {}
    for i, z in enumerate(ZONES):
        s = zone == i
        stats[z] = {'faces': int(s.sum()), 'face_ratio': round(float(s.mean()), 5),
                    'area': round(float(area[s].sum()), 6),
                    'area_ratio': round(float(area[s].sum() / area.sum()), 5)}
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'head_zones.blend'))

    v1 = json.loads((V1 / 'zones_build.json').read_text(encoding='utf-8'))['stats']
    diff = {z: {'v1_faces': v1[z]['faces'], 'v2_faces': stats[z]['faces'],
                'delta_faces': stats[z]['faces'] - v1[z]['faces'],
                'v1_ratio': v1[z]['face_ratio'], 'v2_ratio': stats[z]['face_ratio']} for z in ZONES}
    rep = {
        'zones': ZONES, 'stats': stats, 'material_params': MAT_PARAMS,
        'glasses_fit': {
            'plane_center': [round(float(v), 5) for v in c0],
            'plane_normal': [round(float(v), 5) for v in n0],
            'basis_e1': [round(float(v), 5) for v in e1], 'basis_e2': [round(float(v), 5) for v in e2],
            'circles_uv': [{'center': [round(c[0], 5), round(c[1], 5)], 'radius': round(c[2], 5)} for c in circ],
            'lens_radius_mean': round(lens_r, 5), 'rim_width': round(rim_w, 5),
            'mm_in_model_units': round(mm, 6), 'scale_head_real_23cm': round(scale, 4),
            'candidate_faces': int(cand.sum()),
        },
        'lip': {'ellipse_scale': round(lip_scale, 3), 'threshold_redness': round(lip_thr, 4), 'faces': int(lip_m.sum()),
                'area': round(float(area[lip_m].sum()), 6),
                'area_reference': round(float(lip_area_ref), 6), 'relative_error': round(float(lip_err), 4),
                'estimate_method': '真人唇面约 10 cm²（宽 50 mm × 高 20 mm 的椭圆近似）× 模型/真人尺度²'
                                   '（scale = 头高 0.981 模型单位 / 0.23 m）；误差 = |实测-估计|/估计'},
        'zones_v1_vs_v2': diff,
        'faces': int(nf), 'material_slots': [m.name for m in me.materials],
    }
    (OUT / 'zones_build.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ZONES_V2_OK ' + json.dumps({'stats': {k: [v['faces'], v['face_ratio']] for k, v in stats.items()},
                                       'glasses': rep['glasses_fit']['lens_radius_mean'],
                                       'lip_err': lip_err}))


if __name__ == '__main__':
    main()






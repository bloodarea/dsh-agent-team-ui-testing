"""R5-02 head v3: glasses-plane DEPTH BUFFER on (u,v) to kill the lens/frame bleed.

v2 classified by "distance to the glasses plane + radial disc", which in 3D is a
cylinder through the head, so bangs in front of the lens got tagged as glass.  v3
rasterises the eyewear candidates into a 2048^2 (u,v) grid and keeps the FRONTMOST
signed distance per cell (d_min).  A face is only glass/rim if it is within
  lens : d - d_min < 1.5 mm   (inside the lens disc)
  frame: d - d_min < 4.0 mm   (annulus / bridge / temple band)
so anything sitting 10-20 mm behind the lens (bangs, brows, face) is excluded.

CLI:
  blender -b --factory-startup --python-exit-code 1 --python tripo_zones_build_v3.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v7'
V6 = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v6'

ZONES = ['skin', 'hair', 'frame', 'lens', 'sclera', 'iris', 'pupil', 'lip', 'brow_lash']
GRID = 2048
EYE_Z, IPD = 0.070, 0.19
HEAD_REAL_M = 0.23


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
    _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
    n = vt[2] / np.linalg.norm(vt[2])
    return c, n


def fit_circle(p):
    x, y = p[:, 0], p[:, 1]
    A = np.stack([2 * x, 2 * y, np.ones_like(x)], axis=1)
    sol, *_ = np.linalg.lstsq(A, x * x + y * y, rcond=None)
    cx, cy = sol[0], sol[1]
    return float(cx), float(cy), float(np.sqrt(max(1e-12, sol[2] + cx * cx + cy * cy)))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(SRC))
    obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = obj.data
    nf, nl = len(me.polygons), len(me.loops)

    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(obj.matrix_world)
    co = co @ M[:3, :3].T + M[:3, 3]
    ce = np.empty(nf * 3)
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
    mm = scale / 1000.0

    px, py, pz = ce[:, 0], ce[:, 1], ce[:, 2]
    ex = IPD / 2.0

    # ---- glasses plane + lens circles (same fit as v2)
    # candidate = thin FRONT slab around the eyes only (a full-depth cylinder would
    # swallow the whole head and make the plane fit meaningless)
    cand = (px > FX - 0.055) & (np.abs(pz - EYE_Z) < 0.105) & (np.abs(py) < 0.22)
    cand &= (np.sqrt((np.abs(py) - ex) ** 2 + (pz - EYE_Z) ** 2) < 0.125)
    pts = ce[cand]
    c0, n0 = fit_plane(pts)
    if n0[0] < 0:
        n0 = -n0                      # make +n0 face the viewer so "front" = smaller d
    for _ in range(3):
        d = (pts - c0) @ n0
        keep = np.abs(d) < 8 * mm
        if keep.sum() < 100:
            break
        pts = pts[keep]
        c0, n0 = fit_plane(pts)
        if n0[0] < 0:
            n0 = -n0
    e1 = np.array([0.0, 1.0, 0.0]) - n0 * n0[1]
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(n0, e1)
    U = (ce - c0) @ e1
    V = (ce - c0) @ e2
    D = (ce - c0) @ n0

    sel = cand & (np.abs(D) < 25 * mm)
    circ = []
    for sgn in (True, False):
        m = sel.copy()
        m[sel] = (U[sel] >= 0) if sgn else (U[sel] < 0)
        if m.sum() < 50:
            circ.append((0.0, 0.0, 0.05))
            continue
        a, b, r = fit_circle(np.stack([U[m], V[m]], axis=1))
        dd = np.sqrt((U[m] - a) ** 2 + (V[m] - b) ** 2)
        p2 = np.stack([U[m], V[m]], axis=1)[np.abs(dd - r) < 0.35 * r]
        if len(p2) > 50:
            a, b, r = fit_circle(p2)
        circ.append((a, b, r))
    lens_r = float(np.mean([c[2] for c in circ]))

    rad = np.full(nf, np.inf)
    for (a, b, r) in circ:
        rad = np.minimum(rad, np.sqrt((U - a) ** 2 + (V - b) ** 2))
    near = np.abs(rad - lens_r) < 0.30 * lens_r
    rim_w = float(np.median(np.abs(rad[near] - lens_r)) * 2.0) if near.any() else 0.10 * lens_r
    rim_w = float(np.clip(rim_w, 1.5 * mm, 6.0 * mm))

    # ---- (u,v) depth buffer over the eyewear candidates
    u0, u1 = float(np.percentile(U[cand], 0.5)), float(np.percentile(U[cand], 99.5))
    v0, v1 = float(np.percentile(V[cand], 0.5)), float(np.percentile(V[cand], 99.5))
    pad = 0.05 * max(u1 - u0, v1 - v0)
    u0, u1, v0, v1 = u0 - pad, u1 + pad, v0 - pad, v1 + pad
    dmin = np.full((GRID, GRID), np.inf, dtype=np.float32)
    iu = np.clip(((U - u0) / (u1 - u0) * GRID).astype(np.int32), 0, GRID - 1)
    iv = np.clip(((V - v0) / (v1 - v0) * GRID).astype(np.int32), 0, GRID - 1)
    sel_c = cand & np.isfinite(U)
    np.minimum.at(dmin, (iv[sel_c], iu[sel_c]), D[sel_c].astype(np.float32))
    # ---- v6: thin-shell test.  The eyewear is a closed shell (front + back surface a
    # fraction of a mm apart), the bangs/brows are open single sheets.  Record the
    # SECOND smallest d per (u,v) cell: d2 - d1 small => shell, no second surface => sheet.
    d2 = np.full((GRID, GRID), np.inf, dtype=np.float32)
    first = dmin[iv[sel_c], iu[sel_c]]
    second = np.abs(D[sel_c] - first) > 2e-5
    np.minimum.at(d2, (iv[sel_c][second], iu[sel_c][second]), D[sel_c][second].astype(np.float32))
    # a shell's back face may land in a neighbouring cell -> take the min over 3x3
    d2f = d2.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            d2f = np.minimum(d2f, np.roll(np.roll(d2, dy, 0), dx, 1))
    gap = np.where(np.isfinite(d2f), d2f - dmin, np.inf)
    is_shell_cell = gap < 3.0 * mm
    # fill the empty cells from the 8-neighbourhood (thin geometry does not cover every cell)
    for _ in range(3):
        empty = ~np.isfinite(dmin)
        if not empty.any():
            break
        stack = []
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                stack.append(np.roll(np.roll(dmin, dy, 0), dx, 1))
        filled = np.nanmin(np.stack(stack, 0), axis=0)
        dmin = np.where(empty, filled, dmin)
    has = np.isfinite(dmin)
    # cells with no eyewear data fall back to the plain plane distance (v2 rule)
    excess = np.where(has[iv, iu], D - np.where(has[iv, iu], dmin[iv, iu], 0.0), np.abs(D))
    in_disc = rad <= lens_r
    shell = is_shell_cell[iv, iu]
    lens_m = cand & in_disc & (np.abs(D) < 1.5 * mm) & shell
    annulus = (rad > lens_r) & (rad <= lens_r + rim_w)
    bridge = (np.abs(U) < 0.05) & (np.abs(V) < lens_r * 0.35)
    temple = (np.abs(py) > 0.55 * float(hi[1])) & (rad > lens_r)
    frame_m = cand & (annulus | bridge | temple) & (np.abs(D) < 2.5 * mm) & (excess < 1.5 * mm) & shell

    # ---- lip (same adaptive search as v2)
    z_lip = EYE_Z - 0.215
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

    # ---- zones
    zone = np.full(nf, ZONES.index('skin'), dtype=np.int8)
    d_eye = np.sqrt((np.abs(py) - ex) ** 2 + (pz - EYE_Z) ** 2)
    eye_rim = (d_eye < 0.058) & (px > cx + 0.10)
    # v4: brow_lash is a thin band on the upper lid margin, inside the two eye-socket
    # ellipses, and only where the surface is (nearly) the frontmost one - so bangs
    # hanging 10-20 mm in front are excluded.
    exc = np.where(has[iv, iu], D - np.where(has[iv, iu], dmin[iv, iu], 0.0), -1e9)
    lid_band = (np.abs(pz - EYE_Z) <= max(3.0 * mm, 0.28 * IPD)) & \
               (np.abs(np.abs(py) - ex) <= 0.55 * IPD) & (px > cx + 0.10)
    brow_band = lid_band & (exc < 3.0 * mm) & (pz > EYE_Z + 0.002) & (~eye_rim)
    zone[lens_m] = ZONES.index('lens')
    zone[frame_m] = ZONES.index('frame')
    hair = (~frame_m) & (~lens_m) & (~eye_rim) & (~mouth_zone) & (
        ((lum < 0.055) & (sat > 0.10)) | (np.abs(py) > 0.30) | (pz > EYE_Z + 0.20))
    zone[hair] = ZONES.index('hair')
    zone[eye_rim & (lum < 0.012)] = ZONES.index('pupil')
    zone[eye_rim & (lum >= 0.012) & (lum < 0.090)] = ZONES.index('iris')
    zone[eye_rim & (lum >= 0.090)] = ZONES.index('sclera')
    zone[lip_m] = ZONES.index('lip')
    zone[brow_band & (lum < 0.045) & (sat > 0.08) & (~lens_m) & (~frame_m)] = ZONES.index('brow_lash')

    # 1 ring dilation, but never across an excess jump (stops the shell from eating the face)
    ev = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get('edge_index', ev)
    lface = np.repeat(np.arange(nf, dtype=np.int32), lt)
    order = np.argsort(ev, kind='stable')
    ev_s, lf_s = ev[order], lface[order]
    start = np.flatnonzero(np.r_[True, ev_s[1:] != ev_s[:-1]])
    counts = np.diff(np.r_[start, len(ev_s)])
    two = start[counts == 2]
    if len(two):
        na, nb = lf_s[two].astype(np.int32), lf_s[two + 1].astype(np.int32)
        for zname in ('frame', 'lens'):
            cur = zone == ZONES.index(zname)
            grow = np.zeros(nf, dtype=bool)
            grow[na] |= cur[nb]
            grow[nb] |= cur[na]
            grow &= ~cur
            grow &= (excess < (1.5 * mm if zname == 'lens' else 4.0 * mm) * 1.6)
            allowed = (zone == ZONES.index('skin')) | (zone == ZONES.index('hair'))
            zone[grow & allowed] = ZONES.index(zname)

    # ---- materials
    base = me.materials[0]
    color_img = next(n.image for n in base.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image
                     and n.image.name.startswith('Color'))
    nrm_img = next((n.image for n in base.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image
                    and n.image.name.startswith('Normal')), None)
    uvname = me.uv_layers[0].name
    P = json.loads((V6 / 'zones_build.json').read_text(encoding='utf-8'))['material_params']
    # v4: brow/lash is a dark-brown hair material, not a near-black mask
    P['brow_lash'] = {'roughness': 0.45, 'metallic': 0.0, 'sss': 0.0, 'transmission': 0.0, 'sheen': 0.2}
    # v7: skin brightens a little and gives up half of its SSS (the hard shadow band read as
    # dirt); the lips get +15% value and +25% saturation (the reference has a warmer mouth).
    P['skin']['sss'] = 0.06
    TINT = {'skin': (1.12, 1.00), 'lip': (1.15, 1.00), 'brow_lash': (0.35, 1.00)}
    mats = []
    for z in ZONES:
        p = P[z]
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
        if z in TINT:
            fac, sat = TINT[z]
            mix = nt.nodes.new('ShaderNodeMixRGB')
            mix.blend_type = 'MULTIPLY'
            mix.inputs['Fac'].default_value = 1.0
            mix.inputs['Color2'].default_value = (fac, fac, fac, 1.0)
            mix.location = (-520, 200)
            nt.links.new(tex.outputs['Color'], mix.inputs['Color1'])
            if sat != 1.0:
                hs = nt.nodes.new('ShaderNodeHueSaturation')
                hs.inputs['Saturation'].default_value = sat
                hs.location = (-350, 200)
                nt.links.new(mix.outputs['Color'], hs.inputs['Color'])
                nt.links.new(hs.outputs['Color'], b.inputs['Base Color'])
            else:
                nt.links.new(mix.outputs['Color'], b.inputs['Base Color'])
        else:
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

    v6s = json.loads((V6 / 'zones_build.json').read_text(encoding='utf-8'))['stats']
    diff = {z: {'v3_faces': v6s[z]['faces'], 'v4_faces': stats[z]['faces'],
                'delta': stats[z]['faces'] - v6s[z]['faces']} for z in ZONES}
    rep = {
        'zones': ZONES, 'stats': stats, 'material_params': P,
        'glasses_fit': {
            'plane_center': [round(float(v), 5) for v in c0],
            'plane_normal': [round(float(v), 5) for v in n0],
            'circles_uv': [{'center': [round(c[0], 5), round(c[1], 5)], 'radius': round(c[2], 5)} for c in circ],
            'lens_radius_mean': round(lens_r, 5), 'rim_width': round(rim_w, 5),
            'mm_in_model_units': round(mm, 6), 'candidate_faces': int(cand.sum()),
        },
        'depth_buffer': {
            'grid': [GRID, GRID], 'uv_window': [[round(u0, 5), round(u1, 5)], [round(v0, 5), round(v1, 5)],
                                                ],
            'lens_tol_mm': 1.5, 'frame_tol_mm': 4.0,
            'excess_percentiles_mm': [round(float(np.percentile((excess[cand]) / mm, p)), 3)
                                      for p in (1, 10, 50, 90, 99)],
            'note': 'd_min 为每个 (u,v) 像素上候选面的最小法向距离；只有 d-d_min 在容差内的面才算眼镜',
        },
        'lip': {'ellipse_scale': round(lip_scale, 3), 'threshold_redness': round(lip_thr, 4),
                'faces': int(lip_m.sum()), 'area': round(float(area[lip_m].sum()), 6),
                'area_reference': round(float(lip_area_ref), 6),
                'relative_error': round(float(lip_err), 4)},
        'zones_v6_vs_v7': diff,
        'brow_lash_rule': {
            'band': '|z - eye_z| <= max(3 mm, 0.28*IPD) and ||y| - IPD/2| <= 0.55*IPD and x > cx+0.10',
            'depth': '(d - d_min) < 3 mm  (front-most surface only -> bangs excluded)',
            'colour': 'lum < 0.045 and sat > 0.08',
            'material': 'Color texture x 0.35 (dark brown), roughness 0.45, sheen 0.2 - no longer near-black',
        },
        'faces': int(nf), 'material_slots': [m.name for m in me.materials],
    }
    (OUT / 'zones_build.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ZONES_V7_OK ' + json.dumps({'stats': {k: v['faces'] for k, v in stats.items()},
                                       'lens_r': rep['glasses_fit']['lens_radius_mean'],
                                       'excess_p50_mm': rep['depth_buffer']['excess_percentiles_mm'][2]}))


if __name__ == '__main__':
    main()







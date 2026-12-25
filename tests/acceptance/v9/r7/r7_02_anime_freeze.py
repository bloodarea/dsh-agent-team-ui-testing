"""Memory-isolated execution of the shared dual-baseline freeze protocol."""
import json
import os

import bpy
import numpy as np

import r7_02_lib as L
import r7_02_carve as C
import r7_02_split as S


def save(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(path), compress=True)


def prepare(A):
    out, run = A['out'], A['run']
    with open(os.path.join(out, 'r7_02_partition.json'), encoding='utf-8') as f:
        part = json.load(f)
    rules = S.rules_for(part, A)
    cut = C.measure_and_cut(A['blend'], rules, os.path.join(out, 'r7_02_labels.npz'))
    ob = cut['object']
    cow, tris, lab = cut['src_co'], cut['src_tris'], cut['src_lab']
    rig = L.build_rig(part['landmarks']['z_min'], part['landmarks']['z_max'])
    rig['blend_sha256'] = L.fsha(A['blend'])
    rig['two_baselines'] = {'original': 'untouched merged copy (the before the split reference)',
                            'carved': 'eye regions separated, prior to separating the other parts'}
    rig['carve'] = cut['carve']
    rig['eye_measure'] = C.strip_private(cut['eye_spec'])
    selected = lab != S.LABEL['SKIN']
    for patch in cut['patches'].values():
        selected[patch['face_ids']] = True
    gco, gtr, rig['glasses'] = C.build_glasses(cut['eye_spec'], rules)
    if gco is not None or gtr is not None:
        raise ValueError('unexpected anime glasses')
    masks, views = {}, {}
    for name in ('front', 'side', 'threequarter', 'back'):
        views[name] = L.aim_camera(name, rig['camera_center'])
        cm = np.array(bpy.context.scene.camera.matrix_world)
        masks[name] = L.project_mask(cow, tris, cm, rig['ortho_scale'], rig['resolution'],
                                     face_sel=selected, dilate=3)
    np.savez_compressed(os.path.join(out, 'r7_02_exclusion_masks.npz'), **masks)
    rig['exclusion_masks'] = {k: dict(L.mask_stats(v), sha256=L.sha(np.packbits(v).tolist()))
                              for k, v in masks.items()}
    rig['views_cameras'] = views
    rig['repeat_count'] = A['repeats']
    rig['render_process'] = 'separate preparation and fresh render processes'
    del cow, tris, lab, selected
    for key in ('src_mi', 'src_uvs', 'src_lab', 'src_tris'):
        cut.pop(key, None)
    # Serialize the actual frozen scene twice before rendering. Save/read does not
    # change the original mesh, UVs, materials or any frozen camera/light settings.
    paths = {tag: os.path.join(run, 'freeze_scenes', tag + '.blend') for tag in ('orig', 'cut')}
    save(paths['orig'])
    cut['objects'] = C.install_cut(ob, cut, rules, make_objects=True)
    del cut
    save(paths['cut'])
    rig['baseline_scenes'] = {tag: {'path': p, 'sha256': L.fsha(p)} for tag, p in paths.items()}
    rig['rig_sha256'] = L.sha({k: v for k, v in rig.items() if k != 'blend_sha256'})
    S.wjson(os.path.join(out, 'r7_02_freeze_prepared.json'), rig)
    L.log('FREEZE_PREPARED', rig['rig_sha256'])
    return 0


def render(A, tag):
    out, run = A['out'], A['run']
    with open(os.path.join(out, 'r7_02_freeze_prepared.json'), encoding='utf-8') as f:
        rig = json.load(f)
    scene = rig['baseline_scenes'][tag]
    if rig['blend_sha256'] != L.fsha(A['blend']) or scene['sha256'] != L.fsha(scene['path']):
        raise ValueError('changed baseline inputs')
    L.open_blend(scene['path'])
    if bpy.context.scene.render.engine != rig['engine']:
        raise ValueError('baseline engine mismatch')
    results = {}
    with np.load(os.path.join(out, 'r7_02_exclusion_masks.npz')) as masks:
        for view in rig['views_cameras']:
            cams = L.aim_camera(view, rig['camera_center'])
            paths = [L.render_to(os.path.join(run, 'freeze_' + tag, '%s_%02d.png' % (view, i)))
                     for i in range(rig['repeat_count'])]
            imgs = [L.load_png(p) for p in paths]
            keep = ~masks[view]
            pairs = [dict(L.diff_metrics(imgs[i], imgs[j], mask=keep), pair=[i, j])
                     for i in range(len(imgs)) for j in range(i + 1, len(imgs))]
            base = max(p['mae'] for p in pairs)
            results[view] = {'render_paths': paths, 'camera': cams,
                             'pairwise_nonmodified': pairs, 'baseline_max_mae': base,
                             'baseline_max_frac_gt_1q': max(p['frac_gt_1q'] for p in pairs),
                             'threshold_mae': round(base + L.QUANT_LEVEL, 8),
                             'kept_pixels': int(keep.sum())}
            L.log('FREEZE_VIEW', tag, view, base, results[view]['threshold_mae'])
    S.wjson(os.path.join(out, 'r7_02_freeze_' + tag + '.json'), results)
    if tag == 'cut':
        with open(os.path.join(out, 'r7_02_freeze_orig.json'), encoding='utf-8') as f:
            rig['repeatability_original'] = json.load(f)
        rig['repeatability_carved'] = rig['repeatability'] = results
        rig['threshold_rule'] = ('per view and per baseline: MAE threshold = max_{i<j} '
                                 'MAE(render_i, render_j) restricted to non-modified pixels + '
                                 'one 8-bit code value (1/255). B requires both the CARVED '
                                 'and ORIGINAL baselines.')
        S.wjson(os.path.join(out, 'r7_02_freeze.json'), rig)
        L.log('FREEZE_OK', rig['rig_sha256'])
    return 0

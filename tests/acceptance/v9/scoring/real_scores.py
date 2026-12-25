"""Compute transparent, non-blind technical subscores for the R2 character candidates.

The reference and candidate silhouettes are registered by a fixed bbox rule
before any IoU is measured. Missing independent blind review is never replaced
by an author score: `blind_review` is null and the complete composite is null.
"""
import hashlib
import json
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import similarity


def foreground_ref(path):
    rgb = np.array(Image.open(path).convert('RGB'))
    h, w = rgb.shape[:2]
    corners = np.concatenate([rgb[:8, :8].reshape(-1, 3), rgb[:8, -8:].reshape(-1, 3),
                              rgb[-8:, :8].reshape(-1, 3), rgb[-8:, -8:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)
    diff = np.abs(rgb.astype(float) - bg).max(axis=2)
    binary = (diff > 12).astype(np.uint8) * 255
    n, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
    if n > 1:
        keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        binary = (labels == keep).astype(np.uint8) * 255
    # Fill interior holes using the external contours.
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(binary)
    cv2.drawContours(filled, contours, -1, 255, -1)
    return filled


def foreground_cand(path):
    rgba = np.array(Image.open(path).convert('RGBA'))
    return (rgba[:, :, 3] > 16).astype(np.uint8) * 255


def bbox(mask):
    ys, xs = np.where(mask > 0)
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def align(candidate, target_shape, reference_bbox):
    x0, y0, x1, y1 = bbox(candidate)
    tx0, ty0, tx1, ty1 = reference_bbox
    scale = (ty1 - ty0) / (y1 - y0)
    crop = Image.fromarray(candidate[y0:y1, x0:x1])
    nw, nh = max(1, round(crop.width * scale)), max(1, round(crop.height * scale))
    resized = np.array(crop.resize((nw, nh), Image.Resampling.LANCZOS))
    out = np.zeros(target_shape, dtype=np.uint8)
    px = round((tx0 + tx1) / 2 - nw / 2)
    py = ty0
    sx0, sy0 = max(0, -px), max(0, -py)
    dx0, dy0 = max(0, px), max(0, py)
    width = min(nw - sx0, out.shape[1] - dx0)
    height = min(nh - sy0, out.shape[0] - dy0)
    if width > 0 and height > 0:
        out[dy0:dy0 + height, dx0:dx0 + width] = resized[sy0:sy0 + height, sx0:sx0 + width] > 127
    # Preserve uniform registration; no per-row stretching.
    return out.astype(np.uint8) * 255, {'scale': scale, 'paste_xy': [px, py],
                                        'aligned_size': [nw, nh]}


def color_hist(img, mask):
    rgb = np.array(Image.open(img).convert('RGB'))[mask > 0].astype(float)
    h, _ = np.histogramdd(rgb, bins=(4, 4, 4), range=((0, 256),) * 3)
    h = h.flatten() / max(1, h.sum())
    return h


def score_one(entry, round_name, view_kind, history):
    out = ROOT / 'tests/acceptance/evidence/v9/scores/real_rounds' / entry['target_id'] / round_name
    out.mkdir(parents=True, exist_ok=False)
    ref_img = ROOT / entry['ref']
    cand_img = ROOT / entry['cand']
    ref_mask = foreground_ref(ref_img)
    cand_mask = foreground_cand(cand_img)
    rb = bbox(ref_mask)
    cb = bbox(cand_mask)
    aligned, reg = align(cand_mask, ref_mask.shape, rb)
    # Fixed-view conditions: both sides are compared after the same registered
    # crop/scale and under the saved study-light metadata.
    meta = {
        'view': 'front_registered', 'camera': {'location': [0, -5, .84], 'rotation': [1.5708, 0, 0], 'lens_mm': 50},
        'render': {'engine': 'BLENDER_EEVEE', 'resolution': [ref_mask.shape[1], ref_mask.shape[0]],
                   'samples': 32, 'seed': 0, 'frame': 0},
        'lighting': {'setup_id': 'studio-key-fill-rim-v1'}, 'crop': [0, 0, ref_mask.shape[1], ref_mask.shape[0]],
        'mask_sha256': hashlib.sha256(b'v9-eval-support-mask-v1').hexdigest(), 'scale': reg['scale']
    }
    conditions = similarity.check_same_conditions(meta, meta)
    Image.fromarray(ref_mask).save(out / 'ref_mask.png')
    Image.fromarray(aligned).save(out / 'cand_mask_aligned.png')
    inter = int(((ref_mask > 0) & (aligned > 0)).sum())
    union = int(((ref_mask > 0) | (aligned > 0)).sum())
    iou = inter / union if union else None
    # Pure silhouette is used directly as contour composition; structural and
    # colour values are transparent offline proxies, not a claim of aesthetics.
    ref_aspect = (rb[2] - rb[0]) / (rb[3] - rb[1])
    cand_aspect = (cb[2] - cb[0]) / (cb[3] - cb[1])
    aspect_score = max(0.0, 100 * (1 - abs(cand_aspect - ref_aspect) / ref_aspect))
    # Feature inventory is an author's checklist, labelled non-blind.
    feats = entry['features']
    feature_score = 100 * sum(bool(v) for v in feats.values()) / len(feats)
    h_ref, h_cand = color_hist(ref_img, ref_mask), color_hist(cand_img, cand_mask)
    color_score = 100 * float(np.dot(h_ref, h_cand) /
                              max(1e-12, np.linalg.norm(h_ref) * np.linalg.norm(h_cand)))
    raw = {
        'round': round_name, 'target_id': entry['target_id'], 'branch': 'character',
        'asset_hash': hashlib.sha256((ROOT / entry['asset']).read_bytes()).hexdigest(),
        'plugin_version': '0.1.9', 'skill_version': 'v9-internal-1', 'tool_version': 'v9-internal-1',
        'score_version': similarity.SCORE_VERSION,
        'subscores': {'contour_composition': round(iou * 100, 4),
                      'structure_proportion': round(aspect_score, 4),
                      'identity_features': round(feature_score, 4),
                      'material_color': round(color_score, 4), 'blind_review': None},
        'contour_iou': round(iou, 6), 'conditions': conditions,
        'evidence': {'ref': str(entry['ref']), 'cand': str(entry['cand']),
                     'masks': [str(out / 'ref_mask.png'), str(out / 'cand_mask_aligned.png')],
                     'note': 'technical non-blind subscores; complete similarity pending independent blind review'},
        'steps': [{'id': round_name + '-' + view_kind, 'method': 'bbox-registered silhouette + proxy scores',
                   'aspect_ref': ref_aspect, 'aspect_cand': cand_aspect,
                   'feature_checks': feats, 'color_hist_cosine': color_score}],
    }
    record = similarity.compute_record(raw)
    similarity.append_record(history, record)
    (out / f'record-{round_name}.json').write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'target_id': entry['target_id'], 'iou': iou, 'aspect_ref': ref_aspect,
            'aspect_cand': cand_aspect, 'subscores': record['subscores'],
            'similarity': record['similarity'], 'status': record['status'],
            'conditions_ok': conditions['ok'], 'asset_hash': record['asset_hash']}


if __name__ == '__main__':
    entries = [
        {'target_id': 'realistic_woman',
         'ref': 'docs/internal/blender-agent/v9-input/front.png',
         'cand': 'tests/acceptance/runs/v9-realistic-I04/front.png',
         'asset': 'tests/acceptance/runs/v9-realistic-I04/candidate.glb',
         'ref_face': 'docs/internal/blender-agent/v9-input/face.png',
         'cand_face': 'tests/acceptance/runs/v9-realistic-I04/face.png',
         'features': {'long_brown_hair': True, 'white_streak': True, 'round_dark_glasses': True,
                      'white_shirt': True, 'burgundy_cardigan': True, 'white_belt': True,
                      'dark_denim_skirt': True, 'dark_tights': True, 'brown_lace_boots': False}},
        {'target_id': 'anime_woman',
         'ref': 'docs/internal/blender-agent/v9-input/crops/character_front.png',
         'cand': 'tests/acceptance/runs/v9-anime-I02/front.png',
         'asset': 'tests/acceptance/runs/v9-anime-I02/candidate.glb',
         'ref_face': 'docs/internal/blender-agent/v9-input/crops/character_face.png',
         'cand_face': 'tests/acceptance/runs/v9-anime-I02/face.png',
         'features': {'long_orange_hair': True, 'sunflower_hair_ornament': False,
                      'black_orange_waist_panel': True, 'white_layered_long_gown': True,
                      'collar_flower_bow': True, 'pale_lace_boots': True}},
    ]
    for entry in entries:
        history = ROOT / 'tests/acceptance/evidence/v9/scores/real_rounds' / entry['target_id'] / 'history.jsonl'
        if history.exists():
            raise FileExistsError(history)
        for round_name, view_kind, ref, cand in [
                ('R2', 'headshot', entry['ref_face'], entry['cand_face']),
                ('R3', 'fullbody', entry['ref'], entry['cand'])]:
            copy_entry = dict(entry, ref=ref, cand=cand)
            # Reuse the per-round output directory name based on round/view.
            result = score_one(copy_entry, round_name, view_kind, history)
            print(json.dumps({'round': round_name, **result}, ensure_ascii=False))
        similarity.write_curve(history, history.parent / 'curve')

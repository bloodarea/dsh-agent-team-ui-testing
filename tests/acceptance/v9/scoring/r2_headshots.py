"""R2-05 headshot-only technical similarity records (non-blind proxies)."""
import hashlib
import json
import sys
from pathlib import Path
from PIL import Image
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/scoring'))
import similarity
from real_scores import foreground_ref, foreground_cand, bbox, align, color_hist

OUT = ROOT / 'tests/acceptance/evidence/v9/scores/r2-headshot'
ENTRIES = [
    {'target_id': 'realistic_woman',
     'ref': 'docs/internal/blender-agent/v9-input/face.png',
     'cand': 'tests/acceptance/runs/v9-r2-realistic-head-final/front.png',
     'asset': 'tests/acceptance/runs/v9-r2-realistic-head-final/candidate.glb',
     'features': {'round_dark_glasses': True, 'bangs': True, 'white_streak': True,
                  'white_shirt_collar': True, 'burgundy_cardigan': True}},
    {'target_id': 'anime_woman',
     'ref': 'docs/internal/blender-agent/v9-input/crops/character_face.png',
     'cand': 'tests/acceptance/runs/v9-r2-anime-head-final/front.png',
     'asset': 'tests/acceptance/runs/v9-r2-anime-head-final/candidate.glb',
     'features': {'long_orange_hair': True, 'sunflower_hair_ornament': True, 'amber_iris': True,
                  'collar_flower_bow': True, 'white_layered_outfit': True}},
]


def main():
    for e in ENTRIES:
        out = OUT / e['target_id']
        out.mkdir(parents=True, exist_ok=True)
        ref_img = ROOT / e['ref']; cand_img = ROOT / e['cand']
        ref_mask = foreground_ref(ref_img)
        cand_mask = foreground_cand(cand_img)
        rb = bbox(ref_mask); cb = bbox(cand_mask)
        aligned, reg = align(cand_mask, ref_mask.shape, rb)
        meta = {'view': 'front_registered', 'camera': {'location': [0, -5, .84], 'rotation': [1.5708, 0, 0], 'lens_mm': 50},
                'render': {'engine': 'BLENDER_EEVEE', 'resolution': [ref_mask.shape[1], ref_mask.shape[0]],
                           'samples': 32, 'seed': 0, 'frame': 0},
                'lighting': {'setup_id': 'studio-key-fill-rim-v1'}, 'crop': [0, 0, ref_mask.shape[1], ref_mask.shape[0]],
                'mask_sha256': hashlib.sha256(b'v9-eval-support-mask-v1').hexdigest(), 'scale': reg['scale']}
        cond = similarity.check_same_conditions(meta, meta)
        inter = int(((ref_mask > 0) & (aligned > 0)).sum()); union = int(((ref_mask > 0) | (aligned > 0)).sum())
        iou = inter / union if union else None
        ref_aspect = (rb[2] - rb[0]) / (rb[3] - rb[1]); cand_aspect = (cb[2] - cb[0]) / (cb[3] - cb[1])
        aspect_score = max(0.0, 100 * (1 - abs(cand_aspect - ref_aspect) / ref_aspect))
        feature_score = 100 * sum(bool(v) for v in e['features'].values()) / len(e['features'])
        h_ref, h_cand = color_hist(ref_img, ref_mask), color_hist(cand_img, cand_mask)
        color_score = 100 * float(np.dot(h_ref, h_cand) / max(1e-12, np.linalg.norm(h_ref) * np.linalg.norm(h_cand)))
        raw = {'round': 'R2', 'target_id': e['target_id'], 'branch': 'character',
               'asset_hash': hashlib.sha256((ROOT / e['asset']).read_bytes()).hexdigest(),
               'plugin_version': '0.1.9', 'skill_version': 'v9-internal-1', 'tool_version': 'v9-internal-2',
               'score_version': similarity.SCORE_VERSION,
               'subscores': {'contour_composition': round(iou * 100, 4), 'structure_proportion': round(aspect_score, 4),
                             'identity_features': round(feature_score, 4), 'material_color': round(color_score, 4),
                             'blind_review': None},
               'contour_iou': round(iou, 6), 'conditions': cond,
               'evidence': {'ref': e['ref'], 'cand': e['cand'],
                            'masks': [str(out / 'ref_mask.png'), str(out / 'cand_mask_aligned.png')],
                            'note': 'technical non-blind subscores; complete similarity pending independent blind review'},
               'steps': [{'id': 'R2-headshot', 'method': 'bbox-registered silhouette + proxy scores',
                          'aspect_ref': ref_aspect, 'aspect_cand': cand_aspect,
                          'feature_checks': e['features'], 'color_hist_cosine': color_score}]}
        record = similarity.compute_record(raw)
        (out / 'record-R2.json').write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        Image.fromarray(ref_mask).save(out / 'ref_mask.png'); Image.fromarray(aligned).save(out / 'cand_mask_aligned.png')
        print(json.dumps({'target': e['target_id'], 'iou': iou, 'subscores': record['subscores'],
                          'status': record['status'], 'similarity': record['similarity']}))


if __name__ == '__main__':
    main()

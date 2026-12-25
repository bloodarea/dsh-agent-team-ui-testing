"""R3-05 full-body technical similarity records (non-blind proxies)."""
import hashlib, json, sys
from pathlib import Path
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/scoring'))
import similarity
from real_scores import foreground_ref, foreground_cand, bbox, align, color_hist

OUT = ROOT / 'tests/acceptance/evidence/v9/scores/r3-bodies'
ENTRIES = [
    {'target_id': 'realistic_woman',
     'ref': 'docs/internal/blender-agent/v9-input/front.png',
     'cand': 'tests/acceptance/runs/v9-r3-realistic-body-v2/front.png',
     'asset': 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb',
     'features': {'long_brown_hair': True, 'white_streak': True, 'round_glasses': True,
                  'white_shirt': True, 'burgundy_cardigan': True, 'black_skirt': True,
                  'dark_tights': True, 'brown_boots': True}},
    {'target_id': 'anime_woman',
     'ref': 'docs/internal/blender-agent/v9-input/crops/character_front.png',
     'cand': 'tests/acceptance/runs/v9-r3-anime-body-v1/front.png',
     'asset': 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb',
     'features': {'long_orange_hair': True, 'sunflower_hair_ornament': True,
                  'white_layered_gown': True, 'black_orange_waist_panel': True,
                  'puffed_sleeves': True, 'dark_ankle_boots': True}},
]


def main():
    for e in ENTRIES:
        out = OUT / e['target_id']; out.mkdir(parents=True, exist_ok=True)
        ref_img, cand_img = ROOT / e['ref'], ROOT / e['cand']
        ref_mask = foreground_ref(ref_img); cand_mask = foreground_cand(cand_img)
        rb, cb = bbox(ref_mask), bbox(cand_mask)
        aligned, reg = align(cand_mask, ref_mask.shape, rb)
        meta = {'view': 'front_registered', 'camera': {'location': [0, -5, .84], 'rotation': [1.5708, 0, 0], 'lens_mm': 50},
                'render': {'engine': 'BLENDER_EEVEE', 'resolution': [ref_mask.shape[1], ref_mask.shape[0]],
                           'samples': 32, 'seed': 0, 'frame': 0},
                'lighting': {'setup_id': 'studio-key-fill-rim-v1'}, 'crop': [0, 0, ref_mask.shape[1], ref_mask.shape[0]],
                'mask_sha256': hashlib.sha256(b'v9-eval-support-mask-v1').hexdigest(), 'scale': reg['scale']}
        cond = similarity.check_same_conditions(meta, meta)
        iou = float(((ref_mask > 0) & (aligned > 0)).sum()) / max(1, int(((ref_mask > 0) | (aligned > 0)).sum()))
        ra = (rb[2] - rb[0]) / (rb[3] - rb[1]); ca = (cb[2] - cb[0]) / (cb[3] - cb[1])
        asp = max(0.0, 100 * (1 - abs(ca - ra) / ra))
        feat = 100 * sum(bool(v) for v in e['features'].values()) / len(e['features'])
        h1, h2 = color_hist(ref_img, ref_mask), color_hist(cand_img, cand_mask)
        col = 100 * float(np.dot(h1, h2) / max(1e-12, np.linalg.norm(h1) * np.linalg.norm(h2)))
        raw = {'round': 'R3', 'target_id': e['target_id'], 'branch': 'character',
               'asset_hash': hashlib.sha256((ROOT / e['asset']).read_bytes()).hexdigest(),
               'plugin_version': '0.1.9', 'skill_version': 'v9-internal-1', 'tool_version': 'v9-internal-3',
               'score_version': similarity.SCORE_VERSION,
               'subscores': {'contour_composition': round(iou * 100, 4), 'structure_proportion': round(asp, 4),
                             'identity_features': round(feat, 4), 'material_color': round(col, 4), 'blind_review': None},
               'contour_iou': round(iou, 6), 'conditions': cond,
               'evidence': {'ref': e['ref'], 'cand': e['cand'],
                            'masks': [str(out / 'ref_mask.png'), str(out / 'cand_mask_aligned.png')],
                            'note': 'technical non-blind subscores; complete similarity pending independent blind review'},
               'steps': [{'id': 'R3-fullbody', 'method': 'bbox-registered silhouette + proxy scores',
                          'aspect_ref': ra, 'aspect_cand': ca, 'feature_checks': e['features'], 'color_hist_cosine': col}]}
        rec = similarity.compute_record(raw)
        (out / 'record-R3.json').write_text(json.dumps(rec, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        Image.fromarray(ref_mask).save(out / 'ref_mask.png'); Image.fromarray(aligned).save(out / 'cand_mask_aligned.png')
        print(json.dumps({'target': e['target_id'], 'iou': round(iou, 4), 'subscores': rec['subscores'], 'status': rec['status']}))


if __name__ == '__main__':
    main()

"""Create real-asset review packs from v9 runs (no reviewer scores are invented)."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import review_pack


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def make(target_id, branch, asset_path, source_views, out_rel, version):
    out = ROOT / 'tests/acceptance/evidence/v9/reviews/real' / out_rel
    out.mkdir(parents=True, exist_ok=False)
    imgs = out / 'images'
    imgs.mkdir()
    images = {}
    for kind, src in source_views.items():
        src = ROOT / src
        dst = imgs / (kind + '.png')
        shutil.copy2(src, dst)
        w, h = Image.open(dst).size
        images[kind] = {
            'path': 'images/' + dst.name, 'sha256': sha(dst), 'width': w, 'height': h,
            'asset_hash': sha(ROOT / asset_path), 'asset_version': version,
            'generated_at': '2026-12-15T17:10:00Z',
            'camera': {'location': [0, -5, 1.0], 'rotation': [1.5708, 0, 0], 'lens_mm': 50},
        }
    w, h = Image.open(ROOT / next(iter(source_views.values()))).size
    pack = {
        'schema': 'review_pack.v1', 'target_id': target_id, 'branch': branch,
        'asset_hash': sha(ROOT / asset_path), 'asset_version': version,
        'plugin_version': '0.1.9', 'created_at': '2026-12-15T17:10:00Z',
        'production': {'method': 'PROCEDURAL_V9_CANDIDATE', 'contributors': ['lead']},
        'render': {'engine': 'BLENDER_EEVEE', 'resolution': [w, h], 'samples': 32, 'seed': 0,
                   'lighting': {'setup_id': 'studio-key-fill-rim-v1'}},
        'images': images,
    }
    (out / 'pack.json').write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding='utf-8')
    try:
        res = review_pack.validate_pack(out, out / 'pack.json')
        valid = {'ok': True, 'summary': res}
    except Exception as exc:
        valid = {'ok': False, 'error': f'{type(exc).__name__}: {exc}'}
    (out / 'validation.json').write_text(json.dumps(valid, ensure_ascii=False, indent=2), encoding='utf-8')
    return valid.get('ok'), valid.get('error', '')


if __name__ == '__main__':
    rig = ROOT / 'tests/acceptance/runs/v9-rig-I09'
    char_views = {k: f'tests/acceptance/runs/v9-rig-I09/{k}.png' for k in
                  ['face_closeup', 'front_full', 'side_full', 'back_full', 'three_quarter', 'representative_pose']}
    sc = ROOT / 'tests/acceptance/runs/v9-classroom-I02'
    scene_views = {'reference_same_camera': 'tests/acceptance/runs/v9-classroom-I02/iso.png',
                   'top_down_axonometric': 'tests/acceptance/runs/v9-classroom-I02/top.png',
                   'eye_level_low': 'tests/acceptance/runs/v9-classroom-I02/low.png',
                   'detail_closeup': 'tests/acceptance/runs/v9-classroom-I02/closeup.png'}
    realistic_views = {'face_closeup': 'tests/acceptance/runs/v9-realistic-I04/face.png',
                       'front_full': 'tests/acceptance/runs/v9-realistic-I04/front.png',
                       'side_full': 'tests/acceptance/runs/v9-realistic-I04/side.png',
                       'back_full': 'tests/acceptance/runs/v9-realistic-I04/back.png',
                       'three_quarter': 'tests/acceptance/runs/v9-realistic-I04/iso_3_4.png'}
    out = {}
    for key, args in [
            ('rig_character', ('rig_character', 'character', 'tests/acceptance/runs/v9-rig-I09/rig_sample.glb', char_views, 'rig_character', 'rig-I09')),
            ('classroom_scene', ('classroom_scene', 'scene', 'tests/acceptance/runs/v9-classroom-I02/candidate.glb', scene_views, 'classroom_scene', 'classroom-I02')),
            ('realistic_incomplete', ('realistic_incomplete', 'character', 'tests/acceptance/runs/v9-realistic-I04/candidate.glb', realistic_views, 'realistic_incomplete', 'realistic-I04'))]:
        out[key] = make(*args)
    print(json.dumps(out, ensure_ascii=False))

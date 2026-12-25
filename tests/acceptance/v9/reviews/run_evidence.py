"""Generate synthetic-fixture evidence for tests/acceptance/v9/_internal_tools/review_pack.py.

All packs, images, reviewers and scores are synthetic fixtures. They are NOT
real assets, NOT real independent blind reviews and do NOT represent user
acceptance (user-accepted can only come from the human user). Run with:
python -B tests/acceptance/v9/reviews/run_evidence.py
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
REPO = HERE
while not (REPO / 'tools').is_dir():
    REPO = REPO.parent
TOOL = REPO / 'tests' / 'acceptance' / 'v9' / '_internal_tools' / 'review_pack.py'
OUT = REPO / 'tests' / 'acceptance' / 'evidence' / 'v9' / 'reviews'

SPEC = importlib.util.spec_from_file_location('v9_review_pack_evidence', TOOL)
rp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rp)

CREATED = '2026-12-15T00:00:00Z'
SUBMITTED = '2026-12-15T02:00:00Z'
AGGREGATED = '2026-12-15T03:00:00Z'


def sha(data):
    if isinstance(data, bytes):
        return hashlib.sha256(data).hexdigest()
    return hashlib.sha256(str(data).encode('utf-8')).hexdigest()


def make_synthetic_pack(root, branch='character', asset_version='asset-r1', asset_hash=None,
                        target_id='char_fixture', production=None, tag='fixture'):
    root = Path(root)
    (root / 'images').mkdir(parents=True, exist_ok=True)
    classes = list((rp.CHARACTER_REQUIRED if branch == 'character' else rp.SCENE_REQUIRED))
    asset_hash = asset_hash or sha(f'synthetic-asset-{branch}-{asset_version}-{tag}')
    images = {}
    for index, class_id in enumerate(classes):
        image = Image.new('RGB', (96, 64), (40 + index * 22, 90, 130 + index * 9))
        draw = ImageDraw.Draw(image)
        draw.rectangle([4, 4, 24 + index * 5, 24 + index * 2], fill=(250, 200, 40))
        draw.line([(0, 0), (95, 63)], fill=(255, 255, 255), width=2)
        path = root / 'images' / f'{class_id}.png'
        image.save(path)
        images[class_id] = {
            'path': f'images/{class_id}.png',
            'sha256': sha(path.read_bytes()),
            'width': 96, 'height': 64,
            'camera': {'location': [0.0, -4.0 - index, 1.4],
                       'rotation': [1.5708, 0.0, 0.1 * index], 'lens_mm': 50.0},
            'asset_version': asset_version,
            'asset_hash': asset_hash,
            'generated_at': CREATED,
        }
    pack = {
        'schema': 'review_pack.v1',
        'target_id': target_id,
        'branch': branch,
        'asset_hash': asset_hash,
        'asset_version': asset_version,
        'plugin_version': '0.1.9-fixture',
        'created_at': CREATED,
        'render': {'engine': 'CYCLES', 'resolution': [96, 64], 'samples': 32,
                   'seed': 7, 'lighting': {'setup': 'fixture-neutral'}},
        'images': images,
    }
    if production is not None:
        pack['production'] = production
    pack_path = root / 'pack.json'
    pack_path.write_text(json.dumps(pack, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                         encoding='utf-8')
    return root, pack_path, pack


def reviewers(ids):
    return [{'reviewer_id': rid, 'name': f'synthetic-reviewer-{rid}',
             'independent': True, 'involved_in_production': False} for rid in ids]


def submission(panel, sheet, rid, token, scores=None, severe=False, defects=None):
    if scores is None:
        scores = {dim: 4 for dim in sheet['scoring']['dimension_keys']}
    return {
        'sheet_id': sheet['sheet_id'],
        'reviewer_id': rid,
        'token': token,
        'scores': scores,
        'severe_defect': severe,
        'defects': defects or [],
        'submitted_at': SUBMITTED,
    }


def sha_file(path):
    return sha(Path(path).read_bytes())


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    pack_root, pack_path, pack = make_synthetic_pack(
        OUT / 'synthetic_pack', 'character',
        production={'method': 'SYNTHETIC_FIXTURE_METHOD (hidden from blind sheet)',
                    'contributors': ['synthetic-producer']})
    validation = rp.validate_pack(pack_root, pack_path)['summary']
    (OUT / 'pack_validation.json').write_text(
        json.dumps(validation, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
        encoding='utf-8')

    # --- main pass flow -------------------------------------------------
    panel_dir = OUT / 'panel'
    reviewer_list = reviewers(['fixture-R1', 'fixture-R2', 'fixture-R3'])
    panel_summary = rp.create_panel(pack_root, pack_path, reviewer_list, panel_dir, seed=3,
                                    created_at=CREATED)
    tokens = json.loads((panel_dir / 'private_tokens.json').read_text(encoding='utf-8'))
    panel = json.loads((panel_dir / 'panel.json').read_text(encoding='utf-8'))
    sheet = json.loads((panel_dir / 'sheet.json').read_text(encoding='utf-8'))
    dims = sheet['scoring']['dimension_keys']
    score_maps = {
        'fixture-R1': dict(zip(dims, (4, 4, 4, 5))),
        'fixture-R2': dict(zip(dims, (4, 4, 4, 4))),
        'fixture-R3': dict(zip(dims, (5, 4, 4, 4))),
    }
    for rid, scores in score_maps.items():
        rp.submit_review(panel_dir, submission(panel, sheet, rid, tokens[rid], scores=scores))
    report = rp.aggregate_reviews(panel_dir, out_path=OUT / 'report_pass.json',
                                  aggregated_at=AGGREGATED)
    asset_hash = pack['asset_hash']
    pack_sha = sha_file(pack_path)
    validity_ok = rp.review_validity(report, asset_hash, pack_sha)
    (OUT / 'validity_same_asset.json').write_text(
        json.dumps(validity_ok, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
        encoding='utf-8')

    failures = []
    # wrong token
    try:
        rp.submit_review(panel_dir, submission(panel, sheet, 'fixture-R1', '0' * 32))
        failures.append({'case': 'wrong reviewer token rejected', 'ok': False})
    except rp.ReviewError as exc:
        failures.append({'case': 'wrong reviewer token rejected', 'ok': True, 'error': str(exc)})
    # duplicate reviewer
    try:
        rp.submit_review(panel_dir, submission(panel, sheet, 'fixture-R1', tokens['fixture-R1']))
        failures.append({'case': 'duplicate reviewer submission rejected', 'ok': False})
    except rp.ReviewError as exc:
        failures.append({'case': 'duplicate reviewer submission rejected', 'ok': True,
                         'error': str(exc)})
    # forged reviewer id
    try:
        rp.submit_review(panel_dir, submission(panel, sheet, 'forged-R9', '0' * 32))
        failures.append({'case': 'forged reviewer id rejected', 'ok': False})
    except rp.ReviewError as exc:
        failures.append({'case': 'forged reviewer id rejected', 'ok': True, 'error': str(exc)})

    # --- revision invalidation -----------------------------------------
    root2, pack_path2, pack2 = make_synthetic_pack(
        OUT / 'synthetic_pack_revision', 'character', asset_version='asset-r2',
        target_id='char_fixture', tag='rev2')
    validity_revised = rp.review_validity(report, pack2['asset_hash'], sha_file(pack_path2))
    (OUT / 'validity_after_asset_revision.json').write_text(
        json.dumps(validity_revised, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
        encoding='utf-8')
    failures.append({
        'case': 'asset revision automatically invalidates old review',
        'ok': (validity_revised['valid'] is False and
               any('asset_revised' in r for r in validity_revised['reasons'])),
    })
    with tempfile.TemporaryDirectory() as td:
        new_panel_dir = Path(td) / 'panel'
        rp.create_panel(root2, pack_path2, reviewers(['fixture-R1', 'fixture-R2', 'fixture-R3']),
                        new_panel_dir, seed=4, created_at=CREATED)
        new_panel = json.loads((new_panel_dir / 'panel.json').read_text(encoding='utf-8'))
        new_sheet = json.loads((new_panel_dir / 'sheet.json').read_text(encoding='utf-8'))
        new_tokens = json.loads((new_panel_dir / 'private_tokens.json').read_text(encoding='utf-8'))
        try:
            rp.submit_review(new_panel_dir,
                             submission(new_panel, new_sheet, 'fixture-R1', tokens['fixture-R1']))
            failures.append({'case': 'old panel token rejected by new panel', 'ok': False})
        except rp.ReviewError as exc:
            failures.append({'case': 'old panel token rejected by new panel', 'ok': True,
                             'error': str(exc)})

    # --- severe defect veto and insufficient reviewer demos ------------
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        veto_panel = tmp / 'veto_panel'
        rp.create_panel(pack_root, pack_path, reviewers(['fixture-R1', 'fixture-R2', 'fixture-R3']),
                        veto_panel, seed=5, created_at=CREATED)
        vpanel = json.loads((veto_panel / 'panel.json').read_text(encoding='utf-8'))
        vsheet = json.loads((veto_panel / 'sheet.json').read_text(encoding='utf-8'))
        vtokens = json.loads((veto_panel / 'private_tokens.json').read_text(encoding='utf-8'))
        scores5 = {dim: 5 for dim in dims}
        rp.submit_review(veto_panel, submission(vpanel, vsheet, 'fixture-R1', vtokens['fixture-R1'],
                                                scores=dict(scores5)))
        rp.submit_review(veto_panel, submission(vpanel, vsheet, 'fixture-R3', vtokens['fixture-R3'],
                                                scores=dict(scores5)))
        defect = {'category': 'face_unrecognizable', 'slot': 'S01',
                  'note': 'synthetic fixture: eye region collapsed',
                  'xyxy': [2, 3, 40, 30]}
        rp.submit_review(veto_panel, submission(vpanel, vsheet, 'fixture-R2', vtokens['fixture-R2'],
                                                scores=dict(scores5), severe=True,
                                                defects=[defect]))
        veto_report = rp.aggregate_reviews(veto_panel, out_path=OUT / 'report_veto.json',
                                           aggregated_at=AGGREGATED)
        failures.append({'case': 'severe defect veto with recorded location',
                         'ok': (veto_report['passed'] is False and
                                veto_report['severe_defect_veto'] is True and
                                len(veto_report['defects']) == 1)})

        small_panel = tmp / 'small_panel'
        rp.create_panel(pack_root, pack_path, reviewers(['fixture-R1', 'fixture-R2', 'fixture-R3']),
                        small_panel, seed=6, created_at=CREATED)
        sp = json.loads((small_panel / 'panel.json').read_text(encoding='utf-8'))
        ss = json.loads((small_panel / 'sheet.json').read_text(encoding='utf-8'))
        st = json.loads((small_panel / 'private_tokens.json').read_text(encoding='utf-8'))
        for rid in ('fixture-R1', 'fixture-R2'):
            rp.submit_review(small_panel,
                             submission(sp, ss, rid, st[rid],
                                        scores={dim: 4 for dim in dims}))
        small_report = rp.aggregate_reviews(small_panel, out_path=OUT / 'report_insufficient.json',
                                            aggregated_at=AGGREGATED)
        failures.append({'case': 'fewer than three reviewers is insufficient_reviewers',
                         'ok': (small_report['passed'] is False and
                                small_report['status'] == 'insufficient_reviewers' and
                                small_report['reviewer_count'] == 2)})

    # --- rollback-to-best-checkpoint record ----------------------------
    curve = {
        'schema': 'similarity_curve.v1',
        'history_sha256': 'c' * 64,
        'points': [
            {'target_id': 'char_fixture', 'branch': 'character', 'round': 'R2',
             'asset_hash': sha('fixture-asset-a'), 'similarity': 60.0,
             'score_version': 'v9.0', 'best_checkpoint': False},
            {'target_id': 'char_fixture', 'branch': 'character', 'round': 'R5',
             'asset_hash': sha('fixture-asset-b'), 'similarity': 90.0,
             'score_version': 'v9.0', 'best_checkpoint': True},
            {'target_id': 'char_fixture', 'branch': 'character', 'round': 'R6',
             'asset_hash': sha('fixture-asset-c'), 'similarity': 84.0,
             'score_version': 'v9.0', 'best_checkpoint': False},
        ],
        'note': 'SYNTHETIC fixture curve for rollback tool verification; not a real score',
    }
    curve_path = OUT / 'synthetic_curve_for_rollback.json'
    curve_path.write_text(json.dumps(curve, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                          encoding='utf-8')
    rollback = rp.rollback_to_best(
        curve_path, 'char_fixture', sha('fixture-asset-c'),
        'synthetic fixture: regression after recheck', OUT / 'rollback_log.jsonl',
        at='2026-12-15T04:00:00Z')
    (OUT / 'rollback_record.json').write_text(
        json.dumps(rollback['record'], ensure_ascii=False, indent=2, sort_keys=True) + '\n',
        encoding='utf-8')
    rollback_verify = rp.verify_rollback_log(OUT / 'rollback_log.jsonl')
    (OUT / 'rollback_verify.json').write_text(
        json.dumps(rollback_verify, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
        encoding='utf-8')
    try:
        rp.rollback_to_best(curve_path, 'char_fixture', sha('fixture-asset-b'),
                            'synthetic no-op', OUT / 'rollback_noop_should_not_exist.jsonl')
        failures.append({'case': 'rollback no-op when already best rejected', 'ok': False})
    except rp.ReviewError as exc:
        failures.append({'case': 'rollback no-op when already best rejected', 'ok': True,
                         'error': str(exc)})

    # remove coordinator-only plaintext tokens from the evidence copy
    private_tokens = panel_dir / 'private_tokens.json'
    if private_tokens.exists():
        private_tokens.unlink()

    # --- unittest run for this tool ---
    run = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover',
                          '-s', str(HERE), '-p', 'test_*.py'],
                         cwd=str(REPO), capture_output=True, text=True, encoding='utf-8')
    (OUT / 'unittest.log').write_text(
        '\n'.join('-' * 70 if '{{' in line else line
                  for line in (run.stdout + run.stderr).splitlines()) + '\n',
        encoding='utf-8')
    (OUT / 'failure_cases.json').write_text(
        json.dumps({'all_detected': all(item['ok'] for item in failures),
                    'cases': failures}, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
        encoding='utf-8')
    manifest = {
        'synthetic_fixture': True,
        'note': ('Synthetic tool-verification data only. NOT real assets, NOT real blind '
                 'reviews and NOT user acceptance; private coordinator tokens are omitted.'),
        'commands': {
            'tests': 'python -B -m unittest discover -s tests/acceptance/v9/reviews -p "test_*.py"',
            'evidence': 'python -B tests/acceptance/v9/reviews/run_evidence.py',
        },
        'panel_summary': panel_summary,
        'pass_report_status': report['status'],
        'veto_report_status': veto_report['status'],
        'insufficient_report_status': small_report['status'],
        'valid_after_revision': validity_revised['valid'],
        'unittest_exit_code': run.returncode,
        'files': {},
    }
    for path in sorted(OUT.rglob('*')):
        if path.is_file() and path.name not in ('evidence_manifest.json',):
            manifest['files'][path.relative_to(OUT).as_posix()] = sha_file(path)
    (OUT / 'evidence_manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
        encoding='utf-8')
    (OUT / 'README.md').write_text(
        '# V9 review_pack evidence (synthetic fixture)\n\n'
        'All files here are **synthetic fixtures** generated by '
        '`python -B tests/acceptance/v9/reviews/run_evidence.py` to verify '
        '`tests/acceptance/v9/_internal_tools/review_pack.py`. They are **not real assets or real blind '
        'reviews**, contain **no user acceptance decision**, and the coordinator-only '
        '`private_tokens.json` was deleted from the evidence copy.\n\n'
        '- `synthetic_pack/`: six required character review images + `pack.json` metadata.\n'
        '- `panel/`: public blind `sheet.json`, private-key `panel.json` (token hashes only, '
        'class slot mapping), randomized anonymous `sheet/` images, sanitized `submissions/`.\n'
        '- `report_pass.json`: three synthetic reviewers, all medians >= 4, passed.\n'
        '- `report_veto.json`: one severe defect with recorded slot/xyxy location -> veto.\n'
        '- `report_insufficient.json`: two reviewers -> insufficient_reviewers.\n'
        '- `validity_same_asset.json` / `validity_after_asset_revision.json`: hash binding '
        'and automatic invalidation after revision.\n'
        '- `rollback_record.json`, `rollback_log.jsonl`, `rollback_verify.json`: rollback '
        'to best checkpoint record and append-only hash chain verification.\n'
        '- `failure_cases.json`, `unittest.log`, `evidence_manifest.json`.\n',
        encoding='utf-8')
    ok = run.returncode == 0 and all(item['ok'] for item in failures)
    print(json.dumps({'ok': ok, 'out': str(OUT), 'files': len(manifest['files'])},
                     ensure_ascii=False, sort_keys=True))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())

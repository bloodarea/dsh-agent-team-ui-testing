"""Generate synthetic-fixture evidence for tests/acceptance/v9/_internal_tools/similarity.py.

Everything produced here is synthetic test data for tool verification. It is
NOT a real asset score, NOT a real blind review and NOT a user acceptance
decision. Run with:  python -B tests/acceptance/v9/scores/run_evidence.py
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
TOOL = REPO / 'tests' / 'acceptance' / 'v9' / '_internal_tools' / 'similarity.py'
OUT = REPO / 'tests' / 'acceptance' / 'evidence' / 'v9' / 'scores'
FIXTURE_DIR = OUT / 'synthetic_fixture'

SPEC = importlib.util.spec_from_file_location('v9_similarity_evidence', TOOL)
sim = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sim)


def h(text):
    return hashlib.sha256(str(text).encode('utf-8')).hexdigest()


def condition_meta():
    return {
        'view': 'front_full',
        'camera': {'location': [0.0, -5.0, 1.5], 'rotation': [1.5708, 0.0, 0.0], 'lens_mm': 50.0},
        'render': {'engine': 'CYCLES', 'resolution': [640, 480], 'samples': 64,
                   'seed': 7, 'frame': 1},
        'lighting': {'setup_id': 'v9-neutral-01'},
        'crop': [0, 0, 640, 480],
        'mask_sha256': 'a' * 64,
        'scale': 100.0,
    }


def char_raw(round_name, target, value, **extra):
    base = {
        'round': round_name,
        'target_id': target,
        'branch': 'character',
        'asset_hash': h(f'fixture-{target}-{round_name}'),
        'plugin_version': '0.1.9-fixture',
        'skill_version': 'v9-skill-fixture',
        'tool_version': 'v9-tool-fixture',
        'score_version': 'v9.0',
        'subscores': {
            'contour_composition': value, 'structure_proportion': value,
            'identity_features': value, 'material_color': value, 'blind_review': value,
        },
        'conditions': copy.deepcopy(COND_REPORT),
        'evidence': ['synthetic-fixture only: tests/acceptance/v9/_internal_tools/similarity.py evidence run'],
        'event': None,
        'upgrades': [],
    }
    base.update(extra)
    return base


def scene_raw(round_name, target, values):
    scenes = []
    for index, value in enumerate(values):
        scenes.append({
            'scene_id': f'scene_{index + 1:02d}',
            'subscores': {
                'contour_composition': value, 'structure_proportion': value,
                'key_component_recognition': value, 'material_color': value,
                'blind_review': value,
            },
        })
    return {
        'round': round_name,
        'target_id': target,
        'branch': 'scene',
        'asset_hash': h(f'fixture-{target}-{round_name}'),
        'plugin_version': '0.1.9-fixture',
        'skill_version': 'v9-skill-fixture',
        'tool_version': 'v9-tool-fixture',
        'score_version': 'v9.0',
        'scenes': scenes,
        'conditions': copy.deepcopy(COND_REPORT),
        'evidence': ['synthetic-fixture only: tests/acceptance/v9/_internal_tools/similarity.py evidence run'],
        'event': None,
        'upgrades': [],
    }


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    global COND_REPORT
    COND = condition_meta()
    COND_REPORT = sim.check_same_conditions(COND, COND)
    if OUT.exists():
        shutil.rmtree(OUT)
    FIXTURE_DIR.mkdir(parents=True)
    history = FIXTURE_DIR / 'synthetic_score_history.jsonl'
    failures = []

    # --- synthetic history: three targets, R0/R1 intentionally absent ---
    weights_v91 = copy.deepcopy(sim.WEIGHTS['character'])
    sim.append_record(history, char_raw('R2', 'char_realistic_female', 70))
    sim.append_record(history, char_raw('R3', 'char_realistic_female', 76,
                                        steps=[{'iteration': 'I01', 'note': 'synthetic fixture step'}]))
    sim.append_record(history, char_raw('R4', 'char_realistic_female', 72))
    sim.append_record(history, char_raw('R5', 'char_realistic_female', 84,
                                        event='tool_upgrade: fixture_tool',
                                        upgrades=[{'kind': 'tool', 'name': 'fixture_tool'}]))
    sim.append_record(history, char_raw('R6', 'char_realistic_female', 86,
                                        score_version='v9.1', weights=weights_v91))
    sim.append_record(history, char_raw('R7', 'char_realistic_female', 88,
                                        score_version='v9.1', weights=weights_v91))
    for rnd, value in (('R2', 60), ('R3', 68), ('R4', 70), ('R5', 80)):
        sim.append_record(history, char_raw(rnd, 'char_anime', value))
    scene_values = {
        'R2': [60, 62, 58, 64, 59, 61],
        'R3': [70, 72, 68, 74, 69, 71],
        'R4': [66, 68, 64, 70, 65, 67],
        'R5': [80, 82, 78, 84, 79, 81],
    }
    for rnd, values in scene_values.items():
        sim.append_record(history, scene_raw(rnd, 'scene_campus', values))

    curve_summary = sim.write_curve(
        history, FIXTURE_DIR,
        caption='SYNTHETIC FIXTURE ONLY — not a real asset score or user acceptance')
    # rename files only inside fixture dir? keep canonical names under synthetic_fixture/

    # --- conditions check (pass + intentional mismatch failure) ---
    ref_meta = condition_meta()
    bad_meta = condition_meta()
    bad_meta['camera']['lens_mm'] = 35.0
    (FIXTURE_DIR / 'conditions_ref.json').write_text(
        json.dumps(ref_meta, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    (FIXTURE_DIR / 'conditions_candidate_mismatch.json').write_text(
        json.dumps(bad_meta, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    pass_report = sim.check_same_conditions(ref_meta, ref_meta)
    fail_report = sim.check_same_conditions(ref_meta, bad_meta)
    (FIXTURE_DIR / 'conditions_same_report.json').write_text(
        json.dumps(pass_report, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    (FIXTURE_DIR / 'conditions_mismatch_report.json').write_text(
        json.dumps(fail_report, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    failures.append({
        'case': 'fixed-camera mismatch blocks scoring',
        'expected': 'report.ok == false with camera.lens_mm mismatch path',
        'ok': (fail_report['ok'] is False and
               any(m['path'] == 'camera.lens_mm' for m in fail_report['mismatches'])),
    })
    try:
        raw = char_raw('R2', 'char_realistic_female', 80)
        raw['conditions'] = fail_report
        sim.compute_record(raw)
        failures.append({'case': 'score with failed conditions rejected', 'ok': False})
    except sim.ScoreError as exc:
        failures.append({'case': 'score with failed conditions rejected', 'ok': True,
                         'error': str(exc)})

    # --- pure contour IoU ---
    with tempfile.TemporaryDirectory() as td:
        a = Path(td) / 'a.png'
        b = Path(td) / 'b.png'
        ia = Image.new('L', (20, 20), 0)
        ImageDraw.Draw(ia).rectangle([2, 2, 12, 12], fill=255)
        ia.save(a)
        ib = Image.new('L', (20, 20), 0)
        ImageDraw.Draw(ib).rectangle([7, 7, 17, 17], fill=255)
        ib.save(b)
        iou_report = sim.iou_masks(a, b)
        (FIXTURE_DIR / 'iou_report.json').write_text(
            json.dumps(iou_report, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
            encoding='utf-8')

    # --- intentional failures ---
    try:
        dup = sim.append_record(history, char_raw('R2', 'char_realistic_female', 70))
        failures.append({'case': 'duplicate round append rejected', 'ok': False})
    except sim.ScoreError as exc:
        failures.append({'case': 'duplicate round append rejected', 'ok': True, 'error': str(exc)})
    with tempfile.TemporaryDirectory() as td:
        copy_hist = Path(td) / 'history.jsonl'
        copy_hist.write_bytes(history.read_bytes())
        text = copy_hist.read_text(encoding='utf-8').splitlines()
        obj = json.loads(text[0])
        obj['record']['similarity'] = 100.0
        text[0] = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        copy_hist.write_text('\n'.join(text) + '\n', encoding='utf-8')
        try:
            sim.verify_history(copy_hist)
            failures.append({'case': 'tampered history rejected', 'ok': False})
        except sim.ScoreError as exc:
            failures.append({'case': 'tampered history rejected', 'ok': True, 'error': str(exc)})
    try:
        raw = char_raw('R0', 'char_realistic_female', 70)
        sim.compute_record(raw)
        failures.append({'case': 'R0 score rejected (must stay blank)', 'ok': False})
    except sim.ScoreError as exc:
        failures.append({'case': 'R0 score rejected (must stay blank)', 'ok': True,
                         'error': str(exc)})
    with tempfile.TemporaryDirectory() as td:
        bad = Path(td) / 'bad.png'
        Image.new('L', (8, 8), 128).save(bad)
        good = Path(td) / 'good.png'
        Image.new('L', (8, 8), 255).save(good)
        try:
            sim.iou_masks(good, bad)
            failures.append({'case': 'non-binary mask rejected', 'ok': False})
        except sim.ScoreError as exc:
            failures.append({'case': 'non-binary mask rejected', 'ok': True, 'error': str(exc)})

    # --- pending blind review normal case + supersede fill (on a copy ledger) ---
    with tempfile.TemporaryDirectory() as td:
        pending_hist = Path(td) / 'pending_history.jsonl'
        pending_raw = char_raw('R2', 'char_pending_fixture', 80)
        pending_raw['subscores']['blind_review'] = None
        first = sim.append_record(pending_hist, pending_raw)
        filled_raw = copy.deepcopy(pending_raw)
        filled_raw['subscores']['blind_review'] = 80
        filled_raw['supersedes'] = first['entry_hash']
        second = sim.append_record(pending_hist, filled_raw)
        curve = sim.build_curve(pending_hist)
        pending_evidence = {
            'case': 'missing blind review keeps complete similarity null then supersedes fills it',
            'before': {'similarity': first['record']['similarity'],
                       'status': first['record']['status']},
            'after': {'similarity': second['record']['similarity'],
                      'status': second['record']['status']},
            'history_entries': sim.verify_history(pending_hist)['entries'],
            'curve_point_similarity': curve['points'][0]['similarity'],
        }
        (FIXTURE_DIR / 'pending_blind_review_supersede.json').write_text(
            json.dumps(pending_evidence, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
            encoding='utf-8')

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
        'note': ('Synthetic tool-verification data only. NOT a real asset score, '
                 'NOT a real blind review and NOT user acceptance.'),
        'commands': {
            'tests': 'python -B -m unittest discover -s tests/acceptance/v9/scores -p "test_*.py"',
            'evidence': 'python -B tests/acceptance/v9/scores/run_evidence.py',
            'curve_cli': ('python -B tests/acceptance/v9/_internal_tools/similarity.py curve --history '
                          'tests/acceptance/evidence/v9/scores/synthetic_fixture/'
                          'synthetic_score_history.jsonl --out-dir '
                          'tests/acceptance/evidence/v9/scores/synthetic_fixture --caption '
                          '"SYNTHETIC FIXTURE ONLY — not a real asset score or user acceptance"'),
        },
        'unittest_exit_code': run.returncode,
        'curve_summary': curve_summary,
        'files': {},
    }
    for path in sorted(FIXTURE_DIR.rglob('*')):
        if path.is_file():
            manifest['files'][path.relative_to(OUT).as_posix()] = sha_file(path)
    (OUT / 'evidence_manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
        encoding='utf-8')
    (OUT / 'README.md').write_text(
        '# V9 similarity scoring evidence (synthetic fixture)\n\n'
        'All files here are **synthetic fixtures** generated by '
        '`python -B tests/acceptance/v9/scores/run_evidence.py` to verify '
        '`tests/acceptance/v9/_internal_tools/similarity.py`. They are **not real asset scores** and '
        'contain **no user acceptance decision**.\n\n'
        '- `synthetic_fixture/similarity_curve.png|json|csv`: R0-R11 curve triple generated '
        'from `synthetic_score_history.jsonl`; R0/R1 are blank `—`; R8 is also empty.\n'
        '- `synthetic_fixture/conditions_*.json`: fixed-camera same-condition pass and '
        'intentional mismatch check.\n'
        '- `synthetic_fixture/iou_report.json`: pure contour IoU fixture.\n'
        '- `synthetic_fixture/pending_blind_review_supersede.json`: missing blind review -> '
        'complete similarity null; append-only supersede fills it.\n'
        '- `failure_cases.json`: intentional-failure gate results.\n'
        '- `unittest.log`, `evidence_manifest.json`: test command output and file hashes.\n',
        encoding='utf-8')
    print(json.dumps({'ok': run.returncode == 0 and all(i['ok'] for i in failures),
                      'out': str(OUT), 'files': len(manifest['files'])},
                     ensure_ascii=False, sort_keys=True))
    return 0 if run.returncode == 0 and all(i['ok'] for i in failures) else 1


if __name__ == '__main__':
    sys.exit(main())

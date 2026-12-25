"""Run V9 gate acceptance tests and write evidence under
tests/acceptance/evidence/v9/gates/ (run.json, summary.md, samples/, cli_smoke.json).

Usage: python -B tests/acceptance/v9/gates/run_gates.py
Exit code 0 when every test passes and every CLI smoke expectation holds.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

GATES_DIR = Path(__file__).resolve().parent
REPO_ROOT = GATES_DIR.parents[3]
EVIDENCE_DIR = REPO_ROOT / 'tests' / 'acceptance' / 'evidence' / 'v9' / 'gates'
SAMPLES_DIR = EVIDENCE_DIR / 'samples'
if str(GATES_DIR) not in sys.path:
    sys.path.insert(0, str(GATES_DIR))

import gates_fixtures as fx  # noqa: E402

quality_gate = fx.quality_gate
package_checks = fx.package_checks


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now_iso():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def write_json(path, obj):
    fx.write_json(path, obj)


class RecordingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = []
        self._start = {}

    def startTest(self, test):
        self._start[test.id()] = time.perf_counter()
        super().startTest(test)

    def addSuccess(self, test):
        super().addSuccess(test)
        self._record(test, 'passed')

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._record(test, 'failed', self._exc_info_to_string(err, test))

    def addError(self, test, err):
        super().addError(test, err)
        self._record(test, 'error', self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._record(test, 'skipped', reason)

    def _record(self, test, outcome, message=''):
        start = self._start.pop(test.id(), time.perf_counter())
        self.records.append({
            'id': test.id(),
            'name': test.shortDescription() or test.id().split('.')[-1],
            'outcome': outcome,
            'duration_ms': round((time.perf_counter() - start) * 1000.0, 3),
            'message': (message or '')[:4000],
        })


def run_unit_tests():
    loader = unittest.TestLoader()
    suite = loader.discover(str(GATES_DIR), pattern='test_*.py', top_level_dir=str(GATES_DIR))
    stream = sys.stdout
    runner = unittest.TextTestRunner(stream=stream, verbosity=2,
                                     resultclass=RecordingResult)
    result = runner.run(suite)
    return result


def make_samples(scene, work):
    samples = []
    out_dir = SAMPLES_DIR
    if out_dir.exists():
        for old in out_dir.glob('*.json'):
            old.unlink()
    out_dir.mkdir(parents=True, exist_ok=True)

    def save(name, obj):
        path = out_dir / name
        write_json(path, obj)
        samples.append({'name': name, 'path': path.relative_to(REPO_ROOT).as_posix(),
                        'sha256': sha_file(path), 'bytes': path.stat().st_size})
        return obj

    def gate(requested, stage, tech=None, reviews=None, users=None, expected=None,
             history=None, asset_overrides=None):
        asset = copy.deepcopy(scene['asset'])
        asset['stage'] = stage
        if asset_overrides:
            asset.update(copy.deepcopy(asset_overrides))
        return quality_gate.asset_stage_gate(
            asset, requested, tech, reviews, users, artifact_root=scene['root'],
            expected=expected, version_history=history, evaluated_at=fx.EVAL_AT)

    tech = copy.deepcopy(scene['tech_readings'])
    expected = fx.expected_for(scene)
    save('gate_draft_to_candidate.json', gate('candidate', 'draft'))
    save('gate_to_tech_pass.json', gate('tech-pass', 'candidate', tech=tech))
    save('gate_to_visual_pass.json', gate('visual-pass', 'tech-pass', tech=tech,
                                          reviews=[scene['report']], expected=expected))
    save('gate_to_user_accepted.json', gate('user-accepted', 'visual-pass', tech=tech,
                                            reviews=[scene['report']],
                                            users=[scene['user_record']],
                                            expected=expected))

    partial = copy.deepcopy(tech)
    partial['readings'][1]['status'] = 'PARTIAL'
    save('gate_partial_blocked.json', gate('tech-pass', 'candidate', tech=partial))

    missing = copy.deepcopy(tech)
    missing['readings'][1]['artifacts'][0]['path'] = 'artifacts/not_present.json'
    save('gate_artifact_missing_blocked.json', gate('tech-pass', 'candidate', tech=missing))

    self_grant = copy.deepcopy(scene['user_record'])
    self_grant['source'] = 'agent_inferred'
    save('gate_self_grant_blocked.json', gate('user-accepted', 'visual-pass', tech=tech,
                                              reviews=[scene['report']],
                                              users=[self_grant], expected=expected))

    new_hash = hashlib.sha256(b'asset:v3').hexdigest()
    revised_tech = copy.deepcopy(tech)
    for row in revised_tech['readings']:
        row['asset_hash'] = new_hash
        row['asset_version'] = 'r2-i03'
    save('gate_asset_revision_invalidated.json', gate(
        'visual-pass', 'tech-pass', tech=revised_tech, reviews=[scene['report']],
        users=[scene['user_record']],
        asset_overrides={'asset_version': 'r2-i03', 'asset_hash': new_hash}))

    history = [
        {'asset_version': 'r2-i00', 'asset_hash': hashlib.sha256(b'asset:v0').hexdigest(),
         'stage': 'user-accepted', 'similarity': 80.0,
         'recorded_at': '2026-12-10T00:00:00Z'},
        {'asset_version': 'r2-i01', 'asset_hash': hashlib.sha256(b'asset:v1').hexdigest(),
         'stage': 'visual-pass', 'similarity': 86.0,
         'recorded_at': '2026-12-11T00:00:00Z'},
        {'asset_version': 'r2-i02', 'asset_hash': hashlib.sha256(b'asset:v2').hexdigest(),
         'stage': 'visual-pass', 'similarity': 91.0, 'best_checkpoint': True,
         'recorded_at': '2026-12-12T00:00:00Z'},
    ]
    save('gate_rollback_best.json', gate('tech-pass', 'candidate', tech=partial,
                                         history=history))

    manifest_ok = package_checks.check_asset_manifest(scene['manifest'], root=scene['root'])
    save('package_manifest_ok.json', manifest_ok)
    manifest_bad = copy.deepcopy(scene['manifest'])
    del manifest_bad['seed']
    save('package_manifest_bad_seed.json', package_checks.check_asset_manifest(
        manifest_bad, root=scene['root']))
    manifest_bad2 = copy.deepcopy(scene['manifest'])
    manifest_bad2['steps'][2]['asset_hash'] = '0' * 64
    save('package_manifest_bad_step_hash.json', package_checks.check_asset_manifest(
        manifest_bad2, root=scene['root']))

    review_ok = package_checks.check_review_pack(
        scene['root'], 'review_pack.json', expected=expected,
        camera_registry=scene['registry'], manifest=scene['manifest'],
        review_report=scene['report'], panel_dir=str(scene['panel_dir']))
    save('package_review_pack_ok.json', review_ok)

    drift_root = work / 'drift_root'
    shutil.copytree(scene['root'], drift_root)
    drift_pack = json.loads((drift_root / 'review_pack.json').read_text(encoding='utf-8'))
    drift_pack['images']['face_closeup']['camera']['location'][0] += 0.25
    write_json(drift_root / 'review_pack.json', drift_pack)
    save('package_review_pack_bad_camera_drift.json', package_checks.check_review_pack(
        drift_root, 'review_pack.json', camera_registry=scene['registry'],
        manifest=scene['manifest']))

    bundle_ok = package_checks.check_bundle(
        scene['root'], manifest_path='asset_manifest.json', pack_path='review_pack.json',
        report_path='review_report.json', panel_dir=str(scene['panel_dir']),
        camera_registry_path='camera_registry.json', expected=expected)
    save('package_bundle_ok.json', bundle_ok)
    bundle_bad = package_checks.check_bundle(
        scene['root'], manifest=copy.deepcopy({**scene['manifest'], 'asset_hash': '0' * 64}),
        pack_path='review_pack.json', report_path='review_report.json',
        panel_dir=str(scene['panel_dir']), camera_registry=scene['registry'],
        expected=expected)
    save('package_bundle_bad_manifest_hash.json', bundle_bad)
    return samples


def run_cli_smoke(scene, work):
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    cli_dir = work / 'cli'
    cli_dir.mkdir(parents=True, exist_ok=True)
    expected = fx.expected_for(scene)
    expected_path = cli_dir / 'expected.json'
    write_json(expected_path, expected)

    def base_asset(stage):
        asset = copy.deepcopy(scene['asset'])
        asset['stage'] = stage
        return asset

    normal_input = {
        'schema': 'gate_input.v1',
        'asset': base_asset('candidate'),
        'stage': 'tech-pass',
        'tech': copy.deepcopy(scene['tech_readings']),
    }
    normal_input_path = cli_dir / 'gate_input_normal.json'
    write_json(normal_input_path, normal_input)
    partial_tech = copy.deepcopy(scene['tech_readings'])
    partial_tech['readings'][1]['status'] = 'PARTIAL'
    partial_input = {
        'schema': 'gate_input.v1',
        'asset': base_asset('candidate'),
        'stage': 'tech-pass',
        'tech': partial_tech,
    }
    partial_input_path = cli_dir / 'gate_input_partial.json'
    write_json(partial_input_path, partial_input)

    smoke = []

    def run_case(name, argv, expect_rc, check_fn):
        proc = subprocess.run(argv, capture_output=True, text=True, encoding='utf-8',
                              errors='replace', env=env, cwd=str(REPO_ROOT))
        parsed = None
        try:
            parsed = json.loads(proc.stdout)
        except Exception:
            parsed = None
        check = bool(check_fn(proc.returncode, parsed)) if parsed is not None else False
        smoke.append({
            'name': name,
            'argv': argv,
            'display': ' '.join(
                '"' + str(a).replace(str(REPO_ROOT) + os.sep, '').replace('\\', '/') + '"'
                for a in argv),
            'returncode': proc.returncode,
            'expected_returncode': expect_rc,
            'expectation_met': proc.returncode == expect_rc and check,
            'result_ok': parsed.get('ok') if isinstance(parsed, dict) and 'ok' in parsed else None,
            'decision': parsed.get('decision') if isinstance(parsed, dict) else None,
            'status': parsed.get('status') if isinstance(parsed, dict) else None,
            'stderr': (proc.stderr or '')[:1200],
        })
        return proc

    qg = str(fx.V9_TOOLS / 'quality_gate.py')
    pc = str(fx.V9_TOOLS / 'package_checks.py')
    run_case('quality_gate_normal_to_tech_pass', [
        sys.executable, '-B', qg, 'evaluate', '--input', str(normal_input_path),
        '--artifact-root', str(scene['root']), '--out', str(cli_dir / 'out_normal.json')],
        0, lambda rc, out: out['allowed'] is True and out['decision'] == 'advance'
        and out['status']['tech'] == 'pass')
    run_case('quality_gate_partial_blocked', [
        sys.executable, '-B', qg, 'evaluate', '--input', str(partial_input_path),
        '--artifact-root', str(scene['root']), '--out', str(cli_dir / 'out_partial.json')],
        2, lambda rc, out: out['allowed'] is False and out['decision'] == 'blocked'
        and out['status']['tech'] == 'partial')
    run_case('package_checks_manifest_ok', [
        sys.executable, '-B', pc, 'manifest', '--manifest', str(scene['manifest_path']),
        '--root', str(scene['root']), '--out', str(cli_dir / 'manifest_out.json')],
        0, lambda rc, out: out['ok'] is True)
    run_case('package_checks_review_pack_ok', [
        sys.executable, '-B', pc, 'review-pack', '--root', str(scene['root']),
        '--pack', 'review_pack.json', '--expected', str(expected_path),
        '--camera-registry', str(scene['registry_path']),
        '--manifest', str(scene['manifest_path']),
        '--report', str(scene['report_path']),
        '--panel', str(scene['panel_dir']),
        '--out', str(cli_dir / 'review_pack_out.json')],
        0, lambda rc, out: out['ok'] is True)
    drift_root = work / 'drift_cli_root'
    shutil.copytree(scene['root'], drift_root)
    drift_pack = json.loads((drift_root / 'review_pack.json').read_text(encoding='utf-8'))
    drift_pack['images']['side_full']['camera']['lens_mm'] += 5.0
    write_json(drift_root / 'review_pack.json', drift_pack)
    run_case('package_checks_review_pack_camera_drift_fail', [
        sys.executable, '-B', pc, 'review-pack', '--root', str(drift_root),
        '--pack', 'review_pack.json', '--camera-registry', str(scene['registry_path']),
        '--manifest', str(scene['manifest_path'])],
        2, lambda rc, out: out['ok'] is False and any('camera drift' in e for e in out['errors']))
    run_case('package_checks_bundle_ok', [
        sys.executable, '-B', pc, 'bundle', '--root', str(scene['root']),
        '--manifest', 'asset_manifest.json', '--pack', 'review_pack.json',
        '--report', 'review_report.json', '--panel', str(scene['panel_dir']),
        '--camera-registry', 'camera_registry.json', '--expected', str(expected_path),
        '--out', str(cli_dir / 'bundle_out.json')],
        0, lambda rc, out: out['ok'] is True)
    return smoke


def main():
    started_at = now_iso()
    wall_start = time.perf_counter()
    command = 'python -B tests/acceptance/v9/gates/run_gates.py'
    result = run_unit_tests()
    unit_duration = round(time.perf_counter() - wall_start, 3)

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / 'scene'
        scene = fx.build_scene(work)
        samples = make_samples(scene, work)
        cli_smoke = run_cli_smoke(scene, work)

    cli_ok = all(case['expectation_met'] for case in cli_smoke)
    cases = sorted(result.records, key=lambda row: row['id'])
    passed = sum(1 for c in cases if c['outcome'] == 'passed')
    failed = sum(1 for c in cases if c['outcome'] != 'passed')
    total_passed = not result.failures and not result.errors and not result.skipped

    script_hashes = {
        'tests/acceptance/v9/_internal_tools/quality_gate.py': sha_file(REPO_ROOT / 'tests/acceptance/v9/_internal_tools/quality_gate.py'),
        'tests/acceptance/v9/_internal_tools/package_checks.py': sha_file(REPO_ROOT / 'tests/acceptance/v9/_internal_tools/package_checks.py'),
        'tests/acceptance/v9/gates/gates_fixtures.py': sha_file(GATES_DIR / 'gates_fixtures.py'),
        'tests/acceptance/v9/gates/test_quality_gate.py': sha_file(GATES_DIR / 'test_quality_gate.py'),
        'tests/acceptance/v9/gates/test_package_checks.py': sha_file(GATES_DIR / 'test_package_checks.py'),
        'tests/acceptance/v9/gates/run_gates.py': sha_file(GATES_DIR / 'run_gates.py'),
    }
    run = {
        'schema': 'v9_gates_acceptance_run.v1',
        'command': command,
        'started_at': started_at,
        'finished_at': now_iso(),
        'duration_ms': round((time.perf_counter() - wall_start) * 1000.0, 3),
        'python': sys.version,
        'platform': platform.platform(),
        'unit_tests_duration_s': unit_duration,
        'summary': {
            'total': len(cases),
            'passed': passed,
            'failed_or_error': failed,
            'unit_tests_ok': total_passed and failed == 0,
            'cli_smoke_total': len(cli_smoke),
            'cli_smoke_ok': cli_ok,
            'overall_ok': total_passed and failed == 0 and cli_ok,
        },
        'cases': cases,
        'cli_smoke': cli_smoke,
        'samples': samples,
        'file_sha256': script_hashes,
        'notes': [
            'Offline only: no Blender, GPU, network or UI automation.',
            'Every python invocation uses -B / PYTHONDONTWRITEBYTECODE=1.',
            'user-accepted comes only from an explicit user_record.v1 verbatim record; '
            'the tool has no self-grant function.',
        ],
    }
    write_json(EVIDENCE_DIR / 'run.json', run)
    write_json(EVIDENCE_DIR / 'cli_smoke.json', cli_smoke)

    lines = [
        '# V9 gates acceptance evidence',
        '',
        f'- command: `{command}`',
        f'- started: {started_at}',
        f'- python: `{sys.version.splitlines()[0]}`',
        f'- unit tests: {passed}/{len(cases)} passed',
        f'- CLI smoke: {sum(1 for c in cli_smoke if c["expectation_met"])}/{len(cli_smoke)} met',
        f'- overall ok: {run["summary"]["overall_ok"]}',
        '',
        '## Unit tests',
        '',
        '| test | outcome | ms |',
        '|---|---|---:|',
    ]
    for case in cases:
        lines.append(f'| {case["id"]} | {case["outcome"]} | {case["duration_ms"]} |')
    lines += ['', '## CLI smoke', '', '| case | rc | expected | met | decision |',
              '|---|---:|---:|---|---|']
    for case in cli_smoke:
        lines.append(f'| {case["name"]} | {case["returncode"]} | '
                     f'{case["expected_returncode"]} | {case["expectation_met"]} | '
                     f'{case["decision"] or ""} |')
    lines += ['', '## Sample outputs', '']
    for sample in samples:
        lines.append(f'- `{sample["path"]}` sha256 `{sample["sha256"]}`')
    lines += ['', '## File hashes', '']
    for path, digest in script_hashes.items():
        lines.append(f'- `{path}` `{digest}`')
    lines.append('')
    (EVIDENCE_DIR / 'summary.md').write_text('\n'.join(lines), encoding='utf-8')

    print(f'unit tests: {passed}/{len(cases)} passed; cli smoke ok: {cli_ok}; '
          f'overall ok: {run["summary"]["overall_ok"]}')
    return 0 if run['summary']['overall_ok'] else 1


if __name__ == '__main__':
    sys.exit(main())

"""Freeze the A/B/C arm conditions and record observed outputs without inventing scores."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


if __name__ == '__main__':
    out = ROOT / 'tests/acceptance/evidence/v9/arms'
    out.mkdir(parents=True, exist_ok=True)
    frozen = {
        'schema': 'v9_arm_preregistration.v1',
        'frozenAt': '2026-12-15T17:20:00Z',
        'reference': {'front': 'docs/internal/blender-agent/v9-input/front.png',
                      'sha256': sha(ROOT / 'docs/internal/blender-agent/v9-input/front.png')},
        'pose': 'standing front, arms adducted', 'camera': {'location': [0, -5, 0.84], 'rotation': [1.5708, 0, 0],
                                                           'lens_mm': 50, 'projection': 'ORTHO'},
        'resolution': [720, 1080], 'engine': 'BLENDER_EEVEE', 'samples': 32, 'seed': 0,
        'lighting': 'studio-key-fill-rim-v1',
        'blindMetrics': ['identity_features', 'form_proportion', 'surface_material',
                         'overall_completeness', 'severe_defect'],
        'arms': {
            'A': {'route': 'procedural humanoid_blockout', 'candidate': 'tests/acceptance/runs/v9-arms-A'},
            'B': {'route': 'planned: AI white-model -> decimate -> project (V8 way)',
                  'status': 'not_executed_in_this_iteration',
                  'proxy_only': 'tests/acceptance/runs/v9-arms-B2 (single reference plane; NOT an AI white model)'},
            'C': {'route': 'procedural sculpt + layered parts (hybrid proxy)',
                  'candidate': 'tests/acceptance/runs/v9-realistic-I04'},
        },
        'failureSamplesRequiredPerArm': True,
        'deviations': [
            'B arm must be a real AI white-model route; only a plane billboard proxy was run.',
            'No independent blind review was available at the time of freezing; no blind scores are fabricated.',
            'C uses the realistic I04 candidate; no same-asset full-body rendered score is complete.',
        ],
    }
    (out / 'preregistration.json').write_text(json.dumps(frozen, ensure_ascii=False, indent=2), encoding='utf-8')
    arms = {}
    for key, path in [('A', 'tests/acceptance/runs/v9-arms-A'), ('B_proxy', 'tests/acceptance/runs/v9-arms-B2'),
                      ('C', 'tests/acceptance/runs/v9-realistic-I04')]:
        p = ROOT / path
        arms[key] = {n: sha(p / n) for n in ('front.png', 'side.png', 'iso_3_4.png', 'build.json') if (p / n).exists()}
    result = {
        'schema': 'v9_arm_result.v1', 'preregistration_sha256': sha(out / 'preregistration.json'),
        'hashes': arms, 'observations': {
            'A': 'blockout only; T-pose cropped horizontally; no facial identity features.',
            'B_proxy': 'front image plane matches reference, side view empty -> thin-card failure sample.',
            'C': 'readable face after hair/eye fix, but visual reviewer still finds serious identity/garment defects; not visual-pass.'},
        'technicalPass': {'A': False, 'B_proxy': False, 'C': 'partial'},
        'blindReview': 'not_run',
    }
    (out / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'preregistration': sha(out / 'preregistration.json'), 'result': sha(out / 'result.json')}))

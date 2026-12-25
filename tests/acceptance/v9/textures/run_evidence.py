"""Generate evidence/v9/textures reports for all four channels (python -B).

Real targets:
  * output/.../bake-texture-近乎全黑.png  -> source image channel must FAIL near_black
  * output/.../v8t1_whalemaid.glb         -> GLB decoded image channel
  * v8t1_p0.glb if present (otherwise recorded explicitly as absent)
  * background Blender material node fixture (good + near-black)
  * synthetic in-memory bake .npy buffers (good + near-black)
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
TOOL_DIR = ROOT / 'tests' / 'acceptance' / 'v9' / '_internal_tools'
sys.path.insert(0, str(TOOL_DIR))
import texture_content_report as tcr  # noqa: E402

OUT = ROOT / 'tests' / 'acceptance' / 'evidence' / 'v9' / 'textures'
OUTPUT_DIR = ROOT / 'output' / 'blender-review' / '08-V8-A-Q版角色影像' / 'output'
REAL_BLACK = OUTPUT_DIR / 'bake-texture-近乎全黑.png'
REAL_GLB = OUTPUT_DIR / 'v8t1_whalemaid.glb'
LEGACY_GLB = OUTPUT_DIR / 'v8t1_p0.glb'
REF_FRONT = ROOT / 'docs/internal/blender-agent/v9-input/front.png'
FIXTURE = Path(__file__).resolve().parent / 'blender_material_fixture.py'
TEST = Path(__file__).resolve().parent / 'test_texture_content_report.py'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                    encoding='utf-8')
    return path


def find_blender():
    candidates = [os.environ.get('V9_BLENDER'), r'D:\Blender 5.3\blender.exe',
                  shutil.which('blender')]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def gradient_rgba(width=64, height=64, alpha=True):
    yy, xx = np.mgrid[0:height, 0:width]
    arr = np.zeros((height, width, 4), np.uint8)
    arr[..., 0] = (xx * 4) % 256
    arr[..., 1] = (yy * 4) % 256
    arr[..., 2] = ((xx + yy) * 3) % 256
    arr[..., 3] = 255 if alpha else 0
    return arr


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    checks = []
    commands = []

    # 1. Test suite first (python -B).
    proc = subprocess.run([sys.executable, '-B', str(TEST)], capture_output=True, text=True)
    (OUT / 'test-log.txt').write_text(proc.stdout + '\n' + proc.stderr, encoding='utf-8')
    checks.append({'id': 'tool-tests', 'ok': proc.returncode == 0,
                   'exitCode': proc.returncode})
    commands.append({'cwd': str(ROOT), 'argv': [sys.executable, '-B', str(TEST)],
                     'exitCode': proc.returncode})

    # 2. Source image channel: real near-black bake + positive reference/synthetic.
    src_dir = OUT / 'source-image'
    src_dir.mkdir()
    if REAL_BLACK.is_file():
        report = tcr.analyze_image_file(REAL_BLACK)
        write(src_dir / 'near-black-bake.report.json', report)
        checks.append({'id': 'real-near-black-bake', 'ok':
                       report['verdict'] == 'fail' and report['classification'] == 'near_black',
                       'verdict': report['verdict'], 'classification': report['classification'],
                       'input': str(REAL_BLACK), 'sha256': sha(REAL_BLACK)})
        commands.append({'argv': [sys.executable, '-B', str(TOOL_DIR / 'texture_content_report.py'),
                                  'image', str(REAL_BLACK)], 'exitExpected': 1})
    else:
        checks.append({'id': 'real-near-black-bake', 'ok': False,
                       'reason': 'missing real input'})
    if REF_FRONT.is_file():
        report = tcr.analyze_image_file(REF_FRONT)
        write(src_dir / 'reference-front.report.json', report)
        checks.append({'id': 'reference-front-source', 'ok': report['verdict'] == 'pass',
                       'verdict': report['verdict'], 'classification': report['classification'],
                       'input': str(REF_FRONT), 'sha256': sha(REF_FRONT)})
    synth = src_dir / 'synthetic-gradient.png'
    Image.fromarray(gradient_rgba()).save(synth)
    report = tcr.analyze_image_file(synth)
    write(src_dir / 'synthetic-gradient.report.json', report)
    checks.append({'id': 'synthetic-source-pass', 'ok': report['verdict'] == 'pass',
                   'verdict': report['verdict'], 'classification': report['classification']})

    # 3. Memory bake channel (.npy float32 good, uint8 near-black).
    mem_dir = OUT / 'memory-bake'
    mem_dir.mkdir()
    good = gradient_rgba()[..., :3].astype(np.float32) / 255.0
    good_path = mem_dir / 'bake-good-float32.npy'
    np.save(good_path, good)
    report = tcr.analyze_memory(good_path)
    write(mem_dir / 'memory-good.report.json', report)
    checks.append({'id': 'memory-good-pass', 'ok': report['verdict'] == 'pass',
                   'verdict': report['verdict'], 'classification': report['classification'],
                   'buffer': report['buffer']})
    dark = np.zeros((64, 64, 4), np.uint8)
    dark[..., 3] = 255
    dark_path = mem_dir / 'bake-near-black-uint8.npy'
    np.save(dark_path, dark)
    report = tcr.analyze_memory(dark_path)
    write(mem_dir / 'memory-near-black.report.json', report)
    checks.append({'id': 'memory-near-black-fail',
                   'ok': report['verdict'] == 'fail' and report['classification'] == 'near_black',
                   'verdict': report['verdict'], 'classification': report['classification']})

    # 4. Material node reference channel via background Blender fixture.
    mat_dir = OUT / 'material-nodes'
    mat_dir.mkdir()
    blender = find_blender()
    if blender:
        commands.append({'argv': [blender, '-b', '--factory-startup', '--python-exit-code', '1',
                                  '--python', str(FIXTURE), '--', '--mode', 'good',
                                  '--out', str(mat_dir / 'bpy-good')]})
        for mode, expected in [('good', 'pass'), ('black', 'fail')]:
            dest = mat_dir / f'bpy-{mode}'
            proc = subprocess.run(
                [blender, '-b', '--factory-startup', '--python-exit-code', '1',
                 '--python', str(FIXTURE), '--', '--mode', mode, '--out', str(dest)],
                capture_output=True, text=True)
            (mat_dir / f'bpy-{mode}.log').write_text(proc.stdout + '\n' + proc.stderr,
                                                     encoding='utf-8')
            if proc.returncode != 0:
                checks.append({'id': f'material-bpy-{mode}', 'ok': False,
                               'exitCode': proc.returncode})
                continue
            report = tcr.analyze_material_nodes(dest / 'material_nodes.json')
            write(mat_dir / f'material-{mode}.report.json', report)
            ok = report['verdict'] == expected
            if mode == 'black':
                ok = ok and report['classification'] == 'near_black'
            checks.append({'id': f'material-{mode}',
                           'ok': ok, 'verdict': report['verdict'],
                           'classification': report['classification'],
                           'summary': report['summary']})
    else:
        write(mat_dir / 'blender-unavailable.json',
              {'status': 'unavailable', 'reason': 'Blender executable not found'})
        checks.append({'id': 'material-bpy', 'ok': False, 'reason': 'Blender unavailable'})

    # 5. GLB decode channel: real v8t1 GLB, plus v8t1_p0.glb if present.
    glb_dir = OUT / 'glb-decode'
    glb_dir.mkdir()
    for label, path in [('v8t1_p0', LEGACY_GLB), ('v8t1_whalemaid', REAL_GLB)]:
        if path.is_file():
            report = tcr.analyze_glb(path)
            write(glb_dir / f'{label}.report.json', report)
            checks.append({'id': f'glb-{label}', 'ok': report['verdict'] == 'pass',
                           'verdict': report['verdict'],
                           'classification': report['classification'],
                           'summary': report['summary'], 'input': str(path),
                           'sha256': sha(path), 'warnings': report.get('warnings')})
            commands.append({'argv': [sys.executable, '-B',
                                      str(TOOL_DIR / 'texture_content_report.py'),
                                      'glb', str(path)]})
        else:
            write(glb_dir / f'{label}.status.json', {
                'path': str(path), 'exists': False,
                'status': 'not_present',
                'action': 'recorded absent; no decode result claimed'})
            if label == 'v8t1_whalemaid':
                checks.append({'id': f'glb-{label}', 'ok': False,
                               'reason': 'missing real GLB'})

    ok = all(c['ok'] for c in checks)
    summary = {
        'schema': 'v9_texture_evidence.v1',
        'generatedBy': str(Path(__file__).resolve()),
        'tool': str(TOOL_DIR / 'texture_content_report.py'),
        'toolSha256': tcr.tool_sha256(),
        'ok': ok, 'checks': checks, 'commands': commands,
    }
    write(OUT / 'summary.json', summary)
    files = []
    for p in sorted(OUT.rglob('*')):
        if p.is_file() and p.name != 'manifest.json':
            files.append({'path': p.relative_to(OUT).as_posix(), 'sha256': sha(p),
                          'byteLength': p.stat().st_size})
    write(OUT / 'manifest.json', {'schema': 'v9_evidence_manifest.v1', 'files': files})
    print(json.dumps({'ok': ok, 'out': str(OUT), 'checks': len(checks),
                      'failed': [c for c in checks if not c['ok']]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())

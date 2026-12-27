"""Generate evidence/v9/retopo for the retopo_adapter (python -B)."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[4]
TOOL_DIR = ROOT / 'tests' / 'acceptance' / 'v9' / '_internal_tools'
sys.path.insert(0, str(TOOL_DIR))
import retopo_adapter as ra  # noqa: E402

OUT = ROOT / 'tests' / 'acceptance' / 'evidence' / 'v9' / 'retopo'
SKILL = ROOT / 'references' / 'quad-retopology'
TEST = Path(__file__).resolve().parent / 'test_retopo_adapter.py'
FIXTURE = Path(__file__).resolve().parent / 'blender_fixture.py'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                    encoding='utf-8')
    return path


def find_blender():
    for candidate in [os.environ.get('V9_BLENDER'), r'D:\Blender 5.3\blender.exe',
                      shutil.which('blender')]:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    checks = []
    commands = []

    # 1. Tool tests first (python -B).
    proc = subprocess.run([sys.executable, '-B', str(TEST)], capture_output=True, text=True)
    (OUT / 'test-log.txt').write_text(proc.stdout + '\n' + proc.stderr, encoding='utf-8')
    checks.append({'id': 'tool-tests', 'ok': proc.returncode == 0,
                   'exitCode': proc.returncode})
    commands.append({'argv': [sys.executable, '-B', str(TEST)], 'exitCode': proc.returncode})

    # 2. quad-retopology pure-Python selftest.
    selftest = ra.run_quad_selftest(SKILL)
    write(OUT / 'quad_selftest.json', selftest)
    (OUT / 'quad_selftest.log').write_text('\n'.join(selftest['stdoutTail']) + '\n',
                                           encoding='utf-8')
    checks.append({'id': 'quad-selftest', 'ok': selftest['ok'],
                   'exitCode': selftest['exitCode'], 'python': selftest['python'],
                   'numpy': selftest['numpy']})
    commands.append({'argv': selftest['command'], 'exitCode': selftest['exitCode']})

    blender = find_blender()
    if blender:
        # 3. Reference Blender smoke test, background and --no-render (no GPU).
        smoke_out = OUT / 'blender-smoke-output'
        smoke = ra.run_blender_smoke(blender, SKILL, smoke_out, render=False, timeout=300)
        write(OUT / 'blender_smoke.json', smoke)
        (OUT / 'blender_smoke.log').write_text(
            '\n'.join(smoke['stdoutTail'] + ['--- stderr ---'] + smoke['stderrTail']) + '\n',
            encoding='utf-8')
        checks.append({'id': 'quad-blender-smoke', 'ok': smoke['ok'],
                       'exitCode': smoke['exitCode'],
                       'blenderVersion': smoke['blenderVersion'], 'render': False})
        commands.append({'argv': smoke['command'], 'exitCode': smoke['exitCode']})

        # 4. Background Blender local sample fixture (work copy/QA/wireframe/deform/rollback).
        sample_out = OUT / 'sample'
        cmd = [blender, '-b', '--factory-startup', '--python-exit-code', '1',
               '--python', str(FIXTURE), '--', '--out', str(sample_out)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        (OUT / 'sample.log').write_text(proc.stdout + '\n' + proc.stderr, encoding='utf-8')
        fixture_report_path = sample_out / 'fixture_report.json'
        fixture_ok = proc.returncode == 0 and fixture_report_path.is_file()
        if fixture_report_path.is_file():
            report = json.loads(fixture_report_path.read_text(encoding='utf-8'))
            fixture_ok = fixture_ok and bool(report.get('ok'))
            checks.append({'id': 'local-sample-fixture', 'ok': fixture_ok,
                           'exitCode': proc.returncode,
                           'checks': report.get('checks'),
                           'blender': report.get('blender')})
        else:
            checks.append({'id': 'local-sample-fixture', 'ok': False,
                           'exitCode': proc.returncode,
                           'stderrTail': proc.stderr.splitlines()[-10:]})
        commands.append({'argv': cmd, 'exitCode': proc.returncode})
    else:
        write(OUT / 'blender-unavailable.json',
              {'status': 'unavailable', 'reason': 'Blender executable not found'})
        checks.append({'id': 'blender-fixture', 'ok': False, 'reason': 'Blender unavailable'})

    ok = all(c['ok'] for c in checks)
    summary = {
        'schema': 'v9_retopo_evidence.v1',
        'generatedBy': str(Path(__file__).resolve()),
        'tool': str(TOOL_DIR / 'retopo_adapter.py'),
        'toolSha256': ra.tool_sha256(),
        'skill': str(SKILL),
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

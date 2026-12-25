"""Generate evidence/v9/resources preflight normal/refused reports (python -B)."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[4]
TOOL = ROOT / 'tests' / 'acceptance' / 'v9' / '_internal_tools' / 'preflight.py'
TEST = Path(__file__).resolve().parent / 'test_preflight.py'
OUT = ROOT / 'tests' / 'acceptance' / 'evidence' / 'v9' / 'resources'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                    encoding='utf-8')
    return path


def main():
    # Separate measure runs may already have written evidence under OUT.
    OUT.mkdir(parents=True, exist_ok=True)
    checks, commands = [], []

    # 1. Tests first.
    proc = subprocess.run([sys.executable, '-B', str(TEST)], capture_output=True, text=True)
    (OUT / 'test-log.txt').write_text(proc.stdout + '\n' + proc.stderr, encoding='utf-8')
    checks.append({'id': 'tool-tests', 'ok': proc.returncode == 0,
                   'exitCode': proc.returncode})
    commands.append({'argv': [sys.executable, '-B', str(TEST)], 'exitCode': proc.returncode})

    # 2. Normal budget: allow, write report + license markdown, include process sample.
    budget = OUT / 'budget_normal.json'
    write(budget, {'minFreeRamMb': 512, 'minFreeDiskMb': 512, 'minFreeVramMb': 0})
    normal_out = OUT / 'normal'
    cmd = [sys.executable, '-B', str(TOOL), 'check', '--probe-path', str(ROOT),
           '--budget', str(budget), '--sample-ms', '250', '--out', str(normal_out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    (OUT / 'normal.log').write_text(proc.stdout + proc.stderr, encoding='utf-8')
    report = json.loads((normal_out / 'preflight_report.json').read_text(encoding='utf-8'))
    checks.append({'id': 'normal-allow', 'ok': proc.returncode == 0 and report['verdict'] == 'allow',
                   'verdict': report['verdict'],
                   'memoryAvailableMb': report['resources']['memory'].get('availableMb'),
                   'diskFreeMb': report['resources']['disk'].get('freeMb'),
                   'vramStatus': report['resources']['vram'].get('status'),
                   'processPeakWorkingSetMb':
                       report['resources']['process'].get('peakWorkingSetMb'),
                   'processSampleSamples':
                       (report.get('processSample') or {}).get('samples')})
    commands.append({'argv': cmd, 'exitCode': proc.returncode})

    # 3. Low budget: must refuse and stop (non-zero exit), never proceed.
    low_budget = OUT / 'budget_low.json'
    write(low_budget, {'minFreeRamMb': 10 ** 12})
    low_out = OUT / 'low-budget-refused'
    cmd = [sys.executable, '-B', str(TOOL), 'check', '--probe-path', str(ROOT),
           '--budget', str(low_budget), '--out', str(low_out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    (OUT / 'low-budget.log').write_text(proc.stdout + proc.stderr, encoding='utf-8')
    report = json.loads((low_out / 'preflight_report.json').read_text(encoding='utf-8'))
    refused = (proc.returncode == 1 and report['verdict'] == 'refuse'
               and report['ok'] is False and len(report['budgetEvaluation']['refusals']) >= 1)
    checks.append({'id': 'low-budget-refused', 'ok': refused,
                   'exitCode': proc.returncode, 'verdict': report['verdict'],
                   'refusals': report['budgetEvaluation']['refusals']})
    commands.append({'argv': cmd, 'exitCode': proc.returncode})

    # 4. License table markdown (default candidate inventory).
    lic_md = OUT / 'licenses.md'
    proc = subprocess.run([sys.executable, '-B', str(TOOL), 'licenses', '--out', str(lic_md)],
                          capture_output=True, text=True)
    checks.append({'id': 'license-table', 'ok': proc.returncode == 0 and lic_md.is_file()
                   and 'quad-retopology' in lic_md.read_text(encoding='utf-8'),
                   'exitCode': proc.returncode})
    commands.append({'argv': [sys.executable, '-B', str(TOOL), 'licenses',
                              '--out', str(lic_md)], 'exitCode': proc.returncode})

    ok = all(c['ok'] for c in checks)
    arm_measurements = {}
    for key, dirname in [('A', 'bust-A-render'), ('B-generation', 'bust-B-2048'),
                         ('B-render', 'bust-B-render-retry'), ('C', 'bust-C-render')]:
        report = OUT / dirname / 'measurement.json'
        if report.is_file():
            data = json.loads(report.read_text(encoding='utf-8'))
            arm_measurements[key] = {
                name: data.get(name) for name in (
                    'verdict', 'launched', 'elapsedMs', 'exitCode', 'sampleCount',
                    'processPeakWorkingSetMb', 'directProcessPeakWorkingSetMb',
                    'minAvailableRamMb', 'minFreeDiskMb', 'minFreeVramMb',
                    'peakUsedVramMb', 'refusals')}
    generated = ROOT / 'tests/acceptance/runs/v9-arm-B-ai/generation.json'
    if generated.is_file():
        arm_measurements['B-torch'] = json.loads(generated.read_text(encoding='utf-8'))
    summary = {
        'schema': 'v9_resources_evidence.v1',
        'generatedBy': str(Path(__file__).resolve()),
        'tool': str(TOOL), 'toolSha256': sha(TOOL),
        'ok': ok, 'checks': checks, 'commands': commands,
        'armMeasurements': arm_measurements,
        'licenseRows': json.loads((OUT / 'normal' / 'preflight_report.json').read_text(encoding='utf-8'))['licenses']['rows'],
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

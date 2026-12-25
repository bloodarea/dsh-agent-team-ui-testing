"""R1-06 reproducible offline evidence runner.

This runner composes the existing V9 reference_pack.py and preflight.py CLIs. It
never edits the source manifest or the reference input. Every output directory is
created once and the resulting receipts include command lines, return codes,
stdout/stderr, source hashes and selected character/scene readings.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

REPO = Path(__file__).resolve().parents[4]
REPRO = REPO / 'tests' / 'acceptance' / 'evidence' / 'v9' / 'workflows' / 'repro'
REF_ROOT = REPO / "docs" / "internal" / "blender-agent" / "v9-input"
SPEC_PATH = REPO / "tests" / "acceptance" / "v9" / "inputs" / "reference_input.v1.json"
REFERENCE_TOOL = REPO / "tests" / "acceptance" / "v9" / "_internal_tools" / "reference_pack.py"
PREFLIGHT_TOOL = REPO / "tests" / "acceptance" / "v9" / "_internal_tools" / "preflight.py"
REGRESSION_TESTS = [
    REPO / "tests" / "acceptance" / "v9" / "inputs" / "test_reference_pack.py",
    REPO / "tests" / "acceptance" / "v9" / "resources" / "test_preflight.py",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command: list[str], temp: Path) -> dict:
    env = dict(os.environ, TMPDIR=str(temp), TEMP=str(temp), TMP=str(temp),
               PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1')
    proc = subprocess.run(command, cwd=REPO, env=env, capture_output=True, encoding='utf-8')
    return {
        "command": [str(x) for x in command],
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def json_write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def file_receipt(path: Path) -> dict:
    return {"path": path.relative_to(REPO).as_posix(), "sha256": sha256(path), "bytes": path.stat().st_size}


def selected_view(pack: dict, key: str, pack_out: Path) -> dict:
    view = pack["views"][key]
    artifacts = {name: file_receipt(pack_out / view[name]['path']) for name in ('mask', 'roi', 'preview')}
    if any(row['sha256'] != view[name]['sha256'] for name, row in artifacts.items()):
        raise ValueError(f'artifact hash mismatch: {key}')
    return {
        "viewId": key,
        "source": view["path"],
        "sourceSha256": view["sha256"],
        "viewpoint": view["viewpoint"],
        "roiVersion": view["roiVersion"],
        "calibration": view["calibration"],
        "roiBBoxXYXY": view["roiBBoxXYXY"],
        "includedPx": view["includedPx"],
        "excludedPx": view["excludedPx"],
        "probes": view['probeResults'],
        "artifacts": artifacts,
    }


def compare_probes(target: dict) -> list[dict]:
    # Independently read the exported mask and RGBA, using the same source
    # coordinates, background and threshold on both sides of each comparison.
    with Image.open(REF_ROOT / target['source']) as source:
        rgb = source.convert('RGB')
    with Image.open(REPO / target['artifacts']['mask']['path']) as mask, \
            Image.open(REPO / target['artifacts']['roi']['path']) as roi:
        retained = ImageChops.lighter(mask, roi.getchannel('A'))
    results = []
    for probe in target['probes']:
        region = Image.new('L', rgb.size)
        if 'xyxy' in probe:
            region.paste(255, tuple(probe['xyxy']))
        else:
            ImageDraw.Draw(region).polygon([tuple(p) for p in probe['polygon']], fill=255)
        size = region.histogram()[255]
        diff = ImageChops.difference(rgb, Image.new('RGB', rgb.size, tuple(probe['background'])))
        r, g, b = diff.split()
        peak = ImageChops.lighter(r, ImageChops.lighter(g, b))
        overlap = ImageChops.multiply(region, retained)
        before, after = [sum(peak.histogram(mask=m)[probe['threshold'] + 1:]) for m in (region, overlap)]
        if (size != probe['beforePx'] or before <= 0 or before / size != probe['beforeNonBackgroundFraction']
                or overlap.getbbox() or probe['afterPx'] or after or probe['afterNonBackgroundPx']):
            raise ValueError(f"probe readback failed: {target['viewId']} {probe['roiClass']}")
        results.append({'roiClass': probe['roiClass'], 'probePx': size,
                        'beforeNonBackgroundPx': before, 'afterNonBackgroundPx': after,
                        'beforeNonBackgroundFraction': before / size, 'afterNonBackgroundFraction': after / size})
    if not results:
        raise ValueError(f"missing probes: {target['viewId']}")
    return results


def make_failure_spec(key: str, work: Path) -> Path:
    bad = json.loads(SPEC_PATH.read_bytes())
    cfg = bad["views"][key]
    cfg['exclude'][0]['xyxy'][0] += 1  # leave the leftmost probe column unmasked
    # Fail on the selected view before publishing any unrelated images.
    bad['views'] = {key: cfg, **bad['views']}
    path = work / f"failure-{key}.json"
    path.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding='utf-8')
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', default='r1-c-v3')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,31}', args.run_id):
        parser.error('use a new run id of up to 32 lowercase letters, digits, underscores or hyphens')
    out_root = REPRO / args.run_id
    if out_root.exists():
        raise SystemExit(f"refusing to overwrite evidence directory: {out_root}")
    out_root.mkdir(parents=True)
    inputs = {name: file_receipt(path) for name, path in {
        'runner': Path(__file__).resolve(), 'manifest': REF_ROOT / 'manifest.json',
        'referenceInput': SPEC_PATH, 'referencePackTool': REFERENCE_TOOL,
        'preflightTool': PREFLIGHT_TOOL, 'plugin': REPO / 'package.json',
        **{test.name: test for test in REGRESSION_TESTS},
    }.items()}
    with tempfile.TemporaryDirectory(dir=out_root) as temp:
        return execute(out_root, inputs, Path(temp))


def execute(out_root: Path, inputs: dict, temp: Path) -> int:
    pack_out = out_root / "reference-pack"
    command_receipts = {}

    def call(name, tool, *args, expected=0, error=None):
        receipt = run([sys.executable, '-B', str(tool), *map(str, args)], temp)
        command_receipts[name] = receipt
        receipt['expectedReturncode'] = expected
        json_write(out_root / 'commands.json', command_receipts)
        if receipt['returncode'] != expected or (error and error not in receipt['stderr']):
            raise SystemExit(f'unexpected {name} result: {receipt}')
        return receipt

    ok_budget = out_root / "budget-normal.json"
    low_budget = out_root / "budget-refuse.json"
    json_write(ok_budget, {'minFreeRamMb': 1024, 'minFreeDiskMb': 512})
    json_write(low_budget, {'minFreeRamMb': 10**12, 'minFreeDiskMb': 512})

    def check_budget(name, budget, verdict):
        folder = out_root / name
        call(name, PREFLIGHT_TOOL, 'check', '--probe-path', REPO, '--budget', budget,
             '--sample-ms', 80, '--out', folder, expected=0 if verdict == 'allow' else 1)
        report = json.loads((folder / 'preflight_report.json').read_bytes())
        if (report['verdict'] != verdict or report['toolSha256'] != inputs['preflightTool']['sha256']
                or report['budget'] != json.loads(budget.read_bytes()) or not report['licenses']['rows']
                or not (folder / 'licenses.md').is_file()):
            raise SystemExit(f'preflight readback mismatch: {name}')
        return report

    normal_report = check_budget('preflight-normal', ok_budget, 'allow')
    pack_call = call('reference_pack', REFERENCE_TOOL, REF_ROOT, SPEC_PATH, pack_out)
    pack_path = pack_out / 'reference_pack.json'
    pack = json.loads(pack_path.read_bytes())
    lock = pack['lock']
    if (lock['manifest']['schemaVersion'] != 3 or lock['manifest']['sha256'] != inputs['manifest']['sha256']
            or lock['counts']['manifestSha256Declared'] != 18 or lock['counts']['verified'] != 18
            or lock['counts']['cropPixelBindings'] != 5 or lock['manifestOmissions']
            or pack['toolSha256'] != inputs['referencePackTool']['sha256']
            or json.loads(pack_call['stdout'])['sha256'] != sha256(pack_path)):
        raise SystemExit('v3 input binding or pack hash mismatch')
    if len(pack['calibration']) != 16 or any(
            c['viewId'] != key or c['px_per_mm'] != 'unresolved' or not c['ratios']
            for key, c in pack['calibration'].items()):
        raise SystemExit('unexpected per-view calibration')

    selected = {}
    comparison = {}
    for kind, key in (('character', 'anime-front'), ('scene', 'scene-classroom')):
        target = selected_view(pack, key, pack_out)
        comparison[kind] = compare_probes(target)
        bad_spec = make_failure_spec(key, out_root)
        bad_out = out_root / f'out-{kind}'
        expected = f'blocked: contamination still included: {key} '
        name = f'reference_pack_failure_{kind}'
        call(name, REFERENCE_TOOL, REF_ROOT, bad_spec, bad_out, expected=1, error=expected)
        if (bad_out / 'reference_pack.json').exists():
            raise SystemExit('unexpected reference pack after rejection')
        target['failure'] = {'commandReceipt': name, 'expected': expected, 'spec': file_receipt(bad_spec)}
        selected[kind] = target

    low_report = check_budget('preflight-low-budget-refused', low_budget, 'refuse')
    if not low_report['stopOnBudgetRefusal'] or not any(
            r['resource'] == 'memory' and r['detail'] == 'below_budget'
            for r in low_report['budgetEvaluation']['refusals']):
        raise SystemExit('missing RAM refusal')
    bad_license = out_root / 'invalid-license.json'
    json_write(bad_license, [{'id': 'incomplete'}])
    call('preflight_invalid_license', PREFLIGHT_TOOL, 'check', '--probe-path', REPO,
         '--budget', ok_budget, '--license-table', bad_license, expected=1,
         error='blocked: license row 0 missing fields')

    regressions = {}
    for test in REGRESSION_TESTS:
        regressions[test.name] = run([sys.executable, "-B", str(test), "-v"], temp)
        json_write(out_root / 'regressions.json', regressions)
    if any(file_receipt(REPO / item['path']) != item for item in inputs.values()):
        raise SystemExit('source files changed during run')
    passed = all(row['returncode'] == 0 and 'Ran ' in row['stderr'] and row['stderr'].rstrip().endswith('OK')
                 for row in regressions.values())

    evidence = {
        "schema": "r1-c-workflow-evidence.v3",
        'runId': out_root.name, 'status': 'PASS' if passed else 'FAIL',
        "taskId": "R1-C",
        "task": "R1-06",
        'toolVersion': {'referencePackSchema': pack['schema'], 'preflight': normal_report['toolVersion'],
                        'plugin': json.loads((REPO / 'package.json').read_bytes())['version'],
                        'pillow': pack['pillow'], 'python': sys.version.split()[0]},
        'inputs': inputs, 'lockCounts': lock['counts'], 'manifest': lock['manifest'],
        'commands': file_receipt(out_root / 'commands.json'),
        'pack': file_receipt(pack_path),
        "targets": selected,
        "sameInputBudgetComparison": {
            'budget': file_receipt(ok_budget),
            'method': 'same source view and fixed probe area, raw vs retained by mask or ROI alpha',
            'referenceMaskComparison': comparison,
        },
        'preflight': {
            'normal': normal_report['verdict'], 'licenseCounts': normal_report['licenses']['counts'],
            'negativeControl': low_report['verdict'], 'refusals': low_report['budgetEvaluation']['refusals'],
        },
        "crossObjectReuse": {
            "reusedTool": file_receipt(REFERENCE_TOOL),
            "objects": ["anime-front", "scene-classroom"],
            "invariants": ["same reference_pack.v1 builder", "same per-view calibration contract", "same 255-support/0-excluded mask semantics", "same preflight budget refusal contract"],
            "result": "both selected views have calibration, mask, roi and preview receipts",
        },
        'regressionReceipts': file_receipt(out_root / 'regressions.json'),
        "limitations": [
            "This is an offline workflow reproduction using existing tools, not an independent Skill implementation.",
            "No Blender or GPU workload is started by this runner. The Blender receipt and independent doc-only replay are owned by the lead integration pass.",
            "px_per_mm remains unresolved because the supplied views have no anchor evidence.",
        ],
    }
    json_write(out_root / "workflow_evidence.json", evidence)
    files = [file_receipt(p) for p in sorted(out_root.rglob('*')) if p.is_file() and not p.is_relative_to(temp)]
    json_write(out_root / 'hashes.json', files)
    print(json.dumps({'status': evidence['status'], 'comparison': comparison, 'preflight': evidence['preflight'],
                      'fileCount': len(files), 'hashIndex': file_receipt(out_root / 'hashes.json')}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

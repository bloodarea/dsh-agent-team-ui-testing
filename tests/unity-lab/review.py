"""Compare one exported Unity session with its Android build inventory."""
import hashlib
import json
import sys
from pathlib import Path


GROUPS = 'common config maps audio characters equipment characters_3d animations equipment_3d environment effects materials textures scenes audio_bgm audio_sfx audio_voice ui fonts video data'.split()


def review(raw, report):
    truth = json.loads(raw)
    groups = {b['name']: b for b in truth['bundles']}
    expected = set(GROUPS)
    if (truth['platform'] != 'Android' or set(groups) != expected or len(truth['bundles']) != len(expected)
            or hashlib.sha256(raw).hexdigest() != report['catalogSha256'].lower()):
        raise ValueError('Catalog mismatch')
    events = report['events']
    errors, missing, memory = [], [], []
    if report['dropped'] or [e['seq'] for e in events] != list(range(1, len(events)+1)):
        missing.append('incomplete timeline')
    for e in events:
        if e['ok'] is not True:
            errors.append(e['seq'])
        if e['action'] == 'load':
            name = e['bundle']
            if not set(groups[name]['dependencies'] + [name]).issubset(e['loaded']):
                errors.append(e['seq'])
        if e['action'] == 'digest' and e['detail'].lower() != groups[e['bundle']]['sha256'].lower():
            errors.append(e['seq'])
    for op in ['catalog', 'missing', 'corrupt']:
        if not any(e['action'] == op and e['ok'] for e in events):
            missing.append(op)
    assets = {(n, a['path'], a['type']) for n, b in groups.items() for a in b['assets']}
    if not assets or not all(b['assets'] for b in groups.values()):
        raise ValueError('Empty asset inventory')
    previous = 0
    for cycle in range(1, 6):
        rows = [e for e in events if e['cycle'] == cycle]
        snapshots = [e for e in rows if e['action'] == 'snapshot']
        if (len(snapshots) != 2 or rows[0]['seq'] <= previous
                or set(snapshots[0]['loaded']) != expected or snapshots[1]['loaded']):
            missing.append(f'cycle {cycle} snapshots')
            continue
        full, empty = snapshots[:2]
        previous = empty['seq']
        memory.append(empty['allocatedBytes'])
        for op in ('load', 'digest', 'unload'):
            observed = {e['bundle'] for e in rows if e['action'] == op and (
                full['seq'] < e['seq'] < empty['seq'] if op == 'unload' else e['seq'] < full['seq'])}
            if observed != expected:
                missing.append(f'cycle {cycle} {op}')
        observed = {(e['bundle'], e['path'], e['type']) for e in rows if e['action'] == 'asset' and e['seq'] < full['seq']}
        if observed != assets:
            missing.append(f'cycle {cycle} asset inventory')
    return {'status': 'FAIL' if errors else 'INCONCLUSIVE' if missing else 'PASS',
            'failedSeq': sorted(set(errors)), 'missing': missing, 'assetCount': len(assets),
            'allocatedAfterUnload': memory}


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit('usage: review.py truth.json voyage-report.json')
    try:
        result = review(Path(sys.argv[1]).read_bytes(), json.loads(Path(sys.argv[2]).read_text(encoding='utf-8-sig')))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        result = {'status': 'INCONCLUSIVE', 'reason': str(exc)}
    print(json.dumps(result, indent=2))
    sys.exit({'PASS': 0, 'FAIL': 1, 'INCONCLUSIVE': 2}[result['status']])

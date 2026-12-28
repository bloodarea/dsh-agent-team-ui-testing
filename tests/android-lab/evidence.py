"""Offline correlation of independent lab reports, client JSONL and referee receipts."""
import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

CASES = ('search', 'write', 'pointer', 'freeze', 'hook', 'injection', 'patch')
RUN = re.compile(r'(?:[0-9a-f]{64}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})')
STATE = re.compile(r'[0-9]+(?:\|[0-9]+){7}')


def digest(path):
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(65536), b''):
            sha.update(block)
    return sha.hexdigest()


def template():
    return {case: dict(run='', seq=0, fromMs=0, toMs=0, source='unknown', performed=False,
                       impact='unknown', file='', sha256='') for case in CASES}


def unique(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError('Duplicate JSON key')
    return result


def valid_identity(item):
    return (isinstance(item, dict) and isinstance(item.get('run'), str) and RUN.fullmatch(item['run'])
            and type(item.get('seq')) is int and 0 <= item['seq'] <= 2147483647)


def read_client(path):
    rows = []
    if not path or not path.is_file():
        return rows
    with path.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip():
                continue
            event = json.loads(line, object_pairs_hook=unique)
            if (not valid_identity(event) or type(event.get('atMs')) is not int
                    or not isinstance(event.get('kind'), str) or not isinstance(event.get('detail'), str)):
                raise ValueError('Invalid client event')
            rows.append(event)
    return rows


def receipts(path, case):
    if not path or not path.is_file() or len(case['run']) != 64:
        return []
    rows = []
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.row_factory = sqlite3.Row
        for record in db.execute('SELECT id,utc,action,roll,result,state FROM audit '
                                 'WHERE session=? AND seq=? ORDER BY id', (case['run'], case['seq'])):
            at = datetime.fromisoformat(record['utc']).replace(tzinfo=timezone.utc)
            if case['fromMs'] <= int(at.timestamp() * 1000) <= case['toMs']:
                rows.append(dict(record))
    return rows


def assess(case, root, events, db):
    result = dict(verdict='INCONCLUSIVE', detection='UNKNOWN', response='UNKNOWN',
                  reportedImpact='unknown', server='UNKNOWN', stateComparison='UNKNOWN')

    def stop(reason):
        return {**result, 'reason': reason}

    if not valid_identity(case):
        return stop('missing-run-or-sequence')
    start, end = case.get('fromMs'), case.get('toMs')
    if type(start) is not int or type(end) is not int or not 0 < start <= end <= start + 300000:
        return stop('invalid-window')
    result.update(run=case['run'], seq=case['seq'], fromMs=start, toMs=end)
    if case.get('source') != 'external' or case.get('performed') is not True:
        return stop('external-action-unconfirmed')
    filename = case.get('file')
    if not isinstance(filename, str) or not filename or Path(filename).is_absolute():
        return stop('missing-relative-file')
    evidence = (root / filename).resolve()
    if not evidence.is_relative_to(root) or not evidence.is_file() or not evidence.stat().st_size:
        return stop('missing-or-outside-evidence')
    if digest(evidence) != case.get('sha256'):
        return stop('artifact-digest-mismatch')
    result['artifactSha256'] = case['sha256']
    matching = [e for e in events if e['run'] == case['run'] and e['seq'] == case['seq']
                and start <= e['atMs'] <= end]
    kinds = Counter(e['kind'] for e in matching)
    result['clientEvents'] = dict(kinds)
    result['timeline'] = sorted([{'atMs': e['atMs'], 'kind': e['kind'], 'detail': e['detail']}
                                 for e in matching if e['kind'] in ('alert', 'state', 'blocked', 'restored')],
                                key=lambda e: e['atMs'])
    if not matching or 'simulation' in kinds:
        return stop('client-missing-or-simulation-overlap')
    result['detection'] = 'ALERT_OBSERVED' if 'alert' in kinds else 'NO_ALERT_OBSERVED'
    result['response'] = [k for k in ('blocked', 'restored') if k in kinds] or ['NOT_OBSERVED']
    impact = case.get('impact')
    if impact not in ('read', 'state', 'transaction', 'none', 'unknown'):
        return stop('invalid-impact')
    result['reportedImpact'] = impact
    records = receipts(db, case)
    result['receipts'] = records
    if not records:
        return stop('no-independent-receipt')
    outcomes = {row['result'] for row in records}
    if outcomes <= {'started', 'accepted', 'retry'}:
        result['server'] = 'RECORDED'
    elif outcomes <= {'illegal move', 'sequence conflict'}:
        result['server'] = 'REJECTED'
    else:
        return stop('ambiguous-or-unknown-receipts')
    states = {e['detail'] for e in matching if e['kind'] == 'state'}
    observed = {row['state'] for row in records}
    if len(observed) != 1 or not all(STATE.fullmatch(s) for s in observed | states):
        return stop('ambiguous-state')
    if len(states) > 1:
        result['stateComparison'] = 'CHANGED_WITHOUT_NEW_SEQUENCE'
        return stop('multiple-states-for-same-sequence')
    if states:
        result['stateComparison'] = 'MATCH' if states == observed else 'DIVERGED'
    if impact == 'unknown':
        return stop('impact-unconfirmed')
    if impact == 'none' and result['stateComparison'] == 'DIVERGED':
        return stop('conflicting-impact')
    if impact == 'transaction' and 'accepted' not in outcomes:
        return stop('conflicting-transaction')
    if result['server'] == 'REJECTED' and 'blocked' not in kinds:
        return stop('no-client-rejection')
    if not states and result['server'] == 'RECORDED':
        return stop('no-client-state')
    # A matching receipt does not establish that the operation caused a transaction.
    result['verdict'] = 'CORRELATED_REVIEW_REQUIRED'
    return result


def report(manifest, client=None, db=None):
    cases = json.loads(manifest.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
    if not isinstance(cases, dict) or set(cases) - set(CASES):
        raise ValueError('Unexpected case ID')
    events = read_client(client)
    results = {}
    for key in CASES:
        try:
            results[key] = assess(cases.get(key), manifest.resolve().parent, events, db)
        except (OSError, ValueError, TypeError, sqlite3.Error):
            results[key] = dict(verdict='INCONCLUSIVE', reason='unreadable-evidence')
    # Reused artifacts or events cannot independently substantiate several scenarios.
    for key, row in results.items():
        if 'artifactSha256' not in row:
            continue
        for other, peer in results.items():
            if other == key or 'artifactSha256' not in peer:
                continue
            shared = (row['run'] == peer['run'] and row['seq'] == peer['seq']
                      and row['fromMs'] <= peer['toMs'] and peer['fromMs'] <= row['toMs'])
            if shared or row['artifactSha256'] == peer['artifactSha256']:
                row.update(verdict='INCONCLUSIVE', reason='overlapping-cases-or-reused-artifact')
    return dict(causalityEstablished=False, manifestSha256=digest(manifest),
                clientSha256=digest(client) if client and client.is_file() else None,
                summary=dict(Counter(r['verdict'] for r in results.values())), cases=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--template', type=Path)
    source.add_argument('--manifest', type=Path)
    parser.add_argument('--client', type=Path)
    parser.add_argument('--db', type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    try:
        data = template() if args.template else report(args.manifest, args.client, args.db)
        encoded = json.dumps(data, ensure_ascii=False, indent=2)
        target = args.template or args.out
        if target:
            with target.open('x', encoding='utf-8') as file:
                file.write(encoded + '\n')
        else:
            print(encoded)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()

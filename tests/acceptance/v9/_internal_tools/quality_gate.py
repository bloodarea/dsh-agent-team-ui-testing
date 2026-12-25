"""V9 internal asset_stage_gate (contract v9 §3.3, §5, §6).

Pure offline stage gate: consumes an asset version, the requested stage,
technical readings, review records and user records, and returns the
tech / visual / user three-column status plus an ``invalidates`` list.

State machine: draft -> candidate -> tech-pass -> visual-pass -> user-accepted,
with blocked / rejected outcomes that keep the asset on its current stage.

Hard rules enforced here:
  * PARTIAL / UNKNOWN / missing / not-run readings block the next stage.
  * Failed or incomplete readings invalidate their own artifacts; downstream
    review records are invalidated when the tech gate is not green.
  * Missing artifacts (no declaration, absent file, hash mismatch, path escape)
    block the next stage even when the reading claims ``pass``.
  * A revised asset hash/version automatically invalidates all reviews and
    user records bound to the older version.
  * ``user-accepted`` is produced only by an explicit user-verbatim record
    (``user_record.v1`` with source=user_verbatim, speaker user, non-empty
    verbatim text, bound to the current asset hash/version).  This module has
    no function that manufactures such a record; agent/tool/model-sourced
    records are rejected as self-grant attempts.
  * A best-version rollback record is emitted when a version history is
    supplied and the current version fails a gate or regresses in similarity.

No Blender, GPU, network or UI automation is used.  Python standard library
only.  Run with ``python -B``.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 'asset_stage_gate.v1'
INPUT_SCHEMA = 'gate_input.v1'
TOOL_VERSION = '1.0'

STAGES = ('draft', 'candidate', 'tech-pass', 'visual-pass', 'user-accepted')
SIDE_STAGES = ('blocked', 'rejected')
STAGE_INDEX = {name: i for i, name in enumerate(STAGES)}
STAGE_RANK = {'draft': 0, 'candidate': 1, 'tech-pass': 2, 'visual-pass': 3,
              'user-accepted': 4, 'blocked': -1, 'rejected': -1}

READING_STATUSES = ('pass', 'fail', 'partial', 'unknown', 'missing', 'not_run', 'error')
READING_ALIASES = {
    'pass': 'pass', 'ok': 'pass', 'passed': 'pass', 'green': 'pass',
    'fail': 'fail', 'failed': 'fail', 'failure': 'fail', 'red': 'fail',
    'partial': 'partial', 'incomplete': 'partial',
    'unknown': 'unknown', 'unresolved': 'unknown', 'indeterminate': 'unknown',
    'missing': 'missing', 'absent': 'missing', 'not_found': 'missing',
    'not_run': 'not_run', 'not-run': 'not_run', 'notrun': 'not_run',
    'skipped': 'not_run', 'untested': 'not_run', 'unrun': 'not_run',
    'error': 'error', 'errored': 'error', 'exception': 'error',
}

SHA_RE = re.compile(r'^[0-9a-f]{64}$')
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$')

USER_ALLOWED_SPEAKERS = {'user', 'human', 'human_user', 'product_owner', '用户'}
USER_AGENT_SOURCES = {
    'agent', 'assistant', 'agent_summary', 'agent_inferred', 'agent_paraphrase',
    'tool', 'tool_inferred', 'model', 'model_self_review', 'self', 'auto',
    'generated', 'automatic',
}
USER_AGENT_FIELDS = {'agent', 'assistant', 'tool', 'model', 'auto', 'self', 'generated'}

MIN_REVIEWERS = 3
MEDIAN_THRESHOLD = 4.0


class GateError(ValueError):
    """Structural input error; CLI maps it to exit code 1."""


def require(condition, message):
    if not condition:
        raise GateError(message)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def canonical_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False,
                       separators=(',', ':')) + '\n').encode('utf-8')


def record_sha256(obj):
    """Canonical hash used to bind review reports and user records."""
    return sha256_bytes(canonical_bytes(obj))


def _pretty(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)


def _write_json(path, obj):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((_pretty(obj) + '\n').encode('utf-8'))


def _now_iso():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _parse_iso(value, label):
    require(isinstance(value, str) and value.strip(), f'{label} must be an ISO-8601 string')
    text = value[:-1] + '+00:00' if value.endswith('Z') else value
    try:
        datetime.fromisoformat(text)
    except ValueError as exc:
        raise GateError(f'{label} is not a valid ISO-8601 timestamp: {value!r}') from exc
    return value


def _iso_key(value):
    if not isinstance(value, str) or not value.strip():
        return ''
    text = value[:-1] + '+00:00' if value.endswith('Z') else value
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return ''


def _is_sha(value):
    return isinstance(value, str) and bool(SHA_RE.fullmatch(value))


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _normalize_reading_status(raw):
    if isinstance(raw, bool):
        return None, f'invalid_reading_status:{raw}'
    if not isinstance(raw, str) or not raw.strip():
        return None, f'invalid_reading_status:{raw!r}'
    key = raw.strip().lower().replace(' ', '_')
    if key in READING_ALIASES:
        return READING_ALIASES[key], None
    return 'unknown', f'unknown_reading_status:{raw}'


class _Invalidations:
    def __init__(self):
        self._entries = {}

    def add(self, kind, item_id, reason, **fields):
        entry = {'kind': kind, 'id': str(item_id), 'reason': reason}
        for key, value in fields.items():
            if value is not None:
                entry[key] = value
        key = json.dumps(entry, ensure_ascii=False, sort_keys=True, allow_nan=False,
                         separators=(',', ':'))
        self._entries[key] = entry

    def as_list(self):
        return sorted(self._entries.values(),
                      key=lambda e: (e.get('kind', ''), e.get('id', ''),
                                     str(e.get('artifact_id', '')), str(e.get('path', '')),
                                     e.get('reason', ''), _pretty(e)))


def _normalize_asset(asset):
    require(isinstance(asset, dict), 'asset must be an object')
    asset_id = asset.get('asset_id') or asset.get('target_id')
    require(isinstance(asset_id, str) and asset_id.strip(), 'asset.asset_id is required')
    target_id = asset.get('target_id') or asset_id
    require(isinstance(target_id, str) and target_id.strip(), 'asset.target_id is invalid')
    version = asset.get('asset_version')
    require(isinstance(version, str) and version.strip(), 'asset.asset_version is required')
    hash_ = asset.get('asset_hash')
    require(_is_sha(hash_), 'asset.asset_hash must be a 64-hex sha256')
    branch = asset.get('branch')
    require(branch in ('character', 'scene'), 'asset.branch must be character or scene')
    stage = asset.get('stage', 'draft')
    require(stage in STAGES or stage in SIDE_STAGES,
            f'asset.stage must be one of {STAGES + SIDE_STAGES}')
    if stage in SIDE_STAGES:
        resume = asset.get('resume_stage', asset.get('failed_stage'))
        require(resume in STAGES,
                'asset.stage is blocked/rejected: set asset.resume_stage to the retry stage')
    normalized = {
        'asset_id': asset_id,
        'target_id': target_id,
        'asset_version': version,
        'asset_hash': hash_,
        'branch': branch,
        'stage': stage,
    }
    for key in ('parent_version', 'parent_asset_hash', 'resume_stage', 'failed_stage',
                'created_at', 'plugin_version', 'tool_version'):
        if key in asset and asset[key] is not None:
            normalized[key] = asset[key]
    for key in ('parent_version', 'parent_asset_hash'):
        if key in normalized:
            require(isinstance(normalized[key], str) and normalized[key].strip(),
                    f'asset.{key} must be a non-empty string')
    if 'parent_asset_hash' in normalized:
        require(_is_sha(normalized['parent_asset_hash']),
                'asset.parent_asset_hash must be a 64-hex sha256')
        require(normalized['parent_asset_hash'] != hash_,
                'asset.parent_asset_hash equals asset.asset_hash; a revision must change the hash')
    if 'created_at' in normalized:
        _parse_iso(normalized['created_at'], 'asset.created_at')
    if 'similarity' in asset and asset['similarity'] is not None:
        require(_is_number(asset['similarity']), 'asset.similarity must be a finite number')
        normalized['similarity'] = float(asset['similarity'])
    return normalized


def _normalize_tech_input(tech_input):
    required = []
    if tech_input is None:
        readings = []
    elif isinstance(tech_input, list):
        readings = tech_input
    elif isinstance(tech_input, dict):
        if 'readings' in tech_input:
            readings = tech_input['readings']
        elif 'checks' in tech_input:
            readings = tech_input['checks']
        else:
            raise GateError('tech must be a list or an object with "readings"')
        required = tech_input.get('required', [])
        require(isinstance(readings, list), 'tech.readings must be a list')
        require(isinstance(required, list) and all(isinstance(x, str) and x.strip() for x in required),
                'tech.required must be a list of reading ids')
    else:
        raise GateError('tech must be a list or an object with "readings"')
    return readings, required


def _resolve_artifact(root, rel_path):
    path = Path(rel_path)
    if path.is_absolute():
        return None, 'artifact_path_absolute'
    base = Path(root).resolve()
    resolved = (base / path).resolve()
    if not resolved.is_relative_to(base):
        return None, 'artifact_path_escape'
    return resolved, None


def _evaluate_tech(tech_input, asset, artifact_root, invalidations):
    readings_src, required = _normalize_tech_input(tech_input)
    asset_hash = asset['asset_hash']
    asset_version = asset['asset_version']
    current = []
    stale = []
    seen = set()
    artifacts_verified = 0
    verification = 'file_sha256' if artifact_root is not None else 'declared_only'
    invalidation_reasons = []

    for index, raw in enumerate(readings_src):
        require(isinstance(raw, dict), f'tech.readings[{index}] must be an object')
        rid = raw.get('id')
        require(isinstance(rid, str) and rid.strip(), f'tech.readings[{index}].id is required')
        require(rid not in seen, f'duplicate tech reading id: {rid}')
        seen.add(rid)

        bound_hash = raw.get('asset_hash')
        bound_version = raw.get('asset_version')
        if bound_hash is not None:
            require(isinstance(bound_hash, str), f'reading {rid}: asset_hash must be a string')
        if bound_version is not None:
            require(isinstance(bound_version, str), f'reading {rid}: asset_version must be a string')
        stale_reason = None
        if bound_hash is not None and bound_hash != asset_hash:
            stale_reason = 'asset_revised'
        elif bound_version is not None and bound_version != asset_version:
            stale_reason = 'asset_version_mismatch'
        if stale_reason:
            stale.append({'id': rid, 'reason': stale_reason,
                          'bound_asset_hash': bound_hash,
                          'bound_asset_version': bound_version})
            invalidations.add('reading', rid, stale_reason,
                              bound_asset_hash=bound_hash,
                              bound_asset_version=bound_version,
                              current_asset_hash=asset_hash)
            invalidation_reasons.append(f'reading_stale:{rid}:{stale_reason}')
            continue

        status, status_reason = _normalize_reading_status(raw.get('status'))
        reasons = []
        if status is None:
            status = 'unknown'
            reasons.append(status_reason)
        elif status_reason:
            reasons.append(status_reason)

        artifacts_raw = raw.get('artifacts')
        if artifacts_raw is None:
            artifacts_raw = []
        require(isinstance(artifacts_raw, list), f'reading {rid}.artifacts must be a list')
        artifact_rows = []
        art_missing = False
        art_bad_hash = False
        art_declared = 0
        missing_reasons = []
        bad_reasons = []
        valid_artifact_count = 0

        for a_index, art in enumerate(artifacts_raw):
            require(isinstance(art, dict), f'reading {rid}.artifacts[{a_index}] must be an object')
            aid = art.get('id') or f'{rid}:artifact:{a_index + 1}'
            require(isinstance(aid, str) and aid.strip(),
                    f'reading {rid}.artifacts[{a_index}].id is invalid')
            path = art.get('path')
            sha = art.get('sha256')
            art_declared += 1
            if art.get('missing') is True or not isinstance(path, str) or not path.strip():
                art_missing = True
                missing_reasons.append(f'artifact_missing:{aid}')
                invalidations.add('tech_artifact', aid, 'artifact_missing', reading=rid,
                                  path=path if isinstance(path, str) else None,
                                  sha256=sha if isinstance(sha, str) else None)
                continue
            if not _is_sha(sha):
                art_missing = True
                missing_reasons.append(f'artifact_declaration_invalid:{aid}')
                invalidations.add('tech_artifact', aid, 'artifact_declaration_invalid',
                                  reading=rid, path=path)
                continue
            verified = False
            if artifact_root is not None:
                resolved, path_error = _resolve_artifact(artifact_root, path)
                if path_error:
                    art_bad_hash = True
                    bad_reasons.append(f'{path_error}:{aid}')
                    invalidations.add('tech_artifact', aid, path_error, reading=rid,
                                      path=path, sha256=sha)
                    continue
                if not resolved.is_file():
                    art_missing = True
                    missing_reasons.append(f'artifact_missing:{aid}')
                    invalidations.add('tech_artifact', aid, 'artifact_missing', reading=rid,
                                      path=path, sha256=sha)
                    continue
                actual = sha256_bytes(resolved.read_bytes())
                if actual != sha:
                    art_bad_hash = True
                    bad_reasons.append(f'artifact_sha256_mismatch:{aid}')
                    invalidations.add('tech_artifact', aid, 'artifact_sha256_mismatch',
                                      reading=rid, path=path, sha256=sha, actual_sha256=actual)
                    continue
                verified = True
                artifacts_verified += 1
            else:
                verified = True
                valid_artifact_count += 1
            artifact_rows.append({'id': aid, 'path': path, 'sha256': sha, 'verified': verified})

        effective = status
        if status == 'pass':
            if art_declared == 0:
                effective = 'missing'
                reasons.append('missing_artifacts')
            elif art_bad_hash:
                effective = 'fail'
                reasons.extend(bad_reasons)
            elif art_missing:
                effective = 'missing'
                reasons.extend(missing_reasons)
            else:
                reasons.append('all_artifacts_verified' if artifact_root is not None
                               else 'artifacts_declared')
        else:
            reasons.append(f'reading_{status}')

        if effective != 'pass':
            invalidations.add('reading', rid, f'reading_{effective}', status=effective)
            for art in artifact_rows:
                invalidations.add('tech_artifact', art['id'], f'reading_{effective}',
                                  reading=rid, path=art['path'], sha256=art['sha256'])
            for a_index, art in enumerate(artifacts_raw):
                if not isinstance(art, dict):
                    continue
                aid = art.get('id') or f'{rid}:artifact:{a_index + 1}'
                path = art.get('path')
                if isinstance(path, str) and path.strip():
                    invalidations.add('tech_artifact', aid, f'reading_{effective}',
                                      reading=rid, path=path,
                                      sha256=art.get('sha256') if isinstance(art.get('sha256'), str) else None)
            invalidation_reasons.append(f'reading_{effective}:{rid}')

        current.append({
            'id': rid,
            'status': effective,
            'raw_status': raw.get('status'),
            'reasons': reasons,
            'artifacts': artifact_rows,
            'declared_artifacts': art_declared,
        })

    current_ids = {row['id'] for row in current}
    missing_required = []
    for req_id in required:
        if req_id not in current_ids:
            missing_required.append(req_id)
            invalidations.add('reading', req_id, 'required_reading_missing')
            invalidation_reasons.append(f'required_reading_missing:{req_id}')

    counts = Counter(row['status'] for row in current)
    status_counts = {name: counts.get(name, 0) for name in READING_STATUSES}
    reasons = []
    pass_unmet = not current or any(row['status'] != 'pass' for row in current) or missing_required

    if not current and stale:
        overall = 'invalidated'
        reasons.append('all_tech_readings_stale')
    elif not current and not stale:
        overall = 'missing'
        reasons.append('no_tech_readings')
    elif status_counts['fail'] or status_counts['error']:
        overall = 'fail'
    elif status_counts['missing'] or missing_required:
        overall = 'missing'
    elif status_counts['partial']:
        overall = 'partial'
    elif status_counts['unknown']:
        overall = 'unknown'
    elif status_counts['not_run']:
        overall = 'not_run'
    elif status_counts['pass'] == len(current) and not missing_required:
        overall = 'pass'
    else:
        overall = 'unknown'

    blocking = [row for row in current if row['status'] != 'pass']
    for row in blocking:
        for reason in row['reasons']:
            if reason not in ('all_artifacts_verified', 'artifacts_declared'):
                reasons.append(f'{row["id"]}:{reason}')
    for req_id in missing_required:
        reasons.append(f'missing_required_reading:{req_id}')
    if overall == 'pass':
        reasons = ['all_tech_readings_pass_and_artifacts_verified'
                   if artifact_root is not None else 'all_tech_readings_pass_artifacts_declared']
    if stale:
        reasons.append(f'stale_readings_invalidated:{len(stale)}')

    detail = {
        'status': overall,
        'required': list(required),
        'readings_total': len(readings_src),
        'readings_current': len(current),
        'readings_stale': len(stale),
        'status_counts': status_counts,
        'artifacts_verified': artifacts_verified,
        'verification': verification,
        'blocking': [{'id': row['id'], 'status': row['status'], 'reasons': row['reasons']}
                     for row in blocking],
        'missing_required': missing_required,
        'stale_readings': stale,
        'readings': current,
        'reasons': reasons,
    }
    return detail, invalidation_reasons


def _collect_reviews(reviews):
    if reviews is None:
        return []
    if isinstance(reviews, dict):
        for key in ('review_reports', 'reports', 'review_records', 'records'):
            if key in reviews and isinstance(reviews[key], (list, dict)):
                return _collect_reviews(reviews[key])
        return [reviews]
    if isinstance(reviews, list):
        out = []
        for item in reviews:
            out.extend(_collect_reviews(item))
        return out
    raise GateError('reviews must be a list or an object')


def _review_record_id(record, sha):
    for key in ('review_id', 'report_id', 'panel_id', 'sheet_id'):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return 'review:' + sha[:12]


def _evaluate_visual(reviews, asset, expected, tech_status, invalidations):
    records = _collect_reviews(reviews)
    asset_hash = asset['asset_hash']
    asset_version = asset['asset_version']
    expected = expected or {}
    required_reviewers = expected.get('required_reviewers', MIN_REVIEWERS)
    median_threshold = expected.get('median_threshold', MEDIAN_THRESHOLD)
    require(_is_int(required_reviewers) and required_reviewers >= 1,
            'expected.required_reviewers must be a positive integer')
    require(_is_number(median_threshold), 'expected.median_threshold must be a number')
    expected_pack = expected.get('pack_sha256')
    expected_sheet = expected.get('sheet_sha256')
    for key, value in (('pack_sha256', expected_pack), ('sheet_sha256', expected_sheet)):
        if value is not None:
            require(_is_sha(value), f'expected.{key} must be a 64-hex sha256')

    stale_records = []
    invalid_records = []
    valid_rows = []
    seen_ids = set()
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            invalid_records.append({'index': index, 'reason': 'review_not_object'})
            invalidations.add('review', f'review:index:{index}', 'review_not_object')
            continue
        rec_sha = record_sha256(record)
        rid = _review_record_id(record, rec_sha)
        if rid in seen_ids:
            rid = f'{rid}#{rec_sha[:8]}'
        seen_ids.add(rid)
        schema = record.get('schema')
        if schema not in ('review_report.v1', 'review_record.v1'):
            invalid_records.append({'id': rid, 'reason': 'review_schema_invalid'})
            invalidations.add('review', rid, 'review_schema_invalid', sha256=rec_sha)
            continue
        bound_hash = record.get('asset_hash')
        bound_version = record.get('asset_version')
        bound_pack = record.get('pack_sha256')
        bound_sheet = record.get('sheet_sha256')
        stale_reason = None
        if not _is_sha(bound_hash):
            invalid_records.append({'id': rid, 'reason': 'review_unbound'})
            invalidations.add('review', rid, 'review_unbound', sha256=rec_sha)
            continue
        if bound_hash != asset_hash:
            stale_reason = 'asset_revised'
        elif bound_version is not None and bound_version != asset_version:
            stale_reason = 'asset_version_mismatch'
        elif bound_version is None:
            invalid_records.append({'id': rid, 'reason': 'review_version_unbound'})
            invalidations.add('review', rid, 'review_version_unbound', sha256=rec_sha,
                              bound_asset_hash=bound_hash)
            continue
        elif not _is_sha(bound_pack):
            invalid_records.append({'id': rid, 'reason': 'review_pack_unbound'})
            invalidations.add('review', rid, 'review_pack_unbound', sha256=rec_sha)
            continue
        elif not _is_sha(bound_sheet):
            invalid_records.append({'id': rid, 'reason': 'review_sheet_unbound'})
            invalidations.add('review', rid, 'review_sheet_unbound', sha256=rec_sha)
            continue
        elif expected_pack is not None and bound_pack != expected_pack:
            stale_reason = 'pack_revised'
        elif expected_sheet is not None and bound_sheet != expected_sheet:
            stale_reason = 'sheet_revised'
        if stale_reason:
            stale_records.append({'id': rid, 'reason': stale_reason, 'sha256': rec_sha,
                                  'bound_asset_hash': bound_hash,
                                  'bound_asset_version': bound_version,
                                  'bound_pack_sha256': bound_pack,
                                  'bound_sheet_sha256': bound_sheet})
            invalidations.add('review', rid, stale_reason, sha256=rec_sha,
                              bound_asset_hash=bound_hash, bound_asset_version=bound_version,
                              current_asset_hash=asset_hash)
            continue

        passed_raw = record.get('passed')
        veto = record.get('severe_defect_veto')
        status_text = record.get('status')
        reviewer_count = record.get('reviewer_count')
        if not _is_int(reviewer_count):
            reviewer_ids = record.get('reviewer_ids')
            reviewer_count = len(reviewer_ids) if isinstance(reviewer_ids, list) else None
        dims = record.get('dimensions')
        fail_reasons = []
        incomplete_reasons = []
        if not isinstance(passed_raw, bool):
            fail_reasons.append('passed_not_boolean')
        if not isinstance(veto, bool):
            fail_reasons.append('severe_defect_veto_missing')
        elif veto:
            fail_reasons.append('severe_defect_veto')
        if reviewer_count is None or reviewer_count < required_reviewers:
            incomplete_reasons.append(f'insufficient_reviewers:{reviewer_count}')
        if not isinstance(dims, dict) or not dims:
            fail_reasons.append('missing_dimensions')
        else:
            for dim, item in sorted(dims.items()):
                if not isinstance(item, dict):
                    fail_reasons.append(f'dimension_invalid:{dim}')
                    continue
                dim_pass = item.get('pass')
                median = item.get('median')
                if dim_pass is False:
                    fail_reasons.append(f'dimension_failed:{dim}')
                elif _is_number(median) and median < median_threshold:
                    fail_reasons.append(f'dimension_below_threshold:{dim}')
                elif dim_pass is not True and not _is_number(median):
                    fail_reasons.append(f'dimension_unresolved:{dim}')
        if isinstance(status_text, str):
            lowered = status_text.strip().lower()
            if lowered not in ('pass', 'passed'):
                if lowered.startswith('fail'):
                    fail_reasons.append(f'report_status:{status_text}')
                elif lowered == 'insufficient_reviewers':
                    incomplete_reasons.append('report_status:insufficient_reviewers')
                else:
                    fail_reasons.append(f'report_status:{status_text}')
        if passed_raw is False and not fail_reasons and not incomplete_reasons:
            incomplete_reasons.append('report_not_passed')
        if passed_raw is True and not fail_reasons and not incomplete_reasons:
            outcome = 'pass'
        elif fail_reasons:
            outcome = 'fail'
        else:
            outcome = 'incomplete'

        row = {
            'id': rid,
            'sha256': rec_sha,
            'schema': schema,
            'outcome': outcome,
            'reviewer_count': reviewer_count,
            'passed': passed_raw,
            'status_text': status_text,
            'severe_defect_veto': veto,
            'aggregated_at': record.get('aggregated_at') or record.get('created_at') or '',
            'fail_reasons': fail_reasons,
            'incomplete_reasons': incomplete_reasons,
            'record': record,
        }
        valid_rows.append(row)

    # Any current review evidence becomes invalid when the upstream tech gate is not green.
    if tech_status != 'pass' and valid_rows:
        for row in valid_rows:
            invalidations.add('review', row['id'], 'upstream_tech_failed', sha256=row['sha256'],
                              bound_asset_hash=asset_hash)
        detail = {
            'status': 'invalidated',
            'records_total': len(records),
            'valid_current': len(valid_rows),
            'stale_records': stale_records,
            'invalid_records': invalid_records,
            'reviewer_count': None,
            'selected_review_id': None,
            'selected_review_sha256': None,
            'selected_passed': None,
            'reasons': [f'upstream_tech_failed:tech_status={tech_status}'],
        }
        return detail

    passes = [row for row in valid_rows if row['outcome'] == 'pass']
    fails = [row for row in valid_rows if row['outcome'] == 'fail']
    incomplete = [row for row in valid_rows if row['outcome'] == 'incomplete']
    reasons = []
    selected = None
    if fails:
        status = 'fail'
        fails_sorted = sorted(enumerate(fails),
                              key=lambda pair: (_iso_key(pair[1]['aggregated_at']), pair[0]))
        selected = fails_sorted[-1][1]
        reasons.extend(selected['fail_reasons'] or ['visual_review_failed'])
        for row in fails:
            invalidations.add('review', row['id'], 'visual_review_failed', sha256=row['sha256'],
                              bound_asset_hash=asset_hash)
    elif passes:
        status = 'pass'
        passes_sorted = sorted(enumerate(passes),
                               key=lambda pair: (_iso_key(pair[1]['aggregated_at']), pair[0]))
        selected = passes_sorted[-1][1]
        reasons.append('visual_review_passed')
    elif incomplete:
        status = 'unverified'
        incomplete_sorted = sorted(enumerate(incomplete),
                                   key=lambda pair: (_iso_key(pair[1]['aggregated_at']), pair[0]))
        selected = incomplete_sorted[-1][1]
        reasons.extend(selected['incomplete_reasons'] or ['review_incomplete'])
    elif stale_records:
        status = 'invalidated'
        reasons.extend(sorted({f'stale_review:{row["reason"]}' for row in stale_records}))
    elif invalid_records:
        status = 'invalidated'
        reasons.extend(sorted({f'invalid_review:{row["reason"]}' for row in invalid_records}))
    else:
        status = 'unverified'
        reasons.append('no_visual_review')

    detail = {
        'status': status,
        'records_total': len(records),
        'valid_current': len(valid_rows),
        'passing_reports': len(passes),
        'failing_reports': len(fails),
        'incomplete_reports': len(incomplete),
        'stale_records': stale_records,
        'invalid_records': invalid_records,
        'reviewer_count': selected['reviewer_count'] if selected else None,
        'selected_review_id': selected['id'] if selected else None,
        'selected_review_sha256': selected['sha256'] if selected else None,
        'selected_passed': selected['passed'] if selected else None,
        'reasons': reasons,
    }
    return detail


def _collect_user_records(user_records):
    if user_records is None:
        return []
    if isinstance(user_records, dict):
        for key in ('user_records', 'records'):
            if key in user_records and isinstance(user_records[key], (list, dict)):
                return _collect_user_records(user_records[key])
        return [user_records]
    if isinstance(user_records, list):
        out = []
        for item in user_records:
            out.extend(_collect_user_records(item))
        return out
    raise GateError('user_records must be a list or an object')


def _evaluate_user(user_records, asset, visual_detail, invalidations):
    records = _collect_user_records(user_records)
    asset_hash = asset['asset_hash']
    asset_version = asset['asset_version']
    selected_report_sha = visual_detail.get('selected_review_sha256')
    valid_rows = []
    stale_rows = []
    invalid_rows = []
    self_grant_rows = []
    seen_ids = set()

    for index, record in enumerate(records):
        if not isinstance(record, dict):
            invalid_rows.append({'index': index, 'reason': 'user_record_not_object'})
            invalidations.add('user_record', f'user:index:{index}', 'user_record_not_object')
            continue
        rec_sha = record_sha256(record)
        rid = record.get('record_id')
        if not isinstance(rid, str) or not rid.strip():
            rid = 'user:' + rec_sha[:12]
        if rid in seen_ids:
            rid = f'{rid}#{rec_sha[:8]}'
        seen_ids.add(rid)
        schema = record.get('schema')
        if schema != 'user_record.v1':
            invalid_rows.append({'id': rid, 'reason': 'user_schema_invalid'})
            invalidations.add('user_record', rid, 'user_schema_invalid', sha256=rec_sha)
            continue
        source = record.get('source')
        source_text = source.strip().lower() if isinstance(source, str) else ''
        speaker = record.get('speaker_role')
        if speaker is None:
            speaker = record.get('speaker', record.get('author_role', record.get('author')))
        speaker_text = speaker.strip().lower() if isinstance(speaker, str) else ''
        generated_by = record.get('generated_by')
        generated_text = generated_by.strip().lower() if isinstance(generated_by, str) else ''
        self_grant = (record.get('self_granted') is True
                      or source_text in USER_AGENT_SOURCES
                      or generated_text in USER_AGENT_FIELDS)
        if self_grant:
            self_grant_rows.append({'id': rid, 'reason': 'user_self_grant_forbidden',
                                    'source': source})
            invalidations.add('user_record', rid, 'user_self_grant_forbidden', sha256=rec_sha,
                              source=source if isinstance(source, str) else None)
            continue
        if source_text != 'user_verbatim':
            invalid_rows.append({'id': rid, 'reason': 'user_not_verbatim'})
            invalidations.add('user_record', rid, 'user_not_verbatim', sha256=rec_sha)
            continue
        if speaker_text not in USER_ALLOWED_SPEAKERS:
            invalid_rows.append({'id': rid, 'reason': 'speaker_not_user'})
            invalidations.add('user_record', rid, 'speaker_not_user', sha256=rec_sha)
            continue
        verbatim = record.get('verbatim')
        if not isinstance(verbatim, str) or not verbatim.strip():
            invalid_rows.append({'id': rid, 'reason': 'missing_verbatim'})
            invalidations.add('user_record', rid, 'missing_verbatim', sha256=rec_sha)
            continue
        decision_raw = record.get('decision')
        decision_text = decision_raw.strip().lower() if isinstance(decision_raw, str) else ''
        if decision_text in ('accept', 'accepted', 'approve', 'approved'):
            decision = 'accept'
        elif decision_text in ('reject', 'rejected', 'decline', 'declined'):
            decision = 'reject'
        else:
            invalid_rows.append({'id': rid, 'reason': 'decision_invalid'})
            invalidations.add('user_record', rid, 'decision_invalid', sha256=rec_sha)
            continue
        try:
            recorded_at = _parse_iso(record.get('recorded_at'), 'user_record.recorded_at')
        except GateError:
            invalid_rows.append({'id': rid, 'reason': 'recorded_at_invalid'})
            invalidations.add('user_record', rid, 'recorded_at_invalid', sha256=rec_sha)
            continue
        bound_hash = record.get('asset_hash')
        bound_version = record.get('asset_version')
        if not _is_sha(bound_hash) or not isinstance(bound_version, str) or not bound_version.strip():
            invalid_rows.append({'id': rid, 'reason': 'user_record_unbound'})
            invalidations.add('user_record', rid, 'user_record_unbound', sha256=rec_sha)
            continue
        stale_reason = None
        if bound_hash != asset_hash:
            stale_reason = 'asset_revised'
        elif bound_version != asset_version:
            stale_reason = 'asset_version_mismatch'
        if stale_reason:
            stale_rows.append({'id': rid, 'reason': stale_reason, 'sha256': rec_sha,
                               'bound_asset_hash': bound_hash,
                               'bound_asset_version': bound_version})
            invalidations.add('user_record', rid, stale_reason, sha256=rec_sha,
                              bound_asset_hash=bound_hash, bound_asset_version=bound_version,
                              current_asset_hash=asset_hash)
            continue
        report_binding = record.get('review_report_sha256')
        if report_binding is not None:
            if not _is_sha(report_binding):
                invalid_rows.append({'id': rid, 'reason': 'review_report_binding_invalid'})
                invalidations.add('user_record', rid, 'review_report_binding_invalid',
                                  sha256=rec_sha)
                continue
            if selected_report_sha is not None and report_binding != selected_report_sha:
                stale_rows.append({'id': rid, 'reason': 'review_revised', 'sha256': rec_sha,
                                   'bound_review_report_sha256': report_binding})
                invalidations.add('user_record', rid, 'review_revised', sha256=rec_sha,
                                  bound_review_report_sha256=report_binding,
                                  current_review_report_sha256=selected_report_sha)
                continue
        valid_rows.append({
            'id': rid,
            'sha256': rec_sha,
            'decision': decision,
            'verbatim': verbatim,
            'recorded_at': recorded_at,
            'recorded_key': _iso_key(recorded_at),
            'channel': record.get('channel'),
            'index': index,
        })

    reasons = []
    selected = None
    if valid_rows:
        max_key = max(row['recorded_key'] for row in valid_rows)
        latest = [row for row in valid_rows if row['recorded_key'] == max_key]
        reject_latest = [row for row in latest if row['decision'] == 'reject']
        chosen_pool = reject_latest if reject_latest else latest
        chosen_pool.sort(key=lambda row: row['index'])
        selected = chosen_pool[-1]
    if selected and selected['decision'] == 'accept':
        status = 'accepted'
        reasons.append(f'user_verbatim_accept:{selected["id"]}')
    elif selected and selected['decision'] == 'reject':
        status = 'rejected'
        reasons.append(f'user_verbatim_reject:{selected["id"]}')
    elif stale_rows:
        status = 'invalidated'
        reasons.extend(sorted({f'stale_user_record:{row["reason"]}' for row in stale_rows}))
    elif self_grant_rows:
        status = 'unverified'
        reasons.extend(sorted({f'user_self_grant_forbidden:{row["id"]}' for row in self_grant_rows}))
    elif invalid_rows:
        status = 'unverified'
        reasons.extend(sorted({f'invalid_user_record:{row["reason"]}' for row in invalid_rows}))
    else:
        status = 'unverified'
        reasons.append('no_user_record')

    detail = {
        'status': status,
        'records_total': len(records),
        'valid_current': len(valid_rows),
        'stale_records': stale_rows,
        'invalid_records': invalid_rows,
        'self_grant_rejected': self_grant_rows,
        'selected_record_id': selected['id'] if selected else None,
        'selected_record_sha256': selected['sha256'] if selected else None,
        'selected_decision': selected['decision'] if selected else None,
        'selected_verbatim': selected['verbatim'] if selected else None,
        'selected_recorded_at': selected['recorded_at'] if selected else None,
        'reasons': reasons,
    }
    return detail


def _select_best_version(version_history, asset):
    require(isinstance(version_history, list), 'version_history must be a list')
    rows = []
    for index, row in enumerate(version_history):
        require(isinstance(row, dict), f'version_history[{index}] must be an object')
        version = row.get('asset_version')
        hash_ = row.get('asset_hash')
        stage = row.get('stage')
        require(isinstance(version, str) and version.strip(),
                f'version_history[{index}].asset_version is required')
        require(_is_sha(hash_), f'version_history[{index}].asset_hash must be a 64-hex sha256')
        require(stage in STAGES or stage in SIDE_STAGES,
                f'version_history[{index}].stage is invalid')
        similarity = row.get('similarity')
        if similarity is not None:
            require(_is_number(similarity),
                    f'version_history[{index}].similarity must be a finite number')
            similarity = float(similarity)
        recorded_at = row.get('recorded_at')
        if recorded_at is not None:
            _parse_iso(recorded_at, f'version_history[{index}].recorded_at')
        rows.append({
            'asset_version': version,
            'asset_hash': hash_,
            'stage': stage,
            'similarity': similarity,
            'best_checkpoint': bool(row.get('best_checkpoint', False)),
            'recorded_at': recorded_at,
            'recorded_key': _iso_key(recorded_at),
            'index': index,
        })
    eligible = [row for row in rows if row['stage'] in STAGES]
    if not eligible:
        return None, rows
    eligible.sort(key=lambda row: (
        STAGE_RANK[row['stage']],
        1 if row['best_checkpoint'] else 0,
        row['similarity'] if row['similarity'] is not None else -1.0,
        row['recorded_key'],
        row['index'],
    ))
    return eligible[-1], rows


def _build_rollback(version_history, asset, decision, allowed, reasons, evaluated_at,
                    similarity_tolerance=0.0):
    if version_history is None:
        return None
    best, rows = _select_best_version(version_history, asset)
    current_sim = asset.get('similarity')
    best_sim = best['similarity'] if best else None
    is_current_best = bool(best and best['asset_hash'] == asset['asset_hash']
                           and best['asset_version'] == asset['asset_version'])
    regression = (current_sim is not None and best_sim is not None
                  and not is_current_best
                  and current_sim < best_sim - similarity_tolerance)
    should_rollback = (not allowed) or regression
    record = None
    rollback_reasons = []
    if not allowed:
        rollback_reasons.append(f'gate_{decision}')
    if regression:
        rollback_reasons.append(
            f'similarity_regressed:{current_sim}<{best_sim}'
            if current_sim is not None else 'similarity_regressed')
    if should_rollback and best is not None and not is_current_best:
        record = {
            'schema': 'gate_rollback.v1',
            'created_at': evaluated_at,
            'target_id': asset['target_id'],
            'branch': asset['branch'],
            'decision': decision,
            'reason': '; '.join(rollback_reasons) if rollback_reasons else 'gate_blocked',
            'from': {
                'asset_version': asset['asset_version'],
                'asset_hash': asset['asset_hash'],
                'stage': asset['stage'],
                'similarity': current_sim,
            },
            'to': {
                'asset_version': best['asset_version'],
                'asset_hash': best['asset_hash'],
                'stage': best['stage'],
                'similarity': best['similarity'],
                'best_checkpoint': best['best_checkpoint'],
            },
            'selection_order': ('stage rank (user-accepted > visual-pass > tech-pass > candidate '
                                '> draft), best_checkpoint flag, similarity, recorded_at, index'),
            'rule': ('restore the best prior version when the current version fails a gate or '
                     'regresses in measured similarity (contract v9 §5.4/§6)'),
            'note': 'record only; this gate does not modify files or restore assets',
        }
    return {
        'available': best is not None,
        'best_version': ({'asset_version': best['asset_version'],
                          'asset_hash': best['asset_hash'],
                          'stage': best['stage'],
                          'similarity': best['similarity'],
                          'best_checkpoint': best['best_checkpoint']}
                         if best else None),
        'current_is_best': is_current_best,
        'should_rollback': bool(should_rollback and best is not None and not is_current_best),
        'regression': bool(regression),
        'reasons': rollback_reasons,
        'record': record,
        'history_count': len(rows),
    }


def _next_stage(stage):
    index = STAGE_INDEX[stage]
    return STAGES[index + 1] if index + 1 < len(STAGES) else None


def asset_stage_gate(asset, stage=None, tech_readings=None, review_records=None,
                     user_records=None, *, reviews=None, artifact_root=None,
                     expected=None, version_history=None, evaluated_at=None,
                     similarity_tolerance=0.0):
    """Evaluate one stage transition and return the three-column gate result.

    ``stage`` is the requested target stage.  ``review_records`` and ``reviews``
    are aliases accepting a review_report.v1 record, a list of reports, or an
    object with ``reports``/``records``.
    """
    if review_records is None:
        review_records = reviews
    elif reviews is not None and reviews != review_records:
        raise GateError('pass either review_records or reviews, not both')
    require(_is_number(similarity_tolerance) and similarity_tolerance >= 0,
            'similarity_tolerance must be a non-negative number')
    normalized_asset = _normalize_asset(asset)
    evaluated_at = _parse_iso(evaluated_at or _now_iso(), 'evaluated_at')
    asset_hash = normalized_asset['asset_hash']
    asset_version = normalized_asset['asset_version']

    raw_stage = normalized_asset['stage']
    if raw_stage in SIDE_STAGES:
        base_stage = normalized_asset.get('resume_stage', normalized_asset.get('failed_stage'))
        require(base_stage in STAGES, 'asset.resume_stage is required for blocked/rejected stage')
    else:
        base_stage = raw_stage
    if stage is None:
        stage = _next_stage(base_stage)
    if stage is not None:
        require(stage in STAGES, f'requested stage must be one of {STAGES}')
    requested_stage = stage
    if expected is not None:
        require(isinstance(expected, dict), 'expected must be an object')
        for key in ('pack_sha256', 'sheet_sha256'):
            if expected.get(key) is not None:
                require(_is_sha(expected[key]), f'expected.{key} must be a 64-hex sha256')
        if 'asset_hash' in expected and expected['asset_hash'] is not None:
            require(expected['asset_hash'] == asset_hash,
                    'expected.asset_hash does not match asset.asset_hash')
        if 'asset_version' in expected and expected['asset_version'] is not None:
            require(expected['asset_version'] == asset_version,
                    'expected.asset_version does not match asset.asset_version')
    if artifact_root is not None:
        root = Path(artifact_root)
        require(root.is_dir(), f'artifact_root is not a directory: {artifact_root}')

    invalidations = _Invalidations()
    tech_detail, _ = _evaluate_tech(tech_readings, normalized_asset, artifact_root, invalidations)
    visual_detail = _evaluate_visual(review_records, normalized_asset, expected,
                                     tech_detail['status'], invalidations)
    user_detail = _evaluate_user(user_records, normalized_asset, visual_detail, invalidations)
    columns = {'tech': tech_detail, 'visual': visual_detail, 'user': user_detail}
    statuses = {name: columns[name]['status'] for name in ('tech', 'visual', 'user')}

    if requested_stage is None:
        decision = 'hold'
        allowed = False
        stage_after = raw_stage
        reasons = ['already_user_accepted']
    elif requested_stage == base_stage:
        decision = 'hold'
        allowed = False
        stage_after = raw_stage
        reasons = ['requested_stage_equals_current']
    elif STAGE_INDEX[requested_stage] < STAGE_INDEX[base_stage]:
        decision = 'blocked'
        allowed = False
        stage_after = raw_stage
        reasons = [f'stage_regression_not_allowed:{base_stage}->{requested_stage}']
    elif STAGE_INDEX[requested_stage] > STAGE_INDEX[base_stage] + 1:
        decision = 'blocked'
        allowed = False
        stage_after = raw_stage
        reasons = [f'stage_skip_not_allowed:{base_stage}->{requested_stage}']
    else:
        reasons = []
        decision = 'advance'
        allowed = True
        if requested_stage == 'candidate':
            reasons.append('asset_record_valid_candidate')
        elif requested_stage == 'tech-pass':
            if tech_detail['status'] == 'pass':
                reasons.append('tech_gate_pass')
            else:
                allowed = False
                decision = 'rejected' if tech_detail['status'] == 'fail' else 'blocked'
                reasons.append(f'tech_gate_{tech_detail["status"]}')
        elif requested_stage == 'visual-pass':
            if tech_detail['status'] != 'pass':
                allowed = False
                decision = 'rejected' if tech_detail['status'] == 'fail' else 'blocked'
                reasons.append(f'prerequisite_tech_not_pass:{tech_detail["status"]}')
            elif visual_detail['status'] == 'pass':
                reasons.append('visual_gate_pass')
            else:
                allowed = False
                decision = 'rejected' if visual_detail['status'] == 'fail' else 'blocked'
                reasons.append(f'visual_gate_{visual_detail["status"]}')
        elif requested_stage == 'user-accepted':
            if tech_detail['status'] != 'pass':
                allowed = False
                decision = 'rejected' if tech_detail['status'] == 'fail' else 'blocked'
                reasons.append(f'prerequisite_tech_not_pass:{tech_detail["status"]}')
            elif visual_detail['status'] != 'pass':
                allowed = False
                decision = 'rejected' if visual_detail['status'] == 'fail' else 'blocked'
                reasons.append(f'prerequisite_visual_not_pass:{visual_detail["status"]}')
            elif user_detail['status'] == 'accepted':
                reasons.append('user_verbatim_record_accepted')
            elif user_detail['status'] == 'rejected':
                allowed = False
                decision = 'rejected'
                reasons.append('user_rejected')
            else:
                allowed = False
                decision = 'blocked'
                reasons.append(f'user_gate_{user_detail["status"]}')
        stage_after = requested_stage if allowed else raw_stage
    for name in ('tech', 'visual', 'user'):
        for reason in columns[name]['reasons']:
            if reason not in reasons:
                reasons.append(f'{name}:{reason}')

    # Highest stage fully supported by current evidence, independent of the request.
    evidence_stage = 'candidate'
    if tech_detail['status'] == 'pass':
        evidence_stage = 'tech-pass'
        if visual_detail['status'] == 'pass':
            evidence_stage = 'visual-pass'
            if user_detail['status'] == 'accepted':
                evidence_stage = 'user-accepted'

    rollback = _build_rollback(version_history, normalized_asset, decision, allowed, reasons,
                               evaluated_at, similarity_tolerance)
    if rollback is not None and rollback.get('regression') and allowed:
        reasons.append('rollback_recommended:similarity_regressed')

    input_digest = record_sha256({
        'asset': normalized_asset,
        'stage': requested_stage,
        'tech': tech_readings,
        'reviews': review_records,
        'user_records': user_records,
        'expected': expected,
        'version_history': version_history,
    })
    result = {
        'schema': SCHEMA,
        'tool_version': TOOL_VERSION,
        'tool_sha256': sha256_bytes(Path(__file__).read_bytes()),
        'evaluated_at': evaluated_at,
        'asset': normalized_asset,
        'current_stage': raw_stage,
        'base_stage': base_stage,
        'requested_stage': requested_stage,
        'decision': decision,
        'allowed': allowed,
        'stage_after': stage_after,
        'evidence_stage': evidence_stage,
        'status': statuses,
        'tech': statuses['tech'],
        'visual': statuses['visual'],
        'user': statuses['user'],
        'columns': columns,
        'invalidates': invalidations.as_list(),
        'reasons': reasons,
        'rollback': rollback,
        'input_sha256': input_digest,
        'rules': {
            'stage_order': list(STAGES),
            'blocking_reading_statuses': ['fail', 'partial', 'unknown', 'missing',
                                          'not_run', 'error', 'invalidated'],
            'user_acceptance': 'explicit user_record.v1 with source=user_verbatim only',
        },
    }
    return result


evaluate_gate = asset_stage_gate
stage_gate = asset_stage_gate


def gate_from_input(obj, artifact_root=None, evaluated_at=None):
    """Run the gate from a gate_input.v1 JSON object."""
    require(isinstance(obj, dict), 'gate input must be a JSON object')
    schema = obj.get('schema')
    if schema is not None:
        require(schema == INPUT_SCHEMA, f'gate input schema must be {INPUT_SCHEMA}')
    require('asset' in obj, 'gate input requires "asset"')
    stage = obj.get('stage', obj.get('requested_stage'))
    tech = obj.get('tech', obj.get('tech_readings'))
    reviews = obj.get('reviews', obj.get('review_records', obj.get('review_reports')))
    users = obj.get('user_records', obj.get('users'))
    expected = obj.get('expected')
    history = obj.get('version_history')
    if artifact_root is None and obj.get('artifact_root'):
        artifact_root = obj['artifact_root']
    return asset_stage_gate(obj['asset'], stage, tech, reviews, users,
                            artifact_root=artifact_root, expected=expected,
                            version_history=history, evaluated_at=evaluated_at)


def _print_json(obj):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    print(_pretty(obj))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    p_eval = sub.add_parser('evaluate', help='evaluate one asset stage transition')
    p_eval.add_argument('--input', required=True, help='gate_input.v1 JSON file')
    p_eval.add_argument('--artifact-root', default=None)
    p_eval.add_argument('--expected', default=None, help='optional expected.json')
    p_eval.add_argument('--out', default=None, help='write result JSON here')
    p_eval.add_argument('--rollback-out', default=None,
                        help='write rollback record JSON here when present')
    p_eval.add_argument('--at', default=None, help='override evaluated_at ISO timestamp')
    args = parser.parse_args(argv)
    try:
        if args.command != 'evaluate':
            raise GateError(f'unknown command: {args.command}')
        payload = json.loads(Path(args.input).read_text(encoding='utf-8'))
        require(isinstance(payload, dict), 'gate input must be a JSON object')
        if args.expected:
            expected = json.loads(Path(args.expected).read_text(encoding='utf-8'))
            existing = payload.get('expected')
            if isinstance(existing, dict):
                expected = {**existing, **expected}
            payload['expected'] = expected
        if args.artifact_root:
            payload['artifact_root'] = args.artifact_root
        result = gate_from_input(payload, evaluated_at=args.at)
        if args.out:
            _write_json(args.out, result)
        if args.rollback_out and result.get('rollback') and result['rollback'].get('record'):
            _write_json(args.rollback_out, result['rollback']['record'])
        _print_json(result)
        return 0 if result['allowed'] or result['decision'] == 'hold' else 2
    except (GateError, OSError, KeyError, TypeError, ValueError,
            json.JSONDecodeError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

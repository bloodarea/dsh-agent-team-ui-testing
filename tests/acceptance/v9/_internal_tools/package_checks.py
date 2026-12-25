"""V9 internal asset_manifest.v1 / review_pack.v1 integrity checks.

Checks that the evidence packages agree on the fixed conditions required by
contract v9 (§5.1, §5.3 item 7, §6 artifacts):

  * asset_manifest.v1: identity, parent revision, input reference hashes,
    tool/plugin version, model, seed, effective parameters, resource record,
    legal step sequence (draft -> candidate -> tech-pass -> visual-pass ->
    user-accepted, rejected/blocked side states), per-step asset hash binding,
    artifact file hashes, and invalidated-artifact bookkeeping.
  * review_pack.v1: delegates structural/image validation to
    ``review_pack.validate_pack`` and adds fixed-camera / fixed-seed / version /
    asset-hash binding checks, optional camera_registry.v1 matching, and
    cross-package hash binding to asset_manifest.v1, review_report.v1 and the
    blind panel directory (panel.json / sheet.json / submissions).

``fetch``/``check`` functions return a ``package_checks.v1`` report; the CLI
exits 0 when ok, 2 on integrity failure, 1 on usage/input error.
No Blender, GPU, network or UI automation.  Run with ``python -B``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path

SCHEMA = 'package_checks.v1'
MANIFEST_SCHEMA = 'asset_manifest.v1'
REGISTRY_SCHEMA = 'camera_registry.v1'
TOOL_VERSION = '1.0'

STAGES = ('draft', 'candidate', 'tech-pass', 'visual-pass', 'user-accepted')
SIDE_STAGES = ('blocked', 'rejected')
STAGE_INDEX = {name: i for i, name in enumerate(STAGES)}
ALL_STEP_STAGES = STAGES + SIDE_STAGES

SHA_RE = re.compile(r'^[0-9a-f]{64}$')
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$')


class PackageError(ValueError):
    """Usage/input error; CLI maps it to exit code 1."""


def require(condition, message):
    if not condition:
        raise PackageError(message)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def _is_sha(value):
    return isinstance(value, str) and bool(SHA_RE.fullmatch(value))


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _parse_iso_ok(value):
    if not isinstance(value, str) or not value.strip():
        return False
    text = value[:-1] + '+00:00' if value.endswith('Z') else value
    try:
        datetime.fromisoformat(text)
        return True
    except ValueError:
        return False


def _pretty(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)


def _write_json(path, obj):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((_pretty(obj) + '\n').encode('utf-8'))


def _load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _check(cid, errors, details=None):
    return {'id': cid, 'ok': not errors, 'errors': list(errors), 'details': details or {}}


def _report(check_name, checks, summary=None, warnings=None):
    errors = []
    for check in checks:
        for error in check.get('errors', []):
            errors.append(f'{check["id"]}: {error}')
    return {
        'schema': SCHEMA,
        'check': check_name,
        'tool_version': TOOL_VERSION,
        'tool_sha256': sha256_bytes(Path(__file__).read_bytes()),
        'ok': not errors,
        'errors': errors,
        'warnings': list(warnings or []),
        'checks': checks,
        'summary': summary or {},
    }


def _review_pack_module():
    here = Path(__file__).resolve().parent
    if str(here) not in sys.path:
        sys.path.insert(0, str(here))
    import review_pack  # noqa: PLC0415  (local import keeps tests/acceptance/v9/_internal_tools standalone)
    return review_pack


def _resolve_rel(root, rel):
    if rel is None:
        return None, 'missing path'
    path = Path(rel)
    if path.is_absolute():
        return None, 'path must be relative to root'
    resolved = (Path(root).resolve() / path).resolve()
    if not resolved.is_relative_to(Path(root).resolve()):
        return None, 'path escapes root'
    return resolved, None


def _validate_artifact_file(root, rel_path, sha, label, errors):
    resolved, error = _resolve_rel(root, rel_path)
    if error:
        errors.append(f'{label}: {error}')
        return None
    if not resolved.is_file():
        errors.append(f'{label}: file not found: {rel_path}')
        return None
    actual = sha256_bytes(resolved.read_bytes())
    if actual != sha:
        errors.append(f'{label}: sha256 mismatch for {rel_path}: declared {sha} actual {actual}')
        return None
    return actual


def check_asset_manifest(manifest, root=None, review_pack=None):
    """Validate an asset_manifest.v1 document and optionally bind a review pack."""
    checks = []
    if not isinstance(manifest, dict):
        return _report('asset_manifest', [_check('identity', ['manifest must be a JSON object'])])

    identity_errors = []
    if manifest.get('schema') != MANIFEST_SCHEMA:
        identity_errors.append(f'schema must be {MANIFEST_SCHEMA}')
    asset_id = manifest.get('asset_id')
    if not isinstance(asset_id, str) or not asset_id.strip():
        identity_errors.append('asset_id is required')
    for key in ('target_id', 'branch', 'asset_version', 'asset_hash', 'tool_version'):
        if key not in manifest:
            identity_errors.append(f'{key} is required')
    if 'branch' in manifest and manifest.get('branch') not in ('character', 'scene'):
        identity_errors.append('branch must be character or scene')
    if 'asset_version' in manifest:
        if not isinstance(manifest['asset_version'], str) or not manifest['asset_version'].strip():
            identity_errors.append('asset_version must be a non-empty string')
    if 'asset_hash' in manifest and not _is_sha(manifest['asset_hash']):
        identity_errors.append('asset_hash must be a 64-hex sha256')
    if 'tool_version' in manifest:
        if not isinstance(manifest['tool_version'], str) or not manifest['tool_version'].strip():
            identity_errors.append('tool_version must be a non-empty string')
    if 'plugin_version' in manifest and manifest['plugin_version'] is not None:
        if not isinstance(manifest['plugin_version'], str) or not manifest['plugin_version'].strip():
            identity_errors.append('plugin_version must be a non-empty string')
    if 'created_at' in manifest and manifest['created_at'] is not None:
        if not _parse_iso_ok(manifest['created_at']):
            identity_errors.append('created_at must be an ISO-8601 timestamp')
    parent_version = manifest.get('parent_version')
    parent_hash = manifest.get('parent_asset_hash')
    if (parent_version is None) != (parent_hash is None):
        identity_errors.append('parent_version and parent_asset_hash must be provided together')
    if parent_version is not None:
        if not isinstance(parent_version, str) or not parent_version.strip():
            identity_errors.append('parent_version must be a non-empty string')
        elif parent_version == manifest.get('asset_version'):
            identity_errors.append('parent_version must differ from asset_version')
    if parent_hash is not None:
        if not _is_sha(parent_hash):
            identity_errors.append('parent_asset_hash must be a 64-hex sha256')
        elif parent_hash == manifest.get('asset_hash'):
            identity_errors.append('parent_asset_hash must differ from asset_hash')
    model = manifest.get('model')
    if isinstance(model, str):
        if not model.strip():
            identity_errors.append('model must be non-empty')
    elif isinstance(model, dict):
        if not isinstance(model.get('name'), str) or not model['name'].strip():
            identity_errors.append('model.name is required')
    else:
        identity_errors.append('model is required (string or object with name)')
    checks.append(_check('identity', identity_errors, {
        'asset_id': asset_id, 'asset_version': manifest.get('asset_version'),
        'asset_hash': manifest.get('asset_hash'), 'branch': manifest.get('branch'),
    }))

    seed_errors = []
    seed = manifest.get('seed')
    if not _is_int(seed) or seed < 0:
        seed_errors.append('seed must be a non-negative integer')
    effective = manifest.get('effective_params')
    if not isinstance(effective, dict) or not effective:
        seed_errors.append('effective_params must be a non-empty object')
    checks.append(_check('seed_and_params', seed_errors, {'seed': seed}))

    ref_errors = []
    references = manifest.get('references')
    input_line = manifest.get('input_line', 'reference')
    if input_line not in ('reference', 'text'):
        ref_errors.append('input_line must be reference or text')
    if not isinstance(references, list):
        ref_errors.append('references must be a list')
    else:
        if input_line == 'reference' and not references:
            ref_errors.append('reference-driven manifests require at least one reference hash')
        ref_ids = set()
        for index, row in enumerate(references):
            if not isinstance(row, dict):
                ref_errors.append(f'references[{index}] must be an object')
                continue
            rid = row.get('id')
            if not isinstance(rid, str) or not rid.strip():
                ref_errors.append(f'references[{index}].id is required')
            elif rid in ref_ids:
                ref_errors.append(f'duplicate reference id: {rid}')
            else:
                ref_ids.add(rid)
            if not _is_sha(row.get('sha256')):
                ref_errors.append(f'references[{index}].sha256 must be a 64-hex sha256')
    checks.append(_check('references', ref_errors, {'count': len(references) if isinstance(references, list) else None,
                                                    'input_line': input_line}))

    resource_errors = []
    resources = manifest.get('resources')
    if not isinstance(resources, dict):
        resource_errors.append('resources must be an object (GPU/time record)')
    else:
        if not _is_number(resources.get('elapsed_s')) or resources.get('elapsed_s') < 0:
            resource_errors.append('resources.elapsed_s must be a non-negative number')
        gpu_present = any(key in resources for key in ('gpu_used', 'gpu_peak_mb', 'gpu'))
        if not gpu_present:
            resource_errors.append('resources must record gpu_used / gpu_peak_mb / gpu')
        if resources.get('gpu_used') is True:
            if not _is_number(resources.get('gpu_peak_mb')) or resources.get('gpu_peak_mb') < 0:
                resource_errors.append('resources.gpu_peak_mb is required when gpu_used is true')
        if 'gpu_peak_mb' in resources and resources['gpu_peak_mb'] is not None:
            if not _is_number(resources['gpu_peak_mb']) or resources['gpu_peak_mb'] < 0:
                resource_errors.append('resources.gpu_peak_mb must be a non-negative number')
    checks.append(_check('resources', resource_errors))

    artifact_errors = []
    artifact_ids = {}
    artifacts = manifest.get('artifacts')
    if not isinstance(artifacts, list) or not artifacts:
        artifact_errors.append('artifacts must be a non-empty list')
        artifacts = []
    for index, art in enumerate(artifacts):
        if not isinstance(art, dict):
            artifact_errors.append(f'artifacts[{index}] must be an object')
            continue
        aid = art.get('id')
        if not isinstance(aid, str) or not aid.strip():
            artifact_errors.append(f'artifacts[{index}].id is required')
            continue
        if aid in artifact_ids:
            artifact_errors.append(f'duplicate artifact id: {aid}')
        artifact_ids[aid] = art
        if not _is_sha(art.get('sha256')):
            artifact_errors.append(f'artifact {aid}: sha256 must be a 64-hex sha256')
            continue
        if 'asset_hash' in art and art['asset_hash'] is not None and art['asset_hash'] != manifest.get('asset_hash'):
            artifact_errors.append(f'artifact {aid}: asset_hash does not match manifest')
        _validate_artifact_file(root, art.get('path'), art['sha256'], f'artifact {aid}', artifact_errors)
    checks.append(_check('artifacts', artifact_errors, {'count': len(artifacts), 'ids': sorted(artifact_ids)}))

    invalidation_errors = []
    invalidated = manifest.get('invalidated_artifacts', [])
    invalidated_ids = set()
    if not isinstance(invalidated, list):
        invalidation_errors.append('invalidated_artifacts must be a list')
        invalidated = []
    for index, row in enumerate(invalidated):
        if not isinstance(row, dict):
            invalidation_errors.append(f'invalidated_artifacts[{index}] must be an object')
            continue
        aid = row.get('artifact_id')
        if not isinstance(aid, str) or not aid.strip():
            invalidation_errors.append(f'invalidated_artifacts[{index}].artifact_id is required')
            continue
        if aid in invalidated_ids:
            invalidation_errors.append(f'duplicate invalidated artifact_id: {aid}')
        invalidated_ids.add(aid)
        if not _is_sha(row.get('sha256')):
            invalidation_errors.append(f'invalidated artifact {aid}: sha256 must be a 64-hex sha256')
        if not isinstance(row.get('reason'), str) or not row['reason'].strip():
            invalidation_errors.append(f'invalidated artifact {aid}: reason is required')
        if 'invalidated_at' in row and row['invalidated_at'] is not None:
            if not _parse_iso_ok(row['invalidated_at']):
                invalidation_errors.append(f'invalidated artifact {aid}: invalidated_at must be ISO-8601')
        if aid in artifact_ids:
            invalidation_errors.append(f'invalidated artifact {aid} is still listed in artifacts')
        if row.get('path'):
            _validate_artifact_file(root, row['path'], row.get('sha256'),
                                    f'invalidated artifact {aid}', invalidation_errors)
    checks.append(_check('invalidated_artifacts', invalidation_errors,
                         {'count': len(invalidated), 'ids': sorted(invalidated_ids)}))

    step_errors = []
    steps = manifest.get('steps')
    if not isinstance(steps, list) or not steps:
        step_errors.append('steps must be a non-empty list')
        steps = []
    current_main = -1
    prev_side = False
    step_rows = []
    seen_seq = set()
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            step_errors.append(f'steps[{index}] must be an object')
            continue
        seq = step.get('seq')
        if not _is_int(seq) or seq < 1:
            step_errors.append(f'steps[{index}].seq must be a positive integer')
        elif seq in seen_seq:
            step_errors.append(f'duplicate step seq: {seq}')
        else:
            seen_seq.add(seq)
        stage = step.get('stage')
        if stage not in ALL_STEP_STAGES:
            step_errors.append(f'steps[{index}].stage is invalid: {stage!r}')
            continue
        if stage in SIDE_STAGES:
            if current_main < 0:
                step_errors.append(f'steps[{index}]: {stage} before any main stage')
            prev_side = True
        else:
            idx = STAGE_INDEX[stage]
            if current_main < 0:
                if idx != 0:
                    step_errors.append(f'steps[{index}]: first main stage must be draft, got {stage}')
            elif idx == current_main:
                if not prev_side:
                    step_errors.append(f'steps[{index}]: duplicate stage {stage} without blocked/rejected')
            elif idx == current_main + 1:
                pass
            else:
                step_errors.append(f'steps[{index}]: illegal stage transition '
                                   f'{STAGES[current_main]} -> {stage}')
            if idx > current_main:
                current_main = idx
            prev_side = False
        if step.get('asset_hash') != manifest.get('asset_hash'):
            step_errors.append(f'steps[{index}].asset_hash does not match manifest asset_hash')
        if step.get('asset_version') != manifest.get('asset_version'):
            step_errors.append(f'steps[{index}].asset_version does not match manifest asset_version')
        if not _parse_iso_ok(step.get('at')):
            step_errors.append(f'steps[{index}].at must be an ISO-8601 timestamp')
        evidence = step.get('evidence', [])
        if not isinstance(evidence, list):
            step_errors.append(f'steps[{index}].evidence must be a list')
            evidence = []
        if stage in ('tech-pass', 'visual-pass', 'user-accepted') and not evidence:
            step_errors.append(f'steps[{index}]: {stage} requires at least one evidence entry')
        for e_index, item in enumerate(evidence):
            if not isinstance(item, dict):
                step_errors.append(f'steps[{index}].evidence[{e_index}] must be an object')
                continue
            eid = item.get('id')
            if not isinstance(eid, str) or not eid.strip():
                step_errors.append(f'steps[{index}].evidence[{e_index}].id is required')
            elif artifact_ids and eid not in artifact_ids:
                step_errors.append(f'steps[{index}].evidence[{e_index}]: unknown artifact id {eid}')
            elif eid in invalidated_ids:
                step_errors.append(f'steps[{index}].evidence[{e_index}] references invalidated artifact {eid}')
            if not _is_sha(item.get('sha256')):
                step_errors.append(f'steps[{index}].evidence[{e_index}].sha256 is invalid')
            elif eid in artifact_ids and artifact_ids[eid].get('sha256') != item.get('sha256'):
                step_errors.append(f'steps[{index}].evidence[{e_index}]: sha256 differs from artifact {eid}')
        if stage == 'visual-pass':
            if not _is_sha(step.get('review_report_sha256')):
                step_errors.append(f'steps[{index}]: visual-pass requires review_report_sha256')
        if stage == 'user-accepted':
            if not _is_sha(step.get('user_record_sha256')):
                step_errors.append(f'steps[{index}]: user-accepted requires user_record_sha256')
        if stage == 'user-accepted' and index != len(steps) - 1:
            step_errors.append(f'steps[{index}]: user-accepted must be the last step')
        step_rows.append({'seq': seq, 'stage': stage})
    checks.append(_check('steps', step_errors, {'steps': step_rows}))

    cross_errors = []
    if review_pack is not None:
        if not isinstance(review_pack, dict):
            cross_errors.append('review_pack must be an object')
        else:
            if review_pack.get('asset_hash') != manifest.get('asset_hash'):
                cross_errors.append('review_pack.asset_hash does not match manifest.asset_hash')
            if review_pack.get('asset_version') != manifest.get('asset_version'):
                cross_errors.append('review_pack.asset_version does not match manifest.asset_version')
            if review_pack.get('branch') != manifest.get('branch'):
                cross_errors.append('review_pack.branch does not match manifest.branch')
            if manifest.get('target_id') is not None and review_pack.get('target_id') != manifest.get('target_id'):
                cross_errors.append('review_pack.target_id does not match manifest.target_id')
            render = review_pack.get('render') if isinstance(review_pack.get('render'), dict) else {}
            if render.get('seed') != manifest.get('seed'):
                cross_errors.append('review_pack.render.seed does not match manifest.seed')
    checks.append(_check('review_pack_binding', cross_errors))

    summary = {
        'asset_id': manifest.get('asset_id'),
        'target_id': manifest.get('target_id'),
        'asset_version': manifest.get('asset_version'),
        'asset_hash': manifest.get('asset_hash'),
        'branch': manifest.get('branch'),
        'seed': manifest.get('seed'),
        'steps': len(steps),
        'artifacts': len(artifacts),
        'invalidated_artifacts': len(invalidated),
        'root_verified': root is not None,
    }
    return _report('asset_manifest', checks, summary)


def _camera_close(a, b, tolerance):
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    for field in ('location', 'rotation'):
        va, vb = a.get(field), b.get(field)
        if not (isinstance(va, list) and isinstance(vb, list) and len(va) == 3 and len(vb) == 3):
            return False
        for x, y in zip(va, vb):
            if not (_is_number(x) and _is_number(y)) or abs(float(x) - float(y)) > tolerance:
                return False
    if not (_is_number(a.get('lens_mm')) and _is_number(b.get('lens_mm'))):
        return False
    return abs(float(a['lens_mm']) - float(b['lens_mm'])) <= tolerance


def _deep_equal(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_deep_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_deep_equal(x, y) for x, y in zip(a, b))
    return a == b


def check_review_pack(root, pack_path, expected=None, camera_registry=None,
                      manifest=None, review_report=None, panel_dir=None):
    """Validate review_pack.v1 plus fixed camera/seed/version/hash binding."""
    root = Path(root)
    require(root.is_dir(), f'root is not a directory: {root}')
    expected = expected or {}
    require(isinstance(expected, dict), 'expected must be an object')
    if isinstance(camera_registry, (str, Path)):
        camera_registry = _load_json(camera_registry)
    if isinstance(manifest, (str, Path)):
        manifest = _load_json(manifest)
    if isinstance(review_report, (str, Path)):
        report_path = Path(review_report)
        if not report_path.is_absolute():
            report_path = root / report_path
        review_report = _load_json(report_path)
    review_pack = _review_pack_module()
    checks = []
    try:
        validated = review_pack.validate_pack(root, pack_path)
    except Exception as exc:  # ReviewError / OSError / JSON errors are evidence failures
        checks.append(_check('review_pack_validation', [str(exc)]))
        return _report('review_pack', checks)
    summary = validated['summary']
    pack = validated['pack']
    pack_sha = validated['pack_sha256']
    checks.append(_check('review_pack_validation', [], {
        'pack_sha256': pack_sha,
        'image_count': summary['image_count'],
        'classes': summary['classes'],
        'asset_hash': summary['asset_hash'],
        'asset_version': summary['asset_version'],
        'target_id': summary['target_id'],
        'branch': summary['branch'],
        'seed': pack['render'].get('seed'),
    }))

    expected_errors = []
    if expected.get('pack_sha256') is not None and expected['pack_sha256'] != pack_sha:
        expected_errors.append('pack sha256 does not match expected.pack_sha256')
    if expected.get('asset_hash') is not None and expected['asset_hash'] != summary['asset_hash']:
        expected_errors.append('pack asset_hash does not match expected.asset_hash')
    if expected.get('asset_version') is not None and expected['asset_version'] != summary['asset_version']:
        expected_errors.append('pack asset_version does not match expected.asset_version')
    if expected.get('target_id') is not None and expected['target_id'] != summary['target_id']:
        expected_errors.append('pack target_id does not match expected.target_id')
    if expected.get('branch') is not None and expected['branch'] != summary['branch']:
        expected_errors.append('pack branch does not match expected.branch')
    if expected.get('seed') is not None and expected['seed'] != pack['render'].get('seed'):
        expected_errors.append('pack render.seed does not match expected.seed')
    checks.append(_check('expected_binding', expected_errors))

    seed_errors = []
    render = pack['render']
    for class_id, entry in sorted(pack['images'].items()):
        if 'seed' in entry and entry['seed'] != render.get('seed'):
            seed_errors.append(f'images.{class_id}.seed differs from render.seed')
        if 'render' in entry and isinstance(entry['render'], dict):
            for key, value in entry['render'].items():
                if key in render and not _deep_equal(value, render[key]):
                    seed_errors.append(f'images.{class_id}.render.{key} differs from pack.render.{key}')
    if isinstance(manifest, dict):
        if manifest.get('seed') != render.get('seed'):
            seed_errors.append('manifest.seed does not match pack.render.seed')
    if camera_registry is not None:
        if not isinstance(camera_registry, dict):
            seed_errors.append('camera_registry must be an object')
        else:
            reg = camera_registry
            if reg.get('schema') != REGISTRY_SCHEMA:
                seed_errors.append(f'camera_registry.schema must be {REGISTRY_SCHEMA}')
            reg_render = reg.get('render')
            if not isinstance(reg_render, dict):
                seed_errors.append('camera_registry.render must be an object')
            else:
                for key in ('engine', 'resolution', 'samples', 'seed', 'lighting'):
                    if key not in reg_render:
                        seed_errors.append(f'camera_registry.render.{key} is required')
                    elif not _deep_equal(reg_render[key], render.get(key)):
                        seed_errors.append(f'fixed render setting differs: {key}')
            if reg.get('target_id') is not None and reg.get('target_id') != summary['target_id']:
                seed_errors.append('camera_registry.target_id does not match pack')
            if reg.get('branch') is not None and reg.get('branch') != summary['branch']:
                seed_errors.append('camera_registry.branch does not match pack')
    checks.append(_check('fixed_seed', seed_errors, {'seed': render.get('seed')}))

    camera_errors = []
    tolerance = expected.get('camera_tolerance', 1e-6)
    if not _is_number(tolerance) or tolerance < 0:
        camera_errors.append('expected.camera_tolerance must be a non-negative number')
        tolerance = 1e-6
    if camera_registry is not None and isinstance(camera_registry, dict):
        reg_cameras = camera_registry.get('cameras')
        if not isinstance(reg_cameras, dict) or not reg_cameras:
            camera_errors.append('camera_registry.cameras must be a non-empty object')
        else:
            for class_id, entry in sorted(pack['images'].items()):
                fixed = reg_cameras.get(class_id)
                if fixed is None:
                    camera_errors.append(f'camera_registry lacks fixed camera for class {class_id}')
                elif not _camera_close(entry['camera'], fixed, float(tolerance)):
                    camera_errors.append(f'camera drift for class {class_id}: '
                                         f'pack camera differs from fixed camera registry')
    checks.append(_check('fixed_camera', camera_errors, {
        'registry': camera_registry is not None,
        'tolerance': tolerance,
    }))

    manifest_errors = []
    if isinstance(manifest, dict):
        if manifest.get('asset_hash') != summary['asset_hash']:
            manifest_errors.append('manifest.asset_hash does not match pack.asset_hash')
        if manifest.get('asset_version') != summary['asset_version']:
            manifest_errors.append('manifest.asset_version does not match pack.asset_version')
        if manifest.get('branch') != summary['branch']:
            manifest_errors.append('manifest.branch does not match pack.branch')
        if manifest.get('target_id') is not None and manifest.get('target_id') != summary['target_id']:
            manifest_errors.append('manifest.target_id does not match pack.target_id')
        if manifest.get('seed') != render.get('seed'):
            manifest_errors.append('manifest.seed does not match pack.render.seed')
    checks.append(_check('manifest_binding', manifest_errors))

    report_errors = []
    panel_errors = []
    report = None
    if review_report is not None:
        if not isinstance(review_report, dict):
            report_errors.append('review_report must be an object')
        else:
            report = review_report
            if report.get('asset_hash') != summary['asset_hash']:
                report_errors.append('report.asset_hash does not match pack.asset_hash')
            if report.get('asset_version') != summary['asset_version']:
                report_errors.append('report.asset_version does not match pack.asset_version')
            if report.get('target_id') != summary['target_id']:
                report_errors.append('report.target_id does not match pack.target_id')
            if report.get('branch') != summary['branch']:
                report_errors.append('report.branch does not match pack.branch')
            if report.get('pack_sha256') != pack_sha:
                report_errors.append('report.pack_sha256 does not match actual review_pack.json sha256')
            if not _is_sha(report.get('sheet_sha256')):
                report_errors.append('report.sheet_sha256 is missing or invalid')
    checks.append(_check('report_binding', report_errors))

    if panel_dir is not None:
        try:
            panel_path = Path(panel_dir)
            if not panel_path.is_absolute():
                panel_path = root / panel_path
            panel_file = panel_path / 'panel.json'
            sheet_file = panel_path / 'sheet.json'
            if not panel_file.is_file() or not sheet_file.is_file():
                panel_errors.append('panel directory lacks panel.json/sheet.json')
            else:
                panel_bytes = panel_file.read_bytes()
                sheet_bytes = sheet_file.read_bytes()
                panel = json.loads(panel_bytes.decode('utf-8'))
                sheet = json.loads(sheet_bytes.decode('utf-8'))
                if sha256_bytes(sheet_bytes) != panel.get('sheet_sha256'):
                    panel_errors.append('sheet.json hash does not match panel.sheet_sha256')
                if panel.get('schema') != 'review_panel.v1':
                    panel_errors.append('panel.schema must be review_panel.v1')
                if sheet.get('schema') != 'blind_review_sheet.v1':
                    panel_errors.append('sheet.schema must be blind_review_sheet.v1')
                if sheet.get('sheet_id') != panel.get('sheet_id'):
                    panel_errors.append('sheet_id mismatch between panel and sheet')
                if panel.get('asset_hash') != summary['asset_hash']:
                    panel_errors.append('panel.asset_hash does not match pack.asset_hash')
                if panel.get('pack_sha256') != pack_sha:
                    panel_errors.append('panel.pack_sha256 does not match actual review_pack.json sha256')
                if panel.get('asset_version') != summary['asset_version']:
                    panel_errors.append('panel.asset_version does not match pack.asset_version')
                if report is not None:
                    if report.get('panel_id') != panel.get('panel_id'):
                        panel_errors.append('report.panel_id does not match panel.panel_id')
                    if report.get('sheet_id') != panel.get('sheet_id'):
                        panel_errors.append('report.sheet_id does not match panel.sheet_id')
                    if report.get('sheet_sha256') != panel.get('sheet_sha256'):
                        panel_errors.append('report.sheet_sha256 does not match panel.sheet_sha256')
                submissions_sha = report.get('submissions_sha256') if isinstance(report, dict) else None
                if isinstance(submissions_sha, dict):
                    sub_dir = panel_path / 'submissions'
                    for reviewer_id, expected_sha in sorted(submissions_sha.items()):
                        if reviewer_id not in panel.get('reviewers', {}):
                            panel_errors.append(f'report submission reviewer not in panel: {reviewer_id}')
                        sub_file = sub_dir / f'{reviewer_id}.json'
                        if not sub_file.is_file():
                            panel_errors.append(f'missing submission file: {reviewer_id}.json')
                        elif sha256_bytes(sub_file.read_bytes()) != expected_sha:
                            panel_errors.append(f'submission hash mismatch for reviewer {reviewer_id}')
                    if isinstance(report.get('reviewer_count'), int):
                        if report['reviewer_count'] != len(submissions_sha):
                            panel_errors.append('report.reviewer_count does not match submissions_sha256')
        except Exception as exc:
            panel_errors.append(f'panel check failed: {exc}')
    checks.append(_check('panel_binding', panel_errors))

    out_summary = {
        'pack_sha256': pack_sha,
        'asset_hash': summary['asset_hash'],
        'asset_version': summary['asset_version'],
        'target_id': summary['target_id'],
        'branch': summary['branch'],
        'image_count': summary['image_count'],
        'classes': summary['classes'],
        'seed': render.get('seed'),
        'manifest_bound': isinstance(manifest, dict),
        'report_bound': isinstance(report, dict),
        'panel_bound': panel_dir is not None,
        'camera_registry_bound': camera_registry is not None,
    }
    return _report('review_pack', checks, out_summary)


def check_bundle(root, manifest_path=None, pack_path=None, report_path=None,
                 panel_dir=None, camera_registry_path=None, expected=None,
                 manifest=None, review_report=None, camera_registry=None):
    """Validate manifest + review pack + report/panel as one hash-linked bundle."""
    root = Path(root)
    require(root.is_dir(), f'root is not a directory: {root}')

    def resolve_input(path_or_obj, label):
        if path_or_obj is None or isinstance(path_or_obj, dict):
            return path_or_obj
        path = Path(path_or_obj)
        if not path.is_absolute():
            path = root / path
        if not path.is_file():
            raise PackageError(f'{label} not found: {path}')
        return _load_json(path)

    manifest_obj = manifest if manifest is not None else resolve_input(manifest_path, 'manifest')
    registry_obj = (camera_registry if camera_registry is not None
                    else resolve_input(camera_registry_path, 'camera_registry'))
    report_obj = review_report if review_report is not None else resolve_input(report_path, 'review_report')
    pack_obj = None
    if pack_path is not None and isinstance(pack_path, dict):
        raise PackageError('pack_path must be a path')

    checks = []
    summary = {}
    if manifest_obj is None:
        checks.append(_check('manifest', ['manifest is required']))
    else:
        man_report = check_asset_manifest(manifest_obj, root=root)
        for check in man_report['checks']:
            check = dict(check)
            check['id'] = 'manifest.' + check['id']
            checks.append(check)
        summary['manifest'] = man_report['summary']

    if pack_path is None:
        checks.append(_check('review_pack', ['pack_path is required']))
    else:
        rp_report = check_review_pack(root, pack_path, expected=expected,
                                      camera_registry=registry_obj, manifest=manifest_obj,
                                      review_report=report_obj, panel_dir=panel_dir)
        for check in rp_report['checks']:
            check = dict(check)
            check['id'] = 'review_pack.' + check['id']
            checks.append(check)
        summary['review_pack'] = rp_report['summary']

    try:
        pack_input = Path(pack_path)
        if not pack_input.is_absolute():
            pack_input = root / pack_input
        pack_obj = _load_json(pack_input)
    except Exception:
        pack_obj = None
    cross_errors = []
    if isinstance(manifest_obj, dict) and isinstance(pack_obj, dict):
        if manifest_obj.get('asset_hash') != pack_obj.get('asset_hash'):
            cross_errors.append('manifest.asset_hash != review_pack.asset_hash')
        if manifest_obj.get('asset_version') != pack_obj.get('asset_version'):
            cross_errors.append('manifest.asset_version != review_pack.asset_version')
    checks.append(_check('bundle_cross_binding', cross_errors))
    return _report('bundle', checks, summary)


check_review_pack_integrity = check_review_pack
check_asset_manifest_integrity = check_asset_manifest
check_package_bundle = check_bundle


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

    p_man = sub.add_parser('manifest', help='check an asset_manifest.v1 document')
    p_man.add_argument('--manifest', required=True)
    p_man.add_argument('--root', required=True, help='artifact root for file hash checks')
    p_man.add_argument('--pack', default=None, help='optional review_pack.v1 JSON for cross-binding')
    p_man.add_argument('--out', default=None)

    p_pack = sub.add_parser('review-pack', help='check a review_pack.v1 and its bindings')
    p_pack.add_argument('--root', required=True)
    p_pack.add_argument('--pack', required=True, help='review_pack.v1 path relative to root')
    p_pack.add_argument('--expected', default=None, help='expected.json')
    p_pack.add_argument('--camera-registry', default=None)
    p_pack.add_argument('--manifest', default=None)
    p_pack.add_argument('--report', default=None)
    p_pack.add_argument('--panel', default=None)
    p_pack.add_argument('--out', default=None)

    p_bundle = sub.add_parser('bundle', help='check manifest + review pack + report/panel together')
    p_bundle.add_argument('--root', required=True)
    p_bundle.add_argument('--manifest', required=True)
    p_bundle.add_argument('--pack', required=True)
    p_bundle.add_argument('--report', default=None)
    p_bundle.add_argument('--panel', default=None)
    p_bundle.add_argument('--camera-registry', default=None)
    p_bundle.add_argument('--expected', default=None)
    p_bundle.add_argument('--out', default=None)

    args = parser.parse_args(argv)
    try:
        if args.command == 'manifest':
            manifest = _load_json(args.manifest)
            pack = _load_json(args.pack) if args.pack else None
            result = check_asset_manifest(manifest, root=args.root, review_pack=pack)
        elif args.command == 'review-pack':
            expected = _load_json(args.expected) if args.expected else None
            registry = _load_json(args.camera_registry) if args.camera_registry else None
            manifest = _load_json(args.manifest) if args.manifest else None
            report = _load_json(args.report) if args.report else None
            result = check_review_pack(args.root, args.pack, expected=expected,
                                       camera_registry=registry, manifest=manifest,
                                       review_report=report, panel_dir=args.panel)
        elif args.command == 'bundle':
            expected = _load_json(args.expected) if args.expected else None
            result = check_bundle(args.root, manifest_path=args.manifest, pack_path=args.pack,
                                  report_path=args.report, panel_dir=args.panel,
                                  camera_registry_path=args.camera_registry, expected=expected)
        else:
            raise PackageError(f'unknown command: {args.command}')
        if args.out:
            _write_json(args.out, result)
        _print_json(result)
        return 0 if result['ok'] else 2
    except (PackageError, OSError, KeyError, TypeError, ValueError,
            json.JSONDecodeError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

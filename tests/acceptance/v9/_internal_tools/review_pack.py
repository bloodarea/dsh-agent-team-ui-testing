"""V9 review_pack.v1 tooling: fixed image pack validation, blind review panel,
median/threshold aggregation, severe-defect veto, asset-hash binding,
review invalidation on asset revision and rollback-to-best-checkpoint records.

Pure offline tooling: no Blender, GPU, network, UI automation or user-acceptance
claim.  Blind reviewers are issued one-time tokens by the coordinator; tokens
are stored hashed in panel.json and never copied into the public blind sheet.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import io
import json
import math
import os
import random
import re
import secrets
import shutil
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

CHARACTER_REQUIRED = {
    'face_closeup': 'face closeup (front; optional 45/side)',
    'front_full': 'front full body',
    'side_full': 'side full body',
    'back_full': 'back full body (mandatory)',
    'three_quarter': '45 degree half/full body',
    'representative_pose': 'at least one representative pose',
}
CHARACTER_OPTIONAL = {'wireframe', 'local_closeup', 'target_shot'}
SCENE_REQUIRED = {
    'reference_same_camera': 'rendered view matching the reference camera',
    'top_down_axonometric': 'top-down / axonometric overview',
    'eye_level_low': 'eye-level / low camera view',
    'detail_closeup': 'at least one local closeup',
}
SCENE_OPTIONAL = {'wireframe', 'isolated_component', 'component_single', 'camera_build_order'}
REQUIRED = {'character': CHARACTER_REQUIRED, 'scene': SCENE_REQUIRED}
OPTIONAL = {'character': CHARACTER_OPTIONAL, 'scene': SCENE_OPTIONAL}

CHARACTER_DIMENSIONS = ('identity_features', 'form_proportion', 'surface_material',
                        'overall_completeness')
SCENE_DIMENSIONS = ('spatial_organization', 'component_recognition', 'material_lighting',
                    'overall_completeness')
DIMENSIONS = {'character': CHARACTER_DIMENSIONS, 'scene': SCENE_DIMENSIONS}
CHARACTER_SEVERE = ('obviously_unlike', 'face_unrecognizable', 'floating',
                    'large_interpenetration_or_broken_surface', 'missing_key_part')
SCENE_SEVERE = ('floating_unsupported', 'large_interpenetration_or_broken_surface',
                'missing_key_component', 'obvious_scale_distortion')
SEVERE_CATEGORIES = {'character': CHARACTER_SEVERE, 'scene': SCENE_SEVERE}

MIN_REVIEWERS = 3
MEDIAN_THRESHOLD = 4.0
SCORE_MIN = 1
SCORE_MAX = 5
SHA_RE = re.compile(r'^[0-9a-f]{64}$')
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$')
REVIEWER_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$')
ZERO_HASH = '0' * 64
ROLLBACK_SCHEMA = 'rollback_record.v1'


class ReviewError(ValueError):
    """Validation or contract error; CLI maps it to exit code 1."""


def require(condition, message):
    if not condition:
        raise ReviewError(message)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_sha(value):
    return isinstance(value, str) and bool(SHA_RE.fullmatch(value))


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _canonical_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def _encode_pretty(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True,
                       allow_nan=False) + '\n').encode('utf-8')


def _write_json(path, obj):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(_encode_pretty(obj))


def _print_json(obj):
    print(json.dumps(obj, ensure_ascii=False, sort_keys=True))


def _now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def _parse_iso(value, label):
    require(isinstance(value, str) and value.strip(), f'{label} must be an ISO-8601 string')
    text = value[:-1] + '+00:00' if value.endswith('Z') else value
    try:
        datetime.fromisoformat(text)
    except ValueError as exc:
        raise ReviewError(f'{label} is not a valid ISO-8601 timestamp: {value!r}') from exc
    return value


def _validate_vec3(value, label):
    require(isinstance(value, list) and len(value) == 3 and all(_is_number(v) for v in value),
            f'{label} must be a list of three finite numbers')


def _validate_camera(camera, label):
    require(isinstance(camera, dict), f'{label}.camera must be an object')
    _validate_vec3(camera.get('location'), f'{label}.camera.location')
    _validate_vec3(camera.get('rotation'), f'{label}.camera.rotation')
    require(_is_number(camera.get('lens_mm')) and float(camera['lens_mm']) > 0,
            f'{label}.camera.lens_mm must be positive')


def _resolve_inside(root, rel, label):
    require(isinstance(rel, str) and rel.strip(), f'{label} must be a non-empty relative path')
    path = Path(rel)
    require(not path.is_absolute(), f'{label} must be relative to the pack root')
    resolved = (root / path).resolve()
    require(resolved.is_relative_to(root), f'{label} escapes the pack root: {rel}')
    require(resolved.is_file(), f'{label} file not found: {rel}')
    return resolved


def _validate_render(render):
    require(isinstance(render, dict), 'pack.render must be an object')
    require(isinstance(render.get('engine'), str) and render['engine'].strip(),
            'render.engine must be a non-empty string')
    resolution = render.get('resolution')
    require(isinstance(resolution, list) and len(resolution) == 2
            and all(_is_int(v) and v > 0 for v in resolution),
            'render.resolution must be [width, height] positive integers')
    require(_is_int(render.get('samples')) and render['samples'] > 0,
            'render.samples must be a positive integer')
    require(_is_int(render.get('seed')) and render['seed'] >= 0,
            'render.seed must be a non-negative integer')
    require(isinstance(render.get('lighting'), dict) and render['lighting'],
            'render.lighting must be a non-empty object')
    if 'color_management' in render:
        require(isinstance(render['color_management'], str) and render['color_management'].strip(),
                'render.color_management must be a non-empty string')
    return resolution


def validate_pack(root, pack_path):
    """Validate review_pack.v1 metadata, required image classes and file hashes."""
    root = Path(root).resolve(strict=True)
    require(root.is_dir(), f'pack root is not a directory: {root}')
    pack_file = Path(pack_path)
    if not pack_file.is_absolute():
        pack_file = root / pack_file
    require(pack_file.is_file(), f'pack file not found: {pack_file}')
    pack_bytes = pack_file.read_bytes()
    try:
        pack = json.loads(pack_bytes.decode('utf-8'))
    except Exception as exc:
        raise ReviewError(f'pack is not valid JSON: {exc}') from exc
    require(isinstance(pack, dict), 'pack must be a JSON object')
    require(pack.get('schema') == 'review_pack.v1', 'pack.schema must be review_pack.v1')
    target_id = pack.get('target_id')
    require(isinstance(target_id, str) and bool(ID_RE.fullmatch(target_id)),
            'pack.target_id is invalid')
    branch = pack.get('branch')
    require(branch in REQUIRED, 'pack.branch must be character or scene')
    asset_hash = pack.get('asset_hash')
    require(_is_sha(asset_hash), 'pack.asset_hash must be a 64-hex sha256')
    asset_version = pack.get('asset_version')
    require(isinstance(asset_version, str) and asset_version.strip(),
            'pack.asset_version must be a non-empty string')
    if 'plugin_version' in pack:
        require(isinstance(pack['plugin_version'], str) and pack['plugin_version'].strip(),
                'pack.plugin_version must be a non-empty string')
    created_at = _parse_iso(pack.get('created_at'), 'pack.created_at')
    resolution = _validate_render(pack.get('render'))
    production = pack.get('production')
    contributors = []
    if production is not None:
        require(isinstance(production, dict), 'pack.production must be an object')
        if 'contributors' in production:
            rows = production['contributors']
            require(isinstance(rows, list) and all(isinstance(x, str) and x.strip() for x in rows),
                    'production.contributors must be a list of non-empty strings')
            contributors = list(rows)
        if 'method' in production:
            require(isinstance(production['method'], str) and production['method'].strip(),
                    'production.method must be a non-empty string')
    images = pack.get('images')
    require(isinstance(images, dict) and images, 'pack.images must be a non-empty object')
    required_classes = set(REQUIRED[branch])
    allowed_classes = required_classes | set(OPTIONAL[branch])
    missing = sorted(required_classes - set(images))
    require(not missing, f'missing required review image classes for {branch}: {missing}')
    unexpected = sorted(set(images) - allowed_classes)
    require(not unexpected, f'unexpected image classes for {branch}: {unexpected}')
    checked = {}
    for class_id in sorted(images):
        entry = images[class_id]
        require(isinstance(entry, dict), f'images.{class_id} must be an object')
        file_path = _resolve_inside(root, entry.get('path'), f'images.{class_id}.path')
        data = file_path.read_bytes()
        calculated = sha256_bytes(data)
        require(_is_sha(entry.get('sha256')), f'images.{class_id}.sha256 must be a 64-hex sha256')
        require(calculated == entry['sha256'], f'image hash mismatch: {class_id}')
        width, height = entry.get('width'), entry.get('height')
        require(_is_int(width) and width > 0 and _is_int(height) and height > 0,
                f'images.{class_id} needs positive integer width/height')
        require([width, height] == resolution,
                f'images.{class_id} size {width}x{height} differs from render.resolution {resolution}')
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.load()
                actual_size = list(image.size)
                image_format = image.format
        except Exception as exc:
            raise ReviewError(f'images.{class_id} is not a decodable image: {exc}') from exc
        require(actual_size == [width, height],
                f'images.{class_id} decoded size {actual_size} != declared {[width, height]}')
        require(image_format in ('PNG', 'JPEG', 'WEBP'),
                f'images.{class_id} format {image_format} is unsupported')
        _validate_camera(entry.get('camera'), f'images.{class_id}')
        require(entry.get('asset_version') == asset_version,
                f'images.{class_id}.asset_version must match pack.asset_version')
        require(entry.get('asset_hash') == asset_hash,
                f'images.{class_id}.asset_hash must match pack.asset_hash')
        _parse_iso(entry.get('generated_at'), f'images.{class_id}.generated_at')
        checked[class_id] = {
            'sha256': calculated, 'width': width, 'height': height,
            'path': entry['path'], 'format': image_format,
        }
    summary = {
        'schema': 'review_pack_validation.v1',
        'ok': True,
        'target_id': target_id,
        'branch': branch,
        'asset_hash': asset_hash,
        'asset_version': asset_version,
        'plugin_version': pack.get('plugin_version'),
        'created_at': created_at,
        'pack_sha256': sha256_bytes(pack_bytes),
        'image_count': len(images),
        'required_classes': sorted(required_classes),
        'classes': sorted(images),
        'images': checked,
        'production_contributors': contributors,
    }
    return {'summary': summary, 'pack': pack, 'pack_sha256': sha256_bytes(pack_bytes)}


def _validate_reviewers(reviewers, contributors):
    require(isinstance(reviewers, list) and reviewers, 'reviewers must be a non-empty list')
    contributors_cf = {name.casefold() for name in contributors}
    out = {}
    for index, row in enumerate(reviewers):
        require(isinstance(row, dict), f'reviewers[{index}] must be an object')
        rid = row.get('reviewer_id')
        require(isinstance(rid, str) and bool(REVIEWER_ID_RE.fullmatch(rid)),
                f'reviewers[{index}].reviewer_id is invalid')
        require(rid not in out, f'duplicate reviewer_id: {rid}')
        require(row.get('independent') is True,
                f'reviewer {rid} must declare independent: true (not involved in production)')
        require(row.get('involved_in_production') is False,
                f'reviewer {rid} must declare involved_in_production: false')
        name = row.get('name')
        if name is not None:
            require(isinstance(name, str) and name.strip(), f'reviewer {rid} name is invalid')
        for candidate in (rid, name):
            if isinstance(candidate, str) and candidate.casefold() in contributors_cf:
                raise ReviewError(f'reviewer {candidate!r} appears in production contributors; '
                                  f'reviewers must not have participated in production')
        out[rid] = {
            'token_sha256': None,
            'independent': True,
            'involved_in_production': False,
        }
        if name is not None:
            out[rid]['name'] = name
    return out


def create_panel(root, pack_path, reviewers, out_dir, seed, created_at=None):
    """Create a blinded sheet with randomized anonymized image slots and reviewer tokens."""
    validated = validate_pack(root, pack_path)
    pack = validated['pack']
    pack_sha = validated['pack_sha256']
    branch = pack['branch']
    target_id = pack['target_id']
    asset_hash = pack['asset_hash']
    contributors = validated['summary']['production_contributors']
    require(_is_int(seed), 'seed must be an integer')
    created_at = created_at or _now_iso()
    _parse_iso(created_at, 'created_at')
    out = Path(out_dir)
    require(not out.exists(), f'panel output directory already exists: {out}')
    reviewer_meta = _validate_reviewers(reviewers, contributors)

    extensions = {cls: Path(entry['path']).suffix.lower() or '.png'
                  for cls, entry in pack['images'].items()}
    classes = sorted(pack['images'])
    rng = random.Random(seed)
    order = classes[:]
    rng.shuffle(order)
    # Regenerate tokens (secrets) but keep metadata deterministic except tokens.
    tokens = {}
    for rid in reviewer_meta:
        token = secrets.token_hex(16)
        tokens[rid] = token
        reviewer_meta[rid]['token_sha256'] = sha256_bytes(token.encode('utf-8'))

    out.mkdir(parents=True, exist_ok=False)
    (out / 'sheet').mkdir()
    (out / 'submissions').mkdir()
    slots = {}
    items = []
    for index, cls in enumerate(order):
        slot = f'S{index + 1:02d}'
        entry = pack['images'][cls]
        src = (Path(root).resolve() / entry['path']).resolve()
        dst_name = f'{slot}{extensions[cls]}'
        dst = out / 'sheet' / dst_name
        data = src.read_bytes()
        require(sha256_bytes(data) == entry['sha256'], f'image changed during panel build: {cls}')
        dst.write_bytes(data)
        slots[slot] = {
            'image_class': cls,
            'sha256': entry['sha256'],
            'width': entry['width'],
            'height': entry['height'],
        }
        items.append({
            'slot': slot,
            'file': f'sheet/{dst_name}',
            'sha256': entry['sha256'],
            'width': entry['width'],
            'height': entry['height'],
        })
    sheet_id = 'sheet_' + sha256_bytes(_canonical_bytes({
        'pack_sha256': pack_sha, 'asset_hash': asset_hash, 'branch': branch,
        'seed': seed, 'slots': slots,
    }))[:16]
    sheet = {
        'schema': 'blind_review_sheet.v1',
        'sheet_id': sheet_id,
        'anonymous_id': 'sample_' + pack_sha[:12],
        'asset_hash': asset_hash,
        'pack_sha256': pack_sha,
        'branch': branch,
        'created_at': created_at,
        'items': items,
        'scoring': {
            'scale': [SCORE_MIN, SCORE_MAX],
            'dimension_keys': list(DIMENSIONS[branch]),
            'dimension_threshold_median': MEDIAN_THRESHOLD,
            'required_independent_reviewers': MIN_REVIEWERS,
            'severe_defect_veto': True,
            'defect_categories': list(SEVERE_CATEGORIES[branch]),
            'defect_location': 'slot + note (optional xyxy pixel box in that slot image)',
        },
        'blinding': ('production method, plugin/asset versions and image class names are withheld; '
                     'slot order is randomized'),
    }
    sheet_bytes = _encode_pretty(sheet)
    sheet_sha = sha256_bytes(sheet_bytes)
    (out / 'sheet.json').write_bytes(sheet_bytes)
    panel_id = 'panel_' + sha256_bytes(_canonical_bytes({
        'sheet_id': sheet_id, 'sheet_sha256': sheet_sha, 'asset_hash': asset_hash,
    }))[:16]
    panel = {
        'schema': 'review_panel.v1',
        'panel_id': panel_id,
        'sheet_id': sheet_id,
        'sheet_sha256': sheet_sha,
        'sheet_file': 'sheet.json',
        'asset_hash': asset_hash,
        'pack_sha256': pack_sha,
        'target_id': target_id,
        'branch': branch,
        'asset_version': pack['asset_version'],
        'plugin_version': pack.get('plugin_version'),
        'seed': seed,
        'created_at': created_at,
        'slots': slots,
        'reviewers': reviewer_meta,
    }
    _write_json(out / 'panel.json', panel)
    private_path = out / 'private_tokens.json'
    private_path.write_text(json.dumps(tokens, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                            encoding='utf-8')
    try:
        os.chmod(private_path, 0o600)
    except OSError:
        pass
    return {
        'schema': 'blind_panel.v1',
        'panel_id': panel_id,
        'sheet_id': sheet_id,
        'sheet_sha256': sheet_sha,
        'asset_hash': asset_hash,
        'pack_sha256': pack_sha,
        'branch': branch,
        'target_id': target_id,
        'out_dir': str(out),
        'slots': len(slots),
        'reviewers': sorted(reviewer_meta),
        'private_tokens_file': 'private_tokens.json (coordinator only; do not distribute)',
        'sheet_file': 'sheet.json',
    }


def _load_panel(panel_dir):
    directory = Path(panel_dir)
    panel_path = directory / 'panel.json'
    sheet_path = directory / 'sheet.json'
    require(panel_path.is_file() and sheet_path.is_file(), 'panel directory lacks panel.json/sheet.json')
    panel_bytes = panel_path.read_bytes()
    sheet_bytes = sheet_path.read_bytes()
    panel = json.loads(panel_bytes.decode('utf-8'))
    sheet = json.loads(sheet_bytes.decode('utf-8'))
    require(panel.get('schema') == 'review_panel.v1', 'panel.schema must be review_panel.v1')
    require(sheet.get('schema') == 'blind_review_sheet.v1', 'sheet.schema must be blind_review_sheet.v1')
    require(sha256_bytes(sheet_bytes) == panel.get('sheet_sha256'),
            'sheet.json hash does not match panel.sheet_sha256 (sheet was modified)')
    require(sheet.get('sheet_id') == panel.get('sheet_id'), 'sheet_id mismatch between panel and sheet')
    require(sheet.get('asset_hash') == panel.get('asset_hash'), 'asset_hash mismatch between panel and sheet')
    require(sheet.get('pack_sha256') == panel.get('pack_sha256'), 'pack_sha256 mismatch')
    return panel, sheet, sha256_bytes(sheet_bytes)


def _validate_submission_body(submission, panel, sheet):
    require(isinstance(submission, dict), 'submission must be an object')
    require(submission.get('sheet_id') == sheet['sheet_id'],
            'submission.sheet_id does not match this panel sheet')
    reviewer_id = submission.get('reviewer_id')
    require(isinstance(reviewer_id, str) and reviewer_id in panel['reviewers'],
            f'unknown reviewer_id: {reviewer_id!r}')
    reviewer = panel['reviewers'][reviewer_id]
    require(reviewer.get('independent') is True and reviewer.get('involved_in_production') is False,
            f'reviewer {reviewer_id} is not an independent reviewer')
    dims = sheet['scoring']['dimension_keys']
    scores = submission.get('scores')
    require(isinstance(scores, dict) and set(scores) == set(dims),
            f'scores must contain exactly {dims}')
    clean_scores = {}
    for dim in dims:
        value = scores[dim]
        require(_is_int(value) and SCORE_MIN <= value <= SCORE_MAX,
                f'score {dim} must be an integer in {SCORE_MIN}..{SCORE_MAX}')
        clean_scores[dim] = value
    severe = submission.get('severe_defect')
    require(isinstance(severe, bool), 'severe_defect must be a boolean')
    defects = submission.get('defects', [])
    require(isinstance(defects, list), 'defects must be a list')
    if severe:
        require(defects, 'severe_defect=true requires at least one defect location')
    else:
        require(not defects, 'defects recorded while severe_defect is false')
    allowed_categories = set(sheet['scoring']['defect_categories'])
    clean_defects = []
    for index, defect in enumerate(defects):
        require(isinstance(defect, dict), f'defects[{index}] must be an object')
        category = defect.get('category')
        require(category in allowed_categories,
                f'defects[{index}].category must be one of {sorted(allowed_categories)}')
        slot = defect.get('slot')
        require(isinstance(slot, str) and slot in panel['slots'],
                f'defects[{index}].slot must be a slot in this panel')
        note = defect.get('note')
        require(isinstance(note, str) and note.strip(),
                f'defects[{index}].note must describe the defect location')
        row = {'category': category, 'slot': slot, 'note': note.strip()}
        if 'xyxy' in defect:
            box = defect['xyxy']
            slot_meta = panel['slots'][slot]
            require(isinstance(box, list) and len(box) == 4 and all(_is_int(v) for v in box),
                    f'defects[{index}].xyxy must be four integers')
            require(0 <= box[0] < box[2] <= slot_meta['width']
                    and 0 <= box[1] < box[3] <= slot_meta['height'],
                    f'defects[{index}].xyxy is outside slot image bounds')
            row['xyxy'] = box
        clean_defects.append(row)
    return reviewer_id, clean_scores, severe, clean_defects


def submit_review(panel_dir, submission, submitted_at=None):
    """Accept one reviewer submission only with the issued one-time token."""
    panel, sheet, sheet_sha = _load_panel(panel_dir)
    require(isinstance(submission, dict), 'submission must be an object')
    reviewer_id = submission.get('reviewer_id')
    require(isinstance(reviewer_id, str) and reviewer_id in panel['reviewers'],
            f'unknown reviewer_id: {reviewer_id!r}')
    token = submission.get('token')
    require(isinstance(token, str) and token.strip(), 'reviewer token is required')
    reviewer = panel['reviewers'][reviewer_id]
    supplied_hash = sha256_bytes(token.encode('utf-8'))
    require(hmac.compare_digest(supplied_hash, reviewer['token_sha256']),
            'reviewer token does not match the issued token (reviewer cannot be forged)')
    rid, scores, severe, defects = _validate_submission_body(submission, panel, sheet)
    require(rid == reviewer_id, 'reviewer_id changed during validation')
    out_dir = Path(panel_dir) / 'submissions'
    out_dir.mkdir(exist_ok=True)
    target = out_dir / f'{reviewer_id}.json'
    require(not target.exists(), f'duplicate submission for reviewer {reviewer_id}')
    submitted_at = _parse_iso(submission.get('submitted_at') or submitted_at or _now_iso(),
                              'submitted_at')
    stored = {
        'schema': 'review_submission.v1',
        'sheet_id': sheet['sheet_id'],
        'sheet_sha256': sheet_sha,
        'reviewer_id': reviewer_id,
        'token_sha256': supplied_hash,
        'scores': scores,
        'severe_defect': severe,
        'defects': defects,
        'submitted_at': submitted_at,
    }
    payload = _encode_pretty(stored)
    with target.open('xb') as handle:
        handle.write(payload)
    return {
        'schema': 'review_submission_receipt.v1',
        'reviewer_id': reviewer_id,
        'panel_id': panel['panel_id'],
        'sheet_id': sheet['sheet_id'],
        'asset_hash': panel['asset_hash'],
        'saved': str(target),
        'severe_defect': severe,
    }


def aggregate_reviews(panel_dir, out_path=None, aggregated_at=None):
    """Compute per-dimension medians, >=4 gate, severe-defect veto and reviewer count."""
    panel, sheet, sheet_sha = _load_panel(panel_dir)
    directory = Path(panel_dir)
    submissions_dir = directory / 'submissions'
    files = sorted(submissions_dir.glob('*.json')) if submissions_dir.is_dir() else []
    rows = []
    for path in files:
        raw = json.loads(path.read_text(encoding='utf-8'))
        require(isinstance(raw, dict), f'submission {path.name} must be an object')
        require(path.stem == raw.get('reviewer_id'),
                f'submission filename {path.name} does not match reviewer_id')
        require(raw.get('schema') == 'review_submission.v1', f'{path.name}: bad submission schema')
        require(raw.get('sheet_id') == sheet['sheet_id'], f'{path.name}: sheet_id mismatch')
        require(raw.get('sheet_sha256') == sheet_sha, f'{path.name}: sheet hash mismatch')
        reviewer_id = raw.get('reviewer_id')
        require(isinstance(reviewer_id, str) and reviewer_id in panel['reviewers'],
                f'{path.name}: unknown reviewer')
        reviewer = panel['reviewers'][reviewer_id]
        require(hmac.compare_digest(raw.get('token_sha256', ''), reviewer['token_sha256']),
                f'{path.name}: stored token hash does not match issued reviewer token')
        rid, scores, severe, defects = _validate_submission_body(raw, panel, sheet)
        rows.append({
            'reviewer_id': reviewer_id,
            'scores': scores,
            'severe_defect': severe,
            'defects': defects,
            'file_sha256': sha256_bytes(path.read_bytes()),
        })
    dims = sheet['scoring']['dimension_keys']
    dimensions = {}
    for dim in dims:
        values = [row['scores'][dim] for row in rows]
        median = float(statistics.median(values)) if values else None
        dimensions[dim] = {
            'scores': values,
            'median': median,
            'pass': median is not None and median >= MEDIAN_THRESHOLD,
        }
    defects = []
    for row in rows:
        if row['severe_defect']:
            for defect in row['defects']:
                slot_meta = panel['slots'][defect['slot']]
                defects.append({
                    'reviewer_id': row['reviewer_id'],
                    'category': defect['category'],
                    'slot': defect['slot'],
                    'image_class': slot_meta['image_class'],
                    'note': defect['note'],
                    'xyxy': defect.get('xyxy'),
                })
    veto = any(row['severe_defect'] for row in rows)
    reviewer_count = len(rows)
    medians_ok = all(item['pass'] for item in dimensions.values()) and reviewer_count > 0
    passed = reviewer_count >= MIN_REVIEWERS and medians_ok and not veto
    reasons = []
    if reviewer_count < MIN_REVIEWERS:
        reasons.append(f'only {reviewer_count} valid independent reviewer(s); '
                       f'{MIN_REVIEWERS} required (insufficient_reviewers, reviewer_count recorded)')
    for dim, item in dimensions.items():
        if not item['pass']:
            reasons.append(f'{dim} median {item["median"]} < {MEDIAN_THRESHOLD}')
    if veto:
        reasons.append(f'severe defect veto: {len(defects)} defect location(s) recorded')
    if passed:
        status = 'pass'
        reasons.append('all dimension medians >= 4, >= 3 independent reviewers, no severe defect veto')
    elif reviewer_count < MIN_REVIEWERS:
        status = 'insufficient_reviewers'
    elif veto and not medians_ok:
        status = 'fail_severe_defect_and_median'
    elif veto:
        status = 'fail_severe_defect'
    else:
        status = 'fail_median'
    aggregated_at = _parse_iso(aggregated_at or _now_iso(), 'aggregated_at')
    report = {
        'schema': 'review_report.v1',
        'panel_id': panel['panel_id'],
        'sheet_id': sheet['sheet_id'],
        'sheet_sha256': sheet_sha,
        'asset_hash': panel['asset_hash'],
        'pack_sha256': panel['pack_sha256'],
        'target_id': panel['target_id'],
        'branch': panel['branch'],
        'asset_version': panel['asset_version'],
        'reviewer_count': reviewer_count,
        'required_reviewers': MIN_REVIEWERS,
        'reviewer_ids': [row['reviewer_id'] for row in rows],
        'dimension_threshold_median': MEDIAN_THRESHOLD,
        'dimensions': dimensions,
        'severe_defect_veto': veto,
        'defects': defects,
        'passed': passed,
        'status': status,
        'reasons': reasons,
        'aggregated_at': aggregated_at,
        'submissions_sha256': {row['reviewer_id']: row['file_sha256'] for row in rows},
        'tool_sha256': sha256_bytes(Path(__file__).read_bytes()),
        'note': ('blind visual review gate only; user-accepted is a separate human decision '
                 'and is never produced by this tool'),
    }
    if out_path:
        _write_json(out_path, report)
    return report


def review_validity(record, current_asset_hash, current_pack_sha=None, current_sheet_sha=None):
    """Reviews bound to an older asset/pack hash are automatically invalid."""
    require(isinstance(record, dict), 'review record must be an object')
    require(_is_sha(current_asset_hash), 'current asset hash must be a 64-hex sha256')
    bound_asset = record.get('asset_hash')
    require(_is_sha(bound_asset), 'review record lacks a bound asset_hash')
    reasons = []
    if bound_asset != current_asset_hash:
        reasons.append(f'asset_revised: review bound to {bound_asset} but current asset is '
                       f'{current_asset_hash}')
    bound_pack = record.get('pack_sha256')
    if current_pack_sha is not None:
        require(_is_sha(current_pack_sha), 'current pack hash must be a 64-hex sha256')
        if bound_pack != current_pack_sha:
            reasons.append(f'pack_revised: review bound to pack {bound_pack} but current pack is '
                           f'{current_pack_sha}')
    bound_sheet = record.get('sheet_sha256')
    if current_sheet_sha is not None:
        require(_is_sha(current_sheet_sha), 'current sheet hash must be a 64-hex sha256')
        if bound_sheet != current_sheet_sha:
            reasons.append(f'sheet_revised: review bound to sheet {bound_sheet} but current sheet is '
                           f'{current_sheet_sha}')
    return {
        'schema': 'review_validity.v1',
        'valid': not reasons,
        'reasons': reasons,
        'bound_asset_hash': bound_asset,
        'current_asset_hash': current_asset_hash,
        'bound_pack_sha256': bound_pack,
        'current_pack_sha256': current_pack_sha,
        'bound_sheet_sha256': bound_sheet,
        'current_sheet_sha256': current_sheet_sha,
    }



def _log_hash(seq, prev, record):
    return sha256_bytes(_canonical_bytes({'seq': seq, 'prev': prev, 'record': record}))


def verify_rollback_log(path):
    target = Path(path)
    require(target.is_file(), f'rollback log not found: {target}')
    data = target.read_bytes()
    if data and not data.endswith(b'\n'):
        raise ReviewError('rollback log does not end with a newline')
    prev = ZERO_HASH
    lines = data.splitlines()
    for index, line in enumerate(lines, 1):
        try:
            obj = json.loads(line.decode('utf-8'))
        except Exception as exc:
            raise ReviewError(f'rollback log line {index} invalid JSON: {exc}') from exc
        require(obj.get('seq') == index, f'rollback log line {index}: seq mismatch')
        require(obj.get('prev') == prev, f'rollback log line {index}: prev hash mismatch')
        record = obj.get('record')
        require(isinstance(record, dict) and record.get('schema') == ROLLBACK_SCHEMA,
                f'rollback log line {index}: bad record schema')
        expected = _log_hash(index, prev, record)
        require(obj.get('entry_hash') == expected, f'rollback log line {index}: entry hash mismatch')
        prev = expected
    return {
        'ok': True,
        'schema': 'rollback_log_verify.v1',
        'entries': len(lines),
        'head': prev if lines else ZERO_HASH,
        'log_sha256': sha256_bytes(data),
    }


def rollback_to_best(curve_path, target_id, current_asset_hash, reason, log_path, at=None):
    """Append a rollback record restoring the target's best checkpoint asset hash."""
    curve_file = Path(curve_path)
    require(curve_file.is_file(), f'curve JSON not found: {curve_file}')
    curve_bytes = curve_file.read_bytes()
    curve = json.loads(curve_bytes.decode('utf-8'))
    require(curve.get('schema') == 'similarity_curve.v1', 'curve schema must be similarity_curve.v1')
    require(_is_sha(current_asset_hash), 'current_asset_hash must be a 64-hex sha256')
    require(isinstance(reason, str) and reason.strip(), 'rollback reason must be non-empty')
    points = [p for p in curve.get('points', []) if p.get('target_id') == target_id]
    require(points, f'unknown target_id in curve: {target_id}')
    measured = [p for p in points if p.get('similarity') is not None]
    require(measured, f'target {target_id} has no measured similarity point; no best checkpoint')
    round_index = {'R0': 0, 'R1': 1, 'R2': 2, 'R3': 3, 'R4': 4,
                   'R5': 5, 'R6': 6, 'R7': 7, 'R8': 8}
    best = max(measured, key=lambda p: (p['similarity'], -round_index.get(p['round'], 99)))
    known_hashes = {p.get('asset_hash') for p in points}
    require(current_asset_hash in known_hashes,
            'current_asset_hash is not bound to any recorded curve point for this target')
    require(best['asset_hash'] != current_asset_hash,
            'current asset is already the best checkpoint; refusing a no-op rollback')
    current_pts = [p for p in points if p.get('asset_hash') == current_asset_hash]
    current_pts.sort(key=lambda p: round_index.get(p['round'], 99))
    current = current_pts[-1]
    at = _parse_iso(at or _now_iso(), 'at')
    record = {
        'schema': ROLLBACK_SCHEMA,
        'target_id': target_id,
        'branch': best.get('branch'),
        'asset_hash': current_asset_hash,
        'current_asset_hash': current_asset_hash,
        'current_round': current.get('round'),
        'current_similarity': current.get('similarity'),
        'restored_asset_hash': best['asset_hash'],
        'restored_round': best['round'],
        'restored_similarity': best['similarity'],
        'restored_score_version': best.get('score_version'),
        'restored_best_checkpoint': bool(best.get('best_checkpoint')),
        'reason': reason.strip(),
        'at': at,
        'curve_sha256': sha256_bytes(curve_bytes),
        'curve_history_sha256': curve.get('history_sha256'),
        'rule': ('restore best checkpoint after regression or below-threshold stop '
                 '(contract v9 section 5.4)'),
        'note': 'rollback record is a tool proposal log; asset restoration is performed separately',
    }
    log_file = Path(log_path)
    existing = log_file.read_bytes() if log_file.exists() else b''
    if existing:
        verify_rollback_log(log_file)
        if not existing.endswith(b'\n'):
            raise ReviewError('existing rollback log does not end with a newline')
        lines = existing.splitlines()
        seq = len(lines) + 1
        prev = json.loads(lines[-1].decode('utf-8'))['entry_hash']
    else:
        seq = 1
        prev = ZERO_HASH
    entry_hash = _log_hash(seq, prev, record)
    line = json.dumps({'seq': seq, 'prev': prev, 'record': record, 'entry_hash': entry_hash},
                      ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf-8') + b'\n'
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open('ab') as handle:
        handle.write(line)
        handle.flush()
    after = log_file.read_bytes()
    require(after.startswith(existing), 'rollback append rewrote existing log bytes')
    verify_rollback_log(log_file)
    return {
        'schema': 'rollback_append.v1',
        'entry_hash': entry_hash,
        'seq': seq,
        'record': record,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)

    p_val = sub.add_parser('validate', help='validate review_pack.v1 metadata and images')
    p_val.add_argument('--root', required=True)
    p_val.add_argument('--pack', required=True)

    p_panel = sub.add_parser('panel', help='create blind sheet and reviewer tokens for a pack')
    p_panel.add_argument('--root', required=True)
    p_panel.add_argument('--pack', required=True)
    p_panel.add_argument('--reviewers', required=True)
    p_panel.add_argument('--out', required=True)
    p_panel.add_argument('--seed', type=int, required=True)
    p_panel.add_argument('--created-at', default=None)

    p_submit = sub.add_parser('submit', help='accept one token-authenticated reviewer submission')
    p_submit.add_argument('--panel', required=True)
    p_submit.add_argument('--submission', required=True)
    p_submit.add_argument('--at', default=None)

    p_agg = sub.add_parser('aggregate', help='median / >=4 gate / severe defect veto report')
    p_agg.add_argument('--panel', required=True)
    p_agg.add_argument('--out', default=None)
    p_agg.add_argument('--at', default=None)

    p_valid = sub.add_parser('validity', help='check review binding against current asset/pack hash')
    p_valid.add_argument('--report', required=True)
    p_valid.add_argument('--asset-hash', required=True)
    p_valid.add_argument('--pack-sha', default=None)
    p_valid.add_argument('--sheet-sha', default=None)

    p_roll = sub.add_parser('rollback', help='append rollback-to-best-checkpoint record')
    p_roll.add_argument('--curve', required=True)
    p_roll.add_argument('--target', required=True)
    p_roll.add_argument('--current-asset-hash', required=True)
    p_roll.add_argument('--reason', required=True)
    p_roll.add_argument('--log', required=True)
    p_roll.add_argument('--at', default=None)

    p_vr = sub.add_parser('verify-rollbacks', help='verify append-only rollback log hash chain')
    p_vr.add_argument('--log', required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == 'validate':
            result = validate_pack(args.root, args.pack)['summary']
            _print_json(result)
            return 0
        if args.command == 'panel':
            reviewers_obj = json.loads(Path(args.reviewers).read_text(encoding='utf-8'))
            if isinstance(reviewers_obj, dict):
                reviewers_obj = reviewers_obj.get('reviewers')
            result = create_panel(args.root, args.pack, reviewers_obj, args.out,
                                  args.seed, created_at=args.created_at)
            _print_json(result)
            return 0
        if args.command == 'submit':
            submission = json.loads(Path(args.submission).read_text(encoding='utf-8'))
            result = submit_review(args.panel, submission, submitted_at=args.at)
            _print_json(result)
            return 0
        if args.command == 'aggregate':
            result = aggregate_reviews(args.panel, out_path=args.out, aggregated_at=args.at)
            _print_json(result)
            return 0
        if args.command == 'validity':
            report = json.loads(Path(args.report).read_text(encoding='utf-8'))
            result = review_validity(report, args.asset_hash, args.pack_sha, args.sheet_sha)
            _print_json(result)
            return 0 if result['valid'] else 2
        if args.command == 'rollback':
            result = rollback_to_best(args.curve, args.target, args.current_asset_hash,
                                      args.reason, args.log, at=args.at)
            _print_json(result)
            return 0
        if args.command == 'verify-rollbacks':
            result = verify_rollback_log(args.log)
            _print_json(result)
            return 0
        raise ReviewError(f'unknown command: {args.command}')
    except (ReviewError, OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

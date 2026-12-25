"""V9 internal scene-scoring tools: composite visual similarity, contour IoU,
fixed-camera condition checks, append-only score history and R0-R11 curve output.

No Blender, GPU or network is used.  Matplotlib is deliberately not imported;
the curve PNG is drawn with Pillow only.

Score definition (contract v9 section 5.4, initial version "v9.0"):
  character: contour_composition 25, structure_proportion 20,
             identity_features 25, material_color 15, blind_review 15
  scene:     contour_composition 25, structure_proportion 20,
             key_component_recognition 25, material_color 15, blind_review 15
All dimensions are normalized to 0-100.  If any dimension (in particular the
independent blind review) is missing, the complete similarity stays null and
status is "pending_blind_review" / "pending_subscores"; measured subscores are
still recorded.  A later append with ``supersedes`` can fill the missing value
without rewriting the historical line.
"""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import io
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROUNDS = ('R0', 'R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8', 'R9', 'R10', 'R11')
SCORE_VERSION = 'v9.0'
BRANCHES = ('character', 'scene')
DIMENSIONS = {
    'character': ('contour_composition', 'structure_proportion', 'identity_features',
                  'material_color', 'blind_review'),
    'scene': ('contour_composition', 'structure_proportion', 'key_component_recognition',
              'material_color', 'blind_review'),
}
WEIGHTS = {
    'character': {
        'contour_composition': 25.0,
        'structure_proportion': 20.0,
        'identity_features': 25.0,
        'material_color': 15.0,
        'blind_review': 15.0,
    },
    'scene': {
        'contour_composition': 25.0,
        'structure_proportion': 20.0,
        'key_component_recognition': 25.0,
        'material_color': 15.0,
        'blind_review': 15.0,
    },
}
KEY_DIMENSIONS = {
    'character': ('structure_proportion', 'identity_features'),
    'scene': ('structure_proportion', 'key_component_recognition'),
}
STOP_THRESHOLD_PP = 5.0
EMA_ALPHA = 0.3
SPRINT_LINE = 90.0
REFERENCE_LINE = 100.0
SCENE_COUNT = 6
MAX_SUBSCORES = 100.0
SHA_RE = re.compile(r'^[0-9a-f]{64}$')
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$')
SCENE_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$')
ZERO_HASH = '0' * 64
CURVE_SCHEMA = 'similarity_curve.v1'
CONDITIONS_SCHEMA = 'same_conditions.v1'
IOU_SCHEMA = 'contour_iou.v1'
STOP_SCHEMA = 'stop_decision.v1'


class ScoreError(ValueError):
    """Validation or contract error; CLI maps it to exit code 1."""


def require(condition, message):
    if not condition:
        raise ScoreError(message)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_sha(value):
    return isinstance(value, str) and bool(SHA_RE.fullmatch(value))


def _canonical_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def _round4(value):
    rounded = round(float(value), 4)
    return 0.0 if rounded == 0 else rounded


def _encode_pretty(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True,
                       allow_nan=False) + '\n').encode('utf-8')


def _write_json(path, obj):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(_encode_pretty(obj))


# Score computation

def resolve_weights(score_version, branch, weights=None):
    """Return resolved dimension weights for a score version and branch."""
    require(isinstance(score_version, str) and score_version.strip(),
            'score_version must be a non-empty string')
    require(branch in BRANCHES, f'unknown branch: {branch!r}')
    dims = DIMENSIONS[branch]
    if score_version == SCORE_VERSION:
        base = dict(WEIGHTS[branch])
        if weights is not None:
            require(isinstance(weights, dict) and set(weights) == set(dims),
                    'weights must contain exactly the five dimensions for the branch')
            for key in dims:
                require(_is_number(weights[key]) and abs(float(weights[key]) - base[key]) <= 1e-9,
                        f'weights for {SCORE_VERSION} are fixed at the initial contract weights; '
                        f'use a new score_version to change them')
        return base
    require(isinstance(weights, dict) and set(weights) == set(dims),
            'unknown score_version requires explicit weights for all five dimensions')
    out = {}
    for key in dims:
        value = weights[key]
        require(_is_number(value) and 0 < float(value) <= 100,
                f'weight {key} must be a finite number in (0, 100]')
        out[key] = float(value)
    total = sum(out.values())
    require(abs(total - 100.0) <= 1e-6, f'weights must sum to 100 (got {total})')
    return out


def _normalize_subscores(raw, branch):
    dims = DIMENSIONS[branch]
    require(isinstance(raw, dict), 'subscores must be an object')
    unknown = sorted(set(raw) - set(dims))
    require(not unknown, f'unknown subscore keys for {branch}: {unknown}')
    out = {}
    for key in dims:
        value = raw.get(key)
        if value is None:
            out[key] = None
        else:
            require(_is_number(value) and 0 <= float(value) <= MAX_SUBSCORES,
                    f'subscore {key} must be a finite number in 0..100')
            out[key] = _round4(value)
    return out


def _weighted_score(subscores, weights):
    if any(subscores[k] is None for k in weights):
        return None
    total = sum(float(subscores[k]) * float(weights[k]) / 100.0 for k in weights)
    return _round4(total)


def blind_review_score_from_median(median_1_to_5):
    """Map a 1-5 blind-review median to the 0-100 'blind_review' subscore."""
    require(_is_number(median_1_to_5) and 1 <= float(median_1_to_5) <= 5,
            'blind review median must be within 1..5')
    return _round4(float(median_1_to_5) / 5.0 * 100.0)


def _pending_status(subscores):
    missing = {k for k, v in subscores.items() if v is None}
    if not missing:
        return 'scored'
    if missing == {'blind_review'}:
        return 'pending_blind_review'
    return 'pending_subscores'


def _validate_conditions_embed(conditions):
    require(isinstance(conditions, dict),
            'conditions must embed the same_conditions.v1 report before a score can be recorded')
    require(conditions.get('ok') is True,
            'scoring blocked: same-conditions check did not pass')
    mismatches = conditions.get('mismatches', [])
    require(isinstance(mismatches, list) and not mismatches,
            'scoring blocked: same-conditions report still carries mismatches')
    for key in ('ref_sha256', 'cand_sha256'):
        require(_is_sha(conditions.get(key)),
                f'conditions report missing 64-hex {key}')
    return copy.deepcopy(conditions)


def _validate_evidence(evidence):
    if isinstance(evidence, str):
        require(bool(evidence.strip()), 'evidence must not be empty')
    elif isinstance(evidence, list):
        require(evidence and all(isinstance(x, str) and x.strip() for x in evidence),
                'evidence list must be non-empty strings')
    elif isinstance(evidence, dict):
        require(evidence, 'evidence object must not be empty')
    else:
        raise ScoreError('evidence must be a non-empty string, list or object')
    return copy.deepcopy(evidence)


def _validate_upgrades(upgrades):
    if upgrades is None:
        return []
    require(isinstance(upgrades, list), 'upgrades must be a list')
    out = []
    for index, item in enumerate(upgrades):
        require(isinstance(item, dict), f'upgrades[{index}] must be an object')
        require(item.get('kind') in ('skill', 'tool', 'plugin'),
                f'upgrades[{index}].kind must be skill|tool|plugin')
        require(isinstance(item.get('name'), str) and item['name'].strip(),
                f'upgrades[{index}].name must be a non-empty string')
        entry = {'kind': item['kind'], 'name': item['name']}
        if 'note' in item:
            require(isinstance(item['note'], str), f'upgrades[{index}].note must be a string')
            entry['note'] = item['note']
        out.append(entry)
    return out


def _validate_contour_iou(value):
    if value is None:
        return None
    if isinstance(value, dict):
        value = value.get('iou')
    require(_is_number(value) and 0 <= float(value) <= 1,
            'contour_iou must be a number in 0..1 (or an iou report object)')
    return round(float(value), 6)


def compute_record(raw):
    """Validate a raw score record and compute all derived score fields.

    The returned record is self-contained and embeds weights, conditions
    binding, per-scene scores (scene branch), status and complete similarity
    (or null when the blind review / another dimension is missing).
    """
    require(isinstance(raw, dict), 'score record must be a JSON object')
    rnd = raw.get('round')
    require(rnd in ROUNDS, f'round must be one of {list(ROUNDS)}')
    require(rnd not in ('R0', 'R1'),
            'R0 and R1 have no asset scoring and must stay blank (—) on the curve')
    target_id = raw.get('target_id')
    require(isinstance(target_id, str) and bool(ID_RE.fullmatch(target_id)),
            'target_id must match [A-Za-z0-9][A-Za-z0-9_.-]{0,63}')
    branch = raw.get('branch')
    require(branch in BRANCHES, 'branch must be character or scene')
    asset_hash = raw.get('asset_hash')
    require(_is_sha(asset_hash), 'asset_hash must be a 64-hex sha256')
    for key in ('plugin_version', 'skill_version', 'tool_version', 'score_version'):
        require(isinstance(raw.get(key), str) and raw[key].strip(),
                f'{key} must be a non-empty string')
    score_version = raw['score_version']
    weights = resolve_weights(score_version, branch, raw.get('weights'))
    reference_range = raw.get('reference_range', 'default')
    require(isinstance(reference_range, str) and reference_range.strip(),
            'reference_range must be a non-empty string')
    conditions = _validate_conditions_embed(raw.get('conditions'))
    evidence = _validate_evidence(raw.get('evidence'))
    supersedes = raw.get('supersedes')
    if supersedes is not None:
        require(_is_sha(supersedes), 'supersedes must be a 64-hex entry hash')
    event = raw.get('event')
    if event is not None:
        require(isinstance(event, str) and event.strip(), 'event must be a non-empty string or null')
    upgrades = _validate_upgrades(raw.get('upgrades'))
    steps = raw.get('steps')
    if steps is not None:
        require(isinstance(steps, list), 'steps must be a list of iteration records')
        for index, step in enumerate(steps):
            require(isinstance(step, dict), f'steps[{index}] must be an object')
    contour_iou = _validate_contour_iou(raw.get('contour_iou'))

    out = {
        'round': rnd,
        'target_id': target_id,
        'branch': branch,
        'asset_hash': asset_hash,
        'plugin_version': raw['plugin_version'],
        'skill_version': raw['skill_version'],
        'tool_version': raw['tool_version'],
        'score_version': score_version,
        'weights': weights,
        'reference_range': reference_range,
        'conditions': conditions,
        'evidence': evidence,
        'event': event,
        'upgrades': upgrades,
        'contour_iou': contour_iou,
    }
    if steps is not None:
        out['steps'] = copy.deepcopy(steps)
    if supersedes is not None:
        out['supersedes'] = supersedes

    if branch == 'character':
        require(raw.get('scenes') in (None, []),
                'character records must not contain scenes')
        subscores = _normalize_subscores(raw.get('subscores'), branch)
        similarity = _weighted_score(subscores, weights)
        status = _pending_status(subscores)
        out.update({
            'subscores': subscores,
            'similarity': similarity,
            'similarity_min': None,
            'worst_scene': None,
            'scene_scores': [],
            'status': status,
        })
    else:
        scenes = raw.get('scenes')
        require(isinstance(scenes, list) and len(scenes) == SCENE_COUNT,
                f'scene records require exactly {SCENE_COUNT} scenes (one per campus scene)')
        seen = set()
        scene_scores = []
        for index, entry in enumerate(scenes):
            require(isinstance(entry, dict), f'scenes[{index}] must be an object')
            scene_id = entry.get('scene_id')
            require(isinstance(scene_id, str) and bool(SCENE_ID_RE.fullmatch(scene_id)),
                    f'scenes[{index}].scene_id is invalid')
            require(scene_id not in seen, f'duplicate scene_id: {scene_id}')
            seen.add(scene_id)
            sub = _normalize_subscores(entry.get('subscores'), branch)
            sim = _weighted_score(sub, weights)
            scene_scores.append({
                'scene_id': scene_id,
                'subscores': sub,
                'similarity': sim,
                'status': _pending_status(sub),
            })
        top_sub = {}
        for dim in DIMENSIONS[branch]:
            values = [item['subscores'][dim] for item in scene_scores]
            top_sub[dim] = _round4(sum(values) / SCENE_COUNT) if all(v is not None for v in values) else None
        complete = all(item['status'] == 'scored' for item in scene_scores)
        if complete:
            sims = [item['similarity'] for item in scene_scores]
            similarity = _round4(sum(sims) / SCENE_COUNT)
            similarity_min = _round4(min(sims))
            worst_scene = next(item['scene_id'] for item in scene_scores
                               if item['similarity'] == min(sims))
            status = 'scored'
        else:
            missing = {dim for item in scene_scores for dim, value in item['subscores'].items()
                       if value is None}
            similarity = None
            similarity_min = None
            worst_scene = None
            status = 'pending_blind_review' if missing == {'blind_review'} else 'pending_subscores'
        out.update({
            'subscores': top_sub,
            'similarity': similarity,
            'similarity_min': similarity_min,
            'worst_scene': worst_scene,
            'scene_scores': scene_scores,
            'status': status,
        })

    if raw.get('similarity') is not None:
        provided = raw['similarity']
        require(_is_number(provided), 'provided similarity must be a number')
        require(out['similarity'] is not None and
                abs(float(provided) - float(out['similarity'])) <= 1e-6,
                'provided similarity does not match the computed value (or complete score is pending)')
    return out


# Pure contour IoU

def _load_binary_mask(path):
    target = Path(path)
    require(target.is_file(), f'mask file not found: {target}')
    try:
        data = target.read_bytes()
    except OSError as exc:
        raise ScoreError(f'cannot read mask image {target}: {exc}') from exc
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            if image.mode not in ('1', 'L'):
                image = image.convert('L')
            arr = np.array(image)
    except Exception as exc:  # Pillow raises several types
        raise ScoreError(f'cannot decode mask image {target}: {exc}') from exc
    if arr.ndim != 2:
        raise ScoreError('mask must be a single-channel image')
    unique = np.unique(arr)
    if not set(int(x) for x in unique).issubset({0, 255}):
        raise ScoreError(f'mask {target} is not binary (values must be 0 and 255)')
    return arr > 0, sha256_bytes(data)


def iou_masks(ref_path, cand_path):
    """Pure silhouette IoU between two binary masks of identical size."""
    ref, ref_sha = _load_binary_mask(ref_path)
    cand, cand_sha = _load_binary_mask(cand_path)
    require(ref.shape == cand.shape,
            f'mask sizes differ: {list(ref.shape[::-1])} vs {list(cand.shape[::-1])}')
    inter = int(np.logical_and(ref, cand).sum())
    union = int(np.logical_or(ref, cand).sum())
    require(union > 0, 'empty union: both masks are background, IoU is undefined')
    ref_px = int(ref.sum())
    cand_px = int(cand.sum())
    iou = inter / union
    return {
        'schema': IOU_SCHEMA,
        'view_id': None,
        'ref': str(ref_path),
        'cand': str(cand_path),
        'size': [int(ref.shape[1]), int(ref.shape[0])],
        'ref_px': ref_px,
        'cand_px': cand_px,
        'intersection_px': inter,
        'union_px': union,
        'iou': round(float(iou), 6),
        'iou_percent': round(float(iou) * 100.0, 4),
        'ref_sha256': ref_sha,
        'cand_sha256': cand_sha,
        'note': 'pure silhouette overlap; not the composite visual similarity',
    }


def iou_manifest(manifest_path):
    manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    require(isinstance(manifest, dict) and isinstance(manifest.get('views'), list)
            and manifest['views'], 'manifest requires a non-empty views list')
    base = Path(manifest_path).resolve().parent
    views = []
    seen = set()
    for index, row in enumerate(manifest['views']):
        require(isinstance(row, dict), f'views[{index}] must be an object')
        view_id = row.get('view_id')
        require(isinstance(view_id, str) and view_id.strip(), f'views[{index}].view_id missing')
        require(view_id not in seen, f'duplicate view_id: {view_id}')
        seen.add(view_id)
        ref = (base / row['ref']).resolve()
        cand = (base / row['cand']).resolve()
        result = iou_masks(ref, cand)
        result['view_id'] = view_id
        views.append(result)
    values = [row['iou'] for row in views]
    worst = min(views, key=lambda row: row['iou'])
    return {
        'schema': 'contour_iou_manifest.v1',
        'views': views,
        'mean_iou': round(float(sum(values) / len(values)), 6),
        'min_iou': round(float(min(values)), 6),
        'worst_view_id': worst['view_id'],
    }


# Fixed-camera same-condition check

def _check_vec3(value, label):
    require(isinstance(value, list) and len(value) == 3 and all(_is_number(v) for v in value),
            f'{label} must be a list of three finite numbers')


def validate_condition_meta(meta):
    """Validate the fixed-camera/scene condition metadata used for scoring."""
    require(isinstance(meta, dict), 'condition metadata must be an object')
    require(isinstance(meta.get('view'), str) and meta['view'].strip(),
            'condition.view must be a non-empty string')
    camera = meta.get('camera')
    require(isinstance(camera, dict), 'condition.camera must be an object')
    _check_vec3(camera.get('location'), 'camera.location')
    _check_vec3(camera.get('rotation'), 'camera.rotation')
    require(_is_number(camera.get('lens_mm')) and float(camera['lens_mm']) > 0,
            'camera.lens_mm must be a positive number')
    if 'sensor_width_mm' in camera:
        require(_is_number(camera['sensor_width_mm']) and float(camera['sensor_width_mm']) > 0,
                'camera.sensor_width_mm must be positive')
    render = meta.get('render')
    require(isinstance(render, dict), 'condition.render must be an object')
    require(isinstance(render.get('engine'), str) and render['engine'].strip(),
            'render.engine must be a non-empty string')
    resolution = render.get('resolution')
    require(isinstance(resolution, list) and len(resolution) == 2
            and all(_is_int(v) and v > 0 for v in resolution),
            'render.resolution must be [width, height] positive integers')
    require(_is_int(render.get('samples')) and render['samples'] > 0,
            'render.samples must be a positive integer')
    require(_is_int(render.get('seed')), 'render.seed must be an integer')
    require(_is_int(render.get('frame')) and render['frame'] >= 0,
            'render.frame must be a non-negative integer')
    if 'color_management' in render:
        require(isinstance(render['color_management'], str) and render['color_management'].strip(),
                'render.color_management must be a non-empty string')
    lighting = meta.get('lighting')
    require(isinstance(lighting, dict) and lighting,
            'condition.lighting must be a non-empty object')
    crop = meta.get('crop')
    require(isinstance(crop, list) and len(crop) == 4 and all(_is_int(v) for v in crop),
            'condition.crop must be [x0, y0, x1, y1] integers')
    require(0 <= crop[0] < crop[2] <= resolution[0] and 0 <= crop[1] < crop[3] <= resolution[1],
            'condition.crop must be non-empty and inside render.resolution')
    require(_is_sha(meta.get('mask_sha256')), 'condition.mask_sha256 must be a 64-hex sha256')
    require(_is_number(meta.get('scale')) and float(meta['scale']) > 0,
            'condition.scale (pixels per reference unit) must be positive')
    return meta


def _compare_values(ref, cand, path, tol, mismatches, checks):
    if isinstance(ref, dict) and isinstance(cand, dict):
        for key in sorted(set(ref) | set(cand)):
            child = f'{path}.{key}' if path else key
            if key not in ref or key not in cand:
                mismatches.append({'path': child,
                                   'ref': ref.get(key, '<missing>'),
                                   'cand': cand.get(key, '<missing>'),
                                   'reason': 'missing on one side'})
            else:
                _compare_values(ref[key], cand[key], child, tol, mismatches, checks)
    elif isinstance(ref, list) and isinstance(cand, list):
        if len(ref) != len(cand):
            mismatches.append({'path': path, 'ref': len(ref), 'cand': len(cand),
                               'reason': 'length differs'})
            return
        for index, (a, b) in enumerate(zip(ref, cand)):
            _compare_values(a, b, f'{path}[{index}]', tol, mismatches, checks)
    elif _is_number(ref) and _is_number(cand):
        checks.append(path)
        if not math.isclose(float(ref), float(cand), rel_tol=tol, abs_tol=tol):
            mismatches.append({'path': path, 'ref': ref, 'cand': cand,
                               'reason': f'numeric mismatch beyond tolerance {tol}'})
    elif ref != cand or type(ref) is not type(cand):
        mismatches.append({'path': path, 'ref': ref, 'cand': cand, 'reason': 'value differs'})
    else:
        checks.append(path)


def check_same_conditions(ref_meta, cand_meta, tol=1e-6):
    """Check that reference and candidate share fixed view/camera/render/crop/mask/scale."""
    validate_condition_meta(ref_meta)
    validate_condition_meta(cand_meta)
    require(_is_number(tol) and tol >= 0, 'tolerance must be a non-negative number')
    keys = ('view', 'camera', 'render', 'lighting', 'crop', 'mask_sha256', 'scale')
    mismatches = []
    checks = []
    for key in keys:
        _compare_values(ref_meta[key], cand_meta[key], key, float(tol), mismatches, checks)
    report = {
        'schema': CONDITIONS_SCHEMA,
        'ok': not mismatches,
        'mismatches': mismatches,
        'checked': list(keys),
        'tolerance': float(tol),
        'ref_sha256': sha256_bytes(_canonical_bytes(ref_meta)),
        'cand_sha256': sha256_bytes(_canonical_bytes(cand_meta)),
    }
    return report


# Stop / rollback decision

def evaluate_stop(prev, cur, threshold_pp=STOP_THRESHOLD_PP, key_dimensions=None, tolerance=0.0):
    """Apply the contract stop rule between two consecutive measured rounds.

    >= threshold_pp gain and no key regression -> continue
    < threshold_pp -> stop_review (re-evaluate, then stop the route)
    regression of complete score or key dimensions -> rollback to best checkpoint
    """
    require(isinstance(prev, dict) and isinstance(cur, dict), 'prev and cur must be records')
    require(prev.get('target_id') == cur.get('target_id'), 'records belong to different targets')
    require(cur.get('branch') in BRANCHES, 'cur record has invalid branch')
    branch = cur['branch']
    require(_is_number(threshold_pp) and threshold_pp >= 0, 'threshold_pp must be non-negative')
    out = {
        'schema': STOP_SCHEMA,
        'target_id': cur['target_id'],
        'branch': branch,
        'prev_round': prev.get('round'),
        'round': cur.get('round'),
        'threshold_pp': float(threshold_pp),
        'gain_pp': None,
        'key_regressions': [],
        'reasons': [],
        'decision': 'pending',
    }
    prev_sim = prev.get('similarity')
    cur_sim = cur.get('similarity')
    if prev_sim is None or cur_sim is None:
        out['reasons'] = ['complete similarity is missing (pending blind review or subscores)']
        return out
    if (prev.get('score_version') != cur.get('score_version')
            or prev.get('weights') != cur.get('weights')
            or prev.get('reference_range', 'default') != cur.get('reference_range', 'default')):
        out['decision'] = 'new_segment'
        out['reasons'] = ['score_version, weights or reference_range changed; segments are not comparable']
        return out
    gain = _round4(float(cur_sim) - float(prev_sim))
    out['gain_pp'] = gain
    dims = tuple(key_dimensions) if key_dimensions is not None else KEY_DIMENSIONS[branch]
    prev_sub = prev.get('subscores') or {}
    cur_sub = cur.get('subscores') or {}
    regressions = []
    for dim in dims:
        a, b = prev_sub.get(dim), cur_sub.get(dim)
        if _is_number(a) and _is_number(b) and float(b) < float(a) - float(tolerance):
            regressions.append({'dimension': dim, 'prev': a, 'cur': b,
                                'delta': _round4(float(b) - float(a))})
    out['key_regressions'] = regressions
    if float(cur_sim) < float(prev_sim) or regressions:
        out['decision'] = 'rollback'
        reasons = []
        if float(cur_sim) < float(prev_sim):
            reasons.append('overall similarity decreased')
        if regressions:
            reasons.append('key dimension regressed: ' +
                           ', '.join(item['dimension'] for item in regressions))
        out['reasons'] = reasons
    elif gain >= float(threshold_pp) - 1e-9:
        out['decision'] = 'continue'
        out['reasons'] = [f'gain {gain} pp >= threshold {threshold_pp} pp and no key regression']
    else:
        out['decision'] = 'stop_review'
        out['reasons'] = [f'gain {gain} pp < threshold {threshold_pp} pp; re-evaluate then stop this route']
    return out


# Append-only history ledger (hash-chained JSONL)

def _entry_hash(seq, prev, record):
    return sha256_bytes(_canonical_bytes({'seq': seq, 'prev': prev, 'record': record}))


def verify_history(path):
    """Verify the hash chain of an append-only score history file."""
    target = Path(path)
    require(target.is_file(), f'history file not found: {target}')
    data = target.read_bytes()
    if data and not data.endswith(b'\n'):
        raise ScoreError('history file does not end with a newline')
    lines = data.splitlines()
    prev = ZERO_HASH
    for index, line in enumerate(lines, 1):
        try:
            obj = json.loads(line.decode('utf-8'))
        except Exception as exc:
            raise ScoreError(f'history line {index} is not valid JSON: {exc}') from exc
        require(isinstance(obj, dict), f'history line {index} must be an object')
        require(obj.get('seq') == index, f'history line {index}: seq mismatch (rewritten or reordered)')
        require(obj.get('prev') == prev, f'history line {index}: prev hash mismatch (rewritten)')
        record = obj.get('record')
        require(isinstance(record, dict), f'history line {index}: missing record')
        expected = _entry_hash(index, prev, record)
        require(obj.get('entry_hash') == expected,
                f'history line {index}: entry hash mismatch (content rewritten)')
        prev = expected
    return {
        'ok': True,
        'schema': 'score_history_verify.v1',
        'entries': len(lines),
        'head': prev if lines else ZERO_HASH,
        'history_sha256': sha256_bytes(data),
    }


def _load_entries(path):
    target = Path(path)
    if not target.exists():
        return []
    verify_history(target)
    lines = target.read_bytes().splitlines()
    return [json.loads(line.decode('utf-8')) for line in lines]


def _heads(entries):
    heads = {}
    for obj in entries:
        rec = obj['record']
        key = (rec['round'], rec['target_id'])
        heads[key] = (obj['entry_hash'], obj['seq'], rec)
    return heads


def append_record(history_path, raw_record):
    """Validate, compute and append one immutable record to the history ledger."""
    target = Path(history_path)
    existing = target.read_bytes() if target.exists() else b''
    entries = _load_entries(target) if target.exists() else []
    if existing and not existing.endswith(b'\n'):
        raise ScoreError('existing history does not end with a newline; refusing to append')
    computed = compute_record(raw_record)
    key = (computed['round'], computed['target_id'])
    head = _heads(entries).get(key)
    supersedes = computed.get('supersedes')
    if head is not None:
        head_hash, _, head_rec = head
        require(supersedes is not None,
                f'duplicate round {computed["round"]} for {computed["target_id"]}: append a revision '
                f'with supersedes={head_hash} instead of rewriting history')
        require(supersedes == head_hash,
                'supersedes must equal the current head entry hash for this round and target')
        require(computed['asset_hash'] == head_rec['asset_hash'],
                'asset_hash changed: a revised asset needs a new round, not a revision of this point')
        require(computed['score_version'] == head_rec['score_version'],
                'score_version changed: append a new round to start a new segment')
        require(computed['weights'] == head_rec['weights'],
                'weights changed: requires a new score_version and a new round')
        require(computed['reference_range'] == head_rec['reference_range'],
                'reference_range changed: append a new round to start a new segment')
    else:
        require(supersedes is None, 'supersedes given but no existing record for this round and target')
    seq = len(entries) + 1
    prev = entries[-1]['entry_hash'] if entries else ZERO_HASH
    entry_hash = _entry_hash(seq, prev, computed)
    line = json.dumps({'seq': seq, 'prev': prev, 'record': computed, 'entry_hash': entry_hash},
                      ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf-8') + b'\n'
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('ab') as handle:
        handle.write(line)
        handle.flush()
    after = target.read_bytes()
    require(after.startswith(existing), 'append unexpectedly rewrote existing history bytes')
    verify_history(target)
    return {
        'schema': 'score_append.v1',
        'entry_hash': entry_hash,
        'seq': seq,
        'record': computed,
    }


# Curve construction (JSON / CSV / PNG)

def _breakpoint_reasons(prev, cur):
    reasons = []
    if prev.get('score_version') != cur.get('score_version'):
        reasons.append(f'score_version {prev.get("score_version")} -> {cur.get("score_version")}')
    if prev.get('weights') != cur.get('weights'):
        reasons.append('weights changed')
    if prev.get('reference_range', 'default') != cur.get('reference_range', 'default'):
        reasons.append(f'reference_range {prev.get("reference_range")} -> {cur.get("reference_range")}')
    return reasons


def _point_public(record, entry_hash, seq, segment, ema, regression):
    point = {
        'round': record['round'],
        'target_id': record['target_id'],
        'branch': record['branch'],
        'asset_hash': record['asset_hash'],
        'plugin_version': record['plugin_version'],
        'skill_version': record['skill_version'],
        'tool_version': record['tool_version'],
        'score_version': record['score_version'],
        'weights': copy.deepcopy(record['weights']),
        'reference_range': record.get('reference_range', 'default'),
        'subscores': copy.deepcopy(record['subscores']),
        'similarity': record.get('similarity'),
        'similarity_min': record.get('similarity_min'),
        'worst_scene': record.get('worst_scene'),
        'status': record.get('status'),
        'contour_iou': record.get('contour_iou'),
        'best_checkpoint': False,
        'event': record.get('event'),
        'evidence': copy.deepcopy(record.get('evidence')),
        'upgrades': copy.deepcopy(record.get('upgrades') or []),
        'ema': ema,
        'regression': bool(regression),
        'segment': segment,
        'scene_scores': copy.deepcopy(record.get('scene_scores') or []),
        'steps': copy.deepcopy(record.get('steps') or []),
        'entry_hash': entry_hash,
        'source_seq': seq,
        'conditions': copy.deepcopy(record.get('conditions')),
        'supersedes': record.get('supersedes'),
    }
    return point


def _target_summary(point_list):
    measured = [p for p in point_list if p.get('similarity') is not None]
    if not measured:
        return {'initial': None, 'best': None, 'latest': None}
    initial = measured[0]
    latest = measured[-1]
    best = max(measured, key=lambda p: (p['similarity'], -ROUNDS.index(p['round'])))
    def brief(p):
        return {'round': p['round'], 'similarity': p['similarity'],
                'asset_hash': p['asset_hash'], 'score_version': p['score_version']}
    return {'initial': brief(initial), 'best': brief(best), 'latest': brief(latest)}


def build_curve(history_path, caption=None):
    entries = _load_entries(history_path)
    target_order = []
    targets = {}
    weights_by_version = {}
    for obj in entries:
        rec = obj['record']
        tid = rec['target_id']
        if tid not in targets:
            targets[tid] = {'branch': rec['branch'], 'records': {}}
            target_order.append(tid)
        require(targets[tid]['branch'] == rec['branch'],
                f'target {tid} changes branch across records')
        targets[tid]['records'][rec['round']] = (obj['entry_hash'], obj['seq'], rec)
        sv = rec['score_version']
        wv = weights_by_version.setdefault(sv, {})
        branch = rec['branch']
        if branch in wv:
            require(wv[branch] == rec['weights'],
                    f'score_version {sv} is used with inconsistent weights; use a new score_version')
        else:
            wv[branch] = copy.deepcopy(rec['weights'])

    all_points = []
    breakpoints = []
    upgrade_points = []
    stop_decisions = []
    target_summaries = []
    for tid in target_order:
        branch = targets[tid]['branch']
        recs = sorted(targets[tid]['records'].items(), key=lambda kv: ROUNDS.index(kv[0]))
        segment = 0
        ema_state = None
        last_measured = None
        prev_rec = None
        prev_round = None
        target_points = []
        for rnd, (entry_hash, seq, rec) in recs:
            reasons = []
            if prev_rec is not None:
                reasons = _breakpoint_reasons(prev_rec, rec)
            new_segment = bool(reasons and prev_rec is not None)
            if new_segment:
                segment += 1
                ema_state = None
                last_measured = None
                breakpoints.append({
                    'target_id': tid,
                    'branch': branch,
                    'after_round': prev_round,
                    'at_round': rnd,
                    'from_score_version': prev_rec['score_version'],
                    'to_score_version': rec['score_version'],
                    'reasons': reasons,
                })
            sim = rec.get('similarity')
            if sim is not None:
                if ema_state is None:
                    ema = _round4(sim)
                else:
                    ema = _round4(EMA_ALPHA * float(sim) + (1.0 - EMA_ALPHA) * float(ema_state))
                ema_state = ema
            else:
                ema = None
            regression = (not new_segment and prev_rec is not None and sim is not None
                          and last_measured is not None and float(sim) < float(last_measured) - 1e-9)
            if sim is not None:
                last_measured = sim
            point = _point_public(rec, entry_hash, seq, segment, ema, regression)
            target_points.append(point)
            all_points.append(point)
            if rec.get('upgrades'):
                upgrade_points.append({
                    'target_id': tid,
                    'branch': branch,
                    'round': rnd,
                    'asset_hash': rec['asset_hash'],
                    'upgrades': copy.deepcopy(rec['upgrades']),
                    'event': rec.get('event'),
                })
            if prev_rec is not None:
                if new_segment:
                    stop_decisions.append({
                        'target_id': tid, 'branch': branch,
                        'prev_round': prev_round, 'round': rnd,
                        'decision': 'new_segment', 'gain_pp': None,
                        'reasons': reasons,
                    })
                else:
                    decision = evaluate_stop(prev_rec, rec)
                    stop_decisions.append(decision)
            prev_rec = rec
            prev_round = rnd
        for seg_index in sorted({p['segment'] for p in target_points}):
            seg_points = [p for p in target_points
                          if p['segment'] == seg_index and p['similarity'] is not None]
            if seg_points:
                best = max(seg_points, key=lambda p: (p['similarity'], -ROUNDS.index(p['round'])))
                best['best_checkpoint'] = True
        latest_point = target_points[-1] if target_points else None
        target_summaries.append({
            'target_id': tid,
            'branch': branch,
            'latest_round': latest_point['round'] if latest_point else None,
            'latest_similarity': latest_point['similarity'] if latest_point else None,
            'segments': sorted({p['segment'] for p in target_points}),
            **_target_summary(target_points),
        })
    used_rounds = {p['round'] for p in all_points}
    empty_rounds = [r for r in ROUNDS if r not in used_rounds]
    history_sha = sha256_file(history_path)
    tool_sha = sha256_file(__file__)
    data = {
        'schema': CURVE_SCHEMA,
        'caption': caption,
        'rounds': list(ROUNDS),
        'empty_rounds': empty_rounds,
        'points': all_points,
        'targets': target_summaries,
        'breakpoints': breakpoints,
        'upgrade_points': upgrade_points,
        'stop_decisions': stop_decisions,
        'weights_by_version': weights_by_version,
        'ema_alpha': EMA_ALPHA,
        'stop_threshold_pp': STOP_THRESHOLD_PP,
        'sprint_line': SPRINT_LINE,
        'reference_line': REFERENCE_LINE,
        'history_sha256': history_sha,
        'tool_sha256': tool_sha,
    }
    return data


def _csv_cell(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                          allow_nan=False)
    return value


def curve_csv_bytes(data):
    columns = ['round', 'target_id', 'branch', 'asset_hash', 'plugin_version', 'skill_version',
               'tool_version', 'score_version', 'subscores', 'similarity', 'contour_iou',
               'similarity_min', 'status', 'best_checkpoint', 'ema', 'event', 'evidence',
               'weights', 'reference_range', 'segment']
    index = {(p['target_id'], p['round']): p for p in data['points']}
    buffer = io.StringIO(newline='')
    writer = csv.writer(buffer, lineterminator='\n')
    writer.writerow(columns)
    for target in data['targets']:
        tid = target['target_id']
        branch = target['branch']
        for rnd in ROUNDS:
            point = index.get((tid, rnd))
            if point is None:
                row = {'round': rnd, 'target_id': tid, 'branch': branch}
                writer.writerow([_csv_cell(row.get(col)) for col in columns])
                continue
            row = {col: point.get(col) for col in columns}
            writer.writerow([_csv_cell(row.get(col)) for col in columns])
    return buffer.getvalue().encode('utf-8')


# --- PNG renderer ---

def _load_font(size, bold=False):
    candidates = [
        'C:/Windows/Fonts/msyhbd.ttc' if bold else 'C:/Windows/Fonts/msyh.ttc',
        'C:/Windows/Fonts/segoeuib.ttf' if bold else 'C:/Windows/Fonts/segoeui.ttf',
        'C:/Windows/Fonts/arialbd.ttf' if bold else 'C:/Windows/Fonts/arial.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf' if bold
        else '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _dashed_line(draw, p0, p1, fill, width=1, dash=7, gap=5):
    x0, y0 = p0
    x1, y1 = p1
    length = math.hypot(x1 - x0, y1 - y0)
    if length <= 0:
        return
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    pos = 0.0
    while pos < length:
        end = min(pos + dash, length)
        draw.line([(x0 + ux * pos, y0 + uy * pos), (x0 + ux * end, y0 + uy * end)],
                  fill=fill, width=width)
        pos += dash + gap


def _star(draw, cx, cy, outer, inner, fill, outline):
    points = []
    for i in range(10):
        angle = -math.pi / 2 + i * math.pi / 5
        radius = outer if i % 2 == 0 else inner
        points.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    draw.polygon(points, fill=fill, outline=outline)


def _triangle(draw, cx, cy, size, fill, outline):
    draw.polygon([(cx, cy - size), (cx - size, cy + size), (cx + size, cy + size)],
                 fill=fill, outline=outline)


def _fmt_score(value):
    if value is None:
        return '—'
    return f'{float(value):.1f}'


def render_curve_png(data, width=1600, height=980):
    image = Image.new('RGB', (width, height), (250, 250, 252))
    draw = ImageDraw.Draw(image)
    title_font = _load_font(24, bold=True)
    panel_font = _load_font(17, bold=True)
    label_font = _load_font(13)
    small_font = _load_font(11)
    tiny_font = _load_font(10)
    axis_font = _load_font(11)

    draw.text((40, 18), 'V9 composite visual similarity — R0–R11', font=title_font,
              fill=(25, 25, 32))
    draw.text((width - 520, 24),
              'raw points + EMA(α=0.3, thick) + best(★) + upgrade(purple dashed)',
              font=small_font, fill=(80, 80, 95))

    targets = data['targets']
    n = len(targets)
    if n == 3:
        panels = [(40, 66, 760, 432), (800, 66, 760, 432), (40, 522, 1520, 432)]
    elif n == 2:
        panels = [(40, 66, 760, 800), (800, 66, 760, 800)]
    elif n == 1:
        panels = [(40, 66, 1520, 800)]
    else:
        panels = [(40 + (i % 2) * 780, 66 + (i // 2) * 470, 760, 432) for i in range(n)]

    palette = [(38, 102, 210), (28, 150, 120), (176, 84, 190), (220, 120, 40),
               (60, 170, 200), (180, 60, 70), (110, 110, 110), (150, 170, 30)]
    point_index = {}
    for p in data['points']:
        point_index.setdefault(p['target_id'], []).append(p)

    for idx, target in enumerate(targets[:len(panels)]):
        tid = target['target_id']
        branch = target['branch']
        x0, y0, pw, ph = panels[idx]
        draw.rounded_rectangle([x0, y0, x0 + pw, y0 + ph], radius=10,
                               outline=(205, 208, 216), width=2, fill=(255, 255, 255))
        head = f'{tid}  [{branch}]'
        draw.text((x0 + 16, y0 + 10), head, font=panel_font, fill=(25, 25, 32))
        left, right = x0 + 62, x0 + pw - 18
        top, bottom = y0 + 54, y0 + ph - 46
        plot_w, plot_h = right - left, bottom - top

        def xpos(round_name):
            i = ROUNDS.index(round_name)
            return left + (i + 0.5) * plot_w / len(ROUNDS)

        def ypos(value):
            return bottom - max(0.0, min(100.0, float(value))) / 100.0 * plot_h

        # plot background grid
        for tick in range(0, 101, 20):
            y = ypos(tick)
            draw.line([(left, y), (right, y)], fill=(232, 234, 240), width=1)
            draw.text((x0 + 26, y - 7), str(tick), font=axis_font, fill=(110, 110, 120))
        for rnd in ROUNDS:
            x = xpos(rnd)
            draw.line([(x, top), (x, bottom)], fill=(242, 242, 246), width=1)
            draw.text((x - 11, bottom + 9), rnd, font=axis_font, fill=(80, 80, 92))
        # sprint / reference lines
        y90, y100 = ypos(90), ypos(100)
        _dashed_line(draw, (left, y90), (right, y90), (230, 120, 20), width=2)
        draw.text((right - 110, y90 - 18), 'sprint 90', font=small_font, fill=(205, 100, 10))
        _dashed_line(draw, (left, y100), (right, y100), (120, 120, 130), width=1, dash=3, gap=4)
        draw.text((right - 86, y100 + 3), '1:1 100', font=small_font, fill=(110, 110, 120))
        # R0/R1 blank markers (—)
        for blank in ('R0', 'R1'):
            bx = xpos(blank)
            draw.text((bx - 8, top + plot_h * 0.45), '—', font=panel_font, fill=(150, 150, 160))

        points = sorted(point_index.get(tid, []), key=lambda p: ROUNDS.index(p['round']))
        scene_mode = branch == 'scene' or any(p.get('scene_scores') for p in points)
        base_color = palette[idx % len(palette)]

        if scene_mode:
            scene_ids = []
            for p in points:
                for sc in p.get('scene_scores', []):
                    if sc['scene_id'] not in scene_ids:
                        scene_ids.append(sc['scene_id'])
            # six individual scene lines
            for s_index, sid in enumerate(scene_ids[:6]):
                color = palette[s_index % len(palette)]
                seg = None
                prev_xy = None
                for p in points:
                    rows = {sc['scene_id']: sc for sc in p.get('scene_scores', [])}
                    value = rows.get(sid, {}).get('similarity')
                    if value is None:
                        prev_xy = None
                        seg = None
                        continue
                    xy = (xpos(p['round']), ypos(value))
                    if prev_xy is not None and p['segment'] == seg:
                        draw.line([prev_xy, xy], fill=color, width=1)
                    draw.ellipse([xy[0] - 2, xy[1] - 2, xy[0] + 2, xy[1] + 2], fill=color)
                    prev_xy, seg = xy, p['segment']
            # worst (min scene) dashed red
            prev_xy, seg = None, None
            for p in points:
                if p.get('similarity_min') is None:
                    prev_xy, seg = None, None
                    continue
                xy = (xpos(p['round']), ypos(p['similarity_min']))
                if prev_xy is not None and seg == p['segment']:
                    _dashed_line(draw, prev_xy, xy, (210, 45, 45), width=2, dash=5, gap=4)
                draw.rectangle([xy[0] - 3, xy[1] - 3, xy[0] + 3, xy[1] + 3],
                               outline=(210, 45, 45), fill=(255, 255, 255))
                prev_xy, seg = xy, p['segment']
            # black mean line (similarity)
            prev_xy, seg = None, None
            for p in points:
                if p.get('similarity') is None:
                    prev_xy, seg = None, None
                    continue
                xy = (xpos(p['round']), ypos(p['similarity']))
                if prev_xy is not None and seg == p['segment']:
                    draw.line([prev_xy, xy], fill=(20, 20, 25), width=4)
                prev_xy, seg = xy, p['segment']
            # EMA of mean (orange thick dashed)
            prev_xy, seg = None, None
            for p in points:
                if p.get('ema') is None:
                    prev_xy, seg = None, None
                    continue
                xy = (xpos(p['round']), ypos(p['ema']))
                if prev_xy is not None and seg == p['segment']:
                    _dashed_line(draw, prev_xy, xy, (235, 140, 20), width=3, dash=9, gap=5)
                prev_xy, seg = xy, p['segment']
            # legend (scene ids)
            lx = right - 190
            for s_index, sid in enumerate(scene_ids[:6]):
                draw.line([(lx, top + 12 + s_index * 14), (lx + 16, top + 12 + s_index * 14)],
                          fill=palette[s_index % len(palette)], width=2)
                draw.text((lx + 20, top + 5 + s_index * 14), sid[:22], font=tiny_font,
                          fill=(70, 70, 82))
        else:
            # raw point line per segment
            prev_xy, seg = None, None
            for p in points:
                if p.get('similarity') is None:
                    prev_xy, seg = None, None
                    continue
                xy = (xpos(p['round']), ypos(p['similarity']))
                if prev_xy is not None and p['segment'] == seg:
                    draw.line([prev_xy, xy], fill=base_color, width=2)
                prev_xy, seg = xy, p['segment']
            # EMA thick line per segment
            prev_xy, seg = None, None
            dark = tuple(max(0, c - 40) for c in base_color)
            for p in points:
                if p.get('ema') is None:
                    prev_xy, seg = None, None
                    continue
                xy = (xpos(p['round']), ypos(p['ema']))
                if prev_xy is not None and p['segment'] == seg:
                    draw.line([prev_xy, xy], fill=dark, width=4)
                prev_xy, seg = xy, p['segment']
        # markers (all branches)
        for p in points:
            if p.get('similarity') is None:
                continue
            xy = (xpos(p['round']), ypos(p['similarity']))
            if scene_mode:
                # mean marker small black dot unless best
                if p.get('best_checkpoint'):
                    _star(draw, xy[0], xy[1], 9, 4, (245, 190, 20), (150, 105, 0))
                elif p.get('regression'):
                    _triangle(draw, xy[0], xy[1] - 2, 5, (220, 40, 40), (140, 20, 20))
                else:
                    draw.ellipse([xy[0] - 3, xy[1] - 3, xy[0] + 3, xy[1] + 3],
                                 fill=(20, 20, 25))
            else:
                if p.get('regression'):
                    _triangle(draw, xy[0], xy[1] - 1, 6, (220, 40, 40), (140, 20, 20))
                if p.get('best_checkpoint'):
                    _star(draw, xy[0], xy[1], 10, 4.5, (245, 190, 20), (150, 105, 0))
                elif not p.get('regression'):
                    draw.ellipse([xy[0] - 4, xy[1] - 4, xy[0] + 4, xy[1] + 4],
                                 fill=(255, 255, 255), outline=base_color, width=2)
        # annotations initial / best / latest (near points; fallback top strip)
        annotated = set()
        for kind in ('initial', 'best', 'latest'):
            info = target.get(kind)
            if not info:
                continue
            p = next((q for q in points if q['round'] == info['round']), None)
            if p is None or p.get('similarity') is None:
                continue
            if scene_mode and kind != 'best' and (tid, p['round'], kind) in annotated:
                continue
            xy = (xpos(p['round']), ypos(p['similarity']))
            label = f'{kind} {p["round"]} {_fmt_score(p["similarity"])}'
            color = {'initial': (70, 110, 190), 'best': (170, 120, 0),
                     'latest': (60, 140, 90)}[kind]
            offset_y = {'initial': 10, 'best': -24, 'latest': 18}[kind]
            key = (p['round'], kind)
            if key in annotated:
                continue
            annotated.add(key)
            tx = min(max(xy[0] - 30, left + 2), right - 120)
            ty = min(max(xy[1] + offset_y, top + 2), bottom - 26)
            draw.rectangle([tx - 2, ty - 1, tx + 118, ty + 14], fill=(255, 255, 250),
                           outline=(225, 225, 232))
            draw.text((tx, ty), label, font=tiny_font, fill=color)
        # upgrade vertical purple dashed
        for up in data.get('upgrade_points', []):
            if up['target_id'] != tid:
                continue
            ux = xpos(up['round'])
            _dashed_line(draw, (ux, top), (ux, bottom), (135, 60, 200), width=2, dash=6, gap=4)
            names = ','.join(item['kind'] for item in up['upgrades'])
            draw.text((min(ux + 4, right - 96), top + 2), f'upgrade({names})',
                      font=tiny_font, fill=(120, 50, 190))
        # breakpoints gray dashed with version labels
        for bp in data.get('breakpoints', []):
            if bp['target_id'] != tid:
                continue
            at = ROUNDS.index(bp['at_round'])
            bx = left + (at / len(ROUNDS)) * plot_w
            _dashed_line(draw, (bx, top), (bx, bottom), (140, 140, 150), width=2, dash=4, gap=4)
            version = str(bp['to_score_version'])
            version_label = version if version.lower().startswith('v') else f'v{version}'
            draw.text((min(bx + 4, right - 110), top + 18),
                      version_label, font=tiny_font, fill=(100, 100, 112))
        # panel legend line
        legend = ('mean thick black · worst red dashed · EMA orange dashed'
                  if scene_mode else 'raw line · EMA thick · ★ best · ▲ regression')
        draw.text((x0 + 16, y0 + ph - 24), legend, font=tiny_font, fill=(105, 105, 118))

    if data.get('caption'):
        draw.text((40, height - 24), str(data['caption'])[:190], font=small_font,
                  fill=(120, 70, 70))
    buffer = io.BytesIO()
    image.save(buffer, format='PNG', optimize=False)
    return buffer.getvalue()


def write_curve(history_path, out_dir, caption=None):
    data = build_curve(history_path, caption=caption)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {
        'similarity_curve.json': _encode_pretty(data),
        'similarity_curve.csv': curve_csv_bytes(data),
        'similarity_curve.png': render_curve_png(data),
    }
    summary_files = {}
    for name, payload in files.items():
        target = out / name
        target.write_bytes(payload)
        summary_files[name] = {'sha256': sha256_bytes(payload), 'bytes': len(payload)}
    return {
        'schema': 'similarity_curve_bundle.v1',
        'out_dir': str(out),
        'files': summary_files,
        'rounds': list(ROUNDS),
        'points': len(data['points']),
        'targets': [t['target_id'] for t in data['targets']],
        'breakpoints': len(data['breakpoints']),
        'upgrade_points': len(data['upgrade_points']),
        'fixture_caption': caption,
    }


# CLI

def _print_json(obj):
    print(json.dumps(obj, ensure_ascii=False, sort_keys=True))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)

    p_iou = sub.add_parser('iou', help='pure silhouette IoU between binary masks')
    p_iou.add_argument('--ref')
    p_iou.add_argument('--cand')
    p_iou.add_argument('--manifest')
    p_iou.add_argument('--out')

    p_cond = sub.add_parser('conditions', help='fixed-camera same-condition check')
    p_cond.add_argument('--ref', required=True)
    p_cond.add_argument('--cand', required=True)
    p_cond.add_argument('--tol', type=float, default=1e-6)
    p_cond.add_argument('--out')

    p_score = sub.add_parser('score', help='validate/compute a score and append it to history')
    p_score.add_argument('record')
    p_score.add_argument('--history', required=True)
    p_score.add_argument('--dry-run', action='store_true')

    p_curve = sub.add_parser('curve', help='write similarity_curve.png/json/csv from history')
    p_curve.add_argument('--history', required=True)
    p_curve.add_argument('--out-dir', required=True)
    p_curve.add_argument('--caption', default=None)

    p_verify = sub.add_parser('verify', help='verify append-only score history hash chain')
    p_verify.add_argument('--history', required=True)

    p_decide = sub.add_parser('decide', help='apply stop threshold between two raw score records')
    p_decide.add_argument('--prev', required=True)
    p_decide.add_argument('--cur', required=True)
    p_decide.add_argument('--threshold', type=float, default=STOP_THRESHOLD_PP)

    args = parser.parse_args(argv)
    try:
        if args.command == 'iou':
            if args.manifest:
                require(not args.ref and not args.cand, 'use either --manifest or --ref/--cand')
                result = iou_manifest(args.manifest)
            else:
                require(args.ref and args.cand, 'iou needs --ref and --cand (or --manifest)')
                result = iou_masks(args.ref, args.cand)
            if args.out:
                _write_json(args.out, result)
            _print_json(result)
            return 0
        if args.command == 'conditions':
            ref = json.loads(Path(args.ref).read_text(encoding='utf-8'))
            cand = json.loads(Path(args.cand).read_text(encoding='utf-8'))
            report = check_same_conditions(ref, cand, tol=args.tol)
            if args.out:
                _write_json(args.out, report)
            _print_json(report)
            return 0 if report['ok'] else 1
        if args.command == 'score':
            raw = json.loads(Path(args.record).read_text(encoding='utf-8'))
            if args.dry_run:
                computed = compute_record(raw)
                result = {'schema': 'score_dry_run.v1', 'appended': False, 'record': computed}
            else:
                result = append_record(args.history, raw)
                result['appended'] = True
            _print_json(result)
            return 0
        if args.command == 'curve':
            result = write_curve(args.history, args.out_dir, caption=args.caption)
            _print_json(result)
            return 0
        if args.command == 'verify':
            result = verify_history(args.history)
            _print_json(result)
            return 0
        if args.command == 'decide':
            prev_raw = json.loads(Path(args.prev).read_text(encoding='utf-8'))
            cur_raw = json.loads(Path(args.cur).read_text(encoding='utf-8'))
            prev = compute_record(prev_raw)
            cur = compute_record(cur_raw)
            result = evaluate_stop(prev, cur, threshold_pp=args.threshold)
            _print_json(result)
            return 0
        raise ScoreError(f'unknown command: {args.command}')
    except (ScoreError, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

"""Offline fixtures for V9 gate acceptance tests (no Blender, GPU or network)."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import sys
from pathlib import Path

from PIL import Image

V9_TOOLS = Path(__file__).resolve().parents[4] / 'tests' / 'acceptance' / 'v9' / '_internal_tools'
if str(V9_TOOLS) not in sys.path:
    sys.path.insert(0, str(V9_TOOLS))

import quality_gate  # noqa: E402
import package_checks  # noqa: E402
import review_pack  # noqa: E402

FIXED_AT = '2026-12-15T09:00:00Z'
EVAL_AT = '2026-12-15T12:00:00Z'
CLASSES = ('face_closeup', 'front_full', 'side_full', 'back_full',
           'three_quarter', 'representative_pose')
COLORS = {
    'face_closeup': (220, 180, 160),
    'front_full': (40, 90, 160),
    'side_full': (60, 140, 90),
    'back_full': (150, 60, 120),
    'three_quarter': (200, 150, 40),
    'representative_pose': (90, 90, 210),
}
RENDER = {
    'engine': 'BLENDER_EEVEE',
    'resolution': [64, 48],
    'samples': 16,
    'seed': 1234,
    'lighting': {'scheme': 'neutral_studio', 'key_w': 50.0, 'fill_w': 20.0},
}
REVIEWERS = [
    {'reviewer_id': 'rev1', 'name': 'Reviewer One',
     'independent': True, 'involved_in_production': False},
    {'reviewer_id': 'rev2', 'name': 'Reviewer Two',
     'independent': True, 'involved_in_production': False},
    {'reviewer_id': 'rev3', 'name': 'Reviewer Three',
     'independent': True, 'involved_in_production': False},
]


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def write_json(path, obj):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2,
                                   allow_nan=False) + '\n').encode('utf-8'))


def make_png_bytes(color, size=(64, 48)):
    image = Image.new('RGB', size, color)
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()


def make_cameras():
    return {
        'face_closeup': {'location': [0.0, -1.2, 1.55], 'rotation': [1.5708, 0.0, 0.0],
                         'lens_mm': 85.0},
        'front_full': {'location': [0.0, -3.0, 1.0], 'rotation': [1.5708, 0.0, 0.0],
                       'lens_mm': 50.0},
        'side_full': {'location': [3.0, 0.0, 1.0], 'rotation': [1.5708, 0.0, 1.5708],
                      'lens_mm': 50.0},
        'back_full': {'location': [0.0, 3.0, 1.0], 'rotation': [1.5708, 0.0, 3.1416],
                      'lens_mm': 50.0},
        'three_quarter': {'location': [2.1, -2.1, 1.4], 'rotation': [1.48, 0.0, 0.7854],
                          'lens_mm': 50.0},
        'representative_pose': {'location': [1.8, -2.4, 1.15], 'rotation': [1.52, 0.0, 0.64],
                                'lens_mm': 45.0},
    }


def make_asset(version='r2-i02', hash_seed='v2', stage='candidate'):
    return {
        'asset_id': 'real-female-head',
        'target_id': 'real_female',
        'asset_version': version,
        'asset_hash': hashlib.sha256(('asset:' + hash_seed).encode()).hexdigest(),
        'branch': 'character',
        'stage': stage,
        'parent_version': 'r2-i01',
        'parent_asset_hash': hashlib.sha256(b'asset:v1').hexdigest(),
        'plugin_version': 'v9-test-plugin',
    }


def create_panel_report(root, pack_rel, panel_dir, report_path, *, panel_seed=7,
                        submit_count=3, score_value=5, severe=False):
    """Create a blind panel for the pack, submit reviews, aggregate a report."""
    root = Path(root)
    panel_dir = Path(panel_dir)
    panel_result = review_pack.create_panel(
        root, pack_rel, copy.deepcopy(REVIEWERS), panel_dir, panel_seed, created_at=FIXED_AT)
    tokens = json.loads((panel_dir / 'private_tokens.json').read_text(encoding='utf-8'))
    sheet = json.loads((panel_dir / 'sheet.json').read_text(encoding='utf-8'))
    dims = sheet['scoring']['dimension_keys']
    for index, reviewer in enumerate(REVIEWERS[:submit_count]):
        rid = reviewer['reviewer_id']
        scores = {dim: score_value for dim in dims}
        defect_flag = bool(severe and index == 0)
        defects = []
        if defect_flag:
            defects = [{
                'category': sheet['scoring']['defect_categories'][0],
                'slot': sheet['items'][0]['slot'],
                'note': 'deliberate failure: severe visual defect in face slot',
                'xyxy': [0, 0, 8, 8],
            }]
        submission = {
            'sheet_id': sheet['sheet_id'],
            'reviewer_id': rid,
            'token': tokens[rid],
            'scores': scores,
            'severe_defect': defect_flag,
            'defects': defects,
            'submitted_at': FIXED_AT,
        }
        review_pack.submit_review(panel_dir, submission)
    report = review_pack.aggregate_reviews(panel_dir, out_path=report_path,
                                           aggregated_at=FIXED_AT)
    return panel_result, report


def build_manifest(root, asset, pack_sha, report_file_sha, user_record_file_sha,
                   artifacts):
    steps = [
        {'seq': 1, 'stage': 'draft', 'asset_hash': asset['asset_hash'],
         'asset_version': asset['asset_version'], 'at': '2026-12-15T08:00:00Z',
         'evidence': [{'id': 'blend', 'sha256': artifacts['blend']['sha256']}]},
        {'seq': 2, 'stage': 'candidate', 'asset_hash': asset['asset_hash'],
         'asset_version': asset['asset_version'], 'at': '2026-12-15T08:10:00Z',
         'evidence': [{'id': 'blend', 'sha256': artifacts['blend']['sha256']}]},
        {'seq': 3, 'stage': 'tech-pass', 'asset_hash': asset['asset_hash'],
         'asset_version': asset['asset_version'], 'at': '2026-12-15T08:20:00Z',
         'evidence': [
             {'id': 'tech_report', 'sha256': artifacts['tech_report']['sha256']},
             {'id': 'texture_report', 'sha256': artifacts['texture_report']['sha256']},
             {'id': 'deformation_report', 'sha256': artifacts['deformation_report']['sha256']},
         ]},
        {'seq': 4, 'stage': 'visual-pass', 'asset_hash': asset['asset_hash'],
         'asset_version': asset['asset_version'], 'at': '2026-12-15T08:35:00Z',
         'review_report_sha256': report_file_sha,
         'evidence': [
             {'id': 'review_pack', 'sha256': artifacts['review_pack']['sha256']},
             {'id': 'review_report', 'sha256': artifacts['review_report']['sha256']},
         ]},
        {'seq': 5, 'stage': 'user-accepted', 'asset_hash': asset['asset_hash'],
         'asset_version': asset['asset_version'], 'at': '2026-12-15T10:05:00Z',
         'user_record_sha256': user_record_file_sha,
         'evidence': [{'id': 'user_record', 'sha256': artifacts['user_record']['sha256']}]},
    ]
    return {
        'schema': 'asset_manifest.v1',
        'asset_id': asset['asset_id'],
        'target_id': asset['target_id'],
        'branch': asset['branch'],
        'asset_version': asset['asset_version'],
        'asset_hash': asset['asset_hash'],
        'parent_version': asset['parent_version'],
        'parent_asset_hash': asset['parent_asset_hash'],
        'input_line': 'reference',
        'references': [
            {'id': 'real.face', 'sha256': hashlib.sha256(b'reference-real-face').hexdigest()},
            {'id': 'real.front', 'sha256': hashlib.sha256(b'reference-real-front').hexdigest()},
        ],
        'tool_version': 'blender-kit@test-1.0',
        'plugin_version': 'v9-test-plugin',
        'model': {'name': 'procedural-test', 'source': 'internal', 'license': 'internal'},
        'seed': RENDER['seed'],
        'effective_params': {'resolution': [64, 48], 'workflow': 'unit-test'},
        'resources': {'gpu_used': False, 'gpu_peak_mb': 0, 'elapsed_s': 12.5},
        'created_at': FIXED_AT,
        'steps': steps,
        'artifacts': [artifacts[key] for key in (
            'blend', 'tech_report', 'texture_report', 'deformation_report',
            'review_pack', 'review_report', 'user_record')],
        'invalidated_artifacts': [{
            'artifact_id': 'old_broken_texture',
            'path': 'artifacts/old_broken_texture.bin',
            'sha256': sha256_file(Path(root) / 'artifacts/old_broken_texture.bin'),
            'reason': 'near-black texture content check failed; kept for evidence',
            'invalidated_at': '2026-12-15T07:50:00Z',
        }],
    }


def build_scene(workdir):
    """Build a complete, internally consistent fixture workspace."""
    work = Path(workdir)
    root = work / 'root'
    root.mkdir(parents=True, exist_ok=True)
    (root / 'artifacts').mkdir(exist_ok=True)
    (root / 'pack_images').mkdir(exist_ok=True)
    asset = make_asset()
    cameras = make_cameras()

    images = {}
    for class_id in CLASSES:
        rel = f'pack_images/{class_id}.png'
        data = make_png_bytes(COLORS[class_id])
        (root / rel).write_bytes(data)
        images[class_id] = {
            'path': rel,
            'sha256': sha256_bytes(data),
            'width': 64,
            'height': 48,
            'camera': copy.deepcopy(cameras[class_id]),
            'asset_version': asset['asset_version'],
            'asset_hash': asset['asset_hash'],
            'generated_at': FIXED_AT,
        }
    pack = {
        'schema': 'review_pack.v1',
        'target_id': asset['target_id'],
        'branch': asset['branch'],
        'asset_hash': asset['asset_hash'],
        'asset_version': asset['asset_version'],
        'plugin_version': asset['plugin_version'],
        'created_at': FIXED_AT,
        'render': copy.deepcopy(RENDER),
        'production': {'method': 'procedural-test', 'contributors': ['builder-a']},
        'images': images,
    }
    write_json(root / 'review_pack.json', pack)
    pack_sha = sha256_file(root / 'review_pack.json')

    artifact_bytes = {
        'artifacts/scene.blend': b'BLENDER-v9-test-scene',
        'artifacts/tech_report.json': json.dumps(
            {'mesh': {'manifold': True, 'non_manifold_edges': 0}}).encode('utf-8'),
        'artifacts/texture_report.json': json.dumps(
            {'texture': {'near_black': False, 'unique_colors': 512}}).encode('utf-8'),
        'artifacts/deformation_report.json': json.dumps(
            {'pose': 'representative', 'visible_interpenetration': 0}).encode('utf-8'),
        'artifacts/old_broken_texture.bin': b'old near-black bake kept as failed evidence',
    }
    for rel, data in artifact_bytes.items():
        (root / rel).write_bytes(data)

    panel_pass, report_pass = create_panel_report(
        root, 'review_pack.json', work / 'panel_pass', root / 'review_report.json',
        panel_seed=7, submit_count=3, score_value=5, severe=False)
    report_file_sha = sha256_file(root / 'review_report.json')

    report_fail_sha = None
    report_fail = None
    # deliberate-failure panels are built separately by tests via these files when needed
    user_verbatim = ('看过了正面、侧面、背面和脸特写，这一版可以，按这个交付。')
    user_record = {
        'schema': 'user_record.v1',
        'record_id': 'user-20261215-01',
        'asset_hash': asset['asset_hash'],
        'asset_version': asset['asset_version'],
        'source': 'user_verbatim',
        'speaker_role': 'user',
        'verbatim': user_verbatim,
        'decision': 'accept',
        'recorded_at': '2026-12-15T10:00:00Z',
        'channel': 'chat',
        'review_report_sha256': quality_gate.record_sha256(report_pass),
    }
    write_json(root / 'user_record.json', user_record)

    artifacts = {
        'blend': {'id': 'blend', 'path': 'artifacts/scene.blend',
                  'kind': 'blend', 'sha256': sha256_file(root / 'artifacts/scene.blend')},
        'tech_report': {'id': 'tech_report', 'path': 'artifacts/tech_report.json',
                        'kind': 'tech_report',
                        'sha256': sha256_file(root / 'artifacts/tech_report.json')},
        'texture_report': {'id': 'texture_report', 'path': 'artifacts/texture_report.json',
                           'kind': 'texture_report',
                           'sha256': sha256_file(root / 'artifacts/texture_report.json')},
        'deformation_report': {
            'id': 'deformation_report', 'path': 'artifacts/deformation_report.json',
            'kind': 'deformation_report',
            'sha256': sha256_file(root / 'artifacts/deformation_report.json')},
        'review_pack': {'id': 'review_pack', 'path': 'review_pack.json',
                        'kind': 'review_pack', 'sha256': pack_sha},
        'review_report': {'id': 'review_report', 'path': 'review_report.json',
                          'kind': 'review_report', 'sha256': report_file_sha},
        'user_record': {'id': 'user_record', 'path': 'user_record.json',
                        'kind': 'user_record',
                        'sha256': sha256_file(root / 'user_record.json')},
    }
    manifest = build_manifest(root, asset, pack_sha, report_file_sha,
                              artifacts['user_record']['sha256'], artifacts)
    write_json(root / 'asset_manifest.json', manifest)

    registry = {
        'schema': 'camera_registry.v1',
        'target_id': asset['target_id'],
        'branch': asset['branch'],
        'render': copy.deepcopy(RENDER),
        'cameras': copy.deepcopy(cameras),
    }
    write_json(root / 'camera_registry.json', registry)

    readings = {
        'readings': [
            {'id': 'mesh.manifold', 'status': 'pass',
             'asset_hash': asset['asset_hash'], 'asset_version': asset['asset_version'],
             'tool': 'blender_scene_query', 'value': {'non_manifold_edges': 0},
             'artifacts': [{'id': 'mesh_report', 'path': 'artifacts/tech_report.json',
                            'sha256': artifacts['tech_report']['sha256']}]},
            {'id': 'material.texture_content', 'status': 'pass',
             'asset_hash': asset['asset_hash'], 'asset_version': asset['asset_version'],
             'tool': 'texture_content_report', 'value': {'near_black': False},
             'artifacts': [{'id': 'texture_report', 'path': 'artifacts/texture_report.json',
                            'sha256': artifacts['texture_report']['sha256']}]},
            {'id': 'deformation.visible_interpenetration', 'status': 'pass',
             'asset_hash': asset['asset_hash'], 'asset_version': asset['asset_version'],
             'tool': 'deformation_probe', 'value': {'visible': 0},
             'artifacts': [{'id': 'deformation_report',
                            'path': 'artifacts/deformation_report.json',
                            'sha256': artifacts['deformation_report']['sha256']}]},
        ],
        'required': ['mesh.manifold', 'material.texture_content',
                     'deformation.visible_interpenetration'],
    }
    return {
        'work': work,
        'root': root,
        'asset': asset,
        'cameras': cameras,
        'render': copy.deepcopy(RENDER),
        'pack': pack,
        'pack_sha': pack_sha,
        'report': report_pass,
        'report_path': root / 'review_report.json',
        'report_file_sha': report_file_sha,
        'panel_dir': work / 'panel_pass',
        'user_record': user_record,
        'user_record_path': root / 'user_record.json',
        'manifest': manifest,
        'manifest_path': root / 'asset_manifest.json',
        'registry': registry,
        'registry_path': root / 'camera_registry.json',
        'tech_readings': readings,
    }


def expected_for(scene):
    return {'pack_sha256': scene['pack_sha'],
            'sheet_sha256': scene['report']['sheet_sha256']}


def copy_tree(src, dst):
    import shutil
    shutil.copytree(Path(src), Path(dst))
    return Path(dst)

"""Normal and intentional-failure tests for tests/acceptance/v9/_internal_tools/review_pack.py.

All packs, images, reviewer identities and scores in this file are synthetic
fixtures generated in temporary directories. They are not real assets, not real
blind reviews and never claim user acceptance.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve()
while not (REPO / 'tools').is_dir():
    REPO = REPO.parent
TOOL = REPO / 'tests' / 'acceptance' / 'v9' / '_internal_tools' / 'review_pack.py'
SPEC = importlib.util.spec_from_file_location('v9_review_pack', TOOL)
rp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rp)

CHAR_CLASSES = list(rp.CHARACTER_REQUIRED)
SCENE_CLASSES = list(rp.SCENE_REQUIRED)
CREATED = '2026-12-15T00:00:00Z'
SUBMITTED = '2026-12-15T02:00:00Z'
AGGREGATED = '2026-12-15T03:00:00Z'


def sha(text):
    if isinstance(text, bytes):
        return hashlib.sha256(text).hexdigest()
    return hashlib.sha256(str(text).encode('utf-8')).hexdigest()


def make_pack(root, branch='character', asset_hash=None, asset_version='asset-r1',
              target_id=None, production=None, seed=7, size=(96, 64), tag='a'):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    images_dir = root / 'images'
    images_dir.mkdir(exist_ok=True)
    classes = CHAR_CLASSES if branch == 'character' else SCENE_CLASSES
    asset_hash = asset_hash or sha(f'asset-{branch}-{asset_version}-{tag}')
    target_id = target_id or ('char_fixture' if branch == 'character' else 'scene_fixture')
    images = {}
    for index, class_id in enumerate(classes):
        image = Image.new('RGB', size, (40 + index * 20, 80, 120 + index * 10))
        draw = ImageDraw.Draw(image)
        draw.rectangle([4, 4, 20 + index * 5, 20 + index * 3], fill=(250, 200, 40))
        draw.line([(0, 0), (size[0] - 1, size[1] - 1)], fill=(255, 255, 255), width=2)
        path = images_dir / f'{class_id}-{tag}.png'
        image.save(path)
        data = path.read_bytes()
        images[class_id] = {
            'path': f'images/{class_id}-{tag}.png',
            'sha256': sha(data),
            'width': size[0],
            'height': size[1],
            'camera': {
                'location': [0.0, -4.0 - index, 1.4],
                'rotation': [1.5708, 0.0, 0.1 * index],
                'lens_mm': 50.0,
            },
            'asset_version': asset_version,
            'asset_hash': asset_hash,
            'generated_at': CREATED,
        }
    pack = {
        'schema': 'review_pack.v1',
        'target_id': target_id,
        'branch': branch,
        'asset_hash': asset_hash,
        'asset_version': asset_version,
        'plugin_version': '0.1.9-fixture',
        'created_at': CREATED,
        'render': {
            'engine': 'CYCLES',
            'resolution': [size[0], size[1]],
            'samples': 32,
            'seed': seed,
            'lighting': {'setup': 'fixture-neutral'},
        },
        'images': images,
    }
    if production is not None:
        pack['production'] = production
    pack_path = root / 'pack.json'
    write_pack(root, pack, pack_path)
    return root, pack_path, pack


def write_pack(root, pack, name='pack.json'):
    path = Path(root) / name
    path.write_text(json.dumps(pack, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                    encoding='utf-8')
    return path


def reviewers_fixture(ids=('R1', 'R2', 'R3')):
    return [{'reviewer_id': rid, 'name': f'fixture-reviewer-{rid}',
             'independent': True, 'involved_in_production': False} for rid in ids]


def read_private_tokens(panel_dir):
    return json.loads((Path(panel_dir) / 'private_tokens.json').read_text(encoding='utf-8'))


def make_submission(panel, sheet, rid, token, scores=None, severe=False, defects=None, **extra):
    if scores is None:
        scores = {dim: 4 for dim in sheet['scoring']['dimension_keys']}
    sub = {
        'sheet_id': sheet['sheet_id'],
        'reviewer_id': rid,
        'token': token,
        'scores': scores,
        'severe_defect': severe,
        'defects': [] if defects is None else defects,
        'submitted_at': SUBMITTED,
    }
    sub.update(extra)
    return sub


def create_fixture_panel(root, branch='character', seed=3, reviewer_ids=('R1', 'R2', 'R3'),
                         production=None, tag='a'):
    root = Path(root)
    pack_root, pack_path, pack = make_pack(root / 'asset', branch=branch, production=production,
                                           tag=tag, target_id=f'{branch}_fixture')
    reviewers = reviewers_fixture(reviewer_ids)
    panel_dir = root / 'panel'
    summary = rp.create_panel(pack_root, pack_path, reviewers, panel_dir, seed,
                              created_at=CREATED)
    panel = json.loads((panel_dir / 'panel.json').read_text(encoding='utf-8'))
    sheet = json.loads((panel_dir / 'sheet.json').read_text(encoding='utf-8'))
    return {
        'root': root, 'pack_root': pack_root, 'pack_path': pack_path, 'pack': pack,
        'panel_dir': panel_dir, 'panel': panel, 'sheet': sheet, 'summary': summary,
        'tokens': read_private_tokens(panel_dir),
    }


def submit_all(fx, score_map):
    """score_map: reviewer_id -> scores dict (or callable sheet->dict)."""
    for rid, scores in score_map.items():
        if callable(scores):
            scores = scores(fx['sheet'])
        rp.submit_review(fx['panel_dir'],
                         make_submission(fx['panel'], fx['sheet'], rid, fx['tokens'][rid], scores))


class ValidationTests(unittest.TestCase):
    def test_character_and_scene_valid_packs(self):
        with tempfile.TemporaryDirectory() as td:
            root, pack_path, pack = make_pack(Path(td) / 'char', 'character')
            result = rp.validate_pack(root, pack_path)['summary']
            self.assertTrue(result['ok'])
            self.assertEqual(result['image_count'], 6)
            self.assertEqual(result['required_classes'], sorted(CHAR_CLASSES))
            self.assertEqual(result['asset_hash'], pack['asset_hash'])
            self.assertEqual(result['pack_sha256'], sha(pack_path.read_bytes()))
            root, pack_path, pack = make_pack(Path(td) / 'scene', 'scene')
            result = rp.validate_pack(root, pack_path)['summary']
            self.assertTrue(result['ok'])
            self.assertEqual(result['image_count'], 4)
            self.assertEqual(result['required_classes'], sorted(SCENE_CLASSES))

    def test_missing_extra_and_wrong_branch_classes(self):
        with tempfile.TemporaryDirectory() as td:
            root, pack_path, pack = make_pack(Path(td) / 'char', 'character')
            del pack['images']['back_full']
            write_pack(root, pack)
            with self.assertRaises(rp.ReviewError) as ctx:
                rp.validate_pack(root, pack_path)
            self.assertIn('missing required', str(ctx.exception))

            root, pack_path, pack = make_pack(Path(td) / 'char2', 'character')
            pack['images']['garbage'] = copy.deepcopy(pack['images']['front_full'])
            write_pack(root, pack)
            with self.assertRaises(rp.ReviewError):
                rp.validate_pack(root, pack_path)

            root, pack_path, pack = make_pack(Path(td) / 'char3', 'character')
            pack['images']['top_down_axonometric'] = copy.deepcopy(pack['images']['front_full'])
            write_pack(root, pack)
            with self.assertRaises(rp.ReviewError):
                rp.validate_pack(root, pack_path)

    def test_hash_dimension_and_metadata_failures(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            # hash mismatch
            root, pack_path, pack = make_pack(base / 'h', 'character')
            Image.new('RGB', (96, 64), (1, 2, 3)).save(root / 'images' / 'front_full-a.png')
            with self.assertRaises(rp.ReviewError) as ctx:
                rp.validate_pack(root, pack_path)
            self.assertIn('hash mismatch', str(ctx.exception))
            # recorded size differs from render resolution
            root, pack_path, pack = make_pack(base / 's1', 'character')
            pack['images']['front_full']['width'] = 95
            write_pack(root, pack)
            with self.assertRaises(rp.ReviewError):
                rp.validate_pack(root, pack_path)
            # decoded size differs from declared
            root, pack_path, pack = make_pack(base / 's2', 'character')
            pack['render']['resolution'] = [97, 64]
            for entry in pack['images'].values():
                entry['width'] = 97
            write_pack(root, pack)
            with self.assertRaises(rp.ReviewError):
                rp.validate_pack(root, pack_path)
            # missing camera / bad seed / bad generated_at / image asset hash
            mutations = [
                lambda p: p['images']['front_full'].pop('camera'),
                lambda p: p['render'].__setitem__('seed', 'seven'),
                lambda p: p['images']['front_full'].__setitem__('generated_at', 'yesterday'),
                lambda p: p['images']['front_full'].__setitem__('asset_hash', 'b' * 64),
                lambda p: p['images']['front_full'].__setitem__('asset_version', 'other'),
                lambda p: p['render'].__setitem__('lighting', {}),
                lambda p: p.__setitem__('asset_hash', 'nothex'),
                lambda p: p.__setitem__('created_at', 'not-a-date'),
            ]
            for index, mutate in enumerate(mutations):
                root, pack_path, pack = make_pack(base / f'm{index}', 'character')
                mutate(pack)
                write_pack(root, pack)
                with self.assertRaises(rp.ReviewError, msg=f'mutation {index}'):
                    rp.validate_pack(root, pack_path)

    def test_path_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root, pack_path, pack = make_pack(base / 'root', 'character')
            Image.new('RGB', (96, 64), (9, 9, 9)).save(base / 'outside.png')
            pack['images']['front_full']['path'] = '../outside.png'
            write_pack(root, pack)
            with self.assertRaises(rp.ReviewError) as ctx:
                rp.validate_pack(root, pack_path)
            self.assertIn('escapes', str(ctx.exception))


class PanelTests(unittest.TestCase):
    def test_sheet_blinds_method_versions_and_class_names(self):
        with tempfile.TemporaryDirectory() as td:
            classes = sorted(CHAR_CLASSES)
            seed = next(s for s in range(100)
                        if (lambda o: (random.Random(s).shuffle(o), o)[1])(classes[:]) != classes)
            prod = {'method': 'AI-assisted procedural hybrid SECRET_METHOD_XYZ',
                    'contributors': ['alice', 'bob']}
            fx = create_fixture_panel(Path(td), 'character', seed=seed, production=prod)
            sheet_text = (fx['panel_dir'] / 'sheet.json').read_text(encoding='utf-8')
            panel_text = (fx['panel_dir'] / 'panel.json').read_text(encoding='utf-8')
            sheet = fx['sheet']
            self.assertEqual(sheet['schema'], 'blind_review_sheet.v1')
            self.assertEqual(sheet['asset_hash'], fx['pack']['asset_hash'])
            self.assertEqual(sheet['pack_sha256'], sha(fx['pack_path'].read_bytes()))
            self.assertEqual(sheet['branch'], 'character')
            self.assertEqual(sheet['scoring']['dimension_keys'], list(rp.CHARACTER_DIMENSIONS))
            self.assertEqual(len(sheet['items']), 6)
            for forbidden in ('SECRET_METHOD_XYZ', 'AI-assisted', '0.1.9-fixture', 'asset-r1',
                              *CHAR_CLASSES):
                self.assertNotIn(forbidden, sheet_text)
            for rid, token in fx['tokens'].items():
                self.assertNotIn(token, sheet_text)
                self.assertNotIn(token, panel_text)
            self.assertIn('token_sha256', panel_text)
            self.assertIn('reviewers', panel_text)
            expected_order = classes[:]
            random.Random(seed).shuffle(expected_order)
            actual_order = [fx['panel']['slots'][f'S{i + 1:02d}']['image_class']
                            for i in range(6)]
            self.assertEqual(actual_order, expected_order)
            self.assertEqual(sorted(actual_order), classes)
            for item in sheet['items']:
                slot_path = fx['panel_dir'] / item['file']
                self.assertTrue(slot_path.is_file())
                self.assertEqual(sha(slot_path.read_bytes()), item['sha256'])
                slot_meta = fx['panel']['slots'][item['slot']]
                original = fx['pack']['images'][slot_meta['image_class']]
                self.assertEqual(item['sha256'], original['sha256'])
            self.assertEqual(fx['panel']['sheet_sha256'],
                             sha((fx['panel_dir'] / 'sheet.json').read_bytes()))

    def test_scene_pack_four_slot_sheet(self):
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td), 'scene', seed=5)
            self.assertEqual(len(fx['sheet']['items']), 4)
            self.assertEqual(fx['sheet']['scoring']['dimension_keys'], list(rp.SCENE_DIMENSIONS))
            self.assertEqual(sorted(s['image_class'] for s in fx['panel']['slots'].values()),
                             sorted(SCENE_CLASSES))

    def test_reviewer_validation(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root, pack_path, pack = make_pack(base / 'asset', 'character')
            bad_sets = [
                ([{'reviewer_id': 'R1', 'independent': False, 'involved_in_production': False}], False),
                ([{'reviewer_id': 'R1', 'independent': True, 'involved_in_production': True}], False),
                ([{'reviewer_id': 'R1', 'independent': True, 'involved_in_production': False},
                  {'reviewer_id': 'R1', 'independent': True, 'involved_in_production': False}], False),
            ]
            for index, (reviewers, _) in enumerate(bad_sets):
                with self.assertRaises(rp.ReviewError):
                    rp.create_panel(root, pack_path, reviewers, base / f'panel{index}', 1,
                                    created_at=CREATED)
            root2, pack_path2, pack2 = make_pack(
                base / 'asset2', 'character',
                production={'method': 'manual', 'contributors': ['Alice']})
            with self.assertRaises(rp.ReviewError):
                rp.create_panel(root2, pack_path2,
                                [{'reviewer_id': 'alice', 'independent': True,
                                  'involved_in_production': False}],
                                base / 'panel_x', 1, created_at=CREATED)
            with self.assertRaises(rp.ReviewError):
                rp.create_panel(root2, pack_path2,
                                [{'reviewer_id': 'R9', 'name': 'alice', 'independent': True,
                                  'involved_in_production': False}],
                                base / 'panel_y', 1, created_at=CREATED)

    def test_panel_refuses_existing_directory(self):
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td))
            with self.assertRaises(rp.ReviewError):
                rp.create_panel(fx['pack_root'], fx['pack_path'], reviewers_fixture(),
                                fx['panel_dir'], 3, created_at=CREATED)


class SubmissionTests(unittest.TestCase):
    def test_valid_submission_stores_no_plaintext_token(self):
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td))
            rid = 'R1'
            token = fx['tokens'][rid]
            sub = make_submission(fx['panel'], fx['sheet'], rid, token,
                                  scores={dim: 4 for dim in rp.CHARACTER_DIMENSIONS})
            receipt = rp.submit_review(fx['panel_dir'], sub)
            self.assertTrue(receipt['saved'].endswith('R1.json'))
            stored_text = Path(receipt['saved']).read_text(encoding='utf-8')
            self.assertNotIn(token, stored_text)
            stored = json.loads(stored_text)
            self.assertEqual(stored['token_sha256'], sha(token))
            self.assertEqual(stored['sheet_id'], fx['sheet']['sheet_id'])
            self.assertEqual(stored['sheet_sha256'], fx['panel']['sheet_sha256'])
            self.assertEqual(stored['reviewer_id'], rid)

    def test_token_forgery_and_duplicates_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td))
            panel, sheet = fx['panel'], fx['sheet']
            good = make_submission(panel, sheet, 'R1', fx['tokens']['R1'])
            rp.submit_review(fx['panel_dir'], good)
            failures = [
                make_submission(panel, sheet, 'R1', fx['tokens']['R1']),
                make_submission(panel, sheet, 'R2', 'f' * 32),
                make_submission(panel, sheet, 'UNKNOWN', fx['tokens']['R2']),
                make_submission(panel, sheet, 'R2', fx['tokens']['R2'], sheet_id='sheet_wrong'),
            ]
            for sub in failures:
                with self.assertRaises(rp.ReviewError):
                    rp.submit_review(fx['panel_dir'], sub)
            # token of R1 cannot be reused for R2
            with self.assertRaises(rp.ReviewError):
                rp.submit_review(fx['panel_dir'],
                                 make_submission(panel, sheet, 'R2', fx['tokens']['R1']))

    def test_score_and_defect_validation(self):
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td))
            panel, sheet = fx['panel'], fx['sheet']
            token = fx['tokens']['R1']
            good_scores = {dim: 4 for dim in rp.CHARACTER_DIMENSIONS}
            bad_scores = []
            for dim in rp.CHARACTER_DIMENSIONS:
                for value in (0, 6, 4.5, True, '4', None):
                    s = dict(good_scores)
                    s[dim] = value
                    bad_scores.append(s)
            extra = dict(good_scores)
            extra['extra'] = 4
            bad_scores.append(extra)
            missing = dict(good_scores)
            missing.pop(rp.CHARACTER_DIMENSIONS[0])
            bad_scores.append(missing)
            for scores in bad_scores:
                with self.assertRaises(rp.ReviewError):
                    rp.submit_review(fx['panel_dir'],
                                     make_submission(panel, sheet, 'R1', token, scores=scores))
            bad_severe = [
                {'severe_defect': True, 'defects': []},
                {'severe_defect': False, 'defects': [
                    {'category': 'face_unrecognizable', 'slot': 'S01', 'note': 'x'}]},
                {'severe_defect': True, 'defects': [
                    {'category': 'not_a_category', 'slot': 'S01', 'note': 'x'}]},
                {'severe_defect': True, 'defects': [
                    {'category': 'face_unrecognizable', 'slot': 'S99', 'note': 'x'}]},
                {'severe_defect': True, 'defects': [
                    {'category': 'face_unrecognizable', 'slot': 'S01', 'note': '  '}]},
                {'severe_defect': True, 'defects': [
                    {'category': 'face_unrecognizable', 'slot': 'S01', 'note': 'x',
                     'xyxy': [0, 0, 999, 10]}]},
            ]
            for patch in bad_severe:
                sub = make_submission(panel, sheet, 'R1', token)
                sub.update(patch)
                with self.assertRaises(rp.ReviewError, msg=str(patch)):
                    rp.submit_review(fx['panel_dir'], sub)
            # no partial submission was stored by failures
            self.assertEqual(list((fx['panel_dir'] / 'submissions').glob('*.json')), [])


class AggregationTests(unittest.TestCase):
    def test_medians_threshold_and_pass(self):
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td))
            dims = rp.CHARACTER_DIMENSIONS
            score_map = {
                'R1': dict(zip(dims, (4, 3, 4, 5))),
                'R2': dict(zip(dims, (4, 4, 4, 4))),
                'R3': dict(zip(dims, (5, 4, 4, 4))),
            }
            submit_all(fx, score_map)
            report = rp.aggregate_reviews(fx['panel_dir'], aggregated_at=AGGREGATED)
            self.assertEqual(report['schema'], 'review_report.v1')
            self.assertEqual(report['reviewer_count'], 3)
            self.assertTrue(report['passed'])
            self.assertEqual(report['status'], 'pass')
            self.assertFalse(report['severe_defect_veto'])
            self.assertEqual(report['defects'], [])
            for dim in dims:
                self.assertAlmostEqual(report['dimensions'][dim]['median'], 4.0)
                self.assertTrue(report['dimensions'][dim]['pass'])
            self.assertEqual(report['asset_hash'], fx['pack']['asset_hash'])
            self.assertEqual(report['pack_sha256'], sha(fx['pack_path'].read_bytes()))
            self.assertEqual(report['sheet_sha256'], fx['panel']['sheet_sha256'])
            self.assertIn('user-accepted', report['note'])

    def test_even_reviewer_median_below_4_fails(self):
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td), reviewer_ids=('R1', 'R2', 'R3', 'R4'))
            dims = rp.CHARACTER_DIMENSIONS
            submit_all(fx, {rid: {dim: val for dim in dims}
                            for rid, val in (('R1', 3), ('R2', 3), ('R3', 4), ('R4', 5))})
            report = rp.aggregate_reviews(fx['panel_dir'], aggregated_at=AGGREGATED)
            self.assertEqual(report['reviewer_count'], 4)
            self.assertFalse(report['passed'])
            self.assertEqual(report['status'], 'fail_median')
            self.assertEqual(report['dimensions'][dims[0]]['median'], 3.5)

    def test_severe_defect_veto_records_location(self):
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td))
            dims = rp.CHARACTER_DIMENSIONS
            scores = {dim: 5 for dim in dims}
            submit_all(fx, {rid: dict(scores) for rid in ('R1', 'R2', 'R3')})
            defect = {'category': 'face_unrecognizable', 'slot': 'S01',
                      'note': 'eye region collapsed', 'xyxy': [2, 3, 40, 30]}
            sub = make_submission(fx['panel'], fx['sheet'], 'R2', fx['tokens']['R2'],
                                  scores=scores, severe=True, defects=[defect])
            # duplicate R2 is rejected, so use a fresh panel for the veto scenario
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td))
            scores = {dim: 5 for dim in rp.CHARACTER_DIMENSIONS}
            submit_all(fx, {'R1': dict(scores), 'R3': dict(scores)})
            defect = {'category': 'face_unrecognizable', 'slot': 'S01',
                      'note': 'eye region collapsed', 'xyxy': [2, 3, 40, 30]}
            rp.submit_review(fx['panel_dir'],
                             make_submission(fx['panel'], fx['sheet'], 'R2', fx['tokens']['R2'],
                                             scores=scores, severe=True, defects=[defect]))
            report = rp.aggregate_reviews(fx['panel_dir'], aggregated_at=AGGREGATED)
            self.assertFalse(report['passed'])
            self.assertTrue(report['severe_defect_veto'])
            self.assertEqual(report['status'], 'fail_severe_defect')
            self.assertEqual(len(report['defects']), 1)
            row = report['defects'][0]
            self.assertEqual(row['reviewer_id'], 'R2')
            self.assertEqual(row['slot'], 'S01')
            self.assertEqual(row['image_class'], fx['panel']['slots']['S01']['image_class'])
            self.assertEqual(row['note'], 'eye region collapsed')
            self.assertEqual(row['xyxy'], [2, 3, 40, 30])
            self.assertEqual(report['dimensions']['identity_features']['median'], 5.0)

    def test_insufficient_reviewers_and_validity_binding(self):
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td))
            scores = {dim: 4 for dim in rp.CHARACTER_DIMENSIONS}
            submit_all(fx, {'R1': dict(scores), 'R2': dict(scores)})
            report = rp.aggregate_reviews(fx['panel_dir'], aggregated_at=AGGREGATED)
            self.assertEqual(report['reviewer_count'], 2)
            self.assertFalse(report['passed'])
            self.assertEqual(report['status'], 'insufficient_reviewers')
            self.assertIn('3 required', ' '.join(report['reasons']))
            self.assertAlmostEqual(report['dimensions']['identity_features']['median'], 4.0)
            asset_hash = fx['pack']['asset_hash']
            pack_sha = sha(fx['pack_path'].read_bytes())
            valid = rp.review_validity(report, asset_hash, pack_sha)
            self.assertTrue(valid['valid'])
            self.assertEqual(valid['reasons'], [])
            revised = rp.review_validity(report, sha('other-asset'), pack_sha)
            self.assertFalse(revised['valid'])
            self.assertTrue(any('asset_revised' in reason for reason in revised['reasons']))
            pack_revised = rp.review_validity(report, asset_hash, sha('other-pack'))
            self.assertFalse(pack_revised['valid'])
            self.assertTrue(any('pack_revised' in reason for reason in pack_revised['reasons']))

    def test_asset_revision_invalidates_review_and_sheet(self):
        with tempfile.TemporaryDirectory() as td:
            fx = create_fixture_panel(Path(td))
            scores = {dim: 4 for dim in rp.CHARACTER_DIMENSIONS}
            submit_all(fx, {rid: dict(scores) for rid in ('R1', 'R2', 'R3')})
            report = rp.aggregate_reviews(fx['panel_dir'], aggregated_at=AGGREGATED)
            self.assertTrue(report['passed'])
            old_asset_hash = fx['pack']['asset_hash']
            old_pack_sha = sha(fx['pack_path'].read_bytes())
            root2, pack_path2, pack2 = make_pack(
                Path(td) / 'asset_v2', 'character', asset_version='asset-r2',
                target_id='character_fixture', tag='b')
            self.assertNotEqual(pack2['asset_hash'], old_asset_hash)
            new_panel_dir = Path(td) / 'panel_v2'
            rp.create_panel(root2, pack_path2, reviewers_fixture(), new_panel_dir, 4,
                            created_at=CREATED)
            new_panel = json.loads((new_panel_dir / 'panel.json').read_text(encoding='utf-8'))
            new_sheet = json.loads((new_panel_dir / 'sheet.json').read_text(encoding='utf-8'))
            new_tokens = read_private_tokens(new_panel_dir)
            validity = rp.review_validity(report, pack2['asset_hash'],
                                          sha(pack_path2.read_bytes()))
            self.assertFalse(validity['valid'])
            self.assertTrue(any('asset_revised' in r for r in validity['reasons']))
            self.assertTrue(any('pack_revised' in r for r in validity['reasons']))
            # old token + old sheet bound submission cannot enter the new panel
            with self.assertRaises(rp.ReviewError):
                rp.submit_review(new_panel_dir,
                                 make_submission(new_panel, new_sheet, 'R1', fx['tokens']['R1'],
                                                 scores=scores))
            # new token but old sheet_id also rejected
            stale_sheet = dict(new_sheet)
            stale_sheet['sheet_id'] = fx['sheet']['sheet_id']
            with self.assertRaises(rp.ReviewError):
                rp.submit_review(new_panel_dir,
                                 make_submission(new_panel, stale_sheet, 'R1', new_tokens['R1'],
                                                 scores=scores))
            # fresh reviewers on v2 pass and bind to v2
            submit_all({'panel_dir': new_panel_dir, 'panel': new_panel,
                        'sheet': new_sheet, 'tokens': new_tokens},
                       {rid: dict(scores) for rid in ('R1', 'R2', 'R3')})
            report_v2 = rp.aggregate_reviews(new_panel_dir, aggregated_at=AGGREGATED)
            self.assertTrue(report_v2['passed'])
            self.assertEqual(report_v2['asset_hash'], pack2['asset_hash'])
            self.assertFalse(rp.review_validity(report, report_v2['asset_hash'],
                                               sha(pack_path2.read_bytes()))['valid'])


class RollbackTests(unittest.TestCase):
    def _curve(self, path, points=None):
        if points is None:
            points = [
                {'target_id': 'char_fixture', 'branch': 'character', 'round': 'R2',
                 'asset_hash': sha('asset-a'), 'similarity': 60.0, 'score_version': 'v9.0',
                 'best_checkpoint': False},
                {'target_id': 'char_fixture', 'branch': 'character', 'round': 'R5',
                 'asset_hash': sha('asset-b'), 'similarity': 90.0, 'score_version': 'v9.0',
                 'best_checkpoint': True},
                {'target_id': 'char_fixture', 'branch': 'character', 'round': 'R6',
                 'asset_hash': sha('asset-c'), 'similarity': 84.0, 'score_version': 'v9.0',
                 'best_checkpoint': False},
            ]
        data = {'schema': 'similarity_curve.v1', 'history_sha256': 'c' * 64, 'points': points}
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                              encoding='utf-8')
        return data

    def test_rollback_record_and_append_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            curve_path = root / 'similarity_curve.json'
            self._curve(curve_path)
            log = root / 'rollbacks.jsonl'
            first = rp.rollback_to_best(curve_path, 'char_fixture', sha('asset-c'),
                                        'score below threshold after recheck', log,
                                        at='2026-12-15T04:00:00Z')
            rec = first['record']
            self.assertEqual(rec['schema'], 'rollback_record.v1')
            self.assertEqual(rec['current_asset_hash'], sha('asset-c'))
            self.assertEqual(rec['restored_asset_hash'], sha('asset-b'))
            self.assertEqual(rec['restored_round'], 'R5')
            self.assertEqual(rec['restored_similarity'], 90.0)
            self.assertTrue(rec['restored_best_checkpoint'])
            self.assertEqual(rec['curve_sha256'], sha(curve_path.read_bytes()))
            self.assertEqual(rec['at'], '2026-12-15T04:00:00Z')
            before = log.read_bytes()
            self.assertEqual(rp.verify_rollback_log(log)['entries'], 1)
            second = rp.rollback_to_best(curve_path, 'char_fixture', sha('asset-a'),
                                         'another rollback entry', log,
                                         at='2026-12-15T04:05:00Z')
            self.assertEqual(second['seq'], 2)
            self.assertTrue(log.read_bytes().startswith(before))
            verified = rp.verify_rollback_log(log)
            self.assertTrue(verified['ok'])
            self.assertEqual(verified['entries'], 2)

    def test_rollback_rejections_and_tamper(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            curve_path = root / 'similarity_curve.json'
            self._curve(curve_path)
            log = root / 'rollbacks.jsonl'
            with self.assertRaises(rp.ReviewError):
                rp.rollback_to_best(curve_path, 'char_fixture', sha('asset-b'), 'no-op', log)
            with self.assertRaises(rp.ReviewError):
                rp.rollback_to_best(curve_path, 'char_fixture', sha('unknown'), 'bad hash', log)
            with self.assertRaises(rp.ReviewError):
                rp.rollback_to_best(curve_path, 'unknown_target', sha('asset-c'), 'bad target', log)
            self.assertFalse(log.exists())
            pending_curve = root / 'pending.json'
            self._curve(pending_curve, points=[
                {'target_id': 'char_fixture', 'branch': 'character', 'round': 'R2',
                 'asset_hash': sha('asset-a'), 'similarity': None, 'score_version': 'v9.0',
                 'best_checkpoint': False},
            ])
            with self.assertRaises(rp.ReviewError):
                rp.rollback_to_best(pending_curve, 'char_fixture', sha('asset-a'), 'pending', log)
            rp.rollback_to_best(curve_path, 'char_fixture', sha('asset-c'), 'valid reason', log)
            lines = log.read_text(encoding='utf-8').splitlines()
            obj = json.loads(lines[0])
            obj['record']['reason'] = 'rewritten'
            lines[0] = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
            log.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            with self.assertRaises(rp.ReviewError):
                rp.verify_rollback_log(log)


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-B', str(TOOL), *map(str, args)],
                              capture_output=True, text=True, encoding='utf-8')

    def test_cli_full_flow_normal_and_failure(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pack_root, pack_path, pack = make_pack(root / 'asset', 'character')
            r = self.run_cli('validate', '--root', pack_root, '--pack', pack_path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(json.loads(r.stdout)['ok'])
            # invalid pack
            bad_pack = copy.deepcopy(pack)
            del bad_pack['images']['front_full']
            bad_path = write_pack(pack_root, bad_pack, 'bad.json')
            r = self.run_cli('validate', '--root', pack_root, '--pack', bad_path)
            self.assertEqual(r.returncode, 1)
            # panel
            reviewers = reviewers_fixture()
            reviewers_path = root / 'reviewers.json'
            reviewers_path.write_text(json.dumps(reviewers), encoding='utf-8')
            panel_dir = root / 'panel'
            r = self.run_cli('panel', '--root', pack_root, '--pack', pack_path,
                             '--reviewers', reviewers_path, '--out', panel_dir,
                             '--seed', 2, '--created-at', CREATED)
            self.assertEqual(r.returncode, 0, r.stderr)
            summary = json.loads(r.stdout)
            self.assertEqual(summary['slots'], 6)
            tokens = read_private_tokens(panel_dir)
            panel = json.loads((panel_dir / 'panel.json').read_text(encoding='utf-8'))
            sheet = json.loads((panel_dir / 'sheet.json').read_text(encoding='utf-8'))
            dims = rp.CHARACTER_DIMENSIONS
            # bad token via CLI
            bad_sub = make_submission(panel, sheet, 'R1', '0' * 32)
            bad_sub_path = root / 'bad_sub.json'
            bad_sub_path.write_text(json.dumps(bad_sub), encoding='utf-8')
            r = self.run_cli('submit', '--panel', panel_dir, '--submission', bad_sub_path)
            self.assertEqual(r.returncode, 1)
            for rid in ('R1', 'R2', 'R3'):
                sub = make_submission(panel, sheet, rid, tokens[rid],
                                      scores={dim: 4 for dim in dims})
                path = root / f'sub-{rid}.json'
                path.write_text(json.dumps(sub), encoding='utf-8')
                r = self.run_cli('submit', '--panel', panel_dir, '--submission', path)
                self.assertEqual(r.returncode, 0, r.stderr)
            report_path = root / 'report.json'
            r = self.run_cli('aggregate', '--panel', panel_dir, '--out', report_path,
                             '--at', AGGREGATED)
            self.assertEqual(r.returncode, 0, r.stderr)
            report = json.loads(r.stdout)
            self.assertTrue(report['passed'])
            self.assertTrue(report_path.is_file())
            asset_hash = pack['asset_hash']
            pack_sha = sha(pack_path.read_bytes())
            r = self.run_cli('validity', '--report', report_path, '--asset-hash', asset_hash,
                             '--pack-sha', pack_sha)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(json.loads(r.stdout)['valid'])
            r = self.run_cli('validity', '--report', report_path, '--asset-hash', sha('new'))
            self.assertEqual(r.returncode, 2)
            self.assertFalse(json.loads(r.stdout)['valid'])
            # rollback CLI
            curve_path = root / 'curve.json'
            RollbackTests._curve(None, curve_path)
            log = root / 'rollbacks.jsonl'
            r = self.run_cli('rollback', '--curve', curve_path, '--target', 'char_fixture',
                             '--current-asset-hash', sha('asset-c'),
                             '--reason', 'cli rollback check', '--log', log,
                             '--at', '2026-12-15T04:00:00Z')
            self.assertEqual(r.returncode, 0, r.stderr)
            r = self.run_cli('verify-rollbacks', '--log', log)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)['entries'], 1)


if __name__ == '__main__':
    unittest.main()

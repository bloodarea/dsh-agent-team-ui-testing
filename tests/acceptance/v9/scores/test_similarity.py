"""Normal and intentional-failure tests for tests/acceptance/v9/_internal_tools/similarity.py.

All data here is synthetic fixture data created by the tests; it is not a real
asset score and never represents a user acceptance decision.
"""

from __future__ import annotations

import copy
import csv
import hashlib
import importlib.util
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve()
while not (REPO / 'tools').is_dir():
    REPO = REPO.parent
TOOL = REPO / 'tests' / 'acceptance' / 'v9' / '_internal_tools' / 'similarity.py'
SPEC = importlib.util.spec_from_file_location('v9_similarity', TOOL)
sim = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sim)


def h(text):
    return hashlib.sha256(str(text).encode('utf-8')).hexdigest()


def condition_meta():
    return {
        'view': 'front_full',
        'camera': {
            'location': [0.0, -5.0, 1.5],
            'rotation': [1.5708, 0.0, 0.0],
            'lens_mm': 50.0,
        },
        'render': {
            'engine': 'CYCLES',
            'resolution': [640, 480],
            'samples': 64,
            'seed': 7,
            'frame': 1,
        },
        'lighting': {'setup_id': 'v9-neutral-01'},
        'crop': [0, 0, 640, 480],
        'mask_sha256': 'a' * 64,
        'scale': 100.0,
    }


COND = condition_meta()
COND_REPORT = sim.check_same_conditions(COND, COND)


def char_subs(contour=80.0, structure=70.0, identity=90.0, material=60.0, blind=80.0):
    return {
        'contour_composition': contour,
        'structure_proportion': structure,
        'identity_features': identity,
        'material_color': material,
        'blind_review': blind,
    }


_SAME = object()


def scene_subs(value=80.0, blind=_SAME):
    if blind is _SAME:
        blind = value
    return {
        'contour_composition': value,
        'structure_proportion': value,
        'key_component_recognition': value,
        'material_color': value,
        'blind_review': blind,
    }


def char_raw(round_name='R2', target='char_realistic_female', subs=None, **extra):
    base = {
        'round': round_name,
        'target_id': target,
        'branch': 'character',
        'asset_hash': h(f'{target}-{round_name}'),
        'plugin_version': '0.1.9-fixture',
        'skill_version': 'v9-skill-fixture',
        'tool_version': 'v9-tool-fixture',
        'score_version': 'v9.0',
        'subscores': char_subs() if subs is None else subs,
        'conditions': copy.deepcopy(COND_REPORT),
        'evidence': ['synthetic-fixture; not a real asset score'],
        'event': None,
        'upgrades': [],
    }
    base.update(extra)
    return base


def scene_raw(round_name='R2', target='scene_campus', values=None, blind_overrides=None, **extra):
    if values is None:
        values = [60, 62, 58, 64, 59, 61]
    blind_overrides = blind_overrides or {}
    scenes = []
    for index, value in enumerate(values):
        sid = f'scene_{index + 1:02d}'
        sub = scene_subs(value, blind_overrides.get(sid, value))
        scenes.append({'scene_id': sid, 'subscores': sub})
    base = {
        'round': round_name,
        'target_id': target,
        'branch': 'scene',
        'asset_hash': h(f'{target}-{round_name}'),
        'plugin_version': '0.1.9-fixture',
        'skill_version': 'v9-skill-fixture',
        'tool_version': 'v9-tool-fixture',
        'score_version': 'v9.0',
        'scenes': scenes,
        'conditions': copy.deepcopy(COND_REPORT),
        'evidence': ['synthetic-fixture; not a real asset score'],
        'event': None,
        'upgrades': [],
    }
    base.update(extra)
    return base


class CompositeScoreTests(unittest.TestCase):
    def test_character_weighted_score(self):
        rec = sim.compute_record(char_raw(subs=char_subs(80, 70, 90, 60, 80)))
        expected = 80 * .25 + 70 * .20 + 90 * .25 + 60 * .15 + 80 * .15
        self.assertEqual(rec['similarity'], round(expected, 4))
        self.assertEqual(rec['status'], 'scored')
        self.assertEqual(rec['weights'], sim.WEIGHTS['character'])
        self.assertEqual(rec['score_version'], 'v9.0')

    def test_missing_blind_review_leaves_complete_score_blank(self):
        rec = sim.compute_record(char_raw(subs=char_subs(80, 70, 90, 60, None)))
        self.assertIsNone(rec['similarity'])
        self.assertEqual(rec['status'], 'pending_blind_review')
        self.assertIsNone(rec['subscores']['blind_review'])
        self.assertEqual(rec['subscores']['contour_composition'], 80.0)
        self.assertEqual(rec['subscores']['identity_features'], 90.0)

    def test_missing_other_subscore_is_pending_subscores(self):
        rec = sim.compute_record(char_raw(subs=char_subs(80, 70, 90, None, 80)))
        self.assertIsNone(rec['similarity'])
        self.assertEqual(rec['status'], 'pending_subscores')

    def test_scene_six_scores_mean_min_worst(self):
        values = [70, 80, 90, 60, 100, 80]
        rec = sim.compute_record(scene_raw(values=values))
        expected = round(sum(values) / 6.0, 4)
        self.assertEqual(rec['similarity'], expected)
        self.assertEqual(rec['similarity_min'], 60.0)
        self.assertEqual(rec['worst_scene'], 'scene_04')
        self.assertEqual(rec['status'], 'scored')
        self.assertEqual(len(rec['scene_scores']), 6)
        self.assertIn('key_component_recognition', rec['subscores'])
        self.assertNotIn('identity_features', rec['subscores'])
        self.assertEqual(rec['subscores']['key_component_recognition'], expected)

    def test_scene_missing_blind_in_one_scene_pending(self):
        rec = sim.compute_record(scene_raw(values=[80] * 6,
                                            blind_overrides={'scene_03': None}))
        self.assertIsNone(rec['similarity'])
        self.assertIsNone(rec['similarity_min'])
        self.assertIsNone(rec['worst_scene'])
        self.assertEqual(rec['status'], 'pending_blind_review')
        self.assertIsNone(rec['subscores']['blind_review'])
        self.assertEqual(rec['scene_scores'][2]['similarity'], None)
        self.assertEqual(rec['scene_scores'][0]['similarity'], 80.0)

    def test_scene_requires_six_unique_scenes(self):
        raw = scene_raw()
        raw['scenes'] = raw['scenes'][:5]
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(raw)
        raw = scene_raw()
        raw['scenes'][1]['scene_id'] = raw['scenes'][0]['scene_id']
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(raw)

    def test_r0_r1_have_no_asset_score(self):
        for rnd in ('R0', 'R1'):
            with self.assertRaises(sim.ScoreError):
                sim.compute_record(char_raw(round_name=rnd))

    def test_invalid_subscore_range_and_shape(self):
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(subs=char_subs(contour=101)))
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(subs=char_subs(contour=-1)))
        bad = char_subs()
        bad['identity_features'] = None
        bad['unknown_dimension'] = 3
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(subs=bad))

    def test_score_version_and_weights_contract(self):
        raw = char_raw(score_version='v9.1')
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(raw)  # unknown version needs explicit weights
        raw = char_raw(score_version='v9.1', weights=sim.WEIGHTS['character'])
        rec = sim.compute_record(raw)
        self.assertEqual(rec['score_version'], 'v9.1')
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(weights={'contour_composition': 99}))
        altered = dict(sim.WEIGHTS['character'])
        altered['contour_composition'] = 30.0
        altered['material_color'] = 10.0
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(weights=altered))
        bad = dict(sim.WEIGHTS['character'])
        bad['blind_review'] = 99.0
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(score_version='v9.1', weights=bad))

    def test_conditions_required_and_must_pass(self):
        raw = char_raw()
        del raw['conditions']
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(raw)
        raw = char_raw()
        bad = copy.deepcopy(COND_REPORT)
        bad['ok'] = False
        bad['mismatches'] = [{'path': 'camera.lens_mm', 'ref': 50, 'cand': 35}]
        raw['conditions'] = bad
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(raw)

    def test_invalid_identity_fields(self):
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(asset_hash='abc'))
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(target_id='bad target'))
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(evidence=[]))
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(score_version=''))

    def test_forged_similarity_mismatch_rejected(self):
        with self.assertRaises(sim.ScoreError):
            sim.compute_record(char_raw(similarity=99.0))
        rec = sim.compute_record(char_raw(similarity=None))

    def test_blind_review_helper(self):
        self.assertEqual(sim.blind_review_score_from_median(4), 80.0)
        self.assertEqual(sim.blind_review_score_from_median(4.5), 90.0)


class ContourIouTests(unittest.TestCase):
    def _mask(self, path, size=(20, 20), boxes=()):
        image = Image.new('L', size, 0)
        draw = ImageDraw.Draw(image)
        for box in boxes:
            draw.rectangle(box, fill=255)
        image.save(path)

    def test_iou_identical_and_known_partial(self):
        with tempfile.TemporaryDirectory() as td:
            a, b, c = (Path(td) / name for name in ('a.png', 'b.png', 'c.png'))
            self._mask(a, boxes=[(2, 2, 12, 12)])  # 11x11 = 121
            self._mask(b, boxes=[(2, 2, 12, 12)])
            self._mask(c, boxes=[(7, 7, 17, 17)])  # overlap 6x6=36, union 121+121-36=206
            eq = sim.iou_masks(a, b)
            self.assertEqual(eq['iou'], 1.0)
            self.assertEqual(eq['intersection_px'], 121)
            part = sim.iou_masks(a, c)
            self.assertEqual(part['intersection_px'], 36)
            self.assertEqual(part['union_px'], 206)
            self.assertEqual(part['iou'], round(36 / 206, 6))
            self.assertEqual(part['schema'], 'contour_iou.v1')

    def test_iou_failure_cases(self):
        with tempfile.TemporaryDirectory() as td:
            a = Path(td) / 'a.png'
            b = Path(td) / 'b.png'
            c = Path(td) / 'c.png'
            d = Path(td) / 'd.png'
            self._mask(a, size=(10, 10), boxes=[(1, 1, 5, 5)])
            self._mask(b, size=(12, 10), boxes=[(1, 1, 5, 5)])
            self._mask(c, size=(10, 10))  # empty
            Image.new('L', (10, 10), 128).save(d)  # not binary
            with self.assertRaises(sim.ScoreError):
                sim.iou_masks(a, b)
            with self.assertRaises(sim.ScoreError):
                sim.iou_masks(a, d)
            self.assertEqual(sim.iou_masks(a, c)['iou'], 0.0)
            with self.assertRaises(sim.ScoreError):
                sim.iou_masks(c, c)
            with self.assertRaises(sim.ScoreError):
                sim.iou_masks(a, Path(td) / 'missing.png')

    def test_iou_manifest_mean_min_worst(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._mask(root / 'r1.png', boxes=[(0, 0, 10, 20)])
            self._mask(root / 'c1.png', boxes=[(0, 0, 10, 20)])
            self._mask(root / 'r2.png', boxes=[(0, 0, 9, 19)])
            self._mask(root / 'c2.png', boxes=[(0, 0, 4, 19)])
            manifest = {'views': [
                {'view_id': 'front', 'ref': 'r1.png', 'cand': 'c1.png'},
                {'view_id': 'side', 'ref': 'r2.png', 'cand': 'c2.png'},
            ]}
            (root / 'm.json').write_text(json.dumps(manifest), encoding='utf-8')
            result = sim.iou_manifest(root / 'm.json')
            self.assertEqual(result['views'][0]['iou'], 1.0)
            self.assertEqual(result['views'][1]['iou'], 0.5)
            self.assertEqual(result['mean_iou'], 0.75)
            self.assertEqual(result['min_iou'], 0.5)
            self.assertEqual(result['worst_view_id'], 'side')


class ConditionTests(unittest.TestCase):
    def test_same_conditions_pass(self):
        report = sim.check_same_conditions(condition_meta(), condition_meta())
        self.assertTrue(report['ok'])
        self.assertEqual(report['mismatches'], [])
        self.assertEqual(report['checked'],
                         ['view', 'camera', 'render', 'lighting', 'crop', 'mask_sha256', 'scale'])

    def test_camera_render_crop_mask_mismatch_paths(self):
        ref = condition_meta()
        cand = condition_meta()
        cand['camera']['rotation'][0] += 0.2
        report = sim.check_same_conditions(ref, cand)
        self.assertFalse(report['ok'])
        self.assertTrue(any(m['path'] == 'camera.rotation[0]' for m in report['mismatches']))

        for mutate in (
            lambda c: c['render'].__setitem__('seed', 8),
            lambda c: c['render'].__setitem__('resolution', [800, 480]),
            lambda c: c['lighting'].update({'setup_id': 'other'}),
            lambda c: c.__setitem__('crop', [0, 0, 320, 480]),
            lambda c: c.__setitem__('mask_sha256', 'b' * 64),
            lambda c: c.__setitem__('scale', 120.0),
            lambda c: c.__setitem__('view', 'side_full'),
        ):
            cand = condition_meta()
            mutate(cand)
            self.assertFalse(sim.check_same_conditions(ref, cand)['ok'])

    def test_tolerance_and_invalid_metadata(self):
        ref = condition_meta()
        cand = condition_meta()
        cand['scale'] = 100.00005
        self.assertFalse(sim.check_same_conditions(ref, cand, tol=1e-9)['ok'])
        self.assertTrue(sim.check_same_conditions(ref, cand, tol=1e-6)['ok'])
        bad = condition_meta()
        bad['crop'] = [0, 0, 9999, 480]
        with self.assertRaises(sim.ScoreError):
            sim.check_same_conditions(ref, bad)
        bad = condition_meta()
        bad['lighting'] = {}
        with self.assertRaises(sim.ScoreError):
            sim.check_same_conditions(ref, bad)


class StopRuleTests(unittest.TestCase):
    def _pair(self, a, b, target='char_t', branch='character', version='v9.0', weights=None):
        if branch == 'character':
            pa = sim.compute_record(char_raw(subs=char_subs(**a), target=target,
                                              score_version=version, weights=weights))
            pb = sim.compute_record(char_raw(round_name='R3', subs=char_subs(**b), target=target,
                                              score_version=version, weights=weights))
        else:
            raise AssertionError('not used')
        return pa, pb

    def test_threshold_continue_at_5pp_and_stop_below(self):
        base = dict(contour=80, structure=80, identity=80, material=80, blind=80)
        up = dict(base)
        up['contour'] = up['structure'] = up['identity'] = up['material'] = up['blind'] = 85
        pa, pb = self._pair(base, up)
        self.assertEqual(sim.evaluate_stop(pa, pb)['decision'], 'continue')
        self.assertEqual(sim.evaluate_stop(pa, pb)['gain_pp'], 5.0)
        just_below = {k: 84.9 for k in base}
        pa, pb = self._pair(base, just_below)
        self.assertEqual(sim.evaluate_stop(pa, pb)['decision'], 'stop_review')

    def test_regression_rolls_back(self):
        base = dict(contour=80, structure=80, identity=80, material=80, blind=80)
        down = {k: 79 for k in base}
        pa, pb = self._pair(base, down)
        self.assertEqual(sim.evaluate_stop(pa, pb)['decision'], 'rollback')
        # overall up but key dimension down -> rollback
        pa, pb = self._pair(dict(contour=50, structure=70, identity=70, material=70, blind=70),
                            dict(contour=100, structure=69, identity=90, material=80, blind=80))
        res = sim.evaluate_stop(pa, pb)
        self.assertGreater(res['gain_pp'], 5.0)
        self.assertEqual(res['decision'], 'rollback')
        self.assertTrue(res['key_regressions'])

    def test_pending_and_version_break(self):
        pa = sim.compute_record(char_raw(subs=char_subs(blind=None)))
        pb = sim.compute_record(char_raw(round_name='R3', subs=char_subs()))
        self.assertEqual(sim.evaluate_stop(pa, pb)['decision'], 'pending')
        weights = sim.WEIGHTS['character']
        pa = sim.compute_record(char_raw(subs=char_subs(), score_version='v9.1', weights=weights))
        pb = sim.compute_record(char_raw(round_name='R3', subs=char_subs(), score_version='v9.0'))
        self.assertEqual(sim.evaluate_stop(pa, pb)['decision'], 'new_segment')


class HistoryTests(unittest.TestCase):
    def test_append_chain_and_prefix_immutable(self):
        with tempfile.TemporaryDirectory() as td:
            hist = Path(td) / 'history.jsonl'
            first = sim.append_record(hist, char_raw(round_name='R2'))
            before = hist.read_bytes()
            second = sim.append_record(hist, char_raw(round_name='R3'))
            after = hist.read_bytes()
            self.assertTrue(after.startswith(before))
            self.assertEqual(first['seq'], 1)
            self.assertEqual(second['seq'], 2)
            v = sim.verify_history(hist)
            self.assertTrue(v['ok'])
            self.assertEqual(v['entries'], 2)
            self.assertEqual(v['head'], second['entry_hash'])

    def test_duplicate_requires_supersedes_and_stale_hash_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            hist = Path(td) / 'history.jsonl'
            first = sim.append_record(hist, char_raw(round_name='R2'))
            with self.assertRaises(sim.ScoreError):
                sim.append_record(hist, char_raw(round_name='R2'))
            with self.assertRaises(sim.ScoreError):
                sim.append_record(hist, char_raw(round_name='R2', supersedes='b' * 64))
            with self.assertRaises(sim.ScoreError):
                sim.append_record(hist, char_raw(round_name='R2',
                                                 asset_hash=h('other-asset'),
                                                 supersedes=first['entry_hash']))
            # version change needs a new round, not a revision
            with self.assertRaises(sim.ScoreError):
                sim.append_record(hist, char_raw(round_name='R2', score_version='v9.1',
                                                 weights=sim.WEIGHTS['character'],
                                                 supersedes=first['entry_hash'],
                                                 subscores=char_subs()))
            self.assertEqual(sim.verify_history(hist)['entries'], 1)

    def test_supersede_fills_blind_review_without_rewrite(self):
        with tempfile.TemporaryDirectory() as td:
            hist = Path(td) / 'history.jsonl'
            pending = char_raw(round_name='R2', subs=char_subs(80, 70, 90, 60, None))
            first = sim.append_record(hist, pending)
            old_bytes = hist.read_bytes()
            self.assertIsNone(first['record']['similarity'])
            self.assertEqual(first['record']['status'], 'pending_blind_review')
            filled = char_raw(round_name='R2', subs=char_subs(80, 70, 90, 60, 80),
                              supersedes=first['entry_hash'])
            second = sim.append_record(hist, filled)
            self.assertEqual(second['seq'], 2)
            self.assertTrue(hist.read_bytes().startswith(old_bytes))
            self.assertEqual(second['record']['status'], 'scored')
            self.assertEqual(second['record']['similarity'], 77.5)
            curve = sim.build_curve(hist)
            point = [p for p in curve['points'] if p['target_id'] == 'char_realistic_female'][0]
            self.assertEqual(point['similarity'], 77.5)
            self.assertEqual(point['status'], 'scored')

    def test_tampered_history_detected(self):
        with tempfile.TemporaryDirectory() as td:
            hist = Path(td) / 'history.jsonl'
            sim.append_record(hist, char_raw(round_name='R2'))
            lines = hist.read_text(encoding='utf-8').splitlines()
            obj = json.loads(lines[0])
            obj['record']['similarity'] = 100.0
            lines[0] = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
            hist.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            with self.assertRaises(sim.ScoreError):
                sim.verify_history(hist)
            with self.assertRaises(sim.ScoreError):
                sim.build_curve(hist)


class CurveTests(unittest.TestCase):
    def _build_history(self, hist):
        weights_v91 = copy.deepcopy(sim.WEIGHTS['character'])
        # char_realistic_female: R2..R5 v9.0, breakpoint at R6 -> v9.1, R7
        sim.append_record(hist, char_raw('R2', 'char_realistic_female', char_subs(70, 70, 70, 70, 70)))
        sim.append_record(hist, char_raw('R3', 'char_realistic_female', char_subs(76, 76, 76, 76, 76),
                                         steps=[{'iteration': 'I01', 'note': 'fixture step'}]))
        sim.append_record(hist, char_raw('R4', 'char_realistic_female', char_subs(72, 72, 72, 72, 72)))
        sim.append_record(hist, char_raw('R5', 'char_realistic_female', char_subs(84, 84, 84, 84, 84),
                                         event='tool_upgrade: fixture',
                                         upgrades=[{'kind': 'tool', 'name': 'fixture_tool'}]))
        sim.append_record(hist, char_raw('R6', 'char_realistic_female', char_subs(86, 86, 86, 86, 86),
                                         score_version='v9.1', weights=weights_v91))
        sim.append_record(hist, char_raw('R7', 'char_realistic_female', char_subs(88, 88, 88, 88, 88),
                                         score_version='v9.1', weights=weights_v91))
        # char_anime
        for rnd, val in (('R2', 60), ('R3', 68), ('R4', 70), ('R5', 80)):
            sim.append_record(hist, char_raw(rnd, 'char_anime', char_subs(val, val, val, val, val)))
        # scene campus with 6 scenes
        scene_values = {
            'R2': [60, 62, 58, 64, 59, 61],
            'R3': [70, 72, 68, 74, 69, 71],
            'R4': [66, 68, 64, 70, 65, 67],
            'R5': [80, 82, 78, 84, 79, 81],
        }
        for rnd, vals in scene_values.items():
            sim.append_record(hist, scene_raw(rnd, 'scene_campus', vals))
        return scene_values

    def test_curve_three_artifacts_and_semantics(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            hist = root / 'history.jsonl'
            scene_values = self._build_history(hist)
            out = root / 'curve'
            summary = sim.write_curve(hist, out, caption='SYNTHETIC FIXTURE — not a real asset score')
            for name in ('similarity_curve.png', 'similarity_curve.json', 'similarity_curve.csv'):
                self.assertTrue((out / name).is_file(), name)
                self.assertGreater((out / name).stat().st_size, 100)
            data = json.loads((out / 'similarity_curve.json').read_text(encoding='utf-8'))
            self.assertEqual(data['schema'], 'similarity_curve.v1')
            self.assertEqual(data['rounds'], list(sim.ROUNDS))
            self.assertIn('R0', data['empty_rounds'])
            self.assertIn('R1', data['empty_rounds'])
            required = ['round', 'target_id', 'asset_hash', 'plugin_version', 'skill_version',
                        'tool_version', 'score_version', 'subscores', 'similarity',
                        'best_checkpoint', 'event', 'evidence']
            for point in data['points']:
                for key in required:
                    self.assertIn(key, point)
                self.assertNotIn(point['round'], ('R0', 'R1'))
                self.assertIn('scene_scores', point)
            self.assertEqual(len(data['points']), 6 + 4 + 4)
            # breakpoint and upgrade markers
            self.assertEqual(len(data['breakpoints']), 1)
            self.assertEqual(data['breakpoints'][0]['target_id'], 'char_realistic_female')
            self.assertEqual(data['breakpoints'][0]['at_round'], 'R6')
            self.assertEqual(data['breakpoints'][0]['to_score_version'], 'v9.1')
            self.assertEqual(len(data['upgrade_points']), 1)
            self.assertEqual(data['upgrade_points'][0]['round'], 'R5')
            self.assertIn('v9.1', data['weights_by_version'])
            # EMA inside each segment, reset at breakpoint
            by_key = {(p['target_id'], p['round']): p for p in data['points']}
            p3 = by_key[('char_realistic_female', 'R3')]
            self.assertEqual(p3['ema'], round(.3 * 76 + .7 * 70, 4))
            p4 = by_key[('char_realistic_female', 'R4')]
            self.assertTrue(p4['regression'])
            self.assertEqual(p4['ema'], round(.3 * 72 + .7 * p3['ema'], 4))
            p6 = by_key[('char_realistic_female', 'R6')]
            self.assertEqual(p6['segment'], 1)
            self.assertEqual(p6['ema'], 86.0)
            p7 = by_key[('char_realistic_female', 'R7')]
            self.assertEqual(p7['ema'], round(.3 * 88 + .7 * 86, 4))
            # best checkpoints per segment
            best = sorted((p['target_id'], p['round']) for p in data['points'] if p['best_checkpoint'])
            self.assertIn(('char_realistic_female', 'R5'), best)
            self.assertIn(('char_realistic_female', 'R7'), best)
            self.assertIn(('char_anime', 'R5'), best)
            self.assertIn(('scene_campus', 'R5'), best)
            # scene mean/min/worst
            scene_point = by_key[('scene_campus', 'R2')]
            self.assertEqual(scene_point['similarity'], round(sum(scene_values['R2']) / 6, 4))
            self.assertEqual(scene_point['similarity_min'], 58.0)
            self.assertEqual(scene_point['worst_scene'], 'scene_03')
            # stop decisions
            decisions = {(d['target_id'], d.get('prev_round'), d.get('round')): d['decision']
                         for d in data['stop_decisions']}
            self.assertEqual(decisions[('char_anime', 'R3', 'R4')], 'stop_review')
            self.assertEqual(decisions[('char_anime', 'R4', 'R5')], 'continue')
            self.assertEqual(decisions[('char_realistic_female', 'R3', 'R4')], 'rollback')
            self.assertEqual(decisions[('char_realistic_female', 'R5', 'R6')], 'new_segment')
            # steps live in JSON only
            self.assertEqual(len(p3['steps']), 1)
            # CSV minimal fields and blank R0/R1
            with (out / 'similarity_curve.csv').open(encoding='utf-8', newline='') as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 3 * len(sim.ROUNDS))
            for col in ('round', 'target_id', 'asset_hash', 'plugin_version', 'skill_version',
                        'tool_version', 'score_version', 'subscores', 'similarity',
                        'best_checkpoint', 'event', 'evidence'):
                self.assertIn(col, rows[0])
            blanks = [r for r in rows if r['round'] in ('R0', 'R1')]
            self.assertEqual(len(blanks), 6)
            self.assertTrue(all(r['similarity'] == '' and r['asset_hash'] == '' for r in blanks))
            r5 = next(r for r in rows if r['target_id'] == 'char_anime' and r['round'] == 'R5')
            self.assertAlmostEqual(float(r5['similarity']), 80.0)
            self.assertEqual(r5['best_checkpoint'], 'true')
            self.assertEqual(json.loads(r5['subscores'])['blind_review'], 80.0)
            # PNG sanity and determinism
            with Image.open(out / 'similarity_curve.png') as image:
                self.assertEqual(image.size, (1600, 980))
                self.assertEqual(image.format, 'PNG')
                colors = image.convert('RGB').getcolors(maxcolors=1000000)
                self.assertGreater(len(colors), 40)
            out2 = root / 'curve2'
            sim.write_curve(hist, out2,
                            caption='SYNTHETIC FIXTURE — not a real asset score')
            for name in ('similarity_curve.png', 'similarity_curve.json', 'similarity_curve.csv'):
                self.assertEqual((out / name).read_bytes(), (out2 / name).read_bytes(), name)
            # history itself was not rewritten
            self.assertEqual(sim.verify_history(hist)['entries'], 6 + 4 + 4)

    def test_curve_requires_valid_history(self):
        with tempfile.TemporaryDirectory() as td:
            hist = Path(td) / 'history.jsonl'
            hist.write_text('not json\n', encoding='utf-8')
            with self.assertRaises(sim.ScoreError):
                sim.build_curve(hist)


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-B', str(TOOL), *map(str, args)],
                              capture_output=True, text=True, encoding='utf-8')

    def test_cli_normal_and_intentional_failure(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # iou
            ref = root / 'ref.png'
            cand = root / 'cand.png'
            left = Image.new('L', (16, 16), 0)
            ImageDraw.Draw(left).rectangle([0, 0, 7, 15], fill=255)
            left.save(ref)
            right = Image.new('L', (16, 16), 0)
            ImageDraw.Draw(right).rectangle([8, 0, 15, 15], fill=255)
            right.save(cand)
            r = self.run_cli('iou', '--ref', ref, '--cand', cand)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)['iou'], 0.0)
            left.save(cand)
            r = self.run_cli('iou', '--ref', ref, '--cand', cand)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)['iou'], 1.0)
            # conditions pass / mismatch exit 1
            m1 = root / 'm1.json'
            m2 = root / 'm2.json'
            m1.write_text(json.dumps(condition_meta()), encoding='utf-8')
            bad = condition_meta()
            bad['camera']['lens_mm'] = 35.0
            m2.write_text(json.dumps(bad), encoding='utf-8')
            r = self.run_cli('conditions', '--ref', m1, '--cand', m1)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(json.loads(r.stdout)['ok'])
            r = self.run_cli('conditions', '--ref', m1, '--cand', m2)
            self.assertEqual(r.returncode, 1)
            self.assertFalse(json.loads(r.stdout)['ok'])
            self.assertTrue(any(x['path'] == 'camera.lens_mm'
                                for x in json.loads(r.stdout)['mismatches']))
            # score append, duplicate failure, verify, curve, decide
            hist = root / 'history.jsonl'
            rec_file = root / 'rec.json'
            rec_file.write_text(json.dumps(char_raw('R2')), encoding='utf-8')
            r = self.run_cli('score', rec_file, '--history', hist)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(json.loads(r.stdout)['appended'])
            r = self.run_cli('score', rec_file, '--history', hist)
            self.assertEqual(r.returncode, 1)
            self.assertIn('duplicate', r.stderr)
            r = self.run_cli('verify', '--history', hist)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)['entries'], 1)
            r = self.run_cli('curve', '--history', hist, '--out-dir', root / 'curve')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue((root / 'curve' / 'similarity_curve.png').is_file())
            cur = char_raw('R3')
            cur['asset_hash'] = h('asset-r3')
            cur['asset_hash'] = h('asset-r3')
            cur_file = root / 'cur.json'
            cur_file.write_text(json.dumps(cur), encoding='utf-8')
            prev_file = root / 'prev.json'
            prev_file.write_text(json.dumps(char_raw('R2')), encoding='utf-8')
            r = self.run_cli('decide', '--prev', prev_file, '--cur', cur_file)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(json.loads(r.stdout)['decision'], ('continue', 'stop_review', 'rollback'))
            # tampered history -> verify exit 1
            hist.write_text(hist.read_text(encoding='utf-8').replace('"seq":1', '"seq":9'),
                            encoding='utf-8')
            r = self.run_cli('verify', '--history', hist)
            self.assertEqual(r.returncode, 1)


if __name__ == '__main__':
    unittest.main()

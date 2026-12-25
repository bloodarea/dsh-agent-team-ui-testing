"""Normal and deliberate-failure tests for tests/acceptance/v9/_internal_tools/quality_gate.py."""

from __future__ import annotations

import copy
import hashlib
import tempfile
import unittest
from pathlib import Path

import gates_fixtures as fx

quality_gate = fx.quality_gate


class QualityGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.scene = fx.build_scene(Path(cls._tmp.name) / 'scene')

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def gate(self, requested, asset_stage='candidate', tech=None, reviews=None,
             users=None, root='default', expected=None, history=None,
             asset_overrides=None):
        asset = copy.deepcopy(self.scene['asset'])
        asset['stage'] = asset_stage
        if asset_overrides:
            asset.update(copy.deepcopy(asset_overrides))
        artifact_root = self.scene['root'] if root == 'default' else root
        return quality_gate.asset_stage_gate(
            asset, requested, tech, reviews, users, artifact_root=artifact_root,
            expected=expected, version_history=history, evaluated_at=fx.EVAL_AT)

    def tech(self):
        return copy.deepcopy(self.scene['tech_readings'])

    def report(self):
        return copy.deepcopy(self.scene['report'])

    def user(self):
        return copy.deepcopy(self.scene['user_record'])

    def expected(self):
        return fx.expected_for(self.scene)

    # ---- normal path ----
    def test_normal_stage_machine_reaches_user_accepted(self):
        r = self.gate('candidate', asset_stage='draft')
        self.assertTrue(r['allowed'])
        self.assertEqual(r['decision'], 'advance')
        self.assertEqual(r['stage_after'], 'candidate')
        self.assertEqual(r['status'], {'tech': 'missing', 'visual': 'unverified',
                                       'user': 'unverified'})
        self.assertEqual((r['tech'], r['visual'], r['user']),
                         ('missing', 'unverified', 'unverified'))
        self.assertEqual(r['invalidates'], [])
        self.assertEqual(set(r['status']), {'tech', 'visual', 'user'})
        self.assertIn('invalidates', r)
        self.assertEqual(r['schema'], 'asset_stage_gate.v1')

        r = self.gate('tech-pass', asset_stage='candidate', tech=self.tech())
        self.assertTrue(r['allowed'], r['reasons'])
        self.assertEqual(r['stage_after'], 'tech-pass')
        self.assertEqual(r['status']['tech'], 'pass')
        self.assertEqual(r['columns']['tech']['artifacts_verified'], 3)
        self.assertEqual(r['columns']['tech']['verification'], 'file_sha256')
        self.assertEqual(r['invalidates'], [])

        r = self.gate('visual-pass', asset_stage='tech-pass', tech=self.tech(),
                      reviews=[self.report()], expected=self.expected())
        self.assertTrue(r['allowed'], r['reasons'])
        self.assertEqual(r['stage_after'], 'visual-pass')
        self.assertEqual(r['status']['visual'], 'pass')
        self.assertEqual(r['columns']['visual']['reviewer_count'], 3)
        self.assertIsNotNone(r['columns']['visual']['selected_review_id'])

        r = self.gate('user-accepted', asset_stage='visual-pass', tech=self.tech(),
                      reviews=[self.report()], users=[self.user()],
                      expected=self.expected())
        self.assertTrue(r['allowed'], r['reasons'])
        self.assertEqual(r['stage_after'], 'user-accepted')
        self.assertEqual(r['decision'], 'advance')
        self.assertEqual(r['status'], {'tech': 'pass', 'visual': 'pass', 'user': 'accepted'})
        self.assertEqual(r['columns']['user']['selected_verbatim'],
                         self.scene['user_record']['verbatim'])
        self.assertEqual(r['evidence_stage'], 'user-accepted')
        self.assertEqual(r['invalidates'], [])

    # ---- tech negative cases ----
    def test_partial_reading_blocks_next_stage(self):
        tech = self.tech()
        tech['readings'][1]['status'] = 'PARTIAL'  # contract spells it uppercase
        r = self.gate('tech-pass', asset_stage='candidate', tech=tech)
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'blocked')
        self.assertEqual(r['stage_after'], 'candidate')
        self.assertEqual(r['status']['tech'], 'partial')
        self.assertTrue(any(e['kind'] == 'reading' and e['reason'] == 'reading_partial'
                            for e in r['invalidates']))
        self.assertTrue(any(e['kind'] == 'tech_artifact' and e['reason'] == 'reading_partial'
                            for e in r['invalidates']))
        self.assertTrue(any('partial' in reason for reason in r['reasons']))

    def test_unknown_missing_not_run_statuses_block(self):
        for raw, normalized, decision in (
                ('UNKNOWN', 'unknown', 'blocked'),
                ('missing', 'missing', 'blocked'),
                ('not_run', 'not_run', 'blocked'),
                ('error', 'fail', 'rejected')):
            with self.subTest(status=raw):
                tech = self.tech()
                tech['readings'][0]['status'] = raw
                r = self.gate('tech-pass', asset_stage='candidate', tech=tech)
                self.assertFalse(r['allowed'])
                self.assertEqual(r['decision'], decision)
                self.assertEqual(r['status']['tech'], normalized)
                self.assertTrue(r['invalidates'])

    def test_required_reading_missing_blocks(self):
        tech = self.tech()
        tech['readings'] = [row for row in tech['readings'] if row['id'] != 'mesh.manifold']
        r = self.gate('tech-pass', asset_stage='candidate', tech=tech)
        self.assertFalse(r['allowed'])
        self.assertEqual(r['status']['tech'], 'missing')
        self.assertIn('mesh.manifold', r['columns']['tech']['missing_required'])
        self.assertTrue(any(e['reason'] == 'required_reading_missing' for e in r['invalidates']))

    def test_missing_artifact_file_blocks_even_when_reading_says_pass(self):
        tech = self.tech()
        tech['readings'][1]['artifacts'][0]['path'] = 'artifacts/not_present.json'
        r = self.gate('tech-pass', asset_stage='candidate', tech=tech)
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'blocked')
        self.assertEqual(r['status']['tech'], 'missing')
        self.assertTrue(any(e.get('reason') == 'artifact_missing' and
                            e.get('kind') == 'tech_artifact' for e in r['invalidates']))

    def test_artifact_hash_mismatch_fails_and_invalidates(self):
        tech = self.tech()
        tech['readings'][0]['artifacts'][0]['sha256'] = '0' * 64
        r = self.gate('tech-pass', asset_stage='candidate', tech=tech)
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'rejected')
        self.assertEqual(r['status']['tech'], 'fail')
        mismatches = [e for e in r['invalidates']
                      if e.get('reason') == 'artifact_sha256_mismatch']
        self.assertTrue(mismatches)
        self.assertIn('actual_sha256', mismatches[0])

    def test_failed_reading_invalidates_downstream_review(self):
        tech = self.tech()
        tech['readings'][0]['status'] = 'fail'
        r = self.gate('visual-pass', asset_stage='tech-pass', tech=tech,
                      reviews=[self.report()], expected=self.expected())
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'rejected')
        self.assertEqual(r['status']['tech'], 'fail')
        self.assertEqual(r['status']['visual'], 'invalidated')
        self.assertTrue(any(e['kind'] == 'review' and e['reason'] == 'upstream_tech_failed'
                            for e in r['invalidates']))
        self.assertTrue(any(e['kind'] == 'tech_artifact' and e['reason'] == 'reading_fail'
                            for e in r['invalidates']))

    def test_stale_tech_reading_is_invalidated(self):
        tech = self.tech()
        for row in tech['readings']:
            row['asset_hash'] = '1' * 64
        r = self.gate('tech-pass', asset_stage='candidate', tech=tech)
        self.assertFalse(r['allowed'])
        self.assertEqual(r['status']['tech'], 'invalidated')
        self.assertTrue(any(e['kind'] == 'reading' and e['reason'] == 'asset_revised'
                            for e in r['invalidates']))

    # ---- stage machine guards ----
    def test_stage_skip_and_regression_are_blocked(self):
        r = self.gate('visual-pass', asset_stage='candidate', tech=self.tech(),
                      reviews=[self.report()], expected=self.expected())
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'blocked')
        self.assertTrue(any('stage_skip_not_allowed' in reason for reason in r['reasons']))
        r = self.gate('tech-pass', asset_stage='visual-pass', tech=self.tech())
        self.assertFalse(r['allowed'])
        self.assertTrue(any('stage_regression_not_allowed' in reason for reason in r['reasons']))
        r = self.gate('candidate', asset_stage='candidate', tech=self.tech())
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'hold')

    def test_blocked_state_can_retry_from_failed_stage(self):
        asset = copy.deepcopy(self.scene['asset'])
        asset['stage'] = 'blocked'
        asset['resume_stage'] = 'candidate'
        r = quality_gate.asset_stage_gate(
            asset, 'tech-pass', self.tech(), None, None,
            artifact_root=self.scene['root'], evaluated_at=fx.EVAL_AT)
        self.assertTrue(r['allowed'], r['reasons'])
        self.assertEqual(r['stage_after'], 'tech-pass')
        self.assertEqual(r['base_stage'], 'candidate')

    # ---- visual negative cases ----
    def test_visual_unverified_without_review_blocks(self):
        r = self.gate('visual-pass', asset_stage='tech-pass', tech=self.tech())
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'blocked')
        self.assertEqual(r['status']['visual'], 'unverified')
        self.assertTrue(any('no_visual_review' in reason for reason in r['reasons']))

    def test_visual_report_bound_to_old_asset_is_invalidated(self):
        report = self.report()
        report['asset_hash'] = '0' * 64
        report['asset_version'] = 'r2-i01'
        r = self.gate('visual-pass', asset_stage='tech-pass', tech=self.tech(),
                      reviews=[report])
        self.assertFalse(r['allowed'])
        self.assertEqual(r['status']['visual'], 'invalidated')
        self.assertTrue(any(e['kind'] == 'review' and e['reason'] == 'asset_revised'
                            for e in r['invalidates']))

    def test_visual_pack_and_sheet_revision_invalidate_review(self):
        for key, reason in (('pack_sha256', 'pack_revised'), ('sheet_sha256', 'sheet_revised')):
            with self.subTest(expected=key):
                expected = self.expected()
                expected[key] = 'f' * 64
                r = self.gate('visual-pass', asset_stage='tech-pass', tech=self.tech(),
                              reviews=[self.report()], expected=expected)
                self.assertFalse(r['allowed'])
                self.assertEqual(r['status']['visual'], 'invalidated')
                self.assertTrue(any(e['kind'] == 'review' and e['reason'] == reason
                                    for e in r['invalidates']))

    def test_visual_fail_and_insufficient_reviewers(self):
        root = self.scene['root']
        fail_panel = Path(self._tmp.name) / 'scene' / 'panel_fail'
        fail_report = Path(self._tmp.name) / 'scene' / 'report_fail.json'
        _, report_fail = fx.create_panel_report(
            root, 'review_pack.json', fail_panel, fail_report,
            panel_seed=8, submit_count=3, score_value=2)
        r = self.gate('visual-pass', asset_stage='tech-pass', tech=self.tech(),
                      reviews=[report_fail])
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'rejected')
        self.assertEqual(r['status']['visual'], 'fail')
        self.assertTrue(any(e['kind'] == 'review' and e['reason'] == 'visual_review_failed'
                            for e in r['invalidates']))

        insufficient_panel = Path(self._tmp.name) / 'scene' / 'panel_insufficient'
        insufficient_report = Path(self._tmp.name) / 'scene' / 'report_insufficient.json'
        _, report_insufficient = fx.create_panel_report(
            root, 'review_pack.json', insufficient_panel, insufficient_report,
            panel_seed=9, submit_count=2, score_value=5)
        r = self.gate('visual-pass', asset_stage='tech-pass', tech=self.tech(),
                      reviews=[report_insufficient])
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'blocked')
        self.assertEqual(r['status']['visual'], 'unverified')
        self.assertTrue(any('insufficient_reviewers' in reason for reason in r['reasons']))

        severe_panel = Path(self._tmp.name) / 'scene' / 'panel_severe'
        severe_report = Path(self._tmp.name) / 'scene' / 'report_severe.json'
        _, report_severe = fx.create_panel_report(
            root, 'review_pack.json', severe_panel, severe_report,
            panel_seed=10, submit_count=3, score_value=5, severe=True)
        r = self.gate('visual-pass', asset_stage='tech-pass', tech=self.tech(),
                      reviews=[report_severe])
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'rejected')
        self.assertEqual(r['status']['visual'], 'fail')
        self.assertTrue(any('severe_defect_veto' in reason for reason in r['reasons']))

    # ---- user negative cases ----
    def test_user_self_grant_and_agent_source_are_rejected(self):
        tech = self.tech()
        reviews = [self.report()]
        expected = self.expected()
        for mutation in ('source', 'speaker', 'self_granted'):
            with self.subTest(mutation=mutation):
                user = self.user()
                if mutation == 'source':
                    user['source'] = 'agent_inferred'
                elif mutation == 'speaker':
                    user['speaker_role'] = 'agent'
                else:
                    user['self_granted'] = True
                r = self.gate('user-accepted', asset_stage='visual-pass', tech=tech,
                              reviews=reviews, users=[user], expected=expected)
                self.assertFalse(r['allowed'])
                self.assertEqual(r['decision'], 'blocked')
                self.assertEqual(r['status']['user'], 'unverified')
                self.assertTrue(any(e['kind'] == 'user_record' and
                                    e['reason'] in ('user_self_grant_forbidden',
                                                    'speaker_not_user')
                                    for e in r['invalidates']))
                self.assertTrue(any('user_self_grant_forbidden' in reason or
                                    'speaker_not_user' in reason or
                                    'not_verbatim' in reason
                                    for reason in r['reasons']))

    def test_user_missing_verbatim_and_reject(self):
        tech = self.tech()
        reviews = [self.report()]
        expected = self.expected()
        user = self.user()
        user['verbatim'] = '   '
        r = self.gate('user-accepted', asset_stage='visual-pass', tech=tech,
                      reviews=reviews, users=[user], expected=expected)
        self.assertFalse(r['allowed'])
        self.assertEqual(r['status']['user'], 'unverified')
        self.assertTrue(any(e['reason'] == 'missing_verbatim' for e in r['invalidates']))

        reject = self.user()
        reject['decision'] = 'reject'
        r = self.gate('user-accepted', asset_stage='visual-pass', tech=tech,
                      reviews=reviews, users=[reject], expected=expected)
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'rejected')
        self.assertEqual(r['status']['user'], 'rejected')
        self.assertTrue(any('user_rejected' in reason for reason in r['reasons']))

    def test_user_accept_cannot_skip_missing_visual_gate(self):
        r = self.gate('user-accepted', asset_stage='visual-pass', tech=self.tech(),
                      reviews=[], users=[self.user()])
        self.assertFalse(r['allowed'])
        self.assertEqual(r['decision'], 'blocked')
        self.assertEqual(r['status']['user'], 'accepted')
        self.assertEqual(r['status']['visual'], 'unverified')
        self.assertTrue(any('prerequisite_visual_not_pass' in reason
                            for reason in r['reasons']))

    def test_asset_revision_invalidates_old_review_and_user_record(self):
        new_hash = hashlib.sha256(b'asset:v3').hexdigest()
        tech = self.tech()
        for row in tech['readings']:
            row['asset_hash'] = new_hash
            row['asset_version'] = 'r2-i03'
        r = self.gate('visual-pass', asset_stage='tech-pass', tech=tech,
                      reviews=[self.report()], users=[self.user()],
                      asset_overrides={'asset_version': 'r2-i03', 'asset_hash': new_hash})
        self.assertFalse(r['allowed'])
        self.assertEqual(r['status']['tech'], 'pass')
        self.assertEqual(r['status']['visual'], 'invalidated')
        self.assertEqual(r['status']['user'], 'invalidated')
        losses = {(e['kind'], e['reason']) for e in r['invalidates']}
        self.assertIn(('review', 'asset_revised'), losses)
        self.assertIn(('user_record', 'asset_revised'), losses)

    # ---- rollback record ----
    def test_rollback_best_version_record(self):
        history = [
            {'asset_version': 'r2-i00', 'asset_hash': hashlib.sha256(b'asset:v0').hexdigest(),
             'stage': 'user-accepted', 'similarity': 80.0,
             'recorded_at': '2026-12-10T00:00:00Z'},
            {'asset_version': 'r2-i01', 'asset_hash': hashlib.sha256(b'asset:v1').hexdigest(),
             'stage': 'visual-pass', 'similarity': 86.0,
             'recorded_at': '2026-12-11T00:00:00Z'},
            {'asset_version': 'r2-i02', 'asset_hash': hashlib.sha256(b'asset:v2').hexdigest(),
             'stage': 'visual-pass', 'similarity': 91.0, 'best_checkpoint': True,
             'recorded_at': '2026-12-12T00:00:00Z'},
        ]
        tech = self.tech()
        tech['readings'][0]['status'] = 'partial'
        r = self.gate('tech-pass', asset_stage='candidate', tech=tech, history=history)
        self.assertFalse(r['allowed'])
        self.assertTrue(r['rollback']['should_rollback'])
        self.assertEqual(r['rollback']['best_version']['asset_version'], 'r2-i00')
        record = r['rollback']['record']
        self.assertEqual(record['schema'], 'gate_rollback.v1')
        self.assertEqual(record['to']['asset_version'], 'r2-i00')
        self.assertEqual(record['from']['asset_version'], self.scene['asset']['asset_version'])

        # current is already best -> no rollback record
        current_history = [{'asset_version': self.scene['asset']['asset_version'],
                            'asset_hash': self.scene['asset']['asset_hash'],
                            'stage': 'user-accepted', 'similarity': 95.0}]
        r = self.gate('candidate', asset_stage='candidate', tech=self.tech(),
                      history=current_history)
        self.assertFalse(r['rollback']['should_rollback'])
        self.assertIsNone(r['rollback']['record'])
        self.assertTrue(r['rollback']['current_is_best'])

        # regression while advancing still recommends rollback
        history_reg = [{'asset_version': 'r2-i01',
                        'asset_hash': hashlib.sha256(b'asset:v1').hexdigest(),
                        'stage': 'visual-pass', 'similarity': 90.0}]
        r = self.gate('candidate', asset_stage='draft', tech=None, history=history_reg,
                      asset_overrides={'similarity': 70.0})
        self.assertTrue(r['allowed'])
        self.assertTrue(r['rollback']['regression'])
        self.assertTrue(r['rollback']['should_rollback'])
        self.assertIsNotNone(r['rollback']['record'])
        self.assertTrue(any('rollback_recommended' in reason for reason in r['reasons']))

    def test_stage_side_states_require_resume_stage(self):
        asset = copy.deepcopy(self.scene['asset'])
        asset['stage'] = 'rejected'
        with self.assertRaises(quality_gate.GateError):
            quality_gate.asset_stage_gate(asset, 'tech-pass', self.tech(), None, None,
                                          artifact_root=self.scene['root'])


if __name__ == '__main__':
    unittest.main(verbosity=2)

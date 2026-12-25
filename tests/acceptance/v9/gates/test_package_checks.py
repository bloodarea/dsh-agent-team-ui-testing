"""Normal and deliberate-failure tests for tests/acceptance/v9/_internal_tools/package_checks.py."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

import gates_fixtures as fx

package_checks = fx.package_checks


class PackageCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.scene = fx.build_scene(Path(cls._tmp.name) / 'scene')

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def temp_copy(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        copied = Path(tmp.name) / 'root'
        fx.copy_tree(self.scene['root'], copied)
        return copied

    def load(self, root, rel):
        return json.loads((Path(root) / rel).read_text(encoding='utf-8'))

    def dump(self, root, rel, obj):
        fx.write_json(Path(root) / rel, obj)

    # ---- normal path ----
    def test_manifest_ok(self):
        r = package_checks.check_asset_manifest(self.scene['manifest'],
                                                root=self.scene['root'])
        self.assertTrue(r['ok'], r['errors'])
        self.assertEqual(r['errors'], [])
        self.assertEqual(r['summary']['steps'], 5)
        self.assertEqual(r['summary']['artifacts'], 7)
        self.assertEqual(r['summary']['seed'], fx.RENDER['seed'])

    def test_review_pack_ok_with_all_bindings(self):
        r = package_checks.check_review_pack(
            self.scene['root'], 'review_pack.json',
            expected=fx.expected_for(self.scene),
            camera_registry=self.scene['registry'],
            manifest=self.scene['manifest'],
            review_report=self.scene['report'],
            panel_dir=str(self.scene['panel_dir']))
        self.assertTrue(r['ok'], r['errors'])
        ids = {check['id'] for check in r['checks']}
        for expected_id in ('review_pack_validation', 'expected_binding', 'fixed_seed',
                            'fixed_camera', 'manifest_binding', 'report_binding',
                            'panel_binding'):
            self.assertIn(expected_id, ids)
        self.assertEqual(r['summary']['seed'], fx.RENDER['seed'])
        self.assertEqual(r['summary']['image_count'], 6)
        self.assertTrue(r['summary']['panel_bound'])

    def test_bundle_ok(self):
        r = package_checks.check_bundle(
            self.scene['root'],
            manifest_path='asset_manifest.json',
            pack_path='review_pack.json',
            report_path='review_report.json',
            panel_dir=str(self.scene['panel_dir']),
            camera_registry_path='camera_registry.json',
            expected=fx.expected_for(self.scene))
        self.assertTrue(r['ok'], r['errors'])
        self.assertEqual(r['check'], 'bundle')

    # ---- manifest deliberate failures ----
    def test_manifest_missing_seed_fails(self):
        manifest = copy.deepcopy(self.scene['manifest'])
        del manifest['seed']
        r = package_checks.check_asset_manifest(manifest, root=self.scene['root'])
        self.assertFalse(r['ok'])
        self.assertTrue(any(check['id'] == 'seed_and_params' and not check['ok']
                            for check in r['checks']))
        self.assertTrue(any('seed' in error for error in r['errors']))

    def test_manifest_bad_schema_and_missing_fields(self):
        manifest = copy.deepcopy(self.scene['manifest'])
        manifest['schema'] = 'asset_manifest.v0'
        del manifest['asset_hash']
        r = package_checks.check_asset_manifest(manifest, root=self.scene['root'])
        self.assertFalse(r['ok'])
        self.assertTrue(any('schema' in error for error in r['errors']))
        r = package_checks.check_asset_manifest(['not', 'an', 'object'])
        self.assertFalse(r['ok'])

    def test_manifest_artifact_hash_mismatch_and_missing_file(self):
        root = self.temp_copy()
        target = root / 'artifacts' / 'scene.blend'
        target.write_bytes(target.read_bytes() + b'tampered')
        r = package_checks.check_asset_manifest(self.scene['manifest'], root=root)
        self.assertFalse(r['ok'])
        self.assertTrue(any('sha256 mismatch' in error for error in r['errors']))

        root2 = self.temp_copy()
        (root2 / 'artifacts' / 'tech_report.json').unlink()
        r = package_checks.check_asset_manifest(self.scene['manifest'], root=root2)
        self.assertFalse(r['ok'])
        self.assertTrue(any('file not found' in error for error in r['errors']))

    def test_manifest_step_hash_mismatch_fails(self):
        manifest = copy.deepcopy(self.scene['manifest'])
        manifest['steps'][2]['asset_hash'] = '0' * 64
        r = package_checks.check_asset_manifest(manifest, root=self.scene['root'])
        self.assertFalse(r['ok'])
        self.assertTrue(any('steps[2].asset_hash' in error for error in r['errors']))

    def test_manifest_stage_skip_fails(self):
        manifest = copy.deepcopy(self.scene['manifest'])
        del manifest['steps'][1]  # remove candidate: draft -> tech-pass is a skip
        r = package_checks.check_asset_manifest(manifest, root=self.scene['root'])
        self.assertFalse(r['ok'])
        self.assertTrue(any('illegal stage transition' in error for error in r['errors']))

    def test_manifest_missing_step_evidence_and_user_hash_fail(self):
        manifest = copy.deepcopy(self.scene['manifest'])
        manifest['steps'][2]['evidence'] = []
        manifest['steps'][4]['user_record_sha256'] = 'bad'
        r = package_checks.check_asset_manifest(manifest, root=self.scene['root'])
        self.assertFalse(r['ok'])
        self.assertTrue(any('requires at least one evidence entry' in error
                            for error in r['errors']))
        self.assertTrue(any('user_record_sha256' in error for error in r['errors']))

    def test_manifest_invalidated_artifacts_conflict_fails(self):
        manifest = copy.deepcopy(self.scene['manifest'])
        manifest['invalidated_artifacts'].append({
            'artifact_id': 'blend',
            'path': 'artifacts/scene.blend',
            'sha256': manifest['artifacts'][0]['sha256'],
            'reason': 'should not still be active',
        })
        manifest['invalidated_artifacts'].append({
            'artifact_id': 'texture_report',
            'path': 'artifacts/old_broken_texture.bin',
            'sha256': manifest['artifacts'][2]['sha256'],
            'reason': 'should not be cited by steps',
        })
        r = package_checks.check_asset_manifest(manifest, root=self.scene['root'])
        self.assertFalse(r['ok'])
        self.assertTrue(any('still listed in artifacts' in error for error in r['errors']))
        self.assertTrue(any('references invalidated artifact' in error
                            for error in r['errors']))

    # ---- review_pack deliberate failures ----
    def test_review_pack_tampered_image_fails(self):
        root = self.temp_copy()
        image = root / 'pack_images' / 'front_full.png'
        image.write_bytes(image.read_bytes() + b'x')
        r = package_checks.check_review_pack(root, 'review_pack.json')
        self.assertFalse(r['ok'])
        self.assertTrue(any('hash mismatch' in error for error in r['errors']))

    def test_review_pack_missing_class_and_version_mismatch_fail(self):
        root = self.temp_copy()
        pack = self.load(root, 'review_pack.json')
        del pack['images']['back_full']
        self.dump(root, 'review_pack.json', pack)
        r = package_checks.check_review_pack(root, 'review_pack.json')
        self.assertFalse(r['ok'])
        self.assertTrue(any('missing required' in error for error in r['errors']))

        root2 = self.temp_copy()
        pack2 = self.load(root2, 'review_pack.json')
        pack2['images']['front_full']['asset_version'] = 'r2-i01'
        self.dump(root2, 'review_pack.json', pack2)
        r = package_checks.check_review_pack(root2, 'review_pack.json')
        self.assertFalse(r['ok'])
        self.assertTrue(any('asset_version' in error for error in r['errors']))

    def test_review_pack_camera_drift_fails(self):
        root = self.temp_copy()
        pack = self.load(root, 'review_pack.json')
        pack['images']['face_closeup']['camera']['location'][0] += 0.25
        self.dump(root, 'review_pack.json', pack)
        r = package_checks.check_review_pack(
            root, 'review_pack.json', camera_registry=self.scene['registry'],
            manifest=self.scene['manifest'])
        self.assertFalse(r['ok'])
        self.assertTrue(any('camera drift' in error for error in r['errors']),
                        r['errors'])

    def test_review_pack_seed_mismatch_fails(self):
        root = self.temp_copy()
        pack = self.load(root, 'review_pack.json')
        pack['render']['seed'] = 9999
        self.dump(root, 'review_pack.json', pack)
        r = package_checks.check_review_pack(
            root, 'review_pack.json', camera_registry=self.scene['registry'],
            manifest=self.scene['manifest'])
        self.assertFalse(r['ok'])
        self.assertTrue(any('seed' in error for error in r['errors']))

    def test_review_pack_expected_seed_mismatch_fails(self):
        expected = fx.expected_for(self.scene)
        expected['seed'] = 4321
        r = package_checks.check_review_pack(self.scene['root'], 'review_pack.json',
                                             expected=expected)
        self.assertFalse(r['ok'])
        self.assertTrue(any('expected.seed' in error for error in r['errors']))

    def test_report_pack_hash_mismatch_fails(self):
        report = copy.deepcopy(self.scene['report'])
        report['pack_sha256'] = 'f' * 64
        r = package_checks.check_review_pack(
            self.scene['root'], 'review_pack.json',
            manifest=self.scene['manifest'], review_report=report,
            panel_dir=str(self.scene['panel_dir']))
        self.assertFalse(r['ok'])
        self.assertTrue(any('report.pack_sha256' in error for error in r['errors']))

    def test_panel_sheet_tamper_fails(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        panel_dir = Path(tmp.name) / 'panel'
        fx.copy_tree(self.scene['panel_dir'], panel_dir)
        sheet = panel_dir / 'sheet.json'
        sheet.write_bytes(sheet.read_bytes() + b'\n')
        r = package_checks.check_review_pack(
            self.scene['root'], 'review_pack.json',
            review_report=self.scene['report'], panel_dir=str(panel_dir))
        self.assertFalse(r['ok'])
        self.assertTrue(any('sheet.json hash does not match' in error
                            for error in r['errors']))

    def test_bundle_cross_manifest_hash_mismatch_fails(self):
        manifest = copy.deepcopy(self.scene['manifest'])
        manifest['asset_hash'] = '0' * 64
        r = package_checks.check_bundle(
            self.scene['root'], manifest=manifest, pack_path='review_pack.json',
            report_path='review_report.json', panel_dir=str(self.scene['panel_dir']),
            camera_registry=self.scene['registry'],
            expected=fx.expected_for(self.scene))
        self.assertFalse(r['ok'])
        self.assertTrue(any('asset_hash' in error for error in r['errors']))
        self.assertTrue(any(check['id'] == 'bundle_cross_binding' and not check['ok']
                            for check in r['checks']))

    def test_manifest_review_pack_cross_binding(self):
        r = package_checks.check_asset_manifest(
            self.scene['manifest'], root=self.scene['root'],
            review_pack=self.scene['pack'])
        self.assertTrue(r['ok'], r['errors'])
        r = package_checks.check_asset_manifest(
            self.scene['manifest'], root=self.scene['root'],
            review_pack={**self.scene['pack'], 'asset_hash': '0' * 64})
        self.assertFalse(r['ok'])
        self.assertTrue(any('review_pack.asset_hash' in error for error in r['errors']))


if __name__ == '__main__':
    unittest.main(verbosity=2)

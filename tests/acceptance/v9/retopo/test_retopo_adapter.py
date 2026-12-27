"""Acceptance tests for retopo_adapter.v1 (python -B, offline core)."""

import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
TOOL = ROOT / 'tests' / 'acceptance' / 'v9' / '_internal_tools' / 'retopo_adapter.py'
sys.path.insert(0, str(TOOL.parent))
import retopo_adapter as ra  # noqa: E402

CUBE_V = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
          [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]
CUBE_F = [[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 5, 4],
          [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]


class WorkcopyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='v9-retopo-'))
        self.source = self.tmp / 'shoulder.blend'
        self.source.write_bytes(b'ORIGINAL-MODEL-BYTES-v1')

    def test_prepare_does_not_modify_original_and_rollback_restores(self):
        before = self.source.read_bytes()
        workdir = self.tmp / 'work'
        result = ra.prepare_workcopy(self.source, workdir)
        self.assertTrue(result['sourceUnmodified'])
        self.assertEqual(self.source.read_bytes(), before)
        workcopy = Path(result['workcopy']['path'])
        self.assertEqual(workcopy.read_bytes(), before)
        self.assertEqual(result['workcopy']['sha256'], ra.digest_bytes(before))
        workcopy.write_bytes(b'MODIFIED-LOCAL-QUAD-PATCH')
        snap = ra.snapshot_workcopy(workdir, 'local_patch')
        self.assertEqual(snap['version'], 2)
        self.assertEqual(snap['sha256'], ra.digest_bytes(b'MODIFIED-LOCAL-QUAD-PATCH'))
        self.assertTrue(ra.verify_original(workdir)['ok'])
        rb = ra.rollback_workcopy(workdir, 1)
        self.assertTrue(rb['ok'])
        self.assertTrue(rb['workcopyMatchesSource'])
        self.assertEqual(workcopy.read_bytes(), before)
        self.assertEqual(self.source.read_bytes(), before)
        manifest = json.loads((workdir / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['currentVersion'], 1)
        self.assertEqual(manifest['history'][-1]['action'], 'rollback')
        self.assertEqual(manifest['versions'][0]['version'], 1)

    def test_source_tamper_is_detected_and_blocks_snapshot_and_rollback(self):
        workdir = self.tmp / 'work'
        ra.prepare_workcopy(self.source, workdir)
        self.source.write_bytes(b'TAMPERED')
        with self.assertRaises(ValueError):
            ra.snapshot_workcopy(workdir, 'should_fail')
        with self.assertRaises(ValueError):
            ra.rollback_workcopy(workdir, 1)
        self.assertFalse(ra.verify_original(workdir)['ok'])

    def test_refuses_existing_workdir_and_missing_source(self):
        workdir = self.tmp / 'work'
        workdir.mkdir()
        with self.assertRaises(ValueError):
            ra.prepare_workcopy(self.source, workdir)
        with self.assertRaises(FileNotFoundError):
            ra.prepare_workcopy(self.tmp / 'missing.blend', self.tmp / 'work2')

    def test_unknown_rollback_version_fails(self):
        workdir = self.tmp / 'work'
        ra.prepare_workcopy(self.source, workdir)
        with self.assertRaises(ValueError):
            ra.rollback_workcopy(workdir, 99)

    def test_vertex_group_conventions(self):
        result = ra.validate_vertex_groups(
            ['RG_shoulder', 'TZ_a__b', 'LOCK', 'FEATURE_rim',
             'LOOP_shoulder_ring', 'ARC_shoulder_seam'])
        self.assertTrue(result['ok'])
        self.assertEqual(result['unknown'], [])
        bad = ra.validate_vertex_groups(['RG_shoulder', 'not_a_group'])
        self.assertFalse(bad['ok'])
        self.assertEqual(bad['unknown'], ['not_a_group'])
        with self.assertRaises(ValueError):
            ra.validate_vertex_groups(['LOCK', 'LOCK'])


class MeshQaTests(unittest.TestCase):
    def test_cube_metrics_and_wireframe(self):
        result = ra.mesh_qa(CUBE_V, CUBE_F)
        self.assertTrue(result['ok'])
        m = result['metrics']
        self.assertEqual(m['quadRatio'], 1.0)
        self.assertEqual(m['nonManifoldEdges'], 0)
        self.assertEqual(m['boundaryEdges'], 0)
        self.assertEqual(m['edgeCount'], 12)
        self.assertEqual(m['connectedComponents'], 1)
        self.assertEqual(m['eulerCharacteristic'], 2)
        self.assertEqual(m['poleVertices'], 0)
        self.assertEqual(m['degenerateFaces'], 0)
        tmp = Path(tempfile.mkdtemp(prefix='v9-wire-'))
        svg = ra.wireframe_svg(CUBE_V, CUBE_F, tmp / 'cube.svg', title='cube')
        text = Path(svg['path']).read_text(encoding='utf-8')
        self.assertIn('<svg', text)
        self.assertIn('<line', text)
        self.assertIn('V=8 F=6 E=12', text)
        self.assertEqual(svg['edgeCount'], 12)
        self.assertEqual(svg['boundaryEdges'], 0)

    def test_triangle_mesh_fails_quad_gate_and_nonmanifold_detected(self):
        tri = ra.mesh_qa([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]])
        self.assertFalse(tri['ok'])
        self.assertEqual(tri['metrics']['quadRatio'], 0.0)
        self.assertEqual(tri['metrics']['boundaryEdges'], 3)
        # Duplicate face makes every edge non-manifold.
        m = ra.mesh_qa(CUBE_V, CUBE_F + [CUBE_F[0]])
        self.assertFalse(m['ok'])
        self.assertGreater(m['metrics']['nonManifoldEdges'], 0)

    def test_deformation_stats_pass_and_collapse_fails(self):
        deformed = [[x * 1.05, y, z] for x, y, z in CUBE_V]
        good = ra.deformation_stats(CUBE_V, deformed, CUBE_F)
        self.assertTrue(good['ok'])
        self.assertGreater(good['metrics']['maxDisplacement'], 0)
        self.assertAlmostEqual(good['metrics']['edgeStretchMax'], 1.05, places=4)
        collapsed = [[0.0, 0.0, 0.0]] * len(CUBE_V)
        bad = ra.deformation_stats(CUBE_V, collapsed, CUBE_F)
        self.assertFalse(bad['ok'])
        self.assertTrue(any(c['id'] == 'area_collapse' and not c['ok']
                            for c in bad['checks']))

    def test_invalid_mesh_structure_is_rejected(self):
        with self.assertRaises(ValueError):
            ra.mesh_qa(CUBE_V, [[0, 1]])
        with self.assertRaises(ValueError):
            ra.mesh_qa(CUBE_V, [[0, 1, 99]])
        with self.assertRaises(ValueError):
            ra.mesh_qa([[0, 0, float('nan')]], [[0, 0, 0]])


class ReferenceSkillTests(unittest.TestCase):
    def test_reference_selftest_runs_with_python_B(self):
        skill = ROOT / 'references' / 'quad-retopology'
        if not (skill / 'scripts' / 'selftest.py').is_file():
            self.skipTest('references/quad-retopology not present')
        result = ra.run_quad_selftest(skill, timeout=240)
        self.assertTrue(result['ok'], result['stdoutTail'])
        self.assertEqual(result['exitCode'], 0)
        self.assertIn('-B', result['command'])
        self.assertTrue(result['reference']['SKILL.md']['exists'])
        self.assertIn('all checks passed', '\n'.join(result['stdoutTail']))

    def test_cli_prepare_snapshot_rollback_roundtrip(self):
        tmp = Path(tempfile.mkdtemp(prefix='v9-retopo-cli-'))
        source = tmp / 'model.bin'
        source.write_bytes(b'abc')
        workdir = tmp / 'w'
        def run(*args):
            return subprocess.run([sys.executable, '-B', str(TOOL), *map(str, args)],
                                  capture_output=True, text=True)
        p = run('prepare', '--source', source, '--workdir', workdir)
        self.assertEqual(p.returncode, 0, p.stderr)
        manifest = json.loads((workdir / 'manifest.json').read_text(encoding='utf-8'))
        workcopy = Path(manifest['workcopy']['path'])
        workcopy.write_bytes(b'abc-v2')
        s = run('snapshot', '--workdir', workdir, '--label', 'v2')
        self.assertEqual(s.returncode, 0, s.stderr)
        r = run('rollback', '--workdir', workdir, '--version', '1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(workcopy.read_bytes(), b'abc')
        self.assertEqual(source.read_bytes(), b'abc')


if __name__ == '__main__':
    unittest.main(verbosity=2)

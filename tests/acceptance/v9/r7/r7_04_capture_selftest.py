"""Lightweight capture plumbing checks. Run with Python -B outside Blender."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

import numpy as np
from PIL import Image

import r7_04_regression as regression


class Vector(np.ndarray):
    def __new__(cls, values):
        return np.asarray(values, dtype=float).view(cls)

    @property
    def x(self):
        return self[0]

    @property
    def y(self):
        return self[1]


def new_clay(name):
    inputs = {name: NS(default_value=None) for name in ('Base Color', 'Roughness', 'Metallic')}
    return NS(name=name, node_tree=NS(nodes=[NS(type='BSDF_PRINCIPLED', inputs=inputs)]))


with patch.dict(sys.modules, {'bpy': NS(data=NS(materials=NS(new=new_clay))),
                              'mathutils': NS(Vector=Vector)}):
    import r7_04_capture as capture


class Vertices:
    def __init__(self, coords):
        self.coords = np.asarray(coords, dtype=float).reshape(-1, 3)

    def __len__(self):
        return len(self.coords)

    def foreach_get(self, name, dest):
        assert name == 'co'
        dest[:] = self.coords.ravel()


class Materials(list):
    def __init__(self, values):
        super().__init__(values)
        self.fail_once = False

    def __setitem__(self, index, value):
        if self.fail_once:
            self.fail_once = False
            raise RuntimeError('injected clay assignment failure')
        super().__setitem__(index, value)

    def clear(self):
        raise AssertionError('must not clear existing material slots')

    def pop(self, index=0):
        return super().pop(index)


class Mesh:
    def __init__(self, coords=(), materials=()):
        self.vertices = Vertices(coords)
        self.materials = Materials(materials)

    def as_pointer(self):
        return id(self)


class CaptureTests(unittest.TestCase):
    def test_union_world_bbox_includes_parented_parts(self):
        # The largest mesh's own bounds are not the asset bounds. The smaller
        # part has both a local origin and a rotated/translated parent.
        first = NS(data=Mesh([(0, 0, 0), (1, 1, 1), (-1, -1, -1)]),
                   matrix_world=np.eye(4))
        parent = np.array([[0, -1, 0, 10], [1, 0, 0, 5], [0, 0, 1, 3], [0, 0, 0, 1]])
        local = np.eye(4)
        local[:3, 3] = [1, 2, 3]
        second = NS(data=Mesh([(0, 0, 0), (2, 1, -1)]), matrix_world=parent @ local)
        empty = NS(data=Mesh(), matrix_world=np.eye(4))
        lo, hi, count = capture.world_bbox([first, second, empty])
        np.testing.assert_array_equal(lo, [-1, -1, -1])
        np.testing.assert_array_equal(hi, [8, 8, 6])
        self.assertEqual(count, 5)
        with self.assertRaisesRegex(ValueError, 'no finite mesh bounds'):
            capture.world_bbox([empty])

    def test_original_cameras_and_independent_neck_back(self):
        for label in ('anime', 'realistic'):
            with self.subTest(label=label):
                refpath, ref = regression.reference(label)
                lo = np.asarray(ref['bbox']['bbox_min']) - 0.03
                hi = np.asarray(ref['bbox']['bbox_max']) + 0.04
                opts = dict(face_band=ref['bbox']['face_band_fraction_from_bottom'],
                            neck_band=ref['bbox']['neck_band_fraction_from_bottom'],
                            clip_end=200.0)
                plans, measured = capture.plan_views(lo, hi, capture.VIEW_ORDER_ALL, **opts)
                bbox_copy = copy.deepcopy(measured)
                self.assertNotEqual(plans, ref['cameras'])
                reference = capture.match_framing(refpath, label, plans, measured, ref['render'])
                self.assertEqual(plans, ref['cameras'])
                self.assertEqual(measured, bbox_copy)
                self.assertEqual(reference['sha256'], regression.REFERENCE_SHA[label])
                rear, measured = capture.plan_views(lo, hi, [capture.NECK_BACK_VIEW], **opts)
                reference = capture.match_framing(refpath, label, rear, measured, ref['render'])
                self.assertEqual(len(rear), 1)
                self.assertEqual(rear[0]['azimuth_deg'], 270.0)
                front = ref['cameras'][-1]
                np.testing.assert_allclose(np.asarray(front['location']) + rear[0]['location'],
                                           2 * np.asarray(front['target']), atol=1e-6)
                for key in ('target', 'lens_mm', 'distance', 'fit_height', 'clip_end'):
                    self.assertEqual(rear[0][key], front[key])
                self.assertEqual(reference['mode'], 'mirrored_world_neck_framing')

    def test_cpu_cameras_require_explicit_control_mode(self):
        refpath, ref = regression.reference('anime')
        opts = dict(face_band=ref['bbox']['face_band_fraction_from_bottom'],
                    neck_band=ref['bbox']['neck_band_fraction_from_bottom'])
        plans, bbox = capture.plan_views(np.array([-1., -1., -1.]), np.array([1., 1., 1.]),
                                         capture.VIEW_ORDER_ALL, **opts)
        cpu = dict(ref['render'], engine='CYCLES', engine_requested='CYCLES_CPU', device='CPU',
                   samples_applied={'cycles.samples': 24})
        with self.assertRaises(ValueError):
            capture.match_framing(refpath, 'anime', plans, bbox, cpu)
        capture.match_framing(refpath, 'anime', plans, bbox, cpu, cpu_control=True)
        self.assertEqual(plans, ref['cameras'])
        cpu['resolution'] = [512, 512]
        with self.assertRaises(ValueError):
            capture.match_framing(refpath, 'anime', plans, bbox, cpu, cpu_control=True)

    def test_cpu_pair_verifier_uses_only_cpu_baseline(self):
        # These generated solid-color PNGs are plumbing fixtures only.
        # No historical capture files are written or used as fake CPU data.
        label = 'anime'
        _, historical = regression.reference(label)
        with tempfile.TemporaryDirectory(prefix='r7-04-selftest-') as temporary:
            root = Path(temporary)
            source = root / 'old.blend'
            source.write_bytes(b'old fixture')
            candidate = root / 'new.blend'
            candidate.write_bytes(b'new fixture')
            old_sha, new_sha = map(regression.verify.sha256_file, (source, candidate))
            ref = dict(historical, blend=str(source), blendSha256=old_sha)
            cpu = dict(historical['render'], engine='CYCLES', engine_requested='CYCLES_CPU',
                       device='CPU', adaptive_sampling=False, denoising=False,
                       samples_applied={'cycles.samples': 24})

            def make_capture(stage, blend, sha):
                dest = root / stage / label
                dest.mkdir(parents=True)
                man = copy.deepcopy(ref)
                man.update(purpose=capture.CPU_PURPOSE, blend=str(blend), blendSha256=sha,
                           blendBytes=blend.stat().st_size, render=cpu,
                           cameraReference={'sha256': regression.REFERENCE_SHA[label],
                                            'mode': 'fixed_world_framing'})
                for row in man['files']:
                    path = dest / row['file']
                    rgb = (50, 80, 100) if row['pass'] == 'tex' else (100, 100, 100)
                    Image.new('RGB', (1024, 1024), rgb).save(path)
                    row.update(path=str(path), sha256=regression.verify.sha256_file(path),
                               pixelSha256=regression.verify.pixel_sha256(path))
                manifest = dest / 'manifest.json'
                manifest.write_text(json.dumps(man), encoding='utf-8')
                return manifest, man

            _, _ = make_capture('baseline', source, old_sha)
            path, man = make_capture('candidate', candidate, new_sha)
            opt = NS(label=label, cpu_baseline_out=root / 'baseline', neck_back_out=None,
                     cpu_baseline_neck_back_out=None)
            report_dir = root / 'result'
            regression.run_cpu_pair(opt, path, man, candidate, root / 'reference.json', ref, report_dir)
            report = json.loads((report_dir / 'cpu-pair.json').read_text())
            self.assertEqual(report['imagesPerAsset'], 14)
            self.assertEqual(report['visualVerdict'], 'REVIEW_REQUIRED')
            self.assertEqual(report['render']['engine'], 'CYCLES')
            self.assertNotIn('neck', report)
            man['render'] = historical['render']
            with self.assertRaisesRegex(ValueError, 'CPU render settings mismatch'):
                regression.run_cpu_pair(opt, path, man, candidate, root / 'reference.json', ref,
                                        root / 'mixed-engine')

    def test_clay_restores_multi_slot_shared_and_object_linked_materials(self):
        skin, cloth, local = object(), object(), object()
        mesh = Mesh(materials=[skin, None, cloth])
        shared_a = NS(data=mesh, material_slots=[NS(link='DATA'), NS(link='DATA'),
                                               NS(link='OBJECT', material=local)])
        shared_b = NS(data=mesh, material_slots=[NS(link='DATA'), NS(link='DATA'),
                                               NS(link='OBJECT', material=None)])
        other = NS(data=Mesh(materials=[cloth]), material_slots=[NS(link='DATA')])
        bare = NS(data=Mesh(), material_slots=[])
        clay, saved = capture.apply_clay([shared_a, shared_b, other, bare])
        self.assertEqual(mesh.materials, [clay, clay, clay])
        self.assertIs(shared_a.material_slots[2].material, clay)
        self.assertIs(shared_b.material_slots[2].material, clay)
        self.assertEqual(other.data.materials, [clay])
        self.assertEqual(bare.data.materials, [clay])
        capture.restore_materials(saved)
        self.assertEqual(mesh.materials, [skin, None, cloth])
        self.assertIs(shared_a.material_slots[2].material, local)
        self.assertIsNone(shared_b.material_slots[2].material)
        self.assertEqual(other.data.materials, [cloth])
        self.assertEqual(bare.data.materials, [])

    def test_partial_clay_apply_failure_restores_previous_mesh(self):
        skin, cloth = object(), object()
        first = NS(data=Mesh(materials=[skin]), material_slots=[NS(link='DATA')])
        second = NS(data=Mesh(materials=[cloth]), material_slots=[NS(link='DATA')])
        second.data.materials.fail_once = True
        with self.assertRaisesRegex(RuntimeError, 'injected clay assignment failure'):
            capture.apply_clay([first, second])
        self.assertEqual(first.data.materials, [skin])
        self.assertEqual(second.data.materials, [cloth])


if __name__ == '__main__':
    unittest.main(verbosity=2)

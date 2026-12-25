"""Acceptance tests for the offline V9 reference pack builder.

Run with:
    python -B -m unittest tests.acceptance.v9.inputs.test_reference_pack -v
"""

from hashlib import sha256
import importlib.util
import json
import math
from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageDraw


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
REF_ROOT = REPO / 'docs' / 'internal' / 'blender-agent' / 'v9-input'
SPEC_PATH = HERE / 'reference_input.v1.json'
MODULE_PATH = REPO / 'tests' / 'acceptance' / 'v9' / '_internal_tools' / 'reference_pack.py'
MANIFEST_SHA256 = (
    '7dc15352df9c34e396d2e751514f6c3d613a7ff9d6d5fe6f51a22f9b891391d1')

spec_loader = importlib.util.spec_from_file_location('v9_reference_pack', MODULE_PATH)
rp = importlib.util.module_from_spec(spec_loader)
spec_loader.loader.exec_module(rp)


def png(path, size=(40, 30), color=(10, 20, 30)):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new('RGB', size, color)
    draw = ImageDraw.Draw(image)
    for x in range(size[0]):
        draw.line([(x, 0), (x, size[1] - 1)], fill=((x * 7) % 256, 40, 90))
    image.save(path, format='PNG')


def file_row(root, rel):
    path = root / rel
    with Image.open(path) as image:
        size = list(image.size)
    return {'path': rel, 'size': size, 'sha256': sha256(path.read_bytes()).hexdigest()}


def minimal_spec(root, rel='img.png', *, exclude=None, probes=None, required=None,
                 required_classes=None, features=None, anchor=None, out_view='v'):
    row = file_row(root, rel)
    cfg = {
        'viewpoint': 'synthetic view',
        'features': features if features is not None else ['synthetic feature'],
        'roiVersion': 'test-roi.v1',
        'required': required or [],
        'exclude': exclude or [],
        'segments': {'span': [[20, 10], [30, 10]]},
        'ratios': {'spanRatio': ['span', 'span']},
        'probes': probes or [],
    }
    if anchor is not None:
        cfg['anchor'] = anchor
    spec = {
        'schema': 'reference_input.v1',
        'files': {out_view: row},
        'views': {out_view: cfg},
        'requiredViews': [out_view],
        'conflicts': [],
    }
    if required_classes is not None:
        spec['requiredRoiClasses'] = required_classes
    return spec


class RealReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = json.loads(SPEC_PATH.read_text(encoding='utf-8'))
        cls.lock = rp.manifest_lock(REF_ROOT, 'manifest.json')
        cls.manifest_hash = sha256((REF_ROOT / 'manifest.json').read_bytes()).hexdigest()
        cls.tmp = tempfile.TemporaryDirectory(prefix='v9-refpack-')
        cls.out = Path(cls.tmp.name) / 'pack'
        cls.result = rp.build(REF_ROOT, cls.spec, cls.out)
        cls.pack = json.loads((cls.out / 'reference_pack.json').read_text(encoding='utf-8'))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_manifest_lock_18_sources(self):
        self.assertEqual(self.manifest_hash, MANIFEST_SHA256)
        self.assertEqual(self.lock['manifest']['sha256'], MANIFEST_SHA256)
        self.assertEqual(self.lock['manifest']['schemaVersion'], 3)
        counts = self.lock['counts']
        self.assertEqual(counts['sources'], 18)
        self.assertEqual(counts['verified'], 18)
        self.assertEqual(counts['manifestSha256Declared'], 18)
        self.assertEqual(counts['manifestSha256Absent'], 0)
        self.assertEqual(self.lock['manifestOmissions'], [])
        self.assertEqual(counts['animeCrops'], 5)
        self.assertEqual(counts['cropPixelBindings'], 5)
        categories = {}
        for source in self.lock['sources']:
            categories[source['category']] = categories.get(source['category'], 0) + 1
            actual = file_row(REF_ROOT, source['path'])
            self.assertEqual(source['hashBinding'], 'manifest-sha256')
            for field in ('sha256', 'size'):
                self.assertEqual(source['actual'][field], actual[field], source['id'])
                self.assertEqual(source['declared'][field], actual[field], source['id'])
            self.assertTrue(source['verified'])
        self.assertEqual(categories, {
            'legacy': 6, 'character-original': 1, 'anime-crop': 5, 'scene': 6})
        crops = [s for s in self.lock['sources'] if s['category'] == 'anime-crop']
        self.assertEqual({crop['id'] for crop in crops}, {
            'anime-accessories', 'anime-face', 'anime-front', 'anime-side', 'anime-back'})
        for crop in crops:
            self.assertTrue(crop['pixelMatch'])
            self.assertEqual(crop['viewBox'], self.spec['files'][crop['id']]['xyxy'])
        # Build did not modify the original manifest.
        self.assertEqual(
            sha256((REF_ROOT / 'manifest.json').read_bytes()).hexdigest(), MANIFEST_SHA256)

    def test_scene_features_match_all_panel_labels(self):
        scenes = json.loads((REF_ROOT / 'manifest.json').read_bytes())['scenes']
        self.assertEqual(len(scenes), 6)
        self.assertEqual(scenes['classroom']['assetPanel'][0], '阶梯连排塑料座椅')
        for key, scene in scenes.items():
            self.assertEqual(len(scene['assetPanel']), 5, key)
            self.assertEqual(self.pack['views']['scene-' + key]['features'],
                             scene['assetPanel'], key)

    def test_pack_structure_and_hashes(self):
        self.assertEqual(self.pack['schema'], 'reference_pack.v1')
        self.assertEqual(set(self.pack['views']), set(self.spec['requiredViews']))
        self.assertEqual(len(self.pack['views']), 16)
        for name, doc in self.pack['evidence'].items():
            path = self.out / doc['path']
            self.assertTrue(path.is_file(), name)
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), doc['sha256'])
        for view_id, view in self.pack['views'].items():
            for key in ('mask', 'roi', 'preview'):
                item = view[key]
                path = self.out / item['path']
                self.assertTrue(path.is_file(), (view_id, key))
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), item['sha256'])
            with Image.open(self.out / view['mask']['path']) as mask:
                self.assertEqual(mask.mode, 'L')
                self.assertEqual(list(mask.size), view['size'])
            self.assertEqual(view['includedPx'] + view['excludedPx'],
                             view['size'][0] * view['size'][1])

    def test_every_view_calibrated_independently_without_mm(self):
        calibration = json.loads(
            (self.out / 'calibration.json').read_text(encoding='utf-8'))
        self.assertEqual(set(calibration), set(self.spec['views']))
        self.assertEqual(len(calibration), 16)
        for view_id, cal in calibration.items():
            self.assertEqual(cal['viewId'], view_id)
            self.assertEqual(cal['px_per_mm'], 'unresolved')
            self.assertEqual(cal['scaleStatus'], 'unresolved')
            self.assertEqual(cal['calibrationMode'], 'ratio-only')
            self.assertEqual(cal['unit'], 'px')
            self.assertNotIn('scope', cal)
            self.assertNotIn('anchorEvidence', cal)
            self.assertTrue(cal['measurementsPx'])
            self.assertTrue(cal['ratios'])
            for value in cal['measurementsPx'].values():
                self.assertGreater(value, 0)
            for value in cal['ratios'].values():
                self.assertTrue(math.isfinite(value) and value > 0)
            self.assertEqual(self.pack['views'][view_id]['calibration'], cal)

    def test_required_roi_classes_and_pixel_contamination(self):
        required = {'front-remnant', 'accessories-bottom',
                    'scene-asset-panel', 'soil-base'}
        self.assertEqual(set(self.pack['requiredRoiClasses']), required)
        self.assertEqual(set(self.pack['roiSummary']), required)
        for cls in required:
            bucket = self.pack['roiSummary'][cls]
            self.assertTrue(bucket['views'], cls)
            self.assertTrue(bucket['regions'], cls)
            self.assertTrue(bucket['probes'], cls)
            for probe in bucket['probes']:
                self.assertEqual(probe['afterPx'], 0)
                self.assertEqual(probe['afterNonBackgroundPx'], 0)
                self.assertGreater(probe['beforeNonBackgroundFraction'], 0)
        front = self.pack['roiSummary']['front-remnant']['probes'][0]
        self.assertAlmostEqual(front['beforeNonBackgroundFraction'], 0.095, delta=0.001)
        self.assertEqual(front['beforePx'], 8 * 1492)
        acc = self.pack['roiSummary']['accessories-bottom']['probes'][0]
        self.assertAlmostEqual(acc['beforeNonBackgroundFraction'], 0.2734, delta=0.002)
        self.assertEqual(acc['beforePx'], 8 * 770)
        for cls in ('scene-asset-panel', 'soil-base'):
            for probe in self.pack['roiSummary'][cls]['probes']:
                self.assertGreater(probe['beforeNonBackgroundFraction'], 0.9, cls)
        scene_views = [v for v in self.pack['views'] if v.startswith('scene-')]
        self.assertEqual(len(scene_views), 6)
        for view_id in scene_views:
            self.assertEqual(set(self.pack['views'][view_id]['roiClasses']),
                             {'scene-asset-panel', 'soil-base'})
        self.assertEqual(set(self.pack['views']['anime-front']['roiClasses']),
                         {'front-remnant'})
        self.assertEqual(set(self.pack['views']['anime-accessories']['roiClasses']),
                         {'accessories-bottom'})

    def test_masks_exclude_real_contamination_pixels(self):
        with Image.open(self.out / 'mask/anime-front.png') as mask:
            self.assertEqual(mask.getpixel((0, 0)), 0)
            self.assertEqual(mask.getpixel((7, 700)), 0)
            self.assertEqual(mask.getpixel((8, 700)), 255)
            self.assertEqual(mask.getpixel((300, 700)), 255)
        with Image.open(self.out / 'mask/anime-accessories.png') as mask:
            self.assertEqual(mask.getpixel((300, 437)), 0)
            self.assertEqual(mask.getpixel((300, 429)), 255)
        with Image.open(self.out / 'mask/scene-classroom.png') as mask:
            self.assertEqual(mask.getpixel((2400, 700)), 0)
            self.assertEqual(mask.getpixel((1300, 1300)), 0)
            self.assertEqual(mask.getpixel((100, 100)), 255)

    def test_conflicts_and_lock_evidence(self):
        self.assertIn('reference_lock.v1', self.pack['evidence'])
        self.assertEqual(self.pack['lock'], self.lock)
        self.assertEqual(len(self.spec['conflicts']), 4)
        ids = {c['id'] for c in self.spec['conflicts']}
        self.assertIn('accessories-face-overlap', ids)
        self.assertTrue((self.out / 'reference_lock.v1.json').is_file())

    def test_anchor_requires_explicit_view_evidence(self):
        mask = Image.new('L', (100, 80), 255)
        cfg = {
            'viewpoint': 'synthetic anchor view',
            'segments': {'bar': [[10, 10], [60, 10]]},
            'ratios': {},
        }
        plain = rp.calibrate('v1', cfg, mask)
        self.assertEqual(plain['px_per_mm'], 'unresolved')
        anchored = dict(cfg, anchor={
            'viewId': 'v1', 'source': 'synthetic ruler with documented 50 mm span',
            'lengthMm': 50, 'points': [[10, 10], [60, 10]]})
        result = rp.calibrate('v1', anchored, mask)
        self.assertAlmostEqual(result['px_per_mm'], 1.0)
        self.assertEqual(result['scaleStatus'], 'anchored')
        self.assertEqual(result['scope'], 'anchor plane only')
        for bad in (
                dict(cfg, anchor={'viewId': 'other', 'source': 'x', 'lengthMm': 50,
                                  'points': [[10, 10], [60, 10]]}),
                dict(cfg, anchor={'viewId': 'v1', 'source': ' ', 'lengthMm': 50,
                                  'points': [[10, 10], [60, 10]]}),
                dict(cfg, anchor={'viewId': 'v1', 'source': 'x', 'lengthMm': -1,
                                  'points': [[10, 10], [60, 10]]})):
            with self.assertRaises(ValueError):
                rp.calibrate('v1', bad, mask)


class DeliberateFailureTests(unittest.TestCase):
    """Each case must be rejected loudly; silently accepting it is a defect."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='v9-refpack-neg-')
        self.root = Path(self.tmp.name) / 'root'
        self.root.mkdir()
        png(self.root / 'img.png')
        self.out = Path(self.tmp.name) / 'out'

    def tearDown(self):
        self.tmp.cleanup()

    def test_rejects_hash_mismatch(self):
        spec = minimal_spec(self.root)
        spec['files']['v']['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            rp.build(self.root, spec, self.out)

    def test_manifest_crop_rejects_wrong_hash_or_size(self):
        png(self.root / 'crop.png', (10, 30))
        row = file_row(self.root, 'crop.png')
        crop = {'file': row['path'], 'size': row['size'], 'sha256': row['sha256']}
        manifest = {'schemaVersion': 3, 'character': {
            'file': 'img.png', 'views': {'front': [0, 0, 10, 30]},
            'crops': {'front': crop}}}
        for field, value, error in (('sha256', '0' * 64, 'hash mismatch'),
                                    ('size', [9, 30], 'wrong size')):
            with self.subTest(field=field):
                manifest['character']['crops']['front'] = {**crop, field: value}
                (self.root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, error):
                    rp.manifest_lock(self.root)

    def test_rejects_crop_pixel_mismatch(self):
        png(self.root / 'parent.png', (20, 12))
        png(self.root / 'crop.png', (10, 12))
        parent = file_row(self.root, 'parent.png')
        crop = file_row(self.root, 'crop.png')
        crop.update({'parent': 'p', 'xyxy': [1, 0, 11, 12]})  # shifted -> differs
        spec = {
            'schema': 'reference_input.v1',
            'files': {'p': parent, 'c': crop},
            'views': {'c': {
                'viewpoint': 'x', 'features': ['x'], 'roiVersion': 'r',
                'required': [], 'exclude': [], 'probes': [],
                'segments': {'s': [[0, 0], [1, 0]]}}},
            'requiredViews': ['c'], 'conflicts': [],
        }
        with self.assertRaisesRegex(ValueError, 'pixel mismatch'):
            rp.build(self.root, spec, self.out)

    def test_rejects_unreviewed_view(self):
        spec = minimal_spec(self.root, features=[])
        with self.assertRaisesRegex(ValueError, 'unreviewed view'):
            rp.build(self.root, spec, self.out)

    def test_rejects_unexcluded_contamination_probe(self):
        spec = minimal_spec(
            self.root,
            exclude=[{'xyxy': [0, 0, 5, 5], 'reason': 'probe-region',
                      'roiClass': 'probe-class'}],
            probes=[{'xyxy': [0, 0, 6, 6], 'background': [0, 0, 0], 'threshold': 1,
                     'roiClass': 'probe-class', 'reason': 'probe-region'}],
            required=['probe-region'], required_classes=['probe-class'])
        with self.assertRaisesRegex(ValueError, 'contamination still included'):
            rp.build(self.root, spec, self.out)

    def test_rejects_missing_required_roi_class(self):
        spec = minimal_spec(self.root, required_classes=['front-remnant'])
        with self.assertRaisesRegex(ValueError, 'missing required ROI classes'):
            rp.build(self.root, spec, self.out)

    def test_rejects_required_roi_class_without_pixel_probe(self):
        spec = minimal_spec(
            self.root,
            exclude=[{'xyxy': [0, 0, 5, 5], 'reason': 'probe-region',
                      'roiClass': 'probe-class'}],
            required=['probe-region'], required_classes=['probe-class'])
        with self.assertRaisesRegex(ValueError, 'lack pixel probes'):
            rp.build(self.root, spec, self.out)

    def test_rejects_output_inside_reference_root(self):
        spec = minimal_spec(self.root)
        with self.assertRaisesRegex(ValueError, 'keep output separate'):
            rp.build(self.root, spec, self.root / 'out')

    def test_rejects_measurement_in_excluded_region(self):
        mask = Image.new('L', (30, 20), 255)
        ImageDraw.Draw(mask).rectangle((5, 0, 9, 19), fill=0)
        cfg = {'viewpoint': 'x', 'segments': {'s': [[0, 0], [8, 0]]}, 'ratios': {}}
        with self.assertRaisesRegex(ValueError, 'measurement in excluded region'):
            rp.calibrate('v', cfg, mask)

    def test_rejects_invalid_conflict(self):
        spec = minimal_spec(self.root)
        spec['conflicts'] = [{'views': ['v'], 'reason': 'only one view'}]
        with self.assertRaisesRegex(ValueError, 'invalid conflict'):
            rp.build(self.root, spec, self.out)

    def test_rejects_untreated_required_reason(self):
        spec = minimal_spec(self.root, required=['not-excluded'])
        with self.assertRaisesRegex(ValueError, 'untreated contamination'):
            rp.build(self.root, spec, self.out)


if __name__ == '__main__':
    unittest.main()

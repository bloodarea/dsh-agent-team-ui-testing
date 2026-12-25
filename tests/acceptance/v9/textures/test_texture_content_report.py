"""Acceptance tests for texture_content_report.v1 (python -B)."""

import base64
from io import BytesIO
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
TOOL = ROOT / 'tests' / 'acceptance' / 'v9' / '_internal_tools' / 'texture_content_report.py'
sys.path.insert(0, str(TOOL.parent))
import texture_content_report as tcr  # noqa: E402

REAL_BLACK = (ROOT / 'output/blender-review/08-V8-A-Q版角色影像/output/'
              'bake-texture-近乎全黑.png')
REAL_GLB = (ROOT / 'output/blender-review/08-V8-A-Q版角色影像/output/'
            'v8t1_whalemaid.glb')
LEGACY_GLB = (ROOT / 'output/blender-review/08-V8-A-Q版角色影像/output/'
              'v8t1_p0.glb')


def gradient_rgba(width=32, height=32):
    yy, xx = np.mgrid[0:height, 0:width]
    arr = np.zeros((height, width, 4), np.uint8)
    arr[..., 0] = (xx * 7) % 256
    arr[..., 1] = (yy * 5) % 256
    arr[..., 2] = ((xx + yy) * 3) % 256
    arr[..., 3] = 255
    return arr


def build_glb(images, material_name='TestMat'):
    """Minimal binary glTF with embedded PNG images and one material ref."""
    doc = {
        'asset': {'version': '2.0', 'generator': 'v9-texture-test'},
        'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
        'meshes': [{'name': 'm', 'primitives': [{'attributes': {}}]}],
        'materials': [{'name': material_name, 'pbrMetallicRoughness': {
            'baseColorTexture': {'index': 0}}}],
        'textures': [{'source': 0}],
        'images': [],
        'bufferViews': [],
        'buffers': [],
    }
    chunks = []
    offset = 0
    for i, png_bytes in enumerate(images):
        padded = png_bytes + b'\x00' * ((4 - len(png_bytes) % 4) % 4)
        doc['bufferViews'].append({'buffer': 0, 'byteOffset': offset,
                                   'byteLength': len(png_bytes)})
        doc['images'].append({'bufferView': i, 'mimeType': 'image/png',
                              'name': f'img{i}'})
        chunks.append(padded)
        offset += len(padded)
    doc['buffers'] = [{'byteLength': offset}]
    json_bytes = json.dumps(doc, separators=(',', ':')).encode('utf-8')
    json_bytes += b' ' * ((4 - len(json_bytes) % 4) % 4)
    bin_bytes = b''.join(chunks)
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    out = bytearray(struct.pack('<4sII', b'glTF', 2, total))
    out += struct.pack('<II', len(json_bytes), 0x4E4F534A) + json_bytes
    out += struct.pack('<II', len(bin_bytes), 0x004E4942) + bin_bytes
    return bytes(out)


class TextureContentReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='v9-tex-'))

    def png(self, name, array):
        path = self.tmp / name
        Image.fromarray(array).save(path)
        return path

    def test_image_stats_are_exact_and_decision_is_content_based(self):
        arr = gradient_rgba()
        path = self.png('gradient.png', arr)
        report = tcr.analyze_image_file(path)
        self.assertEqual(report['verdict'], 'pass')
        self.assertEqual(report['classification'], 'ok')
        content = report['content']
        stats = content['statsAll']
        expected = arr[..., :3].reshape(-1, 3).astype(np.float64)
        self.assertEqual(stats['pixelCount'], 32 * 32)
        self.assertEqual(stats['uniqueColors'],
                         int(np.unique(expected.reshape(-1, 3), axis=0).shape[0]))
        np.testing.assert_allclose(stats['rgbMean'], expected.mean(axis=0), atol=1e-5)
        np.testing.assert_allclose(stats['rgbVariance'], expected.var(axis=0), atol=1e-5)
        self.assertEqual(set(stats['lumaQuantiles']),
                         {'p01', 'p05', 'p25', 'p50', 'p75', 'p95', 'p99'})
        self.assertFalse(content['coverageUsedForVerdict'])
        self.assertIn('coverage', content['decisionBasis'])
        self.assertIn('pixel content', content['decisionBasis'])

    def test_empty_transparent_image_fails(self):
        arr = np.zeros((8, 8, 4), np.uint8)
        path = self.png('empty.png', arr)
        report = tcr.analyze_image_file(path)
        self.assertEqual(report['verdict'], 'fail')
        self.assertEqual(report['classification'], 'empty')
        proc = subprocess.run([sys.executable, '-B', str(TOOL), 'image', str(path)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn('"verdict": "fail"', proc.stdout)

    def test_near_black_image_fails(self):
        arr = np.zeros((16, 16, 4), np.uint8)
        arr[..., :3] = 2
        arr[..., 3] = 255
        path = self.png('black.png', arr)
        report = tcr.analyze_image_file(path)
        self.assertEqual(report['verdict'], 'fail')
        self.assertEqual(report['classification'], 'near_black')
        self.assertTrue(any(r.startswith('near_black') for r in report['reasons']))

    def test_flat_single_colour_fails(self):
        arr = np.full((8, 8, 4), 128, np.uint8)
        path = self.png('flat.png', arr)
        report = tcr.analyze_image_file(path)
        self.assertEqual(report['verdict'], 'fail')
        self.assertEqual(report['classification'], 'flat')

    def test_real_near_black_bake_png_must_fail(self):
        if not REAL_BLACK.is_file():
            self.skipTest(f'real near-black bake not present: {REAL_BLACK}')
        report = tcr.analyze_image_file(REAL_BLACK)
        self.assertEqual(report['verdict'], 'fail')
        self.assertEqual(report['classification'], 'near_black')
        self.assertEqual(report['content']['statsAll']['uniqueColors'], 4)
        self.assertLess(report['content']['statsAll']['lumaMean'], 0.01)

    def test_memory_npy_float_pass_and_scaled(self):
        arr = gradient_rgba(24, 24)
        npy = self.tmp / 'bake.npy'
        np.save(npy, (arr[..., :3].astype(np.float32) / 255.0))
        report = tcr.analyze_memory(npy)
        self.assertEqual(report['verdict'], 'pass')
        self.assertTrue(report['buffer']['scaledTo8Bit'])
        self.assertEqual(report['buffer']['inputDtype'], 'float32')

    def test_memory_descriptor_base64_near_black_fails(self):
        width, height = 8, 8
        pixels = np.zeros((height, width, 4), np.uint8)
        pixels[..., :3] = 1
        pixels[..., 3] = 255
        desc = {
            'width': width, 'height': height, 'channels': 4, 'dtype': 'uint8',
            'layout': 'HWC', 'encoding': 'base64',
            'dataBase64': base64.b64encode(pixels.tobytes()).decode('ascii'),
        }
        path = self.tmp / 'memory.json'
        path.write_text(json.dumps(desc), encoding='utf-8')
        report = tcr.analyze_memory(path)
        self.assertEqual(report['verdict'], 'fail')
        self.assertEqual(report['classification'], 'near_black')

    def test_material_node_references_resolve_files(self):
        good = self.png('tex.png', gradient_rgba())
        doc = {'schema': 'material_nodes.v1', 'materials': [{
            'name': 'M_Test', 'nodes': [
                {'name': 'Image Texture', 'type': 'TEX_IMAGE', 'image': {
                    'name': 'tex', 'filepath': good.name, 'source': 'FILE'}},
                {'name': 'Principled BSDF', 'type': 'BSDF_PRINCIPLED'},
            ]}]}
        path = self.tmp / 'material_nodes.json'
        path.write_text(json.dumps(doc), encoding='utf-8')
        report = tcr.analyze_material_nodes(path)
        self.assertEqual(report['verdict'], 'pass')
        self.assertEqual(report['summary']['imageTextureNodes'], 1)
        self.assertEqual(report['references'][0]['image']['sha256'],
                         tcr.digest(good.read_bytes()))
        self.assertEqual(report['references'][0]['verdict'], 'pass')

    def test_material_missing_image_fails_closed(self):
        doc = {'schema': 'material_nodes.v1', 'materials': [{
            'name': 'M_Missing', 'nodes': [
                {'name': 'Tex', 'type': 'TEX_IMAGE',
                 'image': {'name': 'gone', 'filepath': 'not-there.png'}}]}]}
        path = self.tmp / 'missing.json'
        path.write_text(json.dumps(doc), encoding='utf-8')
        report = tcr.analyze_material_nodes(path)
        self.assertEqual(report['verdict'], 'fail')
        self.assertEqual(report['references'][0]['classification'], 'error')
        self.assertIn('unresolved', report['references'][0]['error'])
        empty = {'schema': 'material_nodes.v1', 'materials': [{'name': 'M', 'nodes': []}]}
        path2 = self.tmp / 'no_nodes.json'
        path2.write_text(json.dumps(empty), encoding='utf-8')
        self.assertEqual(tcr.analyze_material_nodes(path2)['verdict'], 'fail')

    def test_glb_decode_and_material_mapping(self):
        arr = gradient_rgba()
        buf = BytesIO()
        Image.fromarray(arr).save(buf, format='PNG')
        glb = self.tmp / 'fixture.glb'
        glb.write_bytes(build_glb([buf.getvalue()]))
        report = tcr.analyze_glb(glb)
        self.assertEqual(report['verdict'], 'pass')
        self.assertEqual(report['summary']['imageCount'], 1)
        self.assertEqual(report['images'][0]['content']['statsAll']['uniqueColors'],
                         int(np.unique(arr[..., :3].reshape(-1, 3), axis=0).shape[0]))
        self.assertEqual(report['materialRefs'][0]['path'],
                         'pbrMetallicRoughness.baseColorTexture')
        self.assertEqual(report['materialRefs'][0]['imageIndex'], 0)

    def test_glb_near_black_and_corrupt(self):
        arr = np.zeros((8, 8, 4), np.uint8)
        arr[..., 3] = 255
        buf = BytesIO()
        Image.fromarray(arr).save(buf, format='PNG')
        path = self.tmp / 'dark.glb'
        path.write_bytes(build_glb([buf.getvalue()]))
        report = tcr.analyze_glb(path)
        self.assertEqual(report['verdict'], 'fail')
        self.assertEqual(report['classification'], 'near_black')
        bad = self.tmp / 'bad.glb'
        bad.write_bytes(b'not a glb file')
        with self.assertRaises(ValueError):
            tcr.analyze_glb(bad)

    def test_real_glb_if_present(self):
        if not REAL_GLB.is_file():
            if not LEGACY_GLB.is_file():
                self.skipTest('neither v8t1 glb present')
            self.skipTest('legacy v8t1_p0.glb absent; real v8t1_whalemaid.glb absent')
        report = tcr.analyze_glb(REAL_GLB)
        self.assertEqual(report['glb']['imageCount'], 1)
        self.assertEqual(report['summary']['imageCount'], 1)
        self.assertEqual(report['materialRefs'][0]['material'], 'V8F_Projected')
        self.assertIn(report['verdict'], ('pass', 'fail'))
        self.assertEqual(report['images'][0]['content']['statsAll']['pixelCount'], 1024 * 1024)
        self.assertGreater(report['images'][0]['content']['statsAll']['uniqueColors'], 1000)


if __name__ == '__main__':
    unittest.main(verbosity=2)

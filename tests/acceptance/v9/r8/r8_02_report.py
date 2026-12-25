"""Four-channel texture-content verification and projection/render diagnostics."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image
from scipy.ndimage import binary_erosion

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'tests' / 'acceptance' / 'v9' / '_internal_tools'))
import texture_content_report as texture


def write(path, report):
    path.write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')


def measure_channel(channel, source, out):
    try:
        return texture.run_channel(channel, source, out)
    except Exception as exc:
        report = {'channel': channel, 'input': str(source), 'verdict': 'fail', 'classification': 'error',
                  'reasons': [repr(exc)]}
        write(out, report)
        return report


def decode_semantics(path):
    data = path.read_bytes()
    doc, bin_chunk, _ = texture.parse_glb(data)
    images, textures = doc.get('images', []), doc.get('textures', [])
    materials = doc.get('materials', [])
    results = []
    for material in materials:
        pbr = material.get('pbrMetallicRoughness', {})
        for mode, ref, channels in [('BaseColor', pbr.get('baseColorTexture'), None),
                                    ('Normal', material.get('normalTexture'), None),
                                    ('AO', material.get('occlusionTexture'), [0]),
                                    ('Roughness', pbr.get('metallicRoughnessTexture'), [1]),
                                    ('Metallic', pbr.get('metallicRoughnessTexture'), [2])]:
            row = {'material': material.get('name'), 'mode': mode, 'verdict': 'fail'}
            try:
                if not ref:
                    raise ValueError('semantic texture reference missing')
                image_index = textures[ref['index']]['source']
                raw, source, mime = texture._glb_image_bytes(doc, bin_chunk, images[image_index], path.parent)
                rgba, info = texture._decode_pil_bytes(raw)
                if channels is not None:
                    rgba = rgba[:, :, channels]
                content = texture.analyze_rgba(rgba)
                row.update({'imageIndex': image_index, 'imageName': images[image_index].get('name'),
                            'rawSha256': sha256(raw).hexdigest(), 'source': source, 'image': info,
                            'channels': channels, 'verdict': content['verdict'], 'content': content})
            except Exception as exc:
                row['error'] = repr(exc)
            results.append(row)
    return {'schema': 'r8_02_glb_semantics.v1', 'rows': results}


def coverage_mask(uv, width, height):
    mask = np.zeros((height, width), dtype=bool)
    for triangle in uv:
        a, b, c = triangle.astype(np.float64)
        uv_min, uv_max = triangle.min(axis=0), triangle.max(axis=0)
        x0 = max(0, int(np.ceil(uv_min[0] * width - .5)))
        x1 = min(width - 1, int(np.floor(uv_max[0] * width - .5)))
        y0 = max(0, int(np.ceil(uv_min[1] * height - .5)))
        y1 = min(height - 1, int(np.floor(uv_max[1] * height - .5)))
        if x0 > x1 or y0 > y1:
            continue
        det = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(det) < 1e-16:
            continue
        ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1]
        px, py = (xs + .5) / width - a[0], (ys + .5) / height - a[1]
        s = (px * (c[1] - a[1]) - py * (c[0] - a[0])) / det
        t = ((b[0] - a[0]) * py - (b[1] - a[1]) * px) / det
        mask[y0:y1 + 1, x0:x1 + 1] |= (s >= 0) & (t >= 0) & (s + t <= 1)
    return mask[::-1]


def compare_projection(root):
    uv = np.load(root / 'low-after-uv' / 'mesh00_uv00.npy')
    image = np.asarray(Image.open(root / 'HitMask.png').convert('RGBA'))
    h, w = image.shape[:2]
    covered = coverage_mask(uv, w, h)
    interior = binary_erosion(covered, iterations=1)
    hit = image[:, :, :3].min(axis=2) >= 240
    diagnostics = {}
    for label, mask in [('allExpectedUvCenters', covered), ('onePixelErodedInterior', interior)]:
        count = int(mask.sum())
        misses = int((mask & ~hit).sum())
        diagnostics[label] = {'expectedPixels': count, 'whiteHitPixels': count - misses,
                              'nonWhitePixels': misses, 'nonWhiteFraction': misses / count if count else None}
    diagnostics['whitePixelsOutsideExpectedUvCenters'] = int((~covered & hit).sum())
    diagnostics['method'] = 'white emission selected-to-active (margin=0), expected UV triangle center raster, threshold min(RGB)>=240 in PNG; interior excludes boundary rasterization differences'
    valid = covered & hit
    diagnostics['coveredTextureContent'] = {}
    for mode in ('Normal', 'AO', 'BaseColor', 'ORM'):
        rgba = np.asarray(Image.open(root / f'{mode}.png').convert('RGBA'))
        values = rgba[valid]
        content = texture.analyze_rgba(values)
        diagnostics['coveredTextureContent'][mode] = {
            'classification': content['classification'], 'verdict': content['verdict'],
            'statsAll': content['statsAll'], 'alpha': content['alpha'], 'reasons': content['reasons']}
        if mode == 'Normal' and len(values):
            length = np.linalg.norm(values[:, :3].astype(np.float32) / 127.5 - 1, axis=1)
            diagnostics['normalVectorLength_p05_p50_p95'] = np.percentile(length, [5, 50, 95]).tolist()
    mask_img = np.zeros((h, w, 3), dtype=np.uint8)
    mask_img[covered & hit] = (40, 180, 70)
    mask_img[covered & ~hit] = (255, 45, 45)
    mask_img[~covered & hit] = (35, 80, 255)
    Image.fromarray(mask_img).save(root / 'projection-coverage.png')
    return diagnostics


def compare_renders(root):
    high = np.asarray(Image.open(root / 'high.png').convert('RGBA'))
    low = np.asarray(Image.open(root / 'low.png').convert('RGBA'))
    if high.shape != low.shape:
        raise ValueError('render dimensions differ')
    hmask = high[:, :, 3] >= 128
    lmask = low[:, :, 3] >= 128
    common = hmask & lmask
    union = hmask | lmask
    diff = np.abs(high[:, :, :3].astype(np.int16) - low[:, :, :3].astype(np.int16))
    rgb = diff[common]
    composite = Image.new('RGB', (high.shape[1] * 3, high.shape[0]), (42, 42, 42))
    for i, a in enumerate([high, low]):
        rgba = Image.fromarray(a)
        composite.paste(rgba, (high.shape[1] * i, 0), rgba.getchannel('A'))
    diff[~common] = 0
    diff[hmask ^ lmask] = (255, 30, 30)
    composite.paste(Image.fromarray(diff.astype(np.uint8)), (high.shape[1] * 2, 0))
    composite.save(root / 'render-comparison.png')
    return {'resolution': list(high.shape[:2][::-1]), 'highForegroundPixels': int(hmask.sum()),
            'lowForegroundPixels': int(lmask.sum()), 'commonPixels': int(common.sum()),
            'silhouetteIoU': float(common.sum() / union.sum()) if union.any() else None,
            'meanAbsoluteRgbError8bitOnCommon': rgb.mean(axis=0).tolist() if len(rgb) else None,
            'p50_p95AbsoluteRgbError8bitOnCommon': np.percentile(rgb, [50, 95]).tolist() if len(rgb) else None,
            'imageLayout': 'left original high; center baked low; right absolute RGB difference (red = silhouette mismatch)'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    root = args.root
    summary = {'toolSha256': texture.tool_sha256(), 'modes': {}, 'channels': {}}
    for mode in ('Normal', 'AO', 'BaseColor', 'ORM', 'HitMask'):
        summary['modes'][mode] = {}
        for channel, ext in [('image', 'png'), ('memory', 'npy')]:
            report = measure_channel(channel, root / f'{mode}.{ext}', root / f'{mode}-{channel}.json')
            summary['modes'][mode][channel] = texture.summarize(report)
    for channel, source in [('material', 'material-nodes.json'), ('glb', 'baked-low.glb')]:
        report = measure_channel(channel, root / source, root / f'{channel}-content.json')
        summary['channels'][channel] = texture.summarize(report)
    try:
        semantics = decode_semantics(root / 'baked-low.glb')
        write(root / 'glb-semantics.json', semantics)
        summary['glbSemantics'] = [{k: row.get(k) for k in ('mode', 'imageName', 'channels', 'verdict')}
                                   for row in semantics['rows']]
    except Exception as exc:
        summary['glbSemanticsError'] = repr(exc)
    for label, function in [('projectionCoverage', compare_projection), ('sameCameraComparison', compare_renders)]:
        try:
            summary[label] = function(root)
        except Exception as exc:
            summary[label] = {'error': repr(exc)}
    write(root / 'summary.json', summary)
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()

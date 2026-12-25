"""UV-local D04 correction driven by verified original Color samples.

The other four defects have shader/partition causes and must not be painted.
This script only edits confirmed skin pixels of the actual packed real-head
Color. The source, UV pass, donor regions, mask, and before/after statistics
are recorded. Preserve high-frequency texture by lifting luma (not replacing
skin with a constant). The final render retains lighting and cast shadows.
"""
import hashlib
import json
import os
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw


WORK = Path(os.environ.get('DSH_R8_WORK', r'E:\DSH-R8-20261222\tex')).expanduser().resolve()
PROBE = WORK / 'real-probe'


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def load(path):
    return np.asarray(Image.open(path).convert('RGB'), dtype=np.uint8)


def luma(pixels):
    return pixels @ np.array([.2126, .7152, .0722], np.float32)


def polygon_weight(points, shape, sigma=12):
    image = Image.new('L', (shape[1], shape[0]))
    ImageDraw.Draw(image).polygon(points, fill=255)
    mask = np.asarray(image, dtype=np.float32) / 255
    return cv2.GaussianBlur(mask, (0, 0), sigma)


def stats(px):
    lum = luma(px.astype(np.float32))
    return {'count': len(px), 'rgbMedian': np.median(px, axis=0).tolist(),
            'lumaP05P50P95': np.percentile(lum, [5, 50, 95]).tolist(),
            'lumaStdDev': float(lum.std())}


def main():
    source = next(PROBE.glob('Color_20*.packed'))
    probe = json.loads((PROBE/'probe.json').read_text(encoding='utf-8'))
    uv_id = next(v['uvCode'] for k, v in probe['materialIds'].items() if '20b5c646' in k)
    atlas = load(source)
    h, w = atlas.shape[:2]
    uv = np.load(PROBE/'neck_closeup_uv.npy', allow_pickle=False)
    unlit = load(PROBE/'neck_closeup_unlit.png')
    u = np.clip(np.floor(uv[..., 0] * w).astype(np.int32), 0, w-1)
    v = np.clip(np.floor((1-uv[..., 1]) * h).astype(np.int32), 0, h-1)
    sampled = atlas[v, u].astype(np.int16)
    visible = np.abs(uv[..., 2]-uv_id) < .004
    same_color = np.max(np.abs(sampled - unlit.astype(np.int16)), axis=2) <= 12
    # Restrict to peach/brown skin-color band; exclude hair, lip pigment,
    # glasses and unnaturally coloured texels at mixed/seam samples.
    r, g, b = np.moveaxis(sampled, -1, 0)
    skin = ((r >= 154) & (r <= 247) & (r-g >= 25) & (r-g <= 72)
            & (g-b >= 7) & (g-b <= 30))
    valid = visible & same_color & skin
    lum = luma(unlit.astype(np.float32))
    donors = {
        'cheekRight': [700, 120, 785, 185],
        'chinBright': [445, 370, 580, 425],
        'neckLower': [435, 710, 585, 790],
    }
    donor_lum = {}
    for name, (x0, y0, x1, y1) in donors.items():
        area = lum[y0:y1, x0:x1][valid[y0:y1, x0:x1]]
        assert len(area) > 100
        donor_lum[name] = float(np.median(area))
    regions = {
        'leftCheek': ([(205, 90), (370, 90), (393, 156), (337, 223), (245, 215), (207, 176)],
                      donor_lum['cheekRight'] - 1., .60, 13.),
        'chin': ([(325, 352), (413, 338), (575, 338), (690, 353), (674, 433),
                  (580, 505), (485, 515), (391, 477), (333, 427)],
                 donor_lum['chinBright'] + 2., .55, 10.),
        'upperNeck': ([(300, 515), (345, 480), (405, 501), (485, 528), (578, 523),
                       (675, 468), (755, 496), (753, 620), (801, 715), (748, 760),
                       (306, 760), (267, 710), (304, 620)],
                      donor_lum['neckLower'] + 1., .70, 18.),
    }
    delta = np.zeros(lum.shape, np.float32)
    region_rec = {}
    for name, (points, target, strength, max_delta) in regions.items():
        weight = polygon_weight(points, lum.shape)
        correction = np.clip((target-lum)*strength, 0, max_delta)*weight*valid
        delta = np.maximum(delta, correction)
        roi = (weight > .8) & valid
        region_rec[name] = {'polygonXY': points, 'targetLuma': target, 'strength': strength,
                            'maxCorrection': max_delta, 'validPixels': int(roi.sum()),
                            'before': stats(unlit[roi]),
                            'proposedDeltaP50P95': np.percentile(correction[roi], [50, 95]).tolist()}
    # An averaged UV at an antialiased seam can point into an unrelated island.
    # Reject large local UV jumps before scattering. Include zero-correction
    # skin samples to preserve the smooth transition surrounding the defect.
    dx = np.max(np.abs(np.diff(uv[..., :2], axis=1)), axis=2) * w
    dy = np.max(np.abs(np.diff(uv[..., :2], axis=0)), axis=2) * h
    stable = np.ones(visible.shape, bool)
    stable[:, 1:] &= dx < 28
    stable[:, :-1] &= dx < 28
    stable[1:, :] &= dy < 28
    stable[:-1, :] &= dy < 28
    known = valid & stable
    seeds = (delta > .5) & known
    values = np.zeros((h, w), np.float32)
    counts = np.zeros((h, w), np.float32)
    np.add.at(values, (v[known], u[known]), delta[known])
    np.add.at(counts, (v[known], u[known]), 1.)
    # Normalized low-frequency estimate. Suppress sparsely supported isolated
    # texels instead of leaving dotted corrections where projection is weak.
    field = np.zeros_like(values)
    for start in range(0, h, 512):
        end = min(h, start+512)
        lo, hi = max(0, start-64), min(h, end+64)
        num = cv2.GaussianBlur(values[lo:hi], (0, 0), 12)
        den = cv2.GaussianBlur(counts[lo:hi], (0, 0), 12)
        frac = np.divide(num, den, out=np.zeros_like(num), where=den>1e-6)
        confidence = np.clip((den-.0015)/.014, 0., 1.)
        field[start:end] = (frac*confidence)[start-lo:end-lo]
    del values, counts
    # Color gate at atlas level. In particular preserve attached hair islands
    # in the extremely fragmented UV packing adjacent to the correction.
    corrected = atlas.copy()
    changed = np.zeros((h, w), np.uint8)
    for start in range(0, h, 256):
        end = min(h, start+256)
        stripe = atlas[start:end].astype(np.int16)
        rr, gg, bb = np.moveaxis(stripe, -1, 0)
        allowed = ((rr >= 154) & (rr <= 247) & (rr-gg >= 25) & (rr-gg <= 72)
                   & (gg-bb >= 7) & (gg-bb <= 30))
        dd = np.rint(field[start:end]).astype(np.int16) * allowed
        corrected[start:end] = np.clip(stripe + dd[..., None], 0, 255).astype(np.uint8)
        changed[start:end] = (dd > 0).astype(np.uint8)*255
    patch = WORK/'real-head-D04-Color-v2.png'
    Image.fromarray(corrected).save(patch)
    Image.fromarray(changed).resize((2048, 2048), Image.Resampling.NEAREST).save(WORK/'D04-atlas-mask-v2.png')
    lifted = corrected[v, u]
    simulated = np.clip(unlit.astype(np.int16)+lifted.astype(np.int16)-sampled, 0, 255).astype(np.uint8)
    Image.fromarray(simulated).save(WORK/'D04-v2-sampling-preview.png')
    for name, (points, _, _, _) in regions.items():
        roi = (polygon_weight(points, lum.shape) > .8) & valid
        region_rec[name]['reprojectedAfter'] = stats(lifted[roi])
    outside = valid & ~seeds
    altered_sample = (np.max(np.abs(lifted.astype(np.int16)-sampled), axis=2) > 1)
    result = {'source': str(source), 'sha256Before': sha(source), 'patch': str(patch),
              'sha256After': sha(patch), 'sourceSize': [w, h],
              'projection': 'original material UV data pass, nearest atlas sample, max channel error <=12 against original unlit render',
              'uvCode': uv_id, 'validSkinPixels': int(valid.sum()), 'stableUvSkinPixels': int(known.sum()),
              'refinement': 'reject UV seam jumps >28 texels, normalized 12px gaussian scatter with density confidence, include zero seeds',
              'projectedSeeds': int(seeds.sum()), 'changedAtlasPixels': int((changed > 0).sum()),
              'changedAtlasFraction': float((changed > 0).mean()),
              'outsideValidSkinSampleAlteredFraction': float(altered_sample[outside].mean()),
              'donorBoxesXYXY': donors, 'donorLuma': donor_lum, 'regions': region_rec,
              'images': {'uv': sha(PROBE/'neck_closeup_uv.npy'), 'unlit': sha(PROBE/'neck_closeup_unlit.png')}}
    (WORK/'D04-reprojection-v2.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()

"""Offline R8-03 baseline evidence from locked R7 and actual R5 defect images."""
import hashlib
import json
import os
from pathlib import Path

from PIL import Image
import numpy as np
from scipy import ndimage


ROOT = Path(__file__).resolve().parents[4]
# Internal evidence workspace. Point DSH_R8_WORK at a fresh directory to replay
# without touching the author's saved outputs; the old path stays the default.
WORK = Path(os.environ.get('DSH_R8_WORK', r'E:\DSH-R8-20261222\tex')).expanduser().resolve()
R7 = ROOT / 'tests/acceptance/evidence/v9/r7/r7-04/assembled'
R5 = ROOT / 'tests/acceptance/runs'


def load(path):
    return np.asarray(Image.open(path).convert('RGB'), dtype=np.uint8)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def rgb_summary(array):
    data = array.reshape(-1, 3).astype(np.float32)
    luma = data @ np.array([.2126, .7152, .0722], np.float32)
    return {'pixels': len(data), 'rgbMedian': np.median(data, axis=0).tolist(),
            'lumaP05P50P95': np.percentile(luma, [5, 50, 95]).tolist(),
            'rgbStdDev': data.std(0).tolist()}


def image_record(path, boxes):
    arr = load(path)
    return {'path': str(path), 'sha256': sha(path), 'size': [arr.shape[1], arr.shape[0]],
            'regions': {k: {'boxXYXY': v, **rgb_summary(arr[v[1]:v[3], v[0]:v[2]])}
                        for k, v in boxes.items()}}


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    atlas_dir = R5 / 'v9-r5-uv-repair-kit'
    atlas_records = []
    for path in sorted(atlas_dir.glob('*_Color_*')):
        im = Image.open(path)
        atlas_records.append({'path': str(path), 'sha256': sha(path), 'size': list(im.size),
                              'mode': im.mode})
    real_face = R7 / 'realistic/realistic_face_closeup_tex.png'
    real_clay = R7 / 'realistic/realistic_face_closeup_clay.png'
    r5_real = R5 / 'v9-r5-realistic-materials-v4/head_target_face.png'
    r5_real_front = R5 / 'v9-r5-realistic-materials-v4/head_neutral_front.png'
    r5_anime = R5 / 'v9-r5-anime-npr-v8'
    anime_face = R7 / 'anime-final/anime_face_closeup_tex.png'
    anime_clay = R7 / 'anime-final/anime_face_closeup_clay.png'
    real_boxes = {'D02_hair_root': [530, 74, 690, 177],
                  'D04_l_cheek': [396, 504, 462, 571],
                  'D04_r_cheek': [593, 504, 649, 571],
                  'D04_chin': [473, 624, 574, 685],
                  'D04_upper_neck': [458, 716, 579, 770],
                  'control_skin': [467, 478, 500, 528]}
    anime_boxes = {'central_bangs': [468, 309, 562, 388],
                   'face_skin': [460, 483, 540, 542],
                   'eye_l': [350, 382, 460, 452], 'eye_r': [567, 382, 680, 452]}
    old_anime_boxes = {'D03_D05_central_bangs': [465, 319, 563, 417],
                       'control_hair': [462, 202, 557, 272],
                       'face_skin': [460, 530, 530, 590]}
    outline = load(r5_anime / 'npr_outline_face.png').astype(np.int16)
    no_outline = load(r5_anime / 'npr_nooutline_face.png').astype(np.int16)
    zone = load(r5_anime / 'zmap_face.png')
    y, x = np.ogrid[:1080, :1080]
    roi = (x >= 320) & (x < 735) & (y >= 300) & (y < 695)
    difference = (no_outline.astype(float) - outline).mean(axis=2)
    added_dark = roi & (difference > 45) & (outline.max(2) < 110)
    components, count = ndimage.label(added_dark, structure=np.ones((3, 3), int))
    sizes = np.bincount(components.ravel())[1:]
    box = old_anime_boxes['D03_D05_central_bangs']
    central = zone[box[1]:box[3], box[0]:box[2]]
    white = (central.min(2) > 225) & (central.max(2)-central.min(2) < 28)
    report = {'schema': 'r8-03/offline-baseline/v1', 'sourceAtlases': atlas_records,
              'referenceR7': [image_record(real_face, real_boxes), image_record(real_clay, real_boxes),
                              image_record(anime_face, anime_boxes), image_record(anime_clay, anime_boxes)],
              'referenceR5': [image_record(r5_real, {'D02_left_of_block_edge': [760, 275, 797, 343],
                                                     'D02_right_of_block_edge': [800, 275, 840, 343]}),
                              image_record(r5_real_front, {'D02_left_of_block_edge': [619, 111, 652, 147],
                                                           'D02_right_of_block_edge': [656, 111, 687, 147]}),
                              *[image_record(r5_anime / f, old_anime_boxes)
                                for f in ['npr_outline_face.png', 'npr_nooutline_face.png', 'zmap_face.png']]],
              'R5AnimeOutline': {'roiXYXY': [320, 300, 735, 695],
                                 'addedDarkPixels': int(added_dark.sum()),
                                 'connectedComponents8': int(count),
                                 'componentsUnder10px': int((sizes < 10).sum()),
                                 'largestComponents': sorted(sizes.tolist(), reverse=True)[:10]},
              'R5AnimeMaterialMap': {'centralBangRegion': box,
                                    'nearWhiteMapFraction': float(white.mean()),
                                    'ruleSource': 'anime_v8_build.py L71-80 face ellipse override',
                                    'shaderSource': 'anime_v8_build.py L99-123 constant per-zone tint'} }
    dest = WORK / 'offline-baseline.json'
    dest.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({'report': str(dest), 'outline': report['R5AnimeOutline'],
                      'materialMap': report['R5AnimeMaterialMap']}, indent=2))


if __name__ == '__main__':
    main()

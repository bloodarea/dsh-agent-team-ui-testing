"""Read-only formal capture check + same-camera review pack, outside Blender.

Use r7_04_capture.py with --match-manifest pointing at the original line's
assembled/<label>/manifest.json. Then, using the SAME --out/--blend/--label:

  python -B r7_04_regression.py --out <assembled> --label anime --blend <final.blend> \
      --sha256 <signed-off-final-sha256> [--report-dir <new-directory>] \
      [--neck-back-out <separate-supplemental-capture-root>]

Exit 0 means evidence integrity and comparability ONLY. The old 183 checks
remain in r7_04_verify.py. No visual verdict or closure is copied forward.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import r7_04_verify as verify


EVIDENCE = Path(__file__).resolve().parents[2] / 'evidence/v9/r7/r7-04'
VIEWS = verify.REQUIRED_VIEWS + [verify.NECK_VIEW]
NECK_BACK_VIEW = 'neck_back_closeup'
CPU_PURPOSE = 'r7_04_cpu_control'
REFERENCE_SHA = {
    'anime': '512759690a157a829e452a8eaadb3d20e4727f6d0ec48d71c497a99aeb464c52',
    'realistic': '934bc6a9a53293a6ddc8c78191720b8b34b0f773ad2d308c4e94c15345a90ea6',
    'v2': '1597a4666b5ab22192aa80dd109486ef0c6959c35c146565403be2d3133f333c',
}
COLLAR = (180, 650, 860, 800)
BAND = (240, 690, 790, 790)
BROOCH = (400, 880, 620, 1024)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def reference(label):
    path = EVIDENCE / 'assembled' / ('anime' if label == 'v2' else label)
    if label == 'v2':
        path /= '_superseded_before_O05fix/manifest.v2_28f31ef0.json'
    else:
        path /= 'manifest.json'
    require(verify.sha256_file(path) == REFERENCE_SHA[label], f'changed reference: {path}')
    return path, json.loads(path.read_text(encoding='utf-8'))


def same_setup(man, ref, *, formal=True):
    keys = ['label', 'blenderVersion', 'render', 'clay']
    if formal:
        keys.extend(['cameras', 'viewsRequested'])
    for key in keys:
        require(man[key] == ref[key], f'not comparable: {key}')
    for key in ('face_band_fraction_from_bottom', 'neck_band_fraction_from_bottom'):
        require(man['bbox'][key] == ref['bbox'][key], f'not comparable: {key}')
    # SUN position scales with the new bbox. Only direction affects the light.
    def sun(m):
        return [{k: lamp[k] for k in ('role', 'type', 'direction_unit', 'irradiance_w_m2',
                                      'angle_rad', 'color_rgb')} for lamp in m['lights']['lamps']]
    require(sun(man) == sun(ref) and man['lights']['lightGain'] == ref['lights']['lightGain'],
            'not comparable: lighting')


def check_files(path, man, ref, archived=False):
    same_setup(man, ref)
    rows = {(r['view'], r['pass']): r for r in man['files']}
    expected = {(v, p) for v in VIEWS for p in verify.PASSES}
    require(len(man['files']) == man['fileCount'] == 14 and set(rows) == expected,
            'expected exactly seven views x two passes')
    images = {}
    for old in ref['files']:
        view, tag = old['view'], old['pass']
        if archived and view != verify.NECK_VIEW:
            continue  # v2 only supplies the two historical neck controls
        row = rows[view, tag]
        image = path.parent / old['file']
        require(row['camera'] == old['camera'] and row['file'] == image.name,
                f'per-image framing or filename changed: {image}')
        if not archived:  # v2 paths predate the move; never follow them to v3
            require(Path(row['path']).resolve() == image and not image.is_symlink(),
                    f'image outside capture: {image}')
        require(verify.sha256_file(image) == row['sha256'] and
                verify.pixel_sha256(image) == row['pixelSha256'], f'image digest: {image}')
        require(verify.png_size(image) == (verify.EXPECTED_RES, verify.EXPECTED_RES) and
                row['pixel_size'] == [verify.EXPECTED_RES, verify.EXPECTED_RES],
                f'image size: {image}')
        images[view, tag] = image
    for view, tag in images:
        require(rows[view, 'tex']['pixelSha256'] != rows[view, 'clay']['pixelSha256'],
                f'no clay contrast: {view}')
    return images


def check_neck_back(root, label, blend, blend_sha, ref, purpose='r7_04_supplemental_review'):
    path = root.resolve(strict=True) / label / 'manifest.json'
    man = json.loads(path.read_text(encoding='utf-8'))
    require(man['purpose'] == purpose and man['taskId'] == 'R7-04'
            and Path(man['blend']).resolve() == blend and man['blendSha256'] == blend_sha
            and man['blendBytes'] == blend.stat().st_size, 'supplemental source or purpose mismatch')
    require(man['cameraReference']['sha256'] == REFERENCE_SHA[label]
            and man['cameraReference']['mode'] == 'mirrored_world_neck_framing',
            'supplemental camera reference mismatch')
    same_setup(man, ref, formal=False)
    front = next(c for c in ref['cameras'] if c['view'] == verify.NECK_VIEW)
    expected = dict(front, view=NECK_BACK_VIEW, azimuth_deg=270.0,
                    location=[round(2*t-p, 6) for t, p in zip(front['target'], front['location'])])
    require(man['cameras'] == [expected] and man['viewsRequested'] == [NECK_BACK_VIEW],
            'supplemental camera differs from reflected formal neck camera')
    require(len(man['files']) == man['fileCount'] == 2 and
            {(r['view'], r['pass']) for r in man['files']} ==
            {(NECK_BACK_VIEW, tag) for tag in verify.PASSES}, 'supplemental view/pass coverage')
    for row in man['files']:
        image = path.parent / f"{label}_{NECK_BACK_VIEW}_{row['pass']}.png"
        require(row['file'] == image.name and Path(row['path']).resolve() == image
                and not image.is_symlink(), f'supplemental path: {image}')
        require(verify.sha256_file(image) == row['sha256'] and
                verify.pixel_sha256(image) == row['pixelSha256'] and
                verify.png_size(image) == (verify.EXPECTED_RES, verify.EXPECTED_RES) and
                row['pixel_size'] == [verify.EXPECTED_RES, verify.EXPECTED_RES],
                f'supplemental image integrity: {image}')
        expected_keys = next(r['camera'].keys() for r in ref['files']
                             if r['view'] == verify.NECK_VIEW)
        require(row['camera'] == {k: expected[k] for k in expected_keys},
                f'supplemental per-image camera: {image}')
    require(len({row['pixelSha256'] for row in man['files']}) == 2,
            'no supplemental clay contrast')
    return {'manifest': str(path), 'manifestSha256': verify.sha256_file(path),
            'images': man['files'], 'visualVerdict': 'REVIEW_REQUIRED'}


def run_cpu_pair(opt, path, man, blend, refpath, ref, dest):
    """Independent CPU fallback; the historical EEVEE thresholds do not apply."""
    label = opt.label
    baseline_path = opt.cpu_baseline_out.resolve(strict=True) / label / 'manifest.json'
    baseline = json.loads(baseline_path.read_text(encoding='utf-8'))
    baseline_blend = Path(baseline['blend']).resolve(strict=True)
    require(baseline_path != path and baseline_blend != blend and
            not dest.is_relative_to(baseline_path.parent), 'CPU baseline and candidate must be distinct captures')
    require(verify.sha256_file(baseline_blend) == ref['blendSha256'], 'CPU baseline input changed')
    require(Path(baseline['blend']).resolve() == baseline_blend and
            baseline['blendSha256'] == ref['blendSha256'] and
            baseline['blendBytes'] == baseline_blend.stat().st_size, 'CPU baseline source mismatch')
    for data in (baseline, man):
        rnd = data['render']
        require(data['purpose'] == CPU_PURPOSE and data['taskId'] == 'R7-04' and
                data['cameraReference']['sha256'] == REFERENCE_SHA[label] and
                data['cameraReference']['mode'] == 'fixed_world_framing', 'CPU control purpose/reference')
        require(rnd['engine'] == 'CYCLES' and rnd['engine_requested'] == 'CYCLES_CPU' and
                rnd['device'] == 'CPU' and rnd['adaptive_sampling'] is False and
                rnd['denoising'] is False and
                rnd['samples_applied'] == {'cycles.samples': ref['render']['samples_requested']},
                'CPU render settings mismatch')
        require(all(rnd[k] == v for k, v in ref['render'].items()
                    if k not in ('engine', 'engine_requested', 'samples_applied')),
                'CPU control common render settings mismatch')
        same_setup(data, dict(ref, render=rnd))
    old = check_files(baseline_path, baseline, baseline)
    current = check_files(path, man, baseline)
    report = {'schema': 'r7-04-cpu-pair/v1', 'taskId': 'R7-04', 'label': label,
              'purpose': CPU_PURPOSE, 'reference': str(refpath),
              'referenceSha256': REFERENCE_SHA[label], 'render': man['render'],
              'sameCameras': True, 'sameCPUSettings': True, 'imagesPerAsset': len(current),
              'visualVerdict': 'REVIEW_REQUIRED',
              'limits': 'Both assets rendered in CPU Cycles. Historical EEVEE thresholds and metrics do not apply.',
              'baseline': {'blend': str(baseline_blend), 'blendSha256': ref['blendSha256'],
                           'manifest': str(baseline_path), 'manifestSha256': verify.sha256_file(baseline_path)},
              'candidate': {'blend': str(blend), 'blendSha256': man['blendSha256'],
                            'manifest': str(path), 'manifestSha256': verify.sha256_file(path)},
              'unchangedPixelHashes': [p.name for key, p in current.items()
                                       if verify.pixel_sha256(p) == verify.pixel_sha256(old[key])]}
    if opt.neck_back_out or opt.cpu_baseline_neck_back_out:
        require(opt.neck_back_out and opt.cpu_baseline_neck_back_out,
                'supply both CPU neck-back controls')
        report['supplementalNeckBack'] = {
            'baseline': check_neck_back(opt.cpu_baseline_neck_back_out, label, baseline_blend,
                                        ref['blendSha256'], baseline, CPU_PURPOSE),
            'candidate': check_neck_back(opt.neck_back_out, label, blend, man['blendSha256'],
                                         baseline, CPU_PURPOSE),
        }
    dest.mkdir(parents=True, exist_ok=False)
    result = dest / 'cpu-pair.json'
    result.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('R7-04 independent CPU pair; visual REVIEW_REQUIRED:', result)


def crop(path, box):
    with Image.open(path) as image:
        return image.crop(box).convert('RGB')


def delta(a, b):
    diff = np.abs(np.asarray(a, dtype=np.int16) - np.asarray(b, dtype=np.int16))
    return {'meanAbsDiff': round(float(diff.mean()), 6), 'maxAbsDiff': int(diff.max()),
            'pixelsGt8': int((diff.max(axis=2) > 8).sum())}


def neck_metrics(images):
    tex = images[verify.NECK_VIEW, 'tex']
    clay = images[verify.NECK_VIEW, 'clay']
    band = np.asarray(crop(tex, BAND))
    gray = np.asarray(crop(clay, BROOCH)).mean(axis=2)
    dy, dx = np.gradient(gray)
    return {'darkBandPixelFraction': round(float((band.min(axis=2) < 90).mean()), 6),
            'supplementaryClayGradientGt20': int((np.hypot(dx, dy) > 20).sum())}


def compare_neck(dest, sets):
    results = {'measurementBox': BAND, 'darkRule': 'min(sRGB8)<90, half-open bounds',
               'byCapture': {name: neck_metrics(images) for name, images in sets.items()},
               'edgeNote': 'Supplementary only: hypot(numpy.gradient(mean RGB8)) > 20. '
                           'Old 102/177 has no specified operator; not interchangeable.',
               'crops': []}
    for issue, box, scale in [('O-05', COLLAR, 2), ('O-06', BROOCH, 4)]:
        for tag in verify.PASSES:
            sources = {k: imgs[verify.NECK_VIEW, tag] for k, imgs in sets.items()}
            frames = {name: crop(p, box) for name, p in sources.items()}
            w, h = frames['candidate'].size
            w, h = w * scale, h * scale
            sheet = Image.new('RGB', (len(frames) * (w + 8), h + 30), (26, 26, 30))
            draw = ImageDraw.Draw(sheet)
            for i, (name, frame) in enumerate(frames.items()):
                x = i * (w + 8)
                sheet.paste(frame.resize((w, h), Image.Resampling.NEAREST), (x, 30))
                draw.text((x + 4, 8), f'{name}   {issue}   {tag}   {scale}x', fill='white')
            path = dest / f'{issue}_{tag}_{scale}x.png'
            sheet.save(path)
            results['crops'].append({
                'issue': issue, 'pass': tag, 'box': box, 'scale': scale,
                'file': path.name, 'sha256': verify.sha256_file(path),
                'sources': {k: str(p) for k, p in sources.items()},
                'differences': {f'{a}_vs_{b}': delta(frames[a], frames[b]) for a, b in
                                [('v3', 'v2'), ('candidate', 'v2'), ('candidate', 'v3')]},
            })
    return results


def run(opt):
    label = opt.label
    blend = opt.blend.resolve(strict=True)
    folder = (opt.out / label).resolve(strict=True)
    dest = (opt.report_dir or folder / 'regression').resolve()
    require(not dest.is_relative_to(EVIDENCE) and not dest.exists(),
            'choose a fresh report directory outside original evidence')
    path = folder / 'manifest.json'
    man = json.loads(path.read_text(encoding='utf-8'))
    require(man['label'] == label and man['purposeNote'] and Path(man['blend']).resolve() == blend,
            'wrong line, source path or purpose note')
    require(verify.sha256_file(blend) == opt.sha256.lower() == man['blendSha256'] and
            blend.stat().st_size == man['blendBytes'], 'source digest/size mismatch')
    refpath, ref = reference(label)
    require(ref['blendSha256'] == verify.ASSEMBLED[label]['blendSha256'], 'reference input')
    if opt.cpu_baseline_out:
        run_cpu_pair(opt, path, man, blend, refpath, ref, dest)
        return
    require(not opt.cpu_baseline_neck_back_out, 'CPU neck-back requires CPU baseline')
    if 'cameraReference' in man:
        require(man['cameraReference']['sha256'] == REFERENCE_SHA[label], 'wrong camera reference')
    old = check_files(refpath, ref, ref)
    current = check_files(path, man, ref)
    ck = verify.Checker()
    verify.verify_manifest(ck, path, 'r7_04_formal_review', VIEWS,
                           verify.EXPECTED_IMAGES_ASSEMBLED, opt.sha256.lower(), 'candidate')
    require(not ck.failures, '; '.join(ck.failures))
    table = EVIDENCE / 'defect-closure.json'
    previous = json.loads(table.read_text(encoding='utf-8'))
    require(previous['sources']['captures'][label]['blendSha256'] == ref['blendSha256'],
            'old defect table does not refer to reference input')
    report = {
        'schema': 'r7-04-regression/v1', 'taskId': 'R7-04', 'label': label,
        'blend': str(blend), 'blendSha256': man['blendSha256'],
        'manifest': str(path), 'manifestSha256': verify.sha256_file(path),
        'reference': str(refpath), 'referenceSha256': REFERENCE_SHA[label],
        'referenceBlendSha256': ref['blendSha256'], 'sameSource': ref['blendSha256'] == man['blendSha256'],
        'sameCameras': True, 'formalImages': len(current), 'visualVerdict': 'REVIEW_REQUIRED',
        'limits': 'Static pose. Front neck_closeup does not cover neck_back. No automatic closure.',
        'previousTable': str(table), 'previousTableSha256': verify.sha256_file(table),
        'checklist': [{'id': row['id'], 'title': row['title'], 'previousStatus': row['status']}
                      for row in previous['items'] + previous['observationsOutsideDefectList']],
        'unchangedPixelHashes': [p.name for key, p in current.items()
                                 if verify.pixel_sha256(p) == verify.pixel_sha256(old[key])],
    }
    if label == 'anime':
        v2path, v2 = reference('v2')
        require(v2['blendSha256'] == verify.ASSEMBLED[label]['supersededBlendSha256'], 'v2 input')
        archived = check_files(v2path, v2, ref, archived=True)
        report.update(v2Reference=str(v2path), v2ReferenceSha256=REFERENCE_SHA['v2'],
                      v2BlendSha256=v2['blendSha256'])
    if opt.neck_back_out:
        report['supplementalNeckBack'] = check_neck_back(opt.neck_back_out, label, blend,
                                                         man['blendSha256'], ref)
    dest.mkdir(parents=True, exist_ok=False)
    if label == 'anime':
        report['neck'] = compare_neck(dest, {'v2': archived, 'v3': old, 'candidate': current})
        report['pending'] = {'O-05': 'Inspect serrated red-brown strip on textured collar and clay control.',
                             'O-06': 'Inspect brooch/frill shards in clay and texture against v2 and v3.'}
    result = dest / 'regression.json'
    result.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('R7-04 comparable evidence only; visual REVIEW_REQUIRED:', result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path, help='same root passed to capture --out')
    parser.add_argument('--label', required=True, choices=verify.ASSEMBLED)
    parser.add_argument('--blend', required=True, type=Path)
    parser.add_argument('--sha256', required=True, help='signed-off candidate blend SHA256')
    parser.add_argument('--report-dir', type=Path, help='new folder, default <out>/<label>/regression')
    parser.add_argument('--neck-back-out', type=Path,
                        help='optional independent two-image neck-back capture root')
    parser.add_argument('--cpu-baseline-out', type=Path,
                        help='independent old-asset CPU capture root; enables CPU comparison only')
    parser.add_argument('--cpu-baseline-neck-back-out', type=Path,
                        help='old-asset CPU neck-back capture root, when both controls are rendered')
    try:
        run(parser.parse_args())
    except (ValueError, KeyError, OSError, TypeError) as exc:
        parser.exit(1, f'R7-04 evidence rejected: {exc}\n')

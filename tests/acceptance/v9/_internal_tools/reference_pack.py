"""Offline reference_pack.v1 builder. No Blender, GPU or network required."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import re
import sys

from PIL import Image, ImageChops, ImageDraw, ImageStat, __version__ as pillow_version


def digest(data):
    return sha256(data).hexdigest()


def encode(record):
    return (json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True,
                       allow_nan=False) + '\n').encode('utf-8')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_point(p, size, edge=False):
    require(len(p) == 2 and all(type(x) is int and 0 <= x < n + int(edge)
                                for x, n in zip(p, size)), f'point out of bounds: {p}')


def check_box(box, size):
    check_point(box[:2], size)
    check_point(box[2:], size, True)
    require(box[0] < box[2] and box[1] < box[3], f'empty rectangle: {box}')


def load_image(root, row):
    path = (root / row['path']).resolve()
    require(path.is_relative_to(root), 'file outside reference root')
    data = path.read_bytes()
    require(digest(data) == row['sha256'], f'hash mismatch: {row["path"]}')
    with Image.open(BytesIO(data), formats=['PNG', 'WEBP', 'JPEG']) as image:
        require(list(image.size) == row['size'], f'wrong size: {row["path"]}')
        require(not getattr(image, 'is_animated', False) and image.getexif().get(274, 1) == 1,
                'animated or rotated input unsupported')
        return image.convert('RGBA')


def verify_sources(root, files):
    """Bind both encoded files and decoded crop pixels to the same source."""
    require(files, 'no sources')
    result = {}
    for key, row in files.items():
        require(re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,79}', key), 'invalid source id')
        image = load_image(root, row)
        result[key] = {**row, 'status': 'verified'}
        if 'parent' in row:
            parent = files[row['parent']]
            require('parent' not in parent, 'crop must reference original')
            check_box(row['xyxy'], parent['size'])
            crop = load_image(root, parent).crop(row['xyxy'])
            require(crop.size == image.size and crop.tobytes() == image.tobytes(),
                    f'pixel mismatch: {key}')
            result[key]['cropPixelsRGBA'] = digest(crop.tobytes())
    return result


def _read_source(root, relpath):
    path = (root / relpath).resolve()
    require(path.is_relative_to(root), f'file outside reference root: {relpath}')
    require(path.is_file(), f'missing source file: {relpath}')
    data = path.read_bytes()
    with Image.open(BytesIO(data), formats=['PNG', 'WEBP', 'JPEG']) as image:
        require(not getattr(image, 'is_animated', False) and image.getexif().get(274, 1) == 1,
                'animated or rotated input unsupported')
        size = list(image.size)
        rgba = image.convert('RGBA')
    return {'sha256': digest(data), 'size': size, 'rgba': rgba}


def manifest_lock(root, manifest='manifest.json'):
    """Derive an independent lock for every declared source without editing manifest."""
    root = Path(root).resolve(strict=True)
    manifest_path = (root / manifest).resolve()
    require(manifest_path.is_relative_to(root), 'manifest outside reference root')
    raw = manifest_path.read_bytes()
    data = json.loads(raw)
    entries = []
    for name, row in data.get('legacy', {}).get('files', {}).items():
        entries.append({'id': 'legacy-' + Path(name).stem, 'category': 'legacy',
                        'path': name, 'declaredSha256': row.get('sha256'),
                        'declaredSize': row.get('size'),
                        'declaredFrom': f'legacy.files.{name}'})
    character = data.get('character', {})
    if character.get('file'):
        entries.append({'id': 'anime-original', 'category': 'character-original',
                        'path': character['file'],
                        'declaredSha256': character.get('sha256'),
                        'declaredSize': character.get('size'),
                        'declaredFrom': 'character.file'})
    for view, crop in character.get('crops', {}).items():
        # schemaVersion 2 used path strings; schemaVersion 3 records
        # {file, size, sha256}. Keep both readable so old locks remain auditable.
        if isinstance(crop, str):
            relpath, declared_sha, declared_size = crop, None, None
            declared_from = f'character.crops.{view} (path only)'
        else:
            require(isinstance(crop, dict) and isinstance(crop.get('file'), str),
                    f'invalid crop entry: character.crops.{view}')
            relpath = crop['file']
            declared_sha = crop.get('sha256')
            declared_size = crop.get('size')
            declared_from = f'character.crops.{view}'
        entries.append({'id': 'anime-' + view, 'category': 'anime-crop',
                        'path': relpath, 'declaredSha256': declared_sha,
                        'declaredSize': declared_size, 'declaredFrom': declared_from,
                        'cropView': view, 'parent': 'anime-original'})
    for key, row in data.get('scenes', {}).items():
        entries.append({'id': 'scene-' + key, 'category': 'scene',
                        'path': row['file'], 'declaredSha256': row.get('sha256'),
                        'declaredSize': row.get('size'), 'declaredFrom': f'scenes.{key}'})
    require(entries, 'manifest has no sources')
    paths = [e['path'] for e in entries]
    require(len(paths) == len(set(paths)), 'duplicate source path in manifest')
    cache = {}
    sources = []
    omissions = []
    for entry in entries:
        relpath = entry['path']
        if relpath not in cache:
            cache[relpath] = _read_source(root, relpath)
        actual = cache[relpath]
        declared_sha = entry['declaredSha256']
        declared_size = entry['declaredSize']
        if declared_sha is not None:
            require(actual['sha256'] == declared_sha, f'hash mismatch: {relpath}')
        else:
            omissions.append(entry['id'])
        if declared_size is not None:
            require(actual['size'] == list(declared_size), f'wrong size: {relpath}')
        row = {'id': entry['id'], 'category': entry['category'], 'path': relpath,
               'declared': {'sha256': declared_sha, 'size': declared_size,
                            'from': entry['declaredFrom']},
               'actual': {'sha256': actual['sha256'], 'size': actual['size']},
               'hashBinding': ('manifest-sha256' if declared_sha is not None
                               else 'derived-crop-pixel-equal-parent'),
               'verified': True}
        if entry['category'] == 'anime-crop':
            parent_rel = character['file']
            require(parent_rel in cache, 'crop parent not loaded')
            box = character.get('views', {}).get(entry['cropView'])
            require(isinstance(box, list), f'missing view box for crop: {entry["cropView"]}')
            parent_actual = cache[parent_rel]
            check_box(box, parent_actual['size'])
            require(actual['size'] == [box[2] - box[0], box[3] - box[1]],
                    f'crop size differs from view box: {entry["path"]}')
            crop = parent_actual['rgba'].crop(box)
            require(crop.size == actual['rgba'].size and
                    crop.tobytes() == actual['rgba'].tobytes(),
                    f'crop pixel mismatch: {entry["path"]}')
            row.update({'parent': entry['parent'], 'view': entry['cropView'],
                        'viewBox': box, 'pixelMatch': True,
                        'cropPixelsRGBA': digest(crop.tobytes())})
        sources.append(row)
    verified = sum(1 for row in sources if row['verified'])
    require(verified == len(sources), 'unverified source remains')
    crop_ids = [row['id'] for row in sources if row['category'] == 'anime-crop']
    return {
        'schema': 'reference_lock.v1',
        'manifest': {'path': manifest, 'sha256': digest(raw),
                     'schemaVersion': data.get('schemaVersion')},
        'counts': {'sources': len(sources), 'verified': verified,
                   'manifestSha256Declared': sum(1 for row in sources
                                                 if row['declared']['sha256'] is not None),
                   'manifestSha256Absent': len(omissions),
                   'animeCrops': len(crop_ids),
                   'cropPixelBindings': sum(1 for row in sources
                                            if row.get('pixelMatch'))},
        'manifestOmissions': [] if not omissions else [{
            'location': 'character.crops',
            'finding': ('manifest lists crop paths only; no sha256 or size fields are '
                        'recorded for the anime crop files'),
            'ids': omissions,
            'resolution': ('actual sha256/size derived in this independent lock; '
                           'crop pixels verified equal to character.views boxes; '
                           'manifest.json is not modified')}],
        'sources': sources,
    }


def exclusion_mask(size, regions, required):
    """Original coordinates, half-open rectangles and inclusive polygon vertices."""
    mask = Image.new('L', size, 255)
    draw = ImageDraw.Draw(mask)
    for region in regions:
        require(region['reason'].strip(), 'missing exclusion reason')
        if 'xyxy' in region:
            box = region['xyxy']
            check_box(box, size)
            mask.paste(0, tuple(box))
        else:
            points = region['polygon']
            require(len(points) >= 3, 'invalid polygon')
            for point in points:
                check_point(point, size)
            draw.polygon([tuple(p) for p in points], fill=0)
    require(mask.getbbox(), 'empty ROI')
    require(set(required) <= {r['reason'] for r in regions}, 'untreated contamination')
    return mask


def calibrate(key, cfg, mask):
    """Only a documented anchor in this very view can resolve metric scale."""
    def length(pair):
        a, b = pair
        for p in (a, b):
            check_point(p, mask.size)
            require(mask.getpixel(tuple(p)), 'measurement in excluded region')
        require(a != b, 'coincident endpoints')
        return math.dist(a, b)

    measurements = {name: length(pair) for name, pair in cfg['segments'].items()}
    require(measurements and cfg['viewpoint'].strip(), 'missing calibration inputs')
    output = {'viewId': key, 'viewpoint': cfg['viewpoint'], 'px_per_mm': 'unresolved',
              'scaleStatus': 'unresolved', 'calibrationMode': 'ratio-only',
              'measurementsPx': measurements, 'ratios': {}, 'unit': 'px'}
    for name, (num, den) in cfg.get('ratios', {}).items():
        require(num in measurements and den in measurements,
                f'missing ratio segment: {name}')
        output['ratios'][name] = measurements[num] / measurements[den]
    if 'anchor' in cfg:
        anchor = cfg['anchor']
        mm = anchor['lengthMm']
        require(anchor['viewId'] == key and anchor['source'].strip() and
                type(mm) in (float, int) and math.isfinite(mm) and mm > 0, 'invalid anchor')
        output['px_per_mm'] = length(anchor['points']) / mm
        output['scaleStatus'] = 'anchored'
        output['calibrationMode'] = 'anchor-evidence'
        output['scope'] = 'anchor plane only'
        output['anchorEvidence'] = {'viewId': anchor['viewId'],
                                    'source': anchor['source'], 'lengthMm': mm,
                                    'points': anchor['points']}
    return output


def publish(folder, name, data):
    target = folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('xb') as f:
        f.write(data)
    require(target.read_bytes() == data, f'write verification failed: {name}')
    return {'path': name, 'sha256': digest(data)}


def png(folder, name, image):
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return publish(folder, name, buffer.getvalue())


def prepare_view(root, out, key, row, cfg):
    image = load_image(root, row)
    mask = exclusion_mask(image.size, cfg.get('exclude', []), cfg.get('required', []))
    calibration = calibrate(key, cfg, mask)
    require(cfg['features'] and cfg['roiVersion'].strip(), 'unreviewed view')
    before_after = []
    for probe in cfg.get('probes', []):
        if 'xyxy' in probe:
            box = probe['xyxy']
            check_box(box, image.size)
            probe_mask = Image.new('L', image.size, 0)
            probe_mask.paste(255, tuple(box))
        else:
            points = probe['polygon']
            require(len(points) >= 3, 'invalid probe polygon')
            for point in points:
                check_point(point, image.size)
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            box = [min(xs), min(ys), max(xs) + 1, max(ys) + 1]
            probe_mask = Image.new('L', image.size, 0)
            ImageDraw.Draw(probe_mask).polygon([tuple(p) for p in points], fill=255)
        before_px = probe_mask.histogram()[255]
        require(before_px > 0, 'empty probe')
        overlap = ImageChops.multiply(mask, probe_mask)
        require(not overlap.getbbox(),
                f'contamination still included: {key} {probe.get("xyxy", probe.get("polygon"))}')
        stats = {'beforePx': before_px, 'afterPx': overlap.histogram()[255]}
        if 'background' in probe:
            rgb = image.crop(box).convert('RGB')
            diff = ImageChops.difference(rgb, Image.new('RGB', rgb.size, tuple(probe['background'])))
            r, g, b = diff.split()
            maxdiff = ImageChops.lighter(r, ImageChops.lighter(g, b))
            local_mask = probe_mask.crop(box)
            valid = Image.composite(maxdiff, Image.new('L', maxdiff.size, 0), local_mask)
            hist = valid.histogram()
            stats['beforeNonBackgroundFraction'] = (
                sum(hist[probe['threshold'] + 1:]) / local_mask.histogram()[255])
            stats['afterNonBackgroundPx'] = 0  # all pixels in this probe were excluded
        before_after.append({**probe, **stats})
    roi = Image.new('RGBA', image.size)
    roi.paste(image, mask=mask)
    valid = ImageChops.multiply(mask, image.getchannel('A'))
    require(valid.getbbox(), 'ROI contains no visible pixels')
    rgb = image.convert('RGB')
    overlay = Image.composite(rgb, Image.blend(rgb, Image.new('RGB', image.size, '#ff0060'), .58), mask)
    overlay.thumbnail((960, 720))
    return {**row, **cfg, 'calibration': calibration, 'probeResults': before_after,
            'visibleMeanRGB': ImageStat.Stat(rgb, valid).mean,
            'roiBBoxXYXY': mask.getbbox(), 'includedPx': mask.histogram()[255],
            'excludedPx': image.width * image.height - mask.histogram()[255],
            'roiClasses': sorted({r.get('roiClass') for r in cfg.get('exclude', [])
                                  if r.get('roiClass')}),
            'mask': png(out, f'mask/{key}.png', mask),
            'roi': png(out, f'roi/{key}.png', roi),
            'preview': png(out, f'preview/{key}.png', overlay)}


def build(root, spec, out):
    root = Path(root).resolve(strict=True)
    out = Path(out).resolve()
    require(not out.is_relative_to(root), 'keep output separate from originals')
    require(spec['schema'] == 'reference_input.v1', 'unknown input schema')
    lock = None
    if spec.get('manifest'):
        lock = manifest_lock(root, spec['manifest'])
        locked = {row['path']: row for row in lock['sources']}
        for key, row in spec['files'].items():
            bound = locked.get(row['path'])
            require(bound is not None and bound['actual']['sha256'] == row['sha256']
                    and bound['actual']['size'] == row['size'],
                    f'lock binding mismatch: {key}')
    hashes = verify_sources(root, spec['files'])
    require(spec['views'] and set(spec['views']) == set(spec['requiredViews']), 'missing view')
    require(set(spec['views']) <= set(hashes), 'view not bound to source')
    for issue in spec['conflicts']:
        require(len(set(issue['views'])) >= 2 and set(issue['views']) <= set(spec['views'])
                and issue['reason'].strip(), 'invalid conflict')
    required_classes = spec.get('requiredRoiClasses', [])
    if required_classes:
        excluded_classes = set()
        probe_classes = set()
        for cfg in spec['views'].values():
            excluded_classes.update(r.get('roiClass') for r in cfg.get('exclude', [])
                                    if r.get('roiClass'))
            probe_classes.update(p.get('roiClass') for p in cfg.get('probes', [])
                                 if p.get('roiClass'))
        require(set(required_classes) <= excluded_classes,
                f'missing required ROI classes: '
                f'{sorted(set(required_classes) - excluded_classes)}')
        require(set(required_classes) <= probe_classes,
                f'required ROI classes lack pixel probes: '
                f'{sorted(set(required_classes) - probe_classes)}')
    out.mkdir(parents=True, exist_ok=False)
    views = {key: prepare_view(root, out, key, hashes[key], cfg)
             for key, cfg in spec['views'].items()}
    require(set(views) == set(spec['requiredViews']), 'incomplete view build')
    roi_summary = {}
    for key, cfg in spec['views'].items():
        for region in cfg.get('exclude', []):
            cls = region.get('roiClass') or region['reason']
            bucket = roi_summary.setdefault(cls, {'views': [], 'regions': [], 'probes': []})
            if key not in bucket['views']:
                bucket['views'].append(key)
            bucket['regions'].append({
                'viewId': key, 'reason': region['reason'], 'roiClass': cls,
                **{k: region[k] for k in ('xyxy', 'polygon', 'method') if k in region},
                'mask': views[key]['mask']})
        for probe in views[key]['probeResults']:
            cls = probe.get('roiClass')
            if cls:
                roi_summary.setdefault(cls, {'views': [], 'regions': [], 'probes': []})
                roi_summary[cls]['probes'].append({
                    'viewId': key, 'reason': probe.get('reason'), 'roiClass': cls,
                    **{k: probe[k] for k in ('xyxy', 'polygon', 'background', 'threshold',
                                             'beforePx', 'afterPx',
                                             'beforeNonBackgroundFraction',
                                             'afterNonBackgroundPx') if k in probe}})
    evidence = {'input': spec, 'hashes': hashes, 'conflicts': spec['conflicts'],
                'calibration': {k: v['calibration'] for k, v in views.items()}}
    if lock is not None:
        evidence['reference_lock.v1'] = lock
    docs = {k: publish(out, f'{k}.json', encode(v)) for k, v in evidence.items()}
    pack = {'schema': 'reference_pack.v1', 'views': views, 'evidence': docs,
            'calibration': {k: v['calibration'] for k, v in views.items()},
            'roiSummary': roi_summary,
            'requiredRoiClasses': required_classes,
            'toolSha256': digest(Path(__file__).read_bytes()), 'pillow': pillow_version,
            'maskMeaning': '255 evaluation support; 0 excluded; not foreground segmentation',
            'coordinates': 'original pixels; x right, y down; xyxy exclusive max; polygon inclusive',
            'scoring': 'not authorized by preflight; require camera and ROI review'}
    if lock is not None:
        pack['lock'] = lock
    return publish(out, 'reference_pack.json', encode(pack))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('input', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    try:
        result = build(args.root, json.loads(args.input.read_bytes()), args.out)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        print(f'blocked: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    sys.exit(main())

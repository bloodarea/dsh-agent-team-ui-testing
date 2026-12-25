"""texture_content_report.v1 — offline, content-based texture checks.

Four explicit channels (contract v9 §4.4 / §5.3 item 4):
  image     source image decoded from disk
  memory    in-memory bake buffer (.npy or JSON descriptor with uint8/float data)
  material  material node references dumped as material_nodes.v1 JSON
            (or generated inside Blender with collect_material_nodes_from_bpy)
  glb       images decoded from a binary glTF (GLB) container and mapped back
            to the materials/textures that reference them

Every channel reports mean, variance, luma/channel quantiles, exact unique
colour count, empty/transparent classification and a near-black classification.
The verdict is based ONLY on these pixel-content statistics.  Coverage, UV
area, file size and assertion counts are reported (or may be recorded by the
caller) but are never used to pass a texture.  An empty, near-black or flat
image always fails.
"""

import argparse
import base64
from hashlib import sha256
from io import BytesIO
import json
import math
import struct
import sys
from pathlib import Path

import numpy as np

SCHEMA = 'texture_content_report.v1'
TOOL_VERSION = '1.0'

QUANTILES = (1, 5, 25, 50, 75, 95, 99)
CHANNEL_QUANTILES = (1, 50, 99)

DEFAULT_THRESHOLDS = {
    # 8-bit luma scale (Rec.709 weights, 0..255).  Near-black requires BOTH
    # a dark upper tail and a dark overall distribution, so a texture with a
    # dark background but real highlights (p99 high) is NOT near-black.
    'nearBlackLumaP99': 8.0,
    'nearBlackLumaMean': 4.0,
    'nearBlackLumaMax': 16.0,
    # Diagnostic only: dark-dominant textures get a warning, not a failure.
    'darkDominantLumaMedian': 8.0,
    'darkDominantLumaMean': 16.0,
}

DECISION_BASIS = (
    'pixel content statistics only: mean, variance, quantiles, unique colour '
    'count, empty/transparent and near-black classification; image coverage / '
    'UV area / byte size / assertion count are not inputs to the verdict'
)


def digest(data):
    return sha256(data).hexdigest()


def tool_sha256():
    return digest(Path(__file__).read_bytes())


def _r(value, digits=6):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f'non-finite statistic: {value!r}')
    return round(value, digits)


def _thresholds(overrides=None):
    thresholds = dict(DEFAULT_THRESHOLDS)
    if overrides:
        for key, value in overrides.items():
            if key not in thresholds:
                raise ValueError(f'unknown threshold: {key}')
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f'invalid threshold {key}: {value!r}')
            thresholds[key] = float(value)
    return thresholds


def _rgb_stats(rgb):
    """rgb: uint8 (N,3).  Population variance (ddof=0) in 0..255 units."""
    values = rgb.astype(np.float64)
    luma = values[:, 0] * 0.2126 + values[:, 1] * 0.7152 + values[:, 2] * 0.0722
    mean = values.mean(axis=0)
    variance = values.var(axis=0)
    packed = (rgb[:, 0].astype(np.uint32) << 16) | (
        rgb[:, 1].astype(np.uint32) << 8) | rgb[:, 2].astype(np.uint32)
    unique = int(np.unique(packed).size)
    lq = {f'p{q:02d}': _r(np.percentile(luma, q)) for q in QUANTILES}
    cq = {
        name: {f'p{q:02d}': _r(np.percentile(values[:, i], q)) for q in CHANNEL_QUANTILES}
        for i, name in enumerate(('r', 'g', 'b'))
    }
    return {
        'pixelCount': int(values.shape[0]),
        'rgbMean': [_r(x) for x in mean],
        'rgbVariance': [_r(x) for x in variance],
        'rgbStdDev': [_r(math.sqrt(x)) for x in variance],
        'lumaMean': _r(luma.mean()),
        'lumaVariance': _r(luma.var()),
        'lumaStdDev': _r(luma.std()),
        'lumaMin': _r(luma.min()),
        'lumaMax': _r(luma.max()),
        'lumaQuantiles': lq,
        'channelQuantiles': cq,
        'uniqueColors': unique,
    }


def analyze_rgba(rgba, thresholds=None):
    """Analyze a decoded uint8 RGBA array (H,W,4) or (N,4).  No coverage input."""
    thresholds = _thresholds(thresholds)
    array = np.asarray(rgba)
    if array.ndim == 3:
        array = array.reshape(-1, array.shape[-1])
    if array.ndim != 2 or array.shape[1]not in (1, 2, 3, 4):
        raise ValueError('expected HxWxC or NxC pixels')
    if array.dtype != np.uint8:
        raise ValueError('analyze_rgba expects uint8 pixels')
    channels = array.shape[1]
    if channels == 1:
        array = np.repeat(array, 3, axis=1)
        array = np.concatenate([array, np.full((array.shape[0], 1), 255, np.uint8)], axis=1)
    elif channels == 2:
        array = np.repeat(array[:, :1], 3, axis=1)
        array = np.concatenate([array, array[:, 1:2]], axis=1)
    elif channels == 3:
        array = np.concatenate([array, np.full((array.shape[0], 1), 255, np.uint8)], axis=1)
    pixel_count = int(array.shape[0])
    alpha = array[:, 3]
    visible = alpha > 0
    visible_count = int(visible.sum())
    alpha_stats = {
        'min': int(alpha.min()) if pixel_count else 0,
        'max': int(alpha.max()) if pixel_count else 0,
        'mean': _r(alpha.mean()) if pixel_count else 0.0,
        'zeroCount': int((alpha == 0).sum()),
        'fullCount': int((alpha == 255).sum()),
        'hasTransparency': bool(pixel_count and int(alpha.min()) < 255),
    }
    visible_fraction = (visible_count / pixel_count) if pixel_count else 0.0
    stats_all = _rgb_stats(array[:, :3]) if pixel_count else {
        'pixelCount': 0, 'rgbMean': [0, 0, 0], 'rgbVariance': [0, 0, 0],
        'rgbStdDev': [0, 0, 0], 'lumaMean': 0.0, 'lumaVariance': 0.0,
        'lumaStdDev': 0.0, 'lumaMin': 0.0, 'lumaMax': 0.0,
        'lumaQuantiles': {f'p{q:02d}': 0.0 for q in QUANTILES},
        'channelQuantiles': {n: {f'p{q:02d}': 0.0 for q in CHANNEL_QUANTILES}
                             for n in ('r', 'g', 'b')}, 'uniqueColors': 0,
    }
    stats_visible = _rgb_stats(array[visible][:, :3]) if visible_count else None

    reasons, warnings = [], []
    classification = 'ok'
    if pixel_count == 0:
        classification = 'empty'
        reasons.append('empty: image has zero pixels')
    elif visible_count == 0 and alpha_stats['hasTransparency']:
        classification = 'empty'
        reasons.append('empty: every pixel is fully transparent (alpha=0)')
    else:
        lq = stats_all['lumaQuantiles']
        near_black = (
            lq['p99'] <= thresholds['nearBlackLumaP99']
            or (stats_all['lumaMean'] <= thresholds['nearBlackLumaMean']
                and stats_all['lumaMax'] <= thresholds['nearBlackLumaMax'])
        )
        if near_black:
            classification = 'near_black'
            reasons.append(
                'near_black: luma p99={:.3f} <= {:.3f} or '
                '(luma mean={:.3f} <= {:.3f} and max={:.3f} <= {:.3f})'.format(
                    lq['p99'], thresholds['nearBlackLumaP99'],
                    stats_all['lumaMean'], thresholds['nearBlackLumaMean'],
                    stats_all['lumaMax'], thresholds['nearBlackLumaMax']))
        elif stats_all['uniqueColors'] <= 1:
            classification = 'flat'
            reasons.append('flat: uniqueColors={} <= 1'.format(stats_all['uniqueColors']))
        else:
            if (lq['p50'] <= thresholds['darkDominantLumaMedian']
                    and stats_all['lumaMean'] <= thresholds['darkDominantLumaMean']):
                warnings.append('dark_dominant: median luma={:.3f}, mean={:.3f}'.format(
                    lq['p50'], stats_all['lumaMean']))

    verdict = 'pass' if classification == 'ok' else 'fail'
    return {
        'pixelCount': pixel_count,
        'visiblePixelCount': visible_count,
        'visibleFraction': _r(visible_fraction),
        'alpha': alpha_stats,
        'statsAll': stats_all,
        'statsVisible': stats_visible,
        'classification': classification,
        'verdict': verdict,
        'reasons': reasons,
        'warnings': warnings,
        'thresholds': thresholds,
        'decisionBasis': DECISION_BASIS,
        'coverageUsedForVerdict': False,
    }


def _decode_pil_bytes(data, formats=None):
    from PIL import Image  # lazy: Blender's bundled Python may not ship Pillow
    with Image.open(BytesIO(data), formats=formats) as image:
        width, height = image.size
        mode = image.mode
        fmt = image.format
        rgba = np.asarray(image.convert('RGBA'), dtype=np.uint8)
        if getattr(image, 'is_animated', False):
            raise ValueError('animated images are not supported')
    return rgba, {'width': int(width), 'height': int(height), 'mode': mode,
                  'format': fmt}


def analyze_image_file(path, thresholds=None):
    path = Path(path)
    data = path.read_bytes()
    try:
        rgba, info = _decode_pil_bytes(data)
    except Exception as exc:
        raise ValueError(f'image decode failed for {path}: {exc}') from exc
    content = analyze_rgba(rgba, thresholds)
    return {
        'schema': SCHEMA, 'toolVersion': TOOL_VERSION, 'toolSha256': tool_sha256(),
        'channel': 'image',
        'input': {'path': str(path.resolve()), 'sha256': digest(data), 'byteLength': len(data)},
        'image': info,
        'content': content,
        'verdict': content['verdict'],
        'classification': content['classification'],
        'reasons': content['reasons'],
        'warnings': content['warnings'],
    }


def _array_to_rgba(array, meta=''):
    """Normalise an in-memory bake array to uint8 RGBA, recording scaling."""
    arr = np.asarray(array)
    if arr.ndim == 2:
        arr = arr[..., None]
    if arr.ndim != 3:
        raise ValueError(f'{meta}: expected HxW or HxWxC array, got shape {arr.shape}')
    if arr.shape[2] not in (1, 2, 3, 4):
        raise ValueError(f'{meta}: unsupported channel count {arr.shape[2]}')
    info = {
        'width': int(arr.shape[1]), 'height': int(arr.shape[0]),
        'channels': int(arr.shape[2]), 'inputDtype': str(arr.dtype),
        'rowOrder': 'top-down', 'scaledTo8Bit': False,
    }
    if arr.dtype == np.uint8:
        out = arr.copy()
    elif arr.dtype in (np.float16, np.float32, np.float64):
        values = arr.astype(np.float64)
        if not np.all(np.isfinite(values)):
            raise ValueError(f'{meta}: non-finite pixel values')
        lo, hi = float(values.min()), float(values.max())
        if lo < 0.0 or hi > 1.0:
            raise ValueError(f'{meta}: float pixels must be in [0,1], got [{lo},{hi}]')
        out = np.clip(np.rint(values * 255.0), 0, 255).astype(np.uint8)
        info['scaledTo8Bit'] = True
        info['floatRange'] = [lo, hi]
    else:
        raise ValueError(f'{meta}: unsupported dtype {arr.dtype}; use uint8 or float')
    if out.shape[2] == 1:
        out = np.repeat(out, 3, axis=2)
        out = np.concatenate([out, np.full(out.shape[:2] + (1,), 255, np.uint8)], axis=2)
    elif out.shape[2] == 2:
        gray = np.repeat(out[..., :1], 3, axis=2)
        out = np.concatenate([gray, out[..., 1:2]], axis=2)
    elif out.shape[2] == 3:
        out = np.concatenate([out, np.full(out.shape[:2] + (1,), 255, np.uint8)], axis=2)
    return out, info


def load_memory_array(spec_path):
    """Load an in-memory bake buffer.

    Accepted inputs:
      * .npy  (H,W) or (H,W,C), uint8 or float in [0,1]
      * .bin/.raw with a sidecar JSON descriptor:
        {width,height,channels,dtype,layout,data|dataBase64,encoding}
      * JSON descriptor with:
        {schema?:'memory_bake.v1', width, height, channels, dtype,
         encoding:'base64'|'raw'|'npy', dataBase64|data, channels?}
    """
    path = Path(spec_path)
    raw = path.read_bytes()
    if path.suffix.lower() == '.npy':
        arrays = np.load(BytesIO(raw), allow_pickle=False)
        array = np.asarray(arrays)
        info = {'kind': 'npy', 'path': str(path.resolve()), 'sha256': digest(raw),
                'byteLength': len(raw)}
        return array, info
    try:
        spec = json.loads(raw.decode('utf-8'))
    except Exception as exc:
        raise ValueError(f'memory descriptor is not JSON: {exc}') from exc
    if not isinstance(spec, dict):
        raise ValueError('memory descriptor must be a JSON object')
    width, height = int(spec.get('width', 0)), int(spec.get('height', 0))
    if width <= 0 or height <= 0:
        raise ValueError('memory descriptor requires positive width and height')
    channels = int(spec.get('channels', 4))
    dtype = str(spec.get('dtype', 'uint8')).lower()
    if dtype in ('uint8', 'u1', 'byte'):
        np_dtype = np.dtype(np.uint8)
    elif dtype in ('float32', 'f4', 'float'):
        np_dtype = np.dtype(np.float32)
    elif dtype in ('float16', 'f2'):
        np_dtype = np.dtype(np.float16)
    elif dtype in ('float64', 'f8', 'double'):
        np_dtype = np.dtype(np.float64)
    else:
        raise ValueError(f'unsupported memory dtype: {dtype}')
    if channels not in (1, 2, 3, 4):
        raise ValueError(f'unsupported memory channels: {channels}')
    layout = str(spec.get('layout', 'HWC'))
    encoding = str(spec.get('encoding', 'base64' if 'dataBase64' in spec else 'raw'))
    if encoding == 'base64':
        data_text = spec.get('dataBase64') or spec.get('data')
        if not isinstance(data_text, str):
            raise ValueError('memory descriptor missing dataBase64')
        blob = base64.b64decode(data_text, validate=True)
    elif encoding in ('raw', 'file'):
        data_path = Path(spec.get('data', ''))
        if not data_path.is_absolute():
            data_path = path.parent / data_path
        blob = data_path.read_bytes()
    else:
        raise ValueError(f'unsupported memory encoding: {encoding}')
    count = width * height * channels
    expected = count * np_dtype.itemsize
    if len(blob) != expected:
        raise ValueError(f'memory buffer size {len(blob)} != expected {expected}')
    flat = np.frombuffer(blob, dtype=np_dtype)
    if layout.upper() == 'HWC':
        array = flat.reshape(height, width, channels)
    elif layout.upper() == 'CHW':
        array = flat.reshape(channels, height, width).transpose(1, 2, 0)
    elif layout.upper() == 'NHWC':
        array = flat.reshape(height, width, channels)
    else:
        raise ValueError(f'unsupported memory layout: {layout}')
    info = {'kind': 'descriptor', 'path': str(path.resolve()), 'sha256': digest(raw),
            'byteLength': len(raw), 'dataByteLength': len(blob),
            'dtype': str(np_dtype), 'channels': channels, 'layout': layout,
            'width': width, 'height': height}
    return array, info


def analyze_memory(spec_path, thresholds=None):
    array, info = load_memory_array(spec_path)
    rgba, array_info = _array_to_rgba(array, str(spec_path))
    content = analyze_rgba(rgba, thresholds)
    return {
        'schema': SCHEMA, 'toolVersion': TOOL_VERSION, 'toolSha256': tool_sha256(),
        'channel': 'memory',
        'input': info,
        'buffer': array_info,
        'content': content,
        'verdict': content['verdict'],
        'classification': content['classification'],
        'reasons': content['reasons'],
        'warnings': content['warnings'],
    }


def _material_image_refs(doc):
    """Yield (material_name, node_name, image_ref) for TEX_IMAGE nodes."""
    materials = doc.get('materials')
    if not isinstance(materials, list):
        raise ValueError('material_nodes.v1 requires a materials list')
    for material in materials:
        if not isinstance(material, dict) or not isinstance(material.get('name'), str):
            raise ValueError('each material needs a name')
        for node in material.get('nodes', []):
            if not isinstance(node, dict):
                raise ValueError('material node must be an object')
            node_type = str(node.get('type', '')).upper()
            if node_type and node_type not in ('TEX_IMAGE', 'IMAGE_TEXTURE'):
                continue
            image = node.get('image')
            if image is None and node_type != 'TEX_IMAGE':
                continue
            yield material['name'], str(node.get('name', 'unnamed')), image, node


def _resolve_material_image(image, base_dir, root):
    """Return (rgba, info, error).  Supports file path, embedded pixels, data."""
    if image is None:
        return None, None, 'image texture node has no image assigned'
    if isinstance(image, str):
        image = {'filepath': image}
    if not isinstance(image, dict):
        return None, None, 'image reference must be a string or object'
    name = image.get('name') or image.get('imageName') or ''
    filepath = image.get('filepath') or image.get('path') or image.get('filepathRaw')
    candidates = []
    if filepath:
        p = Path(filepath)
        candidates.append(p if p.is_absolute() else base_dir / p)
        if root is not None and p.name and not p.is_absolute():
            candidates.append(Path(root) / p.name)
    for candidate in candidates:
        if candidate.is_file():
            data = candidate.read_bytes()
            rgba, img_info = _decode_pil_bytes(data)
            return rgba, {'name': name, 'source': 'file', 'filepath': str(candidate.resolve()),
                          'sha256': digest(data), 'byteLength': len(data), **img_info}, None
    if 'dataBase64' in image or (isinstance(image.get('data'), str) and image.get('encoding') == 'base64'):
        blob = base64.b64decode(image.get('dataBase64') or image['data'], validate=True)
        rgba, img_info = _decode_pil_bytes(blob)
        return rgba, {'name': name, 'source': 'embedded-png', 'sha256': digest(blob),
                      'byteLength': len(blob), **img_info}, None
    pixels = image.get('pixels')
    if isinstance(pixels, dict) and pixels.get('encoding') == 'base64float32':
        width, height = int(pixels.get('width', 0)), int(pixels.get('height', 0))
        if width <= 0 or height <= 0:
            return None, None, 'generated pixels require width/height'
        blob = base64.b64decode(pixels['data'], validate=True)
        arr = np.frombuffer(blob, dtype=np.float32)
        if arr.size != width * height * 4:
            return None, None, f'generated pixel buffer size {arr.size} != {width*height*4}'
        arr = arr.reshape(height, width, 4)
        rgba, _ = _array_to_rgba(arr)
        return rgba, {'name': name, 'source': 'bpy-generated-pixels', 'width': width,
                      'height': height, 'byteLength': len(blob),
                      'sha256': digest(blob)}, None
    # packed bytes with raw file path only in bpy metadata is an unresolved ref
    reason = 'image reference is unresolved'
    if filepath:
        reason += f': missing file {filepath!r}'
    if image.get('packed'):
        reason += ' (packed image bytes were not supplied)'
    return None, None, reason


def analyze_material_nodes(spec_path, root=None, thresholds=None):
    path = Path(spec_path)
    raw = path.read_bytes()
    try:
        doc = json.loads(raw.decode('utf-8'))
    except Exception as exc:
        raise ValueError(f'material nodes JSON decode failed: {exc}') from exc
    if not isinstance(doc, dict) or doc.get('schema') not in (None, 'material_nodes.v1'):
        raise ValueError('material input must be material_nodes.v1 JSON')
    base_dir = path.parent
    references = []
    unique_images = {}
    for material, node_name, image, node in _material_image_refs(doc):
        rgba, info, error = _resolve_material_image(image, base_dir, root)
        entry = {'material': material, 'node': node_name, 'type': node.get('type'),
                 'imageRef': image if isinstance(image, (str, type(None))) else {
                     k: v for k, v in image.items() if k not in ('pixels', 'data', 'dataBase64')},
                 'verdict': 'fail', 'classification': 'error'}
        if error:
            entry['error'] = error
            entry['reasons'] = [error]
        else:
            content = analyze_rgba(rgba, thresholds)
            entry.update({
                'image': info,
                'content': content,
                'verdict': content['verdict'],
                'classification': content['classification'],
                'reasons': content['reasons'],
                'warnings': content['warnings'],
            })
        references.append(entry)
    failed = [r for r in references if r['verdict'] != 'pass']
    reasons = []
    if not references:
        reasons.append('material graph has no image texture nodes')
    if failed:
        reasons.extend(f"{r['material']}/{r['node']}: {r.get('classification')} "
                       + '; '.join(r.get('reasons', [])) for r in failed)
    verdict = 'pass' if references and not failed else 'fail'
    return {
        'schema': SCHEMA, 'toolVersion': TOOL_VERSION, 'toolSha256': tool_sha256(),
        'channel': 'material',
        'input': {'path': str(path.resolve()), 'sha256': digest(raw), 'byteLength': len(raw)},
        'summary': {'materialCount': len(doc.get('materials', [])),
                    'imageTextureNodes': len(references),
                    'resolvedImageNodes': len(references) - sum(1 for r in references if 'error' in r),
                    'failedNodes': len(failed)},
        'references': references,
        'verdict': verdict,
        'classification': 'ok' if verdict == 'pass' else (
            'error' if failed and any('error' in r for r in failed) else
            (failed[0]['classification'] if failed else 'no_image_nodes')),
        'reasons': reasons,
        'thresholds': _thresholds(thresholds),
        'decisionBasis': DECISION_BASIS,
        'coverageUsedForVerdict': False,
    }


def collect_material_nodes_from_bpy():
    """Run inside Blender to dump material_nodes.v1 from the open scene.

    No files are saved or modified.  Generated/packed images are not decoded
    here; they are exported as unresolved references unless a filepath exists.
    """
    import bpy  # only available inside Blender
    materials = []
    for material in bpy.data.materials:
        nodes = []
        tree = material.node_tree if getattr(material, 'use_nodes', False) else None
        if tree is not None:
            for node in tree.nodes:
                if node.type != 'TEX_IMAGE' or node.image is None:
                    continue
                image = node.image
                filepath = ''
                try:
                    filepath = bpy.path.abspath(image.filepath)
                except Exception:
                    filepath = image.filepath or ''
                nodes.append({
                    'name': node.name,
                    'type': node.type,
                    'image': {
                        'name': image.name,
                        'imageName': image.name,
                        'filepath': filepath,
                        'source': image.source,
                        'packed': image.packed_file is not None,
                        'size': [int(image.size[0]), int(image.size[1])],
                    },
                })
        materials.append({'name': material.name, 'nodes': nodes})
    return {'schema': 'material_nodes.v1', 'source': 'bpy', 'materials': materials}


def parse_glb(data):
    if len(data) < 12:
        raise ValueError('GLB shorter than 12-byte header')
    magic, version, length = struct.unpack_from('<4sII', data, 0)
    if magic != b'glTF':
        raise ValueError('not a binary glTF (bad magic)')
    if version != 2:
        raise ValueError(f'unsupported GLB version: {version}')
    if length != len(data):
        raise ValueError(f'GLB length field {length} != file size {len(data)}')
    offset = 12
    json_chunk = None
    bin_chunk = None
    chunks = []
    while offset < length:
        if offset + 8 > length:
            raise ValueError('truncated GLB chunk header')
        chunk_len, chunk_type = struct.unpack_from('<II', data, offset)
        offset += 8
        if offset + chunk_len > length:
            raise ValueError('truncated GLB chunk payload')
        payload = data[offset:offset + chunk_len]
        offset += chunk_len
        chunks.append({'type': chunk_type, 'length': chunk_len})
        if chunk_type == 0x4E4F534A:
            if json_chunk is not None:
                raise ValueError('multiple JSON chunks')
            json_chunk = payload
        elif chunk_type == 0x004E4942:
            if bin_chunk is not None:
                raise ValueError('multiple BIN chunks')
            if chunk_len % 4 != 0:
                raise ValueError('BIN chunk is not 4-byte aligned')
            bin_chunk = payload
    if json_chunk is None:
        raise ValueError('GLB has no JSON chunk')
    try:
        doc = json.loads(json_chunk.rstrip(b' \t\r\n\x00').decode('utf-8'))
    except Exception as exc:
        raise ValueError(f'GLB JSON decode failed: {exc}') from exc
    if not isinstance(doc, dict):
        raise ValueError('GLB JSON root must be an object')
    if str(doc.get('asset', {}).get('version', '')) not in ('2.0', '2'):
        raise ValueError('GLB asset.version must be 2.0')
    return doc, bin_chunk, chunks


def _buffer_view_bytes(doc, bin_chunk, index):
    views = doc.get('bufferViews')
    if not isinstance(views, list) or not isinstance(index, int) or not 0 <= index < len(views):
        raise ValueError(f'invalid bufferView index: {index!r}')
    view = views[index]
    if not isinstance(view, dict):
        raise ValueError('bufferView must be an object')
    if view.get('buffer', 0) != 0:
        raise ValueError('only the embedded GLB buffer (buffer 0) is supported')
    if bin_chunk is None:
        raise ValueError('GLB has no BIN chunk')
    start = int(view.get('byteOffset', 0))
    end = start + int(view.get('byteLength', 0))
    if start < 0 or end > len(bin_chunk) or end < start:
        raise ValueError('bufferView exceeds BIN chunk')
    return bin_chunk[start:end]


def _glb_image_bytes(doc, bin_chunk, image, base_dir):
    if not isinstance(image, dict):
        raise ValueError('image entry must be an object')
    mime = image.get('mimeType') or ''
    if 'bufferView' in image:
        blob = _buffer_view_bytes(doc, bin_chunk, image['bufferView'])
        return blob, f'bufferView:{image["bufferView"]}', mime
    uri = image.get('uri')
    if isinstance(uri, str) and uri.startswith('data:'):
        header, _, payload = uri.partition(',')
        if ';base64' not in header:
            raise ValueError('only base64 data URIs are supported')
        blob = base64.b64decode(payload, validate=True)
        mime = header[5:].split(';')[0] or mime
        return blob, 'data-uri', mime
    if isinstance(uri, str) and uri:
        target = Path(uri)
        if not target.is_absolute():
            target = base_dir / target
        if not target.is_file():
            raise ValueError(f'external image URI missing: {uri}')
        return target.read_bytes(), f'external:{uri}', mime
    raise ValueError('image has neither bufferView nor uri')


def _walk_texture_refs(value, path, texture_count):
    refs = []
    if isinstance(value, dict):
        if ('index' in value and set(value.keys()) <= {
                'index', 'texCoord', 'scale', 'strength', 'extensions', 'extras'}
                and isinstance(value['index'], int)
                and 0 <= value['index'] < texture_count):
            refs.append((path, value['index']))
            return refs
        for key, item in value.items():
            refs.extend(_walk_texture_refs(item, f'{path}.{key}' if path else key, texture_count))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            refs.extend(_walk_texture_refs(item, f'{path}[{i}]', texture_count))
    return refs


def analyze_glb(path, thresholds=None, override_thresholds=None):
    path = Path(path)
    data = path.read_bytes()
    doc, bin_chunk, chunks = parse_glb(data)
    thresholds = _thresholds(thresholds)
    images = doc.get('images') or []
    textures = doc.get('textures') or []
    materials = doc.get('materials') or []
    if not isinstance(images, list) or not isinstance(textures, list) or not isinstance(materials, list):
        raise ValueError('GLB images/textures/materials must be arrays')
    image_entries = []
    for index, image in enumerate(images):
        entry = {'index': index, 'name': image.get('name', '') if isinstance(image, dict) else '',
                 'mimeType': image.get('mimeType', '') if isinstance(image, dict) else '',
                 'verdict': 'fail', 'classification': 'error'}
        try:
            blob, source, mime = _glb_image_bytes(doc, bin_chunk, image, path.parent)
            rgba, info = _decode_pil_bytes(blob)
            if mime and info.get('format'):
                pass  # PIL format is authoritative for the decoded bytes
            content = analyze_rgba(rgba, thresholds)
            entry.update({
                'uriSource': source,
                'rawByteLength': len(blob),
                'rawSha256': digest(blob),
                'image': info,
                'content': content,
                'verdict': content['verdict'],
                'classification': content['classification'],
                'reasons': content['reasons'],
                'warnings': content['warnings'],
            })
        except Exception as exc:
            entry['error'] = str(exc)
            entry['reasons'] = [str(exc)]
        image_entries.append(entry)
    material_refs = []
    for material in materials:
        if not isinstance(material, dict):
            continue
        for ref_path, texture_index in _walk_texture_refs(material, '', len(textures)):
            texture = textures[texture_index] if isinstance(textures[texture_index], dict) else {}
            image_index = texture.get('source') if isinstance(texture.get('source'), int) else None
            material_refs.append({
                'material': material.get('name', ''),
                'path': ref_path,
                'textureIndex': texture_index,
                'imageIndex': image_index,
                'imageName': (images[image_index].get('name', '')
                              if image_index is not None and 0 <= image_index < len(images)
                              and isinstance(images[image_index], dict) else ''),
            })
    failures = [e for e in image_entries if e['verdict'] != 'pass']
    reasons = []
    if not images:
        reasons.append('GLB contains no images')
    for e in failures:
        reasons.append(f"image[{e['index']}] {e['classification']}: "
                       + '; '.join(e.get('reasons', [])))
    if images and not material_refs:
        reasons.append('GLB has images but no material texture references')
    verdict = 'pass' if images and not failures and material_refs else 'fail'
    if not images:
        classification = 'no_images'
    elif failures:
        classification = failures[0]['classification']
    elif not material_refs:
        classification = 'unreferenced'
    else:
        classification = 'ok'
    return {
        'schema': SCHEMA, 'toolVersion': TOOL_VERSION, 'toolSha256': tool_sha256(),
        'channel': 'glb',
        'input': {'path': str(path.resolve()), 'sha256': digest(data), 'byteLength': len(data)},
        'glb': {
            'version': 2,
            'generator': doc.get('asset', {}).get('generator', ''),
            'chunks': chunks,
            'imageCount': len(images), 'textureCount': len(textures),
            'materialCount': len(materials), 'meshCount': len(doc.get('meshes') or []),
            'nodeCount': len(doc.get('nodes') or []),
            'extensionsUsed': doc.get('extensionsUsed', []),
        },
        'images': image_entries,
        'materialRefs': material_refs,
        'summary': {
            'imageCount': len(image_entries),
            'passed': sum(1 for e in image_entries if e['verdict'] == 'pass'),
            'failed': len(failures),
            'materialRefs': len(material_refs),
        },
        'verdict': verdict,
        'classification': classification,
        'reasons': reasons,
        'warnings': [w for e in image_entries for w in e.get('warnings', [])],
        'thresholds': thresholds,
        'decisionBasis': DECISION_BASIS,
        'coverageUsedForVerdict': False,
    }


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                    encoding='utf-8')
    return path


def summarize(report):
    out = {'channel': report.get('channel'), 'verdict': report.get('verdict'),
           'classification': report.get('classification'),
           'reasons': report.get('reasons', []), 'warnings': report.get('warnings', [])}
    if 'content' in report:
        c = report['content']
        out['stats'] = {
            'pixelCount': c['pixelCount'], 'visiblePixelCount': c['visiblePixelCount'],
            'lumaMean': c['statsAll']['lumaMean'],
            'lumaVariance': c['statsAll']['lumaVariance'],
            'lumaQuantiles': c['statsAll']['lumaQuantiles'],
            'uniqueColors': c['statsAll']['uniqueColors'],
        }
    elif report.get('channel') == 'glb':
        out['images'] = [
            {'index': e['index'], 'name': e.get('name'), 'verdict': e['verdict'],
             'classification': e['classification'],
             'lumaMean': (e.get('content') or {}).get('statsAll', {}).get('lumaMean'),
             'lumaVariance': (e.get('content') or {}).get('statsAll', {}).get('lumaVariance'),
             'uniqueColors': (e.get('content') or {}).get('statsAll', {}).get('uniqueColors'),
            } for e in report.get('images', [])]
    elif report.get('channel') == 'material':
        out['summary'] = report.get('summary')
    return out


def run_channel(channel, input_path, out=None, thresholds=None, root=None):
    if channel == 'image':
        report = analyze_image_file(input_path, thresholds)
    elif channel == 'memory':
        report = analyze_memory(input_path, thresholds)
    elif channel == 'material':
        report = analyze_material_nodes(input_path, root=root, thresholds=thresholds)
    elif channel == 'glb':
        report = analyze_glb(input_path, thresholds)
    else:
        raise ValueError(f'unknown channel: {channel}')
    if out:
        write_json(out, report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='channel', required=True)
    for name in ('image', 'memory', 'material', 'glb'):
        p = sub.add_parser(name)
        p.add_argument('input', type=Path)
        p.add_argument('--out', type=Path)
        p.add_argument('--thresholds', type=Path)
        if name == 'material':
            p.add_argument('--root', type=Path)
    args = parser.parse_args(argv)
    thresholds = None
    if args.thresholds:
        thresholds = json.loads(args.thresholds.read_text(encoding='utf-8'))
    try:
        report = run_channel(args.channel, args.input, args.out, thresholds,
                             getattr(args, 'root', None))
    except (OSError, ValueError, KeyError, TypeError, IndexError, json.JSONDecodeError) as exc:
        print(f'blocked: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(summarize(report), ensure_ascii=False))
    return 0 if report['verdict'] == 'pass' else 1


if __name__ == '__main__':
    sys.exit(main())

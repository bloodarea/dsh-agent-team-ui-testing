"""Evidence gate for an ROI's source texture / semantic partition / shader diagnosis.

This deliberately abstains on missing or conflicting independent observations.
Masks identify candidate defect pixels and a neighbouring matched control on
the same camera. Read back actual UV and Base Color, not the final beauty tint.
Scores are diagnostic observations, not an aesthetic acceptance claim.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image


def load_rgb(path):
    return np.asarray(Image.open(path).convert('RGB'), dtype=np.float32)


def rgb_error(a, b, mask):
    return float(np.mean(np.abs(a[mask] - b[mask])))


def diagnostic(color, unlit, matid, clay, outline_off, beauty, roi, control,
               source_match, emission_verified, partition_mismatch, camera_match):
    images = [color, unlit, matid, clay, outline_off, beauty]
    if not camera_match:
        raise ValueError('camera mismatch: projected Color and all passes must share geometry/framing')
    if not emission_verified:
        raise ValueError('unlit pass lacks verified strength-1 emission of actual Base Color')
    if roi is None or control is None:
        raise ValueError('missing ROI/control mask')
    shape = images[0].shape
    if any(a.shape != shape for a in images) or shape[-1] != 3:
        raise ValueError('image shapes differ')
    if any(m.shape != shape[:2] or m.dtype != bool or m.sum() < 16 for m in (roi, control)):
        raise ValueError('ROI/control mask invalid or insufficient pixels')
    if np.any(roi & control):
        raise ValueError('ROI and control overlap')
    if not source_match:
        raise ValueError('Color is not verified from actual texture/UV readback')
    raw_error = rgb_error(color, unlit, roi)
    control_error = rgb_error(color, unlit, control)
    # An invalid UV or non-emission image must be refused, not diagnosed as a
    # source defect. For assets with a known changed semantic tint, permit a
    # mismatch only if independently identified material-ID error is present.
    if max(raw_error, control_error) > 12 and not partition_mismatch:
        raise ValueError('source Color does not match unlit; verify UV, mapping and color transform')
    def contrast(image):
        return float(np.linalg.norm(np.median(image[roi], axis=0)-np.median(image[control], axis=0)))
    metrics = {'sourceVsUnlitRoiMAE': raw_error, 'sourceVsUnlitControlMAE': control_error,
               'rawColorContrast': contrast(color), 'unlitContrast': contrast(unlit),
               'materialIdContrast': contrast(matid), 'clayContrast': contrast(clay),
               'beautyContrast': contrast(beauty), 'outlineOffContrast': contrast(outline_off),
               'outlineOnOffMAE': rgb_error(beauty, outline_off, roi),
               'roiPixels': int(roi.sum()), 'controlPixels': int(control.sum())}
    if partition_mismatch and metrics['materialIdContrast'] > 60:
        cause = 'semantic_partition'
    elif metrics['rawColorContrast'] > 12 and metrics['unlitContrast'] > 12:
        cause = ('source_color_or_uv' if metrics['clayContrast'] < 20 else
                 'source_color_or_uv_with_shading_contribution')
    elif metrics['outlineOnOffMAE'] > 12 and metrics['outlineOffContrast'] < metrics['beautyContrast']*.7:
        cause = 'outline_shader_or_geometry'
    elif metrics['rawColorContrast'] < 12 and metrics['unlitContrast'] < 12 and metrics['beautyContrast'] > 20:
        cause = 'shader_or_lighting'
    else:
        cause = 'unresolved'
    return {'cause': cause, 'metrics': metrics,
            'note': 'Candidate root cause requires same-semantic neighbouring control and manual review.'}


def from_spec(path):
    spec = json.loads(path.read_text(encoding='utf-8'))
    required = ('color', 'unlit', 'matid', 'clay', 'outline_off', 'beauty', 'roi_mask', 'control_mask')
    if any(k not in spec for k in required):
        raise ValueError('missing required comparison image or mask')
    def local(name):
        return path.parent / spec[name]
    imgs = [load_rgb(local(k)) for k in required[:6]]
    masks = [np.asarray(Image.open(local(k)).convert('L')) > 127 for k in required[6:]]
    flags = [spec.get(k, False) is True for k in ('source_match', 'emission_verified',
                                                   'partition_mismatch', 'camera_match')]
    return diagnostic(*imgs, *masks, *flags)


def selftest():
    # Deliberate stimuli; no fixture is counted as real-character evidence.
    # One pair of non-overlapping same-semantic patches isolates each channel.
    shape = (16, 16, 3)
    roi = np.zeros(shape[:2], bool)
    control = roi.copy()
    roi[2:8, 2:8] = True
    control[8:14, 8:14] = True
    base = np.full(shape, 160., np.float32)
    color = base.copy(); color[roi] = 120
    unlit = color.copy(); matid = base.copy(); clay = base.copy()
    beauty = color.copy(); off = beauty.copy()
    cases = []
    def observe(name, expected, *args):
        try:
            result = diagnostic(*args)
            actual = result['cause']
        except ValueError as error:
            result = {'rejection': str(error)}
            actual = 'rejected'
        cases.append({'case': name, 'expected': expected, 'actual': actual,
                      'pass': actual == expected, **result})
    observe('source_shadow', 'source_color_or_uv', color, unlit, matid, clay, off, beauty,
            roi, control, True, True, False, True)
    wrong_ids = matid.copy(); wrong_ids[roi] = (255, 0, 0); wrong_ids[control] = (0, 255, 0)
    observe('wrong_partition', 'semantic_partition', base, base, wrong_ids, clay, off, beauty,
            roi, control, True, True, True, True)
    dark_outline = base.copy(); dark_outline[roi] = 10
    observe('outline_fragments', 'outline_shader_or_geometry', base, base, matid, clay, base, dark_outline,
            roi, control, True, True, False, True)
    observe('shader_only', 'shader_or_lighting', base, base, matid, clay, beauty, beauty,
            roi, control, True, True, False, True)
    observe('normal_no_defect', 'unresolved', base, base, matid, clay, base, base,
            roi, control, True, True, False, True)
    observe('bad_uv', 'rejected', base, unlit, matid, clay, off, beauty,
            roi, control, True, True, False, True)
    observe('unverified_non_emission', 'rejected', color, unlit, matid, clay, off, beauty,
            roi, control, True, False, False, True)
    observe('missing_mask', 'rejected', color, unlit, matid, clay, off, beauty,
            None, control, True, True, False, True)
    observe('wrong_camera', 'rejected', color, unlit, matid, clay, off, beauty,
            roi, control, True, True, False, False)
    return {'schema': 'r8-03/diagnosis-selftest/v1', 'cases': cases,
            'passed': sum(c['pass'] for c in cases), 'total': len(cases)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--spec', type=Path)
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    if args.selftest == bool(args.spec):
        ap.error('choose --selftest or --spec')
    result = selftest() if args.selftest else from_spec(args.spec)
    args.out.write_text(json.dumps(result, indent=2), encoding='utf-8')
    if args.selftest and result['passed'] != result['total']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()

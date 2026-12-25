"""R2 internal capability: multi-view headshot projection helpers.

Pure helpers used by `tests/acceptance/v9/modeling/build_headshot.py` and
covered by unit tests. No public tool/op/Skill contract is changed.
"""
import numpy as np


def view_for_normal(nx, ny, zmid, head_floor):
    """Choose source view for a face.

    Head/face sheet stays in front projection (single coherent sheet) except the
    back shell; torso uses side only for truly lateral faces. Back-facing faces
    are never assigned the front image.
    """
    if zmid > head_floor:
        return 'front' if ny <= 0.20 else 'back'
    if abs(nx) > 0.72:
        return 'side'
    return 'front' if ny <= 0 else 'back'


def should_keep_component(face_count, total_faces, min_fraction=0.004):
    return face_count >= max(16, total_faces * min_fraction)


def extend_colors(arr, iters=96):
    """Fill transparent pixels with neighboring foreground RGB (edge extend)."""
    rgb = arr[:, :, :3].copy()
    mask = arr[:, :, 3] > 0.05
    for _ in range(iters):
        if mask.all():
            break
        acc = np.zeros_like(rgb)
        cnt = np.zeros(mask.shape, dtype=np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            srgb = np.roll(rgb, (dy, dx), axis=(0, 1))
            smask = np.roll(mask, (dy, dx), axis=(0, 1))
            acc += srgb * smask[:, :, None]
            cnt += smask
        fill = (~mask) & (cnt > 0)
        if not fill.any():
            break
        rgb[fill] = acc[fill] / cnt[fill][:, None]
        mask = mask | fill
    return rgb


def ratio_error_pct(reference, candidate):
    if reference == 0:
        raise ValueError('reference ratio must be non-zero')
    return abs(candidate - reference) / reference * 100.0

"""R3 internal capability helpers: full-body scale fitting and silhouette landmarks."""
import numpy as np


def scale_to_height(current_height, target_height):
    if current_height <= 1e-9:
        raise ValueError('current height must be positive')
    return float(target_height) / float(current_height)


def relative_error_pct(reference, candidate):
    if abs(reference) < 1e-12:
        raise ValueError('reference must be non-zero')
    return abs(candidate - reference) / abs(reference) * 100.0


def landmark_fractions(widths_px, height_px):
    """widths_px is the silhouette width per row, scaled by body height."""
    if height_px <= 0 or not len(widths_px):
        raise ValueError('empty silhouette')
    w = np.asarray(widths_px, dtype=float)
    h = float(height_px)
    n = len(w)
    def idx(frac): return max(0, min(n - 1, int(round(frac * n))))
    head_w = float(w[:max(1, idx(0.14))].max()) / h
    s0, s1 = idx(0.15), max(idx(0.35), idx(0.15) + 1)
    shoulder_i = s0 + int(np.argmax(w[s0:s1]))
    h0, h1 = idx(0.35), max(idx(0.60), idx(0.35) + 1)
    hip_i = h0 + int(np.argmax(w[h0:h1]))
    k0, k1 = idx(0.60), max(idx(0.82), idx(0.60) + 1)
    knee_i = k0 + int(np.argmin(w[k0:k1]))
    a0, a1 = idx(0.82), max(idx(0.97), idx(0.82) + 1)
    ankle_i = a0 + int(np.argmin(w[a0:a1]))
    return {
        'headWidthOverHeight': round(head_w, 4),
        'shoulderWidthOverHeight': round(float(w[shoulder_i]) / h, 4),
        'hipWidthOverHeight': round(float(w[hip_i]) / h, 4),
        'hemWidthOverHeight': round(float(w[int(0.78 * n):].max()) / h, 4),
        'shoulderYFraction': round((shoulder_i + 1) / n, 4),
        'hipYFraction': round((hip_i + 1) / n, 4),
        'kneeYFraction': round((knee_i + 1) / n, 4),
        'ankleYFraction': round((ankle_i + 1) / n, 4),
    }

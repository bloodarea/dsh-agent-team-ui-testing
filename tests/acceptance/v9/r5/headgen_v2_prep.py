"""R5 v2 head generation - reference preprocessing (no 2D generation, pure transforms).

User-supplied face close-ups -> square RGB plates for Hunyuan3D-2mv.

Rules implemented:
  * proportional scale only: the long side is resized, the short side is padded
    (never stretched).  Anime 1752x2336 is padded horizontally, NOT widened.
  * pad colour = white (matches the pipeline's own `recenter` background).
  * no collage / no slice cropping: one output per input image.

Modes
  --mode analyze : report size / corner colour / background uniformity / content bbox
  --mode prep    : write <out>/refs/<name>.png  (+ sha256 manifest)
  --mode matte   : write <out>/refs_rgba/<name>.png  (rembg/u2net cutout, run with the
                   gen3d conda python; this is a matte, no generative content)

Usage (workspace python, -B):
  python -B headgen_v2_prep.py --mode analyze
  python -B headgen_v2_prep.py --mode prep --side long 2304
  F:\conda-envs\gen3d\Scripts\python.exe -B headgen_v2_prep.py --mode matte --side 2048
"""
import sys
sys.dont_write_bytecode = True

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'docs/internal/blender-agent/v9-input'

# view assignment is fixed by the consultant's angle audit:
#   side/reference profile images both show the face pointing to the RIGHT of frame
SETS = {
    'realistic': {
        'dir': SRC / '新建文件夹',
        'front': 'dc05a842-6f07-4251-a88e-e794200e6d9b.webp',
        'side': 'b94cd220-68a1-46ac-94c3-a8c4f18c3a6b.webp',
        'back': '3ce54086-85af-4702-af49-6c24aca6e61d.webp',
        'oblique': '9a373a9b-107e-4113-a169-d5170af1f8ca.webp',
        'oblique_deg': '20-30 (independent validation only)',
    },
    'anime': {
        'dir': SRC / '新建文件夹 (2)',
        'front': '41f2028a-f8a2-4059-a2d9-805aab28ecb5.webp',
        'side': 'e398234b-0b70-479b-afeb-c5cc7804eb33.webp',
        'back': '7c664f3b-7aa0-47a1-83ca-d6e295e6d8cf.webp',
        'oblique': '6fbc5f34-4bb7-4cbe-b6e5-a093ff18d1a4.webp',
        'oblique_deg': '35-45 (independent validation only)',
    },
}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def analyze(p: Path):
    im = Image.open(p).convert('RGB')
    a = np.asarray(im, dtype=np.uint8)
    h, w = a.shape[:2]
    corners = np.stack([a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]]).astype(np.int16)
    bg = np.median(corners, axis=0)
    corner_spread = int(np.max(np.abs(corners - bg[None, :])))
    # background = pixels close to the median corner colour
    d = np.abs(a.astype(np.int16) - bg[None, None, :]).max(axis=2)
    bgmask = d <= 12
    fg = ~bgmask
    if fg.any():
        ys, xs = np.nonzero(fg)
        bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
    else:
        bbox = None
    return {
        'size': [w, h],
        'corner_median_rgb': [int(v) for v in bg],
        'corner_spread_max': corner_spread,
        'bg_fraction': round(float(bgmask.mean()), 4),
        'content_bbox': bbox,
        'content_frac_of_frame': None if bbox is None else [
            round((bbox[2] - bbox[0] + 1) / w, 4), round((bbox[3] - bbox[1] + 1) / h, 4)],
    }


def pad_square(im: Image.Image, side: int, bg=(255, 255, 255)) -> Image.Image:
    w, h = im.size
    scale = side / max(w, h)
    w2, h2 = max(1, round(w * scale)), max(1, round(h * scale))
    if (w2, h2) != (w, h):
        im = im.resize((w2, h2), Image.LANCZOS)
    out = Image.new('RGB', (side, side), bg)
    out.paste(im, ((side - w2) // 2, (side - h2) // 2))
    return out


def matte_set(style, spec, out_root):
    """u2net cutout of the prepared square plates; keeps the largest component."""
    import numpy as np
    from rembg import remove, new_session
    import cv2

    session = new_session('u2net')
    src_dir = out_root / style / 'refs'
    dst_dir = out_root / style / 'refs_rgba'
    dst_dir.mkdir(parents=True, exist_ok=True)
    written = {}
    for view in ('front', 'side', 'back', 'oblique'):
        src = src_dir / f'{view}.png'
        if not src.exists():
            continue
        im = Image.open(src).convert('RGB')
        cut = remove(im, session=session)
        a = np.asarray(cut.convert('RGBA'))[..., 3]
        m = (a > 127).astype(np.uint8)
        n, lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
        if n > 1:
            keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
            m = (lab == keep).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if cnts:
            m = np.zeros_like(m)
            cv2.drawContours(m, [max(cnts, key=cv2.contourArea)], -1, 1, -1)
        arr = np.asarray(im.convert('RGB')).copy()
        rgba = np.dstack([arr, (m * 255).astype(np.uint8)])
        o = dst_dir / f'{view}.png'
        Image.fromarray(rgba, 'RGBA').save(o, 'PNG')
        written[view] = {
            'png': str(o.relative_to(ROOT)),
            'png_sha256': sha256_file(o),
            'alpha_frac': round(float(m.mean()), 4),
        }
        print('MATTE', style, view, written[view]['alpha_frac'], flush=True)
    return written


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['analyze', 'prep', 'matte'], default='analyze')
    ap.add_argument('--side', type=int, default=2304)
    ap.add_argument('--out', default=None)
    args = ap.parse_args(sys.argv[1:] if __name__ == '__main__' else [])

    report = {'mode': args.mode, 'sets': {}}
    for style, spec in SETS.items():
        d = spec['dir']
        rows = {}
        for view in ('front', 'side', 'back', 'oblique'):
            f = d / spec[view]
            if not f.exists():
                rows[view] = {'file': spec[view], 'missing': True}
                continue
            info = analyze(f)
            info['file'] = spec[view]
            info['sha256'] = sha256_file(f)
            rows[view] = info
        report['sets'][style] = {'dir': str(d.relative_to(ROOT)), 'views': rows,
                                 'oblique_deg': spec['oblique_deg']}

        if args.mode == 'prep':
            out = Path(args.out) if args.out else (ROOT / 'tests/acceptance/runs/v9-r5-head-gen-v2' / style / 'refs')
            out.mkdir(parents=True, exist_ok=True)
            written = {}
            for view in ('front', 'side', 'back', 'oblique'):
                f = d / spec[view]
                if not f.exists():
                    continue
                im = Image.open(f).convert('RGB')
                sq = pad_square(im, args.side)
                o = out / f'{view}.png'
                sq.save(o, 'PNG')
                written[view] = {
                    'png': str(o.relative_to(ROOT)),
                    'png_sha256': sha256_file(o),
                    'png_size': list(sq.size),
                    'source_size': list(Image.open(f).size),
                    'pad': 'proportional-1:{}'.format(round(max(im.size) / min(im.size), 4)),
                    'stretch': False,
                }
            report['sets'][style]['prepared'] = written
            (out / 'prep.json').write_text(json.dumps(written, ensure_ascii=False, indent=2), encoding='utf-8')
        elif args.mode == 'matte':
            root = Path(args.out) if args.out else (ROOT / 'tests/acceptance/runs/v9-r5-head-gen-v2')
            written = matte_set(style, spec, root)
            report['sets'][style]['matted'] = written
            (root / style / 'refs_rgba' / 'matte.json').write_text(
                json.dumps(written, ensure_ascii=False, indent=2), encoding='utf-8')

    print('PREP_JSON ' + json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()

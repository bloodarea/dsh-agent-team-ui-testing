"""R5 v2 head generation - reference / gray-model comparison sheets.

No generated content: pure compositing of (a) the user's reference plates and
(b) the Blender renders, normalised by one symmetric rule:

    scale each image so that its content-bbox WIDTH is identical (ref and render
    use the same target), then top-align the content bboxes.

That keeps silhouette/shape differences visible without inventing a "head line".
Also reports silhouette IoU per pair after that normalisation.

CLI:  python -B headgen_v2_compare.py
"""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[4]
RUN = ROOT / 'tests/acceptance/runs/v9-r5-head-gen-v2'

CELL_W, CELL_H = 620, 780
TARGET_W = 500
TOP_Y = 90
FONT = 'C:/Windows/Fonts/arial.ttf'

STYLES = {
    # azimuth semantics used below (verified visually against the plates):
    #   renderer az = -theta  ->  nose points to the RIGHT of frame  (same as 9a37 / 6fbc)
    #   renderer az = +theta  ->  nose points to the LEFT  of frame
    'realistic': {'oblique': 25, 'mirror_render': 'full_p25.png',
                  'cols': [('front', 'full_p0.png', 'ref front / model 0'),
                                          ('oblique', 'full_m25.png', 'ref 9a37 (nose->right) / model az-25 (nose->right)'),
                                          ('mirror', 'full_p25.png', 'model az+25 (nose->left, wrong side)'),
                                          ('side', 'full_m90.png', 'ref side(face->right) / model -90'),
                                          ('back', 'full_p180.png', 'ref back / model 180')]},
    'anime': {'oblique': 40, 'mirror_render': 'full_p40.png',
              'cols': [('front', 'full_p0.png', 'ref front / model 0'),
                                      ('oblique', 'full_m40.png', 'ref 6fbc (nose->right) / model az-40 (nose->right)'),
                                      ('mirror', 'full_p40.png', 'model az+40 (nose->left, wrong side)'),
                                      ('side', 'full_m90.png', 'ref side(face->right) / model -90'),
                                      ('back', 'full_p180.png', 'ref back / model 180')]},
}


def content_mask(im: Image.Image) -> np.ndarray:
    a = np.asarray(im.convert('RGBA'), dtype=np.uint8)
    if a[..., 3].min() < 250:                       # renderer output: real alpha
        return a[..., 3] > 20
    rgb = a[..., :3].astype(np.int16)
    corners = np.stack([rgb[0, 0], rgb[0, -1], rgb[-1, 0], rgb[-1, -1]])
    bg = np.median(corners, axis=0)
    return np.abs(rgb - bg[None, None, :]).max(axis=2) > 12


def prepare(im: Image.Image, target_w=TARGET_W, top_y=TOP_Y):
    """Return (RGB image on white, resampled silhouette mask)."""
    mask = content_mask(im)
    if not mask.any():
        raise ValueError('empty mask')
    ys, xs = np.nonzero(mask)
    bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    rgba = im.convert('RGBA')
    if rgba.split()[3].getextrema()[0] < 250:      # flatten render alpha onto white
        flat = Image.new('RGB', rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.split()[3])
        crop = flat.crop(bbox)
    else:
        crop = rgba.convert('RGB').crop(bbox)
    mimg = Image.fromarray((mask[bbox[1]:bbox[3], bbox[0]:bbox[2]] * 255).astype(np.uint8))
    scale = target_w / max(1, crop.width)
    size = (max(1, round(crop.width * scale)), max(1, round(crop.height * scale)))
    crop = crop.resize(size, Image.LANCZOS)
    mimg = mimg.resize(size, Image.NEAREST)
    canvas = Image.new('RGB', (CELL_W, CELL_H), (255, 255, 255))
    x = (CELL_W - size[0]) // 2
    canvas.paste(crop, (x, top_y))
    m2 = np.zeros((CELL_H, CELL_W), dtype=bool)
    m2[top_y:top_y + size[1], x:x + size[0]] = np.asarray(mimg) > 127
    return canvas, m2


def iou(a: np.ndarray, b: np.ndarray) -> float:
    inter = np.logical_and(a, b).sum()
    union = np.logical_or(a, b).sum()
    return round(float(inter / union), 4) if union else None


def crown_flatness(mask: np.ndarray) -> dict:
    """How flat the very top of the silhouette is (a cropped crown reads as a flat cap)."""
    rows = np.nonzero(mask.any(axis=1))[0]
    if not len(rows):
        return {}
    top, bot = int(rows.min()), int(rows.max())
    h = bot - top + 1
    widths = []
    for frac in (0.02, 0.05, 0.10):
        r = min(bot, top + max(1, int(round(h * frac))))
        xs = np.nonzero(mask[r])[0]
        widths.append(round(float(len(xs)) / mask.shape[1], 4) if len(xs) else 0.0)
    maxw = max((mask[r].sum() for r in range(top, bot + 1)), default=0)
    return {'width_frac_at_2_5_10pct_below_top': widths,
            'top_row_width_over_max_row_width': round(float(widths[0] / max(1, maxw / mask.shape[1])), 4)}


def main():
    out = {}
    for style, spec in STYLES.items():
        d = RUN / style
        ref_dir = d / 'refs'
        images, labels, report = [], [], {}
        for key, render, label in spec['cols']:
            ref_path = ref_dir / f'{key}.png'
            cells = []
            if ref_path.exists():
                cells.append(Image.open(ref_path))
            else:
                cells.append(None)
            cells.append(Image.open(d / render))
            images.append(cells)
            labels.append(label)

        sheet_w = CELL_W * len(images)
        sheet = Image.new('RGB', (sheet_w, CELL_H * 2 + 46), (255, 255, 255))
        draw = ImageDraw.Draw(sheet)
        try:
            f = ImageFont.truetype(FONT, 20)
            fs = ImageFont.truetype(FONT, 17)
        except Exception:
            f = fs = ImageFont.load_default()

        for i, (cells, label) in enumerate(zip(images, labels)):
            x0 = i * CELL_W
            masks = []
            for row, im in enumerate(cells):
                if im is None:
                    continue
                canvas, m = prepare(im)
                sheet.paste(canvas, (x0, row * CELL_H))
                masks.append(m)
            if len(masks) == 2:
                report[label] = {'iou_width_normalised': iou(masks[0], masks[1])}
            elif len(masks) == 1:
                report[label] = {'cell_only': True}
            draw.text((x0 + 12, CELL_H * 2 + 8), label[:64], fill=(20, 20, 20), font=fs)
            draw.line([(x0, 0), (x0, CELL_H * 2)], fill=(225, 225, 225), width=2)

        draw.text((12, 10), f'{style}: reference (top) vs Hunyuan3D-2mv gray model (bottom)',
                  fill=(10, 10, 10), font=f)
        # face-detail strip: same relative crop of the head bbox for ref and model
        def face_crop(path):
            img = Image.open(path)
            m = content_mask(img)
            ys, xs = np.nonzero(m)
            bb = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
            w, h = bb[2] - bb[0], bb[3] - bb[1]
            sub = (bb[0] + int(w * 0.14), bb[1] + int(h * 0.13),
                   bb[0] + int(w * 0.86), bb[1] + int(h * 0.63))
            rgba = img.convert('RGBA')
            flat = Image.new('RGB', rgba.size, (255, 255, 255))
            flat.paste(rgba, mask=rgba.split()[3])
            c = flat.crop(sub)
            sc = 520 / c.width
            return c.resize((520, max(1, round(c.height * sc))), Image.LANCZOS)

        a, b = face_crop(ref_dir / 'front.png'), face_crop(d / 'full_p0.png')
        hh = max(a.height, b.height)
        strip = Image.new('RGB', (520 * 2 + 24, hh + 34), (255, 255, 255))
        strip.paste(a, (0, 30))
        strip.paste(b, (544, 30))
        ds = ImageDraw.Draw(strip)
        ds.text((6, 6), 'face detail: reference', fill=(10, 10, 10), font=fs)
        ds.text((550, 6), 'face detail: 2mv gray model', fill=(10, 10, 10), font=fs)
        strip.save(d / f'face_detail_{style}.png', 'PNG')
        report['face_detail'] = str((d / f'face_detail_{style}.png').relative_to(ROOT))
        # explicit mirror check: oblique reference vs the mirrored-azimuth render
        ref_ob = prepare(Image.open(ref_dir / 'oblique.png'))[1]
        mir_ob = prepare(Image.open(d / spec['mirror_render']))[1]
        report['oblique_iou'] = {
            'same_direction_as_reference (model az-{:d})'.format(spec['oblique']):
                report.get([k for k in report if k.startswith('ref 9a37') or k.startswith('ref 6fbc')][0],
                           {}).get('iou_width_normalised'),
            'opposite_direction (model az+{:d})'.format(spec['oblique']): iou(ref_ob, mir_ob),
        }
        # mirror test on the front view: a mirrored model matches the mirrored reference better
        ref_front = prepare(Image.open(ref_dir / 'front.png'))[1]
        mod_front = prepare(Image.open(d / 'full_p0.png'))[1]
        report['front_mirror_test'] = {
            'ref_vs_model': iou(ref_front, mod_front),
            'mirrored_ref_vs_model': iou(ref_front[:, ::-1], mod_front),
            'verdict': 'inconclusive (silhouette IoU is not a reliable direction test)',
        }
        report['crown'] = {'model_front': crown_flatness(mod_front),
                           'model_side': crown_flatness(prepare(Image.open(d / 'full_m90.png'))[1])}
        out_path = d / f'compare_{style}.png'
        sheet.save(out_path, 'PNG')
        out[style] = {'sheet': str(out_path.relative_to(ROOT)), 'iou': report}
        print('SHEET_OK ' + json.dumps({style: out[style]}))

    (RUN / 'compare-report.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()

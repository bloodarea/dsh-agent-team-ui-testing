"""Build the anime-face overlay images (50% overlay, contour, flicker gif, 4-panel)."""
import json
from pathlib import Path
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
RUN = ROOT / 'tests/acceptance/runs/v9-r5-projection-v1'
REF = ROOT / 'docs/internal/blender-agent/v9-input/crops/character_face.png'


def fg_mask(rgb):
    corners = np.concatenate([rgb[:8, :8].reshape(-1, 3), rgb[:8, -8:].reshape(-1, 3),
                              rgb[-8:, :8].reshape(-1, 3), rgb[-8:, -8:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)
    d = np.abs(rgb.astype(float) - bg).max(axis=2)
    return d > 12


def main():
    orig = np.array(Image.open(RUN / 'orig_front.png').convert('RGBA')).astype(np.float32)
    ref = Image.open(REF).convert('RGB').resize((720, 1080))
    ref_a = np.array(ref).astype(np.float32)

    a = orig[..., 3:4] / 255.0
    base = np.ones((1080, 720, 3), np.float32) * 245.0
    comp = orig[..., :3] * a + base * (1 - a)          # render over light grey

    ov = (0.5 * comp + 0.5 * ref_a).clip(0, 255).astype(np.uint8)
    Image.fromarray(ov).save(RUN / 'overlay_50.png')

    # contour + bbox error
    rm = orig[..., 3] > 128
    fm = fg_mask(ref_a)

    def bbox(m):
        ys, xs = np.nonzero(m)
        return [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]

    rb, fb = bbox(rm), bbox(fm)
    inter = (rm & fm).sum()
    union = (rm | fm).sum()
    iou = float(inter) / float(union)

    cv = np.array(Image.open(RUN / 'orig_front.png').convert('RGBA')).astype(np.uint8)
    canvas = np.ones((1080, 720, 3), np.uint8) * 245
    canvas[rm] = cv[..., :3][rm]
    # reference contour
    edge_f = fm ^ np.roll(fm, 1, 0) | (fm ^ np.roll(fm, 1, 1))
    canvas[edge_f] = [0, 180, 255]
    # render contour
    edge_r = rm ^ np.roll(rm, 1, 0) | (rm ^ np.roll(rm, 1, 1))
    canvas[edge_r] = [255, 40, 40]
    Image.fromarray(canvas).save(RUN / 'contour.png')

    # flicker gif: render / overlay / reference
    frames = [Image.fromarray((np.where(a > 0.5, orig[..., :3], base)).astype(np.uint8)),
              Image.fromarray(ov),
              ref.copy()]
    frames[0].save(RUN / 'flicker.gif', save_all=True, append_images=frames[1:], duration=450, loop=0)

    stat = {'bboxRender': rb, 'bboxRef': fb, 'iou': round(iou, 4),
            'renderArea': int(rm.sum()), 'refArea': int(fm.sum()),
            'sizeRatioW': round((rb[2] - rb[0]) / max(1, (fb[2] - fb[0])), 3),
            'sizeRatioH': round((rb[3] - rb[1]) / max(1, (fb[3] - fb[1])), 3),
            'keypointError': 'not_done: no automatic landmark detector run'}
    (RUN / 'overlay-stats.json').write_text(json.dumps(stat, ensure_ascii=False, indent=2),
                                             encoding='utf-8')
    print('OVERLAY_OK', stat)


if __name__ == '__main__':
    main()

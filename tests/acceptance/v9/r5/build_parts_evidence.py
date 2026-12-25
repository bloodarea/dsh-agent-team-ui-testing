"""Compose the 5-panel parts-experiment sheets + evidence JSONs."""
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials'
REFDIR = ROOT / 'docs/internal/blender-agent/v9-input'
SAMPLES = ROOT / 'tests/acceptance/runs/v9-r5-material-samples-v1'

RUNS = {'realistic': ROOT / 'tests/acceptance/runs/v9-r5-parts-realistic-v1',
        'anime': ROOT / 'tests/acceptance/runs/v9-r5-parts-anime-v1'}


def save_crop(src, box, dst, max_h=None):
    im = Image.open(src).convert('RGB')
    im = im.crop(box)
    if max_h and im.height > max_h:
        im = im.resize((round(im.width * max_h / im.height), max_h))
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst)
    return dst


def panel(paths, labels, out, h=760):
    ims = []
    for p in paths:
        im = Image.open(p).convert('RGBA')
        bg = Image.new('RGBA', im.size, (245, 245, 245, 255))
        im = Image.alpha_composite(bg, im).convert('RGB')
        ims.append(im.resize((round(im.width * h / im.height), h)))
    w = sum(i.width for i in ims) + 12 * (len(ims) - 1)
    cv = Image.new('RGB', (w, h), (245, 245, 245))
    x = 0
    for i in ims:
        cv.paste(i, (x, 0))
        x += i.width + 12
    cv.save(out)
    return str(out.relative_to(ROOT))


def main():
    out_ev = {}
    # --- reference crops
    rc = RUNS['realistic'] / 'refs'
    ref_face = save_crop(REFDIR / 'real.png', (0, 270, 478, 941), rc / 'ref_face.png')
    save_crop(REFDIR / 'side.png', (0, 0, 310, 480), rc / 'ref_side_face.png')
    ac = RUNS['anime'] / 'refs'
    ref_anime_face = save_crop(REFDIR / 'crops/character_face.png', (0, 0, 781, 1075),
                               ac / 'ref_face.png', 900)

    for t in ('realistic', 'anime'):
        run = RUNS[t]
        reps = json.loads((run / 'parts-report.json').read_text(encoding='utf-8'))
        ref = ref_face if t == 'realistic' else ref_anime_face
        old_col = SAMPLES / t / 'fixed_face_closeup.png'
        part = run / 'renders' / ('part_glasses_front.png' if t == 'realistic' else 'part_ornament_front.png')
        asm = run / 'renders' / 'assembled_closeup_front.png'
        full = run / 'renders' / 'assembled_full_front.png'
        sp = panel([ref, old_col, part, asm, full], None, run / 'five_panel.png')
        out_ev[t] = {'report': reps, 'fivePanel': sp,
                     'multiView': [str((run / 'renders' / f).relative_to(ROOT)) for f in
                                   ('assembled_closeup_45.png', 'assembled_closeup_side.png')],
                     'reference': str(ref.relative_to(ROOT)),
                     'oldModelCloseup': str(old_col.relative_to(ROOT))}
    ev = {'schema': 'v9_r5_parts_experiment.v1',
          'note': ('拆件最小实验：A 写实=头部独立件+参数化眼镜；B 二次元=程序化花饰+蝴蝶结。'
                   '每个实验五格：原始参考 / 旧模型局部特写 / 独立新部件 / 装配后特写 / 装配后全身。本轮不评分。'),
          'experiments': out_ev}
    (EV / 'parts-experiment-realistic.json').write_text(
        json.dumps(ev['experiments']['realistic'], ensure_ascii=False, indent=2), encoding='utf-8')
    (EV / 'parts-experiment-anime.json').write_text(
        json.dumps(ev['experiments']['anime'], ensure_ascii=False, indent=2), encoding='utf-8')
    print('PARTS_EVIDENCE_OK')


if __name__ == '__main__':
    main()

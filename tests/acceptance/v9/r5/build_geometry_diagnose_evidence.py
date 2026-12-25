"""Compose geometry-diagnose comparison sheets and write geometry-diagnose.json."""
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
RUN = ROOT / 'tests/acceptance/runs/v9-r5-geometry-diagnose-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials'
REF = ROOT / 'docs/internal/blender-agent/v9-input'

REFS = {
    'realistic': {'face_closeup': REF / 'face.png', '45deg': REF / 'front.png',
                  'side': REF / 'side.png', 'back': REF / 'back.png'},
    'anime': {'face_closeup': REF / 'crops/character_face.png', '45deg': REF / 'crops/character_front.png',
              'side': REF / 'crops/character_side.png', 'back': REF / 'crops/character_back.png'},
}
VIEWS = ('face_closeup', '45deg', 'side', 'back')
BEST = 'C_1e-06'


def load_rgb(p, h):
    im = Image.open(p).convert('RGBA')
    bg = Image.new('RGBA', im.size, (245, 245, 245, 255))
    im = Image.alpha_composite(bg, im).convert('RGB')
    w = round(im.width * h / im.height)
    return im.resize((w, h))


def sheet(paths, out, h=760):
    ims = [load_rgb(p, h) for p in paths]
    w = sum(i.width for i in ims) + 12 * (len(ims) - 1)
    cv = Image.new('RGB', (w, h), (245, 245, 245))
    x = 0
    for i in ims:
        cv.paste(i, (x, 0))
        x += i.width + 12
    cv.save(out)
    return out


def main():
    ev = {'schema': 'v9_r5_geometry_diagnose.v1',
          'note': 'A=import, B=shade smooth, C=boundary-vtx weld(1e-6/1e-5/1e-4)+recalc normals+smooth (UV kept)',
          'targets': {}}
    for t in ('realistic', 'anime'):
        d = RUN / t
        st = json.loads((d / 'geometry-stats.json').read_text(encoding='utf-8'))
        sheets = {}
        for v in VIEWS:
            s = sheet([REFS[t][v], d / f'A_gray_{v}.png', d / f'B_gray_{v}.png',
                       d / f'{BEST}_gray_{v}.png', d / f'basecolor_{v}.png'],
                      d / f'compare_{v}.png')
            sheets[v] = str(s.relative_to(ROOT))
        ev['targets'][t] = {
            'glb': str((ROOT / 'tests/acceptance/evidence/v9/bodies/r3').joinpath(
                f'{t}-paint/textured.glb').relative_to(ROOT)),
            'glbAttributes': st['glbAttributes'],
            'hasNormalInGlb': 'NORMAL' in st['glbAttributes'],
            'versions': {k: st[k] for k in ('A', 'B', 'C_1e-06', 'C_1e-05', 'C_0.0001')},
            'best': BEST,
            'sheets': sheets,
            'renders': st['renders'],
        }
    ev['bestReason'] = ('C(1e-6)：连通域 300→1 (realistic) / 2610→8 (anime)，边界边 9126→0 / 27848→6，'
                        '非流形边同数归零；顶点 24748→19996 / 36309→19526（重合接缝点合并），面数不变/少 2 面；'
                        'UV 层保留、loops 基本不变；法线已重算 + 全平滑。A 是分离壳 (glb 无 NORMAL)。')
    (EV / 'geometry-diagnose.json').write_text(json.dumps(ev, ensure_ascii=False, indent=2),
                                                encoding='utf-8')
    print('GEOMETRY_EVIDENCE_OK')


if __name__ == '__main__':
    main()

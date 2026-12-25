"""Compose side-by-side inspection sheets and write target-inspect.json."""
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
RUN = ROOT / 'tests/acceptance/runs/v9-r5-target-inspect-v1'
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials'
REF = ROOT / 'docs/internal/blender-agent/v9-input'

REFS = {
    'realistic': {'front': REF / 'front.png', 'face': REF / 'face.png'},
    'anime': {'front': REF / 'crops/character_front.png', 'face': REF / 'crops/character_face.png'},
}


def load_rgb(p, h):
    im = Image.open(p).convert('RGBA')
    bg = Image.new('RGBA', im.size, (245, 245, 245, 255))
    im = Image.alpha_composite(bg, im).convert('RGB')
    w = round(im.width * h / im.height)
    return im.resize((w, h))


def sheet(paths, out, h=820):
    ims = [load_rgb(p, h) for p in paths]
    w = sum(i.width for i in ims) + 12 * (len(ims) - 1)
    cv = Image.new('RGB', (w, h), (245, 245, 245))
    x = 0
    for i in ims:
        cv.paste(i, (x, 0))
        x += i.width + 12
    cv.save(out)
    return out.name


def main():
    EV.mkdir(parents=True, exist_ok=True)
    ev = {'schema': 'v9_r5_target_inspect.v1',
          'note': 'R5 target inspection (painted GLB from R3 AI paint); 5 views x 3 render modes; no material layering',
          'references': {k: {kk: str(vv.relative_to(ROOT)) for kk, vv in v.items()} for k, v in REFS.items()},
          'targets': {}}
    for t in ('realistic', 'anime'):
        d = RUN / t
        st = json.loads((d / 'stats.json').read_text(encoding='utf-8'))
        r = lambda v, m: str((d / f'{v}_{m}.png').relative_to(ROOT))
        sheets = {
            'front': sheet([REFS[t]['front'], d / 'front_textured.png', d / 'front_gray.png',
                            d / 'front_basecolor.png'], d / 'compare_front.png'),
            'face': sheet([REFS[t]['face'], d / 'face_closeup_textured.png',
                           d / 'face_closeup_gray.png'], d / 'compare_face.png'),
            'views': sheet([d / '45deg_textured.png', d / 'side_textured.png',
                            d / 'back_textured.png'], d / 'compare_views.png'),
        }
        ev['targets'][t] = {
            'glb': st['glb'], 'meshObjects': st['meshObjects'], 'vertices': st['vertices'],
            'faces': st['faces'], 'uv': st['uv'], 'images': st['images'],
            'materials': st['materials'], 'normals': st['normals'],
            'connectedComponents': st['connectedComponents'], 'bounds': st['bounds'],
            'renders': st['renders'],
            'compareSheets': {k: str((d / v).relative_to(ROOT)) for k, v in sheets.items()},
            'references': ev['references'][t],
        }
    (EV / 'target-inspect.json').write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
    print('TARGET_INSPECT_EVIDENCE_OK')


if __name__ == '__main__':
    main()

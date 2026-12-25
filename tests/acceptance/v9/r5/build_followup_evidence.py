"""Assemble R5 follow-up evidence: real memory bake, cloth mask attempt, outline pass."""
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials'


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8'))


def main():
    # 1) memory bake
    st = load(ROOT / 'tests/acceptance/runs/v9-r5-memory-bake-v3/bake-status.json')
    rep = load(ROOT / 'tests/acceptance/runs/v9-r5-memory-bake-v3/memory_bake.report.json')
    mb = {
        'schema': 'v9_r5_memory_bake.v1',
        'sourceGlb': 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb',
        'bake': {'engine': 'CYCLES', 'bakeType': 'DIFFUSE', 'passFilter': ['COLOR'],
                 'size': st['size'], 'seconds': st['seconds'], 'target': 'bpy.data.images.new (in memory, not saved)'},
        'note': ('glTF 材质的 Base Color 走 Mix(baseColorFactor) 节点时 DIFFUSE/COLOR bake 全 0（已实测）；'
                 '本轮改用同一 Image_0 纹理的干净 Principled 材质做 bake（bakeMaterialApplied 记录）；'
                 'bake 结果像素直接存 .npy 后走 texture_content_report.analyze_memory。'),
        'bakeMaterialApplied': st['bakeMaterialApplied'],
        'verdict': rep['verdict'], 'classification': rep['classification'],
        'lumaMean': st['lumaMean'], 'lumaP99': st['lumaP99'],
        'npy': str((ROOT / 'tests/acceptance/runs/v9-r5-memory-bake-v3' / st['npy']).relative_to(ROOT)),
    }
    (EV / 'r5-memory-bake.json').write_text(json.dumps(mb, ensure_ascii=False, indent=2), encoding='utf-8')

    # 2) mask attempt
    mr = load(ROOT / 'tests/acceptance/runs/v9-r5-realistic-masked-v2/mask-report.json')
    probe = load(EV / 'realistic-mask-probe.json')
    mask = {'schema': 'v9_r5_realistic_mask_attempt.v1', **mr,
            'distanceHistogram': probe,
            'result': 'masked Body 顶点后 body-cloth BVH 重叠对 7472 -> 0；已重渲 neutral/target front',
            'limits': ['遮罩面积大：删了 33920/98389 顶点（34.5%）；未逐张目视确认遮罩区边界是否露出破洞/接缝。']}
    (EV / 'realistic-mask-attempt.json').write_text(json.dumps(mask, ensure_ascii=False, indent=2),
                                                     encoding='utf-8')
    rm = load(EV / 'realistic-materials.json')
    rm['maskAttempt'] = {'thresholdM': mr['thresholdM'], 'vertsRemoved': mr['bodyVertsRemoved'],
                         'pairsBefore': mr['bvhPairsBefore'], 'pairsAfter': mr['bvhPairsAfter'],
                         'renders': mr['renders'],
                         'file': 'realistic-mask-attempt.json'}
    (EV / 'realistic-materials.json').write_text(json.dumps(rm, ensure_ascii=False, indent=2),
                                                  encoding='utf-8')

    # 3) outline
    ol = load(ROOT / 'tests/acceptance/runs/v9-r5-anime-stylized-v2/outline-report.json')
    a = np.array(Image.open(ROOT / 'tests/acceptance/runs/v9-r5-anime-stylized-v1/stylized_front.png').convert('RGBA')).astype(int)
    b = np.array(Image.open(ROOT / 'tests/acceptance/runs/v9-r5-anime-stylized-v2/stylized_outline_front.png').convert('RGBA')).astype(int)
    new_px = int(((b[..., 3] > 128) & ~(a[..., 3] > 128)).sum())
    dark_new = int((b[..., :3][(b[..., 3] > 128) & ~(a[..., 3] > 128)].max(axis=1) < 40).sum()) if new_px else 0
    out = {
        'schema': 'v9_r5_anime_outline.v1',
        'method': ol['method'],
        'outlineObjects': ol['outlineObjects'],
        'renders': ol['renders'],
        'pixelEvidence': {'alphaNewPixels': new_px, 'darkAmongNew': dark_new,
                          'darkPixelsBefore': int(((a[..., :3].max(axis=2) < 40) & (a[..., 3] > 128)).sum()),
                          'darkPixelsAfter': int(((b[..., :3].max(axis=2) < 40) & (b[..., 3] > 128)).sum())},
    }
    pal = load(EV / 'anime-stylized-outline-palette.json')
    out['paletteCompareAfterOutline'] = {
        'file': 'anime-stylized-outline-palette.json',
        'meanNearestDistanceRGB': pal['meanNearestDistanceRGB'],
        'dominantHueDiffDeg': pal['dominantHueDiffDeg'],
    }
    (EV / 'anime-stylized-outline.json').write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                                    encoding='utf-8')
    an = load(EV / 'anime-stylized.json')
    an['outline'] = {
        'file': 'anime-stylized-outline.json',
        'method': ol['method'], 'outlineObjects': ol['outlineObjects'],
        'renders': ol['renders'],
        'paletteMeanNearestDistanceRGB': pal['meanNearestDistanceRGB'],
        'paletteHueDiffDeg': pal['dominantHueDiffDeg'],
        'note': 'inverted hull 描边已实现（Solidify flip normals + black emission + backface culling）；色板 meanDist 40.0 -> 36.6, hueDiff 13.2 -> 12.5',
    }
    an['lineArtComparison'] = ('OUTLINE IMPLEMENTED via inverted hull (see outline field); '
                               'not a comparison with reference line-art beyond palette distance')
    (EV / 'anime-stylized.json').write_text(json.dumps(an, ensure_ascii=False, indent=2),
                                            encoding='utf-8')
    print('FOLLOWUP_EVIDENCE_OK', mb['verdict'], mask['bvhPairsAfter'], new_px, dark_new)


if __name__ == '__main__':
    main()

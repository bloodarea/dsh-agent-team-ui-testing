"""Assemble step-2 evidence: anime C components, identity diagnosis, material samples."""
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
EV = ROOT / 'tests/acceptance/evidence/v9/r5-materials'
RUN = ROOT / 'tests/acceptance/runs/v9-r5-material-samples-v1'
CRUN = ROOT / 'tests/acceptance/runs/v9-r5-anime-c-components-v1'


def sheet(paths, out, h=760):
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
    # 1) anime C components (copy summary)
    comp = json.loads((CRUN / 'components.json').read_text(encoding='utf-8'))
    clean = json.loads((CRUN / 'clean-report.json').read_text(encoding='utf-8'))
    (EV / 'anime-c-components.json').write_text(json.dumps(
        {'schema': 'v9_r5_anime_c_components.v1',
         'components': comp['components'], 'boundaryEdgeCoords': comp['boundaryEdgeCoords'],
         'uvCornerCheck': comp['uvCornerCheck'], 'clean': clean},
        ensure_ascii=False, indent=2), encoding='utf-8')

    # 2) identity diagnosis (visual, qualitative)
    ident = {
        'schema': 'v9_r5_identity_diagnosis.v1',
        'basis': 'compare_face_closeup / compare_side / compare_back (geometry-diagnose run) 并排目视',
        'note': '结论为目视定性；程序化只做分区/统计，未做逐特征像素对照',
        'realistic': [
            {'feature': '眼镜', 'verdict': 'texture_misalignment 为主',
             'detail': 'C 灰模仍能看到镜框/镜片块面（几何在）；textured 版镜框扭歪、镜片斑驳 → 贴图错位'},
            {'feature': '眼/口', 'verdict': 'both (几何简化 + 贴图错位)',
             'detail': '灰模只有大块面（无眼睑/唇线）；textured 版五官糊成斑块'},
            {'feature': '发际线', 'verdict': 'texture_misalignment',
             'detail': 'compare_side：侧发上出现浅灰矩形补丁（basecolor 版可见）；灰模轮廓连续无几何缺口'},
        ],
        'anime': [
            {'feature': '眼', 'verdict': 'both',
             'detail': '灰模眼窝成窄缝（几何简化）；textured 版眼与睫被抹平'},
            {'feature': '嘴', 'verdict': 'both', 'detail': '灰模嘴只是一个凹槽；textured 版口型糊'},
            {'feature': '发饰', 'verdict': 'geometry_ok_texture_ok',
             'detail': '灰模有侧发饰大块（几何在），textured 版花饰可辨但斑驳'},
            {'feature': '后发', 'verdict': 'geometry_ok + stray fragments',
             'detail': 'compare_back：灰模有后发大片，但旁边有悬空碎块（已按 C 清理删除 7 个碎块）'},
        ],
        'summaryCounts': {
            'realistic': {'texture_misalignment': 3, 'geometry_missing': 0, 'both': 1},
            'anime': {'texture_misalignment': 0, 'geometry_missing': 0, 'both': 2, 'ok': 2},
            'text': '写实 3 项主因都是贴图错位（几何大多在）；二次元眼/嘴是几何简化+贴图糊，发饰/后发几何存在（后发多出悬空碎块，已删）。'},
    }
    (EV / 'identity-diagnosis.json').write_text(json.dumps(ident, ensure_ascii=False, indent=2),
                                                 encoding='utf-8')

    # 3) material samples sheets
    st = json.loads((RUN / 'all-stats.json').read_text(encoding='utf-8'))
    ev = {'schema': 'v9_r5_material_samples.v1', 'targets': {}}
    for t in ('realistic', 'anime'):
        d = RUN / t
        sh = {}
        for v in ('front', '45deg', 'face_closeup'):
            sh[v] = sheet([d / f'original_{v}.png', d / f'fixed_{v}.png', d / f'material_{v}.png'],
                          d / f'compare_{v}.png')
        ev['targets'][t] = dict(st[t], sheets=sh)
    ev['note'] = ('材质版：realistic 皮肤/针织/牛仔 用固定 PBR 基色（0.72,0.60,0.57 / 0.33,0.13,0.14 / 0.09,0.09,0.10）；'
                  'anime 眼睛/头发/裙装 用 3 段 toon ramp（同 v1 的 Diffuse→ShaderToRGB→ColorRamp→Emission）；'
                  '分区按贴图采样色规则近似，不是人工标注。')
    (EV / 'material-samples.json').write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
    print('FOLLOWUP2_EVIDENCE_OK')


if __name__ == '__main__':
    main()

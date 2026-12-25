"""Record the second independent skill replay and refresh R8-07 evidence hashes.

Status of the task itself does not change: G1/G4 remain open blocking, so
R8-07 remains in progress / not passed. Only the already-passing skill metric
is promoted with new independent evidence.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
EV = ROOT / 'tests/acceptance/evidence/v9/r8/r8-07'
SELECTED = [
    'tests/acceptance/v9/r8/r8_03_baseline.py',
    'tests/acceptance/v9/r8/r8_03_probe.py',
    'tests/acceptance/v9/r8/r8_03_run.py',
    'tests/acceptance/v9/r8/r8_03_diagnosis.py',
    'tests/acceptance/v9/r8/r8_03_actual_diagnosis.py',
    'tests/acceptance/v9/r8/r8_03_reproject.py',
    'tests/acceptance/v9/r8/r8_03_repair.py',
    'tests/acceptance/v9/r8/r8_03_channels_blender.py',
    'tests/acceptance/v9/r8/r8_03_channels.py',
    'tests/acceptance/v9/r8/r8_03_region_probe.py',
    'docs/internal/blender-agent/v9-r8-texture-diagnosis.md',
]


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read(name):
    return json.loads((EV / name).read_text(encoding='utf-8'))


def write(name, value):
    (EV / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n',
                           encoding='utf-8')


def main():
    files = [{'path': rel, 'sha256': sha(ROOT / rel)} for rel in SELECTED]
    selected = {'id': 'R8-03-texture-rootcause-diagnostic',
                'kind': 'Workflow + Offline Tool', 'files': files}
    write('selected-item.json', selected)

    metrics = read('seven-metrics.json')
    metrics['selectedItem'] = {'id': selected['id'], 'kind': selected['kind'], 'files': files}
    by_index = {m['index']: m for m in metrics['metrics']}
    by_index[2].update({
        'status': 'pass',
        'basis': '第二轮独立复验（r8-skill-repro，仅读当前文档+磁盘，未读作者复验输出/未读 olds）从全新 DSH_R8_WORK 按修订文档照抄 9 条命令，全 exit0，无需 launcher/目录联结/改脚本。读数吻合：baseline 18028/145/87；selftest 9/9；actual_diagnosis ROI MAE 1.387714、control 2.992389、contrast 19.104973、matid 0、clay 20.784609；reproject changedAtlasPixels 858394；fresh repair→channels 四路 allPassed 14/14；region_probe leftCheek 178.27→184.05、chin 183.62→185.62、upperNeck 158.55→167.05、右颊/唇控制不变。首轮 a–e 的 WORK 硬编码、real-probe 固定目录、channels 输出目录、selftest --out 覆盖风险、ROI 数字无命令出处已由修订命令/脚本与缺失/EXR 字节边界说明解决；PNG 像素/.npy/GLB/数值一致，字节差异符合文档。见 skill-repro2-REPORT.md（报告对 baseline 是否 mkdir 的描述已由作者 §6 划正）。',
        'evidence': ['r8/r8-07/skill-repro2-REPORT.md',
                     'r8/r8-07/skill-repro2-output-sha256.txt',
                     'r8/r8-03/review.md']})
    by_index[3]['evidence'].append('r8/r8-07/skill-repro2-REPORT.md')
    by_index[4]['evidence'].append('r8/r8-07/skill-repro2-output-sha256.txt')
    by_index[6].update({
        'basis': 'R8-07 文档/入口修改后复跑 R7 轻量回归 rework-regression-20261222-1830.json 16/16 pass exit0；此前 R8-06 结构 183/183、最终14图回归通过、R8-05 24/24图与 R7-03 门禁 10/10 保持；新隔离复验的 probe/repair/channels/region 9 步全 exit0；未见新增严重回归。R8-01 是既有未达成项，不是本轮回归。'
    })
    by_index[7]['evidence'].append('r8/r8-07/skill-repro2-REPORT.md')
    metrics['summary'] = {'pass': 6, 'partial': 0, 'fail': 1, 'total': 7,
                          'verdict': 'NOT_PASSED: 6 pass / 0 partial / 1 fail; Skill 有效性经第二轮独立复验已 pass，但能力缺口闭环仍 fail（G1/G4 open）。'}
    metrics['notClaimed'] = ('未声称 R8-07 通过：修订文档只令 Skill 有效性指标 pass；阻断性缺口 G1 整身可动画拓扑与 G4 K-03 仍 open。'
                             ' R8-01 未通过阻塞 R9；R8-06 已完成但保留具名 open 缺陷。')
    write('seven-metrics.json', metrics)

    gaps = read('gap-ledger.json')
    g1 = next(g for g in gaps['gaps'] if g['id'] == 'R8-G1')
    g1['title'] = '整身可动画四边面拓扑仍未完成（已取得CC0候选模板但未拟合；QF失败；R9绑定阻塞）'
    g1['reproArtifact'] = ('tests/acceptance/evidence/v9/r8/r8-01/NOTES.md + table.md + summary.json + '
                           'template-probe/README.md（历史同机位/模板初检；写实8/8全件、二次元6/7、SKIN超时）')
    g1['rootCause'] = ('R7 源为多壳/重叠/极碎的 Tripo 面片，QuadriFlow 要求的闭合流形法线一致无法满足；Decimate fallback 四边面率低且无解剖边流。'
                       '后续已从 Blender 官方取得 Human Base Meshes v1.4.1：Body Female - Realistic 为 CC0、10,582V/10,590F（99.8111% quad）、'
                       '单连通闭合、价4=10106/5=244；但尚未对 R7 肩肘拟合、投射、双向距离或形变验收，未知覆盖/比例是否合格。')
    g1['solution'] = ('有限局部能力（二次元鞋 QF 100% quad 3,068F、写实颈局部环216V/192F 100% quad）均不升格整身。'
                      '现路线是合法 CC0 模板先单侧肩—肘粗配准与拟合可行性，成功才续做；失败则停并保留 open。不得再用手工局部或候选模板签发 R9。')
    g1['retest']['readings'].update({
        'templateSource': 'Human Base Meshes v1.4.1 official blender.org; collection asset_data license=CC0; zip SHA256 811f43ac...b3515',
        'templateFemaleRealistic': '10582V/10590F, 10570 quads, 1 component, 21170 edges all 2-face, boundary0, valence3/4/5/>5=232/10106/244/0',
        'fittedToR7': False,
        'fittedValidation': 'not run: no R7 projection/distance/contour/flip/clothing edge-flow acceptance yet',
        'r8Status': 'R8-01 未通过，R9 阻塞'
    })
    g1['residual'] = 'G1 仍 open_blocking：模板仅候选，未拟合；R8-01判未通过，不得签发R9。'
    write('gap-ledger.json', gaps)

    summary = ('# R8-07 精修 / 拓扑 / 烘焙能力升级 — 实测结项（未通过）\n\n'
               '- 本轮阻断性缺口台账 6 条：3 closed、1 closed_not_adopted、2 open_blocking（R8-G1 整身可动画拓扑，R8-G4 K-03 局部笔刷修复）。没有做到 100% 闭环。\n'
               '- 选中能力：R8-03 贴图/材质根因诊断流程（r8_03_probe.py + r8_03_diagnosis.py + v9-r8-texture-diagnosis.md），现已含 baseline/actual_diagnosis/reproject/repair/channels/region_probe 的隔离 9 步重放。\n'
               '- 七指标：**6 pass / 0 partial / 1 fail**。工具有效性/实际收益/复用/回归/可追溯 pass；Skill 有效性经第二轮独立复验 pass（独立执行者只读当前文档+磁盘，在全新 `DSH_R8_WORK` 从零照跑 9 条命令全 exit0、无 launcher/目录联结/改脚本；数值、四路 14/14 与修复读数吻合；`skill-repro2-REPORT.md`）；能力缺口闭环 fail（G1/G4 open）。\n'
               '- 回归：R8-07 文档/入口修改后重新跑 R7 轻量回归 `rework-regression-20261222-1830.json` **16/16 pass exit0**；此前 R8-06 结构校验 183/183、正式 14 图回归通过；R8-05 门禁 10/10。未见新增严重回归。\n'
               '- 新取得的模板：Blender 官方 Human Base Meshes v1.4.1 女性写实身体 base cage 10,582V/10,590F、99.8111% quads、单连通闭合；只做初检，**尚未拟合到 R7、不是 R8-01 通过证据**。R8-01 仍未通过并阻塞 R9。\n'
               '- 结论：R8-07 仍未通过（仅能力缺口闭环 fail）；不冒充用户验收。gap-ledger.json / seven-metrics.json / skill-repro2-REPORT.md 见本目录。\n')
    (EV / 'summary.md').write_text(summary, encoding='utf-8')

    names = sorted(p.name for p in EV.iterdir() if p.is_file() and p.name != 'SHA256SUMS.txt')
    (EV / 'SHA256SUMS.txt').write_text(
        '\n'.join(f'{sha(EV / name)}  {name}' for name in names) + '\n', encoding='utf-8')
    print('R8-07 updated: selected files=%d, SHA list=%d, metrics=6 pass/1 fail' %
          (len(files), len(names)))


if __name__ == '__main__':
    main()

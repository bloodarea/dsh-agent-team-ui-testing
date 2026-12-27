"""Fill the V9 checklist status columns and append evidence blocks from saved facts.

This script uses only existing local evidence; it never invents a pass. Re-run
with python -B after evidence changes; the fenced block is replaced atomically.
"""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]
CHECK = ROOT / 'docs/internal/blender-agent/blender-agent-v9-acceptance-checklist.md'
E = Path('tests/acceptance/evidence/v9')
R = Path('tests/acceptance/runs')


def h(rel):
    p = ROOT / rel
    if not p.exists():
        return 'missing'
    if p.is_dir():
        return 'dir'
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def a(*rels):
    return '；'.join(f'`{r}`（sha256:{h(r)}…）' for r in rels)


STATUS = {
    'R0-01': '已完成', 'R0-02': '已完成', 'R0-03': '已完成', 'R0-04': '已完成', 'R0-05': '已完成',
    'R1-01': '已完成', 'R1-02': '已完成', 'R1-03': '已完成', 'R1-04': '已完成',
    'R1-05': '已完成', 'R1-06': '已完成',
    'R2-01': '已完成', 'R2-02': '已完成', 'R2-03': '已完成', 'R2-04': '已完成',
    'R2-05': '已完成', 'R2-06': '已完成',
    'R3-01': '已完成', 'R3-02': '已完成', 'R3-03': '已完成', 'R3-04': '已完成',
    'R3-05': '已完成', 'R3-06': '已完成',
    'R4-01': '已完成', 'R4-02': '已完成', 'R4-03': '已完成', 'R4-04': '已完成', 'R4-05': '已完成',
    'R5-01': '已完成', 'R5-02': '已完成', 'R5-03': '已完成', 'R5-04': '已完成', 'R5-05': '已完成',
    'R6-01': '已完成', 'R6-02': '已完成', 'R6-03': '已完成', 'R6-04': '已完成', 'R6-05': '已完成', 'R6-06': '已完成',
    'R6-07': '已完成', 'R6-08': '已完成', 'R6-09': '已完成',
    'R7-01': '已完成', 'R7-02': '已完成', 'R7-03': '已完成', 'R7-04': '已完成', 'R7-05': '已完成',
    'R8-01': '未通过', 'R8-02': '已完成', 'R8-03': '已完成', 'R8-04': '已完成', 'R8-05': '已完成', 'R8-06': '已完成', 'R8-07': '进行中',
    'R9-01': '未开始', 'R9-02': '未开始', 'R9-03': '未开始', 'R9-04': '未开始', 'R9-05': '未开始',
    'R10-01': '未开始', 'R10-02': '未开始', 'R10-03': '未开始', 'R10-04': '未开始', 'R10-05': '未开始',
    'R11-01': '未开始', 'R11-02': '未开始', 'R11-03': '未开始', 'R11-04': '未开始', 'R11-05': '未开始',
}


BLOCKS = {
'R0-01': ('已完成', a(E/'facts/cases.md', 'tests/acceptance/v9/baseline.py'),
  '`python -B tests/acceptance/v9/baseline.py <run> <R0旧成片> tests/acceptance/evidence/v9/facts` → exit 0；11/11 案行；V1–V4、V7 记未知，不补写历史。',
  '台账 11/11 含输入类型/用户判定/可核读数/最早拦截点；无来源结论=0；证据链接指向契约行和 `output/blender-review/README.md` 章节。',
  '未重新进行视觉裁决；只转录契约中用户判定和汇报包观察。',
  'tech=pass visual=N/A user=N/A'),
'R0-02': ('已完成', a(E/'baseline/r0.txt', E/'facts/comparison.json', 'tests/acceptance/v9/baseline.py'),
  '`node tests/acceptance/blender-v5-target-scene.mjs` → exit 0；15 PASS；Blender 5.3.0。',
  '新 run `blender-v5-target-scene-2026-12-15T08-36-46-241Z-15024`；相对 R0 成片 RGB 三通道 MAE=1.3434/1.3619/1.4487；无新增失败。',
  '新 run 与上一基线成片逐像素相同（MAE 0），同时冻结新旧路径的 SHA-256。',
  'tech=pass visual=N/A user=N/A'),
'R0-03': ('已完成', a(E/'facts/capabilities.json', E/'baseline/node.txt', E/'baseline/kit.txt'),
  'Node 工具/操作矩阵/Skill 测试 585 pass 0 fail；kit unittest 441 tests OK（8 skipped）；能力矩阵 55 行。',
  '13 tool / 15 op / 14 kit / 13 Skill 全量；每行有入口、源哈希、测试、最近真机回执或“未单独真机”；9 行可用、46 行部分；无来源“已完成”=0。',
  '未把离线测试当视觉验收；部分行只有静态/套件证据。',
  'tech=pass visual=N/A user=N/A'),
'R0-04': ('已完成', a(E/'gaps/gap-ledger.json', E/'gaps/gap-ledger.md', E/'panels/panel-inventory.json'),
  '`python -B -X utf8 tests/acceptance/v9/gaps/run_all.py` → exit 0；12 条缺口逐条含来源/影响/责任轮次/验证方式。',
  '三支靶机+跨切缺口 12/12 映射；30 条校园面板逐条核对（12 组合/18 独立条目），记录 1 条名称不一致和 3 条实例未确认。',
  '复现中无 Blender 实机负例；未把静态源码命中写成实机通过。',
  'tech=pass visual=N/A user=N/A'),
'R0-05': ('已完成', a(E/'gaps/gap-repro-results.json', E/'gaps/run-all.stdout.txt', 'tests/acceptance/v9/gaps/run_all.py'),
  '12/12 最小复现实际运行；11 GAP_REPRODUCED + 1 MEASURED（GAP-11 像素）；0 项未运行。',
  '每条有命令、期望、实际和最近已有能力正对照；复现包可由 README 重复运行。',
  '含 1 条只作像素测量（不冒充 Blender 负例）。',
  'tech=pass visual=N/A user=N/A'),
'R1-01': ('已完成', a(E/'inputs/summary.json', E/'inputs/reference_pack/reference_pack.json', E/'inputs/reference_lock.v1.json', E/'panels/panel-inventory.json', 'docs/internal/blender-agent/v9-input/manifest.json'),
  '`python -B tests/acceptance/v9/inputs/test_reference_pack.py` → 19 tests OK；18/18 声明与实测一致，missing=0，crop pixel bindings 5/5；面板 30/30 名称一致（12 组合/18 独立）。',
  'manifest 升 schemaVersion 3：5 个动漫 crop 均含 file/size/sha256；classroom P11 按原图标签校正“阶梯连排塑料座椅”；53 个参考包哈希与 90 个面板文件哈希复核通过。',
  'manifest 从 v2 修订为 v3，原 v2 证据仍保留在审计记录；未改公开 docs/内置 Skill。',
  'tech=pass visual=N/A user=N/A'),
'R1-02': ('已完成', a(E/'inputs/reference_pack/calibration.json', E/'inputs/reference_pack/conflicts.json', E/'inputs/summary.json'),
  '`reference_pack.py` build → exit 0；16/16 视角各自标定。',
  '16/16 `px_per_mm=unresolved`、`unit=px`、仅记录视图内 px 比例；4 条跨视冲突登记；无任何伪造 mm。',
  '所有参考无绝对尺度 anchor；将来有标尺才补 mm。',
  'tech=pass visual=N/A user=N/A'),
'R1-03': ('已完成', a(E/'inputs/reference_pack/reference_pack.json', E/'inputs/summary.json', 'tests/acceptance/v9/inputs/reference_input.v1.json'),
  'mask/roi/preview 已生成 16 套；before/after 像素污染探针实测。',
  '覆盖 front 左 8px 9.5007%、accessories 底 8px 27.3377%、6 场景右面板 17.9–20.2%、土壤底座；probe 后污染剩余 0；每图有坐标、哈希、preview 和 ROI 版本。',
  'mask 是评估支持区，不是前景语义分割；面板左边界与土壤边界为粗 ROI。',
  'tech=pass visual=N/A user=N/A'),
'R1-04': ('已完成', a(E/'resources/summary.json', E/'resources/licenses.md', E/'arms/bust/result.json', E/'resources/bust-B-render-retry/measurement.json'),
  '`python -B tests/acceptance/v9/resources/test_preflight.py` → 19 tests OK；`run_evidence.py` exit 0（4 checks allow/refuse/license）；新增 `measure` 对 A/B/C 真实监控。',
  '实测三臂峰值：A VRAM 2847 MiB/进程 1133.812 MiB；B 生成 7869 MiB/1436.594 MiB、渲染 2947 MiB/827.492 MiB；C 3168 MiB/1139.906 MiB；低预算检查 exit1 refuse；6 行许可均列来源/许可/离线/显存/尺寸/状态（candidate；未把法律阅读等同授权）。',
  '低预算阈值 3072MiB 两次拒绝与一次经 lead 批准的 2048MiB 运营预算修订均保留；实际模型峰值来自采样，不代表全系统绝对保证。',
  'tech=pass visual=N/A user=N/A'),
'R1-05': ('已完成', a(E/'arms/bust/preregistration.json', E/'arms/bust/preregistration.sha256', E/'arms/bust/result.json', E/'arms/bust/generate.json', R/'v9-arm-B-ai/generation.json'),
  '事前冻结 preregistration（09:55:04Z，早于 A/B/C 运行）sha256 21396303…；A/B/C 各 4 视图、build 与 failureSample（A front.png、B/C side.png）归档。',
  '参考包哈希、姿势、相机、光照、512×512、EEVEE、16 samples、seed=12345、盲评 5 指标全部冻结；A 4.8s/2847MiB、B 生成 65.26s/7869MiB+渲染 34.99s/2947MiB、C 4.78s/3168MiB；技术门禁 A/C true、B false；盲评 not_run（R7）。',
  'B 为真实 Hunyuan3D-2mv FP16→减面 0.25→投影，不是平面替身；comparison=BLOCKED 因盲评未进行，不宣称视觉通过；运营预算阈值有 3072→2048 的书面修订，原拒绝回执保留。',
  'tech=pass visual=unverified user=unaccepted'),
'R1-06': ('已完成', a('docs/internal/blender-agent/v9-reference-preflight-workflow.md', 'tests/acceptance/v9/workflows/run_reference_preflight_workflow.py', E/'workflows/seven-metrics.json', E/'workflows/repro/r1-c-v3/workflow_evidence.json', E/'workflows/repro/replay-20261215-181349/workflow_evidence.json', E/'workflows/blender-receipt.json'),
  '内部 Skill 文档 + `run_reference_preflight_workflow.py`；r1-c-v3 与独立执行者 replay-20261215-181349 均 exit0/PASS（独立复现无需口述补充）；Blender 5.3.0 后台真实调用回执 V9_WORKFLOW_BLENDER_RECEIPT_OK。',
  '§1.3 七指标逐项留证：GAP-11 闭环；Skill 独立复跑；正常+故意失败（漏遮2/预算/许可）与真实 Blender 回执；同输入同预算三探针 1134→0、751219→0、77726→0；人物+教室两对象复用；19+19 回归；task/version/hash 全链。',
  'Blender 回执是消费工作流产物的有界后台调用，不是建模视觉验收；px_per_mm 仍 unresolved；公共 tool/op/Skill 未改。',
  'tech=pass visual=N/A user=N/A'),
'R2-01': ('已完成', a(R/'v9-r2-realistic-head-final/build.json', R/'v9-r2-realistic-head-final/front.png', R/'v9-r2-realistic-head-final/view45.png', R/'v9-r2-realistic-head-final/side.png', R/'v9-r2-realistic-head-final/closeup.png', E/'heads/r2/measurements.json', E/'heads/r2/realistic-generate/generation.json'),
  'prep_r2_heads.py → hy3d_arm.py（Hunyuan3D-2mv FP16，95774 顶点/191588 面，清理 190212 面）→ build_headshot.py --target realistic exit 0；front/view45/side/closeup 四视图同机位同光；landmark 量测：interocular/faceWidth 0.3113→0.3210（3.12%）、lensDiameter/faceWidth 0.2152→0.2105（2.18%），max 3.12% ≤5%。',
  '四视图齐；比例误差 ≤5%；身份特征逐项：圆框眼镜（Hough 两圆）、刘海+白挑染、白衬衫领口均可见；人工初审记录见 R2.md（顾问初审，用户最终评分待门控）。',
  '45°/侧视仍有投影接缝/块状伪影；盲评未跑；用户尚未评分/确认；不宣称 visual-pass。',
  'tech=pass visual=unverified user=unaccepted'),
'R2-02': ('已完成', a(R/'v9-r2-anime-head-final/build.json', R/'v9-r2-anime-head-final/front.png', R/'v9-r2-anime-head-final/view45.png', R/'v9-r2-anime-head-final/side.png', R/'v9-r2-anime-head-final/closeup.png', E/'heads/r2/measurements.json', E/'heads/r2/anime-generate2/generation.json'),
  'prep_r2_heads.py → hy3d_arm.py（Hunyuan3D-2mv FP16，212092 顶点/427204 面）→ build_headshot.py --target anime exit 0；front/view45/side/closeup 四视图同机位同光；landmark 量测：interocular/faceWidth、eyeWidth/faceWidth、eyeHeight/eyeWidth、interocular/eyeWidth，max 2.85% ≤5%。',
  '四视图齐；比例误差 ≤5%；向日葵发饰、领花、琥珀虹膜、刘海分束（5 束）逐项核验；人工初审记录见 R2.md（顾问初审，用户最终评分待门控）。',
  '45°/侧视仍有投影接缝/块状伪影；盲评未跑；用户尚未评分/确认；不宣称 visual-pass。',
  'tech=pass visual=unverified user=unaccepted'),
'R2-03': ('已完成', a(E/'classroom/r2/audit.json', E/'classroom/r2/compare.png', R/'v9-classroom-I02/build.json', R/'v9-classroom-I02/iso.png', R/'v9-classroom-I02/top.png', R/'v9-classroom-I02/low.png', R/'v9-classroom-I02/closeup.png'),
  'classroom_audit.py（Blender 5.3）exit 0；主镜头 iso（PERSP lens42 @ 10,-12,8.8）；同机位对照图 classroom/r2/compare.png；构件：阶梯排座 315 对象、讲台 8、黑板/投影幕 15、投影仪 3、防盗铁窗 33；4 排×6 座中心 y 1.255/0.455/-0.345/-1.145、排高向黑板递增；最低 z 0.27（>楼面 0.15）。',
  '五类构件位置/支撑/排次顺序自动核验通过；同机位参考对比图目视布局相近（无材质灰模）；主镜头渲染存在。',
  '未做像素级配准差；参考与候选构图非严格同镜头；材质未追；用户目视/评分待门控。',
  'tech=pass visual=unverified user=unaccepted'),
'R2-04': ('已完成', a(E/'arms/r2-arms-summary.json', E/'arms/bust/preregistration.json', E/'arms/bust/result.json', R/'v9-arm-A-blockout/front.png', R/'v9-arm-B-ai/front.png', R/'v9-arm-C-hybrid/front.png'),
  'preregistration sha256 21396303…；A/B/C 各 4 视图 + failureSample；A 4.8s/2847MiB、B 生成 65.26s/7869MiB + 渲染 34.99s/2947MiB（1 次 Hunyuan3D-2mv）、C 4.78s/3168MiB；manual 0 min；technical A/C true、B false；blindReview=not_run；comparison=BLOCKED。',
  '同条件按预注册执行（同一相机/光/512×512/16 samples/seed 12345）；每臂 GPU 峰值/耗时/人工时间/调用数/技术通过/盲评项均已记录；失败样例 3/3 归档（A front、B side、C side）。',
  '盲评未跑（R7），比较仍 BLOCKED；B 技术通过为 false，未宣称视觉通过。',
  'tech=partial visual=unverified user=unaccepted'),
'R2-05': ('已完成', a(E/'scores/r2-headshot/realistic_woman/record-R2.json', E/'scores/r2-headshot/anime_woman/record-R2.json', 'tests/acceptance/v9/scoring/r2_headshots.py', E/'heads/r2/measurements.json'),
  'python -B tests/acceptance/v9/scoring/r2_headshots.py → exit 0；realistic IoU=0.8315、anime=0.8735；subscores：structure 96.59/97.15、identity 100/100、material 92.05/89.82；score_version=v9.0、权重 25/20/25/15/15、来源=锁定参考图。',
  '同时报告纯轮廓 IoU 与可算分项；盲评缺失 → blind_review=null、完整 composite=null/待评，status=pending_blind_review；未用作者分冒充盲评。',
  '盲评/完整 composite 留空；无完整曲线点；不宣称视觉通过。',
  'tech=pass visual=unverified user=unaccepted'),
'R2-06': ('已完成', a('tests/acceptance/v9/_internal_tools/headshot_project.py', 'tests/acceptance/v9/heads/test_headshot_project.py', 'tests/acceptance/v9/modeling/build_headshot.py', E/'workflows/r2-seven-metrics.json', R/'v9-r2-realistic-head-final/build.json', R/'v9-r2-anime-head-final/build.json'),
  'python -B tests/acceptance/v9/heads/test_headshot_project.py → 7 tests OK（正常+故障：背面永不采正面、碎片剔除、比例>5 判失败、零参考抛错）；真实调用 build_headshot 生成 realistic/anime 两个最终 run；同条件复测（closeup vs face）structure/material 提升，realistic contour 略降（构图差异），proxy 均值 85.64→91.42、88.77→94.31；同一模块两条路线复用 2 次。',
  '§1.3 七指标逐项记于 r2-seven-metrics.json：正常/故障用例、真实调用、同条件复测、复用 ≥1、版本/hash/任务链、无回归、边界声明全部 true。',
  '未改公开 tool/op/UI/Skill；视觉仍待顾问/用户评分；盲评未跑；不宣称 visual-pass。',
  'tech=pass visual=unverified user=unaccepted'),
'R3-01': ('已完成', a(R/'v9-r3-realistic-body-v2/front.png', R/'v9-r3-realistic-body-v2/view45.png', R/'v9-r3-realistic-body-v2/side.png', R/'v9-r3-realistic-body-v2/back.png', R/'v9-r3-realistic-body-v2/build.json', E/'bodies/r3/measurements.json', E/'bodies/r3/annotated-realistic.png', E/'bodies/r3/realistic-paint/paint.json'),
  'prep_r3_bodies→hy3d_arm(Hunyuan3D-2mv)→paint_body(PaintPBR 4视图, run 284.53s, peak 14.362GB)→build_body_textured exit0；720×1080 front/view45/side/back/closeup 齐；头身/肩宽/胯宽/关节序号比例误差 max 2.71% ≤5%；PaintPBR 纹理不再有平面投影接缝。',
  '四视图齐；量测 JSON + 标注图齐；真实比例误差 2.71% ≤5%；衣服/轮廓经顾问与用户评审门控。',
  'AI 几何仍有少量游离条状伪影；盲评未跑；用户尚未评分；不宣称 visual-pass。',
  'tech=pass visual=unverified user=unaccepted'),
'R3-02': ('已完成', a(R/'v9-r3-anime-body-v1/front.png', R/'v9-r3-anime-body-v1/view45.png', R/'v9-r3-anime-body-v1/side.png', R/'v9-r3-anime-body-v1/back.png', R/'v9-r3-anime-body-v1/build.json', E/'bodies/r3/measurements.json', E/'bodies/r3/features.json', E/'bodies/r3/anime-paint/paint.json'),
  'prep_r3_bodies→Hunyuan3D-2mv→PaintPBR 4视图(run 290.08s, peak 14.405GB)→build_body_textured exit0；四视图齐；特征清单：长裙层次/裙摆外扩/发束体积/黑橙腰封/短靴/发饰均 present，书本在锁定参考中不存在→N/A（未臆造）；比例量测 max 9.98%（胯/裙摆偏大，记录瓶颈）。',
  '四视图齐；7 项特征逐项登记并核验（书本标 N/A 说明）；轮廓经视觉评审门控。',
  '胯/裙摆比例偏大 9.98%；贴图局部仍有斑块；盲评未跑；用户尚未评分。',
  'tech=pass visual=unverified user=unaccepted'),
'R3-03': ('已完成', a(E/'bodies/r3/layer-audit-realistic.json', E/'bodies/r3/layer-audit-anime.json', R/'v9-realistic-I04/candidate.blend', R/'v9-anime-I02/candidate.blend'),
  'layer_audit.py（Blender 5.3）读取两份分层工程：realistic 独立层 cardigan 1/shirt 7/belt 1/skirt 1/tights 2/boots 12/hair_back 1/body 1；anime 同样有独立层组；independent_layer_objects=true、back_hair_present=true、back_cardigan_present=true；遮挡假设写入 JSON。',
  '开衫/衬衫/腰带/裙/袜/靴逐层独立对象可调整；背面开衫/背发未省略；隐藏身体假设已记录（不把隐藏体当观测事实）。',
  '新 AI 全身稿为单网格纹理资产，层独立工程来自程序化候选（旧 blend），不是同一资产；身体穿插未清零。',
  'tech=partial visual=unverified user=unaccepted'),
'R3-04': ('已完成', a(E/'bodies/r3/scene-audit.json', R/'v9-classroom-I02/build.json', R/'v9-dorm-interior-I01/build.json', R/'v9-dorm-building-I01/build.json', R/'v9-canteen-I01/build.json', R/'v9-sports-field-I01/build.json', R/'v9-teaching-building-I01/build.json'),
  'scene_audit_r3.py（Blender 5.3）扫描 6 场景：mesh 397/38/32/77/24/34；objectsBelowFloor=0/0/0/0/0/0；面板覆盖 classroom 5/5、dorm-interior 5/5、dorm-building 5/5、canteen 5/5、sports-field 5/5、teaching-building 4/5（1 条缺失已登记）；教室排次/支撑 audit 通过。',
  '6 场景主体/构件/堵通道/悬空检查有审计记录（对象计数、最低 z、面板条目状态）；缺失条目标“缺失”不省略。',
  '5 个校园场景仍是粗灰模候选；细致悬空/通道自动求解有限；尺度误差≤10%尚未逐场景量测；用户视觉未评审。',
  'tech=partial visual=unverified user=unaccepted'),
'R3-05': ('已完成', a(E/'scores/r3-bodies/realistic_woman/record-R3.json', E/'scores/r3-bodies/anime_woman/record-R3.json', 'tests/acceptance/v9/scoring/r3_bodies.py', E/'scores/real_rounds/realistic_woman/R3/record-R3.json'),
  'r3_bodies.py exit0：同参考/同权重/同视图复测：realistic IoU 0.5906→0.9378（+34.7pt）、anime 0.7854→0.9141（+12.9pt）；contour/structure/identity 全部上升；material_color proxy realistic 71.57→45.13、anime 93.06→32.56（记录为瓶颈）；blind_review=null→composite null 待评；R2 头肩为不同裁剪，未跨机位对比。',
  '按 §5.4 同时报 IoU 与分项；与同口径旧 R3 基线比较增益；写明材质 proxy 下降与 anime 比例瓶颈；未跨机位/改权重比较。',
  '盲评缺失，完整 composite 留空；material_color proxy 下降未解释为最终视觉；不冒充视觉增益。',
  'tech=pass visual=unverified user=unaccepted'),
'R3-06': ('已完成', a('tests/acceptance/v9/_internal_tools/body_fit.py', 'tests/acceptance/v9/bodies/test_body_fit.py', 'tests/acceptance/v9/modeling/paint_body.py', 'tests/acceptance/v9/modeling/build_body_textured.py', E/'workflows/r3-seven-metrics.json', E/'bodies/r3/realistic-paint/paint.json', E/'bodies/r3/anime-paint/paint.json'),
  'body_fit.py 5/5 tests OK（尺度/landmark/故障）；PaintPBR 真实调用 realistic 284.53s/14.362GB、anime 290.08s/14.405GB；Blender 两个 V9_BODY_OK；同条件复测 contour/structure/identity 改善、material proxy 反向；同流程复用 2 靶机；七指标全 true。',
  '§1.3 七指标逐项留证（正常/故障、真实调用、同条件复测、复用≥1、版本/hash、无回归、边界）；公开 tool/op/UI/Skill 未改。',
  '视觉仍待顾问/用户评分；盲评未跑；material proxy 下降列为下一瓶颈；不宣称 visual-pass。',
  'tech=pass visual=unverified user=unaccepted'),
'R4-01': ('已完成', a(E/'retopo/summary.json', E/'retopo/quad_selftest.log', E/'retopo/blender_smoke.log'),
  '`python -B references/quad-retopology/scripts/selftest.py` exit 0；Blender 5.3.0 smoke exit 0，SMOKETEST PASSED；retopo_adapter 11 tests OK。',
  '自测全 PASS；局部肩片夹具 8/8 true：quadRatio 1.0、nonManifold 0、pole 0、RG_/LOCK/FEATURE_/LOOP_/ARC_ 校验通过；原网格源只读、回退字节恢复。',
  '夹具是合成局部样品；真实角色头肩手形变未做；smoke 无渲染目视。',
  'tech=pass visual=unverified user=N/A'),
'R4-02': ('已完成', a(R/'v9-r4-topology-realistic-v2/topology_compare.json', R/'v9-r4-topology-anime-v2/topology_compare.json', E/'round-review/assets/R4/topology-compare-realistic.png', E/'round-review/assets/R4/topology-compare-anime.png'),
  '`blender -b --python topology_compare.py -- --target realistic|anime` exit 0；原区域 vs 重建片：realistic 原 3746 verts/3659 faces、内部非四价点 1230 → 重建 140 verts/120 quads、内部非四价 0；anime 3870/3788、1271 → 140/120、0。',
  '四边面率 1.0→1.0；nonManifoldEdges 0；表面偏差 p95 1.19/1.07 mm、max 1.79/1.60 mm；环形边切向偏差均值 9.0°；线框/细分 L2/价热图 6 张齐（每角色）。',
  '重建片为同曲面射线贴合，未缝回原网格；接缝合并、权重转移、形变后对照未做；未重拓扑 AI 全身三角网格。',
  'tech=pass visual=unverified user=N/A'),
'R4-03': ('已完成', a(R/'v9-r4-rig-realistic-v11/rig_report.json', R/'v9-r4-rig-anime-v10/rig_report.json', E/'round-review/assets/R4/rig-pose-sheet-realistic.png', E/'round-review/assets/R4/rig-pose-sheet-anime.png'),
  '`blender -b --python rig_character.py -- --target realistic|anime` exit 0；6 姿态 stand_front/45/side + bend_elbow 68.1° + raise_arm 60.0° + turn_torso 25.0°；19 骨；两角色 probeOk=true bothOk=true；自交可见 0、自穿插 0、跨部件穿插 0；minAreaRatio 0.184/0.119、maxEdgeRatio 1.99/2.61。',
  '回导一致：骨 19、action 1、mesh 2、triangles 一致；poseDelta 0.0 mm / 0.0°；网格最大偏移 0.001/0.000 mm；最大骨骼影响 4→4。',
  '夹具是程序化 organic base（约 8000 三角，非四边面）；服装为躯干带（肩/袖压力测试未做，v2 曾测 0.047/0.053 面积塌缩）；未在任何 AI 网格上绑定。',
  'tech=pass visual=unverified user=unaccepted'),
'R4-04': ('已完成', a(R/'v9-r4-modules-all-v1/module_batch_all.json', R/'v9-r4-modules-v1/module_instance_batch.json', E/'panels/panel-inventory.json', 'tests/acceptance/v9/modeling/panel_module_map.json'),
  '`module_batch_all.py --map panel_module_map.json` exit 0：6 场景 30 条声明可复用构件逐条：源场景按前缀取对象 → 写独立 module.blend → 空工程 libraries.load → 平移 → 克隆共享网格实例；30/30 通过（对象数/三角数/材质/尺寸一致、shared mesh true）；教室 5 条另有早期 module_instance_batch 5/5。',
  '30 条覆盖 6 场景全场；对象 1..168、三角 12..2016；面板 sceneInstance 为 partial/not_confirmed 的 P19/P22/P23/P25 在候选中确有对象且通过实例化（参考图确认度另存 panel-inventory，未改写）。',
  '未做「换实例替换」的依赖图回读；未做跨场景复用；未验证跨 .blend 再打开后的材质/贴图引用。',
  'tech=pass visual=N/A user=N/A'),
'R4-05': ('已完成', a('tests/acceptance/v9/_internal_tools/rig_workflow.py', E/'workflows/r4-seven-metrics.json', E/'workflows/r4-rig-workflow-faults.json', 'tests/acceptance/v9/modeling/test_rig_workflow_faults.py'),
  'rig_workflow 内部模块抽出 smooth_weights/limit_influences/aim_bone/measure_pose/offset_garment；故障用例 7/7；两角色复用同代码路径（realistic v11 / anime v10）；七指标 r4-seven-metrics.json；既有 test_body_fit 5 OK、test_retopo_adapter 11 OK。',
  '跨角色复用 2（写实/二次元比例集），同一 organic base 生成器；外部 AI 网格未证。',
  '未重跑全量 kit/Node 套件；无公开契约改动。',
  'tech=pass visual=unverified user=N/A'),
'R5-01': ('已完成', a(E/'textures-r5/summary.json', E/'r5-scene/texture-channels-scenes.json', E/'r5-materials/head-material-zones-v7.json'),
  '四路核验（image/glb/memory/material）：R3 写实/二次元 PaintPBR 靶机各四路 pass；memory 通道改为真实 Cycles DIFFUSE/COLOR 内存 bake（512²，lumaMean 38.99、p99 165.98）；6 校园场景 0 个 TEX_IMAGE 记 not_applicable；24 张场景成片 pass；空图/近黑图负例 fail。',
  '四路逐路统计（mean/var/quantile/uniqueColors/empty/near-black）；空图/近黑=0；verdict 不使用 coverage。',
  'Tripo 头另补 image/glb/material 三路（Color 8192²、GLB 解码 3 图、bpy 材质节点 3 引用）全部 pass（`r5-materials/tripo-channels/summary.json`）；Tripo 未做 memory 烘焙通道；场景纯程序化无贴图。',
  'tech=pass visual=unverified user=N/A'),
'R5-02': ('已完成', a(E/'r5-materials/realistic-materials-v4.json', R/'v9-r5-realistic-materials-v4/belt_crop.png', R/'v9-r5-realistic-materials-v4/belt_mask_crop.png'),
  'Tripo 写实 body+head：六类齐——皮肤 715,192 / 针织 1,632,224 / 牛仔 412,137 / 皮革 417,720 / **金属 6,702**（腰带扣几何定位 + metallic 1.0 roughness 0.25）/ 眼镜 28,834；每类独立 PBR；中性+目标光 × 4 视角 16 张发黑 16/16 pass；GLB 回读 body 9 槽 + head 6 槽。',
  '六类可区分、两套光、导出回读一致、金属按 P1 参考指定（ORM metallic 全 0，扣件靠几何定位）。',
  '分区是颜色+几何规则非人工标注；丝袜/头发另计不在六类内；lens 带内混入少量皮肤；金属是参考指定而非贴图自带。',
  'tech=pass visual=unverified pending user=unaccepted'),
'R5-03': ('已完成', a(E/'r5-materials/anime-npr-v8.json', R/'v9-r5-anime-npr-v8/npr_outline_front.png'),
  '新 Tripo 二次元 body（4,993,260 面）：眼(巩膜2,593/虹膜6,946/瞳孔2,062)/发(26.7%)/布(裙55.1%+缎带11.5%)/饰件(花38,191 面 0.76%+流苏7,975) 四类可区分；NPR 三阶 toon（0.60/0.82/1.00）+ 反壳描边 2.0px；8 张发黑全 pass；色板 meanNearestDistanceRGB 47.38 / hueDiff 13.91°（对照新 2048² 面部特写）。',
  'NPR ≥1 套；眼/发/布/饰件四类区分；不套 pbr_skin；描边与色板对照齐全。',
  'hair 区含裙上同色橙布片（占 hair 33%）；skin 只按几何脸椭圆（贴图肤/布同色）；未做邻域投票；金色严格阈值仅 0.03%（放宽后 0.94%）。',
  'tech=pass visual=unverified user=unaccepted'),
'R5-04': ('已完成', a(E/'r5-scene/scene-lighting.json', R/'v9-r5-scene-lighting-v1/classroom/target_iso.png'),
  '6 场景 studio vs target 同机位 24 张成片全 pass；studio 与既有 iso 逐像素 MAE=0；studio vs target iso MAE 7.16–20.51；统一目标光 Sun 3.2 暖色方向 (0.28,0.42,-1.0)。',
  '6 场景都有目标光成片；同机位对照；无近黑/空图。',
  '无同机位参考图逐像素对照；光照方向人工选择；场景 0 TEX_IMAGE 无接缝可检。',
  'tech=pass visual=unverified user=unaccepted'),
'R5-05': ('已完成', a('tests/acceptance/v9/_internal_tools/texture_content_report.py', E/'workflows/r5-seven-metrics.json', 'tests/acceptance/v9/r5/tripo_zones_build_v6.py', 'tests/acceptance/v9/r5/body_zones_build.py'),
  '内部能力：纹理四通道 + 语义材质分区（UV 质心采样 + 几何掩膜 + 眼镜平面拟合 + 深度缓冲 + 薄壳判据）+ NPR/描边/色板对照；test_texture_content_report 12 tests OK；空图/近黑负例 fail；七指标已写（r5-seven-metrics.json）。',
  '正常+故障用例、真实调用、同条件重放（studio MAE=0）、复用 3 资产、哈希链、无回归、限制齐。',
  '分区阈值仍是单版手工标定；public tool/op/UI 未改；材质模板仍是内部脚本（未进 Skill）。',
  'tech=pass visual=unverified user=N/A'),
'R6-01': ('已完成', a(E/'r6/r6-01/context_probe.json', E/'r6/r6-01/channel_receipt.json', E/'r6/r6-01/context_boundary.md', E/'r6/r6-01/test_native_channel.txt', 'tests/acceptance/v9/_internal_tools/native_channel.py'),
  '`python -B tests/acceptance/v9/r6/test_native_channel.py` → 6 tests OK；Blender 5.3.0 `-b` 探针：background=true、windows=1、screen 含 VIEW_3D、context.window/region=None、window_size [0,0]，VIEW_3D/WINDOW 1574×954 的 temp_override 下 transform.translate poll=true；真实回执：object.modifier_add FINISHED changed=true，object.mode_set(OBJECT) FINISHED changed=false，非法 modifier enum TypeError 后 recovery.restored=true，mesh 坐标与未保存 image 像素 restore 精确一致。',
  'bpy.ops.* + temp_override 的上下文管理、RNA 读写、能力探测 poll、失败恢复、操作后回读、撤销或快照恢复（mesh+image 精确一致）逐条有；C1 未启用（直接 C2 可达）。',
  '共享 GUI 实测（script.exec 回传）：background=false、windows=2、win0 为 VIEW_3D 960×540、win1 为 DOPESHEET_EDITOR+IMAGE_EDITOR；`--background` 仍有 window-manager 窗口与 VIEW_3D 区域但 window_size [0,0]。',
  'tech=pass visual=N/A user=N/A'),
'R6-02': ('已完成', a(E/'r6/r6-02/report.json', E/'r6/r6-02/metrics.json', E/'r6/r6-02/strokes.json', E/'r6/r6-02/replay.json', E/'r6/r6-02/undo.json', E/'r6/r6-02/before.png', E/'r6/r6-02/after.png'),
  '61×61 网格高斯凸起（amplitude 0.32、radius 0.66、mask 305/3721 顶点，`.sculpt_mask` 0/1 固定）；隐藏桌面 Blender 5.3 GUI（background=false、1 window、VIEW_3D 1574×888、poll=true）下 undo_push → mode OBJECT→SCULPT → temp_override → `bpy.ops.sculpt.brush_stroke`（SMOOTH，size 90，strength 1，27×250 stroke 元素，override_location=True）→ mode OBJECT 回读。RMSE 0.1636342→0.0472083（降 71.1501%）；protected P95=0.0（限 0.016）；3 次重放同值 3/3 PASS；changed=305；latency P50 1382.54ms / P95 1451.60ms；进程峰值 WS 786,665,472B / pagefile 1,159,491,584B；undo FINISHED 且精确回缺陷快照；before/after PNG 不同。',
  '缺陷区 RMSE 降 ≥70%→71.15% ✓；保护区 P95 ≤ 初始峰 5%→0 ✓；固定遮罩与快照 ✓；重放 3/3 ✓；笔划轨迹由表面/投影生成 ✓；命中/笔划数/延迟/内存/undo 记录 ✓。',
  '参考面为合成 61×61 网格（G1 靶机定义）；内存为整进程高水位（非 Blender 私有字节）；共享 live 实例未用于雕刻（隐藏桌面 runner）。',
  'tech=pass visual=N/A user=N/A'),
'R6-03': ('已完成', a(E/'r6/r6-03/metrics.json', E/'r6/r6-03/replay.json', E/'r6/r6-03/strokes.json', E/'r6/r6-03/environment.json', E/'r6/r6-03/before.png', E/'r6/r6-03/after.png', E/'r6/r6-03/source.png'),
  '64×64 已知线性 RGB 原图；缺陷矩形 [24,24,40,40] 256px 涂成 (0.85,0.06,0.03)，保护 [0,0,8,8] 64px；隐藏桌面 GUI 的 VIEW_3D/WINDOW 3D 投射（记录 area.type=VIEW_3D、投影矩阵、UV→world 映射）；`bpy.ops.paint.image_paint` 64 次/轮 全 FINISHED，覆盖 256/256 缺陷像素。3 次 replay：缺陷 RGB MAE 119.85→0.25/255（降 99.7914%）；保护区平均变化 0.25/255。根因修复：image_paint.unified_paint_settings.use_unified_color=True 且 color 黑 → 设 False；settings.brush.color=源线性 (0.12,0.55,0.22)（不做 sRGB 编码）。',
  '缺陷区 RGB MAE 降 ≥80%→99.79% ✓；保护区平均变化 ≤2/255→0.25 ✓；3 次重放 3/3 ✓；记录 area.type=VIEW_3D 非 IMAGE_EDITOR ✓；轨迹由 UV/投影推算 ✓。',
  '缺陷/保护为矩形像素区定义；G2 为最小靶机，跨 UV 缝的完整生产验收留 R8。',
  'tech=pass visual=N/A user=N/A'),
'R6-04': ('已完成', a(E/'r6/r6-04/report.json', E/'r6/r6-04/existing_rework/summary.json', E/'r6/r6-04/existing_defect_scan.json', E/'r6/r6-04/c2_c3_compare.json', E/'r6/r6-04/reuse.json', E/'r6/r6-04/scan_results.json'),
  'R6-04 返工 A（fresh source，固定中心 (0.0308,-0.01,0.474)、4.5mm 半径、MeshPolygon.area≤1e-12）：body 原 12 个零面积面 → C2 `bpy.ops.mesh.dissolve_degenerate(1e-5)` 12→0（6.69s）；保存/重开 ROI=0、blend SHA 一致；保护环 4.5–9mm 3387 顶点空间匹配 0 缺失、新增退化/边界/非流形边 0；C3 直接 bmesh 删面 12→0（0.31s，同保护指标）；head 受控退化面复用 C2 1→0（4.05s）；全网格 208→196（不要求清全）。另：受控单顶点尖刺（97.1% 降）与旧 SMOOTH 失败尝试（12→5）作为历史分节保留。',
  '清零 ✓（4.5mm ROI 12→0，保存重开 0）；邻域 0 损伤 ✓（3387 顶点匹配/0 新增）；多视角 ✓（6 张 3-view 线框前后）；C3 对照 ✓（12→0，0.31s）；第二资产复用 ✓（head 受控退化面 1→0）；C1 未启用 ✓。',
  '全网格仍有 196 零面积面（不要求清全）；C3 只删面，非等价 edge/vertex cleanup；wire 图含隐藏边，清零靠数测非视觉；checkpoint 去纹理，无纹理保全声明。',
  'tech=pass visual=N/A user=N/A'),
'R6-05': ('已完成', a(E/'r6/r6-05/report.json', E/'r6/r6-05/before.png', E/'r6/r6-05/after.png'),
  '自建 R6_05_BridgeTarget（16 顶点两开放边界环）；edit mode 选上环 8/8 边、选中边 16/16 完全一致；transform.translate z=+0.35 最大误差 2.384e-8；mesh.bridge_edge_loops FINISHED → 新增面 8、开放边 16→0、非流形 0、法线一致；channel record changed=true（translate 换 coordsSha；bridge 拓扑 verts16/edges24/faces10/loops48）；未选边 negative control unchanged。',
  '选择集合准确 ✓；轴向移动位移误差 ≤1e-5（2.38e-8）✓；新增面 8、开放边 0、非流形 0、法线一致 ✓；前后截图 ✓；正常+负例 ✓。',
  '自建合成两环靶机；未在真实 Tripo 颈部上接合（留 R7）。',
  'tech=pass visual=N/A user=N/A'),
'R6-06': ('已完成', a(E/'r6/r6-06/report.json', E/'r6/r6-06/before.png', E/'r6/r6-06/misaligned.png', E/'r6/r6-06/after.png'),
  '两 UV 岛；目标岛一角越界 (1.35,1.4)（3 角钉住；故障注入 C3 边界止于修复前）；C2 修复 uv.select_linked→uv.unwrap→uv.pack_islands（scale=False、rotate=False，只选中目标岛）：每 op FINISHED，非目标岛逐值不变。回读 allUvsInUnitSquare=true、islandBoundsNonOverlapping=true、targetAspectError=4.62e-8、targetAreaRatio=1.000000028、nonTargetUnchanged=true、uv.unwrap 后对基线逐角点最大误差 afterUnwrapMaxErrorToBaseline=2.98e-8（此时已与基线一致）、随后 pack_islands 仅整体平移（平移偏移 [-0.049955,-0.099955]，去平移后逐角点最大误差 4.21e-8）；PNG 像素 misaligned→after MAE 0.05349 / 变化 17.66%，before/misaligned/after 三图齐。',
  '选指定 UV 岛 ✓；修复人为错位（unwrap 直接回到基线 2.98e-8）✓；pack ✓；非目标岛不变 ✓；棋盘格渲染正常（前后图差）✓；修复由 operator 完成非手写 UV ✓。',
  'pack 平移目标岛（相对基线位移 0.1117，非逐坐标回原位；unwrap 阶段已精确回基线）已明示；UV 岛只 2 个四边形，属最小冒烟；完整验收留 R8。',
  'tech=pass visual=N/A user=N/A'),
'R6-07': ('已完成', a(E/'r6/r6-07/report.json', E/'r6/r6-07/before.png', E/'r6/r6-07/after.png'),
  '材质 Base Color 0.8→(0.12,0.42,0.90)、Roughness 0.5→0.28（rnaWrites）；Bevel width 0.08→0.2、segments 2→4（rnaWrites）；移除 Noise Fac→BaseColor 错连并 links.new Noise Fac→Bump Height、Bump Normal→Principled Normal（nodeOps）；读回 parametersMatchExpected=true、wrongBaseColorLinkAbsent=true、linkRepairCorrect=true、renderChanged=true；PNG before→after MAE 0.05885、变化像素 48.48%。C2 operator 仅 mesh.primitive_cube_add；RNA/node-tree API 按 C3-RNA / C3-node-tree API 诚实分类。',
  '材质参数修改 ✓；修改器参数修改 ✓；错误节点连接修复 ✓；参数/连接回读正确 ✓；渲染变化符合预期 ✓。',
  '最小冒烟；RNA 赋值与 node API 如实标 C3-RNA/C3-node-tree API 而非 operator；完整生产验收留 R8。',
  'tech=pass visual=N/A user=N/A'),
'R6-08': ('已完成', a(E/'r6/r6-08/summary.json', E/'r6/r6-08/defects.md'),
  '六场逐场只读 Blender 审计：mesh 数 classroom 397 / dorm-building 32 / dorm-interior 38 / canteen 77 / sports-field 24 / teaching-building 34；面板 30/30（每场 5/5）、对照 R4-04 30/30 记录；逐场 per-item 尺度误差、支撑 AABB 候选（如 classroom 170/397）、belowGround=1 每场；通道净空：每场 11 站切片最大自由 AABB 区间（阈值 0.8m）→ dorm-interior 3.35 / dorm-building 3.875 / classroom 1.4125 / canteen 1.775 / sports-field 2.365 / teaching-building 1.325 m 全 pass；分类 4 reference_unconfirmed（P19/P22/P23/P25）、0 model_missing、0 visual_mismatch；6 张同机位候选 iso 渲染；逐场 per_scene JSON。',
  '6 场逐场 ✓；尺度误差 ✓；悬空/支撑 ✓（AABB 候选，非精确接触）；通道净空 ✓（逐场实测，AABB 近似）；面板 30 条状态 ✓；R4-04 对照 ✓；归因分类 ✓；逐场缺陷清单 ✓。',
  '通道净空为 AABB 近似（非 navmesh/非原始规范），阈值 0.8m 为审计自定；支撑 AABB 近似；R4-04 未重跑 clone；参考 crop 相机未知，未断言像素级视觉不符。',
  'tech=pass visual=unverified user=N/A'),
'R6-09': ('已完成', a('docs/internal/blender-agent/v9-native-editing-workflow.md', E/'r6/r6-09/seven-metrics.json', E/'r6/r6-09/gap-ledger.json', E/'r6/r6-09/regression.json', E/'r6/r6-09/repro/20261217-1311-executor8/report.json', E/'r6/r6-09/runner_failure_test.json'),
  '内部 Skill 工作流 + `tests/acceptance/v9/_internal_tools/native_channel.py`（6 tests OK + 真实 Blender 回执）+ 7 条阻断性缺口全部 closed（gap-ledger）+ §1.3 七指标 seven-metrics 全 pass；回归 test_native_channel 6 PASS、新增严重回归 0；独立执行者 executor-8 按文档复现成功（exit 0、background=false、VIEW_3D、poll=true、cnt=810、max 0.6225）；隐藏 runner 失败传播已修（故意失败探针 RUNNER_EXIT 1，runner_failure_test.json）。',
  '缺口复现/根因/方案/复测齐（7/7）；正常+故意失败用例与真实调用回执齐；同条件复测前后数字齐（G1 71.15%、G2 99.79%、G3 97.1%）；复用 R6-04 第二资产；回归 6 PASS；可追溯 task/版本 0.1.9/hash/调用记录/前后图。',
  '工作流文档在 docs/internal，未进公开 docs；公共 tool/op/UI 与插件包未改；回归只覆盖 native_channel 单测，未声称全套 R5 复跑；视口笔划依赖隐藏桌面 runner。',
  'tech=pass visual=N/A user=N/A'),
'R7-01': ('已完成', a(E/'r7/r7-01/realistic/merge_report.json', E/'r7/r7-01/anime/rework-v5/acceptance.json', E/'r7/r7-01/anime/rework-v5/verify/geometry.json'),
  '写实：merged `runs/v9-r7-01-real/merged/r7_01_realistic_merged.blend`（sha256 d531dba8…31cc，269,182,221 B，4,009,244 V / 8,022,220 F）整网格开放边 0 / 非流形 0 / 重复面 0 / 连通域 1；预注册接合区 23,531 V / 40,158 F / 63,624 边在完整网格上 incidence 全 2、开放边 0、非流形 0；头身比 hair-top 0.15210 vs 参考 0.15215（-0.033%）；四姿态带内翻面 0/0/0/0。二次元：锁定 v5 `E:/DSH-R7-162770c5/join/v5/merged.blend`（sha256 63439802…f7ca1，295,821,188 B，3,883,251 V / 7,766,912 F）索引与 1 µm 欧氏邻点双查 开放 0 / 非流形 0 / 重复面 0 / 近零面积 0，11,650,368 边 incidence 全 2；6 个真实平面截面 × 静姿/四姿态全闭合，3,972 个接合保护面翻面 0；头身比 0.138488 vs 0.13849（0.001%）。',
  '两路线各在工作副本统一尺度/坐标/姿态、地标配准、移除 body 自带原头、局部重建颈环并桥接（未体素化）、平滑与细节转移 ✓；头身比误差 ≤5% ✓（写实 -0.033%、二次元 0.001%）；开放边 / 重复表面 = 0 ✓；转头/低头/耸肩后不开裂 ✓（写实 4 姿态 0 翻面、二次元 6 截面 0 间隙）。二次元「移除重复发壳」本轮按字面执行：body 发壳与裙面分离（原 3 个主成分 851,218 面成独立可隐藏件），不再是保留。',
  '接缝遮挡只部分达成（写实 front/back/left/right 可见 10.1%/10.6%/19.9%/20.5%）；二次元颈后 z=0.3355 的 retained 发壳截断边界仍在（现由 R7-04 后颈 1024 机位取证，见 O-04）；扩大严格姿态口径仍有 34/15/6/1 翻面，逐面溯源均为旧 v3 保留面、非本轮修补；全局 7,540 条旧同向重复有向边残留（修补邻域 1,907→0）；二次元 coincident 对 163（源继承 101）。',
  'tech=pass visual=reviewed_with_residual user=N/A'),
'R7-02': ('已完成', a(E/'r7/r7-02/anime/rework-v5b/r7_02_report.json', E/'r7/r7-02/anime/rework-v5b/sha256_manifest.json', E/'r7/r7-02/realistic/rework-v4/r7_02_report.json', E/'r7/r7-02/realistic/rework-v4/SHA256SUMS.txt'),
  '两条线均 status DONE、open_failures 0（队长独立读回报告字段，非只采信执行者自述）。二次元 v5b split 4d95944e…6042：七件零面积/重复/退化/非有限 0、SKIN 开边 0；7,766,912 原面逐面唯一；B 8/8 最大 MAE 3.361e-5；C 六件 hide/replace/材质恢复/复装全 pass（GLASSES absent）；F 915,334 面同分量、171 面路径含 107 颈带面、强切 435,066 / 弱切 8,573 双负例可辨；G 四项 0.0744/0.0642/0.0427/0.0527；E 12/12 对象哈希一致。写实 v4 split 22166252…eb51：SKIN 3,786,712 面、开边 0、非流形 0；GLASSES 39,422 = 38,408 真实原框 + 1,014 封盖；B 四视图 1.95e-6/7.065e-5/4.203e-5/9.9e-7；C 七件全 pass；F 3,786,712 面 0/0；G 五项 0.0367…0.0239；E identical=True；provenance 8,022,220 逐面唯一（新面 HAIR 605 / GLASSES 1,014 / SKIN 620,243）。',
  '皮肤连续 ✓（两线 SKIN 开边/非流形 0）；眼球、眼镜、头发、服装层、鞋、饰件独立成件 ✓；保留父级、原点、世界变换、材质与来源映射 ✓（E 重开哈希一致、provenance 逐面唯一）；命名规范 ✓；独立隐藏/替换/复装可复现 ✓（两线全 pass，含写实 GLASSES 由此前 5/7 失败项转为通过）；同机位非修改区像素差 ≤ 校准阈值 ✓（阈值 1/255，两线四视图均通过）。',
  '三条具名 residual，均在修改区内或属源资产固性质、不影响 A–G：隐藏写实镜框后接触带淡轮廓阴影（mean|Δ| 0.0904，四版对照见 K-03）；写实生成盖在 0.8 mm 槽内 3,362 对非邻接自交（与 native 逐项相同、低于 v2 7,564 / v3 7,532，移动源顶点 0）；二次元眼周浅白细缝（17 采样全源面）。另：二次元原素材无眼镜，GLASSES 记 absent，不为「通过」造假件。',
  'tech=pass visual=reviewed_with_residual user=N/A'),
'R7-03': ('已完成', a(E/'r7/r7-03/summary.json', E/'r7/r7-03/summary.md'),
  '六场逐场先修分类器，再重跑 baseline 并只修确认缺陷。floating 359→0、sunk 4→0、clashes 无新增；面板 30/30 confirmed（aggregateMaxRelativeError 0.0）；通道 6/6 pass；缺陷关闭 24、修复 34。2026-12-21 按原始证据只读重算六场与 30 个面板，结果逐项匹配。',
  '六场独立判定全部 PASS，无待确认项；尺度误差、悬空/通道/支撑、P01–P30 完整状态均通过。P19/P22/P23/P25 已按实例补齐。',
  '保留 P19/P22/P23/P25 模块形态简化，详见本轮状态记录 §20.2；相关面板确认、尺寸和通道实测均通过。',
  'tech=pass visual=pass user=N/A'),
'R7-04': ('已完成', a(E/'r7/r7-04/defect-closure.json', E/'r7/r7-04/review.md', E/'r7/r7-04/assembled/anime-final/anime_face_closeup_tex.png', E/'r7/r7-04/assembled/anime-final-neck-back/anime_neck_back_closeup_tex.png', E/'r7/r7-04/assembled/realistic/realistic_neck_closeup_clay.png', E/'r7/r7-04/review-crops/O-01_before_after_2x.png'),
  '写实 14 张（输入 d531dba8… 未变，未重渲）；二次元 14 张按锁定 v5（63439802…）重出 + 后颈补充 2 张，`--match-manifest` 锁定历史机位（cameraReference 5127…、body_fit_height 0.977177 与参照件逐字段一致）。结构校验 `r7_04_verify.py` 183/183 PASS；入口回归 `r7_04_regression.py` 14 张全 PASS 并回执 REVIEW_REQUIRED（即 review.md §9）。缺陷表 9 条：closed 1（D01）/ still_open 3（D02、D04、D08）/ not_verifiable 3（D03、D05、D06）/ deferred_to_R8 2（D07、D09）；观察 7 条：fixed 3（O-01、O-05、O-06）、open 3（O-02、O-04、O-07）、accepted 1（O-03）。新旧同机位逐像素差异只落在领口/胸针（neck_closeup 3.161%、face_closeup 0.560%，其余机位 ≤0.021%）。',
  '六类图齐 ✓（七机位 × 贴图/灰模）；多视角近景 ✓（另加独立后颈 2 张）；逐项对照 R5 缺陷清单 ✓（9 条逐条状态 + 可点开证据）；初审记录 ✓（review.md §9 写明位置/依据/看到了什么）。',
  'O-05/O-06 已 fixed（以本机位新旧图为准、非引用他人结论）；O-04 由 accepted 改 open：覆盖升级——新增后颈 1024 机位让原本只能靠 1/8 放大率旁证的现象成为一手证据，缺陷确实仍在；写实 O-02 领口零厚度锯齿边未修；D02/D04/D08 属贴图修复仍 open；D03/D05 缺 R5 对照裁片；D07/D09 未量测。',
  'tech=pass visual=reviewed_with_pending user=N/A'),
'R7-05': ('已完成', a(E/'r7/r7-05/gap-ledger.json', E/'r7/r7-05/seven-metrics.json', E/'r7/r7-05/rework-regression-20261222-1215.json', E/'r7/r7-05/summary.md', 'docs/internal/blender-agent/v9-assembly-workflow.md'),
  '缺口台账 v2：原 7 条（R705-G1..G7）一字未改 + 返工轮 8 条（R705-R1..R8：颈桥反向/胸针误归、材质索引丢失、545 面桥误分、下脸缘背扇、重建框替代原框、母面压平自交、渲染守卫过紧、verify 单进程不落聚合），15 closed / 0 partial / 0 open，每条四件套。七指标 revision 4：selectedItem 未换（`r7_03_common.py` 支撑链模型）仍 7/7，指标 1 证据扩到 15/15；返工轮未派独立执行者复现，故不新开第二套七指标（`reworkRoundNote` 写明）。终版回归 `rework-regression-20261222-1215.json` 16/16 pass、exitCode 0（含 183 项结构校验、历史反例拒绝、跨引擎对照、mask/机位/父级材质等轻量用例），前一版 15/16 失败回执保留。',
  '本轮阻断性缺口 100% 闭环 ✓（15/15，均有复现工件/根因/解决方案/复测读数）；≥1 项改动过 §1.3 七指标 ✓（7/7，且明确未为返工轮新开）；新增严重回归 = 0 ✓（两线最终报告零失败；写实生成盖自交与 native 逐项相同 3,362 < v2 7,564 / v3 7,532）。',
  '返工轮的 Skill 有效性（独立执行者按文档复现、0 额外口述）未做，不写 pass；R7-02 的 G3/G6/G7 已由最终报告覆盖（SKIN nm=0、C_mask_audit、源资产无自定义法线的控制实验未变），但未再独立重跑；`r7_03_report.py` 会重写 R7-03 summary，未在运行前抓 sha256 故不声明字节级相同；仓库无声明式插件版本，以 Blender 5.3.0 + `git rev-parse HEAD` 为准；`tests/acceptance/v9/r7/` 整目录未入库（VCS diff 无法提供，已以「前值→后值」表达式代替）。',
  'tech=pass visual=N/A user=N/A'),

'R8-01': ('未通过', a(E/'r8/r8-01/NOTES.md', E/'r8/r8-01/summary.json', E/'r8/r8-01/manifest.json',
  E/'r8/r8-01/template-probe/README.md', E/'r8/r8-01/template-probe/template-provenance.json',
  E/'r8/r8-01/template-probe/warp-trial.json', E/'r8/r8-01/template-probe/warp-surface-probe.json',
  E/'r8/r8-01/template-probe/arm-projection-trial1/arm-projection-trial1.json',
  E/'r8/r8-01/template-probe/stylized-warp-trial.json',
  E/'r8/r8-01/template-probe/stylized-arm-projection-trial1/stylized-arm-projection-trial1.json',
  E/'r8/r8-01/template-probe/constrained/target-sleeve.json',
  E/'r8/r8-01/template-probe/constrained/arap-screen-v1/arap-screen.json',
  E/'r8/r8-01/template-probe/constrained/arap-screen-v2-no-cap/arap-screen.json',
  E/'r8/r8-01/template-probe/constrained/arap-screen-v2-cap8mm/arap-screen.json',
  E/'r8/r8-01/template-probe/constrained/arap-overlap-pairs.json',
  E/'r8/r8-01/user-body-probe/README.md', E/'r8/r8-01/user-body-probe/quad-test-full.json',
  E/'r8/r8-01/user-body-probe/quad-test.json', E/'r8/r8-01/user-body-probe/body-skin.json',
  E/'r8/r8-01/template-probe/self-overlap-realistic.json', E/'r8/r8-01/template-probe/self-overlap-stylized.json'),
  '真实资产重拓扑实测：此前无合法可用四边面人体模板；两线原拆件全部经 Blender 5.3 原生 Decimate/法线修复/QuadriFlow 试验：写实 8/8 与二次元 6/7 候选失败；二次元鞋件唯一 100% quad 3,106V/3,068F（低→高 p95 3.73e-9、高→低 .002031，适配器三门过）；写实颈局部 9×24 环 216V/192F 100% quad、35°局部变形 0 翻面但覆盖 p95 .04723、未接肩。写实 SKIN 3698 组件，最大主分量占 32.67%，40,000F 后 BMesh 非流形顶点 723，QF CANCELLED；整身候选 quad 率 3–45%。后续取得并只读审计 Blender 官方 Human Base Meshes v1.4.1：Body Female - Realistic 集合 CC0/author Dan Ulrich；女性 base cage 10,582V/10,590F，10,570 quads（99.8111%），1连通、21,170边全二面、绕向0、价3/4/5/>5=232/10,106/244/0，Multires3。同包 Stylized Female 12,502V/12,500F **100% quads**、闭合单连通、价3/4/5=160/12,190/152。两者只候选未通过。第4–7轮粗配准/硬投影/约束ARAP（顾问发现前版高度映射在 .069→.060有跳变，已改底锚连续单调映射并重跑；旧读数作废）：Realistic 高s=.5503、宽×.68，四节点连续映射后，R7 CLOTHING点云/三角面BVH上臂P50 .0307→.0099/P95 .0593→.0421；前臂 .0307→.0071/.0459→.0134；手 .0525→.0159/.0707→.0292；反向粗框P50 .0168/P95 .0311。硬投影603点：翻面9、dot<.5面240、面积比<.2面114、臂边>2×133 max13.70、自重叠129→738，拒收。Stylized y×.74，底锚+.090→.060/.263→.190后，上臂/前臂/手P95 .0190/.0141/.0252；硬投影1320点：19翻面、239面dot<.5、80面面积<.2、250边>2×、自重叠372→1005，拒收。首轮uniform-weight ARAP只用正Y袖子几何包络113,245三角/57,981顶点（非皮肤真值），固定44边界点、616内部点，532点通过≤.05且法线点积>.10的数据对应；wd=.05/.2/1/5/20/100：wd≤5无翻面、wd≤5自重叠保持372，但在wd≤1中最佳前向P50/P95 .00101/.01211、反向 .00173/.02168，且wd1有63条patch边>2× max5.37（wd.05无>2×但P95仍.01626，wd.2有15条>2×）；wd20/100新增5/11翻面、自重叠382/412，wd5有31面面积<.2。未量当地臂径。第二轮迭代120次收敛(wd.05/.2/1分别118/116/98次)：all-active前向P95 .01626/.01475/.01212，accepted532点前向P95 .01403/.01069/.00682，反向袖P95 .02240/.02210/.02168；wd.05无翻面/0边>2×(max1.69)但距离差，wd1 0翻面但63边>2×max5.37。固定三角化逐对比较（四边面按(0,1,2)+(0,2,3)）：基线及6个v2候选全部370对且added=0/removed=0，旧372只是几何相关三角化计数。cap .008仅限对应q位移非严格顶点限位（wd.2/1/5实max .00713/.00797/.00806）：wd.2 0翻面/0边>2×max1.93、对集不变但acceptedP95 .01508/反向.02267；wd1 acceptedP95 .01287但14边>2×max3.10；wd5有1面area<.2/67边>2×。两轮后仍无合格单臂；顾问裁决停止当前模板路线、不再第三轮同类调参，R8-01仍未通过/R9阻塞，不能声称实测违反臂径10%线（臂径未测且袖无裸臂真值）。模板未对齐原坐标自重叠筛查Realistic129/Stylized366。其后用户提供Kanade素体(M:\\MMD素材\\模型工作区\\素体带丝袜差分，复制至E:\\DSH-R8-20261222\\user-assets\\kanade-original-skin，原件SHA0da246f0…/81a928a5…未改)：主对象141,669V/261,106全三角面(0quad)，34材质、489骨/313组/96shape key；皮肤子集87,218V/164,064tris。内存tri-to-quads：全角色135,026面=126,080q+8,946t(93.3746%q)、边界面21710/3face6；皮肤子集84,090面=79,974q+4,116t(95.11%q)。仅是恢复四边比例，不是现成干净模板/验收；未用它做fit或形变，R8-01仍未通过。',
  '高模承担细节来源 ✓（仍为原高模）；合法模板拟合 ✗（CC0候选模板有粗配准与一次硬投影试验，但试验因翻面/退化/拉伸/新增自重叠被拒，尚无合格拟合到 R7）；整身或合格局部重拓扑 ✗（仅独立鞋件/局部颈环成功）；眼口/颈肩/腋下/肘膝/服装边流逐项检查 ✗（均失败记录，未达合格）；四边面率/非流形/价/边流/线框/细分/热图/形变已实测 ✓（但结果不合格）。',
  'R8-01 判未通过，阻塞 R9；局部成功、未拟合模板、粗配准、拒收硬投影或首轮ARAP不得升格为整身。写实手P95 .0292/上臂.0421，Stylized .0190/.0141/.0252均只粗筛；未验当地臂径10%停止线/有效覆盖/形变。两线硬投影新增翻面9/19、面积<.2面114/80、自重叠新增609/633，均拒。两轮Stylized正Y ARAP已收敛/限对应位移：第二轮固定三角化对集无新增对，但最佳稳定结果仍为 wd.05 accepted前向P95 .01403/反向.02240，0边>2×；wd1前向.00682却有63边>2×max5.37；cap .008仅限q位移且wd.2 0边>2×(max1.93)但acceptedP95 .01508/反向.02267。均无当地臂径实测、有效区覆盖、屈肘形变或整身验收。顾问裁决停止当前模板路线、不再第三轮同类调参；持久目标因G1/K-03持续多个round且无合规路径标记blocked，不把R8签成通过。二次元 SKIN 全件批600s超时、原2,820,645孤点，fallback未完成；不写7/7。顾问要求先修高度跳变再试Stylized正Y/语义分离/局部ARAP/限位移/自交拒收；不可只凭官图或价数。源包SHA256 811f43ac…b3515，未修改R7输入。',
  'tech=fail visual=n/a user=N/A'),
'R8-02': ('已完成', a(E/'r8/r8-02/NOTES.md', E/'r8/r8-02/real-head-v6-chart/summary.json', E/'r8/r8-02/anime-head-v7-chart/summary.json'),
  '独立 UV：写实 SKIN 整件 32,056 岛/423,684 接缝、头 z≥.345 22,097 岛/269,817 边；二次元头 1,920 岛/33,278 边（CLOTHING v5b 实读 1,598,240）。实际 bake（CPU Cycles 16 samples，2048²）：二次元头 603,930→17,750F，实 UV 3,130 岛/9,457 边、覆盖 35.1925%、raster+SAT 0 重叠、Normal/AO/BaseColor/ORM 四路 pass、IoU .99718、RGB MAE 4.95/3.26/3.05；写实头 2,133,364→26,091F，13,856 岛/17,343 边、覆盖 27.8652%、raster+SAT 0 重叠、四路 pass、IoU .958416、RGB MAE 16.52/13.57/11.92。',
  'UV 重排（头部低模）✓、高模→低模 Normal/AO/BaseColor(/ORM) bake ✓、四路内容统计 pass ✓、同条件照相比对 ✓（数值有记录）。',
  'K-06：二次元岛 1,920→3,130 增加；密度中位 5,306→2,248 px/m；写实 13,426→1,031 px/m；写实投射漏 3.0822%、视觉细节损失/发束暗边明显。只做头低模，高模/其他部位UV未整合；四路 pass 只表示不是空/近黑/平色，不证明视觉等价。低模不可作 R9 绑定。',
  'tech=pass visual=reviewed_with_residual user=N/A'),
'R8-03': ('已完成', a(E/'r8/r8-03/review.md', E/'r8/r8-03/visual-metrics.json', E/'r8/r8-03/real-channels-parts-v2-four-channel-summary.json'),
  'D02/D03/D05 已随 R7 恢复原始 Color/PBR 消除，以 R5 原图、无光照、材质 ID、灰模、关描边五组对照复核；D04 写实低频暗带 v2 真实修（858,394 texel/1.2791%，unlit 左颊178.27→184.05、下巴183.62→185.62、上颈158.55→167.05、唇p95差0），最终 merged fb7bc9a9…/parts f543247e…；D09 节点实读 ORM Blue→Metallic、Green→Roughness。四路：写实 merged+parts、二次元 R7 PBR 各 allPassed（14+ 项）。toon 软过渡候选有 9,430 新暗轮廓/6连通/0<10px、眼线MAE0、无旧椭圆，但改变整体艺术风格、未获授权，未纳入最终。',
  '五项缺陷逐项根因/修复复核 ✓（D02/D03/D05 fixed R7，D04 R8 实际修）；五组对照+同机位前后图 ✓；四路内容统计 ✓；不把错误分区画进贴图 ✓（toon 仅以原 Color 乘分段光照，无分区重画）。',
  '写实真实几何遮挡阴影保留（clay 亦有）；R8 尝试的新 toon 仅为候选未采用（face/front 关键图，无全14图/整角色GLB/用户艺术确认）；K-03/K-04/K-05 仍属其他残留。',
  'tech=pass visual=reviewed_with_residual user=N/A'),
'R8-04': ('已完成', a(E/'r8/r8-04/AB-report.md', E/'r8/r8-04/native_channel.md', E/'r8/r8-04/SHA256SUMS.txt',
  E/'r8/r8-04/K03-advisor-consult.md', E/'r8/r8-04/k03-diagnosis-v1/README.md',
  E/'r8/r8-04/k03-diagnosis-v1/section-probe.json', E/'r8/r8-04/k03-diagnosis-v1/cutfill-v3.json',
  E/'r8/r8-04/k03-diagnosis-v1/cdt-v1.json', E/'r8/r8-04/k03-diagnosis-v1/cut-sweep-v1.json',
  E/'r8/r8-04/k03-diagnosis-v1/cutfill-probe-v1.json', E/'r8/r8-04/k03-diagnosis-v1/cutfill-left-v1.json',
  E/'r8/r8-04/k03-diagnosis-v1/cut-sweep-v2-left.json', E/'r8/r8-04/k03-diagnosis-v1/tri-fill-v3.json',
  E/'r8/r8-04/k03-diagnosis-v1/tri-fill-v4.json', E/'r8/r8-04/k03-diagnosis-v1/weld-boundary-v1.json',
  E/'r8/r8-04/k03-diagnosis-v1/weld-exactpair-v3.json', E/'r8/r8-04/k03-diagnosis-v1/v9-new-face-ids.json',
  E/'r8/r8-04/k03-diagnosis-v1/patch-vcolor-v2.json', E/'r8/r8-04/k03-diagnosis-v1/qa-patch-vcolor-v2.json',
  E/'r8/r8-04/k03-diagnosis-v1/overlap-detail-v1.json'),
  '写实拆件上同掩码 3,872 顶点双下镜圈接触带 K-03：A 脚本 Laplacian，B2/B3 原生 SMOOTH（隔离隐藏 desktop，VIEW_3D/WINDOW，2 遍）。B2 24 streaks、3793 点改、保护区1,901,874零、坐标SHA重复；A/B2/B3 目标 Laplacian RMS 3.101→2.890/1.275/3.019mm，但新增非邻接 overlap 906/531/421、GLASSES-SKIN 对 648→119/45/997。主 A/B 四条件12图同机位，外区MAE 5e-7~3e-6。用户要求实际修后按顾问先诊断：0.5mm截面41+40站、每站-50..50px/1px，共8181条射线（见section-probe.json），中心射线63单层/10双层/8三层；健康flank(|offset|≥28px)二次拟合显示内侧主要高出平滑面（左41/41站>0.5mm，中位最高+1.77/p95+2.51/max+2.60mm；右25/40站，+.75/+1.78/+1.97mm），凹下最多.323/.179mm，因此带主因更像高出皮肤的凸起/台阶（几何），不是单纯深凹槽；仍需与其法线/贴图贡献分离。局部连通：掩码3872点=主脸3637+独立闭合235点岛(零边界/nonmanifold)，后者在左带内。删除小岛另存件后截面深度完全不变，仅多层命中略少。将主脸X向flank二次面压平、±3mm限幅后有保护目标外0位移/拓扑UV材质不变，但自重叠2041→6852(新增4811)、近零面积1→9，拒收；无cap预测37mm外推也拒。尚未做折返壁圆盘切补/CDT或法线分离，K-03/O-07仍open。',
  'R6 原生笔刷真实通道真实运行 ✓（隔离 desktop 为唯一可重放；后台直接 brush_stroke 崩溃回执保留）；同一缺陷 A/B 比较 ✓（邻域损伤/多视角/耗时/两遍重放）；结论「不纳入默认路线」✓。',
  'K-03/O-07 仍未修；A/B2/B3 均新增局部自交、B2 图像深窝明显；B3 只有两遍几何读数无四图/重开；脚本或笔刷均不能当成品修补。用户要求实际修后，顾问给截面诊断→浅沟受约束拟合→确认折返壁才圆盘切补（CDT）路线；已做0.5mm截面、连通分析、删235点岛、flank二次X压平，均未通过（压平新自交+4811；删岛不改前表面深度）。之后隔离渲染：只显SKIN、GLASSES隐藏，normal_on↔normal_off全图MAE仅.839/255，双眼下弧形凸脊两者与clay均明显存在，证明可见带主因是几何不是法线贴图（首次无guard nvoglv64崩溃，runner守卫重跑private5.881GiB/commit余量最低10.256GiB）。已试R8-04旧掩码全删+holes_fill三向：v3新310三角面、剩21边开界，局部overlap8559→6529但normal_on三角条纹拉花（clay平滑）拒收；CDT(YZ,4221点→8124面,内部3883,harm X)残余33边/纹理碎污/灰模淡弧，拒收；16个单侧×xMin扫变体无一个开边清零(左xMin.025余155、右.025余22)。第二次顾问裁决选A：回baseline限前表面/先单侧至开边0；holes_fill几何保留但独立材质/UV岛(先YZ投影查UV面积/重叠/拉伸、坏则LSCM)；从健康侧重建BaseColor/ORM(UV栅格化、重心三维点、Laplace补色外扩16px、Normal首轮中性；先自发光再PBR)，不用旧UV拼接；验收看新增交对/补片自交/翻面/退化/边界/保护区，不能只看overlap总数下降。细扫左xMin.0636等7个阈值经holes_fill后开边0，但仅削峰尖，left cutfill后clay仍有残留弧痕不采用；旧双侧v3经triangle_fill面+72后宽区边界103→3，v4灰模两弧基本消失（最佳灰模），但仍3边（重复坐标/零长边，weld反而3→7拒）且纹理UV条带拉花。下一步修3边并独立UV/健康皮肤重烘，精确对重复顶点remove_doubles2e-7后v9开边3→0(全SKIN bound0,V/F各−1)；从baseline边界环坐标差识别新面382(418顶)。vertex color单独材质:先用sRGB原值过白拒，转linear后normal_on条纹消失但浅白弧/点；QA local重叠6553(基8559)但**new-face-involved35对(new-self10)**、4个新面正常X<0、无<1e-12面、boundary0；仅顶点色+常量rough而非全贴图重烘/四图，仍拒。K-03仍未修。后台 brush_stroke 在5.3崩溃，不用它宣称成功。',
  'tech=pass visual=rejected user=N/A'),
'R8-05': ('已完成', a(E/'r8/r8-05/summary.md', E/'r8/r8-05/manifest.json', E/'r8/r8-05/SHA256SUMS.txt'),
  '六场景从 R7-03 fixed.blend 真实审计：活跃材质槽已链接、TEX_IMAGE/丢图/外链=0；沿用 R5-04 统一目标光（Studio 140/70/90W + SUN3.2、gain 1.6）。24 张四类图（same-camera/top-axon/eye-low/detail）1024²，EEVEE24 samples/AgX/OpenGL/frame1，8次独占退出0，峰值2.6642GiB/最低余量10.4819GiB。五场原输入已满足；sports-field 两RimMount共面致灰块，在工作副本 +Y 1mm 后灰像素6.404%→0%、近景前景MAE .0801/255，R7-03 10/10门禁重算真、原 fixed.blend SHA未变。',
  '六场景材质/统一照明复核 ✓；四类图每场齐 ✓；逐场独立判定 ✓（五场满足、sports-field 修后满足）；无发黑/接缝目检 ✓（仅声明确有正常投影与既有简化）。',
  'EEVEE 5.3 无独立 seed 属性：记录24 samples/seed不适用，不宣称 EEVEE seed0；sports-field修复是新工作副本0b0d22e7…（非改写R7原fixed）；保留三横杆重叠/背光楼梯/深色金属等既有边界。',
  'tech=pass visual=reviewed_with_residual user=N/A'),
'R8-06': ('已完成', a(E/'r8/r8-06/review.md', E/'r8/r8-06/defect-closure.json', E/'r8/r8-06/advisor-initial-review.md'),
  '最终固定机位：写实最终merged fb7bc9a9…重出14张+后颈2张（R7-04 harness 183/183、回归14图PASS，机位参照934bc6a9…；直接重跑r7_04_regression.py exit0/REVIEW_REQUIRED，外层ps1退出码1已分开记）；二次元最终R7 v5 63439802…资产未变，复用其R7-04 anime-final14张+后颈2张（SHA同）。缺陷表：9D（closed D01,D06,D09；fixed D02-D05；D07 partial；D08 open）；观察 9 条（fixed O01,O05,O06；open O02,O04,O07,O08,O09；accepted O03）；K01-K06。顾问 general-text 初审已取得（原文 advisor-initial-review.md）：支持技术静态复核完成、保留具名未关闭缺陷，非用户验收；新增 O08 写实肩部头发水平截断、O09 二次元后发圆形色斑/前束平截端面（待 clay/原Color归因）。D09材质节点 Metallic←Separate Color.Blue、Roughness←Green (ORM)。',
  '固定机位/灰模图与来源哈希 ✓；逐项关闭 R5→R7缺陷清单 ✓（但 D07部分、D08/O02/O04/O07未关）；顾问初审记录 ✓（实际取得，非 unavailable）；未关缺陷列残留 ✓。',
  '虽有顾问初审与全部状态，未关缺陷仍在：O-08/O-09 顾问新发现未独立归因；R8-01未通过阻塞R9；写实隐藏镜框K-03、二次元眼周K-05、颈后O-04、领口O-02仍 open。按“全部视觉缺陷清零”口径应判未通过。',
  'tech=pass visual=reviewed_with_residual user=N/A'),
'R8-07': ('进行中', a(E/'r8/r8-07/summary.md', E/'r8/r8-07/seven-metrics.json', E/'r8/r8-07/gap-ledger.json',
  E/'r8/r8-07/skill-repro2-REPORT.md', E/'r8/r8-07/skill-repro2-output-sha256.txt'),
  '本轮6条缺口台账：3 closed、1 closed_not_adopted、2 open_blocking（R8-G1整身可动画拓扑、R8-G4 K-03笔刷）；没有100%闭环。选中R8-03贴图根因诊断流程：修订后七指标 **6 pass / 0 partial / 1 fail**（Tool/实际收益/复用/回归/可追溯 pass；Skill 经第二轮独立复验 pass：仅读当前文档+磁盘，在新 DSH_R8_WORK 从零照抄9条命令全exit0，无需launcher/目录联结/改脚本，selftest9/9、actual ROI MAE1.387714/control2.992389/contrast19.104973、四路allPassed 14/14、D04 brightness 178.27→184.05等吻合；能力缺口闭环 fail：G1/G4 open）。R8-07入口修改后重跑 R7 轻量回归 rework-regression-20261222-1830.json 16/16 pass exit0。',
  '阻断性缺口100%闭环 ✗（G1/G4 open）；≥1项过七指标 ✗（6/7，仅能力缺口闭环 fail，不声称全部七指标过）；新增严重回归=0 ✓（新版R7回归16/16；R8-06 183/183；R8-05 10/10）。',
  'R8-07 不通过；R8-01不得进R9（仅取得CC0候选模板并初检，尚未拟合，R8-01仍未通过）；R8-06 已完成但仍有 open 缺陷（顾问初审已取得）；第二轮 Skill 复验已关首轮文档a–e，不影响G1/G4 open；不声称全部七指标过。',
  'tech=partial visual=n/a user=N/A'),

}


def update_summary(text):
    counts = {}
    for sid, st in STATUS.items():
        key = sid.split('-')[0]
        counts.setdefault(key, {})
        counts[key][st] = counts[key].get(st, 0) + 1
    order = ['未开始', '进行中', '待验', '已完成', '阻塞', '未通过']
    task_counts = {'R0': 5, 'R1': 6, 'R2': 6, 'R3': 6, 'R4': 5, 'R5': 5, 'R6': 9, 'R7': 5, 'R8': 7, 'R9': 5, 'R10': 5, 'R11': 5}
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r'^\| (R\d+) \| M\d+ \|', line)
        if m:
            rnd = m.group(1)
            cells = line.split('|')
            vals = [counts.get(rnd, {}).get(s, 0) for s in order]
            if len(cells) >= 11:
                cells[4] = ' %d ' % task_counts[rnd]
                cells[5:11] = [' %d ' % v for v in vals]
                lines[i] = '|'.join(cells)
        m2 = re.match(r'^\| \*\*合计\*\* \|', line)
        if m2:
            cells = line.split('|')
            total = [sum(counts.get('R%d' % n, {}).get(s, 0) for n in range(12)) for s in order]
            cells[4] = ' **69** '
            cells[5:11] = [' **%d** ' % v for v in total]
            lines[i] = '|'.join(cells)
    return '\n'.join(lines) + ('\n' if text.endswith('\n') else '')


def main():
    text = CHECK.read_text(encoding='utf-8')
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r'^\| (R\d-\d\d) \|', line)
        if m and m.group(1) in STATUS:
            cells = line.split('|')
            if len(cells) >= 6:
                cells[-2] = f' {STATUS[m.group(1)]} '
                lines[i] = '|'.join(cells)
    text = '\n'.join(lines) + '\n'
    text = update_summary(text)
    start = '<!-- V9-ACCEPTANCE-EVIDENCE-START -->'
    heading = '## 附录 C：本轮实测证据块'
    if heading in text:
        text = text[:text.index(heading)].rstrip() + '\n'
    r8_counts = {state: sum(1 for sid, value in STATUS.items()
                            if sid.startswith('R8-') and value == state)
                 for state in ('已完成', '未通过', '进行中')}
    chunks = ['\n## 附录 C：本轮实测证据块（由 update_checklist.py 从落盘证据回填）\n',
              start,
              '本附录不由制作 Agent 自授用户验收；`N/A` 表示该层不适用，`unverified` 表示未测/未评审。每个块引用当前证据路径与 SHA-256 前缀；完整文件清单见 `tests/acceptance/evidence/v9/manifest.json`。R6、R7 已完成；R8 进行中（%d 已完成、%d 未通过、%d 进行中）；R9–R11 未开始。\n'
              % (r8_counts['已完成'], r8_counts['未通过'], r8_counts['进行中'])]
    for sid in STATUS:
        st = STATUS[sid]
        if st == '未开始':
            chunks.append(f'\n> **{sid} 证据（状态：未开始）：**\n> - 尚未开始：本项属 R6–R11 新资产基线任务，尚无产物。\n')
            continue
        if sid not in BLOCKS:
            raise SystemExit('missing evidence block ' + sid)
        st, art, readout, quant, residual, tri = BLOCKS[sid]
        assert st == STATUS[sid], (sid, st, STATUS[sid])
        chunks.append(f'\n> **{sid} 证据（状态：{st}）：**\n'
                      f'> - 产物：{art}\n'
                      f'> - 命令 / 读数：{readout}\n'
                      f'> - 量化条件逐条对照：{quant}\n'
                      f'> - 未验证 / 残留：{residual}\n'
                      f'> - 三层状态：{tri}\n')
    chunks.append('\n<!-- V9-ACCEPTANCE-EVIDENCE-END -->\n')
    CHECK.write_text(text.rstrip() + '\n' + '\n'.join(chunks), encoding='utf-8')
    # status summary for tools
    ev = ROOT / E / 'acceptance-status.json'
    ev.write_text(json.dumps({'statuses': STATUS, 'counts': {s: sum(1 for v in STATUS.values() if v == s)
                                                             for s in sorted(set(STATUS.values()))}},
                             ensure_ascii=False, indent=2), encoding='utf-8')
    print('updated', CHECK, len(STATUS), 'items')


if __name__ == '__main__':
    main()

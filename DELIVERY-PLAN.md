# V9 Blender Agent 插件建模工程能力迭代 — 交付计划

## 目标与批准边界

- 产品目标：按 `docs/internal/blender-agent/blender-agent-technical-contract-v9.md` 完成 V9 内部建模工程能力迭代，并如实填写 `blender-agent-v9-acceptance-checklist.md`。
- 边界：公共 tool/op/界面/公开文档/内置 Skill 需产品授权；本轮只写 `tests/acceptance/v9/_internal_tools/`、`tests/acceptance/v9*`、`docs/internal/blender-agent/` 和 `tests/acceptance/evidence/v9/`。
- 验收真实性：`tech-pass`/`visual-pass`/`user-accepted` 三层分列；用户未看图不得记 `user-accepted`；盲评缺失不补分；不以离线测试代替视觉验收；不使用 `docs/internal/olds/`。
- 用户最新门控（2026-12-15）：**一轮中所有量化任务完成后才提交该轮截图与副产物；用户看过后才进入下一轮。**

## 当前轮次门控

| 轮次 | 量化完成状态 | 是否已提交用户审阅 | 说明 |
|---|---|---|---|
| R0 | 5/5 已完成；评分 76.1667（顾问+用户） | 用户已确认“R0可以结束了” | 已结束；未宣称视觉验收 |
| R1 | 6/6 已完成；评分 22.1250（顾问+用户） | 用户已确认“可以，你可以开始R2的推进了” | 已结束；未宣称视觉验收 |
| R2 | 6/6 完成；评分 42.0250（顾问 63.00/70.00/55.15 + 用户 28/20/16） | **已提交** `tests/acceptance/evidence/v9/round-review/R2.md` / `R2.html`（含评分与曲线） | 最终加权平均与 R0–R8 曲线已出；等待用户确认 R2 结束后进入 R3 |
| R3 | 6/6 完成；评分 38.6667（顾问 51.55/57.80/36.65 + 用户 38/32/16） | 用户已确认“同样流程继续去做R4吧” | 已结束；用户指出加权平均比 R2 下降约 4 分、自身给分小幅上涨，要求先认真请教顾问再推进 R4 |
| R4 | 5/5 已完成；**工程里程碑，无靶机评分**（顾问五维仅作工程评审参考 71.10 / 70.45 / 47.05 / 43.15） | 用户已确认结束（“产物并非靶机”） | 已结束；R4 不计入 R0–R8 靶机评分曲线（曲线停在 R3）；`scoring_kind=engineering_domain_review` |
| R5–R8 | 已有落盘候选/部分证据，但未过轮次门控 | 未提交 | 冻结，不推进、不展示为通过 |

## R1 完成记录（2026-12-15）

- R1-01：manifest v3 补齐 5 crop 的 file/size/sha256、修正 classroom P11 标签；19 tests；18/18、30/30 一致。
- R1-04：`preflight.py measure` + A/B/C 监控峰值；许可证 6 行来源/许可/离线/显存/尺寸/状态；低预算 refuse；19 tests。
- R1-05：事前冻结 A/B/C 三臂（`arms/bust/preregistration.sha256`），真实 B Hunyuan3D-2mv → 减面 0.25 → 投影；三臂 4 视图、失败样例与预算修订留证；盲评/比较仍 not_run/BLOCKED。
- R1-06：内部 Skill 文档 + runner；独立执行者文档复跑 PASS + Blender 5.3 消费回执；§1.3 七指标见 `evidence/v9/workflows/seven-metrics.json`。

## 已完成基线（仅作事实引用）

- R0 全部 5 项完成：台账、03 基线 15/15、能力 55 行、12 条缺口台账、12/12 复现。
- 内部工具：`reference_pack.py`、`preflight.py`、`similarity.py`、`review_pack.py`、`texture_content_report.py`、`retopo_adapter.py`、`deformation_probe.py`、`quality_gate.py`、`package_checks.py`。
- 全量证据索引：`tests/acceptance/evidence/v9/manifest.json`；清单证据块见 checklist 附录 C。

## 决策与风险

- 2026-12-15：不将后续轮次已生成的候选，作为已获用户审阅或已验收；严格按用户门控串行提交。
- 风险：B 臂 Hunyuan3D 2mv 许可有地域/100 万 MAU 条款；运行前走预检，失败即记阻塞不伪造结果。
- 风险：AI 盲评的 3 名评审并非人类，视觉状态一律标 `AI independent`，正式 `visual-pass` 待用户/产品确认。

## 下一轮入口

R4 已结束（2026-12-15）。R4 是 M4 工程里程碑：审查产物（拓扑对照、绑定素体姿态）不是靶机，**无靶机评分，不计入 R0–R8 靶机评分曲线**（曲线停在 R3）；顾问五维只作工程评审参考。

R4 已知边界：重建片未缝回原网格；绑定夹具是程序化 organic base 且服装只有躯干带；R4-04 已 30/30 通过，但未做「换实例替换」依赖图回读与跨场景复用。
用户 2026-12-15 确认“按同样流程和要求继续去做R5”，R5 已开始。

## R5 状态（2026-12-16）：4/5，未评分

| ID | 状态 | 关键结论 |
| --- | --- | --- |
| R5-01 | 已完成 | R3 涂装靶机四路 + Tripo 头三路（image/glb/material）全 pass；场景 0 贴图记 n/a；空图/近黑负例 fail |
| R5-02 | 已完成 | Tripo 头 9 区（皮肤/头发/镜框金属/镜片/眼三分/唇/眉睫）+ R3 涂装身体 5 槽（针织/牛仔/皮革/头发/皮肤）；两套光；GLB 回读一致 |
| R5-03 | **未通过** | NPR 管线（三阶 toon + 2px 描边 + 色板）跑通，但二次元资产两次都分区不成立：v2/v3 贴图无花饰（金色 0.095%）；本地 2mv+PaintPBR 生成版花饰 0.2082% 但扩散渐变贴图无法按颜色分区（阈值/平滑/锚点三法均失败） |
| R5-04 | 已完成 | 6 场景 studio vs 目标光 24 张全 pass，studio 重放 MAE=0 |
| R5-05 | 已完成 | 七指标：四通道 + 语义分区（UV 采样/平面拟合/深度缓冲/薄壳）+ NPR/描边/色板；刘海深色像素 luma<0.08 24.67%→0.71%（基线 0.99%） |

**门控**：R5 未达 5/5，**不评分、不进 R0–R8 曲线**。R5-03 需要「手绘分层贴图的二次元资产」或「人工 ID map」，二者都超出当前自动化边界（2D 生图由用户独占）。

## R6 状态（2026-12-17）：9/9 已完成（工程靶机，独立 scoring_kind，不入相似度曲线）

- 9/9 已完成；顾问终审 `closed_after_advisor_final`（`tests/acceptance/evidence/v9/round-review/R6.md`、`R6-scoring.json`）。
- 要点：R6-01 `tests/acceptance/v9/_internal_tools/native_channel.py`；G1 RMSE 71.15%、G2 MAE 99.79%、G4 必过；R6-04 返工 A 关闭；R6-08 六场缺陷清查（4 reference_unconfirmed）；R6-09 七指标 pass。
- 验收总数 69：已完成 42 / 未开始 27（R7–R11）。
- R6 之后持久化：17 个受控 op（`sculpt.stroke` / `paint.image_stroke`）+ 内置 Skill `references/native-editing.md` + 公开文档。

## R7 状态（2026-12-18）：**返工中**（4 已完成 + 1 未通过；未关闭前不进 R8）

目标：M7 高模装配与拆件。

- **R7-01 已完成**（写实 + 二次元两路线）：两件 merged 都是在工作副本上重做的接合体，整网格开放边 0 / 非流形 0 / 重复面 0 / 连通域 1；头身比写实 -0.033%（hair-top 口径）、二次元 0.001%（by construction，另报 side 参考 0.419%）；4 姿态翻面写实 0 / 二次元 3（6.89 M 面）。如实残留：接缝遮挡部分达成（写实前 10.1%/后 10.6%/左 19.9%/右 20.5% 可见）、二次元颈后横向分界线 `neck_back_hair_seam`。
- **R7-02 未通过**：两路线拆件跑通、皮肤 open/nm/dup 全 0、拆件前后非修改区 MAE ≤7e-6（阈值 1/255）4/4 通过、保存重开 identical=True；但验收行「独立隐藏、替换、重新装配可复现」不成立——写实 5/7、二次元 4/7 个部件通过独立隐藏验证，两条线的双眼与二次元的镜框隐藏后画面零变化（无眼窝、眼与镜框只存在于贴图，重建几何埋在壳内）。另有负例灵敏度不足（GLASSES 0.009×、HAIR 0.554×）与 cross-neck 判据假设不成立。9 条 open_failures 原样保留，未调阈值/判据。R8 入口 = 用原 mesh 分离出可暴露的眼/镜几何后重判，**不得靠更换判据关闭**。
- **R7-01 有一处对验收行的字面偏离**：二次元 body 头发与裙面焊在同一张壳上，删发会撕出 17 个洞，故保留 body 发壳、未执行「移除重复发壳」；合并件同时带两套发量。要严格按字面执行需 R8 先做壳**分离**而非删除。
- **R7-03 已完成**：六场逐场修复，floating 359→0、sunk 4→0、面板 30/30、通道 6/6；canteen / sports-field 为 PASS_WITH_PENDING（4 条 `reference_unconfirmed` 未消）。
- **R7-04 已完成**：固定六类图 + `neck_closeup` 工装（183 项断言），两路线各 14 张正式图；缺陷关闭表 9 条 = closed 1 / still_open 3 / deferred 2 / not_verifiable 3；复核中发现并回修的 O-01（二次元胸口破坏）已 fixed。颈后接合环无机位覆盖，须引用 R7-01 的 `after_neck_back_tex.png`。
- **R7-05 已完成**：7 条阻断性缺口全部闭环；选定 `r7_03_common.py` 支撑链模型七指标 7/7（含独立执行者按文档 0 额外口述复现成功）；回归 3/3 exit 0，新增严重回归 0。持久化产物：内部 Skill 文档 `docs/internal/blender-agent/v9-assembly-workflow.md`。
- 验收总数 69：已完成 46 / 未通过 1 / 未开始 22（R8–R11）。

### R7 返工（2026-12-18 09:30 起，用户裁定「未完成不得进 R8」）

| 返工 | TASK_ID | 要解决 |
| --- | --- | --- |
| R7-02 写实线 | R7-02-REAL-FIX | 挖眼窝让眼球露出、镜框贴面（或按实测明确取消该部件），翻掉 3 条功能失败 |
| R7-01 二次元 | R7-01-ANIME-FIX | body 发壳从裙面**分离**（不是保留）+ O-05 领口暗带归因与修复 |

- 队长实测依据：源件 3133 个连通域里**没有眼球几何**（最近顶点 6.09 / 8.33 cm 外）；merged 件里眼球中心埋在面部表面**下方 19.75 / 19.12 mm**。
- 返工完成后再重跑 R7-04（二次元重出图）、R7-05（回归纳入返工脚本）、门控与 checklist。
- 过程细节见 `docs/internal/blender-agent/v9-r7-status.md` §19。

# 如何验证与反馈问题

## 如何确认插件工作正常

1. **检查安装与启用状态**：在 **设置 → UI 测试** 打开你要使用的环境总开关与软件卡片开关，点击卡片上的 **「诊断」**，确认检查结果为「正常」。
2. **跑一遍实际操作**：
   - 如果是 **Web**：跟着 [Web 新手图文教程](web/tutorial.md) 启动内置练习页，让 AI 打开页面、填写订单号并截图。
   - 如果是 **3D（Blender）**：在调试面板切换到「3D 视图」，确认能看到默认立方体并能拖动旋转视角。

## Blender 功能与证据检查

先调用 `blender_capabilities` 查看工具、逐 op 支持、成本画像与实际就绪。连接成功后按 [工具与断言](three-d/blender-agent.md#验证与证据) 读回目标身份、场景与几何，再采集 `live` 和 `inspection_sheet`。含 `VIEW_3D` 的工作区可采集四视图；`rendering/compositing` 没有 `VIEW_3D` 时，`inspection_sheet` 默认返回 `CAPABILITY_UNAVAILABLE`，只有传 `restoreWorkspaceOnCapture=true` 才会临时切到 `modeling` 后恢复原工作区。重复四视图帧会被拒绝，不能把伪四视图当作证据。

按任务补充专业证据：材质检查槽位/贴图/Principled 连通与标量容差，动画检查时间轴和多帧位移/角变化，装配检查支撑/包含。参考制作先检查 [whitebox_v2 的 mask 与平面标定](three-d/reference-analysis.md)，再用相同视角产物运行 `reference_diff` 并查看差异图。缺证据一律 `unknown` 加 `limitation`，不能报告通过。

### material、animation、rig、assembly 的正反例口径

| kind | 可以 `pass` 的正例 | 明确 `fail` 的反例 | 证据不足时 |
| --- | --- | --- | --- |
| `material` | 每个选定材质槽都有材质，空槽数符合预期；Principled 节点存在且输出连通；贴图存在且 `imageExists` 符合预期；未连接的 roughness/metallic/baseColor 在容差内，`minSmoothRatio` 达标。 | 读回的槽位数、空槽数、Principled 连通、贴图存在或未连接标量明确违背 `expected`。 | 连接了程序化输入而只有默认标量、材质图被截断、缺少贴图列表或请求槽不存在时为 `unknown`，不能用默认值代替表面证据。 |
| `animation` | 时间轴起止有效，Action 非空，关键帧数达到 `minKeyframes`；位移/旋转断言有至少两个完整请求帧，未裁剪、未截断且样本单位四元数有效，实际变化达到阈值。 | 时间轴/Action/关键帧明确不满足期望，或完整样本的位移/旋转低于阈值。 | sampleFrames 被裁剪、样本截断/缺帧、缺骨骼或无法取得单位四元数时为 `unknown`。 |
| `rig` | 目标网格有 `rig` 读回，非空 `expected` 中每个字段完全相等。例如 `expected={unweightedVertices:0}` 对读回 0 通过；可检查 armatures、vertexGroups、maxWeightNormalizationDeviation。 | 同一期望遇到 unweightedVertices 大于 0 失败；目标存在但无 rig 记录、expected 为空或任一字段不相等也会失败。rig 当前逐字段严格比较，不应用数值容差。 | 目标未出现在观察中时为 `unknown`；目标存在却缺 rig 记录不走缺证据降级。 |
| `assembly` | 提供 `reference`，且关系表对 `expected.support` 或 `expected.contains` 给出布尔值并与预期相等。`relations.evidence.method` 为 `world-aabb+evaluated-mesh-bvh-raycast@0.005m`，但 BVH 窄相只用于 support 候选；`noOverlap/contact/clearance/contains` 仍是世界 AABB 关系，contains 是包络包含。 | 关系证据是明确布尔值但与预期相反。 | 缺 reference、`insufficient-bounds-evidence`、`support:null` 或其他关系缺失时为 `unknown`；support 窄相只在被支撑物底面做 5×5 下方向采样，不检测侧向支撑。 |

用 [面板暂停/恢复与二次确认回滚](three-d/debug-panel.md#agent-与人类同屏) 检查人类共控及回滚后的真实场景；资源载入检查 [路径、格式与大小守卫](three-d/assets.md)。需要可复核的自动检查时，仓库提供 [工具契约测试](../tests/acceptance/blender-v6-tools.mjs)、[参考分析测试](../tests/acceptance/blender-reference-v2.mjs)、[面板控制测试](../tests/acceptance/blender-v6-panel-control.mjs)、[Spec 测试](../tests/acceptance/blender-v6-spec.mjs) 与 [遥测测试](../tests/acceptance/blender-v6-telemetry.mjs)。这些检查的通过范围以实际输出为准，纯契约测试不证明当前机器的 Blender 运行状态。

## 看懂验证报告里的常见状态

如果你运行了自动化验证脚本或查看验收报告，常见结果含义如下：

| 词条 | 含义 |
| --- | --- |
| **通过（PASS）** | 必需检查全部执行并通过 |
| **失败（FAIL）** | 存在不满足预期的检查项 |
| **未运行（NOT_RUN / SKIP）** | 因缺少对应环境或前置条件而未执行——**未运行不算通过** |

## 遇到问题怎么反馈

如果遇到可复现的异常或错误，欢迎提交 issue，并附上以下信息以便定位：

1. 使用的 DSH 版本、操作系统，以及目标软件版本（如 Chrome/Edge 或 Blender 版本）。
2. 你在哪个环境下操作、做了哪几步操作（复现步骤）。
3. 你预期看到什么结果、实际看到了什么结果（如诊断窗中的提示语或截图，注意先去除账号密码、令牌等敏感信息）。

## 开发者验证、客户端构建与贡献指南

如果你要运行仓库的自动化契约测试、修改前端面板源码并打包 `dist/client.js`，或准备提交 PR，请查阅开发者文档：

- **[验证、客户端构建与贡献规范](developer/verification.md)**
- **[Web 自动化验收套件指南](web/verification.md)**

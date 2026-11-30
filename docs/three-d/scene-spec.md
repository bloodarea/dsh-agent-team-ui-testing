# Scene Spec 派生断言与实测对账

日常建模可以直接使用 brief；需要硬尺寸、支撑、嵌套、拓扑预算等约束时，可使用轻量 Scene Spec。规格创建、读取、提交与应用沿用 [Blender 工具](blender-agent.md#工具能力与参数)；派生与对账是可供集成方调用的 JavaScript helper，不是新增工具 action。

## 派生 verify 断言

[deriveVerifyAssertions](../../targets/three-d/spec/derive-checks.js) 接收 `scene` 与可选 `{toleranceM=0.002}`，返回 `{assertions, skipped}`：

```js
import { deriveVerifyAssertions } from '../../targets/three-d/spec/derive-checks.js';
const { assertions, skipped } = deriveVerifyAssertions(scene, { toleranceM: 0.002 });
```

将 `assertions` 交给 `blender_verify`，按来源补齐目标身份或产物身份。支持从部件尺寸、硬尺寸约束、接地、接触、间隙、支撑/包含和三角面约束派生可执行检查；缺失、未解算或相互冲突的要求进入 `skipped`，包含 `path` 与 `reason`。调用方必须审阅 `skipped`，空断言列表不证明规格已满足。

## 只读对账

[reconcileSpec](../../targets/three-d/spec/reconcile.js) 接收原 Spec、真实 `blender_scene_query` 读回与选项，返回 `{satisfied, drifted, missing, patch, history}`：

```js
import { reconcileSpec } from '../../targets/three-d/spec/reconcile.js';
const report = reconcileSpec(scene, observation, {
  toleranceM: 0.002,
  at: observationTimestamp,
  operator: operatorIdentity,
  observationSha256
});
```

`at` 必须是调用方提供的有效 ISO 时间戳；示例变量来自当前观察与操作者上下文。尺寸依据 `dimensions` 或 `bboxWorld`，空间关系依据观察中的关系证据；先收齐分页，检查 `truncated` 与 `complete`，局部观察不能证明未返回部件缺失。

| 结果 | 用途 |
| --- | --- |
| `satisfied` | 实测在容差内的要求 |
| `drifted` | 偏离的要求及测量差值、方向 |
| `missing` | 完整观察中缺少的部件，或缺失的必要测量/关系证据 |
| `patch` | 根据测量提出的增量修改建议 |
| `history` | 对账上下文与变更理由记录 |

两个 helper 都不自动写入 Spec、场景或修订存储。先审阅测量、缺失项和建议，再通过已有规格提交接口显式应用选定补丁。不得把对账建议当作自动接受偏差的授权，也不得把缺证据解释为通过。

## 验证

核对派生断言能被 `blender_verify` 消费、`skipped` 中每项都有原因；比较对账前后的输入对象，确认未被修改；用已知尺寸与拓扑读回核对 `satisfied/drifted/missing` 的归类，并确认建议补丁仅在显式提交后生效。自动检查入口为 [Spec 测试](../../tests/acceptance/blender-v6-spec.mjs)。

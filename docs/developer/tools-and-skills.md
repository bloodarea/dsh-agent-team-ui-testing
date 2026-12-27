# Tools 与 Skills 实现机制

本页说明插件内部如何装配、注册、隔离与按需披露 **Tools** 与 **Skills**。面向使用者的能力大纲与各环境入口见 [Tools 与 Skills 概览](../tools.md)。

## 1. Tools 组织与注册链路

插件由 **Host 组合根**（[`integration/cross-environment.js`](../../integration/cross-environment.js)）与**环境注册目录**（[`core/environments.js`](../../core/environments.js)）协同装配所有工具定义：

| 层级 | 实现位置与标识 | 职责与边界 |
| --- | --- | --- |
| **环境中立入口** | `ENV_NEUTRAL_TOOLS`（`browser_tools`、`browser_state`、`browser_capabilities`） | 在任何配置（含所有环境关闭）下保持注册与准入，用于发现能力组和解释禁用/拒绝原因，不启动目标运行时。 |
| **环境注册项声明** | `EnvironmentEntry.operations` / `tools` / `surfaceAvailable` | 各环境在自己的目录声明工具定义、能力映射（`capability`）和执行类别（`executionClass`）；Web 工具定义位于 [`targets/web/tools.js`](../../targets/web/tools.js)，3D（Blender）位于 [`targets/three-d/environment.js`](../../targets/three-d/environment.js) 与 [`targets/three-d/tools.js`](../../targets/three-d/tools.js)。 |
| **全局注册面（声明上限）** | `declarableToolNames()` + `syncToolVisibility()` | 只注册「已启用环境并集且 `surfaceAvailable === true`」的工具。被禁用或未实现环境不会把 schema 带入模型请求。 |
| **逐步准入（按 Agent）** | `ctx.tools.register(def, { when })` | 每个模型 step 由 `when(agent)` 计算 `toolAdmitted(agent, name) && disclosure.disclosed(agent, name)`，只发送当前会话所属环境、且该 Agent 已激活分组的工具定义。 |
| **执行期二次校验** | `assertToolAllowed(agent, name)` | 即使历史消息残留旧工具名或旁路调用，执行前仍按当前 `ConfigSnapshot` 复检，不满足时拒绝（`ADAPTER_DISABLED`）。 |

### 注册、发送与执行是三个独立判断

1. **注册**：插件向 DSH 注册了工具定义（受已启用环境并集约束），不等于当前模型请求已携带该工具。
2. **发送**：当前 step `when(agent)` 通过（环境匹配 + 能力准入 + 披露组已激活），定义才进入本次模型请求；本步激活只从**下一 step** 生效。
3. **允许调用**：模型命中本步 `toolSet` 后，仍需通过作用域、目标身份/代次、租约、授权及参数校验；调用成功也不自动等于业务断言通过。

通用参数声明规则与模型网关兼容性见[工具参数 Schema 与网关兼容性](tool-parameter-schemas.md)；按任务分步激活能力组的细节见[按任务披露工具机制](tool-disclosure.md)。

## 2. Skills 组织与发现链路

插件通过 DSH `skills.registerProvider` 注册环境感知的 Skill 提供者（[`integration/cross-environment.js`](../../integration/cross-environment.js) 的 `registerSkills()` 与 `SKILL_DEFINITIONS`）：

| 维度 | 机制 | 说明 |
| --- | --- | --- |
| **公共规则（环境中立）** | `ui-testing-common`（`environment: null`） | 在所有环境下均可见。定义六轴就绪区分、目标身份门禁、证据五元组、人类标注读取优先级、判定门禁与安全边界。 |
| **环境专属 Skill** | `environment`（可选加 `provider`）门禁 | 仅当当前会话解析到对应环境且总开关开启（如有 `provider` 约束，还需 `isProviderEnabled()` 为真）时，`list()` 与 `get()` 才暴露该 Skill。 |
| **test-only 夹具 Skill** | `testOnly: true` | 仅在设置 `DSH_UI_TESTING_TEST_HOOKS=1` 或 `DSH_UI_TESTING_ALLOW_TEST_ENV=1` 时可见；生产默认不可见。 |
| **配置变更失效** | `invalidateSkills()` | 切换环境、开关或运行环境时刷新目录；**已注入当前对话历史的正文不会自动撤回**，切换只影响后续发现与新会话。 |
| **旧宿主回退** | `skills.register` | 当旧版 DSH 宿主不提供 `registerProvider` 时，仅回退注册 Web Skill，不把环境专属 Skill 注册为全局条目。 |

## 3. 各目标环境专有文档

- **Web（`web`）**：[Web 工具与 Skill](../web/tools.md)（45 个 `browser_*` 工具 + `ui-testing-web` Skill）
- **3D / Blender（`three-d`）**：[3D（Blender）工具与 Skill](../three-d/blender-agent.md)（13 个 `blender_*` 工具 + `blender-director` Skill）
- **Android（`android`）**：[Android 工具与分层能力](../android/tools.md)（`android_*` + `ui-testing-android` Skill）
- **测试夹具（`fake`）**：[测试夹具（fake）工具与 Skill](../fake/tools.md)（`browser_fake_probe` + `ui-testing-fake` Skill）
- **公共规则原文**：[`skills/ui-testing-common/SKILL.md`](../../skills/ui-testing-common/SKILL.md)

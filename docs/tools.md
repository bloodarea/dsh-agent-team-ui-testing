# Tools 与 Skills 概览

为了让 AI 助手安全、准确地帮你操作不同软件，插件把能力拆成了两样东西：

- **Tools（工具）**：AI 实际调用的"手和眼"——比如打开网页、点击按钮、截图、抓网络请求，或者在 Blender 里创建物体、保存工程。
- **Skills（操作手册）**：内置给 AI 看的"工作指南"——教 AI 先检查什么、怎么留存证据、什么情况不能乱下结论。所有环境共享一份公共规则 [`ui-testing-common`](../skills/ui-testing-common/SKILL.md)，不同环境还会自动加载各自专属的手册。

插件为当前会话选中的目标环境提供对应工具和手册。切换到 Web、3D（Blender）或 Android 时，后续模型请求使用相应的工具和 Skill。

## 切换当前会话的目标环境

Agent 可以随时调用 `environment_switch {"action":"list"}` 查看当前视图和可用环境，包括会话处在默认视图时。调用 `environment_switch {"action":"select","environment":"web"}` 即可切到 Web，同一会话的调试面板会自动跟随。`three-d` 选择 3D，`android` 选择 Android，`default` 返回空视图。

设置页决定每个环境是否启用，以及它使用的具体软件。例如，选择 `web` 后会采用设置页启用的浏览器实现。环境或运行实现不可用时，工具返回原因并保留当前选择。切换只更新选择，后续工具调用使用新环境。

## 各目标环境的 Tools 与 Skills

点击右侧链接查看对应环境的完整工具清单、功能分类、使用限制和内置 Skill 说明：

| 目标环境 | 状态 | 有哪些 Tools（及分类） | 内置 Skill（操作手册） | 查看详情 |
| --- | --- | --- | --- | --- |
| **Web（浏览器网页）** | 已支持 | **45 个 `browser_*` 工具**（44 个执行工具 + 1 个发现入口 `browser_tools`）：涵盖页面控制与查状态、点按与填表、截图对比、动画过程分析、网络抓包、安全检测、标注与多标签管理 | `ui-testing-web`（主手册 + 分层参考 + 场景配方 + 输出模板） | [Web 工具与 Skill](web/tools.md) |
| **3D（Blender）** | 已支持 | **13 个 `blender_*` 工具、17 个受控 op**：涵盖发现诊断、暂停/检查点/可选租约、工程全生命周期、图片/HDRI 受控载入与导入导出、节点/动画/物理查询、受限脚本与 Macro 建模、原生笔刷（`sculpt.stroke` / `paint.image_stroke`）、规格修订、白盒参考分析与比对、同屏视图、四视图采集、专业断言与作业管理 | `blender-director` 目录共 **14 条目（1 Director + 9 System + 4 Workflow）**，流程覆盖人物、场景、道具和已有模型修改（`model-editing`） | [3D（Blender）工具与 Skill](three-d/blender-agent.md) |
| **测试夹具（fake）** | 仅测试 | **1 个**测试探针 `browser_fake_probe`（配合公共诊断入口，仅用于开发自测） | `ui-testing-fake`（仅契约检查用） | [测试夹具（fake）工具与 Skill](fake/tools.md) |
| **Android 原生应用** | 已接入，默认关闭 | `android_*` 工具覆盖设备与目标管理、截图、原生树与输入、静态对比、帧采样和代理事件 | `ui-testing-android` | [Android 工具与分层能力](android/tools.md) |
| **其余环境**（桌面、TUI、小程序、游戏等） | 规划中 | 公共诊断入口说明当前状态 | 共享公共规则 `ui-testing-common` | [支持哪些目标环境](target-environments.md) |

## 为什么 AI 对话里一开始只看到几个工具？

为了不让模型一次性背几十上百个工具说明、降低出错率并节省上下文，插件采用了**按任务分步启用（按需披露）**的方式：每次对话刚开始只提供发现入口和状态检查，AI 需要做点击、网络或视觉对比等操作时，会自动先激活对应的工具组，从下一步开始使用。

## 开发者与技术详情

如果你需要了解工具注册面、按会话准入、Skill 过滤逻辑和参数 Schema 规范，请查看开发者目录：

- [Tools 与 Skills 实现机制](developer/tools-and-skills.md)
- [按任务披露工具机制](developer/tool-disclosure.md)
- [工具参数 Schema 与网关兼容性](developer/tool-parameter-schemas.md)

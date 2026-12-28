# 按任务分步披露工具简介

Web、3D（Blender）与 Android 环境默认提供发现入口与状态诊断工具。Agent 根据任务使用 `browser_tools`、`blender_tools` 或 `android_tools` 分组激活工具，从下一步请求开始生效。Android 工具组见 [Android 工具与分层能力](android/tools.md)。

- **普通用户**不需要手动操作这些工具，AI 会根据任务需要自行按组开启。
- `environment_switch` 在所有视图可见。空视图仅提供这个插件入口。Android 初始另有 `android_tools`、`android_capabilities`，Blender 初始另有 `blender_tools`、`blender_capabilities`，Web 初始另有 `browser_tools`、`browser_state`、`browser_capabilities`。切换视图会清空此前激活的分组。
- 读取能力或查询 `status` 不展开执行工具。调用 `android_tools` 并传入 `{"action":"activate","groups":["t2"]}` 后，下一次模型请求可用结构化交互工具，包括批量填表和滚动查找。其他 Agent 的选择保持不变。

## Blender 能力组

`blender_tools` 的 action 为 `status` 与 `activate`；后者接收 `groups`，在下一步请求披露工具。`blender_capabilities` 同时常驻可见。6 个组仍覆盖 13 个 `blender_*` 工具；动作归属由工具决定，动作扩展不会增加工具数。

| 组 | 披露工具与动作范围 |
| --- | --- |
| `project` | `blender_project` 的查询、新建、打开、保存、另存、重载、关闭、导入与导出；`blender_control` 的暂停/恢复、检查点/回滚及兼容租约动作 |
| `scene` | `blender_scene_query` 的全部查询 kind；`blender_scene_apply` 的基础 op、Macro 与受限脚本；`blender_spec_apply`；`blender_control` |
| `view` | `blender_view` 的 `get/set/focus/preset/restore`；`blender_capture` 的同屏、检查表、渲染和兼容来源；`blender_control` |
| `reference` | `blender_reference_analyze`；`blender_spec_revision` 的 `create/get/commit` |
| `verify` | `blender_verify` 的断言与报告；`blender_capture` 的全部来源 |
| `jobs` | `blender_job` 的 `status/result/cancel` |

每个激活组都附加 `blender_job`。披露仅决定模型是否收到工具定义，不授予目标写入权限，也不启动实例；直接调用、显式参数校验和暂停边界见 [Blender 工具与 Skill](three-d/blender-agent.md#免租约直调与显式参数校验)。

- **开发者**如需了解工具组划分（Web 5 组共 45 个工具、3D 6 组共 13 个 `blender_*` 工具）、`WeakMap` 生命周期、错误码与复现测试，请查阅：
  - **[按任务披露工具机制（开发者文档）](developer/tool-disclosure.md)**
  - **[Web 工具与 Skill](web/tools.md)** · **[3D（Blender）工具与 Skill](three-d/blender-agent.md)**

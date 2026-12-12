# 3D 目标环境文档

3D（`three-d`）用于观察和编辑三维场景。Blender 面板提供工作区工程选择、九个 Blender 工作区、时间轴、原生编辑器浮窗、显示设置、偏好与参考图库，以及选择、菜单、旋转、平移和缩放。Agent 与面板共用同一实例，工具的工作区、着色和视角变化同步可见。

Agent 侧提供 **13 个 `blender_*` 工具、15 个受控 op**；`blender-director` 目录登记 **13 条目（1 Director + 8 System + 4 Workflow）**，流程涵盖人物、场景、道具和已有模型修改。

| 主题 | 文档 |
| --- | --- |
| 调试视图、同屏与四视图采集 | [Blender 纯视口](debug-panel.md#agent-与人类同屏) |
| 运行时安装与 GPU 配置 | [Blender 运行时配置](blender-runtime.md) |
| kit 14 个子模块 | [dsh_blender_kit](blender-runtime.md#dsh_blender_kit) |
| 图片与 HDRI 受控载入 | [安全载入图片与 HDRI](assets.md) |
| 参考图尺度、白盒分析与视觉比对 | [白盒参考图分析](reference-analysis.md) |
| 规格派生断言与只读对账 | [Scene Spec](scene-spec.md) |
| 调用、阶段与质量测量 | [结构化遥测](telemetry.md) |
| 受限脚本、预算与检查点 | [AST 沙箱](blender-runtime.md#scriptexec-与-ast-沙箱) · [checkpoint 与 rollback](blender-runtime.md#checkpoint-与-rollback) |
| Agent 工具与双轨控制 | [Blender Agent 工具与 Skill](blender-agent.md) |
| 已有模型修改 | [model-editing 工作流](blender-agent.md#内置-skill-与-model-editing-工作流) |
| 外置 AI 模型与可选 Skill | [外置 AI 资产 Skill 安装与选配指南](external-ai-assets.md) |
| 工具 action 和 op 参数 | [Blender 参数速查](../tool-parameter-schemas.md#blender-参数参考) |
| 插件安装 | [快速开始](../getting-started.md) |
| 环境定义与配置 | [目标环境定义与配置入口](../target-environments.md) |

Blender 纯视口支持 Linux 和 Windows Host。Linux 使用 Xvfb，Windows 使用独立 Win32 桌面；安装、握手、场景和出图分别按能力诊断与实际证据判断。

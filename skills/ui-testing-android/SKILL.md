---
name: ui-testing-android
description: 调试已授权 Android 原生应用、真机与模拟器。检查 USB、Wi-Fi、ADB、设备标签和前台状态，操作控件、表单与手势，分析标注、截图回归、动画、代理请求、崩溃、ANR、帧耗时、内存及自建应用测试接口。用 android_capabilities 判断当前目标可用能力。
---

# Android 调试与取证

配合 `ui-testing-common` 使用。按链接相对本 Skill 所在目录读取 Markdown，只加载当前任务需要的资料。

1. 确认用户授权的测试应用、设备和预期。用 `environment_switch` 确认 `android` 环境，调用 `android_capabilities` 查看依赖、设备、标签及本 Agent 的披露目录。无入口先查 [连接](references/scenarios/device-connection.md)。
2. 只激活目录中存在的组，例如 `android_tools {"action":"activate","groups":["p0","t1"]}`。下一次模型请求按披露的参数调用。`android_tools {"action":"status"}` 查看选择。切换环境后重新发现。
3. `android_tabs` 列表确认 `tabId`、`generation`，`android_status` 核对包名和 Activity。操作前检查 `android_control`，冲突或目标变化即停。清数据、卸载、覆盖安装、改设备配置或测试状态须有相应授权。先读基线，派发后独立验证，最后恢复配置、释放租约。详见 [工作流](references/core/workflow.md)。

## 按任务选组和资料

| 任务 | 按需追加组 | 操作资料 |
| --- | --- | --- |
| 连接、切设备、接管 | `p0` | [基础设施](references/tiers/p0.md) · [多设备](references/scenarios/multi-device.md) |
| 进入页面、点击登录、填写表单 | `t2`、`t1` | [结构化交互](references/tiers/t2-structured.md) · [功能验证](references/scenarios/functional.md) · [表单](references/scenarios/form-input.md) |
| 拖动、长按、输入 | `t1` | [程序化操作](references/tiers/t1.md) · [手势](references/scenarios/gestures.md) |
| 用户圈选、错位、遮挡、截断 | `p0`、`t2`、`t3` | [标注](references/scenarios/annotations.md) · [静态视觉](references/tiers/t3-static-visual.md) · [回归](references/scenarios/visual-regression.md) |
| 字体、方向和分辨率 | `p0`、`t1`、`t3` | [屏幕适配](references/scenarios/screen-adaptation.md) |
| 登录超时、重复提交、弱网 | `network`、`t1`、`p0` | [网络](references/scenarios/network.md) · [网络与状态](references/core/network-and-state.md) |
| 闪退、ANR、异常日志 | `trace`、`t1` | [异常](references/scenarios/crash-and-anr.md) · [报告](references/templates/report-template.md) |
| 闪烁、卡顿、跟手 | `t4`、`trace`、`performance` | [动态行为](references/tiers/t4.md) · [动作采样](references/scenarios/visual-motion.md) · [判定](references/core/dynamic-visual.md) · [性能](references/scenarios/performance.md) |
| 内存增长、应用状态、调用耗时 | `memory`、`runtime`、`trace` | [内存](references/scenarios/memory-analysis.md) · [堆](references/scenarios/heap-analysis.md) · [状态](references/scenarios/runtime-watch.md) · [埋点](references/scenarios/instrumentation.md) |
| 场景切换、加载及释放 | `resource`、`memory`、`runtime` | [资源检查](references/scenarios/resource-inspection.md) · [生命周期](references/scenarios/resource-lifecycle.md) · [关联](references/core/runtime-correlation.md) |
| 数值搜索、地址读写、指针链、冻结、Hook、注入、代码补丁 | `native`（同时需要 `p0`；**依赖 Frida**，缺少时明确降级为不支持） | [进程级能力](references/scenarios/native-process.md) · [公开说明](../../docs/android/native.md) |

框架适配见 [平台边界](references/platforms/index.md)。核验时查 [能力、操作与证据契约](references/contracts/index.md)，交付时按 [结论门槛](references/core/verdict.md) 和 [用例及报告模板](references/templates/index.md) 记录。现场说明见 [调试视图](../../docs/android/debug-panel.md) 和 [真实设备验证](../../docs/android/verification.md)。

# 支持哪些目标环境

「目标环境」指的是你要让 AI 调试或测试哪一类软件界面（比如浏览器网页、3D 软件、桌面应用或手机应用）。

在 DSH 的 **设置 → UI 测试** 里，每个目标环境对应一个分组。你可以在调试面板右上角切换当前会话，也可以让 Agent 调用 `environment_switch` 切换同一项选择。

## 目前支持的环境

| 目标环境 | 对应软件 / 界面 | 当前状态 | 说明与入口 |
| --- | --- | --- | --- |
| **Web** | 浏览器网页（Chrome / Chromium / Edge） | **已支持** | 具备完整调试面板与 45 个 `browser_*` 工具，详见 [Web 使用指南](web/index.md) · [浏览器配置](web/browser-runtime.md) |
| **3D** | Blender（Linux / Windows） | **已支持** | 具备独立桌面/无干扰视口与 13 个 `blender_*` 工具，详见 [3D 使用指南](three-d/index.md) · [3D 工具与 Skill](three-d/blender-agent.md) |
| **Android 原生应用** | 真机或模拟器上的 Android Views / Jetpack Compose 应用 | **已接入** | 默认关闭，启用后通过 ADB 连接设备并使用 `android_*` 工具。控件树覆盖取决于公开的原生语义。见 [Android 原生应用调试视图](android/debug-panel.md) |
| **测试夹具（fake）** | 无真实界面 | **仅测试用** | 开发者验证插件内部契约时使用的模拟环境，详见[测试夹具文档](fake/tools.md) |
| **Linux 桌面 / Windows / macOS / TUI / HarmonyOS / 小程序 / 游戏** | 各类原生应用与终端/游戏 | **规划中** | 暂未接入真实运行驱动和工具 |
| **Android WebView / Flutter / React Native** | Android 上的独立运行环境 | **未接入** | 设置页卡片不可用。原生适配器可观察 Android 公开的控件与屏幕像素。 |

> **「默认视图」是什么？**
> 当前会话没有显式或继承的环境选择、主动选回空态，或所选环境被关闭时，调试面板显示「默认视图」。这时没有目标软件可操作。

## 设置页里的两层开关

在设置页中，有些环境下面还有一层具体软件卡片（称为**运行环境**，例如 Web 下面是 Chrome / Edge / Firefox，3D 下面是 Blender）：

1. **分组总开关**：控制整个大类是否允许使用（比如关闭「Web」，所有浏览器调试都会停用）。
2. **卡片开关**：选择具体用哪一个软件（比如 Web 下打开 Edge 会自动关闭 Chrome，同一时刻只启用一个）。如果卡片是灰色的（如 Firefox），表示当前版本还不支持该软件。

关闭总开关不会清除你在卡片上做过的选择，重新打开总开关后会恢复原样。对于 3D 环境，默认已经为你勾选好了 Blender，打开 3D 总开关即可出画面。

## 开发者与技术详情

- 配置字段含义、六轴就绪与适配器接入方式：[适配器接口与接入指南](developer/adapters.md) · [配置存储与诊断接口](developer/settings-and-diagnosis.md)
- 视图选择与默认视图解析规则：[调试面板公共视图接口](developer/debug-panel.md#3-视图选择与默认视图)

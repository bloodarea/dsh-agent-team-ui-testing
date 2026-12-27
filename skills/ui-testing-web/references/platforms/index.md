# 平台索引

Web 适配器的 T1–T4 与网络 P0 见下表。Android 与 3D 使用各自的工具和 Skill，运行时能力以 Agent 当前工具注册表为准。

**宿主 OS**：Web/Chromium 适配器在 Linux、macOS、Windows 三种宿主上都能运行；平台差异（浏览器发现、进程树终止、有头窗口隐藏、目录 fsync）在运行时按 `process.platform` 分支处理，不改变其它平台的行为。上面的"平台"指的是**被测试的目标环境**，与宿主 OS 是两件事。

| 平台 | 文档 | 当前状态 |
|---|---|---|
| Web / Chromium（无头） | `web.md` | T1–T4、网络 P0、P0-E 多标签与 P0-D 标注已实现（44 工具，含 `browser_tabs`、`browser_annotation`）；T4 44 条门槛中 12 通过 / 20 部分 / 12 未运行，provider 图像可见性未验证 |
| Windows | 未创建 | 未定义 / 不可用 |
| Linux | 未创建 | 未定义 / 不可用 |
| Android 原生应用 | [Android Skill](../../../ui-testing-android/SKILL.md) | 已接入，需启用 Android 环境并使用 Host 可访问的 ADB 设备 |
| macOS | 未创建 | 未定义 / 不可用 |
| HarmonyOS | 未创建 | 未定义 / 不可用 |
| TUI | 未创建 | 未定义 / 不可用 |
| Game | 未创建 | 未定义 / 不可用 |
| 3D（Blender） | [Blender Skill](../../../blender-director/SKILL.md) | 已接入，按 Blender 运行态取证 |

不要因为面板里存在“运行环境选择器”的置灰项，就假设对应平台已具备 SDK 或工具。新增平台时必须先有真实 Adapter、运行时能力探测与回归证据；不要照搬 Web 的 T1 技术栈去假设其它平台的实现路径。

# 公开文档

- [《雾海归航》原生工具裁判、双端清单与完整性演练](android/integrity-lab.md)
- [Native 版安全证据关联](android/lab-evidence.md)
- [Unity 版工具裁判与资源生命周期测试](android/unity-lab.md)

本插件让 DeepSeekHarness（DSH）里的 AI 助手能够直接**看界面、点按钮、查网络、做对比**，并在调试面板里和你实时协作。目前支持 **Web（浏览器网页）**、Linux 和 Windows 上的 **3D（Blender 视口与建模工具）**，以及通过 ADB 连接的 **Android 原生应用**。

## 新手入门与日常使用

如果你是第一次使用，按下面顺序看就够了：

| 主题 | 你能在这里了解什么 |
| --- | --- |
| [快速开始](getting-started.md) | 怎样安装插件并完成第一次启用 |
| [支持哪些目标环境](target-environments.md) | Web、3D、Android 和其余规划中环境的区别与开关含义 |
| [环境设置与诊断](settings.md) | 在设置页开启环境、切换运行环境、诊断浏览器或 Blender |
| [调试面板怎么用](debug-panel.md) | 打开面板、切换视图、画标注、截图、[恢复同步和检查更新](debug-panel.md#标注恢复与插件更新)。Web 视图也可打开 [Chrome DevTools 浮层并与 Agent 协作](web/debug-panel.md#打开-chrome-devtools) |
| [页面级验收](debug-panel.md#页面级验收) | 在 Chrome 中复测调试面板和卡片，配置 [Android 兼容性检查](android/verification.md#自动兼容性检查) |
| [Web 私网访问确认](web/browser-runtime.md#被拦时的询问与本实例放行) | 查看被拦截的网址、允许本标签页访问网段并继续导航 |
| [Web 证据交付卡片](web/capture-p0.md#交付卡片) | 持久截图、差异图和网络导出如何出现在回复底部，以及怎样打开本地文件 |
| [Blender 工程选择和预览](three-d/debug-panel.md#工程选择和重载) | 在当前工作区浏览 `.blend` 工程，查看按需生成的预览 |
| [插件能帮你测什么（能力概览）](capability-tiers.md) | 从查接口、点按钮到对比截图、录屏分析的四类能力 |
| [Tools 与 Skills 概览](tools.md) | 插件提供哪些工具和操作手册，Agent 如何切换当前会话的目标环境 |
| [多标签与多目标管理](multi-tab.md) | 同时打开多个网页或目标时，你和 AI 怎样互不干扰 |
| [诊断提示语对照](diagnose-reason-codes.md) | 诊断窗口出现提示语时的含义说明 |
| [如何验证与反馈问题](verification.md) | 如何确认插件工作正常，遇到问题时该附带什么信息。另见[设置页配置接口验收](developer/verification.md#跨环境基础与环境开关验收) |

## 按目标环境查看

根据你要调试的应用类型，进入对应目录查看详细教程和可用工具：

| 目标环境 | 目录入口 | 常用直达 |
| --- | --- | --- |
| **Web（网页与浏览器）** | [Web 使用指南总览](web/index.md) | [新手图文教程](web/tutorial.md) · [Web 工具与 Skill](web/tools.md) · [浏览器配置](web/browser-runtime.md) |
| **3D（Blender）** | [3D 使用指南总览](three-d/index.md) | [Blender 调试视图](three-d/debug-panel.md) · [13 工具 / 17 op / 14 模块 kit / 14 Skill 条目](three-d/blender-agent.md) · [Blender 安装与十四模块 kit](three-d/blender-runtime.md) · [白盒参考分析](three-d/reference-analysis.md) · [安全资产载入](three-d/assets.md) · [参数速查](tool-parameter-schemas.md#blender-参数参考) |
| **Android 原生应用** | [Android 原生应用调试视图](android/debug-panel.md) · [预览延迟与帧率](android/debug-panel.md#预览延迟与帧率) | [工具与分层能力](android/tools.md) · [真实设备验证](android/verification.md) |
| **测试夹具（仅供开发自测）** | [测试夹具（fake）工具与 Skill](fake/tools.md) | 仅在开启测试开关时使用，非真实软件平台 |

### Android 专题

- 查看和操作界面时，参阅[面板截图、聊天附件与标注取证](android/capture.md)、[显示和动画设置](android/display-control.md)、[手势与输入法](android/gesture.md)以及[原生结构交互与布局](android/structured.md)。
- 做视觉回归或排查动画问题时，参阅[静态视觉](android/vision.md)和[动态采样与回看](android/motion.md)。
- 排查应用问题时，参阅[日志、追踪与性能](android/diagnostics.md)、[内存与堆分析](android/memory.md)、[请求级网络证据](android/network.md)以及[应用测试接口与资源生命周期](android/app-sdk.md)。
- 需要进程级数值搜索、地址读写、指针链、冻结、Hook、注入或代码补丁时，参阅 [Android 进程级能力（Frida）](android/native.md)。

## 开发者与技术文档

如果你需要了解底层架构、接口签名、按任务披露规则、客户端构建或编写新适配器，请进入技术文档子目录：

- **[开发者与技术文档索引](developer/index.md)**（包含[系统架构](developer/architecture.md)、[适配器接入](developer/adapters.md)、[Tools 与 Skills 实现机制](developer/tools-and-skills.md)、[按任务披露机制](developer/tool-disclosure.md)、[工具参数 Schema](developer/tool-parameter-schemas.md)、[面板接口](developer/debug-panel.md)、[客户端构建与验证](developer/verification.md)等）

# Android 工具与分层能力

Agent 通过 Android 原生适配器操作 Host 已连接的 ADB 目标。在每次会话中使用 `environment_switch {"action":"select","environment":"android"}` 选择 Android，并以 `android_capabilities` 的实际结果检查可用性。按 `android_tools` 的分组发现与激活能力，工具 schema 随后续模型请求披露。调试面板与设备连接见 [Android 原生应用调试视图](debug-panel.md)。

| 分组 | 能力 | 工具 |
| --- | --- | --- |
| 发现 | 层级选择与运行态能力 | `android_tools`、`android_capabilities` |
| `p0` | 设备、标签、控制权、[显示设置](display-control.md)、[截图与标注](capture.md)、代理中继 | `android_tabs`、`android_devices`、`android_screenshot`、`android_display`、`android_annotation`、`android_control`、`android_network`、`android_evidence`、`android_display_control` |
| `t1` | 设备、应用、路由、主题、代理、日志、[手势和测试输入法](gesture.md)、[布局](structured.md) | `android_state`、`android_status`、`android_input`、`android_routes`、`android_navigate`、`android_app`、`android_theme`、`android_proxy`、`android_fixture`、`android_logcat`、`android_gesture`、`android_ime`、`android_layout` |
| `t2` | [原生树、节点引用、输入、批量填表、滚动查找与等待](structured.md) | `android_tree`、`android_node_state`、`android_tap`、`android_type`、`android_scroll`、`android_wait_for`、`android_fill_form`、`android_scroll_until` |
| `t3` | [图片处理、定位、操作和基线回归](vision.md) | `android_vision_find`、`android_vision_compare`、`android_vision_image`、`android_vision_act`、`android_vision_baseline`、`android_vision_check` |
| `t4` | [动态采样、回看、断言与时间线](motion.md)、[动画设置](display-control.md) | `android_motion_session`、`android_motion_analyze`、`android_motion_observe`、`android_motion_control`、`android_dynamic_correlate` |
| `network` | [请求级证据、订阅和测试路由控制](network.md) | `android_network_session`、`android_network_events`、`android_network_detail`、`android_network_trace`、`android_network_control`、`android_network_evidence`、`android_network_subscribe` |
| `memory` | [进程采样、快照比较与堆引用图](memory.md) | `android_memory_session`、`android_memory_snapshot`、`android_memory_compare`、`android_memory_analyze`、`android_heap_analyze` |
| `runtime` | [应用测试接口、状态、预声明测试点与结构树](app-sdk.md) | `android_runtime_capabilities`、`android_runtime`、`android_instrumentation`、`android_runtime_tree` |
| `resource` | [资源依赖、生命周期与快照](app-sdk.md) | `android_resource` |
| `trace` | [应用、进程、窗口、崩溃、日志和系统追踪](diagnostics.md) | `android_app_info`、`android_process`、`android_window`、`android_activity`、`android_crash`、`android_logcat_session`、`android_environment`、`android_trace_session`、`android_trace_query` |
| `performance` | [性能与渲染帧耗时](diagnostics.md) | `android_performance`、`android_frame_stats` |
| `native` | [进程级数值、指针、冻结、Hook、注入与补丁（Frida）](native.md) | `android_memory_search`、`android_memory_rw`、`android_pointer_chain`、`android_memory_freeze`、`android_hook_intercept`、`android_code_inject`、`android_code_patch` |

### Frida 依赖边界

- **无需 Frida**：除 `native` 外的所有组。尤其 `network` 组的 `android_network_session/events/detail/trace/control/evidence/subscribe` 走应用内 Android Debug Provider；`memory` 组的 `android_memory_session/snapshot/compare/analyze/heap_analyze` 使用 `dumpsys meminfo`、日志和用户提供的引用图，不是 Frida。Host 保留业务 `sessionId` 的修复也与 Frida 无关。
- **需要可选依赖 Frida**：仅 `native` 组的 7 项 `android_memory_search`、`android_memory_rw`、`android_pointer_chain`、`android_memory_freeze`、`android_hook_intercept`、`android_code_inject`、`android_code_patch`。需由用户安装 Host Python `frida` 并下载匹配 ABI 的 frida-server；Agent 可以做 `setup-frida.py --check` 检查、在用户提供文件后用 `--configure` 配置路径，但不应替用户安装或下载 Frida。`android_tools`/`android_capabilities` 的 catalog 会预先显示 `native.available:false`、`reason`、`missing`、`next`，并隐藏 7 个工具；用户不安装时不再等到调用才报错。其他工具不受影响。Host 依赖就绪后首次调用 native 工具会由插件自动 root/推送/启动 server。

用 `android_tools {"action":"status"}` 查看当前披露。`activate` 的 `groups` 数组使用上表分组名，`t3` 与 `native` 会一起激活 `p0`。`reset` 恢复默认披露。分组披露独立于设备控制租约；`native` 额外需要 Frida 与允许 adb root 的设备。

## 选择设备

通过 `android_devices` 的 `summary` 查看设备概况，`history` 查看历史，`wait` 按 `id` 或 `mode` 等待设备，可用 `bootCompleted` 要求启动完成，并用 `timeoutMs` 限制等待。用 `connect` 连接清单中的目标。新增远端地址、Wi-Fi 配对、标签保活锁和文件上传走面板。

并行观察时，先用 `android_tabs {"action":"list"}` 核对标签。选择标签时可传 `{"action":"select","tabId":"<目标标签>","readOnly":true}`。实际操作前重新确认目标、权限和代次。

## 工具选路与证据

- 先核对当前标签绑定的设备和目标代次，再读取前台应用、Activity、显示矩形与旋转。断线、关闭标签、重连或窗口变化后要重新观察；避免复用旧引用、截图坐标和标注。
- 按控件操作时先取原生树，使用同一次采集的 `snapshotId` 与 `ref`，或使用可重复定位的选择器。每页树都会重新采集。界面变化后重新定位，再用新树、节点状态或 Activity 核对结果。中文输入和替换需要按[输入法说明](gesture.md)准备测试组件。Compose 节点取决于其公开语义。跨平台内部布局需要应用通过[测试接口](app-sdk.md)主动提供。
- 按画面取证时，区分设备像素与面板缩放后的坐标。对比应使用兼容的目标映射和完整度；`FLAG_SECURE`、断线、过期帧或裁剪缺失时应报告限制。颜色匹配仅提供像素观察，无法证明节点语义。
- 动态检查先记录目标、预期变化、时间窗与采样预算；查看实际采样间隔、帧缺口与分析限制。采样不足以观察短暂闪烁或抖动时将该断言判为证据不足。 `android_dynamic_correlate` 可按 `traceId` 或绝对毫秒时间窗 `fromMs`、`toMs` 查询目标时间线。时间接近仅提示相关性。应用渲染耗时另查 `android_frame_stats`。

## 网络证据

要核对业务响应，激活 `network`，按[请求级网络证据](network.md)在已接入的测试应用上启动会话，执行操作后按请求标识读取详情。以下代理中继由 `p0` 与 `t1` 提供，适合检查连接路径。

`android_proxy {"enabled":true}` 需要设备全局设置的操作授权和 Host 上已监听 `127.0.0.1:8888` 的受信代理。启用后，设备端口 `8888` 通过 ADB reverse 连接当前设备及 ADB 传输专用的 Host 回环中继，中继再转发到代理。应用须实际走这一路径，直连和绕过系统代理的连接不在观测范围内。

| 读取方式 | 含义 |
| --- | --- |
| `android_network {"action":"status"}` | 回读代理配置与观测路径状态。`proxyOn` 只说明设备配置与中继已对齐。 |
| `android_network {"action":"events","limit":50}` | 读取当前目标的中继记录。`events` 每条对应一个 TCP 连接，并按实际解析结果提供首个方法 `method`、首个代理状态码 `status`。`configurationEvents` 是独立的配置事件列表。 |
| `openedAtMs`、`requestAtMs`、`responseAtMs`、`closedAtMs`、`maxGapMs` | 使用相对于当前中继开始时刻的单调毫秒。`maxGapMs` 是中继观测到的最大流量间隔，包含适用的关闭前间隔。它无法替代应用内部耗时。 |
| `clientBytes`、`upstreamBytes`、`total`、`dropped` | 双向转发字节计数和有界记录计数。`total` 按连接计数，`dropped` 包含容量拒绝或记录淘汰。`limit` 控制本次返回的最近记录数。 |

`CONNECT` 状态来自代理隧道握手。中继不读取 TLS 明文、不保留 URL、头或正文，也无法计数持久连接内后续的所有请求。某条记录若缺少方法或状态，只报告实际观察到的字段。受信代理可另行提供经授权的证据，用来核对具体 URL、应用响应与业务操作。停用或代理／reverse 归属变化后中继记录会清空，需要留存的证据应在正常停用前读取。结束后核对代理状态和 reverse 是否恢复。

## 调用示例

- `android_tools {"action":"activate","groups":["p0","t1","t2"]}`。下一模型请求可用 `android_tabs {"action":"list"}`、`android_status {}` 和 `android_tree {"limit":40}`。多个标签时使用刚读到的 `tabId` 与 `generation` 指定目标。
- 把示例资源 id 换成目标树中的实际值，再执行 `android_tap {"selector":{"resourceId":"com.example.app:id/continue","package":"com.example.app"}}`。用 `android_wait_for {"selector":{"resourceId":"com.example.app:id/result"},"state":{"visible":true},"timeoutMs":5000}` 检查本次操作的预期结果。
- `android_screenshot {}` 返回本次截图的 `frameId`。激活 `t3` 后可用 `android_vision_find` 以 `frameId` 和 `color`（RGB 三项数组）查色，或用 `android_vision_compare` 的 `beforeFrameId`、`afterFrameId` 比较画面。两张图来自同一目标和代次，尺寸可比较。
- `android_motion_session {"action":"start","durationMs":4000,"sampleIntervalMs":400,"maxFrames":10}` 开始采样。从结果记录 `motionSessionId`，采集结束后用 `android_motion_session` 的 `status` 读取完整性，调用 `android_motion_analyze` 读取指定会话的变化与稳定证据。这里的 400 毫秒是请求间隔。结果采用实测 `sampling.measured` 与 `gaps`。

具体参数、限制和运行状态以工具注册 schema 与现场回读为准。缺依赖、授权、目标或能力时报告阻断原因；只收到了输入派发结果时继续做独立验证。见 [真实设备验证](verification.md) 和 [Agent 操作手册](../../skills/ui-testing-android/SKILL.md)。

## 目标适配边界（原生控件与调试接口）

不同 Android 测试应用暴露的能力不同，工具不可用不一定是插件失败：

- **原生结构工具**（`android_tree`/`android_layout`/`android_node_state`/`android_tap`/`android_type`/`android_scroll`/`android_scroll_until`/`android_wait_for`/`android_fill_form`/`android_gesture`/`android_ime`）需要应用提供原生 View 或注册交互页。自绘 SurfaceView（如 Unity 游戏）在原生树中通常只有 `SurfaceView`，因此 `tree/layout/node_state/wait_for` 可读该节点，而 `tap/type/scroll/scroll_until/gesture/ime/fill_form` 不可用于该目标；此时应使用坐标输入 `android_input` 或视觉工具 `android_vision_find`/`android_vision_act`/`android_vision_check` 操作与验证自绘画面。`android_fill_form` 还要求目标有**多字段原生表单**；只有单个输入框或自绘界面的目标应明确记为 N/A。
- **应用测试接口**：`android_runtime`/`android_resource`/`android_instrumentation`/`android_runtime_tree` 及 `android_network_session`/`android_network_events`/`android_network_detail`/`android_network_trace`/`android_network_control`/`android_network_evidence`/`android_network_subscribe` 需要调试构建注册对应接口。Unity 测试应用可能只注册 `resource`/`runtime`；此时 `android_runtime_tree`/`android_instrumentation` 返回 `ANDROID_SDK_UNAVAILABLE`，`android_network_session start` 返回 `coverage=no-request-source`（其余 network 证据接口同样不可用）。`p0` 的通用代理/中继工具 `android_network` 不依赖应用接口。
- **帧统计**：`android_frame_stats`/`android_performance` 的 `frameStats` 依赖 `dumpsys gfxinfo` 的原生窗口帧数据；Unity 自绘 SurfaceView 通常没有该数据（`available:false, windows:0`），但进程/内存等性能指标仍可读取。此时帧统计对该目标记为 N/A 或证据不足，不应归因于工具损坏。
- **目标无关的适配器能力**（如 `android_theme`、`android_proxy`、`android_fixture`、`android_display_control`、`android_motion_control`、`android_network`、标签/设备/证据管理）在设备可用时与前台目标无关；目标专属工具则必须逐目标核对。
- `android_vision_*`、`android_annotation`、`android_motion_*`、`android_logcat*`、`android_trace_*`、`android_memory_*`、`android_dynamic_correlate` 等在自绘目标上仍可使用；视觉回归/动作返回 `INCONCLUSIVE` 时按工具的采样与未知环境字段限制理解。

## 客户端构建、版本提示与发布检查

Android 调试视图的前端代码在 `client/`，更新后运行 `npm run build:client` 生成 `dist/client.js` 与 `dist/client-build.json`。**已经打开的页面不会自动加载新客户端**：请刷新页面（F5 或 Ctrl+R）后使用；只重载插件后端不会替换浏览器里的旧 bundle。

面板请求会带回服务端的 `clientBuild`。若页面加载的构建 ID 与服务端不一致，页面顶部会显示“调试视图客户端版本已过期（页面 …, 当前 …），请刷新页面。”以及“刷新客户端”按钮，点击即重载页面。`android` 面板的标注同步失败也会在视图顶部显示原因并每秒自动重试。

发布前运行 `npm run check:android`：它校验 `dist/client.js` 与 `dist/client-build.json` 的构建 ID/占位符、客户端错误提示与过期横幅，并依次运行 Android 契约、工具披露、标注导入、面板集成和截图卡片测试。发布变更清单必须包含“构建客户端 + 刷新调试视图”这一步。

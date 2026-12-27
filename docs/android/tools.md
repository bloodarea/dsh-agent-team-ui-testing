# Android 工具与分层能力

Agent 通过 Android 原生适配器操作 Host 已连接的 ADB 目标。在每次会话中使用 `environment_switch {"action":"select","environment":"android"}` 选择 Android，并以 `android_capabilities` 的实际结果检查可用性。按 `android_tools` 的分组发现与激活能力，工具 schema 随后续模型请求披露。调试面板与设备连接见 [Android 原生应用调试视图](debug-panel.md)。

| 分组 | 能力 | 工具 |
| --- | --- | --- |
| 发现 | 层级选择与运行态能力 | `android_tools`、`android_capabilities` |
| P0-A | 有来源的截图 | `android_screenshot` |
| P0-B | 设备代理状态、配置事件和本地中继观测 | `android_network` |
| P0-C | 设备显示与坐标映射 | `android_display` |
| P0-D | 当前设备目标的共享标注 | `android_annotation` |
| P0-E | 设备、标签、目标身份与控制 | `android_devices`、`android_tabs`、`android_control` |
| T1 · 状态与接口 | 设备／前台应用状态、底层输入、路由与运维、浅深色与测试组件、代理配置及日志 | `android_state`、`android_status`、`android_input`、`android_routes`、`android_navigate`、`android_app`、`android_theme`、`android_proxy`、`android_fixture`、`android_logcat` |
| T2 · 结构与操作 | 原生控件树、检查唯一节点、点击、输入、滚动及条件等待 | `android_tree`、`android_node_state`、`android_tap`、`android_type`、`android_scroll`、`android_wait_for` |
| T3 · 静态视觉 | 已采集画面的颜色与像素差异 | `android_vision_find`、`android_vision_compare` |
| T4 · 动态行为 | 有界帧采样、相邻帧变化和持续像素稳定分析 | `android_motion_session`、`android_motion_analyze` |

通过 `android_tools {"action":"status"}` 查看当前披露，`activate` 接收 `groups` 数组，可选 `p0`、`t1`、`t2`、`t3`、`t4`，`reset` 恢复默认组。`t3` 会一起激活 `p0`。分组披露独立于设备控制租约。Agent 可通过清单 `id` 连接已发现或已保存的设备，新增远端地址、Wi-Fi 配对、标签保活锁和文件上传走面板。

## 工具选路与证据

- 先核对当前标签绑定的设备和目标代次，再读取前台应用、Activity、显示矩形与旋转。断线、关闭标签、重连或窗口变化后要重新观察；避免复用旧引用、截图坐标和标注。
- 按控件操作时先取原生树。`selector` 支持 `id`、`resourceId`、`text`、`type`、`package`、`contentDescription` 的精确且同时匹配。点击、输入和滚动至少提供 `resourceId`、`text` 或 `contentDescription`。工具现场重新采集，要求唯一可见且启用的节点。`android_type` 向已聚焦、可编辑且明确为非密码的节点追加可打印 ASCII。`android_wait_for` 的 `exists: false` 单独使用。每页树是一次现场采集，加载下一页时界面可能已变动。操作后用新树、节点状态、Activity、日志等独立核对结果。Compose 节点取决于其公开语义。Android 原生树无法判断 WebView DOM、Flutter 或 React Native 内部结构。
- 按画面取证时，区分设备像素与面板缩放后的坐标。对比应使用兼容的目标映射和完整度；`FLAG_SECURE`、断线、过期帧或裁剪缺失时应报告限制。颜色匹配仅提供像素观察，无法证明节点语义。
- 动态检查先记录目标、预期变化、时间窗与采样预算；查看实际采样间隔、帧缺口与分析限制。采样不足以观察短暂闪烁或抖动时将该断言判为证据不足。

## 网络证据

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

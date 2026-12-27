---
name: ui-testing-android
description: 调试已授权的 Android 原生应用、真机或模拟器，检查 ADB 连接与前台状态、原生控件树与点按输入、设备截图与像素差异、连续采样与日志、人工标注和受信代理请求证据。以 android_capabilities 和实际工具结果判断能力与证据，覆盖 USB、无线 Wi-Fi 与模拟器的连接问题。
---

# UI Testing · Android 原生应用

适用于 `environmentId=android`、`providerId=android-native`，与公共 `ui-testing-common` 操作规则配合。使用 `environment_switch` 选择环境，调用 `android_capabilities` 了解当前目标与能力状态。按需使用 `android_tools` 激活 `p0`、`t1`、`t2`、`t3`、`t4` 工具组，参数以随后披露的 schema 为准。

## 开始前

1. 锁定用户授权范围和预期结果，确认设备标签、目标代次、设备序列号、应用包名和 Activity。定位问题涉及旋转、画面或用户标注时，同步读取显示信息。
2. 用 `android_tools {"action":"activate","groups":["p0","t1"]}` 后读取 `android_tabs {"action":"list"}`、`android_devices {"action":"scan"}` 和已连接目标的 `android_control {"action":"status"}`。Android 总开关默认关闭，Host 需安装 Android Platform-Tools。USB 待授权时由设备端确认；Android 11+ 无线调试区分配对端口与连接端口；同 Host 的 MuMu 示例地址 `127.0.0.1:16384`。新增设备地址和配对走面板。
3. 先采集本次操作的基线。多标签时显式使用刚读到的 `tabId` 与 `generation`。切设备、重连、标签关闭或屏幕几何变化后，重新读取目标、节点与画面。收到租约冲突或目标代次错误时停止这次写入，按状态重新确认目标。需要在同一设备上完成连续操作时，可按 `android_control` 的结果获取短时租约，并在任务中使用返回的 `leaseId`，完成后释放。

| 用户要解决的问题 | 证据链 |
| --- | --- |
| 卡在某个 Activity、返回／打开页面、查看日志 | `android_state` / `android_status` → `android_routes` 或 `android_logcat`。执行已授权动作后重新读前台包名、Activity 或日志。 |
| 按钮点不动、输入框没有更新、检查系统权限弹窗 | `android_tree` → `android_node_state` → `android_tap` / `android_type` / `android_scroll` → `android_wait_for` 或新树。优先选择稳定资源 id 与包名，多个匹配时增加精确条件。对系统窗口同时核对窗口来源与实际权限结果。 |
| 读用户在面板上标的区域 | 用 `android_tabs` 确认当前标签，读取 `android_annotation` 与 `android_display`，以同一目标上的 `android_screenshot` 辅助定位。标注是线索，设备截图、实际节点和状态是观察依据。 |
| 截图、核对某处颜色、和基线比较 | `android_display` → `android_screenshot` → `android_vision_find` 或 `android_vision_compare`。复核两张图的设备、旋转、像素空间和裁剪范围；受限制的画面如实记录。 |
| 动画卡顿、闪烁或状态过渡 | `android_motion_session` 记录规定窗口的样本 → `android_motion_analyze` 读取像素变化或稳定段 → 独立核对终态。报告实际样本数、采样间隔和缺口；短时异常低于采样分辨率时标为 `INCONCLUSIVE`。 |
| 请求是否发送、代理为什么无数据 | 先确认设备全局代理变更授权和 Host 受信代理 `127.0.0.1:8888`。`android_proxy` 配置 ADB reverse 中继。`android_network {"action":"status"}` 检查状态，`{"action":"events"}` 读取本设备实际观测的连接记录。停用前收集所需证据，结束时核对代理和 reverse 恢复。 |

## 权限与降级

- 结构输入时使用树中实际的 `resourceId`、`text` 或 `contentDescription`，可加 `package` 缩小范围。节点须在现场唯一可见且已启用。输入文本前检查焦点与控件语义，`android_type` 只对明确非密码的可编辑控件追加可打印 ASCII。`android_wait_for` 可用 `{"state":{"visible":true}}` 所示条件，等待消失时单独使用 `{"state":{"exists":false}}`，同时提供实际节点 `selector`。
- 共享标注使用设备像素。用户让 Agent 在画面上画图时，先读设备截图与当前 `android_annotation` 文档，在 `write` 时提交完整形状列表、读到的 `expectedRevision` 和 `geometryVersion`。版本冲突时重读，保留人类的最新标注。
- 代理适用于经授权的测试设备。以 `android_network.events` 的连接首方法、首代理响应状态、双向字节数及相对中继启动时刻的单调毫秒为证，留意 `dropped` 和 `maxGapMs`。`configurationEvents` 仅描述配置。`CONNECT` 只能证明隧道元数据，URL、头、正文和 TLS 明文不在中继证据里。每个连接只观测首条请求，不用连接数推断请求总量。没有匹配证据时报告未观察到，具体请求可结合授权的外部受信代理记录核实。停用或检测到代理／reverse 归属变化会清空中继记录。
- 路由用当前目标公开或已配置的入口。应用运维与文件路径由 Host 校验；清除数据、卸载和有覆盖影响的安装先确认用户授权。文件选择与推送按面板的 Host 受控流程执行。工具返回派发成功后继续回读实际效果。
- 通过安装在测试设备上的 **DSH Android Experiments** 验证权限对话框、`FLAG_SECURE` 和 `SurfaceView`。系统权限由操作者通过 Android 正常对话框管理。安全窗口截图限制如实报告，遵守系统防护。无障碍助手的 tap / swipe 仅适用于该组件的可见实验区域。自绘区域缺少可定位节点时可独立检验像素，只有当前画面的坐标映射可复核且动作已授权时，才考虑底层输入。
- `android-native` 使用系统提供的原生 UI 层级。WebView DOM、Flutter、React Native 的独立适配器尚未接入；仅根据实际暴露的原生节点与像素给结论。

## 交付结论

写明预期契约、实际观察、证据 id 或时间及阻断点。设备能力与操作通过分别判定。未执行为 `NOT_RUN`，缺少连接、权限或所需能力为 `BLOCKED`，已有观察但不足以判断为 `INCONCLUSIVE`。只有证据覆盖目标和断言时才给 `PASS`。现场上下文和命令入口见 [Android 调试视图](../../docs/android/debug-panel.md)，测试场景与证据要求见 [真实设备验证](../../docs/android/verification.md)。

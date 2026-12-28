# 连接与排障

1. 用 `environment_switch` 查看 Android 选择和可用状态。Android 总开关默认关闭，依赖 Host 侧 Android Platform-Tools。未选择环境、依赖缺失、设备未授权、标签未绑定要分别记录。
2. `android_devices` 的 `scan` 按 `mode` 查找。USB 检查数据线、调试开关和设备端授权。Wi-Fi 在 Android 11+ 区分配对端口和连接端口，配对与新增地址走面板，不在报告中保留配对码。模拟器检查实例是否启动、ADB 端口与网络可达性。Host 回环地址只适用于同机服务。
3. 需要等待上线时用 `android_devices` 的 `wait`，按 `id` 或 `mode` 限定目标，设 `timeoutMs`，等待系统启动完成可用 `bootCompleted`。已授权设备按清单 ID `test`，再在指定标签 `connect`。连接后以 `android_tabs` 的绑定与新 `generation` 为准。核对 `android_status`、`android_tree` 与 `android_screenshot`，分别报告连接、语义与截图可用性。
4. 断连后先查清单和代次，旧绑定下的帧、引用及租约不得沿用。其他会话持有设备时保留面板人工接管流程。

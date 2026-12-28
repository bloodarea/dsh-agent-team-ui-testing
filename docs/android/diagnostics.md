# Android 日志、异常与性能诊断

先用 `android_capabilities` 检查 ADB 与目标标签，再用 `android_tools` 激活 `trace` 和需要的 `performance`。工具默认使用当前 Agent 选择的标签。多设备时显式传入 `tabId` 和 `generation`。应用查询默认使用当前前台包名，闪退、切换系统授权界面或跨应用复现时应明确传入原应用的 `packageName`。

## 复现闪退、卡死和异常退出

1. 在 `trace` 组用 `android_app_info` 记录包名、版本、主进程 PID、目标 SDK 与升级时间。`android_environment` 返回设备型号、系统、语言、时区、电池和默认网络概况，`android_process` 返回主进程与可观察到的子进程。
2. 分别对 `android_logcat_session`、`android_trace_session` 调用 `start`。传入同一个 `packageName`。首轮包含设备近期环形缓冲区的数据，先查询并记下最新 `seq`，再执行待测操作。后续查询传入 `afterSeq` 排除已有记录。
3. 在关键动作前后读取 `android_activity`、`android_window`。`current` 中包含前台 Activity、恢复中的组件、当前焦点、输入法、系统栏片段和任务栈，`observations` 只包含此前实际采样到的窗口。焦点转移、键盘弹起和权限弹窗都可能导致目标暂时不可操作。
4. 用 `android_logcat_session` 的 `query` 按 `tag`、最低 `level`、设备日志起点 `deviceFromMs` 查找错误。用 `android_trace_query` 按 `kind` 查 `am_crash`、`am_anr`、`am_proc_died`、`am_proc_start`、`window` 或 `performance`。两者都支持 Host 采集时间 `fromMs`、`toMs`、`afterSeq` 和 `limit`。时间为 Unix 毫秒，未传游标时返回最近的记录，传入游标时从下一条向后分页。
5. 用 `android_crash` 检查 `exit-info` 历史退出原因与系统事件记录。区分 Java 崩溃、原生崩溃、ANR、低内存终止和其他退出。对照原包名、进程名、PID、时间与重新启动事件，单凭 PID 变化或短暂离开前台不能判定崩溃。
6. 对两个会话调用 `stop`，查询并整理证据后调用 `reset` 丢弃该 Agent 的会话缓存。会话不清除设备日志。日志会过滤部分常见凭据字段，交付前仍需人工检查业务隐私。

每个 Agent 在当前设备代次上各保留一个日志会话与一个追踪会话。`start` 会替换已停止的同类会话，重复启动运行中的同类会话会被拒绝。默认采样 30 秒，范围 1–120 秒。两轮之间默认间隔 2 秒，可用 `intervalMs` 设为 500–10000 毫秒。每轮结束后再计间隔，实际节奏由 ADB 耗时决定。设备断连或切换后重新确认绑定与代次。`status` 中的 `samples`、`errors`、`lastError`、`truncatedPolls` 和 `evicted` 描述已完成轮次、采集失败、触及环形缓冲区读取上限的轮次和淘汰量。每类最多保留 300 条。每标签最多 8 个诊断使用者，超出时会淘汰空闲使用者的缓存。

日志轮询仅采集已确认的应用主进程，PID 变更时重新确认。系统事件按包名筛选。短命进程、系统缓冲区覆盖、厂商输出格式差异和权限限制都可能造成缺失，`completeHistory` 为 `false`。`at` 是 Host 观测时间，`deviceAt` 是设备事件时间，`deviceTime` 保留系统退出记录的原始时间字符串。未对齐设备和 Host 时钟时，不能由时间接近推断因果。

## 原生帧与系统性能

`performance` 组中的 `android_performance` 读取 `ps`、`dumpsys cpuinfo`、`dumpsys meminfo`、`gfxinfo` 及系统启动事件摘要。CPU 采样窗口以 `cpuWindow` 为准，内存单位为 KiB。`launches` 是系统事件中能识别的 Activity 启动耗时，需另行确认是否为冷启动。连续观察可在 `trace` 组启动 `android_trace_session`，之后用 `android_trace_query` 筛选 `performance`。各轮的系统滚动窗口可能重叠，不能累加为帧总数。

`android_frame_stats` 按 CSV 字段解析窗口的 `IntendedVsync` 至 `FrameCompleted` 耗时，保留设备单调时钟纳秒字符串。汇总基于整个有效样本，`limit` 仅限制返回的原始帧。跳过非零标记、无效时序和未完成帧，计入 `excluded`。默认按大于 16.67 ms 统计慢帧，可用 `slowMs` 指定其他预算，达到 700 ms 计为冻结帧。指标不代表实际屏幕呈现时刻，也不能由面板预览帧率或截图采样间隔推算。SurfaceView、游戏引擎等渲染路径可能没有可用的 `gfxinfo` 数据。`available=false`、`unavailable` 或空记录都应标明未验证。

## 系统 Trace 文件

设备级 Perfetto 录制可能包含其他进程及调度元数据，只在授权范围内执行。`android_trace_session` 的 `perfetto` 操作需要设备写入控制权，独立于轮询会话。它使用系统自带 Perfetto 同步录制 1–8 秒（默认 2 秒），类别为 `gfx`、`view`、`wm`、`am`、`sched`。录制过程中该设备的其他排队操作需等待，适合观察已经触发的负载。系统缺失命令、无读取权限或超过 4 MiB 时不返回原始证据。工具在结束时尝试删除随机生成的设备临时文件，若清理失败将报告错误。

成功后按 `traceId` 调用 `chunk`，以字节偏移 `offset=0` 开始，逐块解码 `base64` 并按 `nextOffset` 继续，直到其为 `null`。按 `bytes` 和 `sha256` 校验重组结果后，可在本地 Perfetto Trace Processor 中分析。当前 Agent 只保留最近一份录制，`reset` 同时丢弃它。`android_trace_query` 查的是已采样的诊断时间线及录制元数据，不直接执行 Perfetto SQL。

## 验证

运行 `node tests/contracts/android-diagnostics.test.mjs` 校验录制清理、查询隔离、日志去重、系统输出解析和降级处理。实际设备上按[真实设备验证](verification.md)确认 ADB 与应用授权，再对照原生系统记录检查退出、窗口和帧耗时证据。

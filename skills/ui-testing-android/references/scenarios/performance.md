# 渲染、资源和系统追踪

先固定设备刷新率、场景、启动类型、应用版本和热状态。`android_performance` 读取 CPU、内存、系统记录的启动耗时与帧摘要。确认样本对应本次启动。`android_frame_stats` 读取 gfxinfo 帧，按刷新周期和验收约定设置 `slowMs`。记录样本量、慢帧、冻结帧、分位数和最大值的可用范围。部分自绘表面缺少 gfxinfo 数据，不能用零样本证明流畅。

需要时序时，`android_trace_session` 的 `start` 指定 `packageName`、`durationMs` 与 `intervalMs`，复现后 `stop`。`android_trace_query` 按 Host 时间、事件 `kind` 和 `afterSeq` 查询。与截图样本按 [关联规则](../core/runtime-correlation.md) 对齐。

`perfetto` 是独立的同步设备级录制，可含其他应用元数据，只有授权覆盖该范围时才使用。按 `traceId` 和 `offset` 用 `chunk` 取回片段，检查完整度并限制交付范围。系统采样与原始 Trace 分开报告。对照相同条件下的重复测试，说明采集本身的额外负载。

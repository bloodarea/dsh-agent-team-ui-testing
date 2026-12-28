# 应用预声明埋点

确认 `android_runtime_capabilities` 和前台自建调试包 `packageName`。用 `android_instrumentation` 的 `list` 选择应用声明的测试点。取得授权后按 ID `attach`，记录开始游标，触发一次目标动作。`events` 查看已公开的调用次数、耗时、返回摘要与 Trace ID，完成后 `detach` 并核对状态。

按 `android_runtime` 声明的 `threads`、`stack`、`events`、`profile` 或 `trace` 检查执行上下文。记录采样覆盖、丢失和观测开销。只读应用明确公开的字段，未暴露的执行路径保持未知。用 [关联规则](../core/runtime-correlation.md) 对照 UI 和请求。

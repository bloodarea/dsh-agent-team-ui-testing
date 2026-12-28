# 进程内存与增长趋势

1. 确认同设备、同一前台进程及稳定初态。`android_memory_snapshot` 读取 `dumpsys meminfo`，`includeLogs` 可补近期 GC 和 OOM 日志。记录 PSS、RSS、Java 与 Native Heap、Graphics、对象数量及原始单位，不合计重叠指标。
2. `android_memory_session` 的 `start` 取首样，后续带 `sessionId`。在进入、加载稳定、退出、等待回收等相同阶段主动 `sample`，重复多轮。`observe` 检查缺样和淘汰，`stop` 封存。保留证据后再按需 `reset`。
3. `android_memory_compare` 用 `beforeId` 和 `afterId`，增量为后减前。`android_memory_analyze` 查看会话趋势。重启后重新建基线，缺失字段不能算 0。比较峰值与退出后稳定值，区分预热、缓存与持续增长。泄漏需补 [引用证据](heap-analysis.md)。

# Android 内存与托管堆诊断

激活 `memory` 组，先确认设备标签、代次和前台应用。采样读取系统报告，不要求应用集成测试 SDK。堆图分析需要应用另行导出的匿名强引用图。

本文件的 `memory` 组（`android_memory_session/snapshot/compare/analyze/heap_analyze`）**不依赖 Frida**；只有 `native` 组的 `android_memory_search`、`android_memory_rw`、`android_pointer_chain`、`android_memory_freeze` 等进程级工具需要 Frida，见[进程级能力](native.md)。

## 比较操作前后

1. 调 `android_memory_snapshot`，记录 `snapshotId`、`package`、`pid` 和 `capturedAt`。需要近期 GC 或 OOM 线索时传 `includeLogs:true`。
2. 执行待测动作，等界面达到预期状态，重新采集。若重启后 PID 变化，重新建立基线。
3. 调 `android_memory_compare`，传 `beforeId`、`afterId`。`changes` 按后值减前值计算，时间使用 Host 毫秒。跨包、跨 PID 的快照无法比较。PID 复用时需要结合进程重启记录核对。

`dumpsys meminfo` 的 `TOTAL PSS` 按比例分摊共享页面，`TOTAL RSS` 包含驻留共享页面。`javaHeapKiB`、`nativeHeapKiB`、`graphicsKiB` 取 App Summary 首列，不能等同于分配器的已分配字节或完整 GPU 占用。`views`、`activities`、`appContexts`、`webViews` 为系统报告列出的对象数量。缺失指标为 `null`。报告无法核对进程或缺少总 PSS 时采样失败。

日志仅查看当前进程最近 200 条 Logcat，按常见 ART GC 行和 OOM 关键词计数，各返回末尾最多 8 个时间记录，能解析的 GC `total` 耗时换算成毫秒。日志不可用时 `logs.available:false`。多个快照的日志窗口可能重叠，不要累加计数。没有命中也无法排除 OOM 或系统低内存回收。

## 重复进出场景

`android_memory_session` 以 `action:start` 采首个样本。之后都携带 `sessionId`。每轮进入场景、退出并等待相同冷却时间，在相同检查点以 `action:sample` 追加样本。单次 `count` 可设 1～5，`intervalMs` 为相邻采集间的等待时间，范围 100～1500，默认 500。实际节奏还包含 ADB 调用耗时。会话仅在显式调用时采集，中途失败可用 `observe` 检查已完成样本。

`observe` 返回末尾 `limit` 个样本，默认 8，最多 32。`stop` 结束采样并保留结果。`android_memory_analyze` 接收 `sessionId`，报告首尾差、峰值，以及至少三个样本是否逐次严格增长。报告保留最多 64 个样本，`evicted` 记录已淘汰数。增长提示需结合缓存策略、GC、场景生命周期及引用链判断，`leakConfirmed:null` 表示未确认泄漏。

每个 Agent 在同一标签、同一代次维护一个会话，停止后再次启动会替换旧会话。快照索引另保留最近 64 项。`reset` 移除本会话及相应快照。每个标签最多缓存 16 个 Agent 的记录。切换设备代次后不可读取旧记录。

## 检查强引用路径

`android_heap_analyze` 对传入的图做离线分析。使用授权应用在预期释放点之后导出的数据，去掉弱引用和敏感内容。每个 `id` 应为唯一的匿名字符串，`bytes` 为对象浅大小，`refs` 为强引用指向的对象 ID。所有根、引用和观察对象均须出现在 `nodes` 中。最多 1024 个节点、每节点 64 条出边、128 个根和 32 个观察对象。

```json
{
  "roots": ["root"],
  "nodes": [
    {"id": "root", "bytes": 32, "refs": ["scene", "cache"]},
    {"id": "scene", "bytes": 160, "refs": ["cache"]},
    {"id": "cache", "bytes": 4096, "refs": []}
  ],
  "watch": ["scene"]
}
```

`rootPath` 给出最短根路径，超过 32 个节点时截断并返回 `pathLength` 和 `truncated`。`retainedBytes` 是移除观察对象后从根不可达的原可达对象浅大小之和，含观察对象自身。示例中缓存仍被根引用，场景仅保留 160 字节。结果只覆盖传入图，遗漏根或强引用可能高估保留大小，单次可达性不足以认定泄漏。

## 验证

运行 `node --test --test-isolation=none tests/contracts/android-memory.test.mjs` 验证报告解析、进程变化、会话隔离及共享引用。设备验证时用同一 PID 的 `dumpsys meminfo` 交叉核对列名和数量级，记录采集时差，再切换前台应用检查旧会话拒绝追加。

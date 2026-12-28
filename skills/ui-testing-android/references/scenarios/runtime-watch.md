# 自建应用状态

`android_runtime_capabilities` 用前台调试包 `packageName` 检查进程身份、声明字段与支持操作。工具可见不代表当前应用接入。沿用这个包名，调用 `android_runtime` 的 `catalog`、`query`、`read` 定位允许查看的对象和字段。

操作前后分别 `snapshot`，用 `compare` 的 `beforeId`、`afterId` 核对变化。`watch` 用 `afterSeq` 读取增量，检查丢失与重新启动。结合页面与请求回读，区分临时本地状态与持久化业务结果。

仅在明确授权下对预声明可写字段按 ID `set`，先记录原值，写后复读。结束时主动 `restore` 并确认恢复，不依赖超时自动清理。发生进程切换时重新发现，禁止把旧字段值写入新实例。

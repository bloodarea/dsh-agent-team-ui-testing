# 请求级证据与代理中继

## 自建调试应用

1. 核实前台授权应用，`android_network_session` 用 `start` 和 `package` 开始采集。检查来源、覆盖、会话状态和 `sessionId`。缺少应用调试桥时只报告已覆盖的来源。后续请求工具带 `sessionId`。
2. 触发一次操作。`android_network_events` 按方法、状态、搜索词、Trace ID 或 Host 毫秒窗筛选，按 `afterSeq` 分页。用 `android_network_detail` 的 `seq` 查看脱敏请求和响应。`android_network_trace` 用 `seq` 与 `windowMs` 定位候选关联。按 [分段判定](../core/network-and-state.md) 解释。
3. 多 Agent 用 `android_network_subscribe` 各自 `open`、`poll`、`close`，记录游标与缺口。需要交付时用 `android_network_evidence` 分页取 `jsonl` 或 `har`，核对脱敏、范围和丢失。不要对外发送未经审核的导出内容。
4. 仅在授权测试环境通过 `android_network_control` 对已登记的 `method` 和绝对 URL 模板 `route` 施加 `delay` 加 `delayMs`、`offline` 或 `mock` 加 `status`。先取正常对照，分别验证错误提示、重试和恢复。合成响应单独标记。完成后 `restore`，验证真实请求恢复，再停止采集。`reset` 清空会话前确认所需证据已保留。

## 设备中继

确认已获全局代理修改授权及 Host 受信上游 `127.0.0.1:8888`，再用 `android_proxy` 配置 ADB reverse 中继。`android_network` 的 `status` 看配置，`events` 看每条连接首次方法、首代理状态、双向字节数和相对中继启动的单调毫秒。检查 `dropped`、`maxGapMs`，`configurationEvents` 仅描述配置。

`CONNECT` 只提供隧道元数据。中继不能确认 TLS 内的业务 URL、头、正文或复用连接内的请求总数。停用或代理归属变化可清空中继记录，先保存必要证据。结束时核对原代理和 reverse 恢复。

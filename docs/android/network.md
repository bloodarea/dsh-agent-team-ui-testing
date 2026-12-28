# Android 请求级网络证据

## 选择来源

本组全部工具不依赖 Frida：使用 ADB 与应用内 Android Debug Provider；Frida 仅用于 [进程级能力](native.md) 的 `native` 工具组。

| 入口 | 可证明的事实 | 边界 |
| --- | --- | --- |
| `p0` → `android_network` | ADB 代理配置、中继连接首次方法与状态、字节量、连接时间 | `CONNECT 200` 仅说明代理隧道握手成功。连接复用时看不到后续业务请求 |
| `network` → `android_network_session` 等 | 调试应用接入点报告的逐次调用，包括 HTTPS 应用层结果、时间、超时、模拟规则和脱敏字段 | 只记录通过调试桥封装、已完成的调用。应用缓存、重试、重定向是否逐次可见，取决于接入层。不会读取未接入的应用或安装证书 |
| 系统网络诊断 | 设备连接、代理与运行环境 | 无法直接证明业务响应或界面渲染 |

`coverage=no-request-source` 表示前台应用未提供可用的请求调试桥。可回看 `android_network`、日志和前台状态。受信代理若另行提供明文记录，应独立核对其来源及范围。本组不自动导入外部代理流量。

## 调试构建接入

在自建应用的 debug 源集中加入 [DshProvider.java](../../targets/android/test-sdk/DshProvider.java) 和 [DshNetwork.java](../../targets/android/test-sdk/DshNetwork.java)。仅在 debug manifest 的 `<application>` 下声明以下组件，确保只在可调试版本启用。Provider 会检查调用方为 ADB shell，并验证进程实例。不要打包进发布构建。

```xml
<provider android:name="org.dsh.testing.DshProvider"
          android:authorities="${applicationId}.dsh.test"
          android:exported="true" />
```

在运行网络调用的同一应用进程内初始化一次。只登记静态路由模板，使用小写主机名和 `:id` 等占位符，禁止填写账号、密钥、标识符、查询串和带用户信息的地址。应用自行保证模板和 Trace ID 不携带敏感信息。

```java
static final String LOGIN = "https://api.example.test/login";
static final DshNetwork NETWORK = new DshNetwork(LOGIN);
// Application.onCreate
DshProvider.register("network", NETWORK);
```

在工作线程包装实际 JSON 传输。`traceId` 为应用追踪系统提供的 32 位十六进制 ID，可传 `null`。`sendLogin` 代表应用自己的网络操作，返回 `DshNetwork.Result`，包含实际 HTTP 状态码、JSON 对象和响应字节数（未知填 `-1`）。抛出 `SocketTimeoutException` 时记为 `timeout`，其他 `IOException` 记为传输失败。未登记的模板直接执行原操作。

```java
DshNetwork.Result result = NETWORK.execute("POST", LOGIN, traceId, requestJson,
    () -> sendLogin(requestJson));
```

请求与响应在设备和 Host 两侧限制字段。示例桥仅报告 JSON 类型、已知响应长度，以及 `count`、`total`、`status`、`code`、`ok`、`success` 中的布尔值或范围在 ±1000000 内的整数。若这些字段含有个人信息或验证码，请在接入前移除。Host 还会去掉地址中的用户信息、查询、片段，限制 MIME 类型，丢弃任意字符串、嵌套对象和其余头部。`bodyCoverage=unavailable` 表示没有可交付的正文摘要。

## 采集和回放

1. 确认标签、代次、前台包和 PID。激活 `network` 后调用 `android_network_session {"action":"start","package":"org.example.debug"}`，保存返回的 `sessionId`。其余请求级操作除 `status` 均须传该 ID。多个标签并行时显式传 `tabId` 与 `generation`。
2. 触发登录等测试操作。`android_network_events` 按 `method`、`status`、`traceId`、`search`、`fromMs`、`toMs` 过滤，时间为 Host Unix 毫秒。以 `cursor` 作为下一页 `afterSeq`。`groups` 按方法和模板汇总当前过滤范围内的次数、失败数、最大与总耗时，最多返回 50 组。重复路由需结合请求意图、重试策略及 Trace ID 判断。
3. 用 `android_network_detail` 传 `seq` 检查错误、状态、摘要和 `mode`。`mock` 是合成响应，`offline` 是测试注入的失败，`delay` 包含注入耗时。`status=null` 无法证明服务端返回过 HTTP 状态。
4. `android_network_trace` 传 `seq` 和可选 `windowMs`，返回相关时间线序号。`trace-id` 表示共享追踪标识，`time-proximity` 仅为时间邻近。设备时间按读取往返中点折算，`uncertaintyMs` 为半程估计，不包含设备时钟跳变。结合日志、原生树、界面截图和应用状态确认响应是否呈现。
5. 各 Agent 可分别用 `android_network_subscribe` 的 `open`、`poll`、`close` 消费事件。每个 Agent 一个独立游标，重新 `open` 可指定 `afterSeq`，`missed` 表示本页跨过的缺失序号。只有发起采集的 Agent 能控制、停止或重置会话。
6. `android_network_session` 的 `stop` 读取末批结果并恢复规则。`android_network_evidence` 传 `format=jsonl` 或 `har`，每页最多 20 条，`content` 为可保存文本。逐页保留返回的会话、设备、覆盖及缺失信息。HAR 1.2 的 `_timingCoverage=total-only` 表示只有总耗时，未知 HTTP 版本、各阶段和原始大小不可据此推断。确认留证后再 `reset` 清除 Host 缓存。

设备侧最多保存最近 128 条，采集最长 15 分钟。Host 按查询拉取，最多保留 256 条。高频场景需定期 `poll` 或读取 `events`，`dropped` 包括未拉取就丢失和 Host 淘汰的请求。跨越开始或停止边界的在途调用可能缺失。`unavailable` 非空时只可引用已缓存证据，实例变化后恢复状态需另行确认。

## 受控场景及验证

`android_network_control` 只影响已登记的方法和模板。传入会话 ID、`method=POST` 和 `route=https://api.example.test/login`，一次设置一条规则。`delay` 加 `delayMs`（1–10000），`offline` 直接抛出测试异常，`mock` 加 `status`（200–599）返回空 JSON 对象。`ttlMs` 默认为 30000，范围 1000–60000。规则只影响之后开始的调用，延迟是否触发超时取决于应用的超时计时位置。

结束后调用 `restore`，检查 `control=normal` 并以一次真实请求回读验证，再 `stop`。关闭标签时会尝试停止，断连期间应用按单调时钟自行使规则过期。`bridge-lost-stop-unverified` 表示 Host 已停止拉取，应用侧停采和恢复未经确认。重连后先重试 `stop`，再决定是否 `reset`。恢复失败应记录为未验证，不能把模拟结果用作服务端证据。

可运行 `node --test --test-isolation=none tests/contracts/android-network.test.mjs` 验证 Host 的调试桥协议、脱敏、分页、跨 Agent 消费和恢复路径。设备验证还需在接入示例的调试构建分别执行正常、离线、模拟、恢复后的同一路由，核对应用实际结果与事件模式。

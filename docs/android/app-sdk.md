# Android 应用测试接口

自建调试应用可以主动提供状态、调用事件、组件树和资源目录。`runtime` 与 `resource` 分组分别激活。先用 `android_runtime_capabilities` 指定前台 `packageName`，确认 `pid`、进程实例 `instanceId`、`adapter` 和 `groups`。未注册的组、前台身份不符、应用重启或返回超限时，停止判定并重新检查。`groups` 仅说明注册了接口，具体可读字段以目录和实测返回为准。

## 接入调试构建

把 [DshProvider.java](../../targets/android/test-sdk/DshProvider.java)、[DshState.java](../../targets/android/test-sdk/DshState.java) 放进应用的 `src/debug/java/org/dsh/testing/`。在调试版 Manifest 的 `<application>` 内加入以下声明。仅允许 ADB shell UID 2000，要求应用带 `FLAG_DEBUGGABLE`。请使用默认应用进程，在测试设备上以普通 shell 运行，避免多用户或工作资料中同名应用的歧义。发布版不要包含测试源码或提供程序。

```xml
<provider android:name="org.dsh.testing.DshProvider"
    android:authorities="${applicationId}.dsh.test"
    android:exported="true" android:permission="android.permission.DUMP" />
```

在调试版 `Application.onCreate()` 注册需要的组。下面的字段只保存在进程内，实际应用可把这些回调接到测试状态存储。写入回调必须线程安全、校验业务范围并立即反映实际值，避免从 UI 主线程同步等待提供程序。

```java
final java.util.concurrent.atomic.AtomicInteger count = new java.util.concurrent.atomic.AtomicInteger(3);
final java.util.concurrent.atomic.AtomicBoolean record = new java.util.concurrent.atomic.AtomicBoolean(false);
DshState runtime = new DshState("runtime");
runtime.add("inventory.count", new DshState.Field() {
    public Object get() { return count.get(); }
    public void set(Object value) {
        double n = ((Number)value).doubleValue();
        if (n < 0 || n > 100 || n != Math.floor(n)) throw new IllegalArgumentException();
        count.set((int)n);
    }
});
runtime.add("inventory.full", () -> count.get() == 100);
DshProvider.register("runtime", runtime);
DshState points = new DshState("instrumentation");
points.add("refresh", new DshState.Field() {
    public Object get() { return record.get(); }
    public void set(Object value) { record.set((Boolean)value); }
});
DshProvider.register("instrumentation", points);
```

应用在数据变更时调用 `runtime.event("inventory.count", payload)`，在已启用的测试点内调用 `if (record.get()) points.event("refresh", payload)`。`payload` 为脱敏的 `JSONObject`，可包含 `traceId`、`durationMs`、摘要参数和返回摘要。事件自动加入 `id`、`seq` 和设备墙钟 `timeMs`。不要登记密码、登录凭据、用户隐私或任意命令。记录按组隔离，`runtime` 的 `trace`、`profile` 只统计该组提供的事件。

## 操作与恢复

| 工具 | 操作 |
| --- | --- |
| `android_runtime` | `catalog` 查字段及可写性，`query` 按 `type` 或 `contains` 过滤，`read` 按 `id` 读取。`threads` 列出本进程 Java 线程，`stack` 以线程 `id` 重新采样，最多 48 个线程，每个最多 24 帧。 |
| `android_runtime` | `set` 使用同类型的布尔值、数字或字符串，写后立即回读。结束时以同一个 Agent 和字段 `id` 执行 `restore`。应用可约定 `animation.paused` 布尔值及 `animation.positionMs` 数字字段，须自行接入动画时钟，先暂停再定位，恢复时逆序。 |
| `android_instrumentation` | `list` 查询预声明测试点，`attach` 按 `id` 启用布尔开关，`events` 检查实际调用，`detach` 恢复开关原值。没有通用进程附加或代码修改。 |
| `android_runtime`、`android_resource` | `snapshot` 分别取得两个 `snapshotId`，`compare` 传 `beforeId`、`afterId` 返回增删改。每个设备标签每个 Agent 合计保留最近 8 个快照，要求同一代次、包、进程实例及组。目录不完整时拒绝创建快照。 |
| `android_runtime`、`android_resource` | `watch` 用 `afterSeq` 增量轮询，下一次传回 `nextSeq`。`gap` 说明起点前有事件被淘汰。每组最多保留 256 条并限制总大小。`android_runtime` 的 `events`、`trace` 和 `profile` 也支持游标，`trace` 需传 `traceId`。`profile` 仅统计当前页次数及已记录的耗时。 |

测试写入需要控制权。提供程序保存原值并在约 60 秒后尝试恢复，标签释放也会尽力恢复。进程挂起可能延迟计时器，测试应主动恢复后重新读取。恢复时若观察到业务代码已改值，返回冲突，避免覆盖后续变化。传输中断时先检查当前值，原 Agent 可对该 `id` 尝试恢复。仅注册可撤销的内存状态，应用进程退出后无法恢复持久化副作用。切换进程后重新发现并从新游标开始。

## 跨平台树和资源

使用 `DshProvider.setAdapter("Unity")` 标明实际来源。可以由原生 View、Compose 语义、WebView DOM、Flutter Widget、React Native 或 Unity、Unreal、Cocos、Godot 调试模块主动生成目录。需要应用实现相应数据采集，普通 ADB 无法自动遍历这些内部对象。下面示例演示最小数据格式。

```java
DshProvider.register("tree", new DshState("tree", () -> new org.json.JSONArray()
    .put(new org.json.JSONObject().put("id", "button").put("type", "Button")
        .put("layout", new org.json.JSONObject().put("alpha", 0.9))
        .put("sources", new org.json.JSONObject().put("alpha", "View.getAlpha"))), null));
DshState assets = new DshState("resource", () -> new org.json.JSONArray()
    .put(new org.json.JSONObject().put("id", "icon-1").put("type", "Texture")
        .put("name", "icon").put("refs", 1).put("bytes", 4096)
        .put("dependencies", new org.json.JSONArray())), null);
DshProvider.register("resource", assets);
```

- `android_runtime_tree` 的 `tree` 查询扁平节点，应用使用 `parentId` 表达关系。`layout` 按 `id` 读取 `layout` 键值和 `sources` 逐项来源，未声明来源时标明来自调试接口。建议为 bounds、padding、margin、字号、Insets、测量尺寸等显式记录单位和坐标空间。
- `android_resource` 的 `catalog`、`list`、`query`、`detail` 查询目录，`dependencies` 返回直接依赖、解析状态及反向引用。用唯一 `id` 区分实例，可附 `name`、`type`、`state`、`progress`（0 到 1）、`refs`、`cached`、`sceneExited`、`bytes`、`gpuBytes`、包地址、异步句柄和着色器编译状态。进入和退出场景时调用 `assets.event(id, payload)` 记录加载、引用与释放。
- `preview` 需实现 `DshState.Preview` 回调，仅按目录内 `id` 返回允许展示的 PNG 或 JPEG 数据 URI。`export` 分页返回 JSON 元数据，不导出原始资源包。`analyze` 可选 `budgetBytes`，报告同名实例、未完成加载、退出后未标记缓存的引用和已知占用。`bytesKnown`、`gpuBytesKnown` 是提供相应指标的实例数，不能将缺失项当作零。缓存、GC、重复进出场景和引用链需另行复核，不能仅凭常驻数据判定泄漏。

## 协议边界与验证

Host 调用 `content://<packageName>.dsh.test` 的 `dsh_v1` 方法，参数为无填充 Base64URL 编码的 UTF-8 JSON `{action,args,instanceId}`，发现时省略实例 ID。响应 `Bundle` 的 `dsh` 字段采用相同编码。请求编码后最多 16384 字符，响应编码前最多 256 KiB，每个目录最多 2048 个唯一 ID，ID 最长 128 字符。查询按 `offset`、`limit` 分页，单页最多 100 项。目录分页发生在 Host 端，应用必须限制导出范围。超限或接口未启用时检查应用注册及数据规模，勿将不可用判为没有事件。

使用 `node --test --test-isolation=none tests/contracts/android-app-sdk.test.mjs` 验证协议、快照隔离、恢复、事件和资源分析。真实设备上先读取 `inventory.count`，创建快照，写入边界值，再取快照并对比，最后恢复并复读。重启应用后旧快照应失效。结合界面、日志或网络中的同一 Trace ID 检验业务结果，独立记录缺少的证据。

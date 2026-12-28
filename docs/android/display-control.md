# Android 显示、系统栏与动画控制

在已授权的测试设备上用 `android_display_control`（`p0`）和 `android_motion_control`（`t4`）。两者都提供 `inspect`、`apply` 和 `restore`。变更会影响设备上的其他应用。先记录 `inspect` 结果，确认设备、当前 Android 用户、标签和连接代次。写入与恢复都要带 `tabId`、`generation`，持有租约时一并带上 `leaseId`。

## 显示适配

| apply 字段 | 含义 |
| --- | --- |
| `rotation` | 相对设备自然方向的 0、90、180、270 度，自动关闭自动旋转。自然方向可能为横屏，应用也可锁定方向。 |
| `autoRotate` | 布尔值，启用时请省略 `rotation`。 |
| `size` | `{width,height}`，各 320–8192，最多 16,777,216 像素，设置默认显示器测试分辨率。 |
| `density` | 120–960 dpi，改变像素与 dp 的换算。 |
| `fontScale` | 0.5–3，影响 sp 字体。 |
| `stayAwake` | 布尔值，开启时为交流电、USB、无线充电设置常亮，电池供电时无此保证。 |

例如先执行 `android_display_control` 的 `{"action":"apply","tabId":"实际标签","generation":2,"rotation":90,"fontScale":1.3}`。待旋转与布局稳定，重新截图、读取显示空间和控件树，再检查被截断的文本。显示变更会使旧几何与标注失效。设备像素约等于 dp × 有效 density / 160。传统线性缩放下，sp 还要乘以 `fontScale`，新版 Android 可能采用非线性字体缩放，实际字号以应用测量值为准。

`inspect.settings` 的 `size` 和 `density` 区分 `physical` 与覆盖值 `value`，后者为 null 表示未覆盖。其余字段保留 Android 设置原文，`rotation` 读数为四分之一圈数，`stayAwake` 为电源类型位掩码。缺失设置的 null 与读取失败的 `unavailable` 分开报告。

`windows` 从 `dumpsys window displays` 提取显示框、刘海边距与系统栏等 Insets 来源，坐标均为设备像素。`cutoutSafeFrame` 只扣除刘海边距，`estimatedContentFrame` 还扣除已识别、可见且跨整边的系统栏，矩形顺序为左、上、右、下。不同系统输出格式和权限会影响覆盖，缺字段保留 null 或空列表。分屏、沉浸式、输入法覆盖和应用消费 Insets 的情况要结合窗口与应用实测核对。

## 动画与恢复

`android_motion_control` 可独立设置 `windowScale`、`transitionScale` 和 `animatorScale`，范围均为 0–10。0 关闭相应系统动画，1 为正常倍率。自绘动画时钟需要[应用测试接口](app-sdk.md)显式注册 `animation.paused` 和 `animation.positionMs` 可写字段，使用 `android_runtime` 的 `set`、`restore` 管理。

每组首次修改某字段时保存原值，每次写后回读。成功只证明配置读数一致，仍应检查画面和实际帧耗时。部分失败会尝试回滚本次操作。应用与恢复期间保持同一 Agent 和 Android 用户，分别对使用过的两个工具执行 `{"action":"restore","tabId":"实际标签","generation":2}`，然后 `inspect` 比较原值并确认 `pendingRestore` 已清空。恢复失败时保持标签打开，检查连接和权限后重试。标签释放时也会尝试恢复，断连、强制退出或 Android 用户变化可能使自动恢复失败，需按已记录原值人工核查。

## 验证

运行 `node --test --test-isolation=none tests/contracts/android-display-control.test.mjs` 检查模拟设备的读数解析、重复修改、错误回滚、隔离和释放。真实设备另行验证旋转后的截图方向、系统栏遮挡、字体变化和恢复后的设置读数。

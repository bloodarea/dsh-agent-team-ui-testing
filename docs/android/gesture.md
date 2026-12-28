# Android 手势与中文输入

在 [Android 工具与能力](tools.md) 中激活 T1。先确认设备标签、代次、控制权和应用包名。`android_ime.list` 只读，其余操作都要求可写目标。提交、清空和替换会改变应用状态，只对已授权的测试数据使用。

## 设备像素手势

`android_gesture` 使用 ADB 通道。每次传入 `expectedPackage` 和当前原始设备画面的 `frameWidth`、`frameHeight`、`geometryVersion`。坐标原点在左上角，右边和下边不包含在范围内。缩略图、局部截图和 dp 坐标需先转换。旋转、窗口变化或重新连接后重新读取目标。

| action | 参数与行为 |
| --- | --- |
| `doubleTap` | `x, y`，相隔约 120 ms 的两次按下 |
| `longPress` | `x, y, durationMs`，500–5000 ms |
| `drag` | `x, y, x2, y2, durationMs`，使用 Android `input draganddrop` |
| `path` | `points` 含 2–128 个 `{x,y}`，按相邻点等时间分段插值 |
| `multi` | `paths` 含 2–5 条路径，各指同时开始和结束 |
| `pinch` | `x, y, radius, endRadius`，两指从水平直径两端对称移动 |
| `rotate` | `x, y, radius, degrees`，正角顺时针，最大一圈 |
| `sequence` | `events` 含 2–512 个 `{pointer,phase,x,y,atMs}`，`pointer` 为 0–4，时间相对开始时刻，须非递减并在 0–5000 ms 内。每根手指由 `down` 开始，可多次 `move`，最后必须 `up` |

拖拽、路径、多指、缩放和旋转均需 `durationMs`，范围 50–5000 ms。以下示例在按住 300 ms 后移动并释放，调用时替换为实测目标信息。

```json
{
  "action": "sequence", "expectedPackage": "org.example.demo",
  "frameWidth": 1080, "frameHeight": 1920, "geometryVersion": 1,
  "events": [
    {"pointer": 0, "phase": "down", "x": 240, "y": 400, "atMs": 0},
    {"pointer": 0, "phase": "move", "x": 300, "y": 420, "atMs": 300},
    {"pointer": 0, "phase": "up", "x": 300, "y": 420, "atMs": 400}
  ]
}
```

除原生拖拽外，工具使用独立的 scrcpy 5.2 控制连接，关闭音视频和剪贴板同步。需要设备允许 shell 注入触控。`receipt=socket-write-only` 仅说明消息已写入连接。注入精度受系统调度影响，设备断连时无法保证释放事件送达。请通过控件状态、截图或应用事件核实结果。

## 输入法与提交

1. 由操作者安装 [实验组件](../../targets/android/companion/README.md) 1.1 或更新版本，在系统输入法设置中主动启用 **DSH Experiment IME**。此输入法没有日常键盘界面。不要用真实账号口令或其他敏感数据测试，传输时使用的 Base64 编码不提供保密性。
2. `android_ime` 用 `action=list` 获取 `active` 和 `enabled`，记录原输入法。用 `action=select`、`imeId=org.dsh.android.companion/.ExperimentIme` 切换。只能选择当前 Android 用户已启用的项目。
3. 聚焦可编辑控件。指定 `expectedPackage`，用 `unicode` 在光标处提交 `text` 或替换选区，用 `replace` 全选后写入 `text`，用 `clear` 全选并清空。文本上限 512 个 Unicode 码点。设备端校验调用者为 ADB shell 并检查编辑器包名，未就绪时请重新确认焦点。输入法不会读取原文。
4. 需要明确提交时单独用 `submit`。只执行编辑器声明的 GO、SEARCH、SEND 或 DONE。普通回车使用 `android_input` 的 ENTER。自绘输入框可能不实现标准编辑器协议，派发后应独立复查结果。
5. 使用 `restore` 恢复本次切换前的输入法，再用 `list` 核实。输入法记录绑定设备标签代次、会话与 Android 用户。若他人切换了输入法，恢复会拒绝覆盖。断连、宿主异常退出或设备策略限制时，请在系统设置中核实并按需手动恢复。

# Android 动态截图与历史帧

在 Android 视图用 `android_tools` 激活 `t4`。先对准目标标签，再用 `android_motion_session` 启动有界采样。

```json
{"action":"start","durationMs":4000,"sampleIntervalMs":250,"maxFrames":16,"maxBytes":16777216}
```

记录 `motionSessionId`，在采样期间执行要验证的操作。用 `action: "status"` 查询，或用 `action: "stop"` 提前停止。两者都可传会话 ID，省略时使用当前目标下当前 Agent 最近的会话。默认持续 3000 毫秒、间隔 250 毫秒、最多 24 张和 16 MiB。可设置 100～30000 毫秒、间隔 100～5000 毫秒、最多 120 张和 32 MiB。先达到的限制生效。

## 读取历史

`android_motion_observe` 默认返回帧元数据。`frameId`、`seq`、`window` 可组合筛选，时间窗按采样开始后的宿主单调接收时间计算，单位毫秒，两端均包含。序号从 1 开始，采样失败的时隙也占序号。`includeImage: true` 返回原始 PNG，填写 `region` 返回设备像素裁剪。两种取图方式均需唯一匹配。以下示例中的会话 ID 要替换为实际值。

```json
{"motionSessionId":"<id>","window":{"fromMs":0,"toMs":1000}}
```

```json
{"motionSessionId":"<id>","seq":2,"region":{"x":20,"y":40,"width":160,"height":80}}
```

检查 `frames[].available`、`gaps` 和 `integrity`。历史查询里的采样统计和缺口覆盖整个会话。原图与静态截图共享 192 张、64 MiB 缓存，保留至多 10 分钟，容量不足时先淘汰旧图。已经淘汰的图不能通过再次截图恢复。只有同工作区、会话、Agent、目标和代次能读回图像。

## 按证据判定

`android_motion_analyze` 不传 `assertions` 时返回相邻帧差及像素稳定区间。`threshold` 默认 0，按 RGBA 最大通道差计算，`freezeMs` 默认 1000 毫秒。稳定区间只说明采得的像素稳定，结论为 `INCONCLUSIVE`。

指定 `assertions` 时，每项使用唯一 `id`，按需在各项中填 `region`、`masks` 和 `thresholds`，不要再传顶层 `region`、`threshold` 或 `freezeMs`。

```json
{
  "motionSessionId":"<id>",
  "window":{"fromMs":0,"toMs":1000},
  "assertions":[
    {"id":"change","type":"region-change","region":{"x":20,"y":40,"width":160,"height":80},"thresholds":{"minArea":8}},
    {"id":"flash","type":"flicker","thresholds":{"maxDurationMs":150}},
    {"id":"cadence","type":"jank","expectedIntervalMs":250}
  ]
}
```

| 类型 | 主要参数与默认门槛 |
| --- | --- |
| `frame-diff` | YIQ 像素阈值 `pixelThreshold` 0.1，变化比例 `changeRatio` 0.01 |
| `region-change` | 同上，最小面积 `minArea` 4 像素 |
| `flicker` | `changeRatio` 0.2，`stableRatio` 0.01，`brightnessDelta` 64，`maxDurationMs` 100 |
| `freeze` | `stableRatio` 0.001，`minDurationMs` 500，至少三帧并核实独立参考区域 |
| `jank` | 必填预期截图间隔 `expectedIntervalMs`，`intervalFactor` 2 |
| `trajectory` | 必填 `query`，如 `{"method":"color","color":[255,0,0],"minArea":4}`，最大步长 `maxStep` 80 像素 |
| `transition` | `changeRatio` 0.01，`stableRatio` 0.001，`stableSamples` 3 |

冻结断言仅适用于测试场景明确要求目标持续运动的时段。先用历史查询确定同一窗口的首帧与末帧 ID。选择另一块持续运动的区域作为参考，避免把静止背景当作待测动画。

```json
{
  "motionSessionId":"<id>",
  "referenceRegion":{"x":0,"y":0,"width":50,"height":50},
  "assertions":[{
    "id":"spin","type":"freeze","region":{"x":100,"y":100,"width":80,"height":80},
    "expectation":{"motionExpected":true,"sourceEventId":"<首帧 ID>","referenceEventIds":["<末帧 ID>"]}
  }]
}
```

参考区域必须与目标分离，每对相邻帧中至少 1% 的参考像素最大通道差超过 0.1。ID 未核实、参考不动或仅收到输入时，不能确认冻结。即使判定失败，也只能说明目标区域在期望运动时呈现稳定像素，不能单独证明应用线程阻塞。

## 结果核验

- 以 `sampling.measured` 检查截图实际节奏。`jank` 只分析截图到达间隔。预览显示帧率与应用渲染帧耗时应分别从调试面板和设备性能诊断读取。
- 先查看总判定、`reasons`、`limitations` 及各断言的采样充分性。低采样不能排除瞬时异常。会话仍在进行或有缺口时，局部 `observations` 只可辅助定位。出现 `geometry-changed` 后应缩短窗口或重新采样。
- 像素断言单次最多解码 24 × 1024 × 1024 像素。遇到 `pixel-work-limit` 时缩小时间窗。裁剪分析区域不能降低整帧解码量。
- 用 `node --test --test-isolation=none tests/contracts/android-motion.test.mjs tests/contracts/android-visual.test.mjs` 验证取图、采样缺口、映射、冻结和访问隔离。真机验证时，分别在已知运动和静止场景下核对历史帧、区域变化与参考信号。

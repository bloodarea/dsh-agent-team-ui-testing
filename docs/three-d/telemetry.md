# Blender 结构化遥测

[telemetry 模块](../../targets/three-d/spec/telemetry.js) 提供 `createBlenderTelemetry`、`assertTelemetryShape` 和 `attachTelemetryToTool`，供调用方统计工具与制作阶段的实际消耗。它不新增 `blender_*` 工具，也不把遥测字段注入工具输出。

```js
import { createBlenderTelemetry, attachTelemetryToTool, assertTelemetryShape }
  from '../../targets/three-d/spec/telemetry.js';
const telemetry = createBlenderTelemetry();
const measuredTool = attachTelemetryToTool(toolDefinition, telemetry);
telemetry.stage('model');
// 通过 measuredTool 执行实际工具，再按已观察事实记录脚本、断言、渲染和导出。
telemetry.endStage('model');
const summary = telemetry.summary();
const validation = assertTelemetryShape(summary);
```

## 十一个摘要字段

| 字段 | 含义 |
| --- | --- |
| `toolCallsTotal` | 成功与失败的工具调用总数 |
| `toolCallsByTool` | 按工具名统计的调用数 |
| `scriptExecCount` | 显式记录的脚本执行数，不从工具名推测 |
| `rollbackCount` | 显式观察到的回滚次数 |
| `totalElapsedMs` | 创建 collector 到最近一次记录的耗时 |
| `stageTimingsMs` | 已结束阶段的累计耗时 |
| `verifyAssertions` | `{pass, fail, unknown}` 逐断言计数 |
| `silhouetteIoU` | 最近一次记录的剪影 IoU |
| `finalTrianglesEvaluated` | 最近一次渲染记录的求值后三角面数 |
| `exportFormats` | 去重的已记录导出格式数组 |
| `exportBytes` | 已测导出字节数之和 |

未测量字段保留 `null`，`exportFormats` 未记录时为 `[]`。已测得零值必须保留 `0`，例如无回滚、空断言中的某类结果、零字节或零三角面；不能把未采集数据写成零。全新 collector 尚未记录调用时 `toolCallsTotal/toolCallsByTool` 为 `null`。任一导出缺少字节测量时，总 `exportBytes` 为 `null`。

用 `recordToolCall`、`recordScriptExec`、`recordVerify`、`recordReferenceDiff`、`recordRender`、`recordExport` 分别记录事实。`stage/endStage` 配对；尚未结束阶段没有完整耗时。`summary()` 返回独立快照，不采样新时间；重复读取不会改变耗时或计数。`toolCalls` 诊断记录包含 action、成功状态、耗时与原始错误码。

`attachTelemetryToTool` 保持参数/输出 Schema 引用，原样透传同步或异步结果及原始异常。遥测记录器失败也不能替换工具结果；工具业务是否成功仍以原始返回为准。

## 验证

用 `assertTelemetryShape(summary)` 检查所有字段的存在、类型与范围；确认未测值、实测零值和失败调用均准确保留。检查 wrapper 前后输出与错误对象保持相同，不出现附加遥测字段。可运行 [遥测契约测试](../../tests/acceptance/blender-v6-telemetry.mjs)。

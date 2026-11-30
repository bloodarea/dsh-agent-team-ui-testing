# 白盒参考图分析与视觉比对

`blender_reference_analyze` 的 `profile='whitebox_v2'` 在 CPU 上提取可复核的二维形状与表面线索，无需可选视觉模型。先冻结参考图为 ArtifactStore 产物并保留 SHA-256，再按工具入参调用：

```json
{
  "action":"analyze",
  "profile":"whitebox_v2",
  "references":[{"sourceId":"src_front","artifactId":"art_reference","sha256":"<源产物的 SHA-256>"}],
  "anchors":[{"sourceId":"src_front","p1":[0.2,0.5],"p2":[0.8,0.5],"lengthMeters":1.2}]
}
```

示例中的产物身份与摘要须替换为实际返回值。`references` 为 1–8 项；`regions` 可按 `sourceId` 与 `regionId` 提供 `rectPx=[x,y,width,height]`，矩形必须在原图内。图库来源先冻结，图库 ID 不能替代不可变产物身份。完整声明见 [参考分析输入 Schema](../../schemas/blender/tools/v1/blender_reference_analyze.input.schema.json)。

## 解码与输出

支持 PNG、baseline JPEG 和 WebP 的 VP8L lossless。VP8 lossy、ICC 色彩配置、需要 EXIF 方向变换以及动画输入明确返回算法层 `ALGORITHM_UNAVAILABLE`；工具错误映射为 `CAPABILITY_UNSUPPORTED`，不把无法分析的输入报告为成功。图库能展示某格式不代表 CPU 分析器能解码它。

输出包含 `mask`、`edges`、`bbox`、`aspectRatio`、`centroidPx`、`symmetryScore`、`palette`、`specularRatio`、`surfaceSuggestion` 与 `calibration`，并发布分析报告与派生图像产物。报告顶层给出第一张参考图的上述摘要；全部参考图的结果保存在 `resultArtifactId` 指向的 JSON 报告内。mask/edges 为专用二进制产物，沿 `artifactId` 获取，不直接当 PNG 解码。多尺度金字塔与 ROI 映射有独立 helper；工具接受 `regions` 字段，但当前 `whitebox_v2` 工具分支分析整图，不返回逐 ROI 或金字塔结果；需要局部分析时先冻结裁剪图再提交。前景来自 alpha 或背景色差，结果附置信度和 `source='cpu-heuristic'`：色板、高光占比和表面建议是图像启发式线索，不能证明真实材质参数。

`anchors` 的 `p1/p2` 是 `[0,1]` 内的归一化二维坐标；两点须不同，`lengthMeters>0` 表示同平面已知长度。有有效锚点时 `calibration` 为 `calibrated-planar`，给出 `metersPerPixel`、`widthMeters`、`heightMeters`、`uncertaintyMeters`；无锚点时尺度为 `undecidable`。平面尺度不证明透视已校正，也不能推断纵深、背面或绝对材质参数。

## 参考图与采集产物比对

白模阶段先对齐参考视角，再用 `blender_capture` 获取不可变产物；多视角优先 `inspection_sheet`，单视角比较选择与参考对应的截图。提交 `blender_verify` 的断言，例如：

```json
{
  "id":"front_match","kind":"reference_diff","subject":"art_capture",
  "reference":"art_reference",
  "expected":{"minIoU":0.9,"mode":"silhouette"},
  "tolerance":{"value":0.1,"unit":"ratio"}
}
```

将断言置入合法的 `blender_verify(action='verify', source=..., assertions=[...])` 请求，并提供该来源所需的身份与摘要。也可在 `expected` 内给出 `referenceArtifactId`、`captureArtifactId`；`mode` 支持 `silhouette|color_layout`。这两种模式均使用确定性前景度量，当前通过规则相同。

`actual` 返回 `silhouetteIoU`、`aspectRatioDelta`、`centroidShift`、`paletteDistance`、`diffArtifactId` 和 `judgment`。差异图为参考轮廓、采集轮廓、叠加差异三栏。通过要求 `silhouetteIoU >= expected.minIoU` 且 `aspectRatioDelta <= tolerance`，默认分别为 0.9 与 0.1；重心与色差供诊断，不单独加入通过条件。无可用前景等证据不足情形返回 `unknown` 与 `limitation`。

比对前检查 mask 是否合理、两图是否为同视角；查看差异图与偏差方向后再调整比例。二维剪影吻合不证明隐藏几何或动态过程正确，仍需 [场景与断言证据](blender-agent.md#验证与证据)。

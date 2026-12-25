# 原生笔刷编辑（Sculpt / Texture Paint）

```json
{"id":"native-editing","version":"1.0.0","requiredOps":[{"opId":"script.exec","minOpVersion":1},{"opId":"sculpt.stroke","minOpVersion":1},{"opId":"paint.image_stroke","minOpVersion":1}]}
```

需要“像用笔刷一样”局部改动几何或贴图像素时，用受控操作 `sculpt.stroke` 与 `paint.image_stroke`（经 `blender_scene_apply`）。它们调用 Blender 自带的笔刷算子并回读实际变化：**不需要、也不应模拟鼠标/键盘事件**——笔划轨迹就是一组坐标数据。

## 通用前提

- 视角必须在 `VIEW_3D` 窗口区域可见：`stroke` 的点是**当前 `VIEW_3D` 窗口区域的归一化坐标** `[u, v]`（0–1，原点在左下角）。实际落点由当前视角把这条射线投到表面决定：先用 `blender_view.action=set|focus|preset` 把目标摆到视图中央，再按需要的位置给 `u, v`。
- `stroke` 最多 4096 个点。`size` 是笔刷像素直径（>0，≤1000）；`strength` 是 0–1。
- 返回的是回读结果（`changedVertices` / `changedPixels` / 前后 sha）；`FINISHED` 不等于生效——**必须看这些计数**，为 0 就当作没改。
- 写入纳入 `blender_scene_apply` 的 checkpoint：批失败自动回滚；需要主动回退用 `blender_control.action=rollback`。

## sculpt.stroke

几何笔刷（默认 `SMOOTH` 平滑）。

| 字段 | 说明 |
| --- | --- |
| `sceneId` | 必填，`scn_...` |
| `target` | 必填，`{stableId}` / `{name}` / `{stableIds}` |
| `stroke` | 必填，归一化窗口坐标 `[[u, v], ...]`，一笔连续路径 |
| `brush` | 可选，`Brush.sculpt_brush_type`，默认 `SMOOTH`；如 `DRAW`、`INFLATE`、`GRAB`、`FLATTEN`、`PINCH` |
| `size` | 可选，笔刷直径（像素），默认 50 |
| `strength` | 可选，0–1，默认 0.5 |
| `maskVertexGroup` | 可选，顶点组名：组内顶点可被笔刷改，组外顶点写 `.sculpt_mask=1` 受保护 |

行为：切到 Sculpt 模式（先 `ed.undo_push` 划 undo 边界），按给定笔刷类型/尺寸/强度调用 `bpy.ops.sculpt.brush_stroke(stroke=..., override_location=True)`，然后切回 OBJECT 回读全部顶点坐标。没有笔刷时新建一个当前模式的笔刷；同时关闭对称轴与压感强度。

返回（`steps[].objects[]`）：`object`、`operator`、`result`、`elapsedMs`、`strokePoints`、`vertexCount`、`viewportPx`、`viewportOffset`、`maskedVertices`、`changedVertices`、`maxDisplacement`、`coordsBeforeSha256`、`coordsAfterSha256`、`undoBoundary`。

要点：

- **SMOOTH 只对“不平”的几何有可见效果**：平面网格上不会有任何位移。先有凸起/凹坑/折边，再平滑。
- 要保护周围，用 `maskVertexGroup`（组内=可改）；`maskedVertices` 是受保护顶点数。
- 先 `blender_view.action=focus` 把目标框到视图中央，再给中心附近的 `u, v`。

最小示例（`blender_scene_apply`，`action=apply`）：

```json
{"ops":[{"opId":"sculpt.stroke","args":{"sceneId":"scn_demo","target":{"stableId":"part_head"},"stroke":[[0.46,0.5],[0.5,0.5],[0.54,0.5]],"brush":"SMOOTH","size":90,"strength":1}}]}
```

## paint.image_stroke

用 Texture Paint 在已登记的图像上落笔（手绘补色）。

| 字段 | 说明 |
| --- | --- |
| `sceneId` | 必填 |
| `target` | 必填，带 UV 与图像材质槽的网格 |
| `image` | 必填，已存在的 `bpy.data.images` 名（作为 paint canvas） |
| `stroke` | 必填，归一化窗口坐标 `[[u, v], ...]`，**每个点一笔（dab）** |
| `color` | 可选，线性 RGB `[r, g, b]`（0–1），默认沿用笔刷当前颜色 |
| `size` | 可选，笔刷像素直径，默认 50 |
| `strength` | 可选，0–1，默认 1 |

行为：切到 Texture Paint 模式（`tool_settings.image_paint`），设 canvas 为 `image`，**关闭 `unified_paint_settings.use_unified_color`** 并把 `brush.color` 设为给定线性色，`blend=MIX`、关闭压感；每个点作为一笔调用 `bpy.ops.paint.image_paint(stroke=...)`，完成后回读像素。

返回（`steps[].objects[]`）：`object`、`operator`、`result`、`elapsedMs`、`dabs`、`finishedDabs`、`image`、`imageSize`、`viewportPx`、`viewportOffset`、`changedPixels`、`maxChannelDelta`、`pixelsBeforeSha256`、`pixelsAfterSha256`。

要点：

- 颜色是**线性**值，不要先转 sRGB；`use_unified_color` 开着且统一色为黑时，笔划会画成黑色。
- 落点要与 UV 区域对上：确认 3D 视图里该位置可见；需要精确落点时，用 `region_3d.perspective_matrix` 把 UV 对应的 3D 点投到屏幕（`(ndc + 1) / 2`）再归一化。
- `image` 必须是 `bpy.data.images` 中已有的图像；外部图片先用 `blender_project.action=loadAsset` 登记。

## 常见坑

| 现象 | 处理 |
| --- | --- |
| `sculpt.stroke` 返回 `FINISHED` 但 `changedVertices=0` | 平面网格上 SMOOTH 没有可平滑的曲率；换 `DRAW` 等笔刷，或在有起伏的几何上试 |
| 落点偏了 | 归一化坐标按当前 `VIEW_3D` 窗口算；先 `blender_view.action=focus` 或 `preset` 重框目标 |
| 纹理越画越黑 | 确认 `use_unified_color=False` 且 `color` 传线性值 |
| 工作区没有 `VIEW_3D`（如 `rendering`） | 返回 `CAPABILITY_UNAVAILABLE`；先切回 `modeling` / `shading` / `layout` |
| 笔划很长 | 点数最多 4096；长笔划分段多批，用 `blender_control.action=checkpoint` 留回退点 |

## 输入、输出与验收

- **输入**：`sceneId`、`target`、`stroke` 与可选笔刷参数（见上表）。`stroke` 是无量纲的 0–1 归一化坐标；`size` 的单位是像素；`strength` 无量纲。
- **输出**：`steps[].objects[]` 的回读指标。以 `changedVertices` / `maxDisplacement` / `changedPixels` / `maxChannelDelta` 与前后 sha 作为**证据**，不以 `FINISHED` 当证据。
- **门槛**：验收门槛与容差由任务给定；达到门槛才可宣称改成功，未验证记 `unknown`，被阻塞项写入 `blockers`。
- **来源**：数值来自 Blender 实际回读（顶点坐标 / 图像像素），不来自估算。

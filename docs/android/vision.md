# Android 静态视觉

通过 `android_tools` 激活 `p0` 与 `t3`，先用 `android_screenshot` 取得原始设备帧的 `frameId`。坐标以原图左上角为原点，使用设备像素。`region` 包含 `x、y、width、height`，右、下边界不计入区域。截图裁剪、缩放和标注生成的派生图不能直接当成设备坐标使用。更换标签、重新连接、帧过期或被淘汰后应重新截图。

## 图像处理与识别

`android_vision_image` 按裁剪、预处理、放大、统计、标注的顺序输出 PNG。`factor` 取 1～4，`interpolation` 可选 `nearest` 或 `bilinear`，输出最多 4,194,304 像素。预处理可串联 `grayscale`、`normalize`、`blur`、`threshold`、`channels`。统计不包含新增标记。矩形 `rect` 用 `region`，十字 `cross` 和数字 `number` 用 `point`，箭头 `arrow` 用 `point` 和 `to`。所有标记均使用输出图像像素。还原原图位置时，先分别除以 `scaleX` 和 `scaleY`，再加裁剪原点。

`android_vision_find` 直接返回原图像素坐标。用 `region` 限定搜索范围，避免模板在大图中穷举超出计算预算。

| method | 参数和判读 |
| --- | --- |
| `color`（默认） | `color` 为三个 0～255 的 RGB 通道，`tolerance` 默认 16，`minArea` 默认 4 |
| `components` | 查找和 `background` 不同的连通区域，背景默认白色 |
| `edges` | `edgeThreshold` 控制边缘阈值，默认 32 |
| `template` | 从同目标 `templateFrameId` 取 `templateRegion` 作为模板，`minScore` 默认 0.95，`stride` 默认 1。扩大步长可能漏掉命中 |

例如，用已知图标区域在新帧内找同尺寸图标。

```json
{
  "method": "template",
  "frameId": "<新帧 ID>",
  "templateFrameId": "<已知帧 ID>",
  "templateRegion": {"x": 42, "y": 80, "width": 24, "height": 24},
  "region": {"x": 0, "y": 48, "width": 360, "height": 100}
}
```

`android_vision_act` 接受相同的定位条件，还需要 `tabId`、`generation` 并遵循设备控制权限制。多候选时须明确给出本次查询的 `candidateId`。点击点为候选质心向下取整，空心、非凸区域的质心可能落在图形外，操作前先核对。工具在派发前检查前台包名、Activity、方向、几何版本与整个 PNG 的 SHA-256。状态栏时钟或动画变化也会导致拒绝。成功派发后返回新截图，若 `dispatched` 为真且有 `captureError`，应重新观察，避免重复点击。派发成功无法证明业务已完成。

## 比较与回归

`android_vision_compare` 使用 `beforeFrameId`、`afterFrameId` 对比同一目标代次、相同方向、尺寸与几何版本的两帧。`threshold` 是单像素 YIQ 差异阈值，默认 0.1。`includeAA` 默认关闭。可用 `masks` 传入带唯一 `id` 与 `region` 的忽略区域，按未屏蔽像素计算 `diffRatio`。`warnRatio`、`failRatio` 默认分别为 0.001 和 0.01。`highlight: true` 附带差异图。检查 `regionsTruncated`，区域列表截断时仍以 `metrics` 为准。

`android_vision_baseline` 的 `save` 接受 `name` 并实拍当前画面，记录型号、Android 与应用版本、DPI、分辨率、方向、字体缩放、夜间模式设置及系统栏诊断字段。无法读取的字段为 `null`。`list` 返回当前 Agent、标签与连接代次可见的基线，`get` 和 `delete` 需要 `baselineId`。基线只在内存中保留，每个 Agent 在单一目标上最多 4 个，整个视觉实例最多 16 个。释放设备或重载插件会清空对应基线。

`android_vision_check` 选择 `action: regression`，传 `baselineId` 实拍比较。若目标或几何不兼容则拒绝作出回归判断。环境证据缺失或除应用版本外的环境字段变化时，保留可计算的 `pixelVerdict`，总体返回 `INCONCLUSIVE`。同一页面的不同应用版本可以比较。

## 缺陷检查

`android_vision_check` 的 `color` 对给定 `frameId`、`region` 计算匹配像素占比，达到 `minRatio` 即通过，默认要求全部匹配。其余控件检查会重新采集原生树及截图，按前台包和 `resourceId` 选取控件。树不完整、前台或几何不匹配时返回 `INCONCLUSIVE`。

- `missing` 判断控件是否出现在原生树，不能据此排除自绘内容。
- `layout` 将控件边界与 `expected` 比较，可设像素容差 `tolerance`。`overflow` 检查是否超出 `container`，默认使用整个屏幕。两项结论针对原生树公开的边界。
- `occlusion` 根据 `overlayId` 计算重叠面积，`truncation` 根据 `expectedText` 检查语义文本和省略线索。两项都需要结合截图及应用提供的布局属性复核。几何交叠无法证明绘制顺序和透明度，语义文本无法证明字形完整显示。这些检查不执行 OCR。

可用 `node --test --test-isolation=none tests/contracts/android-vision.test.mjs tests/contracts/android-visual.test.mjs` 验证合成帧匹配、基线隔离、点击拒绝和证据不足路径。真机验证应选择可安全点击的静止测试页面，并在点击后另读前台或控件状态。

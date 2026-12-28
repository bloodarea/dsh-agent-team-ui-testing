# Android 截图、证据与共享标注

在 Android 视图用 `android_tools` 激活 `p0`，选择已绑定的设备标签。建议携带 `tabId` 和 `generation`，避免切换目标后误取证据。

## 把面板截图放入聊天框

打开「标注」，点击「截图」，即可把当前 Android 画面和已完成的标注合成 PNG 加到当前会话的草稿中。截图按设备帧尺寸保存，包含面板显示的视频画面，不含工具栏、设备外框或未完成的笔迹。截图期间切换设备、重连或改变画面几何后，请等画面与标注就绪再截一次。面板截图无需启用 Web 环境。若要获取可供像素分析的原始帧，请使用下方的 `android_screenshot`。

## 从圈选区域取证

1. 调用 `android_screenshot {}` 建立画面几何信息。`frameId` 始终指向未叠加标注、未缩放的原始设备帧。检查 `package`、`activity`、`rotation` 和 `generation`，空值表示该项没有观测结果。
2. 调用 `android_annotation {"action":"read"}`，查看标注 ID 与设备像素坐标。若之前画面已旋转或尺寸有变化，重新确认标注。
3. 例如 `android_screenshot {"annotationId":"box","scale":2,"path":"detail.png"}` 取当前屏幕中标注外接矩形的内容。也可用 `region` 指定含整数 `x,y,width,height` 的屏幕内矩形，二者互斥。精确分析可直接将返回的 `region` 与原帧 `frameId` 传给 T3 工具。
4. 要同时展示人工标记，传入 `includeAnnotations:true`。形状先叠加，再裁剪缩放。文字用数字锚点展示，`annotationLegend` 保留全文与原始坐标。文字框范围按字符数估计，箭头、笔迹与面板的抗锯齿效果可能不同。裁剪时图例仍包含原图上的文字。

`scale` 支持 0.1 到 4 的最近邻位图重采样，输出上限为 4,194,304 像素和 8 MiB。默认输出 PNG，`format:"jpeg"` 可配合 `quality` 1 到 100，默认 90。派生图的 `width`、`height`、`bytes`、`sha256` 描述实际交付物，`original`、`encoded`、`rgba` 和 `mapping` 描述原帧。派生图点位映回原图时取 `region.x + x / scaleX`、`region.y + y / scaleY`。JPEG 有损压缩和标注都会改变像素，回归比较使用原帧。

在支持工具卡片的 DSH 中，`android_screenshot`、`android_vision_image`、`android_vision_compare`、`android_vision_act`、`android_vision_check` 和 `android_evidence` 返回 `image` 内容块时，会像 Web/Blender 出图工具一样显示可展开卡片：卡片首行给出截图/视觉类型与尺寸、字节摘要，展开后显示缩略图，点击缩略图可缩放查看，原始 JSON 收在同级「采集证据」折叠区。图片字节由 DSH 附件加载器读取，插件不自造图片地址；更新客户端构建包后刷新 DSH 页面即可使用新卡片。

## 持久化与回看

截图不传 `path` 不会在证据目录写入文件。传入 `path` 后，图片和同名 JSON 元数据保存到插件配置下 `android-captures` 中按工作区、会话和 Agent 分隔的专属目录，`savedPath` 返回图片实际位置。文件名主体限 1–90 个英文字母、数字、下划线或短横线，扩展名与格式一致，使用 `.png`、`.jpg` 或 `.jpeg`，拒绝目录、系统保留名和覆盖。每个目录最多存放 128 组，归档需同时移动图片和元数据。截图可能包含敏感信息，请按需裁剪并妥善保管。

- `android_evidence {"action":"list"}` 列举已保存名称。
- `android_evidence {"action":"read","path":"detail.png"}` 校验字节数和 SHA-256，返回历史截图及 `capture` 中的原始目标信息。历史截图不会刷新设备画面或恢复过期的原帧引用。
- `android_evidence {"action":"export","path":"detail.png","exportPath":"report.png"}` 校验后复制到同一专属目录中的新名称。

## 编辑标注

写操作均携带 `expectedRevision` 和 `geometryVersion`。每次根据最新读取结果编辑，发生冲突时重新读取确认。`draw` 追加非空 `shapes`，`write` 整体替换，`clear` 清空。`erase` 使用 `id` 精确删除，或以 `x` 和 `y` 删除最上层命中的标注。矩形与椭圆内部可命中，线段与笔迹按到线段的距离判断。多个标注重叠或需要精确删除文字时优先使用 ID。

Agent 通过 `android_annotation` 写入的形状约每秒同步到当前打开的 Android 调试视图，并在设备画面上直接绘制；形状 `id` 可为 1–96 个字母、数字、下划线或短横线（客户端不再只接受自动生成的 `aN` 编号）。标注读取以服务端文档的 `geometryVersion` 为准，面板帧头缺失或慢一帧不会隐藏整层标注。读写请求有超时（读 8 秒、写 10 秒），窗口重新聚焦或页面恢复可见时立即重同步；同步失败会在 Android 调试视图顶部显示原因并每秒自动重试，恢复成功后自动清除提示。`android_screenshot` 的 `includeAnnotations:true` 合成图仍将文字形状渲染为编号锚点，实际文字保留在返回的 `annotationLegend` 和实时调试视图中。

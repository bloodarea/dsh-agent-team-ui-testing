# T3 静态视觉

1. 先取原帧，`android_vision_image` 仅对副本裁剪、重采样或预处理。记录设备像素区域及缩放。裁剪原点为 `(x0,y0)`，倍率为 `(sx,sy)` 时，将局部像素 `(u,v)` 映回 `(x0+u/sx,y0+v/sy)`，复核取整、范围和目标中心。
2. `android_vision_find` 优先限定 `region`。查色可指定 `color` 的 RGB 三通道、`tolerance` 及 `minArea`。图标和自绘控件按能力选模板或区域特征。检查匹配数与次优候选，颜色相同不足以证明控件身份。
3. `android_vision_compare` 使用 `beforeFrameId`、`afterFrameId`。标明阈值、比较区域、有效像素和变化占比，拒绝把旧方向或受限帧当稳定基线。回归与缺陷检查按 [视觉回归](../scenarios/visual-regression.md) 交叉验证。
4. 只有缺少语义路径且动作已授权时才用 `android_vision_act`。先核对同代次、方向、画面、唯一候选及周围语义。派发前复验失败时重新取帧和定位。派发后看新截图与业务状态，避免按旧图盲点。

# 手势

- 从同一新帧核对 `frameWidth`、`frameHeight`、`geometryVersion` 与前台 `expectedPackage`。避开系统边缘、权限弹窗、键盘和未授权控件。先确认起点可交互、终点合法。
- 单击、简单滑动走 `android_input`。`android_gesture` 用 ADB 通道，按任务选择 `doubleTap`、`longPress`、`drag`、`path`、`sequence`、`multi`、`pinch` 或 `rotate`。复杂手势依赖可用的 scrcpy 控制路径。按已披露参数给出轨迹和时序，保持按下、移动、释放顺序完整。
- 手势后检查目标位置、选中状态、缩放比例或新页面。要判断跟手性，先启动 [动作采样](visual-motion.md)。若中途断连、旋转或失去焦点，先复查现场，不能从上次中点续发。多指不可用时，单指模拟结果不能验证多指识别。

# 平台与适配边界

`android-native` 通过 ADB 取得系统公开的原生层级和画面。框架名称不能证明内部树可用。自建前台调试包先用 `android_runtime_capabilities` 核对 `packageName`、适配器、字段及动作，再按声明用 `android_runtime_tree` 的 `tree` 或 `layout`。保存每个属性的数据来源。没有接入时按下表降级。

| 平台 | 可验证路径 | 边界 |
| --- | --- | --- |
| Android View / ART | `android_tree`、`android_layout`、窗口与像素 | padding、字号、截断策略等未返回时保持未知 |
| Compose | 公开语义、状态、实际可见边界 | 合并语义可能隐藏子节点，内部布局须应用主动提供 |
| WebView | 原生容器、暴露的无障碍节点、截图 | DOM、CSS 和页面请求须单独声明来源，不能跨视图借用 Web 标签 |
| Flutter | Semantics、像素或应用提供的组件树 | 缺少 Widget 内部属性时按可见行为判断 |
| React Native | 原生可访问性映射和应用测试字段 | 不能据此声称读到了 JS 状态或完整组件树 |
| Unity、Unreal、Godot、Cocos 等游戏引擎 | 自绘画面、[资源](../scenarios/resource-inspection.md) 及应用主动提供的场景对象 | 只有适配器声明且回读成功的字段可用，不从引擎类型推断资源、GPU 或时钟支持 |

系统保护窗口不能通过切换框架规避。缺少关键内部证据时分别记录可见结果和未验证部分。

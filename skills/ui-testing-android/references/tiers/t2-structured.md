# T2 现场重查

1. `android_tree` 读取当前树。保存 `snapshotId` 和节点 `ref` 配对，如 `selector` 使用 `{"ref":"a1","snapshotId":"本次返回值"}`。每页都是现场观测。滚动、窗口更替、列表重排后重查，引用失效时按稳定业务身份定位，不能照搬旧序号。
2. 优先 `package` 加 `resourceId`，缺少完整 ID 时考虑 `resourceIdSuffix`。`textContains`、`textPrefix`、`textRegex` 缩小范围，重名时用 `parent`、`ancestor`、`child`、`sibling`、`region` 或状态消歧。`index` 从 0 起，只在已验证候选顺序时使用。
3. `android_node_state` 复核唯一匹配、可见区域、启用状态和可操作性。`android_tap` 点按，`android_type` 操作已聚焦的非密码编辑框。复杂输入按 [表单](../scenarios/form-input.md) 验证。遇到遮挡或弹窗先查当前窗口。
4. `android_wait_for` 的 `state` 约束期望结果。例如提供实际 `selector` 和 `{"checked":true}`，等待消失单独用 `{"exists":false}`。按需要检查 `textEquals`、`textContains`、`textGone`、`value`、`selected`、`focused`、`clickable` 或 Activity、包、键盘和窗口。顶层 `stableMs` 要求连续满足。超时后取新树和画面，区分短暂满足、目标错误和实际失败。
5. `android_scroll` 的 `direction` 表示查看内容的方向。`android_scroll_until` 用 `selector` 限定容器、`until` 指定目标，限制次数与耗时。命中后再次核实目标身份。重复内容、边界和超时仅说明此次查找停止。

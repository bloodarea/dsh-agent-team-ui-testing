# 表单、中文与提交

1. 先核对 `android_node_state` 的控件类型、可编辑性、焦点、当前值和密码标记。输入只使用获准测试数据。敏感字段交由操作者处理。聚焦后重查软键盘是否遮挡后续控件。
2. `android_type` 的 `mode` 区分 `append` 和 `replace`。中文、替换或清空时先 `android_ime` 的 `list` 确认原输入法及手动启用的测试 IME `org.dsh.android.companion/.ExperimentIme`，授权后才 `select` 指定 `imeId`。`unicode`、`replace`、`clear` 核对 `expectedPackage` 和焦点。仅用户要求提交时用 `submit` 通过测试输入法执行 GO、SEARCH、SEND 或 DONE。普通回车用 `android_input` 的 `key` 动作发送 ENTER。完成后 `restore` 并复核。
3. `android_fill_form` 的 `fields` 按依赖顺序列出，每项给稳定 `selector` 和 `kind`。EditText 用 `replace` 或 `append` 加 `text`。CheckBox、RadioButton、Switch 用 `check` 加 `checked`。滑块 `seek` 给 `fraction`，下拉框 `select`、日期 `date`、时间 `time` 根据公开语义选择，后四类提供 `verify` 的选择器和预期状态。Compose 仅操作实际公开的语义。
4. 逐项核实回读，发生联动后重新定位。中途失败记录已完成项、失败位置及当前状态。只继续尚未完成且仍满足前提的项，避免重复追加。提交前复核整表，提交后核验独立结果。

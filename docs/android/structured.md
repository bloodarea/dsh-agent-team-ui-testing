# Android 原生结构交互与布局

激活 `t2` 后调用 `android_tree`，按 `offset`、`limit` 分页，每页重新采集。`availability=partial` 时只能查看，不能据此确认唯一性或断言缺失。安全窗口、自绘界面和不可访问的结构树不能用于节点操作。系统权限对话框交给人类处理。

## 引用与选择器

树返回 `snapshotId` 和节点 `ref`。把同一次读取的值配对传给选择器，例如 `{"selector":{"ref":"a2","snapshotId":"<读取结果中的 snapshotId>"}}`。引用按原始树顺序编号。快照摘要包含 Agent、标签、设备、连接代次、可观测的窗口与 Activity、方向、尺寸及节点内容。每次使用都会重读，摘要不一致返回 `ANDROID_STALE_REF`。界面变化后重新读取。缺少窗口 ID 时只校验可观测信息，无法识别内容和元数据完全相同的窗口替换。

也可以使用持久选择器，条件同时生效。

- `id`、`resourceId`、`text`、`type`、`package`、`contentDescription` 精确匹配。`id` 是当前树的序号，不能单独驱动输入。
- `textContains`、`textPrefix`、`resourceIdSuffix` 匹配子串、前缀和后缀。`textRegex` 支持锚点、字符类、点号和至多一个 `*`、`+` 或 `?`，不接受分组、分支、反向引用或花括号。模式最长 128 个字符，只检查不超过 1024 个字符的文本。
- `checked`、`focused`、`selected`、`enabled`、`clickable` 接受布尔值。未知属性不按 `false` 匹配。
- `parent`、`child`、`sibling`、`ancestor` 使用一层上述简单条件。`ancestor` 可限定某个容器下的整棵子树。
- `region` 的 `x/y/width/height` 使用设备像素，节点完整边界必须落在区域内。`index` 是全部条件过滤后的零基序号。

例如在列表内查找同排有指定名称的开关，使用 `android_node_state`。

```json
{"selector":{"ancestor":{"resourceIdSuffix":"/settings"},"sibling":{"text":"消息提醒"},"type":"android.widget.Switch","checked":false}}
```

`android_tap`、`android_type` 和 `android_scroll` 要求唯一、可见、启用且属于当前前台应用的目标。输入选择器至少指定引用、文本条件、资源标识或描述。`android_type` 要求已聚焦、明确非密码的可编辑控件。`mode` 默认 `append`，中文或 `replace` 需选用测试输入法。

## 等待与滚动

`android_wait_for` 默认等唯一节点可见。`state` 可组合 `exists`、`visible`、上述布尔状态、`textEquals`、`textContains`、`textGone`、`value`。`value` 读取公开文本。`exists:false` 单独使用。`textGone` 要求全部匹配节点都不含指定文本，节点消失也满足。`activity`、`package`、`keyboardVisible` 和 `windowChangedFrom` 可以省略选择器，分别检查前台 Activity 全名、包名、输入法 `mInputShown` 及窗口 ID 变化。未知值不能证明条件成立。`stableMs` 需要条件持续满足且采样到的树摘要不变，不能据此推断请求已结束。默认超时 5 秒，上限 10 秒，含采集时间。

`android_scroll_until` 的 `selector` 指定容器，`until` 指定后代。使用持久选择器，`direction` 为查看内容的方向。只在找到唯一可见且与容器可见区域相交的同包节点后返回成功。达到 `maxScrolls`、超过 `timeoutMs` 或出现重复内容时返回 `ok:false` 和 `reason`，不能推断目标不存在。窗口变化会中止。

```json
{"selector":{"resourceIdSuffix":"/items"},"direction":"down","until":{"text":"蓝色"},"maxScrolls":6,"timeoutMs":30000}
```

## 表单回读

`android_fill_form` 按顺序处理最多 20 项，每项派发后现场回读。使用稳定的资源 ID 或描述，避免沿用会因前一项更新而过期的引用。

```json
{"fields":[
  {"kind":"replace","selector":{"resourceId":"org.example:id/name"},"text":"测试"},
  {"kind":"check","selector":{"resourceId":"org.example:id/alerts"},"checked":true},
  {"kind":"select","selector":{"resourceId":"org.example:id/city"},"option":{"text":"北京"},"verify":{"selector":{"resourceId":"org.example:id/current_city"},"state":{"textEquals":"北京"}}}
]}
```

- `replace` 和 `append` 支持点击聚焦后输入并核对文本。`check` 按公开 `checkable/checked` 控制 CheckBox、RadioButton、Switch 或提供相同语义的 Compose 控件。不能切换时以回读为准。
- `seek` 点击完整可见的水平 SeekBar，`fraction` 从左到右取 0～1。轨道内边距、步长及方向可能影响结果，需指定 `verify.selector` 和 `verify.state`。
- `select`、`date`、`time` 先点开控件，再点击同包内唯一可点击的 `option` 并按 `verify` 回读。适用于公开语义的单步选择器。需要翻页、确认或多轮操作的控件拆成多次点击和等待。
- 回读失败返回 `completed`、从零开始的 `failedIndex`、该项已派发次数 `dispatched` 和 `code`。已派发操作不会自动回滚。异步更新时先重读再决定是否重试。

## 布局来源

激活 `t1` 后调用 `android_layout` 并传入 `selector`。每一项包含 `value` 和 `source`。几何可见仅证明与视口相交，不能证明无遮挡。普通 UIAutomator 树无法给出 padding、margin、字号、颜色、背景、透明度、绘制层级、截断、测量尺寸及窗口 Insets 时，返回 `unavailable`。对接自建应用调试协议后按实际声明使用 `android_runtime_tree` 的树或布局数据，WebView DOM、Flutter 内部组件、游戏对象及未公开语义的 Compose 节点都需要对应适配器。

可在仓库根目录运行 `node --test --test-isolation=none tests/contracts/android-structured.test.mjs` 验证选择器、引用失效、等待、表单回读和滚动边界。真实设备需另行验证前台窗口、输入法和应用公开语义。

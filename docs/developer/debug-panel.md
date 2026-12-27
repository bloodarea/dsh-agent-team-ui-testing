# 调试面板公共视图接口

调试视图由公共外壳、可复用组件和环境正文组成。公共外壳处理环境选择、多目标标签栏、尺寸、标注与状态。前端接点由[面板状态](../../client/panel/state.jsfrag)和[布局](../../client/panel/layout.jsfrag)组合。源码目录和构建命令见[客户端开发](verification.md#客户端开发)。

## 1. 视图层的职责与边界

面板负责展示与收集操作意图，Host 负责目标状态、配置、权限与实际执行。前端选择了某个视图、存在一个渲染函数、Host 支持该目标，以及目标现场可用，需要分别判断。

| 部分 | 负责什么 | 当前边界 |
| --- | --- | --- |
| 公共外壳 | 会话入口、视图标题、环境选择、共享状态、公共组件组合 | `DebugViewBody` 仍集中持有状态、事件处理器与副作用 |
| 公共视图组件 | 标注栏、尺寸栏、标注图层、状态栏和无视图回退 | 渲染已复用；部分处理器仍依赖现有 Web Host 状态与路由 |
| 环境视图 | 环境自己的正文、目标画面与输入方式 | Web 调试正文、Blender 视口和 Android 原生应用视图 |
| 环境坐标映射 | 将共享标注画布映射到该环境的显示区域 | Web、Blender 与 Android 登记专用映射，默认视图等未登记环境回退到空白画布映射 |
| Host 适配器 | 目标生命周期、能力准入、采集与实际操作 | 使用 `TargetAdapter`、`CapabilityAdapter`、`P0Provider`；与前端视图注册表是不同接口 |

后端三类适配器见[适配器接口与接入指南](adapters.md)。不能仅通过增加一个前端视图函数，就认为新的真实目标环境已经接入。

## 2. 公共视图接口

### 2.1 面板入口与组合

DSH 装载出口注册的是面板：`apply(ctx)` 注册主区、右侧面板等入口，并通过 `sidebarRightTabs.register` 注册 `kind: 'debug-view'` 的页签类型。

`DebugView(props)` 按会话和入口选择 `SidebarDebugView`、`SessionDebugViewStatic` 或 `MainDebugView`，最终渲染同一个 `DebugViewBody`：

```text
DebugView(props)
  → 对应入口包装
    → DebugViewBody
      ├─ 公共顶栏与环境选择
      ├─ 环境工具栏（环境行集合的首行）
      ├─ shellTabsBar(envTabs, tabsVisible)
      ├─ 环境行集合的后续正文（ENV_VIEWS[env]() 或 shellNoViewRows()）
      └─ shellStatusBar()
```

主面板的身份可能解析为 `recent`，没有可写入的聊天会话。右侧入口可绑定当前会话；选元素或加入截图前仍要检查聊天框服务是否可用，见[选元素前置条件](../web/element-picker.md#前置)。

### 2.2 公共渲染接点

以下接点返回 React 节点、节点数组或条件空值，是渲染辅助函数，不是拥有独立 props 与生命周期的 React 组件。`shellTabsBar(model, visible)` 显式接收展示模型与显隐状态；其余函数直接读取 `DebugViewBody` 的闭包状态。

| 接点 | 返回与职责 | 当前调用方 |
| --- | --- | --- |
| `shellTabsBar(model, visible)` | 根据中立展示模型渲染标签、选中项、创建与关闭操作；不解析 URL 或调用 Web 路由 | 根外壳统一调用，模型来自当前环境的 `ENV_TABS` provider |
| `shellAnnotBar()` | 标注模式下返回绘制、选择／框选、样式、删除与清除控件，按环境显示截图入口 | Web、Blender、Android 与无视图分支 |
| `shellSizeBar()` | 按当前环境显示分辨率、显示缩放及可用的坐标和适应选项 | Web、Blender、Android 与无视图分支 |
| `shellAnnotLayer()` | 返回共享 SVG 标注图层，绘制图形、选择状态与手势草稿 | Web、Blender、Android 与公共空白画布 |
| `shellStatusBar()` | 显示当前环境的视图状态和测得的数据，以及标注相关状态 | 外壳根部统一调用 |
| `shellBarPublic(hint)` | 返回公共提示、标注和尺寸入口。Blender 提供原生大纲与属性浮窗、工作区切换和视口着色，空白视图显示禁用的标签按钮 | Blender 与 `shellNoViewRows()` |
| `shellBlankStage()` | 返回按当前尺寸与显示比例铺设的点状空白画布 | `shellNoViewRows()` |
| `shellNoViewRows()` | 返回公共工具栏、标注栏、尺寸栏与空白画布的行集合 | 环境无视图实现时的根分支 |

公共舞台使用点状工作台背景，不在画布左上角显示标签。工具栏按功能分组，组间使用 `.utb-sep` 分隔线；`shellBarPublic` 与 Web 工具栏都遵循这一约定。

公共尺寸栏的预置按环境选择：`envPresets(env)` 对 Android 返回 `ANDROID_PRESETS`（手机 / 平板 / 手表），对 Web 与默认视图返回 `PRESETS`；Blender 分支单独使用 `BLENDER_PRESETS`。`envDefaultSize()` 也通过同一预置表解析默认宽高。Android 手机和平板在尺寸栏显示旋转按钮，点击后交换当前宽高；手表不显示旋转按钮。

### 2.3 环境正文注册接口

`ENV_VIEWS` 以环境 id 为键，值为零参数渲染函数，返回该环境的 React 行节点数组。当前登记 Web、3D 与 Android；没有对应函数时调用 `shellNoViewRows()`。`ENV_VIEWS` 是组件执行时创建的局部对象，不是 Host 的适配器注册表，也没有对外导出的 `registerView()` 方法。

标签栏单独通过 `ENV_TABS` 获取展示模型。无 provider 或能力不可用时返回 `null`。字段与 Host 管理接口见[多目标管理（P0-E）公共接口](multi-tab.md#1-公共抽象)。

### 2.4 标注坐标映射接口

共享标注图层通过 `ENV_ANNOT_MAP` 取得当前环境的坐标转换。`resolveAnnotMap()` 调用当前环境的 provider；环境没有注册 provider 时，回退到 `annotBlankMap()`。已有 provider 返回 `null` 时直接保留不可映射状态，不继续套用其他环境的几何信息。Web 映射到页面画框，Blender 映射到视口框，Android 映射到当前设备画面（`utb-android-screen`）。Android 共享标注按所绑定的设备目标与代次取读。

| 字段 | 含义 |
| --- | --- |
| `painted` | 实际可绘制区域，使用浏览器视口中的 CSS 坐标 |
| `boxRect` | 视图容器的边界矩形 |
| `cx`、`cy` | 当前逻辑画布窗口的原点 |
| `w`、`h` | 逻辑画布窗口的宽高 |
| `sx`、`sy` | 逻辑画布单位到屏幕 CSS 像素的比例 |

指针位置按 `cx + (clientX - painted.left) / sx`、`cy + (clientY - painted.top) / sy` 转回画布坐标，并限制在当前窗口内。映射在手势开始时冻结。

### 2.5 配置、状态与操作接线

环境下拉框只列出已启用的环境。现有传输与路由接线见 [Web 调试面板](../web/debug-panel.md#面板状态与操作接线)。共享标注文档仍依据 Host 返回的作用域、运行时和页面身份管理。

## 3. 视图选择与默认视图

侧边栏右上角的组合框选择的是**本会话的视图**，由 Host 持久化。执行环境跟着它走，所以选 3D 的会话里 Web 工具面为空、Blender 工具面生效；选默认视图的会话没有任何目标环境。

### 3.1 解析顺序（Host `resolveSnapshot`）

| 顺序 | 来源 | 说明 |
| --- | --- | --- |
| 1 | `sessions.<id>.view` | 本会话的选择 |
| 2 | `sessions.<id>.environment` | 旧字段，读兼容 |
| 3 | 父会话的有效选择 | 跟随 `parentSession`，深度 ≤ 8，防环 |
| 4 | `workspaces.<key>.view` | 所属工作区最后一次选择 |
| 5 | `workspaces.<key>.environment` | 旧字段，读兼容 |
| 6 | `global.view` | 宿主默认视图（可选，缺省即空态；旧配置的 `global.environment` 在读取时迁移成它） |
| 7 | 默认视图 | 空态 |

- 会话没有显式选择或继承来源时显示空态。仅启用 Web 不会改变当前视图。
- 选择不可用（环境在设置页被关掉，或该环境仍是 `planned`）时同样落到默认视图，并把用户选过的值保留在 `snapshot.view` 与 `source.rejectedEnvironment` 里；重新打开开关后选择自动恢复。
- **老配置迁移**：读取只有 `global.environment` 而无 `global.view` 的旧配置时，在 `ConfigStore` 读盘处幂等迁移成 `global.view`（不落盘、不推进 revision）。全新安装无配置文件时从默认配置出发，落在空态。

### 3.2 按会话持久化、按工作区隔离

- 面板用 `POST /plugins/ui-testing/config/select` 提交 `{scope:"session", view:"<环境 id 或 default>"}`。Agent 的 `environment_switch` 调用同一 Host 逻辑。校验通过后，Host 在同一 revision 内写入会话选择与已识别的工作区默认选择。
- 同工作区无显式选择的会话可以继承工作区的最后一次选择。已有显式选择的会话仍按自己的选择解析。
- 打开的面板轮询 `GET /plugins/ui-testing/config?view=panel`，按同一会话的有效环境渲染。Web 弹出标签只影响页面操作的绑定。

### 3.3 默认视图

默认视图是空态视图（在 Host catalog 中为 `kind: "view"`、`status: "empty"`），不可启用、没有适配器、不出现在设置页分组，也不进 `enabledEnvironments`。

## 4. 具体目标环境与空白画布实现

- [Web 调试面板](../web/debug-panel.md)
- [Blender 纯视口](../three-d/debug-panel.md)
- [Android 原生应用调试视图](../android/debug-panel.md)

Host `GET /config` 的 `catalog` 字段（`core/config.js` 的 `environmentCatalog()`）统一提供环境 id 与状态。`supported` 表示有执行适配器，包括 Web、Blender 和 Android 原生应用。`view` 为纯视图状态，`planned` 为规划中，`empty` 为默认视图。

运行环境支持度由 `ENVIRONMENT_PROVIDER_SUPPORT` 提供。Android 原生执行使用 `android-native`，Android 总开关默认关闭。WebView、Flutter、React Native 的独立适配器尚未接入。实际能力取决于当前配置、Host 与设备状态。

`planned` 环境启用后，若进入 `shellNoViewRows()` 空白画布回退分支，由 `envDefaultSize()` 提供默认尺寸（移动端/小程序 393×852、游戏 1920×1080、Web/桌面/TUI 1024×768），但切入空白画布会关闭旧帧流、停掉状态轮询、撤销在途请求并丢弃过期响应，不发布视口也无独立导出实现。

## 5. 接入与验证

接入环境视图时需分别核对：`ENV_VIEWS` 正文、`ENV_ANNOT_MAP` 坐标映射、Host 真实接线、生命周期清理与真实目标反馈。测试入口与报告要求见[验证、客户端构建与贡献规范](verification.md)。

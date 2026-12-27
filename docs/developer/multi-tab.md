# 多目标管理（P0-E）公共接口

P0-E 是跨目标环境的多目标管理基础设施。标签页用来组织多个独立目标，例如 Web 的浏览器页面或 Android 设备。具体操作由各环境定义。

## 1. 公共抽象

### 目标与标签的映射

| 目标环境 | 标签对应的目标 | 当前实现 |
| --- | --- | --- |
| Web | 浏览器标签页及其独立页面 Runtime | [已接入](../web/multi-tab.md#2-具体实现web) |
| Android | 设备会话和对应的设备绑定代次 | [已接入](../android/debug-panel.md#工作区布局) |
| 3D / Blender | 可映射为多个 Blender 实例，每个实例加载一个 3D 资产 | 未实现，接口留空；此处仅说明映射方式 |
| 桌面、TUI、游戏等 | 由适配器定义应用实例、窗口、设备会话或其他目标的边界 | 未实现，接口留空 |

### 管理接口与职责

[公共接口模块](../../core/target-tabs.js)提供 `createTargetTabs({ environment, handlers })`：

```text
TargetAdapter {
  ...
  tabs?: TargetTabs
}

TargetTabs {
  contractVersion: 1
  environment: string
  actions: string[]                  // 实际接线的动作
  invoke(request, context) -> Promise<平台结果>
}

request = { action, ...该动作的参数 }
```

`tabs` 是 TargetAdapter 可选的多目标管理服务。它使用目标实现已有的生命周期资源，不另建目标注册表；`TargetSession` 仍负责一次调用的发现、绑定与释放。P0Provider 的 `targets` 家族负责 `TargetIdentity` 投影和 `Lease` 原语，不能在 provider 内重复创建或关闭实际目标。三者的完整关系见[适配器接口](adapters.md#23-p0provider五个可选的数据家族)。

| 动作 | 公共职责 | 参数 |
| --- | --- | --- |
| `list` | 列出当前作用域可见的目标 | 无附加字段 |
| `current` | 查询调用者当前选择及失效确认状态 | 无附加字段 |
| `select` | 更新调用者的工作或观察目标 | `tabId`、可选 `mode: work / observe` |
| `open` | 按目标环境语义创建并选择目标 | 当前基础请求不带附加字段；资源内容由实现决定 |
| `close` | 关闭指定目标或当前目标 | 可选 `tabId` |
| `wait` | 有界等待目标出现 | 可选 `tabId / kind / source / timeoutMs / pollMs` |
| `acquire` | 等待安全边界后接管控制权 | `tabId / expectedControlRevision`，可选 `timeoutMs` |
| `release` | 将控制权归还所有者 | `tabId / expectedControlRevision` |
| `transfer` | 转交所有权与控制权 | `tabId / toSessionId / expectedControlRevision / expectedOwnershipRevision` |

公共层验证请求形状、动作所属字段与通用参数类型；未知或非所属字段报 `INVALID_ARGUMENT`，合法但未提供 handler 的动作报 `CAPABILITY_UNSUPPORTED`。目标身份与租约的公共模型分别由 [P0 模型](../../core/p0.js)的 `createTargetIdentity()`、`createLease()` 定义。

### 公共标签栏

[面板工具栏](../../client/panel/toolbar-and-status.js)的 `shellTabsBar(model, visible)` 消费中立展示模型和回调：

```text
model = {
  label, items: [{ id, label, title, closeLabel, closeTitle, closeKind }],
  activeId, canCreate, creating, createLabel, createTitle,
  onSelect(id), onClose(id), onCreate()
}
```

公共壳的 `ENV_TABS` 按当前环境解析 provider，Web 注册 `webTabsProvider`。Android 设备标签显示在 Android 正文中，由 Android 目标与设备状态驱动。完整视图接点见 [调试面板公共视图接口](debug-panel.md) 和 [Android 视图布局](../android/debug-panel.md#工作区布局)。

## 2. 目标环境实现

- [Web 多标签页](../web/multi-tab.md#2-具体实现web)
- [Android 设备标签与工具](../android/tools.md)

## 3. 其他目标环境的扩展位置

新增目标环境时，先在目标环境目录提供自己的 TargetAdapter 和标签处理器，再在组合根接入该服务与环境工具。前端提供该环境的标签展示和目标绑定回调。

## 4. 验证接口与实现

| 检查 | 命令 | 能证明的范围 |
| --- | --- | --- |
| 公共多目标接口 | `node --test tests/contracts/target-tabs.test.mjs` | 请求校验、可选动作、缺失动作拒绝及非 Web 的 `kind/source`，不证明真实 Blender 可用 |
| 公共标签栏 | `node --test tests/contracts/panel-tabs.test.mjs` | 展示模型、环境 provider 分派及未实现环境不借用 Web 操作 |
| 跨环境契约 | `node --test tests/contracts/*.test.mjs` | 现有配置、P0、适配器、权限与面板回归 |

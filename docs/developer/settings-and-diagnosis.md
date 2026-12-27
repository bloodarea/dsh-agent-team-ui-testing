# 配置存储与诊断接口

本页说明设置页与诊断面板背后的 Host HTTP 接口、持久化文件格式、环境变量覆盖与底层状态判读方法。日常界面操作请见[环境设置](../settings.md)。

## 配置存储与 HTTP 接口

配置真值由 Host 保存，设置页打开时读取、开关改变时提交：

| 接口 | 用途 |
| --- | --- |
| `GET /plugins/ui-testing/config?view=global` | 读取全局配置、catalog 与 revision |
| `GET /plugins/ui-testing/config?view=panel` | 读取会话的有效环境、可选环境、catalog 与 revision。适合面板轮询，省略就绪探测 |
| `PUT /plugins/ui-testing/config` | 携带 `expectedRevision` 做 CAS 更新配置 |
| `POST /plugins/ui-testing/config/select` | 写入当前作用域的视图选择（`scope: "session"`，`view` 字段） |

提交成功后采用返回的 revision。遇到 `CONFIG_CONFLICT` 时显示冲突、采用最新 revision 并回滚本次改动，不显示保存成功。

### 持久化字段与目录

- 目标环境总开关写入 `environments.<env>.enabled`。
- 运行环境卡片开关写入 `environments.<env>.providers.<id>.enabled`（仅对在 `core/contracts.js` 的 `ENVIRONMENT_PROVIDER_IDS` 中声明了 provider 轴的环境有效；无该轴的环境写入 `providers` 报 `CONFIG_INVALID`）。
- 运行环境之间在同环境内互斥，打开一个会自动关闭同环境其它运行环境；关闭总开关不会改写各运行环境已保存的值。
- 默认配置文件路径：`${DSH_HOME}/ui-testing/config.json`，可通过 `DSH_UI_TESTING_CONFIG_DIR` 覆盖目录（原子写、跨进程锁与损坏回退；POSIX 下文件 0600、目录 0700，Windows 由用户目录 ACL 保护）。

配置快照解析链与适配器准入见[适配器接口与接入指南](adapters.md#12-三者使用统一的配置快照结构)与[系统架构](architecture.md#配置驱动执行与上下文)。

## 诊断流与证据判读

- 诊断请求通过 `POST /plugins/ui-testing/diagnose` 发起，返回 **NDJSON** 事件流（逐阶段推送 `run-start`、`stage-start`、`stage-end`、`run-end`）。
- 设置页请求携带 `environment`（设置分组 ID）。Host 从该分组的配置解析 provider，并在 `run-start` 事件中返回 `environment` 和 `provider`。界面用该事件更新第五个节点。旧调用方仍可传入 `provider`。
- 诊断有 `observe`（打开弹层自动执行，不启动目标）和 `start`（「开始诊断」触发，按环境适配器要求启动/连接）两种模式。Blender 的设置页诊断以 `unassigned` 作用域执行，`start` 使用独立测试场景和临时实例。会话作用域的诊断可读取该工作区已存在实例的视口状态。
- 六轴就绪取自 `run-end.axes`，带 `source=run`、`runId`、`checkedAt` 与 `checks` 明细；无本轮结论时回退到注明来源的 readiness 快照。
- 诊断期间暂停页面 readiness 轮询；结束后轮询只更新快照时间，不覆盖本轮结果。
- 机器码与界面中文的完整映射见[诊断状态码](../diagnose-reason-codes.md)（受 `tests/contracts/diagnose-status-text.test.mjs` 约束）。

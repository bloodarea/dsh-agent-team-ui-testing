# 测试夹具（`fake`）工具与 Skill

`fake`（`testOnly: true`）是用于验证跨环境公共契约的确定性测试夹具，**不是真实平台实现**。跨环境组织方式见 [Tools 与 Skills 组织架构与目标环境索引](../tools.md)。

## 启用条件

默认生产配置不注册 `fake` 工具，也不暴露 `fake` Skill。只有同时满足以下条件时才可见与可执行：

1. 启动环境设置了 `DSH_UI_TESTING_TEST_HOOKS=1` 或 `DSH_UI_TESTING_ALLOW_TEST_ENV=1`。
2. 配置允许并选中了 `fake` 环境。

## 工具清单

| 工具 | 所属分类 / 能力 ID | 功能说明 |
| --- | --- | --- |
| `browser_fake_probe` | `fake.t1`（注册声明在 [`integration/cross-environment.js`](../../integration/cross-environment.js) 与 [`targets/fake/environment.js`](../../targets/fake/environment.js)） | 在隔离测试夹具中回显请求配置、目标绑定与 `configRevision`，用于验证注册隔离、会话快照与 `CONFIG_STALE` |
| `browser_tools`、`browser_state`、`browser_capabilities` | 环境中立入口 | 在仅启用 `fake` 时共同构成 4 个可见工具，用于查看 `declaration.registeredTools` 与六轴就绪状态 |

> `browser_fake_probe` 不使用按任务分组激活，启用 `fake` 并允许测试钩子后即随 `when(agent)` 进入该环境会话。

## 内置 Skill（`ui-testing-fake`）

| 项目 | 位置 | 功能与约束 |
| --- | --- | --- |
| **测试夹具 Skill** | [`skills/ui-testing-fake/SKILL.md`](../../skills/ui-testing-fake/SKILL.md) | 说明假环境只提供目标列表、帧/图像、网络事件、显示空间、标注与租约的确定性夹具，并给出配置 revision、目标 generation、证据 envelope、可选能力、取消清理与跨环境隔离 6 项断言口径 |

## 验证入口

- `node --test tests/contracts/fake-adapter.test.mjs`
- `node --test tests/contracts/isolation.test.mjs`
- `node tests/acceptance/foundation-isolation.mjs`

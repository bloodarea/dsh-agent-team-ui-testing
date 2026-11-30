# 开发者与技术文档

本目录面向插件开发者、适配器贡献者以及需要查阅底层机制、Schema、测试和构建流程的读者。日常使用与入门指南请返回[公开文档首页](../index.md)。

| 文档 | 内容 |
| --- | --- |
| [系统架构与执行链路](architecture.md) | 跨环境五层职责、源码模块划分、`ConfigSnapshot` 与环境隔离机制 |
| [适配器接口与接入指南](adapters.md) | `TargetAdapter`、`CapabilityAdapter`、`P0Provider` 接口契约、接入步骤与假环境夹具 |
| [Tools 与 Skills 实现机制](tools-and-skills.md) | 注册面计算、逐步准入 `when(agent)`、`SkillProvider` 隔离与扩展方式 |
| [按任务披露工具机制](tool-disclosure.md) | `browser_tools` 与 `blender_tools` 分步激活、`WeakMap` 生命周期与复现测试 |
| [工具参数 Schema 与网关兼容性](tool-parameter-schemas.md) | 对象根节点投影、Ajv 校验与 OpenAI 兼容网关回归方法 |
| [能力分层接口与 P0 映射](capability-tiers.md) | T1–T4 抽象接口职责、状态/证据约束与 P0-A～E 支持关系 |
| [调试面板公共视图接口](debug-panel.md) | `DebugViewBody`、公共渲染接点、`ENV_VIEWS`/`ENV_TABS`/`ENV_ANNOT_MAP` 与 `resolveSnapshot` 解析链 |
| [多目标管理（P0-E）公共接口](multi-tab.md) | `createTargetTabs`、`TargetTabs` 请求模型、`shellTabsBar` 与契约测试 |
| [配置存储与诊断接口](settings-and-diagnosis.md) | `/config`、`/config/select`、`/diagnose` 接口、配置文件路径与 NDJSON 判读 |
| [验证、客户端构建与贡献规范](verification.md) | 契约测试、验收报告判读、`client/` 源码构建、LF 换行规范与 PR 检查 |

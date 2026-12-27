# 验证、客户端构建与贡献规范

本页定义公共契约验证、验收报告判读、`client/` 构建发布、换行符规范与提交前检查。具体环境的实机依赖与验收脚本见各环境验证指南。

## 公共契约验证

从仓库根目录运行 `node --test tests/contracts/*.test.mjs`。公共契约测试覆盖配置、适配器、P0 数据模型、面板接点和作用域隔离。真实目标操作需使用对应环境的验收套件。

### 发布包内容

`tests/contracts/web-package-content.test.mjs` 对真实 `npm pack` 产物做校验，而不是只看源码树：`targets/web/host.js` 惰性加载的每个 Web 模块都必须在包内，各模块自身的相对 import 也必须在包内；把包解压到临时目录后 `ensureWebHostModules()` 必须成功；删掉其中一个文件后必须报 `DEPENDENCY_MISSING` 并指明该模块，而不是报「Web 未启用」。

源码齐全不代表发布包齐全：`package.json` 的 `files` 白名单漏项只有打包后才暴露，因此改动白名单或新增 Web 运行时模块时，这个测试是必跑项（`npm pack` 会触发 `prepack` 的客户端构建校验，需要完整仓库而非子集检出）。

## 判读结果

每个套件把报告写到 `tests/acceptance/runs/<时间>-<pid>/`，文件名按套件是 `run-report.json` 或 `report.json`，并附日志。判读规则：

| 字段 | 含义 |
| --- | --- |
| `criteria` | 验收条目通过数 / 总数 |
| `requiredChecks` | 必需检查通过数 / 总数 |
| `failedChecks` | 必须为 0；非 0 即失败 |
| `notRunChecks` | 未运行项，**不算通过** |
| `exit 0` | 通过 |
| `exit 2` | 有必需项未运行（不是失败） |
| `exit 1` | 存在失败项 |

注意事项：

- `notRun` 必须原样报告，不能写成「已验证」。
- 工具执行、断言结论与证据完整性的判读，按[能力分层的共同约束](capability-tiers.md#21-支持可用执行和通过分别判断)与对应工具契约执行。
- 报告中的 `observed` 只代表那一次运行，不是长期保证。

## 跨环境基础与环境开关验收

- [Web 验证环境、主机侧套件与真实 GUI 验收](../web/verification.md)
- [Android 冻结面板检查与真实设备验证](../android/verification.md)
- 设置页配置接口缺失：运行 `node tests/acceptance/settings-config-gui.mjs`。套件在隔离浏览器里为全局配置读取注入 HTTP 404，检查错误提示和两级配置开关禁用。撤销注入后重新打开设置页，检查宿主返回 HTTP 200，原配置版本与开关值恢复。报告保留两阶段响应状态、请求 ID 和界面读数。
- 运行环境互斥：`tests/acceptance/provider-exclusive-gui.mjs` 在真实设置页里点 Web 的 Edge / Chrome 开关，断言另一个自动关闭、一次点击只涨一个 revision；契约层 `tests/contracts/provider-exclusivity.test.mjs` 覆盖补丁、加载收敛与 3D 单 provider。
- 视图选择：`tests/acceptance/view-selection.mjs` 在隔离实例上走已认证的同源 HTTP，断言默认视图、`POST /config/select` 持久化、按会话隔离以及显式选回默认视图（注：该脚本 V6 仍沿用早期 `three-d` 为纯视口 `status: view` 时的无能力断言；当前 `three-d` 已升级为 `status: supported`）。契约层另有 `tests/contracts/view-selection.test.mjs` 覆盖工作区继承与 A/B 工作区隔离。
- 3D：`tests/acceptance/three-d-provider-switch.mjs` 在本机起私有隔离 DSH 实例，用独立 headless Chromium 操作设置页，断言 Blender 卡片开关的可点性、`PUT /config` 的写入字段、revision 递增，以及 `/blender/frame` 在 provider 关闭时 409、开启时返回 PNG；报告写在 `tests/acceptance/runs/three-d-provider-switch-*`。

## 改动如何生效

| 改动 | 生效方式 |
| --- | --- |
| 面板 UI（[`client/`](../../client/)） | 构建客户端后刷新 DSH GUI。首次迁移产物入口时先重挂插件 |
| Host 实现、工具 schema、Skill provider 或配置存储 | 重启 DSH 或重挂插件；旧会话中已经注入的 Skill 正文不会自动移除 |
| 仅文档 | 重新打开或刷新文档预览，无需重启 DSH |
| 设置页的环境启用配置 | 保存后生效，无需重启；会话准入与后续 Skill 发现按新配置执行 |

## 客户端开发

| 要改的部分 | 源码位置 |
| --- | --- |
| 插件注册和调试面板外壳 | [`client/factory/`](../../client/factory/)、[`client/panel/`](../../client/panel/) |
| Web 画面、输入和元素拾取 | [`client/web/`](../../client/web/) |
| Blender 视口、工作区和原生浮窗 | [`client/blender/`](../../client/blender/) |
| Android 原生应用调试视图 | [`client/android/`](../../client/android/) |
| 标注同步、选择和手势 | [`client/annotations/`](../../client/annotations/) |
| 环境设置和诊断 | [`client/settings/`](../../client/settings/) |
| Host 请求、图标、样式和公共辅助函数 | [`client/shared/`](../../client/shared/) |

编辑源码后，运行 `npm run build:client` 更新[发布文件](../../dist/client.js)，并将它与源码一起提交。`npm run check:client` 校验发布文件与源码一致，`npm pack` 也会做这项检查。仓库保留构建后的文件，以支持直接从 GitHub 安装。

[构建脚本](../../scripts/build-client.mjs)按显式清单拼装 DSH 加载的单文件。清单同时定义插件工厂和 `DebugViewBody` 的拼装顺序。组件仍通过同一个闭包共享状态，新建源码文件时需要登记到清单，涉及 React Hook 的代码应保持现有调用顺序。

## 本地生成物

以下内容由运行/验收产生或属于本机资料，不纳入版本控制：

```text
tests/acceptance/runs/       验收报告与日志（运行时生成）
tests/acceptance/evidence/   人工留存的证据与截图（运行时生成）
output/                      插件运行输出（运行时生成）
```

## 换行符与文本编码

仓库以 LF 作为唯一的文本换行符，以 UTF-8 无 BOM 作为唯一的文本编码。规则写在 `.gitattributes` 与 `.editorconfig`，两端（Windows 与 Linux）检出后都应得到 LF。

| 约定 | 落地方式 |
| --- | --- |
| 文本一律 LF | `.gitattributes` 的 `* text=auto eol=lf` 与逐扩展名声明 |
| 二进制不做转换 | `.gitattributes` 中的 `binary` 清单 |
| 编辑器保存行为 | `.editorconfig`：`charset=utf-8`、`end_of_line=lf`、2 空格 |
| 本机不二次转换 | 仓库级 `core.autocrlf=false` |

新克隆或换机器后执行一次：

```bash
git config core.autocrlf false
git add --renormalize .
```

第二条只在提示有换行符差异时运行；确认 `git diff --cached` 里没有语义改动后再提交。仅换行符不同的大面积 `modified` 属于工作区状态问题，按 `.gitattributes` 规范化即可，不要当作真实改动提交。

## 提交前检查

1. 改动范围与需求一致，不做顺手重构。
2. 工具名、schema、能力报告、内置 Skill 与文档同步更新（同一事实多处出现时必须一起改）。修改工具参数时，按[工具参数 Schema 与网关兼容性](tool-parameter-schemas.md#验证方法)检查对象根节点、执行校验和受影响的模型路由。
3. 至少跑通受影响的套件；行为变化要在 PR 描述里给出命令与结果。
4. 未验证的部分明确写「未验证」，不得用推断代替结论。
5. 不提交凭据、个人设备数据、未脱敏的认证流量或本机绝对路径。

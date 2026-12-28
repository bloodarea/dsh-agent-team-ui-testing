# Android 进程级能力（Frida）

`native` 组为已授权、可调试的目标进程提供七项进程级能力：数值搜索、地址读写、指针链、数值冻结、Hook 调用拦截、代码注入与代码补丁。它与其他 Android 组一样先按 `android_tools` 激活，再使用工具；所有操作绑定当前标签、设备代次与前台 PID。

## 依赖范围（先分清两类能力）

- **不需要 Frida**：Android 的其他工具组，尤其 `network` 组（`android_network_session/events/detail/trace/control/evidence/subscribe`，通过应用内 Android Debug Provider 报告请求）和 `memory` 组的 `android_memory_session`、`android_memory_snapshot`、`android_memory_compare`、`android_memory_analyze`、`android_heap_analyze`（`dumpsys meminfo`、日志回看和用户提供的强引用图）。`sessionId` 保留修复属于 Host 层，与 Frida 无关。
- **需要 Frida**：只有 `native` 组的 7 项：`android_memory_search`、`android_memory_rw`、`android_pointer_chain`、`android_memory_freeze`、`android_hook_intercept`、`android_code_inject`、`android_code_patch`。

因此，`native` 是**可选依赖扩展**，不是整个 Android 环境的前置。不安装 Frida 的用户仍可使用 Android 的其他能力与两个靶机的本机/完整性测试；使用 `native` 组前按下文准备 Frida。

`android_tools status` 和 `android_capabilities` 的 disclosure 会先做只读依赖探测并缓存约 2 秒：当 Host Python `frida`、`frida-server` 或设备端 agent bundle 缺失时，catalog 中 `native` 显示 `available:false`、`reason`、`missing`、`next`，7 个 native 工具不会进入 `nextRequestTools`；`activate` 包含 `native` 会返回 `TOOL_DISCLOSURE_UNAVAILABLE` 并说明缺失项。用户安装/提供依赖后，再调用 `android_tools status` 或 `android_capabilities` 即可刷新状态；就绪后自动恢复 `available:true`。依赖探测只读，不安装、不下载，也不修改设备。

## 前置条件与安装配置

- 激活 `p0` 与 `native`。`native` 依赖当前标签与控制权检查；进程级会话按前台包和 PID 建立，应用重启或不可恢复的 PID 变化后重新执行即可重新附着。在会话仍存活期间，`android_state` 看到的设备离线与重新绑定规则仍然适用。
- **Host Python 包（由用户安装）**：使用插件运行环境的 Python 安装匹配版本的 `frida`（当前验证 `17.27.4`）。以下安装命令供用户执行，**Agent 不应代替用户运行 `pip install`**；Agent 只能做只读检查并在用户安装后重试：

  ```powershell
  # 用户安装
  python -m pip install --user frida==17.27.4
  # Agent 可执行的只读检查
  python -B -c "import frida; print(frida.__version__)"
  ```

  插件使用 `DSH_ANDROID_PYTHON`、`DSH_PYTHON`、`PYTHON` 或 PATH 中的 `python` 启动宿主桥；要让插件使用其他解释器，设置 `DSH_ANDROID_PYTHON`。
- **设备端 frida-server（由用户下载/提供）**：用户从 [frida/frida Releases](https://github.com/frida/frida/releases) 下载与 Host `frida` 同版本、与设备 ABI 匹配的资源文件（例如 x86_64 模拟器为 `frida-server-17.27.4-android-x86_64.xz`）。Agent 可用 `adb shell getprop ro.product.cpu.abi` 核对 ABI；用户提供的 `.xz` 可由 Agent 解压配置，但 Agent 不应自行下载。放在以下任一位置：
  - `DSH_ANDROID_FRIDA_SERVER`（或 `DSH_FRIDA_SERVER`）环境变量指向的文件；
  - `~/.dsh/ui-testing/android/frida-server`（推荐缓存位置）；
  - `targets/android/frida-server` 或 `frida/frida-server`。

  插件不会自行下载/安装 server。用户已把文件下载到本机后，Agent 可用仓库脚本检查并为用户配置缓存路径（只做本地解压/复制，不联网）：

  ```powershell
  # 只检查，不修改环境；adb 可省略（默认 PATH/DSH_UI_TESTING_ADB）
  python -B targets/android/setup-frida.py --check --adb <adb> --serial <serial>
  # 把用户提供的 .xz 或已解压二进制配置到宿主缓存（用户必须先下载）
  python -B targets/android/setup-frida.py --configure --from <用户文件> --adb <adb> --serial <serial>
  ```

  脚本只检查或配置本地文件，不会安装 Python 包、不会联网、不会自动 root 设备；`--abi`/`--server` 可指定 ABI 或目标路径。用户未安装 Frida 或未提供 server 时，`--check` 返回 `missing` 和 `unsupportedReason`，Agent 应停止 native 操作。
- **设备 root**：`adbd` 必须允许 `adb root`（通常为模拟器或 userdebug 设备）。Host 依赖就绪后，首次调用 `native` 工具时插件自动完成 `adb root`（仅当前需要）、推送 server 到 `/data/local/tmp/frida-server-dsh`、启动、按前台 PID 附着；关闭/释放最后一个 native 会话时自动停 server、unroot 并清理缓存（设备原本已 root 时不擅自 unroot）。若设备不允许 root，工具返回 `ANDROID_NATIVE_ROOT_REQUIRED`，不要声称已执行。
- **错误与 Agent 降级流程**：若设备没有运行 server，插件会自动部署；若 Host `frida` 或 server 文件缺失，工具分别返回 `ANDROID_NATIVE_FRIDA_MISSING` 或 `ANDROID_NATIVE_FRIDA_SERVER_MISSING`，消息明确写“能力不支持”。Agent 在首次使用 `native` 前（或收到这些错误后）运行 `setup-frida.py --check`；若 `supported=false`，向用户说明 native 7 项因缺少 Frida 不受支持，并请用户安装 Python `frida` 或提供匹配的 frida-server。**用户不安装/不提供时，Agent 不得代为安装或下载，应把 native 7 项记录为不支持并继续使用其他 Android 工具；只有用户安装/提供后，Agent 才配置路径与重试。** 成功以工具返回的读回/调用/恢复证据为准。
- 设备的 `adbd` 必须允许 `adb root`（通常为模拟器或 userdebug 设备）。工具只在当前标签需要进程级会话时自动切换 root，并保留原 root 状态：由工具切换的 root 会在最后一个会话清理时尝试 `adb unroot`。设备原本已经 root 时工具不会擅自 unroot。
- 目标 adbd 为 root 时，应用调试 SDK 的 `content call` 会通过 `su 2000` 执行，使只接受 ADB shell UID 的测试 Provider 继续工作；其他平台 shell 命令按当前 adbd 身份执行（通常为 root）。不要在执行过程中另行运行不同版本的 ADB 或手工重启 adbd。

## 本插件如何连接 Frida

调用链为：`android_memory_search` 等工具调用 → Android runtime 的 `native` adapter（`targets/android/native.js`）→ 启动 Host Python 桥 `targets/android/native-host.py`（由 `DSH_ANDROID_PYTHON` 指定解释器，带 `-B`）→ 桥内 `frida.get_device(<设备 serial>).attach(<前台 PID>)` → 加载设备内 agent `targets/android/native-agent.bundle.js` → 通过 Frida RPC `invoke(method,args)` 执行内存/指针/冻结/Hook/补丁动作。注入脚本由 Python 桥单独 `create_script`/`load`/`unload` 并收集 `send()` 消息；返回值回传 Node 后进入工具结果。

Frida 17 不再把 Java 桥内置于默认 agent，因此 bundle 导入 `frida-java-bridge` 7.0.13（许可见 `targets/android/NATIVE_AGENT_NOTICES.md`）；源码 `targets/android/native-agent.js` 可用 `npm run build:android-agent` 重新编译。每次调用都校验当前标签、前台包与 PID；应用重启或标签清理后 Host 桥重建，进程内的搜索候选、冻结、Hook、注入脚本与补丁不会持久化。

## 工具与动作

| 工具 | 动作 | 作用与边界 |
| --- | --- | --- |
| `android_memory_search` | `start` | 按类型与当前值搜索进程内存，默认只搜可写范围；可用 `rangeStart`、`rangeEnd` 限制绝对地址范围，`maxBytes` 与 `maxResults` 限制扫描预算。返回候选地址与总数，`truncated=true` 时表示达到上限。 |
|  | `refine` | 对现有候选筛选：`equal`、`changed`、`unchanged`、`greater`、`less`；`changed`/`unchanged` 与每个候选上次读到的值比较。`equal` 等操作需要 `value`。 |
|  | `list` | 返回当前搜索摘要、候选数量与默认最多 20 个地址预览；不会重新扫描。 |
|  | `reset` | 清除当前搜索候选。 |
| `android_memory_rw` | `read` | 读 `i8/u8/i16/u16/i32/u32/i64/u64/f32/f64`；`bytes` 与 `utf8` 需要 `length`（1–4096）。返回读写范围与保护属性。 |
|  | `write` | 写数值（`value`）、UTF-8（`text`）或 hex 字节（`hex`，最多 256 字节），写入后回读并返回 `before`/`after`；只对当前进程可访问范围。 |
| `android_memory_freeze` | `set` | 立即写入并每 50 ms 重写一个已存在的可写地址；返回 `freezeId`，重复设置同一地址/类型会更新值。 |
|  | `list`、`clear` | 查看写入次数与错误数；`clear` 可指定 `freezeId`，省略则清除全部。 |
| `android_pointer_chain` | `resolve` | 沿 `base + offsets` 解引用：每个 offsets 先加到当前地址，除最后一项外读一次指针。`base` 可为绝对地址或 `模块名+偏移`；`valueType` 可回读最终值。 |
|  | `scan` | 在可写（或指定）范围内反向寻找指向 `target ± maxOffset` 的指针槽，深度 1–4；链结果可直接交给 `resolve`，格式为 `root` 与 `[0, …]`。扫描受 `maxBytes`、`limit`、`timeoutMs` 限制；不是完整堆图，不能据此证明对象归属。 |
|  | `list` | 说明扫描结果不在设备端保留历史，需要重新扫描或使用上次返回的链。 |
| `android_hook_intercept` | `attach` | `kind=java` 用 `className`、`method` 与可选 `overloads`（参数类型列表）；`kind=export` 用 `module` 与 `symbol`。返回 `hookId` 与最近调用，`maxEvents` 默认 20、最多 100。 |
|  | `list`、`detach` | 查看调用计数、参数与返回（或抛错）；`detach` 恢复原实现/解除原生监听。 |
| `android_code_inject` | `load` | 在目标进程加载 Frida JavaScript（1–65536 字符），可带 `name`；脚本通过 `send(...)` 的消息进入宿主列表。返回 `scriptId`。 |
|  | `list`、`unload` | 列出已加载脚本与最近消息（`limit` 最多 32 条）；`unload` 卸载并停止其中的定时器与 Hook。 |
| `android_code_patch` | `apply` | 向可访问地址写入 `hex` 字节（最多 256 字节），保留原字节，返回应用前后 `before`/`after` 与当前回读。执行代码页使用 Frida 的代码修补路径并刷新指令缓存。 |
|  | `list`、`revert` | 查看补丁当前值/是否已恢复；`revert` 写回原字节并回读确认 `reverted=true`。 |
|  | `selftest` | 在目标进程分配可执行页，写入返回 42 的代码，改为 77 后调用，再恢复 42 并调用；返回 `ok` 与三次结果。适用于支持该架构的进程（当前 x64/arm64 桩）。 |

## 使用顺序与证据

1. 先完成 `android_state`、`android_status` 或前台检查，确认授权测试应用；需要可复现的试验内存时，可用 `android_code_inject` 注入脚本分配内存并用 `send` 返回地址。
2. 数值搜索先 `start`，触发一次应用状态变化后 `refine`；地址写、冻结与补丁均以回读值/恢复结果作为证据，不把派发成功当成生效。
3. Java Hook 在测试结束后调用 `detach`；脚本注入结束后调用 `unload`；取消冻结后再次读取地址，确认被冻结的值已恢复变化（如果它本来会被应用修改）。补丁测试后执行 `revert`。这些进程内状态不会随应用进程结束而保留，也不能跨设备重启恢复。
4. 关闭标签、切换前台包或释放进程级会话时，Host 桥会结束脚本；由工具启动的 root 在最后一个会话清理时恢复为非 root。若设备策略拒绝了 root 切换或 Frida server 无法启动，工具会返回明确错误；此前已经取得的搜索、调用与回读证据仍可保留，不应声称工具已完成未执行的动作。

## 常见错误

- `ANDROID_NATIVE_ROOT_REQUIRED`：设备不允许 `adb root`；进程级注入不能执行，普通 Android 工具仍可用。
- `ANDROID_NATIVE_FRIDA_MISSING` / `ANDROID_NATIVE_FRIDA_SERVER_MISSING`：能力不支持。Host Python 未安装 `frida`，或未找到匹配的 server 二进制；告知用户缺少哪一项并停止 native 操作，其他 Android 工具继续可用。
- `ANDROID_NATIVE_SERVER_START_FAILED`：server 启动失败；核对 ABI、文件可执行权限与 root 状态。
- `ANDROID_NATIVE_ERROR`：设备内操作被拒绝（地址不可访问、无匹配重载、补丁回读不一致等）；读取返回消息后修正输入或先恢复状态。
- `ANDROID_NATIVE_TIMEOUT`：扫描或调用超过 Host 超时；缩小扫描范围、降低深度或取消长时间脚本。

进程级工具具有修改目标进程与执行代码的能力。只对已授权的测试应用和测试数据使用；不要把真实凭据或生产数据放进注入脚本、搜索值或 Hook 日志。

# 进程级能力（`native`）

适用于已授权的调试包，需要在应用进程内搜索或修改数值、读取指针链、冻结值、拦截调用、执行脚本或打代码补丁时。先激活 `p0` 与 `native`；工具只在当前前台 PID 上工作，不跨越其他应用。

1. 核对目标、包名、PID、许可证与测试数据范围。进程级操作会修改目标内存或代码；不要把真实凭据放进脚本、搜索值或日志。
2. **可选依赖 Frida，先看状态、不代装**：先调用 `android_tools status`（或 `android_capabilities`）查看 catalog。若 `native.available=false` 并带 `reason`/`missing`/`next`，不要调用 native 或假装其可用；向用户明确说明“native 7 项因缺少 Frida 而不支持”以及缺的具体项，请用户自行安装 Python `frida` 或下载匹配版本/ABI 的 frida-server；Agent **不得代为 `pip install` 或联网下载 Frida/server**。用户提供已下载文件后，Agent 可用 `setup-frida.py --configure --from <文件>` 只做本地配置并再次查看 status；就绪后重试。用户不安装/不提供时，native 7 项记录为不支持并继续其他 Android 工具，不能用其他方式假称已测试。目录未刷新时可运行只读 `python -B targets/android/setup-frida.py --check` 复核。Host 就绪后插件会自动尝试 root adbd、推送/启动 server；设备拒绝 root 则报告阻断。详见 [公开说明](../../docs/android/native.md)。
3. 数值搜索：`android_memory_search start` → 触发目标变化 → `refine` → `list`。用 `rangeStart`/`rangeEnd` 与 `maxBytes` 限制扫描；清单可能被截断，不能把首个命中当唯一事实。地址写、冻结与补丁都回读验证。
4. 指针链：`android_pointer_chain scan` 的结果可交给 `resolve`（`base=root`、`offsets=[0,…]`）。扫描不是完整堆图，偏移/范围/超时都会影响结论。
5. Hook：`android_hook_intercept attach` 支持 Java 方法（`className`/`method`/`overloads`）与原生导出（`module`/`symbol`）；用 `list` 看真实调用与返回，结束必须 `detach`。不要 Hook 系统或与任务无关的进程。
6. 注入：`android_code_inject load` 执行必填 `script`；脚本通过 `send({...})` 回传证据，用 `list` 读取有界消息，结束用 `unload`。撤销冻结用 `android_memory_freeze clear`；补丁用 `android_code_patch revert` 恢复原字节；`selftest` 可验证进程内可执行代码补丁链路。
7. 进程崩溃、重启或标签清理后会话丢失；这些内存修改不持久化到安装包。交付时同时记录读回/恢复结果、失败的错误消息与未覆盖范围。

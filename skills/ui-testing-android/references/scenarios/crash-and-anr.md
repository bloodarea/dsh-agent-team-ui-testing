# 闪退、ANR 与进程退出

1. 用 `android_app_info`、`android_process`、`android_activity` 和 `android_window` 记录包版本、PID、前台、焦点及输入法。`android_environment` 补充系统版本和环境。记录原始 `packageName`，避免闪退后误查桌面进程。
2. `android_logcat_session` 指定包名、时长和轮询间隔 `start`。必要时同时开始 `android_trace_session`。查 `status` 后触发一次操作，观察进程与前台变化。`query` 日志按 `tag`、`level` 和 `afterSeq` 过滤，区分 Host 观测时刻 `fromMs` 与设备时间 `deviceFromMs`。系统事件用 `android_trace_query` 查询。
3. `android_crash` 指定原包名，核对退出原因、ANR 记录、致命异常、PID 及时间。区分正常退出、系统回收、崩溃、无响应和新进程重启。仅有慢操作或停滞截图不能确认 ANR。进程已换时注明旧进程日志覆盖范围。
4. 分别 `stop`，保存必要片段和缺口，确认不再需要后才 `reset`。按 [报告模板](../templates/report-template.md) 交付。

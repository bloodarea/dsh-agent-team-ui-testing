# 雾海归航 · Android 文字游戏与防作弊靶场

裁判版 `lab.offline.integrity.jury` 支持 Android 8 及以上，默认离线，无需 Root，可和旧版并存，存档独立。开发签名保存在当前 Windows 用户的本地应用数据目录中，由 DPAPI 保护口令。同一用户使用同一签名可覆盖升级。卸载会丢失本地数据。

## 工具裁判

进入「裁判 → 开始本轮」，筛选本机项，点击工具查看预期，开始本项后执行工具，最后点「结束并判定」。例如选择 `android_runtime`，将 `lab.count` 改为 42，复读并恢复。未产生预期效果时结束应显示未通过。手动操作也能产生同样效果，须另核对工具调用记录。需外证项不自动通过，未实现项不计入通过。请在重置或结束进程前导出 JSON，文件位于应用外部文件目录，按轮次命名。

完整插件仓库运行 `node tests/android-lab/jury.mjs --check` 核对两端清单与工具注册。更新清单时去掉 `--check` 后重建两个 APK。用 `python -B tests/android-lab/check_jury.py <原生报告路径> <Unity报告路径>` 检查清单、状态和本机通过项是否有前后读数，不能用于证明操作来源。

### 七项完整性裁判

在「裁判」选择单项，或点击「批量双对照」同时跑完七项的正常和异常样本。每个样本使用独立数据，不修改游戏存档。查看各项预期、实测、原因及时间，然后导出 JSON。`checks` 记录样本判定，外部工具是否实际执行仍需独立证据。外部静默读取不会触发应用内的读取计数。

使用 `python -B tests/android-lab/check_jury.py --require-pairs <原生报告路径> <Unity报告路径>` 严格核对两边各七组双对照。单项测试可省略 `--require-pairs`。读数和结论不符、样本重复或严格模式缺项均视为复核失败。

## 实验页

「实验 → 交互与性能」提供输入回显、长列表、手势统计、8 MiB 分配和释放、正常与人为迟滞的帧间隔采样。释放只解除应用引用，进程占用不一定立即下降。网络按钮向设备本机回环地址发送测试计数，分别验证 200、503、读取超时。游戏联机裁判与这些请求独立。

实验版随包编译 `targets/android/test-sdk` 下的 Java 源码，仅供调试设备使用。保持应用在前台，以普通 ADB shell 运行 `python -B tests/android-lab/check_device.py --serial emulator-5554 native --exercise`，按需用 `--adb` 指定程序路径。脚本核对进程、`runtime`、`instrumentation` 与 `network` 分组，临时修改并恢复 `lab.count`。省略 `--exercise` 仅读取。网络结果需另外核对，见[应用测试接口](app-sdk.md)。

## 开始航行

在「航行」探入雾中，挥刀击败敌人，每次获得一枚碎片。收集两枚即可点亮本幕航标。经过沉钟渡、盐骨礁和无灯城后归航。前台每五秒尝试恢复一点潮息，切到后台暂停。生命耗尽时船医救回角色并收取至多八枚金币。「船舱」可以喝药、购买补给、升级潮刃或开始新航程。新航程替换唯一自动存档。

「日志」显示当前使用 JNI 还是 Java 回退、包内摘要检查结果及可复制的近期记录。方括号内依次为金币、生命、潮息、药剂、武器等级、幕号（从 0 起）、敌方生命、碎片。航行状态与存档副本不符时暂停结算。包内摘要覆盖 DEX 和四份原生库，基准也在包内，不能单独证明发布者身份或进程内代码完整性。

## 可选的本机联机航程

在解压目录或仓库根目录用 Python 3.10 以上运行以下命令，保持终端打开。

```powershell
python -B tests/android-lab/authority.py
```

在另一个终端执行 `adb reverse tcp:8765 tcp:8765`，再到「船舱」选择「新开本机联机航程」。此模式使用 INTERNET 权限和回环 HTTP，仅供隔离测试环境。服务端监听 127.0.0.1，按行动和序号复算状态，客户端收到一致结果后才提交。中断时恢复连接并点「重试未确认的行动」。清理转发用 `adb reverse --remove tcp:8765`。

电脑上的 `tests/android-lab/Build/authority.sqlite3` 保存进度和独立审计。用 SQLite 执行 `SELECT utc,seq,action,roll,result,state FROM audit ORDER BY id DESC LIMIT 50` 查看记录。请保留数据库以续玩。服务端校验行动与随机数范围，随机数和恢复时机由客户端提供，不能据此判断随机公平性或加速行为。

## 从源码构建

在 Windows 使用 PowerShell 7.4 以上、JDK 21、Android SDK 35（Build Tools 35.0.0）和 PATH 上的 Zig 0.13.0。

```powershell
./tests/android-lab/build.ps1 -Sdk $env:ANDROID_HOME
adb install tests/android-lab/Build/FogVoyage-Lab.apk
adb shell am start -n lab.offline.integrity/.Main
```

## 隔离演练

在「日志」中可复核存档与安装包并记录事件，通过系统文件选择器导出 JSONL。测试前后分别记录一次，及时导出以免日志滚动覆盖。联机模式的客户端记录可与服务端审计和外部测试报告一起[核对证据](lab-evidence.md)。[Unity 版](unity-lab.md)独立运行，使用自己的资源记录。

在「演练」点正常对照，预期余额 480、能量 8、结算 30、告警 0。每次点选从独立样本重新结算，预期只出现对应的一条告警。结果写入近期日志，不改变航程。

| 场景 | 实际检查对象 |
| --- | --- |
| 搜索 | 本地 getter 调用次数，外部读取不会经过该计数器 |
| 读写 | 本地余额与固定交易账本 |
| 指针链 | 背包对象的所有者 |
| 冻结 | 扣减动作后的能量值 |
| Hook | 结算值与固定公式 |
| 注入 | 模拟模块名与允许列表 |
| 补丁 | 数据样本与固定字节序列 |

这些检查只验证预设异常的处理。没有产生外部进程操作，没有检查实际加载模块或可执行代码。真实防作弊有效性保持 `INCONCLUSIVE`。

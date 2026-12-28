# 《雾海归航》安全证据关联

适用于能导出约定 JSONL 事件且使用本机联机裁判的构建。工具在电脑上离线读取已有证据，不执行干预。需要 Python 3.10 及以上，仅使用标准库。

## 准备材料

1. 在联机航程中记录需要核查的行动，设备和电脑时钟应同步。分别保存独立安全测试方出具的原始报告，需载明对象、操作、是否实际发生、观测时间和影响。仅有尝试记录时不要填写 `performed=true`。
2. 在游戏「日志」选择「导出事件 JSONL」，把文件复制到工作目录并命名为 `client.jsonl`。近期日志滚动覆盖，请及时导出。服务端 SQLite 默认在 `tests/android-lab/Build/authority.sqlite3`。使用原库或一致性备份。
3. 从项目或套件根目录生成清单模板。将原始报告放在清单同目录或子目录中。一次报告每类最多一个场景，多次测试分别生成。

```powershell
python -B tests/android-lab/evidence.py --template cases.json
(Get-FileHash -Algorithm SHA256 ./observation.pdf).Hash.ToLowerInvariant()
```

模板键 `search`、`write`、`pointer`、`freeze`、`hook`、`injection`、`patch` 分别对应数值搜索、地址读写、指针链、冻结、调用拦截、注入和代码补丁。仅填有证据的项。不得用客户端内置演练替代独立报告。

| 清单字段 | 填写依据 |
| --- | --- |
| `run` | 客户端行中的运行标识。联机记录中的标识为 64 位小写十六进制摘要，离线 UUID 无法关联服务器。不要提交原始令牌。 |
| `seq` | 客户端同一行动序号。被服务端拒绝时用被拒行动的序号。 |
| `fromMs`、`toMs` | Unix 毫秒，闭区间，最多五分钟，覆盖目标客户端事件和服务端回执。不同场景请用不同运行或序号。 |
| `source`、`performed` | 独立来源且已确认实际发生时填 `external` 和布尔值 `true`。 |
| `file`、`sha256` | 独立报告相对路径及小写 SHA-256。每个场景独立材料。摘要只检查文件是否与录入值一致，无法核实出具者。 |
| `impact` | 由独立报告确认的最深影响。`read` 读取成功，`state` 状态改变，`transaction` 影响已提交交易，`none` 经验证无影响，`unknown` 未确认。不能把普通交易被接受当作异常交易成功。 |

## 生成和复核

```powershell
python -B tests/android-lab/evidence.py --manifest cases.json --client client.jsonl --db tests/android-lab/Build/authority.sqlite3 --out report.json
```

输出文件需使用新文件名。未提供客户端或数据库时仍可生成缺失情况。无效 JSON、字段类型错误或重复键需要修正后重试。报告可能包含游戏状态和告警，请按测试资料保管。

- `INCONCLUSIVE` 表示无法完成独立交叉核对。看 `reason` 定位缺失来源、模拟混入、冲突或重复材料。`timeline` 保存相应客户端状态和告警，`receipts` 保存窗口内裁判记录。
- `CORRELATED_REVIEW_REQUIRED` 表示材料可按同一运行、行动和时间窗口对照。应人工核查原报告的身份、对象、操作和原因。`causalityEstablished` 始终为 `false`，没有自动通过或失败结论。
- `reportedImpact` 是独立报告录入项。`detection` 只表示窗口内有无客户端告警，`response` 列出观察到的阻断或恢复。告警可能与测试无关，缺少告警也可能是日志不全。
- `server` 为 `RECORDED` 时查阅回执中的 `started`、`accepted` 或 `retry`，只有 `accepted` 是新结算。`REJECTED` 可能由非法行动或序号冲突导致。裁判不验证真实时钟和随机公平性。
- `stateComparison` 为 `DIVERGED` 时对照客户端和服务端的金币、生命、潮息、药剂、刀等级、幕号、敌方生命、碎片。`CHANGED_WITHOUT_NEW_SEQUENCE` 表示同一序号出现多个状态，需要检查事件先后。`MATCH` 不能排除纯读取行为、短时改动或回滚。

离线规则自检使用 `python -B tests/android-lab/check_evidence.py -v` 和 `python -B tests/android-lab/check_authority.py -v`。测试夹具只检验判定逻辑。

# V9 三支能力缺口最小复现包

- 台账：`tests/acceptance/evidence/v9/gaps/gap-ledger.md` / `gap-ledger.json`
- 运行结果：`tests/acceptance/evidence/v9/gaps/gap-repro-results.json` / `run-all.stdout.txt`
- 一键复跑（离线、仅 Python -B；不启动 Blender/GPU，不访问 `docs/internal/olds/`，不改 manifest/公共文件）：

```text
python -B -X utf8 tests/acceptance/v9/gaps/run_all.py
```

- 单项命令：`python -B tests/acceptance/v9/gaps/repro_gate.py` 等；`repro_style_material.py` 需 `--case face|anime|garment|material`。
- 复现性质：`GAP_REPRODUCED` 为对 `targets/three-d` 源码的离线静态扫描（目标能力符号 0 命中、最近已有能力正对照 >0），不是 Blender 实机负例；`MEASURED` 为对原图/裁剪件的真实像素测量。未做的实机验证在台账“验证方式”中列明，不得当作通过。

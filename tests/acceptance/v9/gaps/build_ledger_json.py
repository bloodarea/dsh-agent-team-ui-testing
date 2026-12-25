"""从 gap-repro-results.json 汇总机器可读缺口台账（离线）。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
EVID = ROOT / "tests/acceptance/evidence/v9/gaps"
res = json.loads((EVID / "gap-repro-results.json").read_text(encoding="utf-8"))

META = {
    "V9-GAP-01": ("写实/二次元/场景", "阶段门禁与失效传播", "契约 §6 L406", "R0/R2/R7-05"),
    "V9-GAP-02": ("写实/二次元/场景", "贴图/材质内容四路探针", "契约 §6 L407; 清单 R5-01/R5-05", "R5-01/R5-05"),
    "V9-GAP-03": ("写实/二次元", "形变/可见穿插探针", "契约 §6 L408; 清单 R4-03/R6-01/R6-05", "R4-03/R6-01/R6-05"),
    "V9-GAP-04": ("写实/二次元/场景", "参考包/评审包规范", "契约 §6 L409/L412–L416", "R1-01/R1-06/R6-02/R6-03/R7-05"),
    "V9-GAP-05": ("写实/二次元", "四边面接续适配器", "契约 §6 L410; 评价 §3.D", "R4-01/R4-05"),
    "V9-GAP-06": ("场景", "场景构件库/面板映射/重复构件生成器", "评价 §3.E.4 L251/L255; 契约 §6 L393/L396/L400", "R3-04/R3-06/R4-04/R8-03"),
    "V9-GAP-07": ("写实", "写实身份特征与自动人脸标志点", "评价 §3.E.2 L226; §3.E.5 L260", "R2-01"),
    "V9-GAP-08": ("二次元", "动漫风格资产流水线（脸/发束/NPR）", "评价 §3.E.3 L238–L241; §3.E.5 L261", "R2-02/R3-02/R5-03"),
    "V9-GAP-09": ("写实/二次元", "服装层次与遮挡下身体", "评价 §3.E.2 L228; 清单 R3-03", "R3-03"),
    "V9-GAP-10": ("写实/二次元/场景", "材质/贴图分层与贴图绘制", "评价 §3.E.2 L229; §3.E.3 L240; §3.E.4 L254", "R5-02/R5-03/R5-04"),
    "V9-GAP-11": ("写实/二次元/场景", "参考图污染与 ROI/掩膜清理", "评价 §3.E.1 L213; §3.E.5 L265; 清单 R1-03", "R1-03"),
    "V9-GAP-12": ("场景", "等轴测相机反解与多视角评审", "评价 §3.E.4 L253; 清单 R6-03/R2-03", "R2-03/R6-03"),
}

entries = []
for r in res["results"]:
    gid = r["result"].get("gapId")
    branch, title, source, rnd = META[gid]
    entries.append({
        "gapId": gid, "branches": branch, "title": title, "source": source,
        "responsibleRounds": rnd, "verification": "见 gap-ledger.md 同行",
        "command": r["command"], "lastRun": "2026-12-15", "exitCode": r["exitCode"],
        "status": r["status"],
        "observed": {k: v for k, v in r["result"].items()
                     if k in ("matches", "positiveControl", "sandboxAllowedModules",
                              "numpyAllowedInScriptSandbox", "referenceDirExists",
                              "manifestPanelEntries", "sceneCount", "comboLikeCount",
                              "scenePanelWidthFrac", "cropContamination", "case")},
    })

out = {
    "schemaVersion": 1,
    "generatedBy": "tests/acceptance/v9/gaps/build_ledger_json.py",
    "note": "离线 Python -B 实际运行结果；静态扫描不替代 Blender 实机负例",
    "runAllCommand": "python -B -X utf8 tests/acceptance/v9/gaps/run_all.py",
    "entries": entries,
}
(EVID / "gap-ledger.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("wrote", EVID / "gap-ledger.json", len(entries))

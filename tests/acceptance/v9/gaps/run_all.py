"""运行全部 V9 缺口最小复现脚本，写 tests/acceptance/evidence/v9/gaps/gap-repro-results.json。"""
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
OUT = ROOT / "tests/acceptance/evidence/v9/gaps"
OUT.mkdir(parents=True, exist_ok=True)

RUNS = [
    ("repro_gate.py", []),
    ("repro_texture_content.py", []),
    ("repro_deformation.py", []),
    ("repro_packs.py", []),
    ("repro_retopo_adapter.py", []),
    ("repro_scene_repeat.py", []),
    ("repro_style_material.py", ["--case", "face"]),
    ("repro_style_material.py", ["--case", "anime"]),
    ("repro_style_material.py", ["--case", "garment"]),
    ("repro_style_material.py", ["--case", "material"]),
    ("repro_reference_contamination.py", []),
    ("repro_camera_iso.py", []),
]


def main():
    results = []
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    for script, args in RUNS:
        cmd = [sys.executable, "-B", "-X", "utf8", str(HERE / script)] + args
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT), env=env)
        row = {"script": script, "args": args, "command": "python -B tests/acceptance/v9/gaps/" + script + (" " + " ".join(args) if args else ""),
               "exitCode": p.returncode}
        try:
            row["result"] = json.loads(p.stdout)
            row["status"] = row["result"].get("status")
        except Exception:
            row["stdout"] = p.stdout
            row["stderr"] = p.stderr
            row["status"] = "PARSE_ERROR"
        results.append(row)
    out = {"schemaVersion": 1, "generatedBy": "tests/acceptance/v9/gaps/run_all.py",
           "note": "全部为离线 Python -B 静态扫描/测量；未启动 Blender/GPU；未访问 docs/internal/olds。",
           "results": results}
    (OUT / "gap-repro-results.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"count": len(results), "statuses": [(r["command"], r["status"], r["exitCode"]) for r in results]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

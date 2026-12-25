"""V9 缺口最小复现共用工具：只读 targets/three-d 源码与清单，不启动 Blender/GPU。"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
THREE_D = ROOT / "targets/three-d"


def source_files():
    files = sorted(list(THREE_D.glob("*.js")) + list(THREE_D.glob("*.py")) +
                   list((THREE_D / "dsh_blender_kit").glob("*.py")))
    return {str(p.relative_to(ROOT)).replace("\\", "/"): p.read_text(encoding="utf-8", errors="replace")
            for p in files}


def scan(patterns):
    files = source_files()
    out = {}
    for key, pat in patterns.items():
        rx = re.compile(pat)
        hits = []
        for rel, text in files.items():
            for i, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    hits.append({"file": rel, "line": i, "text": line.strip()[:240]})
        out[key] = {"pattern": pat, "count": len(hits), "hits": hits[:12]}
    return out


def emit(payload):
    print(json.dumps(payload, ensure_ascii=False, indent=2))

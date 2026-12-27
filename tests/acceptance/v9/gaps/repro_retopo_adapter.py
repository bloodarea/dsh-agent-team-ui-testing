"""V9-GAP-05 四边面接续：静态复现无 retopo_adapter；核对 sandbox 白名单不含 numpy。"""
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, scan, emit  # noqa: E402

PATTERNS = {
    "retopo_adapter": r"retopo_adapter",
    "quad_retopo_ref": r"quad[_-]?retopology|retopo_core",
}
POSITIVE = {"retopo_skill": r"quad-retopology", "if_exists": r"\b__init__\b"}


def main():
    absent = scan(PATTERNS)
    positive = scan(POSITIVE)
    sb = (ROOT / "targets/three-d/ast_sandbox.py").read_text(encoding="utf-8")
    m = re.search(r"_ALLOWED_MODULES\s*=\s*frozenset\(\{([^}]*)\}\)", sb, re.S)
    allowed = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    qdir = ROOT / "references/quad-retopology"
    emit({
        "gapId": "V9-GAP-05",
        "question": "targets/three-d 是否已接入 retopo_adapter/quad-retopology（且 sandbox 允许 numpy）？",
        "method": "offline static source scan + sandbox allowlist read",
        "expected": "no retopo adapter in targets/three-d; numpy not in script.exec allowlist",
        "matches": absent,
        "sandboxAllowedModules": allowed,
        "numpyAllowedInScriptSandbox": "numpy" in allowed,
        "referenceDirExists": qdir.is_dir(),
        "positiveControl": positive,
        "status": (
            "GAP_REPRODUCED"
            if all(v["count"] == 0 for v in absent.values()) and "numpy" not in allowed and qdir.is_dir()
            else "NOT_REPRODUCED"
        ),
    })


if __name__ == "__main__":
    main()

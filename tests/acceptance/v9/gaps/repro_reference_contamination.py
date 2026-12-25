"""V9-GAP-11 参考图污染/ROI：离线实测面板宽度占比与裁剪件残片比例（不写原图）。"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, emit  # noqa: E402


def main():
    import numpy as np
    from PIL import Image
    base = ROOT / "docs/internal/blender-agent/v9-input"
    man = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    scenes = {}
    for key, v in man["scenes"].items():
        a = np.asarray(Image.open(base / v["file"]).convert("RGB"))
        white = (a.min(axis=2) > 235).mean(axis=0)
        xs = np.where(white > 0.25)[0]
        start = int(xs.min())
        scenes[key] = {"panelStartX": start, "panelWidthFrac": round((a.shape[1] - start) / a.shape[1], 3)}
    out = {}
    for key, rel in man["character"]["crops"].items():
        # manifest schemaVersion 3 stores {file,size,sha256}; v2 stored a path.
        rel = rel["file"] if isinstance(rel, dict) else rel
        a = np.asarray(Image.open(base / rel).convert("RGB")).astype(int)
        bg = a[0, 0]
        diff = np.abs(a - bg).max(axis=2) > 18
        if key == "front":
            band = diff[:, :8]
            out[key] = {"shape": list(a.shape), "left8NonBgFrac": round(float(band.mean()), 3)}
        elif key == "accessories":
            band = diff[-8:, :]
            out[key] = {"shape": list(a.shape), "bottom8NonBgFrac": round(float(band.mean()), 3)}
    emit({
        "gapId": "V9-GAP-11",
        "question": "参考图是否含需掩膜剔除的污染（右侧资产面板、front 左缘残片、accessories 底部交叠）？",
        "method": "offline numpy/Pillow measurement of manifest images",
        "scenePanelWidthFrac": scenes,
        "cropContamination": out,
        "note": "数值为本轮实测（阈值 min(RGB)>235 白列占比>0.25；背景色差 >18）",
        "status": "MEASURED",
    })


if __name__ == "__main__":
    main()

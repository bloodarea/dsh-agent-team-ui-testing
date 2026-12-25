"""Smoke test: Hunyuan3D-2mv multi-view 3D generation on Target 3 (front + side(left) + back)."""
import gc
import json
import os
import sys
import time
from pathlib import Path

os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.path.insert(0, r"E:\AI-Engines\Hunyuan3D-2")

import cv2
import numpy as np
import torch
import trimesh
import yaml
from PIL import Image
from safetensors import safe_open

from hy3dgen.shapegen.pipelines import Hunyuan3DDiTFlowMatchingPipeline, instantiate_from_config

OUT = Path(r"F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing\tests\acceptance\runs\v9-r5-r2head-gen-v1")
OUT.mkdir(parents=True, exist_ok=True)


def load_2mv_lowram():
    cfg_path = r"E:\AI-Assets\models\3d\hunyuan3d-2mv\hunyuan3d-dit-v2-mv\config.yaml"
    st_path = r"E:\AI-Assets\models\3d\hunyuan3d-2mv\hunyuan3d-dit-v2-mv\model.fp16.safetensors"
    with open(cfg_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    groups = {"model": {}, "vae": {}, "conditioner": {}}
    with safe_open(st_path, framework="pt", device="cpu") as sf:
        for k in sf.keys():
            prefix, rest = k.split(".", 1)
            if prefix in groups:
                groups[prefix][rest] = sf.get_tensor(k)

    prev_dtype = torch.get_default_dtype()
    torch.set_default_dtype(torch.float16)
    try:
        model = instantiate_from_config(config["model"])
        model.load_state_dict(groups.pop("model"), assign=True)
        model = model.to("cuda", torch.float16)

        vae = instantiate_from_config(config["vae"])
        vae.load_state_dict(groups.pop("vae"), strict=False, assign=True)
        vae = vae.to("cuda", torch.float16)

        conditioner = instantiate_from_config(config["conditioner"])
        if groups["conditioner"]:
            conditioner.load_state_dict(groups.pop("conditioner"), assign=True)
        conditioner = conditioner.to("cuda", torch.float16)
    finally:
        torch.set_default_dtype(prev_dtype)
    del groups
    gc.collect()
    image_processor = instantiate_from_config(config["image_processor"])
    scheduler = instantiate_from_config(config["scheduler"])
    return Hunyuan3DDiTFlowMatchingPipeline(
        vae=vae,
        model=model,
        scheduler=scheduler,
        conditioner=conditioner,
        image_processor=image_processor,
        device="cuda",
        dtype=torch.float16,
    )


def render_fullcheck_0_90_180(mesh: trimesh.Trimesh, size=420):
    """Full-face backface-culled orthographic render at 0/90/180 deg (no face skipping)."""
    v = np.asarray(mesh.vertices, dtype=np.float32)
    f = np.asarray(mesh.faces, dtype=np.int32)
    cen = (v.min(0) + v.max(0)) * 0.5
    sc = float(np.max(v.max(0) - v.min(0)) + 1e-6)
    vn = (v - cen) / sc * 1.4
    views = []
    for az_deg in (0.0, 90.0, 180.0):
        az = np.radians(az_deg)
        R = np.array([
            [np.cos(az), 0.0, np.sin(az)],
            [0.0, 1.0, 0.0],
            [-np.sin(az), 0.0, np.cos(az)],
        ], dtype=np.float32)
        vr = vn @ R.T
        p0, p1, p2 = vr[f[:, 0]], vr[f[:, 1]], vr[f[:, 2]]
        n = np.cross(p1 - p0, p2 - p0)
        n /= (np.linalg.norm(n, axis=1, keepdims=True) + 1e-8)
        keep = n[:, 2] > 0
        fk, nk = f[keep], n[keep]
        order = np.argsort((p0[keep, 2] + p1[keep, 2] + p2[keep, 2]) / 3.0)
        lit = np.clip(nk[:, 2] * 0.7 + nk[:, 1] * 0.2 + 0.25, 0.15, 1.0)
        can = np.full((size, size, 3), 245, dtype=np.uint8)
        px = ((vr[:, :2] * np.array([1.0, -1.0], dtype=np.float32) * 0.42) + 0.5) * size
        tp = np.round(px[fk]).astype(np.int32)
        for i in order:
            c = int(np.clip(225 * lit[i], 0, 255))
            cv2.fillConvexPoly(can, tp[i], (c, int(c * 0.95), int(c * 0.9)))
        views.append(can)
    return np.hstack(views)


RUN = Path(r"F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing\tests\acceptance\runs\v9-r5-r2head-gen-v1")
REFS = RUN / "refs"

print("=== R5 independent head: Hunyuan3D-2mv ===", flush=True)
t0 = time.time()
pipe = load_2mv_lowram()
load_s = time.time() - t0
print(f"Loaded in {load_s:.2f}s", flush=True)

images = {
    "front": Image.open(REFS / "front.png").convert("RGBA"),
    "left": Image.open(REFS / "side.png").convert("RGBA"),
    "back": Image.open(REFS / "back.png").convert("RGBA"),
}

torch.cuda.reset_peak_memory_stats()
t1 = time.time()
mesh = pipe(
    image=images,
    num_inference_steps=50,
    octree_resolution=256,
    num_chunks=10000,
    generator=torch.Generator(device="cuda").manual_seed(12345),
    output_type="trimesh",
)[0]
infer_s = time.time() - t1
peak_gb = round(torch.cuda.max_memory_allocated() / 1e9, 2)

glb_path = RUN / "generated_head.glb"
mesh.export(glb_path)

v = np.asarray(mesh.vertices, dtype=np.float32)
ext = (v.max(0) - v.min(0)).round(3).tolist()
summary = {
    "model": "Hunyuan3D-2mv (FP16, 3 views: front + side(left) + back)",
    "refs": {"front": "refs/front.png", "left": "refs/side.png", "back": "refs/back.png"},
    "load_s": round(load_s, 2), "infer_s": round(infer_s, 2), "peak_vram_gb": peak_gb,
    "vertices": int(len(mesh.vertices)), "faces": int(len(mesh.faces)),
    "bbox_extents": ext, "glb": str(glb_path),
}
(RUN / "hunyuan-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
print("HUNYUAN_DONE", json.dumps(summary), flush=True)

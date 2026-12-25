"""R5-03 v5 step 1: Hunyuan3D-2mv shape from the three user views (50 steps / octree 256 / FP16).

Inputs (equal-ratio padded to square, transparent background kept):
  front = 41f2028a..., side = e398234b..., back = 7c664f3b...

Output: runs/v9-r5-anime-npr-v5/textured/shape.glb + fullcheck preview + summary json.
"""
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

ROOT = Path(r"F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing")
SRC = ROOT / 'docs/internal/blender-agent/v9-input' / '\u65b0\u5efa\u6587\u4ef6\u5939 (2)'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v5' / 'textured'
OUT.mkdir(parents=True, exist_ok=True)

VIEWS = {'front': '41f2028a-f8a2-4059-a2d9-805aab28ecb5.webp',
         'left': 'e398234b-0b70-479b-afeb-c5cc7804eb33.webp',
         'back': '7c664f3b-7aa0-47a1-83ca-d6e295e6d8cf.webp'}


def pad_square(img, size=1024):
    """equal-ratio pad to a transparent square so 2mv sees the whole character."""
    im = img.convert('RGBA')
    w, h = im.size
    side = max(w, h)
    canvas = Image.new('RGBA', (side, side), (0, 0, 0, 0))
    canvas.paste(im, ((side - w) // 2, (side - h) // 2))
    return canvas.resize((size, size), Image.LANCZOS)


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
    prev = torch.get_default_dtype()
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
        torch.set_default_dtype(prev)
    del groups
    gc.collect()
    return Hunyuan3DDiTFlowMatchingPipeline(
        vae=vae, model=model, scheduler=instantiate_from_config(config["scheduler"]),
        conditioner=conditioner, image_processor=instantiate_from_config(config["image_processor"]),
        device="cuda", dtype=torch.float16)


def render_fullcheck(mesh, size=420):
    v = np.asarray(mesh.vertices, dtype=np.float32)
    f = np.asarray(mesh.faces, dtype=np.int32)
    cen = (v.min(0) + v.max(0)) * 0.5
    sc = float(np.max(v.max(0) - v.min(0)) + 1e-6)
    vn = (v - cen) / sc * 1.4
    views = []
    for az_deg in (0.0, 90.0, 180.0):
        az = np.radians(az_deg)
        R = np.array([[np.cos(az), 0, np.sin(az)], [0, 1, 0], [-np.sin(az), 0, np.cos(az)]], dtype=np.float32)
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


def main():
    print('=== R5-03 v5 shape (Hunyuan3D-2mv) ===', flush=True)
    imgs = {}
    for k, name in VIEWS.items():
        p = SRC / name
        imgs[k] = pad_square(Image.open(p))
        imgs[k].save(OUT / f'{k}.png')
        print(f'  {k}: {p.name} -> {imgs[k].size}', flush=True)
    t0 = time.time()
    pipe = load_2mv_lowram()
    load_s = time.time() - t0
    print(f'loaded in {load_s:.1f}s alloc={torch.cuda.memory_allocated()/1e9:.2f} GB', flush=True)
    torch.cuda.reset_peak_memory_stats()
    t1 = time.time()
    mesh = pipe(image=imgs, num_inference_steps=50, octree_resolution=256, num_chunks=10000,
                generator=torch.Generator(device='cuda').manual_seed(12345), output_type='trimesh')[0]
    infer_s = time.time() - t1
    peak = round(torch.cuda.max_memory_allocated() / 1e9, 2)
    glb = OUT / 'shape.glb'
    mesh.export(glb)
    pv = render_fullcheck(mesh)
    cv2.imwrite(str(OUT / 'shape_fullcheck.png'), pv)
    v = np.asarray(mesh.vertices, dtype=np.float32)
    summary = {'status': 'ok', 'load_s': round(load_s, 2), 'infer_s': round(infer_s, 2),
               'peak_vram_gb': peak, 'vertices': int(len(mesh.vertices)), 'faces': int(len(mesh.faces)),
               'bbox_extents': (v.max(0) - v.min(0)).round(3).tolist(),
               'steps': 50, 'octree': 256, 'dtype': 'fp16', 'glb': str(glb)}
    (OUT / 'shape_summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print('SHAPE_OK ' + json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()

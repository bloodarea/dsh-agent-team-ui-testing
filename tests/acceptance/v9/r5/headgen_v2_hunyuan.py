"""R5 v2 head generation - Hunyuan3D-2mv (local, FP16, 3-view).

Adapted from the working v9-r5-r2head-gen-v1 run (same loader / same params:
50 steps, octree 256, num_chunks 10000, seed 12345).

View convention (verified in-engine, see evidence JSON):
  E:\\AI-Engines\\Hunyuan3D-2\\hy3dgen\\shapegen\\preprocessors.py:120-133
      MVImageProcessorV2("view order: front, front clockwise 90, back, front clockwise 270")
      view2idx = {'front': 0, 'left': 1, 'back': 2, 'right': 3}
  official example assets/example_mv_images/1/left.png shows the face pointing to the
  LEFT of frame  =>  'left'  = face points frame-left
                     'right' = face points frame-right
  The user's side plates (realistic b94c..., anime e398...) both show the face pointing to
  the RIGHT of frame, so they are passed under the 'right' key.

Usage (gen3d conda python):
  python -B headgen_v2_hunyuan.py --style realistic
"""
import gc
import json
import os
import sys
import time
from pathlib import Path

os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.dont_write_bytecode = True
sys.path.insert(0, r"E:\AI-Engines\Hunyuan3D-2")

import numpy as np
import torch
import yaml
from PIL import Image
from safetensors import safe_open

from hy3dgen.shapegen.pipelines import Hunyuan3DDiTFlowMatchingPipeline, instantiate_from_config

ROOT = Path(r"F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing")
RUN = ROOT / "tests/acceptance/runs/v9-r5-head-gen-v2"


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
        vae=vae, model=model, scheduler=scheduler, conditioner=conditioner,
        image_processor=image_processor, device="cuda", dtype=torch.float16,
    )


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--style", required=True, choices=["realistic", "anime"])
    ap.add_argument("--refs", default="refs", help="refs subdir: 'refs' (RGB plates) or 'refs_rgba' (u2net cutouts)")
    ap.add_argument("--steps", type=int, default=50)
    ap.add_argument("--octree", type=int, default=256)
    ap.add_argument("--chunks", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=12345)
    args = ap.parse_args(sys.argv[1:])

    out = RUN / args.style
    refs = out / args.refs
    if not (refs / "front.png").exists():
        raise SystemExit(f"missing prepared refs in {refs}")

    print(f"=== Hunyuan3D-2mv {args.style} ===", flush=True)
    t0 = time.time()
    pipe = load_2mv_lowram()
    load_s = time.time() - t0
    print(f"loaded in {load_s:.2f}s", flush=True)

    images = {
        "front": Image.open(refs / "front.png").convert("RGBA"),
        "right": Image.open(refs / "side.png").convert("RGBA"),   # face points frame-right
        "back": Image.open(refs / "back.png").convert("RGBA"),
    }

    torch.cuda.reset_peak_memory_stats()
    t1 = time.time()
    mesh = pipe(
        image=images,
        num_inference_steps=args.steps,
        octree_resolution=args.octree,
        num_chunks=args.chunks,
        generator=torch.Generator(device="cuda").manual_seed(args.seed),
        output_type="trimesh",
    )[0]
    infer_s = time.time() - t1
    peak_gb = round(torch.cuda.max_memory_allocated() / 1e9, 2)

    glb = out / "head.glb"
    mesh.export(glb)
    v = np.asarray(mesh.vertices, dtype=np.float32)
    summary = {
        "style": args.style,
        "model": "Hunyuan3D-2mv (local, FP16)",
        "params": {"steps": args.steps, "octree": args.octree, "chunks": args.chunks, "seed": args.seed},
        "views": {"front": "refs/front.png", "right": "refs/side.png", "back": "refs/back.png"},
        "refs_dir": args.refs,
        "view_convention": "'right' = face pointing to frame-right (user side plates); see preprocessors.py:120-133",
        "load_s": round(load_s, 2),
        "infer_s": round(infer_s, 2),
        "peak_vram_gb": peak_gb,
        "vertices": int(len(mesh.vertices)),
        "faces": int(len(mesh.faces)),
        "bbox_extents": [round(float(x), 4) for x in (v.max(0) - v.min(0)).tolist()],
        "bbox_min": [round(float(x), 4) for x in v.min(0).tolist()],
        "bbox_max": [round(float(x), 4) for x in v.max(0).tolist()],
        "glb": str(glb.relative_to(ROOT)),
    }
    (out / "hunyuan-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("HUNYUAN_DONE " + json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()

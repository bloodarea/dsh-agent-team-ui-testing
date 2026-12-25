"""Run Hunyuan3D-2.1 PaintPBR on a generated white body mesh (R3 texture test)."""
import argparse
import gc
import json
import os
import sys
import time
from pathlib import Path

os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
HY3D_ROOT = r'E:\AI-Engines\Hunyuan3D-2.1'
sys.path.insert(0, os.path.join(HY3D_ROOT, 'hy3dshape'))
sys.path.insert(0, os.path.join(HY3D_ROOT, 'hy3dpaint'))
sys.path.insert(0, os.path.join(HY3D_ROOT, 'hy3dpaint', 'DifferentiableRenderer'))

import torch
from textureGenPipeline import Hunyuan3DPaintConfig, Hunyuan3DPaintPipeline

ROOT = Path(__file__).resolve().parents[4]


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--mesh', required=True)
    p.add_argument('--image', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--views', type=int, default=4)
    args = p.parse_args()
    out = Path(args.out).resolve(); out.mkdir(parents=True, exist_ok=True)
    mesh_abs = str(Path(args.mesh).resolve())
    image_abs = str(Path(args.image).resolve())
    os.chdir(os.path.join(HY3D_ROOT, 'hy3dpaint'))
    try:
        from torchvision_fix import apply_fix
        apply_fix()
    except Exception:
        pass
    conf = Hunyuan3DPaintConfig(max_num_view=args.views, resolution=512)
    conf.multiview_pretrained_path = r'E:\AI-Assets\models\3d\hunyuan3d-2.1'
    conf.dino_ckpt_path = r'E:\AI-Assets\models\components\vision_encoders\dinov2-giant'
    conf.multiview_cfg_path = os.path.join(HY3D_ROOT, 'hy3dpaint', 'cfgs', 'hunyuan-paint-pbr.yaml')
    conf.realesrgan_ckpt_path = os.path.join(HY3D_ROOT, 'hy3dpaint', 'ckpt', 'RealESRGAN_x4plus.pth')
    torch.cuda.reset_peak_memory_stats()
    t0 = time.time()
    pipe = Hunyuan3DPaintPipeline(conf)
    load_s = time.time() - t0
    print(f'Loaded PaintPBR in {load_s:.2f}s alloc={torch.cuda.memory_allocated()/1e9:.2f} GB', flush=True)
    out_obj = str(out / 'textured.obj')
    t1 = time.time()
    try:
        pipe(mesh_path=mesh_abs, image_path=image_abs,
             output_mesh_path=out_obj, use_remesh=True, save_glb=True)
        mode = 'direct_gpu'
    except torch.cuda.OutOfMemoryError as oom:
        print('Direct OOM, retry with cpu offload:', oom, flush=True)
        gc.collect(); torch.cuda.empty_cache()
        mv = pipe.models['multiview_model']
        if hasattr(mv, 'dino_v2'):
            mv.dino_v2 = mv.dino_v2.to('cpu')
            orig_fwd = mv.dino_v2.forward
            def f(imgs):
                mv.dino_v2.to('cuda'); o = orig_fwd(imgs); mv.dino_v2.to('cpu'); torch.cuda.empty_cache(); return o
            mv.dino_v2.forward = f
        mv.pipeline.enable_model_cpu_offload()
        t1 = time.time()
        pipe(mesh_path=mesh_abs, image_path=image_abs,
             output_mesh_path=out_obj, use_remesh=True, save_glb=True)
        mode = 'cpu_offload_fallback'
    summary = {'status': 'ok', 'mode': mode, 'views': args.views, 'load_s': round(load_s, 2),
               'run_s': round(time.time() - t1, 2),
               'peak_vram_gb': round(torch.cuda.max_memory_allocated() / 1e9, 3),
               'files': sorted(x.name for x in out.iterdir())}
    (out / 'paint.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('PAINT_OK', json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()

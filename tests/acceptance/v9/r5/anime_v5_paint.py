"""R5-03 v5 step 2: Hunyuan3D-2.1 PaintPBR texture pass on the generated shape.

Input : runs/v9-r5-anime-npr-v5/textured/shape.glb  +  front.png (the same reference view)
Output: textured.obj / textured.glb (+ preview strip)

The 12 GB card overflows into WDDM shared memory (~14.4 GB peak) and takes ~9-10 min;
the smoke script already proved this path works, so the same settings are reused.
"""
import gc
import json
import os
import sys
import time
from pathlib import Path

os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
HY3D_ROOT = r"E:\AI-Engines\Hunyuan3D-2.1"
sys.path.insert(0, os.path.join(HY3D_ROOT, "hy3dshape"))
sys.path.insert(0, os.path.join(HY3D_ROOT, "hy3dpaint"))
sys.path.insert(0, os.path.join(HY3D_ROOT, "hy3dpaint", "DifferentiableRenderer"))

import torch  # noqa: E402  (must precede custom_rasterizer / mesh_inpaint_processor)
import cv2
import numpy as np
import trimesh
from PIL import Image

ROOT = Path(r"F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing")
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v5' / 'textured'
os.chdir(os.path.join(HY3D_ROOT, "hy3dpaint"))
try:
    from torchvision_fix import apply_fix
    apply_fix()
except Exception:
    pass
from textureGenPipeline import Hunyuan3DPaintConfig, Hunyuan3DPaintPipeline  # noqa: E402


def preview(obj_path, size=440):
    mesh = trimesh.load(obj_path, force='mesh')
    v = np.asarray(mesh.vertices, dtype=np.float32)
    f = np.asarray(mesh.faces, dtype=np.int32)
    cen = (v.min(0) + v.max(0)) * 0.5
    sc = float(np.max(v.max(0) - v.min(0)) + 1e-6)
    vn = (v - cen) / sc * 1.4
    fcols = None
    if hasattr(mesh.visual, 'uv') and mesh.visual.uv is not None and hasattr(mesh.visual, 'material'):
        mat = mesh.visual.material
        tex = getattr(mat, 'image', None) or getattr(mat, 'baseColorTexture', None)
        if tex is not None:
            arr = np.asarray(tex.convert('RGB'), dtype=np.float32)
            th, tw = arr.shape[:2]
            uv = mesh.visual.uv[f].mean(axis=1)
            tx = np.clip(np.round(uv[:, 0] * (tw - 1)).astype(np.int32), 0, tw - 1)
            ty = np.clip(np.round((1.0 - uv[:, 1]) * (th - 1)).astype(np.int32), 0, th - 1)
            fcols = arr[ty, tx]
    views = []
    for az_deg in (0.0, 45.0, 180.0):
        az = np.radians(az_deg)
        R = np.array([[np.cos(az), 0, np.sin(az)], [0, 1, 0], [-np.sin(az), 0, np.cos(az)]], dtype=np.float32)
        vr = vn @ R.T
        p0, p1, p2 = vr[f[:, 0]], vr[f[:, 1]], vr[f[:, 2]]
        n = np.cross(p1 - p0, p2 - p0)
        n /= (np.linalg.norm(n, axis=1, keepdims=True) + 1e-8)
        keep = n[:, 2] > 0
        fk, nk = f[keep], n[keep]
        fc = fcols[keep] if fcols is not None else None
        order = np.argsort((p0[keep, 2] + p1[keep, 2] + p2[keep, 2]) / 3.0)
        lit = np.clip(nk[:, 2] * 0.65 + nk[:, 1] * 0.2 + 0.35, 0.25, 1.15)
        can = np.full((size, size, 3), 245, dtype=np.uint8)
        px = ((vr[:, :2] * np.array([1.0, -1.0], dtype=np.float32) * 0.42) + 0.5) * size
        tp = np.round(px[fk]).astype(np.int32)
        for i in order:
            base = fc[i] if fc is not None else np.array([200.0, 200.0, 200.0], dtype=np.float32)
            col = tuple(int(np.clip(base[c] * lit[i], 0, 255)) for c in (2, 1, 0))
            cv2.fillConvexPoly(can, tp[i], col)
        views.append(can)
    return np.hstack(views)


def main():
    print('=== R5-03 v5 PaintPBR ===', flush=True)
    t0 = time.time()
    torch.cuda.reset_peak_memory_stats()
    conf = Hunyuan3DPaintConfig(max_num_view=6, resolution=512)
    conf.multiview_pretrained_path = r"E:\AI-Assets\models\3d\hunyuan3d-2.1"
    conf.dino_ckpt_path = r"E:\AI-Assets\models\components\vision_encoders\dinov2-giant"
    conf.multiview_cfg_path = os.path.join(HY3D_ROOT, "hy3dpaint", "cfgs", "hunyuan-paint-pbr.yaml")
    conf.realesrgan_ckpt_path = os.path.join(HY3D_ROOT, "hy3dpaint", "ckpt", "RealESRGAN_x4plus.pth")
    res = {'target': 'shape.glb', 'max_num_view': 6, 'resolution': 512}
    try:
        pipe = Hunyuan3DPaintPipeline(conf)
        load_s = time.time() - t0
        print(f'loaded in {load_s:.1f}s', flush=True)
        out_obj = str(OUT / 'textured.obj')
        t1 = time.time()
        try:
            pipe(mesh_path=str(OUT / 'shape.glb'), image_path=str(OUT / 'front.png'),
                 output_mesh_path=out_obj, use_remesh=True, save_glb=True)
            mode = 'direct_gpu'
        except torch.cuda.OutOfMemoryError as oom:
            print(f'OOM ({oom}); retrying with CPU offload', flush=True)
            gc.collect()
            torch.cuda.empty_cache()
            mv = pipe.models['multiview_model']
            if hasattr(mv, 'dino_v2'):
                mv.dino_v2 = mv.dino_v2.to('cpu')
                orig = mv.dino_v2.forward
                def _cpu_then_cuda(imgs):
                    mv.dino_v2.to('cuda')
                    o = orig(imgs)
                    mv.dino_v2.to('cpu')
                    torch.cuda.empty_cache()
                    return o
                mv.dino_v2.forward = _cpu_then_cuda
            mv.pipeline.enable_model_cpu_offload()
            t1 = time.time()
            pipe(mesh_path=str(OUT / 'shape.glb'), image_path=str(OUT / 'front.png'),
                 output_mesh_path=out_obj, use_remesh=True, save_glb=True)
            mode = 'cpu_offload'
        run_s = time.time() - t1
        peak = round(torch.cuda.max_memory_allocated() / 1e9, 2)
        pv = preview(out_obj)
        cv2.imwrite(str(OUT / 'textured_preview.png'), pv)
        res.update({'status': 'ok', 'mode': mode, 'load_s': round(load_s, 2), 'infer_s': round(run_s, 2),
                    'peak_vram_gb': peak, 'files': sorted(p.name for p in OUT.glob('textured*'))})
        print('PAINT_OK ' + json.dumps(res), flush=True)
    except Exception as e:
        import traceback
        traceback.print_exc()
        res.update({'status': 'failed', 'error': f'{type(e).__name__}: {e}'})
        print('PAINT_FAIL ' + json.dumps(res), flush=True)
    (OUT / 'paint_summary.json').write_text(json.dumps(res, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()

"""Generate the arm B white mesh and three-view preview offline with Hunyuan3D-2mv."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time


ENGINE = Path(os.environ.get('HY3D_ENGINE', 'E:/AI-Engines/Hunyuan3D-2'))
ASSETS = Path(os.environ.get('AI_ASSETS_ROOT', 'E:/AI-Assets'))
MODEL = ASSETS / 'models/3d/hunyuan3d-2mv/hunyuan3d-dit-v2-mv'
VIEWS = {'front': 'front.png', 'left': 'side.png', 'back': 'back.png'}
SEED = 12345
PARAMS = dict(num_inference_steps=30, octree_resolution=192, num_chunks=8000)


def read_views(folder):
    from PIL import Image

    images, inputs = {}, {}
    for view, filename in VIEWS.items():
        path = folder / filename
        with Image.open(path) as image:
            if image.format != 'PNG' or image.mode != 'RGBA' or not image.getchannel('A').getbbox():
                raise ValueError(f'Expected a nonempty RGBA PNG at {path}')
            images[view] = image.copy()
            inputs[view] = dict(file=filename, size=image.size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    return images, inputs


def load_pipeline(torch):
    import yaml
    from accelerate import init_empty_weights
    from safetensors import safe_open
    from hy3dgen.shapegen.pipelines import Hunyuan3DDiTFlowMatchingPipeline, instantiate_from_config

    config = yaml.safe_load((MODEL / 'config.yaml').read_text(encoding='utf-8'))
    checkpoint = str(MODEL / 'model.fp16.safetensors')
    modules = {}
    default_dtype = torch.get_default_dtype()
    torch.set_default_dtype(torch.float16)
    try:
        for name in ('model', 'vae', 'conditioner'):
            # Only parameters go on meta. The nonpersistent Fourier frequencies
            # need their constructor values, and DINO builds its view embedding.
            with init_empty_weights(include_buffers=False):
                module = instantiate_from_config(config[name])
            if name == 'vae':
                # The inference checkpoint can omit the point-cloud encoder.
                # Generation only uses post_kl, transformer and geo_decoder.
                del module.encoder, module.pre_kl
            expected = module.state_dict()
            state = {}
            keys = sorted(expected)
            # Release each CPU file mapping promptly under Windows memory pressure.
            # The state dictionary holds the final CUDA storage assigned below.
            for start in range(0, len(keys), 32):
                with safe_open(checkpoint, framework='pt', device='cpu') as sf:
                    for key in keys[start:start + 32]:
                        dtype = torch.float16 if expected[key].is_floating_point() else expected[key].dtype
                        state[key] = sf.get_tensor(f'{name}.{key}').to('cuda', dtype=dtype)
            module.load_state_dict(state, strict=True, assign=True)
            del expected, state
            modules[name] = module.eval().to('cuda', torch.float16)
            print(f'Loaded {name} ({len(keys)} tensors)', flush=True)
    finally:
        torch.set_default_dtype(default_dtype)

    return Hunyuan3DDiTFlowMatchingPipeline(
        **modules, device='cuda', dtype=torch.float16,
        image_processor=instantiate_from_config(config['image_processor']),
        scheduler=instantiate_from_config(config['scheduler']),
    )


def preview(mesh, path, size=512):
    """Y-up orthographic views. Test every triangle, draw front faces far to near."""
    import cv2
    import numpy as np
    from PIL import Image

    vertices = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.faces, dtype=np.int32)
    low, high = vertices.min(0), vertices.max(0)
    vertices = (vertices - (low + high) / 2) / (high - low).max()
    panels, counts = [], {}
    # Camera looks from +Z, +X (left-facing profile), then -Z.
    x, y, z = vertices.T
    for angle, right, depth in ((0, x, z), (90, -z, x), (180, -x, -z)):
        view = np.column_stack((right, y, depth))
        triangles = view[faces]
        normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        visible = np.flatnonzero(normals[:, 2] > 0)
        counts[angle] = len(visible)
        order = visible[np.argsort(triangles[visible, :, 2].mean(axis=1))]
        normals = normals[order]
        normals /= np.linalg.norm(normals, axis=1, keepdims=True).clip(min=1e-12)
        shade = (235 * (0.32 + normals @ [-0.25, 0.35, 0.65]).clip(0.15, 1)).astype(np.uint8)
        pixels = np.rint((view[:, :2] * [0.46, -0.46] + 0.5) * (2 * size)).astype(np.int32)
        panel = np.full((2 * size, 2 * size), 248, np.uint8)
        for points, color in zip(pixels[faces[order]], shade):
            cv2.fillConvexPoly(panel, points, int(color))
        panels.append(cv2.resize(panel, (size, size), interpolation=cv2.INTER_AREA))
    Image.fromarray(np.hstack(panels)).save(path)
    return counts


def peaks(torch):
    torch.cuda.synchronize()
    return dict(allocated_bytes=torch.cuda.max_memory_allocated(), reserved_bytes=torch.cuda.max_memory_reserved())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path, metavar='DIR',
                        help='Prepared RGBA head and shoulders: front.png, side.png (faces left), back.png')
    parser.add_argument('--out', required=True, type=Path, metavar='DIR',
                        help='Destination for white.glb, preview.png and generation.json')
    args = parser.parse_args()
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
                      HF_HOME=str(ASSETS / '.cache/hf'), TORCH_HOME=str(ASSETS / '.cache/torch'))
    for path in (ENGINE / 'hy3dgen/shapegen/pipelines.py', MODEL / 'config.yaml', MODEL / 'model.fp16.safetensors'):
        if not path.is_file():
            parser.error(f'Missing local file {path}')
    sys.path.insert(0, str(ENGINE))
    images, inputs = read_views(args.input)
    args.out.mkdir(parents=True, exist_ok=True)

    import torch

    if not torch.cuda.is_available():
        parser.error('CUDA is required for the FP16 arm')
    import random
    random.seed(SEED)
    torch.manual_seed(SEED)
    torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    pipe = load_pipeline(torch)
    load_peak = peaks(torch)
    loaded = time.perf_counter()
    print(f'Load peak {load_peak}', flush=True)
    torch.cuda.reset_peak_memory_stats()
    mesh = pipe(image=images, generator=torch.Generator(device='cuda').manual_seed(SEED),
                output_type='trimesh', **PARAMS)[0]
    infer_peak = peaks(torch)
    finished = time.perf_counter()
    del pipe
    torch.cuda.empty_cache()
    if mesh is None or mesh.is_empty or not mesh.extents.max() > 0:
        raise ValueError('No usable mesh returned by Hunyuan3D-2mv')
    mesh.export(str(args.out / 'white.glb'))
    counts = preview(mesh, args.out / 'preview.png')
    summary = dict(
        model='Hunyuan3D-2mv', dtype='float16', seed=SEED, **PARAMS, inputs=inputs,
        gpu=torch.cuda.get_device_name(), torch_version=torch.__version__,
        load_s=round(loaded - start, 3), infer_s=round(finished - loaded, 3),
        torch_cuda_peaks=dict(load=load_peak, inference=infer_peak),
        peak_vram_gb=max(load_peak['allocated_bytes'], infer_peak['allocated_bytes']) / 1e9,
        vertices=len(mesh.vertices), faces=len(mesh.faces), bbox_extents=mesh.extents.tolist(),
        bounds=mesh.bounds.tolist(), up_axis='Y', glb='white.glb', preview='preview.png',
        front_facing_triangles_by_angle=counts,
    )
    report = json.dumps(summary, indent=2, allow_nan=False)
    (args.out / 'generation.json').write_text(report + '\n', encoding='utf-8')
    print(report, flush=True)


if __name__ == '__main__':
    main()

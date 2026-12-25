"""R5-01 memory channel: a real Cycles diffuse-colour bake into an in-memory image.

Run (background Blender):
  blender -b --factory-startup --python-exit-code 1 --python memory_bake.py -- \
      --glb <painted glb> --out <dir>

The bake target image is created with bpy.data.images.new (not saved to disk);
its pixels are copied to a .npy and analysed with texture_content_report.analyze_memory.
If the mesh has no UV / no material nodes, a blocked JSON is written instead
(never a GLB buffer substitute).
"""
import argparse
import json
import time
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))

import bpy
import numpy as np
import texture_content_report as tcr


def write(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--glb', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--size', type=int, default=512)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out
    out.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(opt.glb.resolve()))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    uv_info = [{'object': o.name, 'uvLayers': len(o.data.uv_layers),
                'materials': [m.name for m in o.data.materials if m]}
               for o in meshes]
    has_uv = any(u['uvLayers'] > 0 for u in uv_info)
    has_mat = any(u['materials'] for u in uv_info)

    if not has_uv or not has_mat:
        write(out / 'bake-status.json', {
            'status': 'blocked', 'reason': 'no UV layer' if not has_uv else 'no material',
            'uvInfo': uv_info})
        print('MEMORY_BAKE_BLOCKED', 'no UV' if not has_uv else 'no material')
        return

    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 4
    scene.cycles.device = 'CPU'
    try:
        scene.cycles.use_denoising = False
    except AttributeError:
        pass

    img = bpy.data.images.new('BakeMemory', width=opt.size, height=opt.size, alpha=False)
    img.colorspace_settings.name = 'sRGB'

    # The glTF importer wires Base Color through a Mix (baseColorFactor) node;
    # DIFFUSE/COLOR bake on that material returned 0 on all RGB (measured), even
    # after relinking the texture straight into Base Color. Bake with a clean
    # Principled material using the same Image_0 texture instead (recorded).
    rewired = []
    for o in meshes:
        src = None
        for m in o.data.materials:
            if m and m.use_nodes:
                for n in m.node_tree.nodes:
                    if n.type == 'TEX_IMAGE' and n.image is not None:
                        src = n.image
                        break
            if src:
                break
        mat = bpy.data.materials.new('BakeProbe_' + o.name)
        mat.use_nodes = True
        nt = mat.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = src
        nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
        o.data.materials.clear()
        o.data.materials.append(mat)
        rewired.append({'object': o.name, 'material': mat.name,
                        'sourceImage': src.name if src else None})

    # each material needs an active image node pointing at the bake target
    for o in meshes:
        for m in o.data.materials:
            if m is None:
                continue
            if not m.use_nodes:
                m.use_nodes = True
            nt = m.node_tree
            tex = nt.nodes.new('ShaderNodeTexImage')
            tex.image = img
            nt.nodes.active = tex

    bpy.ops.object.select_all(action='DESELECT')
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]

    t0 = time.time()
    blocked_reason = None
    try:
        bpy.ops.object.bake(type='DIFFUSE', pass_filter={'COLOR'}, margin=0,
                            use_clear=True, use_selected_to_active=False)
    except Exception as exc:  # noqa: BLE001
        blocked_reason = type(exc).__name__ + ': ' + str(exc)[:300]
    dt = time.time() - t0

    if blocked_reason:
        write(out / 'bake-status.json', {'status': 'blocked', 'reason': blocked_reason,
                                         'uvInfo': uv_info})
        print('MEMORY_BAKE_BLOCKED', blocked_reason)
        return

    arr = np.array(img.pixels[:], dtype=np.float32).reshape(opt.size, opt.size, 4)
    npy = out / 'memory_bake_diffuse_color.npy'
    np.save(npy, arr)
    rep = tcr.analyze_memory(str(npy))
    write(out / 'memory_bake.report.json', rep)
    status = {'status': 'ok', 'size': opt.size, 'seconds': round(dt, 1),
              'uvInfo': uv_info, 'npy': npy.name,
              'bakeMaterialApplied': rewired,
              'bakeType': 'DIFFUSE', 'passFilter': ['COLOR'], 'engine': 'CYCLES',
              'verdict': rep['verdict'], 'classification': rep['classification'],
              'lumaMean': rep['content'].get('statsAll', {}).get('lumaMean'),
              'lumaP99': rep['content'].get('statsAll', {}).get('lumaQuantiles', {}).get('p99')}
    write(out / 'bake-status.json', status)
    print('MEMORY_BAKE_OK', json.dumps(status, ensure_ascii=False))


if __name__ == '__main__':
    main()

"""Extract image/memory/material evidence and export selected material faces.

The GLB artifact is deliberately a material-serialization probe with ONE actual
source triangle per used material. It exercises Blender's exporter, actual UVs,
and material graph. It is not advertised as a whole-character GLB export.
"""
import argparse
import json
import os
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_03_probe import cap


def unpack_image(image, directory):
    raw = image.packed_file.data if image.packed_file else None
    if raw:
        suffix = '.png' if raw[:4] == b'\x89PNG' else '.jpg' if raw[:2] == b'\xff\xd8' else '.bin'
        path = directory / (image.name + suffix)
        path.write_bytes(raw)
        return path
    path = directory / (image.name + '.png')
    image.save(filepath=str(path))
    return path


def memory_buffer(image, directory):
    w, h = image.size
    a = np.empty(w*h*4, np.float32)
    image.pixels.foreach_get(a)
    if a.min() < 0 or a.max() > 1:
        raise RuntimeError(f'Unexpected value range: {image.name}, {a.min()}, {a.max()}')
    np.multiply(a, 255, out=a)
    np.rint(a, out=a)
    path = directory / (image.name + '.npy')
    np.save(path, a.reshape(h, w, 4)[::-1].astype(np.uint8))
    if image.packed_file:
        image.buffers_free()
    return path


def main(argv=None, exit_process=True):
    ap = argparse.ArgumentParser()
    ap.add_argument('--blend', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--')+1:] if argv is None else argv)
    args.out.mkdir(parents=True, exist_ok=True)
    source_sha = cap.sha256_file(args.blend)
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False, use_scripts=False)
    thumbs = {}
    used = {}
    for obj in cap.mesh_objects():
        me = obj.data
        indices = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get('material_index', indices)
        for slot_index in np.unique(indices):
            mat = obj.material_slots[int(slot_index)].material
            if mat is None or mat.name in used:
                continue
            face_index = int(np.flatnonzero(indices == slot_index)[0])
            poly = me.polygons[face_index]
            coords = [tuple(obj.matrix_world @ me.vertices[i].co) for i in poly.vertices]
            uv = [tuple(me.uv_layers.active.data[i].uv) for i in poly.loop_indices] if me.uv_layers.active else []
            used[mat.name] = (mat, coords, uv, obj.name, face_index)
    material_records = []
    for name, (material, _, _, _, _) in used.items():
        nodes = []
        tree = material.node_tree
        for node in tree.nodes if tree else []:
            if node.type != 'TEX_IMAGE' or not node.image:
                continue
            image = node.image
            if image.name not in thumbs:
                path = unpack_image(image, args.out)
                memory = memory_buffer(image, args.out)
                thumbs[image.name] = {'name': image.name, 'filepath': str(path),
                                      'memory': str(memory), 'size': list(image.size),
                                      'source': image.source, 'packed': bool(image.packed_file),
                                      'sha256': cap.sha256_file(path)}
            nodes.append({'name': node.name, 'type': 'TEX_IMAGE', 'image': thumbs[image.name]})
        material_records.append({'name': name, 'nodes': nodes})
    report = {'source': str(args.blend), 'sourceSha256': source_sha,
              'images': list(thumbs.values()), 'glbScope': 'one actual UV-mapped source triangle per used material',
              'glbFallbackMaterials': [], 'faces': [], 'materialNodes': 'material_nodes.json'}
    (args.out/'material_nodes.json').write_text(json.dumps({'schema': 'material_nodes.v1',
                                                            'source': 'bpy', 'materials': material_records}, indent=2),
                                                encoding='utf-8')
    (args.out/'channel_input.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    # Detach only in-memory originals before exporting the bounded material
    # sample. The protected delivered .blend is never saved here.
    for obj in list(bpy.context.scene.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for mesh in list(bpy.data.meshes):
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    for name, (mat, coords, uv, source_obj, face_index) in used.items():
        if 'r8_pbr_fallback' in mat:
            tree = mat.node_tree
            fallback = tree.nodes[mat['r8_pbr_fallback']]
            output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output)
            tree.links.new(fallback.outputs[0], output.inputs['Surface'])
            report['glbFallbackMaterials'].append(name)
        mesh = bpy.data.meshes.new('TextureProbe_' + name)
        mesh.from_pydata(coords, [], [tuple(range(len(coords)))])
        mesh.materials.append(mat)
        if uv:
            layer = mesh.uv_layers.new(name='UVMap')
            for i, point in enumerate(uv):
                layer.data[i].uv = point
        obj = bpy.data.objects.new('TextureProbe_' + name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        obj.select_set(True)
        report['faces'].append({'material': name, 'sourceObject': source_obj,
                                'sourceFace': face_index, 'uv': uv})
    path = args.out/'material-probe.glb'
    bpy.ops.export_scene.gltf(filepath=str(path), export_format='GLB', use_selection=True,
                              export_cameras=False, export_lights=False)
    report.update(glb=str(path), glbSha256=cap.sha256_file(path))
    assert cap.sha256_file(args.blend) == source_sha
    (args.out/'channel_input.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('R8-03_CHANNELS_OK', flush=True)
    if exit_process:
        os._exit(0)


if __name__ == '__main__':
    main()

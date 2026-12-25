"""Read-only mesh and material extraction under Blender, for offline UV measurements."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np


def get(collection, prop, shape, dtype):
    values = np.empty(shape, dtype=dtype)
    collection.foreach_get(prop, values.ravel())
    return values


def image_row(image):
    path = bpy.path.abspath(image.filepath, library=image.library)
    return {'name': image.name, 'size': list(image.size), 'channels': image.channels,
            'isFloat': image.is_float, 'colorspace': image.colorspace_settings.name,
            'source': image.source, 'filepath': image.filepath, 'resolvedPath': path,
            'packed': image.packed_file is not None, 'hasData': image.has_data,
            'externalMissing': image.source == 'FILE' and not Path(path).is_file(),
            'unresolved': image.source == 'FILE' and image.packed_file is None and not Path(path).is_file()}


def material_row(mat):
    if not mat:
        return None
    nodes, links = [], []
    if mat.use_nodes:
        for node in mat.node_tree.nodes:
            row = {'name': node.name, 'type': node.type}
            if node.type == 'TEX_IMAGE':
                row['image'] = node.image.name if node.image else None
            if node.type == 'UVMAP':
                row['uvMap'] = node.uv_map
            if node.type == 'BSDF_PRINCIPLED':
                row['baseColor'] = list(node.inputs['Base Color'].default_value)
            nodes.append(row)
        links = [[l.from_node.name, l.from_socket.name, l.to_node.name, l.to_socket.name]
                 for l in mat.node_tree.links]
    return {'name': mat.name, 'nodes': nodes, 'links': links}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('blend', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--chin', type=float)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    args.output.mkdir(parents=True, exist_ok=True)
    with args.blend.open('rb') as source:
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False, use_scripts=False)
    manifest = {'input': str(args.blend), 'sha256': digest, 'chinZ': args.chin,
                'blender': bpy.app.version_string, 'objects': [],
                'images': [image_row(i) for i in bpy.data.images],
                'materials': [material_row(m) for m in bpy.data.materials]}
    for ob in bpy.context.scene.objects:
        if ob.type != 'MESH':
            continue
        mesh = ob.data
        prefix = f'mesh{len(manifest["objects"]):02d}'
        count = len(mesh.polygons)
        sizes = get(mesh.polygons, 'loop_total', count, np.int32)
        if not np.all(sizes == 3):
            raise ValueError(f'{ob.name}: source is not all triangles')
        co = get(mesh.vertices, 'co', (len(mesh.vertices), 3), np.float32)
        matrix = np.array(ob.matrix_world, dtype=np.float32)
        world = co @ matrix[:3, :3].T + matrix[:3, 3]
        np.save(args.output / f'{prefix}_co.npy', world)
        np.save(args.output / f'{prefix}_verts.npy', get(mesh.loops, 'vertex_index', (count, 3), np.int32))
        np.save(args.output / f'{prefix}_edges.npy', get(mesh.loops, 'edge_index', (count, 3), np.int32))
        np.save(args.output / f'{prefix}_material.npy', get(mesh.polygons, 'material_index', count, np.int32))
        np.save(args.output / f'{prefix}_seams.npy', get(mesh.edges, 'use_seam', len(mesh.edges), np.bool_))
        layers = []
        for i, layer in enumerate(mesh.uv_layers):
            path = f'{prefix}_uv{i:02d}.npy'
            np.save(args.output / path, get(layer.uv, 'vector', (count, 3, 2), np.float32))
            layers.append({'name': layer.name, 'path': path, 'active': layer.active,
                           'activeRender': layer.active_render})
        entry = {'name': ob.name, 'prefix': prefix, 'vertices': len(world), 'faces': count,
                 'edges': len(mesh.edges), 'worldBounds': [world.min(axis=0).tolist(), world.max(axis=0).tolist()],
                 'worldMatrix': matrix.tolist(), 'hasCustomNormals': mesh.has_custom_normals,
                 'attributes': [{'name': a.name, 'domain': a.domain, 'type': a.data_type}
                                for a in mesh.attributes],
                 'materialSlots': [m.name if m else None for m in mesh.materials], 'uvLayers': layers}
        manifest['objects'].append(entry)
        print('DUMP', ob.name, count, layers, flush=True)
    (args.output / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()

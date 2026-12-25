"""Inspect the official Human Base Meshes bundle without modifying it."""
import argparse
import json
from pathlib import Path
import sys

import bpy


def face_count(mesh):
    counts = {3: 0, 4: 0, 'ngon': 0, 'tri_other': 0}
    for poly in mesh.polygons:
        n = len(poly.vertices)
        if n == 4:
            counts[4] += 1
        elif n == 3:
            counts[3] += 1
        elif n > 4:
            counts['ngon'] += 1
        else:
            counts['tri_other'] += 1
    return counts


def asset_meta(block):
    data = getattr(block, 'asset_data', None)
    if not data:
        return None
    result = {}
    for field in ('author', 'copyright', 'description', 'license'):
        try:
            result[field] = getattr(data, field)
        except Exception as error:
            result[field] = f'ERROR:{error}'
    result['tags'] = [tag.name for tag in data.tags]
    try:
        result['catalogId'] = data.catalog_id
    except Exception as error:
        result['catalogId'] = f'ERROR:{error}'
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = Path(args.out)
    report = {'blender': bpy.app.version_string, 'source': bpy.data.filepath,
              'objects': [], 'collections': [], 'materials': [], 'scenes': []}
    for obj in bpy.data.objects:
        item = {'name': obj.name, 'type': obj.type, 'asset': asset_meta(obj),
                'parent': obj.parent.name if obj.parent else None,
                'collections': [c.name for c in obj.users_collection],
                'modifiers': [{'name': m.name, 'type': m.type,
                               'levels': getattr(m, 'levels', None),
                               'renderLevels': getattr(m, 'render_levels', None),
                               'showViewport': m.show_viewport, 'showRender': m.show_render}
                              for m in getattr(obj, 'modifiers', [])],
                'vertexGroups': [g.name for g in getattr(obj, 'vertex_groups', [])],
                'dimensions': list(obj.dimensions),
                'hidden': obj.hide_get() if obj.name in bpy.context.view_layer.objects else None}
        if obj.type == 'MESH':
            mesh = obj.data
            counts = face_count(mesh)
            item.update({'mesh': mesh.name, 'meshAsset': asset_meta(mesh),
                         'vertices': len(mesh.vertices), 'edges': len(mesh.edges),
                         'polygons': len(mesh.polygons), 'faceTypes': counts,
                         'uvLayers': [uv.name for uv in mesh.uv_layers],
                         'materials': [s.material.name if s.material else None for s in obj.material_slots],
                         'shapeKeys': [k.name for k in mesh.shape_keys.key_blocks] if mesh.shape_keys else [],
                         'meshAttributes': [a.name for a in mesh.attributes]})
            if mesh.vertices:
                xs = [v.co.x for v in mesh.vertices]
                ys = [v.co.y for v in mesh.vertices]
                zs = [v.co.z for v in mesh.vertices]
                item['localBounds'] = [[min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]]
        report['objects'].append(item)
    for collection in bpy.data.collections:
        report['collections'].append({'name': collection.name, 'asset': asset_meta(collection),
                                     'objects': [o.name for o in collection.objects],
                                     'children': [c.name for c in collection.children]})
    for material in bpy.data.materials:
        if material.asset_data:
            report['materials'].append({'name': material.name, 'asset': asset_meta(material)})
    for scene in bpy.data.scenes:
        report['scenes'].append({'name': scene.name, 'objects': [o.name for o in scene.objects]})
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('TEMPLATE_LIST objects=%d collections=%d' % (len(report['objects']), len(report['collections'])), flush=True)


if __name__ == '__main__':
    main()

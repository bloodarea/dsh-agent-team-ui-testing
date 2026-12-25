"""Quick test: can we append a Tripo material (and its packed 4K images) from another .blend?

Usage: blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_mat_append_test.py -- <body.blend> <head.blend>
"""
import sys

import bpy

body, head = sys.argv[sys.argv.index("--") + 1:][:2]
bpy.ops.wm.open_mainfile(filepath=body, load_ui=False, use_scripts=False)
print("BEFORE materials", [m.name for m in bpy.data.materials], "images", [i.name for i in bpy.data.images])
with bpy.data.libraries.load(head, link=False) as (src, dst):
    dst.materials = list(src.materials)
print("AFTER materials", [m.name for m in bpy.data.materials], "images", [i.name for i in bpy.data.images])
for m in bpy.data.materials:
    nodes = [(n.type, getattr(getattr(n, 'image', None), 'name', None), getattr(getattr(n, 'image', None), 'packed_file', None) is not None) for n in m.node_tree.nodes] if m.use_nodes else []
    print("MAT", m.name, nodes)
for im in bpy.data.images:
    print("IMG", im.name, list(im.size), im.packed_file is not None, im.filepath)
sys.stdout.flush()

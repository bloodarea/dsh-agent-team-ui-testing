"""R5 target inspection: painted GLB stats + 5 fixed views x 3 render modes.

Run:
  blender -b --factory-startup --python-exit-code 1 --python inspect_painted_target.py -- \
      --glb <painted glb> --target realistic|anime --out tests/acceptance/runs/v9-r5-target-inspect-v1
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
from mathutils import Vector

MODES = ('textured', 'gray', 'basecolor')
VIEWS = ('front', '45deg', 'side', 'back', 'face_closeup')


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def components(mesh):
    n = len(mesh.vertices)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for e in mesh.edges:
        a, b = find(e.vertices[0]), find(e.vertices[1])
        if a != b:
            parent[a] = b
    return len({find(i) for i in range(n)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--glb', type=Path, required=True)
    ap.add_argument('--target', required=True)
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve() / opt.target
    out.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(opt.glb.resolve()))
    scene = bpy.context.scene
    meshes = [o for o in scene.objects if o.type == 'MESH']

    # -------- stats --------
    verts = sum(len(o.data.vertices) for o in meshes)
    faces = sum(len(o.data.polygons) for o in meshes)
    uv = [{'object': o.name, 'uvLayers': [u.name for u in o.data.uv_layers]} for o in meshes]
    images = [{'name': i.name, 'size': list(i.size), 'channels': i.channels} for i in bpy.data.images]
    mats = []
    for m in bpy.data.materials:
        node_types = sorted({n.type for n in m.node_tree.nodes}) if m.use_nodes else []
        mats.append({'name': m.name, 'nodes': node_types})
    smooth = sum(1 for o in meshes for p in o.data.polygons if p.use_smooth)
    comps = sum(components(o.data) for o in meshes)
    normals = {'hasCustomNormals': [getattr(o.data, 'has_custom_normals', None) for o in meshes],
               'smoothPolygons': smooth, 'polygons': faces}
    # bounds
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for o in meshes:
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            lo.x, lo.y, lo.z = min(lo.x, w.x), min(lo.y, w.y), min(lo.z, w.z)
            hi.x, hi.y, hi.z = max(hi.x, w.x), max(hi.y, w.y), max(hi.z, w.z)
    cx, cy, cz = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z) / 2
    H = hi.z - lo.z

    stats = {'target': opt.target, 'glb': str(opt.glb), 'blender': bpy.app.version_string,
             'meshObjects': len(meshes), 'vertices': verts, 'faces': faces,
             'uv': uv, 'images': images, 'materials': mats, 'normals': normals,
             'connectedComponents': comps, 'bounds': [round(v, 4) for v in (*lo, *hi)]}

    # -------- render setup --------
    scene.render.engine = next(e for e in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE')
                               if e in [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items])
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    try:
        scene.eevee.taa_render_samples = 16
    except AttributeError:
        pass
    scene.view_settings.view_transform = 'AgX'

    # world
    if scene.world is None:
        scene.world = bpy.data.worlds.new('InspectWorld')
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    if bg:
        bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1)
        bg.inputs[1].default_value = 1.0

    # lights: 3 studio area lights scaled by height
    k = H / 1.68
    for role, pos, energy in [
            ('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
            ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
            ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        d = bpy.data.lights.new('Inspect.' + role, 'AREA')
        d.energy, d.size = energy, 2.0 * k
        o = bpy.data.objects.new('Inspect.' + role, d)
        scene.collection.objects.link(o)
        o.location = (cx + pos[0], cy + pos[1], pos[2] + (cz - 0.84 * k))
        look_at(o, (cx, cy, cz + H * 0.05))

    cam_d = bpy.data.cameras.new('InspectCam')
    cam = bpy.data.objects.new('InspectCam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_d.type = 'ORTHO'

    def set_view(view):
        if view == 'face_closeup':
            cz2 = hi.z - H * 0.10
            cam_d.ortho_scale = H * 0.30
            cam.location = (cx, cy - 4, cz2)
            look_at(cam, (cx, cy, cz2))
            return
        az = {'front': 0, '45deg': 45, 'side': 90, 'back': 180}[view]
        rad = az * 3.141592653589793 / 180
        cam_d.ortho_scale = H * 1.08
        cam.location = (cx + 4 * __import__('math').sin(rad), cy - 4 * __import__('math').cos(rad), cz)
        look_at(cam, (cx, cy, cz))

    # -------- version materials --------
    original = {}
    for o in meshes:
        original[o.name] = [m for m in o.data.materials]

    def restore():
        for o in meshes:
            o.data.materials.clear()
            for m in original[o.name]:
                o.data.materials.append(m)

    gray = bpy.data.materials.new('InspectGray')
    gray.use_nodes = True
    bs = next(n for n in gray.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bs.inputs['Base Color'].default_value = (0.55, 0.55, 0.55, 1)
    bs.inputs['Roughness'].default_value = 0.6

    def to_gray():
        for o in meshes:
            o.data.materials.clear()
            o.data.materials.append(gray)

    def to_basecolor():
        for o in meshes:
            src = None
            for m in original[o.name]:
                if m is None:
                    continue
                for n in m.node_tree.nodes:
                    if n.type == 'TEX_IMAGE' and n.image is not None:
                        src = n.image
                        break
                if src:
                    break
            m2 = bpy.data.materials.new('BaseColor_' + o.name)
            m2.use_nodes = True
            nt = m2.node_tree
            nt.nodes.clear()
            o2 = nt.nodes.new('ShaderNodeOutputMaterial')
            em = nt.nodes.new('ShaderNodeEmission')
            em.inputs['Strength'].default_value = 1.0
            if src is not None:
                t = nt.nodes.new('ShaderNodeTexImage')
                t.image = src
                nt.links.new(t.outputs['Color'], em.inputs['Color'])
            else:
                em.inputs['Color'].default_value = (0.6, 0.6, 0.6, 1)
            nt.links.new(em.outputs['Emission'], o2.inputs['Surface'])
            o.data.materials.clear()
            o.data.materials.append(m2)

    renders = {}
    for mode in MODES:
        if mode == 'textured':
            restore()
        elif mode == 'gray':
            to_gray()
        else:
            to_basecolor()
        renders[mode] = {}
        for view in VIEWS:
            set_view(view)
            fp = out / f'{view}_{mode}.png'
            scene.render.filepath = str(fp)
            bpy.ops.render.render(write_still=True)
            renders[mode][view] = fp.name

    stats['renders'] = renders
    (out / 'stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding='utf-8')
    print('TARGET_INSPECT_OK', opt.target, len(meshes), verts, faces, len(images), comps)


if __name__ == '__main__':
    main()

"""Build a textured R2 head/shoulder study from a generated white mesh.

Inputs are the multi-view RGBA reference crops and a Hunyuan3D-2mv white.glb.
The mesh receives a per-view planar material projection (front / side / back)
chosen by face normal; back-facing faces never sample the front image. The
script renders four same-rig views: front, 45 degree, side and close-up.

Run:
  blender -b --factory-startup --python build_headshot.py -- \
      --target realistic --glb WHITE_GLB --inputs REF_INPUT_DIR --out OUT_DIR
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import headshot_project as hp


def clear_scene():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights, bpy.data.images):
        for block in list(blocks):
            if block.users == 0:
                blocks.remove(block)


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def clean_mesh_components(obj, min_fraction=0.004):
    """Drop small disconnected fragments left by multi-view generation."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    total = len(bm.faces)
    visited = set()
    keep_faces = set()
    for f in bm.faces:
        if f.index in visited:
            continue
        stack = [f]
        comp = []
        visited.add(f.index)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        stack.append(nf)
        if hp.should_keep_component(len(comp), total, min_fraction):
            keep_faces.update(x.index for x in comp)
    drop = [f for f in bm.faces if f.index not in keep_faces]
    for f in drop:
        bm.faces.remove(f)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return {'totalFaces': total, 'keptFaces': len(keep_faces), 'droppedFaces': len(drop),
            'droppedComponentsThreshold': max(16, total * min_fraction)}


def image_bbox(path):
    """Alpha bbox as fractions (x0,y0,x1,y1) with top-left pixel origin."""
    img = bpy.data.images.load(str(path), check_existing=True)
    w, h = img.size
    px = list(img.pixels[:])
    xs, ys = [], []
    for y in range(h):
        row = (h - 1 - y) * w * 4
        for x in range(w):
            if px[row + x * 4 + 3] > 0.08:
                xs.append(x); ys.append(y)
    if not xs:
        return (0.0, 0.0, 1.0, 1.0)
    return (min(xs) / w, min(ys) / h, (max(xs) + 1) / w, (max(ys) + 1) / h)


def make_view_material(name, image):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    bsdf = nodes.get('Principled BSDF')
    tex = nodes.new('ShaderNodeTexImage')
    tex.image = image
    tex.extension = 'EXTEND'
    links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    links.new(tex.outputs['Color'], bsdf.inputs['Emission Color'])
    bsdf.inputs['Emission Strength'].default_value = 0.06
    bsdf.inputs['Roughness'].default_value = 0.62
    return m


def extend_colors(arr, iters=96):
    """Fill transparent pixels with neighboring foreground RGB (edge extend)."""
    return hp.extend_colors(arr, iters)


def project_multiview(obj, inputs, target, log=None):
    import numpy as np
    mesh = obj.data
    bpy.context.view_layer.update()
    mw = obj.matrix_world
    co = [mw @ v.co for v in mesh.vertices]
    minx, maxx = min(c.x for c in co), max(c.x for c in co)
    miny, maxy = min(c.y for c in co), max(c.y for c in co)
    minz, maxz = min(c.z for c in co), max(c.z for c in co)
    # The generated mesh is in glTF Y-up converted by the importer to Z-up.
    files = {'front': inputs / 'front.png', 'side': inputs / 'side.png', 'back': inputs / 'back.png'}
    imgs = {k: bpy.data.images.load(str(p), check_existing=True) for k, p in files.items()}
    boxes = {k: image_bbox(p) for k, p in files.items()}
    arrays = {}
    ext_images = {}
    for k, img in imgs.items():
        w, h = img.size
        arr = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)[::-1]  # top-left origin
        arrays[k] = extend_colors(arr)
        rgba = np.concatenate([arrays[k], np.ones((h, w, 1), dtype=np.float32)], axis=2)[::-1]
        eimg = bpy.data.images.new(f'Headshot.{target}.{k}.ext', width=w, height=h, alpha=False)
        eimg.pixels.foreach_set(rgba.ravel())
        ext_images[k] = eimg
    mats = {k: make_view_material(f'Headshot.{target}.{k}', ext_images[k]) for k in files}
    mesh.materials.clear()
    for k in ('front', 'side', 'back'):
        mesh.materials.append(mats[k])
    if 'UVHead' not in mesh.uv_layers:
        mesh.uv_layers.new(name='UVHead')
    uv = mesh.uv_layers['UVHead']
    counts = {'front': 0, 'side': 0, 'back': 0}
    head_floor = minz + 0.45 * (maxz - minz)
    for poly in mesh.polygons:
        n = poly.normal
        zmid = sum((mw @ mesh.vertices[mesh.loops[li].vertex_index].co).z for li in poly.loop_indices) / len(poly.loop_indices)
        view = hp.view_for_normal(n.x, n.y, zmid, head_floor)
        poly.material_index = {'front': 0, 'side': 1, 'back': 2}[view]
        counts[view] += 1
        bx0, by0, bx1, by1 = boxes[view]
        for li in poly.loop_indices:
            co = mw @ mesh.vertices[mesh.loops[li].vertex_index].co
            fx = (co.x - minx) / max(1e-6, maxx - minx)
            fz = (co.z - minz) / max(1e-6, maxz - minz)
            fy = (co.y - miny) / max(1e-6, maxy - miny)
            if view == 'front':
                fu = fx
            elif view == 'back':
                fu = 1.0 - fx
            else:
                fu = fy if n.x >= 0 else 1.0 - fy
            u = bx0 + fu * (bx1 - bx0)
            vv = 1.0 - (by0 + (1.0 - fz) * (by1 - by0))
            uv.data[li].uv = (max(0.0, min(1.0, u)), max(0.0, min(1.0, vv)))
    if log is not None:
        log['projection'] = {'facesByView': counts, 'bounds': [minx, miny, minz, maxx, maxy, maxz]}
    return {'counts': counts, 'bounds': (minx, miny, minz, maxx, maxy, maxz)}


def setup_render(scene, size=(720, 1080)):
    scene.render.engine = next(e for e in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE') if e in
                               [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items])
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.film_transparent = True
    try:
        scene.eevee.taa_render_samples = 48
    except AttributeError:
        pass
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    scene.world = bpy.data.worlds.new('World')
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    bg.inputs[0].default_value = (0.32, 0.34, 0.38, 1.0)
    bg.inputs[1].default_value = 0.55


def add_lights(center_z):
    for role, pos, energy, size in [
        ('Key', (-2.2, -3.6, 2.9), 280, 2.0),
        ('Fill', (2.4, -3.2, 2.1), 140, 2.5),
        ('Rim', (0.4, 2.6, 3.0), 200, 1.6),
    ]:
        data = bpy.data.lights.new('Studio.' + role, 'AREA')
        data.energy, data.size = energy, size
        data.color = (1, .95, .9) if role == 'Key' else (.9, .95, 1)
        light = bpy.data.objects.new('Studio.' + role, data)
        bpy.context.scene.collection.objects.link(light)
        light.location = pos
        look_at(light, (0, 0, center_z))


def render_views(out, bounds):
    minx, miny, minz, maxx, maxy, maxz = bounds
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    cz = (minz + maxz) / 2
    height = maxz - minz
    width = max(maxx - minx, maxy - miny)
    scene = bpy.context.scene
    setup_render(scene)
    add_lights(cz)
    cam_data = bpy.data.cameras.new('HeadshotCamera')
    cam = bpy.data.objects.new('HeadshotCamera', cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_data.type = 'ORTHO'
    views = {
        'front': ((cx, cy - 5, cz), (cx, cy, cz), max(height * 1.12, width * 1.12)),
        'view45': ((cx + 5 * math.sin(math.radians(45)), cy - 5 * math.cos(math.radians(45)), cz),
                   (cx, cy, cz), max(height * 1.12, width * 1.12)),
        'side': ((cx + 5, cy, cz), (cx, cy, cz), max(height * 1.12, width * 1.12)),
        # close-up uses the same camera direction as front, only tighter framing
        'closeup': ((cx, cy - 5, cz + height * 0.16), (cx, cy, cz + height * 0.16), height * 0.62),
    }
    for name, (loc, at, ortho) in views.items():
        cam.location = loc
        look_at(cam, at)
        cam_data.ortho_scale = ortho
        scene.render.filepath = str(out / (name + '.png'))
        bpy.ops.render.render(write_still=True)


def main():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument('--target', choices=['realistic', 'anime'], required=True)
    p.add_argument('--glb', type=Path, required=True)
    p.add_argument('--inputs', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    opt = p.parse_args(args)
    def abs_path(p):
        p = Path(p)
        return (p if p.is_absolute() else (ROOT / p)).resolve()
    opt.glb = abs_path(opt.glb)
    opt.inputs = abs_path(opt.inputs)
    out = abs_path(opt.out); out.mkdir(parents=True, exist_ok=False)
    clear_scene()
    bpy.ops.import_scene.gltf(filepath=str(opt.glb.resolve()))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    if not meshes:
        raise SystemExit('no imported mesh')
    # Join generated pieces if the importer created several.
    if len(meshes) > 1:
        bpy.ops.object.select_all(action='DESELECT')
        for o in meshes:
            o.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.object.join()
        meshes = [bpy.context.view_layer.objects.active]
    obj = meshes[0]
    obj.name = 'HeadshotMesh'
    cleanup = clean_mesh_components(obj)
    for poly in obj.data.polygons:
        poly.use_smooth = True
    # Normalize height to 0.62 m (head+shoulders study, not final scale).
    bpy.context.view_layer.update()
    bbox = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    zmin = min(v.z for v in bbox); zmax = max(v.z for v in bbox)
    current_h = zmax - zmin
    s = 0.62 / current_h
    obj.scale = tuple(c * s for c in obj.scale)
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    bpy.context.view_layer.update()
    log = {'target': opt.target, 'glb': str(opt.glb), 'normalizedHeightM': 0.62,
           'cleanup': cleanup}
    project_multiview(obj, opt.inputs, opt.target, log)
    bbox = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    bounds = (min(v.x for v in bbox), min(v.y for v in bbox), min(v.z for v in bbox),
              max(v.x for v in bbox), max(v.y for v in bbox), max(v.z for v in bbox))
    render_views(out, bounds)
    log.update({'vertices': len(obj.data.vertices), 'polygons': len(obj.data.polygons),
                'materials': [m.name for m in obj.data.materials],
                'blender': bpy.app.version_string, 'stage': 'candidate',
                'visualStatus': 'unverified', 'userStatus': 'not-accepted',
                'scriptSha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
    (out / 'build.json').write_text(json.dumps(log, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    bpy.ops.wm.save_as_mainfile(filepath=str(out / 'candidate.blend'))
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.export_scene.gltf(filepath=str(out / 'candidate.glb'), export_format='GLB', use_selection=True,
                              export_apply=True, export_yup=True)
    print('V9_HEADSHOT_OK', opt.target, out)


if __name__ == '__main__':
    main()

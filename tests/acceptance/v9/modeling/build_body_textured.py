"""Render a PaintPBR-textured full-body study in Blender (R3)."""
import argparse, hashlib, json, math, sys
from pathlib import Path
sys.dont_write_bytecode = True
import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import body_fit as bf


def clear_scene():
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
    for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights, bpy.data.images):
        for b in list(blocks):
            if b.users == 0:
                blocks.remove(b)


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--target', choices=['realistic', 'anime'], required=True)
    ap.add_argument('--glb', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
    out = (ROOT / a.out).resolve() if not Path(a.out).is_absolute() else Path(a.out)
    out.mkdir(parents=True, exist_ok=False)
    glb = (ROOT / a.glb).resolve() if not Path(a.glb).is_absolute() else Path(a.glb)
    clear_scene()
    bpy.ops.import_scene.gltf(filepath=str(glb))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    if len(meshes) > 1:
        bpy.ops.object.select_all(action='DESELECT')
        for o in meshes: o.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.object.join()
        meshes = [bpy.context.view_layer.objects.active]
    obj = meshes[0]; obj.name = 'BodyTextured'
    bpy.context.view_layer.update()
    bb = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    zmin, zmax = min(v.z for v in bb), max(v.z for v in bb)
    h = zmax - zmin
    target_h = 1.68 if a.target == 'realistic' else 1.52
    s = bf.scale_to_height(h, target_h)
    obj.scale = tuple(c * s for c in obj.scale)
    bpy.context.view_layer.update()
    bb = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    cx, cy = (min(v.x for v in bb) + max(v.x for v in bb)) / 2, (min(v.y for v in bb) + max(v.y for v in bb)) / 2
    obj.location.x -= cx; obj.location.y -= cy; obj.location.z -= min(v.z for v in bb)
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action='DESELECT'); obj.select_set(True); bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    bpy.context.view_layer.update()
    bb = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    bounds = (min(v.x for v in bb), min(v.y for v in bb), min(v.z for v in bb),
              max(v.x for v in bb), max(v.y for v in bb), max(v.z for v in bb))
    scene = bpy.context.scene
    scene.render.engine = next(e for e in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE') if e in
                               [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items])
    scene.render.resolution_x, scene.render.resolution_y = 720, 1080
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'; scene.render.image_settings.color_mode = 'RGBA'
    scene.render.film_transparent = True
    try: scene.eevee.taa_render_samples = 48
    except AttributeError: pass
    scene.view_settings.view_transform = 'Standard'; scene.view_settings.look = 'None'
    scene.world = bpy.data.worlds.new('World'); scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background'); bg.inputs[0].default_value = (0.32, 0.34, 0.38, 1); bg.inputs[1].default_value = 0.55
    cx = (bounds[0] + bounds[3]) / 2; cy = (bounds[1] + bounds[4]) / 2; cz = (bounds[2] + bounds[5]) / 2
    for role, pos, energy, size in [('Key', (-2.5, -4, 3.4), 320, 2.0), ('Fill', (2.6, -3.5, 2.4), 160, 2.5), ('Rim', (0.5, 2.7, 3.4), 220, 1.6)]:
        d = bpy.data.lights.new('Studio.' + role, 'AREA'); d.energy, d.size = energy, size
        d.color = (1, .95, .9) if role == 'Key' else (.9, .95, 1)
        o = bpy.data.objects.new('Studio.' + role, d); scene.collection.objects.link(o); o.location = pos; look_at(o, (cx, cy, cz))
    camd = bpy.data.cameras.new('BodyCamera'); cam = bpy.data.objects.new('BodyCamera', camd); scene.collection.objects.link(cam); scene.camera = cam
    camd.type = 'ORTHO'; camd.ortho_scale = max(bounds[5] - bounds[2], bounds[3] - bounds[0]) * 1.12
    views = {'front': ((cx, cy - 6, cz), (cx, cy, cz)),
             'view45': ((cx + 6 * math.sin(math.radians(45)), cy - 6 * math.cos(math.radians(45)), cz), (cx, cy, cz)),
             'side': ((cx + 6, cy, cz), (cx, cy, cz)),
             'back': ((cx, cy + 6, cz), (cx, cy, cz))}
    for name, (loc, at) in views.items():
        cam.location = loc; look_at(cam, at); scene.render.filepath = str(out / (name + '.png'))
        bpy.ops.render.render(write_still=True)
    # head/shoulder closeup
    cam.location = (cx, cy - 6, bounds[5] - (bounds[5] - bounds[2]) * 0.16)
    look_at(cam, (cx, cy, bounds[5] - (bounds[5] - bounds[2]) * 0.16))
    camd.ortho_scale = (bounds[5] - bounds[2]) * 0.30
    scene.render.filepath = str(out / 'closeup.png'); bpy.ops.render.render(write_still=True)
    info = {'target': a.target, 'glb': str(glb), 'normalizedHeightM': target_h, 'vertices': len(obj.data.vertices),
            'polygons': len(obj.data.polygons), 'materials': [m.name for m in obj.data.materials],
            'bounds': list(bounds), 'blender': bpy.app.version_string,
            'scriptSha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'stage': 'candidate', 'visualStatus': 'unverified', 'userStatus': 'not-accepted'}
    (out / 'build.json').write_text(json.dumps(info, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    bpy.ops.wm.save_as_mainfile(filepath=str(out / 'candidate.blend'))
    print('V9_BODY_OK', a.target, out, flush=True)


if __name__ == '__main__':
    main()

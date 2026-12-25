"""Background Blender pilot for the frozen procedural and hybrid controls."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
import json
import random
import hashlib
import math
import bpy
import bmesh
from mathutils import Vector, Matrix

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_character import ROOT, clear_scene, kit, mat, assign, ring, loft, beam, ellipsoid, look_at
OUT = ROOT / 'tests/acceptance/evidence/v9/arms/bust'
RUNS = ROOT / 'tests/acceptance/runs'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def base(hybrid):
    kit.character.humanoid_blockout(height=1.68, proportions={'heads':7.3,'shoulder_width':.185},name='Bust')
    material = mat('Skin' if hybrid else 'Clay', '#dfb19c' if hybrid else '#bfb4a7')
    for obj in list(bpy.context.scene.objects):
        if obj.type != 'MESH':
            continue
        if not any(key in obj.name for key in ['.Head','.Neck','.UpperArm','.Joint.shoulder','.Torso']):
            bpy.data.objects.remove(obj,do_unlink=True)
            continue
        world = obj.matrix_world.copy()
        obj.parent = None
        if '.UpperArm' in obj.name:
            side = 1 if obj.name.endswith('.L') else -1
            pivot = Vector((side*.185*1.68/2,0,1.68-1.68/7.3*1.15-1.68*.035))
            world = Matrix.Translation(pivot) @ Matrix.Rotation(side*math.radians(82),4,'Y') @ Matrix.Translation(-pivot) @ world
        obj.data.transform(Matrix.Translation((0,0,-1.19)) @ world)
        obj.matrix_world = Matrix.Identity(4)
        if min(v.co.z for v in obj.data.vertices)<0:
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            bmesh.ops.bisect_plane(bm,geom=bm.verts[:]+bm.edges[:]+bm.faces[:],plane_co=(0,0,0),plane_no=(0,0,1),clear_inner=True)
            bmesh.ops.holes_fill(bm,edges=[e for e in bm.edges if e.is_boundary])
            bm.to_mesh(obj.data)
            bm.free()
        assign(obj,material)
    for obj in list(bpy.context.scene.objects):
        if obj.type == 'EMPTY':
            bpy.data.objects.remove(obj,do_unlink=True)


def details():
    hair, streak, dark, cream, knit = [mat(k,c) for k,c in [('Hair','#513a31'),('Streak','#e9ded6'),('Frame','#302329'),('Cotton','#f3eee9'),('Knit','#7a3947')]]
    lip = mat('Lip','#af5753')
    for obj in bpy.context.scene.objects:
        if 'Torso' in obj.name or 'UpperArm' in obj.name or 'Joint' in obj.name:
            assign(obj,knit)
    loft('Shirt',[ring(z,w,d,cy=y) for z,w,d,y in [(0,.072,.034,-.101),(.155,.09,.035,-.084),(.205,.051,.046,-.032)]],cream)
    loft('HairBack',[ring(z,w,d,cy=y) for z,w,d,y in [(.04,.039,.016,.121),(.12,.11,.054,.12),(.30,.105,.064,.078),(.40,.103,.079,.041),(.465,.078,.07,.02),(.492,.02,.024,.01)]],hair)
    ellipsoid('Fringe',(0,-.045,.438),(.093,.065,.059),hair)
    for side in [-1,1]:
        x = side*.037
        ellipsoid('Eye',(x,-.095,.355),(.019,.006,.009),cream)
        ellipsoid('Iris',(x,-.101,.355),(.008,.003,.008),dark)
        ellipsoid('Brow',(x,-.099,.374),(.024,.004,.003),hair)
        frame = kit.geo.make_torus(.029,.0028,48,10,name='Rim',location=(x,-.115,.351))
        frame.rotation_euler.x=math.pi/2
        frame.scale.x=1.15
        assign(frame,dark)
        beam('Temple',(2*x,-.114,.358),(side*.099,0,.353),.0028,dark)
        beam('Collar',(0,-.114,.155),(side*.04,-.067,.21),.013,cream)
        loft('Locks',[ring(z,.021,d,cx=side*w,cy=y) for z,w,d,y in [(.116,.067,.009,-.138),(.19,.094,.025,-.11),(.31,.087,.045,-.05),(.415,.083,.052,-.036),(.48,.047,.018,-.027)]],hair)
    beam('Bridge',(-.009,-.115,.355),(.009,-.115,.355),.003,dark)
    ellipsoid('Nose',(0,-.103,.333),(.008,.01,.014),bpy.data.materials['Skin'])
    ellipsoid('Lip',(0,-.092,.317),(.017,.004,.003),lip)
    loft('Silver',[ring(z,.014,.011,cx=w,cy=y) for z,w,y in [(.249,.088,-.095),(.32,.079,-.092),(.395,.071,-.098),(.455,.056,-.094),(.489,.024,-.044)]],streak)


def main():
    arm = sys.argv[-1]
    doc = OUT / 'preregistration.json'
    digest = sha(doc)
    assert digest == '21396303ea43b5c4c87b129de90c253121a99965e53425a7796eae73873005a8'
    cfg = json.loads(doc.read_text())
    assert sha(ROOT / cfg['source']) == cfg['sha256']
    for key, ref in cfg['reference'].items():
        assert sha(OUT/'refs'/(key+'.png')) == ref['sha256']
    out = RUNS / {'A':'v9-arm-A-blockout','B':'v9-arm-B-ai','C':'v9-arm-C-hybrid'}[arm]
    out.mkdir(exist_ok=arm == 'B')
    random.seed(cfg['seed'])
    clear_scene()
    if arm == 'B':
        bpy.ops.import_scene.gltf(filepath=str(RUNS/'v9-arm-B-ai/white.glb'))
        meshes=[o for o in bpy.context.scene.objects if o.type=='MESH']
        if not meshes: raise ValueError('B arm GLB contains no meshes')
        for obj in meshes:
            obj.rotation_euler.x=math.pi/2
            bpy.context.view_layer.update()
            verts=[obj.matrix_world@v.co for v in obj.data.vertices]
            height=max(v.z for v in verts)-min(v.z for v in verts)
            scale=.49/height
            obj.scale=(scale,)*3
            bpy.context.view_layer.update()
            verts=[obj.matrix_world@v.co for v in obj.data.vertices]
            center=(min(v.z for v in verts)+max(v.z for v in verts))/2
            obj.location.z-=center
            mod=obj.modifiers.new('Frozen decimate ratio 0.25','DECIMATE')
            mod.ratio=.25
            bpy.context.view_layer.objects.active=obj
            bpy.ops.object.modifier_apply(modifier=mod.name)
            uv=obj.data.uv_layers.new(name='ProjectedFront')
            bounds=obj.data.vertices
            xs=[v.co.x for v in bounds]; zs=[v.co.z for v in bounds]
            span=max(max(xs)-min(xs),max(zs)-min(zs),1e-6)
            uv_by_vertex=[((v.co.x-(min(xs)+max(xs))/2)/span+.5,
                           (v.co.z-(min(zs)+max(zs))/2)/span+.5) for v in bounds]
            for poly in obj.data.polygons:
                for li in poly.loop_indices:
                    uv.data[li].uv=uv_by_vertex[obj.data.loops[li].vertex_index]
            image=bpy.data.images.load(str(OUT/'refs/front.png'),check_existing=True)
            image.pack()
            material=bpy.data.materials.new('ProjectedFront'); material.use_nodes=True
            nodes=material.node_tree.nodes; tex=nodes.new('ShaderNodeTexImage'); tex.image=image
            material.node_tree.links.new(tex.outputs['Color'],nodes.get('Principled BSDF').inputs['Base Color'])
            obj.data.materials.clear(); obj.data.materials.append(material)
    else:
        base(arm=='C')
    if arm=='C':
        details()
    scene=bpy.context.scene
    scene.frame_set(cfg['frame'])
    scene.render.engine=cfg['engine']
    scene.render.resolution_x,scene.render.resolution_y=cfg['resolution']
    scene.render.resolution_percentage=100
    scene.render.film_transparent=True
    scene.render.image_settings.file_format='PNG'
    scene.render.image_settings.color_mode='RGBA'
    scene.eevee.taa_render_samples=cfg['samples']
    scene.view_settings.view_transform=cfg['color']
    world=cfg['worldRGBStrength']
    kit.lookdev.clean_world_bg(color=tuple(world[:3]),strength=world[3])
    view=cfg['camera']
    for x,y,z,watts,size in cfg['areaLightsXYZWattsSize']:
        bpy.ops.object.light_add(type='AREA',location=(x,y,z))
        obj=bpy.context.object
        obj.data.energy,obj.data.size=watts,size
        look_at(obj,view['lookAt'])
    bpy.ops.object.camera_add()
    scene.camera=cam=bpy.context.object
    cam.data.type=view['type']
    cam.data.ortho_scale=view['scale']
    bpy.context.view_layer.update()
    pts=[o.matrix_world@v.co for o in scene.objects if o.type=='MESH' for v in o.data.vertices]
    dims=[max(axis)-min(axis) for axis in zip(*pts)]
    report=dict(arm=arm,preregistrationSha256=digest,creatorSha256=sha(Path(__file__)),dimensions=dims,vertices=len(pts),engine=scene.render.engine,samples=scene.eevee.taa_render_samples,views={})
    for name,location in view['views'].items():
        cam.location=location
        look_at(cam,view['lookAt'])
        dest=out/(name+'.png')
        scene.render.filepath=str(dest)
        if name=='front' and arm!='B':
            bpy.ops.wm.save_as_mainfile(filepath=str(out/'study.blend'))
        bpy.ops.render.render(write_still=True)
        report['views'][name]={'location':list(cam.location),'rotation':list(cam.rotation_euler),'sha256':sha(dest)}
    (out/'build.json').write_text(json.dumps(report,indent=2),encoding='utf8')


main()

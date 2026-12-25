"""K-03 diagnostic isolation renders: skin only, normal on/off, neutral clay."""
import argparse, hashlib, json, os
from pathlib import Path
import sys

import bpy, math
import numpy as np
from mathutils import Vector

ROOT=Path(__file__).resolve().parents[4]
RIG=ROOT/'tests/acceptance/evidence/v9/r7/r7-04/assembled/realistic/manifest.json'
CENTER=Vector((.06,.003,.403)); ORTHO=.095; RES=1024


def sha(p):
    with open(p,'rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def look_at(obj,target): obj.rotation_euler=(target-obj.location).to_track_quat('-Z','Y').to_euler()


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('blend',type=Path); ap.add_argument('out',type=Path)
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:]); a.out.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(a.blend),load_ui=False,use_scripts=False)
    scene=bpy.context.scene; rig=json.loads(RIG.read_text(encoding='utf-8'))
    for ob in list(bpy.data.objects):
        if ob.type in ('LIGHT','CAMERA'): bpy.data.objects.remove(ob,do_unlink=True)
    for ob in bpy.data.objects:
        if ob.type=='MESH': ob.hide_render = ob.name!='SKIN'
    scene.render.engine='BLENDER_EEVEE'; scene.render.resolution_x=scene.render.resolution_y=RES
    scene.render.resolution_percentage=100; scene.render.threads_mode='FIXED'; scene.render.threads=2
    scene.render.film_transparent=False; scene.eevee.taa_render_samples=24
    scene.render.image_settings.file_format='PNG'; scene.render.image_settings.color_mode='RGB'
    scene.view_settings.view_transform='AgX'; scene.view_settings.look='None'; scene.view_settings.exposure=0; scene.view_settings.gamma=1
    if scene.world is None: scene.world=bpy.data.worlds.new('K03 World')
    scene.world.use_nodes=True; bg=next(n for n in scene.world.node_tree.nodes if n.type=='BACKGROUND')
    bg.inputs['Color'].default_value=rig['render']['world_background_rgba']; bg.inputs['Strength'].default_value=rig['render']['world_strength']
    for spec in rig['lights']['lamps']:
        data=bpy.data.lights.new('K03 '+spec['role'],'SUN'); data.energy=spec['irradiance_w_m2']; data.angle=spec['angle_rad']; data.color=spec['color_rgb']
        light=bpy.data.objects.new(data.name,data); scene.collection.objects.link(light); light.location=spec['location']; look_at(light,Vector(spec['target']))
    c=bpy.data.cameras.new('K03 Camera'); c.type='ORTHO'; c.ortho_scale=ORTHO; c.clip_start=.001; c.clip_end=100
    cam=bpy.data.objects.new(c.name,c); scene.collection.objects.link(cam); scene.camera=cam
    cam.location=CENTER+Vector((.5,0,0)); look_at(cam,CENTER)
    skin=bpy.data.objects['SKIN']
    G=bpy.data.objects.get('GLASSES'); 
    if G: G.hide_render=True
    report={'source':str(a.blend),'sourceSha256':sha(a.blend),'rig':str(RIG),'rigSha256':sha(RIG),'shots':[]}
    def shot(name):
        path=a.out/(name+'.png'); scene.render.filepath=str(path); bpy.ops.render.render(write_still=True)
        report['shots'].append({'name':name,'path':str(path),'sha256':sha(path),'cameraMatrix':np.array(cam.matrix_world).tolist(),'samples':scene.eevee.taa_render_samples})
        print('K03_SHOT',name,sha(path),flush=True)
    shot('normal_on_skinisolated')
    # normal off: remove all links into Principled Normal sockets for SKIN materials
    unc=[]
    for slot in skin.material_slots:
        m=slot.material
        if not m or not m.node_tree: continue
        for n in m.node_tree.nodes:
            if n.type=='BSDF_PRINCIPLED':
                nm=n.inputs.get('Normal')
                if nm is not None and nm.is_linked:
                    for l in list(nm.links): unc.append([m.name,n.name,l.from_node.name,l.from_socket.name]); m.node_tree.links.remove(l)
    report['normalLinksDisconnected']=unc
    shot('normal_off_skinisolated')
    # clay: one neutral Principled material on all SKIN slots; no maps/normal
    clay=bpy.data.materials.new('K03_NeutralClay'); clay.use_nodes=True
    pn=next(n for n in clay.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    pn.inputs['Base Color'].default_value=(.55,.55,.55,1); pn.inputs['Roughness'].default_value=.58; pn.inputs['Metallic'].default_value=0.
    for slot in skin.material_slots: slot.material=clay
    shot('clay_skinisolated')
    (a.out/'render-report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')


if __name__=='__main__': main()

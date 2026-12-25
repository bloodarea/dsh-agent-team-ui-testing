"""Fixed front/oblique closeups of R8-04 using the R7-04 SUN rig.

One independent Blender process per condition or per shot if memory requires.
No scene or source asset save occurs during captures.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view

ROOT=Path(__file__).resolve().parents[4]
RIG=ROOT/'tests/acceptance/evidence/v9/r7/r7-04/assembled/realistic/manifest.json'
CENTER=Vector((.06,.003,.403))
ORTHO=.095
RES=1024


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def look_at(obj, target):
    obj.rotation_euler=(target-obj.location).to_track_quat('-Z','Y').to_euler()


def main():
    p=argparse.ArgumentParser()
    p.add_argument('blend',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('mask_ids',type=Path)
    p.add_argument('shots',nargs='*',default=['front_hidden','oblique_hidden','front_visible','oblique_visible'])
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    a.out.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(a.blend),load_ui=False,use_scripts=False)
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from r8_04_ab import scene_hashes, coordinates, field, world_coords, polyline_samples, unproject
    (a.out/'reopened_hashes.json').write_text(json.dumps(scene_hashes(),indent=2)+'\n',encoding='utf-8')
    scene=bpy.context.scene
    rig=json.loads(RIG.read_text(encoding='utf-8'))
    for ob in list(bpy.data.objects):
        if ob.type in ('LIGHT','CAMERA'):
            bpy.data.objects.remove(ob,do_unlink=True)
    scene.render.engine='BLENDER_EEVEE'
    scene.render.resolution_x=scene.render.resolution_y=RES
    scene.render.resolution_percentage=100
    scene.render.threads_mode='FIXED'
    scene.render.threads=2
    scene.render.film_transparent=False
    scene.eevee.taa_render_samples=24
    scene.cycles.seed=0
    scene.render.image_settings.file_format='PNG'
    scene.render.image_settings.color_mode='RGB'
    scene.view_settings.view_transform='AgX'
    scene.view_settings.look='None'
    scene.view_settings.exposure=0
    scene.view_settings.gamma=1
    if scene.world is None:
        scene.world=bpy.data.worlds.new('R8 World')
    scene.world.use_nodes=True
    bg=next(n for n in scene.world.node_tree.nodes if n.type=='BACKGROUND')
    bg.inputs['Color'].default_value=rig['render']['world_background_rgba']
    bg.inputs['Strength'].default_value=rig['render']['world_strength']
    for spec in rig['lights']['lamps']:
        data=bpy.data.lights.new('R804 '+spec['role'],'SUN')
        data.energy=spec['irradiance_w_m2']
        data.angle=spec['angle_rad']
        data.color=spec['color_rgb']
        light=bpy.data.objects.new(data.name,data)
        scene.collection.objects.link(light)
        light.location=spec['location']
        look_at(light,Vector(spec['target']))
    c=bpy.data.cameras.new('R804 Camera')
    c.type='ORTHO'
    c.ortho_scale=ORTHO
    c.clip_start=.001
    c.clip_end=100
    cam=bpy.data.objects.new(c.name,c)
    scene.collection.objects.link(cam)
    scene.camera=cam
    skin=bpy.data.objects['SKIN']
    mask_ids=np.load(a.mask_ids)
    mask=np.zeros(len(skin.data.vertices),dtype=bool)
    mask[mask_ids]=True
    all_tri=field(skin.data.loops,'vertex_index').reshape(-1,3)
    affected=all_tri[mask[all_tri].any(axis=1)]
    used,inv=np.unique(affected.ravel(),return_inverse=True)
    world=world_coords(skin,coordinates(skin.data))[used]
    local_tri=inv.reshape(-1,3)
    # Independent surface-profile measurement. Sample frontmost depth and
    # geometric normal across the fixed trough strips at 2 px intervals.
    # Compare adjacent normals and depth second differences in physical units.
    from mathutils.bvhtree import BVHTree
    surface=world_coords(skin,coordinates(skin.data))
    nearby=(surface[:,0]>.020)&(surface[:,1]>-.035)&(surface[:,1]<.040)&(surface[:,2]>.376)&(surface[:,2]<.405)
    near_faces=all_tri[nearby[all_tri].any(axis=1)]
    near_used, near_inv=np.unique(near_faces.ravel(),return_inverse=True)
    tree=BVHTree.FromPolygons(surface[near_used].tolist(),near_inv.reshape(-1,3).tolist(),all_triangles=True)
    depth_curv=[]
    normal_jump=[]
    for p,n in polyline_samples():
        hits=[tree.ray_cast(unproject(p+i*n,x=.12),Vector((-1,0,0)),.11) for i in range(-24,25,2)]
        for h1,h2,h3 in zip(hits[:-2],hits[1:-1],hits[2:]):
            if all(h[0] is not None for h in (h1,h2,h3)):
                depth_curv.append(abs(h1[0].x-2*h2[0].x+h3[0].x)*1000)
        for h1,h2 in zip(hits[:-1],hits[1:]):
            if h1[1] is not None and h2[1] is not None:
                normal_jump.append(math.degrees(math.acos(max(-1,min(1,h1[1].dot(h2[1]))))))
    surface_measure={'depthSecondDifferenceMm':{'count':len(depth_curv),'mean':float(np.mean(depth_curv)),'p95':float(np.percentile(depth_curv,95)), 'max':float(max(depth_curv))},
                     'adjacentNormalAngleDeg':{'count':len(normal_jump),'mean':float(np.mean(normal_jump)),'p95':float(np.percentile(normal_jump,95)),'max':float(max(normal_jump))},
                     'measurement':'frontmost ray hits, annotated lower rings, +/-24px cross-profile, step 2px'}
    (a.out/'surface_profile.json').write_text(json.dumps(surface_measure,indent=2)+'\n',encoding='utf-8')
    del all_tri, affected, surface, near_faces, near_used, near_inv, tree
    for shot in a.shots:
        angle=0 if shot.startswith('front_') else math.radians(-40)
        cam.location=CENTER+Vector((.5*math.cos(angle),.5*math.sin(angle),0))
        look_at(cam,CENTER)
        bpy.data.objects['GLASSES'].hide_render=shot.endswith('_hidden')
        bpy.context.view_layer.update()
        ndc=np.array([world_to_camera_view(scene,cam,skin.matrix_world@skin.data.vertices[int(i)].co) for i in mask_ids])
        xy=np.column_stack((ndc[:,0]*RES,(1-ndc[:,1])*RES))
        bbox=np.array([xy.min(axis=0),xy.max(axis=0)]).tolist()
        m=np.linalg.inv(np.array(cam.matrix_world))
        camera_space=world@m[:3,:3].T+m[:3,3]
        projected=np.column_stack((camera_space[:,0]*RES/ORTHO+RES/2,RES/2-camera_space[:,1]*RES/ORTHO))
        np.savez_compressed(a.out/f'{shot}_projection.npz',xy=projected.astype(np.float32),triangles=local_tri.astype(np.int32))
        path=a.out/f'{shot}.png'
        scene.render.filepath=str(path)
        bpy.ops.render.render(write_still=True)
        rec={'blend':str(a.blend),'blendSha256':sha(a.blend),'imageSha256':sha(path),
             'engine':scene.render.engine,'gpuRequested':'OpenGL','samples':scene.eevee.taa_render_samples,
             'seed':scene.cycles.seed,'resolution':[RES,RES],'viewTransform':scene.view_settings.view_transform,
             'lightingManifest':str(RIG),'lightingManifestSha256':sha(RIG), 'lightGain':rig['lights']['lightGain'],
             'cameraMatrixWorld':np.array(cam.matrix_world).tolist(),'orthoScale':c.ortho_scale,
             'targetVertexProjectionBboxPx':bbox,'glassesHidden':bpy.data.objects['GLASSES'].hide_render}
        (a.out/f'{shot}.json').write_text(json.dumps(rec,indent=2)+'\n',encoding='utf-8')
        print('SHOT_OK',shot,flush=True)


if __name__=='__main__':
    main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)

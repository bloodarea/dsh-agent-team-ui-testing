#!/usr/bin/env python3
"""C2 probe/repair for the measured existing degenerate-face cluster in realistic_body.
Run with: python -B tests/acceptance/v9/r6/r6_04_existing_repair.py
Uses the hidden VIEW_3D runner; reads source GLB and edits only its evidence copy.
"""
from __future__ import annotations
import hashlib, json, math, os, subprocess, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4]
OUT=ROOT/"tests/acceptance/evidence/v9/r6/r6-04"
SRC=ROOT/"tests/acceptance/evidence/v9/tripo-input/tripo_realistic_body_meshopt.glb"
BLENDER=Path(r"D:\Blender 5.3\blender.exe")

def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
 return h.hexdigest()

def worker():
 import bpy
 import bmesh
 import numpy as np
 from mathutils import Vector
 folder=OUT/"existing_body_c2"; folder.mkdir(parents=True,exist_ok=True)
 copy=folder/"realistic_body_existing_defect_work.glb"
 import shutil; shutil.copy2(SRC,copy)
 src_hash=sha(SRC); copy_hash=sha(copy)
 bpy.ops.wm.read_factory_settings(use_empty=True)
 bpy.ops.import_scene.gltf(filepath=str(copy))
 meshes=[o for o in bpy.context.scene.objects if o.type=='MESH' and len(o.data.vertices)]
 obj=max(meshes,key=lambda o:len(o.data.vertices)); me=obj.data
 # This is the exact zero-area cluster identified in existing_defect_scan.json, not an injected flaw.
 area_threshold=1e-12
 areas=np.empty(len(me.polygons),dtype=np.float64); me.polygons.foreach_get('area',areas)
 centers=np.empty((len(me.polygons),3),dtype=np.float64); me.polygons.foreach_get('center',centers.ravel())
 vertices=np.empty((len(me.vertices),3),dtype=np.float64); me.vertices.foreach_get('co',vertices.ravel())
 initial_ids=np.flatnonzero(areas<=area_threshold)
 target=np.array([0.0308,-0.0100,0.4740])
 # Establish local cluster from the full source scan's concentration near this coordinate.
 d2=np.sum((centers[initial_ids]-target)**2,axis=1)
 ids=initial_ids[d2 <= (0.0045**2)]
 if len(ids)==0: raise RuntimeError('SCANNED_DEGENERATE_CLUSTER_NOT_FOUND')
 face_centers=centers[ids]
 site=np.mean(face_centers,axis=0)
 target_vertex_ids=set()
 for fi in ids:
  target_vertex_ids.update(int(i) for i in me.polygons[int(fi)].vertices)
 # C2 sculpt mask: editable local defect patch is 0; every vertex outside locked at 1.
 mask_radius=0.006
 dists=np.linalg.norm(vertices-site,axis=1)
 if not target_vertex_ids: raise RuntimeError('NO_TARGET_VERTICES')
 editable=np.array(sorted(target_vertex_ids),dtype=np.int32)
 attr=me.attributes.get('.sculpt_mask')
 if attr is not None: me.attributes.remove(attr)
 attr=me.attributes.new(name='.sculpt_mask',type='FLOAT',domain='POINT')
 editable_set=set(int(i) for i in editable)
 for i,item in enumerate(attr.data): item.value=0.0 if i in editable_set else 1.0
 baseline=vertices.copy()
 face_indices=[int(i) for i in ids]
 area_before=areas[face_indices]
 # Preserve before view of local region in three directions.
 scene=bpy.context.scene
 scene.render.engine='BLENDER_WORKBENCH'
 scene.render.resolution_x=640; scene.render.resolution_y=640; scene.render.resolution_percentage=100
 scene.display.shading.light='STUDIO'; scene.display.shading.color_type='MATERIAL'; scene.display.shading.show_cavity=True
 obj.color=(0.55,0.58,0.62,1.0)
 center_world=obj.matrix_world @ Vector(site.tolist())
 def render_stage(stage):
  cam_data=bpy.data.cameras.new('R604_existing_cam'); cam_data.type='ORTHO'; cam_data.ortho_scale=0.018
  cam=bpy.data.objects.new('R604_existing_cam',cam_data); scene.collection.objects.link(cam); scene.camera=cam
  dirs=[('front',Vector((0,-1,0))),('side',Vector((1,0,0))),('three_quarter',Vector((0.7,-0.7,0.2)).normalized())]
  for label,direction in dirs:
   cam.location=center_world+direction*0.035
   cam.rotation_euler=(center_world-cam.location).to_track_quat('-Z','Y').to_euler()
   scene.render.filepath=str(folder/f'{stage}_{label}.png')
   bpy.ops.render.render(write_still=True)
  bpy.data.objects.remove(cam,do_unlink=True)
 render_stage('before')
 # Correct active context and invoke native Smooth brush through hidden VIEW_3D region.
 bpy.context.view_layer.objects.active=obj; obj.select_set(True)
 win=bpy.context.window_manager.windows[0]
 area=next((a for a in win.screen.areas if a.type=='VIEW_3D'),None)
 if area is None: raise RuntimeError('NO_VIEW_3D_CONTEXT')
 region=next((r for r in area.regions if r.type=='WINDOW'),None)
 if region is None: raise RuntimeError('NO_WINDOW_REGION')
 ctx=bpy.context.copy(); ctx.update({'window':win,'screen':win.screen,'area':area,'region':region,'object':obj,'active_object':obj})
 rv3d=area.spaces.active.region_3d
 rv3d.view_rotation=Vector((0,-1,0)).to_track_quat('-Z','Y'); rv3d.view_location=center_world; rv3d.view_distance=0.035; rv3d.view_perspective='ORTHO'
 undo_push=False
 with bpy.context.temp_override(**ctx):
  try: bpy.ops.ed.undo_push(message='R6-04 existing degenerate face baseline'); undo_push=True
  except RuntimeError: pass
  bpy.ops.object.mode_set(mode='OBJECT'); bpy.ops.object.mode_set(mode='SCULPT')
 brush=bpy.context.tool_settings.sculpt.brush
 if brush is None: brush=bpy.data.brushes.new('R604_existing_smooth',mode='SCULPT'); bpy.context.tool_settings.sculpt.brush=brush
 brush.sculpt_brush_type='SMOOTH'; brush.size=90; brush.strength=1.0
 if hasattr(brush,'use_pressure_strength'): brush.use_pressure_strength=False
 cx,cy=area.width*.5,area.height*.5
 stroke=[]
 # Parallel screen-space scan lines across selected local patch; sculpt mask protects outside.
 for row in range(11):
  y=cy-35+row*7
  for k in range(125):
   x=cx-35+k*(70/124)
   stroke.append({'name':'stroke','mouse':(x,y),'mouse_event':(x,y),'location':tuple(center_world),'is_start':k==0,'pressure':1.0,'time':float(row*125+k),'size':90.0,'x_tilt':0.0,'y_tilt':0.0})
 start=time.perf_counter()
 results=[]
 with bpy.context.temp_override(**ctx):
  for round_i in range(32):
   results.append(bpy.ops.sculpt.brush_stroke(stroke=stroke,override_location=True))
   bpy.context.view_layer.update()
   bpy.context.view_layer.objects.active=obj; obj.select_set(True)
   bpy.ops.object.mode_set(mode='OBJECT')
   after=np.empty((len(me.vertices),3),dtype=np.float64); me.vertices.foreach_get('co',after.ravel())
   me.update()
   now_area=np.array([me.polygons[i].area for i in face_indices],dtype=np.float64)
   changed=int(np.count_nonzero(np.linalg.norm(after-baseline,axis=1)>1e-7))
   print('C2_ROUND',round_i+1,'degenerate_remaining',int(np.count_nonzero(now_area<=area_threshold)),'changed',changed,flush=True)
   if np.count_nonzero(now_area<=area_threshold)==0: break
   bpy.ops.ed.undo_push(message='R6-04 existing degenerate face smoothing round')
   bpy.ops.object.mode_set(mode='SCULPT')
 elapsed_ms=(time.perf_counter()-start)*1000
 # Ensure object mode for metrics, render, and save.
 if obj.mode!='OBJECT':
  with bpy.context.temp_override(**ctx): bpy.ops.object.mode_set(mode='OBJECT')
 after=np.empty((len(me.vertices),3),dtype=np.float64); me.vertices.foreach_get('co',after.ravel()); me.update()
 area_after=np.array([me.polygons[i].area for i in face_indices],dtype=np.float64)
 all_areas=np.empty(len(me.polygons),dtype=np.float64); me.polygons.foreach_get('area',all_areas)
 all_centers=np.empty((len(me.polygons),3),dtype=np.float64); me.polygons.foreach_get('center',all_centers.ravel())
 local_zero_after=int(np.count_nonzero((all_areas<=area_threshold)&(np.linalg.norm(all_centers-target,axis=1)<=0.0045)))
 target_ids=np.array(sorted(target_vertex_ids),dtype=np.int32)
 neighbor_ids=np.flatnonzero((dists<=0.010)&(dists>mask_radius))
 delta=np.linalg.norm(after-baseline,axis=1)
 neighbor_delta=delta[neighbor_ids] if len(neighbor_ids) else np.array([0.0])
 render_stage('after')
 blend=folder/'realistic_body_existing_c2.blend'
 bpy.ops.wm.save_as_mainfile(filepath=str(blend))
 report={'status':'PASS' if local_zero_after==0 else 'PARTIAL','asset':'realistic_body','asset_sha256':src_hash,'work_copy_sha256_before_edit':copy_hash,'source_unchanged_after_scan_and_repair':sha(SRC)==src_hash,'mesh':{'name':obj.name,'vertices':len(me.vertices),'edges':len(me.edges),'faces':len(me.polygons)},'existing_defect':{'kind':'zero-area/degenerate triangle cluster measured on source GLB before edits','source_faces_area_le_m2':area_threshold,'selected_face_count':len(face_indices),'selected_face_indices':face_indices,'local_center_m':[float(x) for x in site],'selected_vertex_count':len(target_ids),'baseline_selected_area_zero_count':int(np.count_nonzero(area_before<=area_threshold)),'mask_radius_m':mask_radius,'mask_mode':'only vertices incident to scanned degenerate faces are editable; all other vertices locked','editable_mask_vertex_count':len(editable)},'c2':{'operator':'bpy.ops.sculpt.brush_stroke','brush':'SMOOTH','brush_size_px':90,'strength':1.0,'use_pressure_strength':getattr(brush,'use_pressure_strength',None),'stroke_passes':11,'points_per_pass':125,'rounds':len(results),'operator_result':sorted(results[-1]),'undo_push_reachable':undo_push,'elapsed_ms':elapsed_ms,'selected_faces_zero_area_after':int(np.count_nonzero(area_after<=area_threshold)),'local_zero_area_faces_after':local_zero_after,'local_zero_area_threshold':{'radius_m':0.0045,'face_area_le_m2':area_threshold},'selected_area_min_before_m2':float(area_before.min()),'selected_area_min_after_m2':float(area_after.min()),'selected_vertices_rms_displacement_m':float(np.sqrt(np.mean(delta[target_ids]**2))) if len(target_ids) else 0.0,'selected_vertices_max_displacement_m':float(delta[target_ids].max()) if len(target_ids) else 0.0,'neighbor_region_rms_displacement_m':float(np.sqrt(np.mean(neighbor_delta**2))),'neighbor_region_max_displacement_m':float(neighbor_delta.max()),'protected_outside_mask_max_displacement_m':float(delta[dists>mask_radius].max()) if np.any(dists>mask_radius) else 0.0},'renders':{'before':['before_front.png','before_side.png','before_three_quarter.png'],'after':['after_front.png','after_side.png','after_three_quarter.png']},'blend':str(blend.relative_to(ROOT)).replace('\\','/'),'blend_sha256':sha(blend)}
 (folder/'repair.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
 print('R604_REPAIR_RESULT='+json.dumps(report,separators=(',',':')),flush=True)
 sys.stdout.flush(); sys.stderr.flush(); os._exit(0)

def main():
 args=sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:]
 if args and args[0]=='--worker': worker(); return 0
 runner=ROOT/'tests/acceptance/v9/r6/r6_hidden_run.mjs'
 p=subprocess.run(['node',str(runner),str(Path(__file__).resolve()),'--worker'],cwd=ROOT,capture_output=True,text=True,timeout=900)
 line=next((s[len('R604_REPAIR_RESULT='):] for s in p.stdout.splitlines() if s.startswith('R604_REPAIR_RESULT=')),None)
 if p.returncode or line is None: print('REPAIR_FAILED',p.returncode,p.stdout[-5000:],p.stderr[-5000:]); return 1
 result=json.loads(line)
 # Verify saved file can be opened in a fresh background Blender process.
 expr="import bpy,json; m=[o for o in bpy.data.objects if o.type=='MESH']; print('R604_REOPEN='+json.dumps({'meshes':len(m),'vertices':sum(len(o.data.vertices) for o in m)}))"
 q=subprocess.run([str(BLENDER),'-b',str(ROOT/result['blend']),'--python-expr',expr],cwd=ROOT,capture_output=True,text=True,timeout=900)
 reopen_line=next((s[len('R604_REOPEN='):] for s in q.stdout.splitlines() if s.startswith('R604_REOPEN=')),None)
 result['save_reopen']={'returncode':q.returncode,'receipt':json.loads(reopen_line) if reopen_line else None,'blend_sha256_before_reopen':result['blend_sha256'],'reopen_ok':q.returncode==0 and reopen_line is not None}
 result['status']='PASS' if result['status']=='PASS' and result['save_reopen']['reopen_ok'] else 'PARTIAL'
 folder=OUT/'existing_body_c2'; (folder/'repair.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
 scan_path=OUT/'existing_defect_scan.json'; scan=json.loads(scan_path.read_text(encoding='utf-8')); scan['existing_defect_repair']={'evidence':'existing_body_c2/repair.json','status':result['status'],'repairable_existing_cluster':True,'cluster_faces':result['existing_defect']['selected_face_count'],'residual_zero_area_faces':result['c2']['selected_faces_zero_area_after']}; scan_path.write_text(json.dumps(scan,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
 report_path=OUT/'report.json'; mainreport=json.loads(report_path.read_text(encoding='utf-8')); mainreport['existing_defect_scan']['decision']='PREEXISTING_LOCAL_DEGENERATE_FACE_CLUSTER_FOUND_AND_C2_REPAIRED' if result['status']=='PASS' else 'PREEXISTING_LOCAL_DEGENERATE_FACE_CLUSTER_FOUND_REPAIR_PARTIAL'; mainreport['existing_defect_scan']['statement']='既有局部缺陷已证：realistic_body 原始网格存在零面积面簇，并通过 C2 修复及保存重开验证' if result['status']=='PASS' else '既有局部缺陷已证，但 C2 修复或重开未完全通过'; mainreport['existing_defect_scan']['repair_evidence']='existing_body_c2/repair.json'; mainreport['evidence']=[str(x.relative_to(ROOT)).replace('\\','/') for x in sorted(OUT.rglob('*')) if x.is_file() and x.name!='report.json']; report_path.write_text(json.dumps(mainreport,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
 print(json.dumps({'status':result['status'],'repair':result['c2'],'reopen':result['save_reopen'],'report':str(report_path.relative_to(ROOT))},indent=2)); return 0 if result['status']=='PASS' else 1

if __name__=='__main__': raise SystemExit(main())

#!/usr/bin/env python3
"""Render deterministic local wireframe sheets and aggregate G3 rework evidence."""
import json,math
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
ROOT=Path(__file__).resolve().parents[4]
OUT=ROOT/'tests/acceptance/evidence/v9/r6/r6-04/existing_rework'
LABELS=['front','side','three_quarter']
DIRS=[(0,-1,0),(1,0,0),(.6931032538414001,-.6931032538414001,.1980295032262802)]

def normalize(v):
 n=math.sqrt(sum(x*x for x in v)); return tuple(x/n for x in v)
def cross(a,b): return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def dot(a,b): return sum(x*y for x,y in zip(a,b))
def dump(p,x): p.write_text(json.dumps(x,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')

def draw_wire(folder,stage):
 data=json.loads((folder/(stage+'_wire.json')).read_text(encoding='utf-8')); center=data['center']; edges=data['edges']; sheet=Image.new('RGB',(1920,680),'#111723'); canvas=ImageDraw.Draw(sheet)
 for vi,(label,normal) in enumerate(zip(LABELS,DIRS)):
  normal=normalize(normal); up0=(0,0,1) if abs(normal[2])<.95 else (0,1,0); right=normalize(cross(up0,normal)); up=normalize(cross(normal,right)); xoff=vi*640
  def pixel(p):
   d=tuple(p[i]-center[i] for i in range(3)); return (xoff+320+dot(d,right)*640/.018,350-dot(d,up)*640/.018)
  for a,b in edges:
   p1,p2=pixel(a),pixel(b)
   if (max(p1[0],p2[0])>=xoff and min(p1[0],p2[0])<=xoff+640 and max(p1[1],p2[1])>=35 and min(p1[1],p2[1])<=675): canvas.line([p1,p2],fill='#7194a2',width=1)
  radius=.0045*640/.018
  canvas.ellipse((xoff+320-radius,350-radius,xoff+320+radius,350+radius),outline='#ffbf47',width=2)
  canvas.text((xoff+14,12),f'{stage.upper()} | {label} | fixed 18mm frame',fill='white')
  canvas.text((xoff+14,650),'yellow circle: fixed 4.5mm check radius projection',fill='#ffbf47')
 sheet.save(folder/(stage+'_wire_sheet.png'))
 return stage+'_wire_sheet.png'

def main():
 rows=[]
 for tag in ['body_c2','body_c3','head_c2']:
  folder=OUT/tag; r=json.loads((folder/'result.json').read_text(encoding='utf-8')); sheets=[draw_wire(folder,stage) for stage in ['before','after']]; r['wireframe_sheets']=sheets; r['wireframe_note']='Exact mesh edge coordinates projected with fixed 18mm orthographic framing and same three world directions before/after; yellow circle is fixed 4.5mm ROI projection. Not screenshot markup.'; dump(folder/'result.json',r); rows.append(r)
 status='PASS' if all(r['status']=='PASS' for r in rows) else 'PARTIAL'
 summary={'task_id':'R6-04','rework_id':'A-existing-degenerate-cluster','status':status,'main_case':'body_c2/result.json','comparison':'body_c3/result.json','reuse':'head_c2/result.json','fixed_region':{'center_m':[.0308,-.01,.474],'radius_m':.0045,'protected_annulus_m':[.0045,.009],'face_area_algorithm':'Blender MeshPolygon.area RNA float64 readback','degenerate_threshold_m2':1e-12,'spatial_matching_quantization_m':1e-9},'rows':rows,'limitations':['PASS is only for the fixed original local defect ROI; global body degenerates 196 remain, and no global clean-mesh claim is made.','C3 is direct datablock face removal: local zero-area clearance and protected annulus are compared; it does not perform C2 edge/vertex cleanup.','head_c2 reuse intentionally contains one controlled disconnected collinear triangle; original head had no detected degenerate triangle.','Protection metrics use spatially keyed annulus mesh, not old vertex/face indices.','Wire sheets include hidden edges; paired Workbench three-angle renders provide surface context.'],'source_inputs_untouched':all(r['source_unchanged'] for r in rows)}
 dump(OUT/'summary.json',summary)
 rp=OUT.parent/'report.json'; report=json.loads(rp.read_text(encoding='utf-8')); report['existing_rework_A']={'status':status,'summary_evidence':'existing_rework/summary.json','main_existing_asset_case':'existing_rework/body_c2/result.json','c3_same_existing_defect_control':'existing_rework/body_c3/result.json','controlled_second_asset_reuse':'existing_rework/head_c2/result.json','acceptance_scope':'Fixed original center/radius area test and spatial protection annulus; not whole-asset cleanup.','statement':'Original body local degenerate cluster: C2 12 -> 0; saved/reopened still 0. Protected annulus had no new degenerate/non-manifold/boundary edges and no unmatched protected vertex. Earlier Smooth partial attempt retained as historical failed attempt.'}; report['status']='DONE' if status=='PASS' else 'PARTIAL'; report['evidence']=[str(p.relative_to(ROOT)).replace('\\','/') for p in sorted(OUT.parent.rglob('*')) if p.is_file() and p.name!='report.json']; dump(rp,report)
 report['selected_defect']='Existing realistic_body zero-area face cluster in fixed 4.5mm ROI; head reuse is an explicitly controlled collinear triangle.'
 report['active_acceptance_evidence']='existing_rework/summary.json'
 report['historical_sections_note']='results/save_reopen/reuse/comparison describe the earlier controlled-spike experiment; existing_defect_scan retains the failed Smooth cleanup as PARTIAL. Current fixed-ROI cleanup is existing_rework_A.'
 report['existing_rework_A']['checkpoint_limitations']='Repaired .blend checkpoints are mesh-focused; source texture images were removed before saving. No textured-asset preservation claim.'
 dump(rp,report)
 print(json.dumps({'status':status,'summary':str((OUT/'summary.json').relative_to(ROOT)),'rows':[(r['asset'],r['channel'],r['before']['local_zero_faces'],r['after']['local_zero_faces'],r['save_reopen']['metrics']['local_zero_faces'],r['protection']['passed']) for r in rows]},indent=2))
if __name__=='__main__':main()

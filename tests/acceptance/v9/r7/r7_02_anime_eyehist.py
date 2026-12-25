import json,os,sys
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE)
import bpy,numpy as np
import r7_02_lib as L
a=sys.argv[sys.argv.index("--")+1:]; d={}
i=0
while i<len(a):
    if a[i].startswith("--"): d[a[i][2:].replace("-","_")]=a[i+1]; i+=2
    else: i+=1
out=d["out"]
prt=json.load(open(os.path.join(out,"r7_02_partition.json"),encoding="utf-8"))
lab=np.load(os.path.join(out,"r7_02_labels.npz"))["labels"]
vis=json.load(open(os.path.join(out,"r7_02_anime_eyevis.json"),encoding="utf-8"))
L.open_blend(d["blend"]); ob=L.mesh_object()[0]
cow,tris,uvs,mi=L.mesh_arrays(ob); cen,nrm,area=L.face_frames(cow,tris)
rgb,tex=L.face_rgb(ob,uvs,tris,mi); rgb=np.nan_to_num(rgb,nan=0.5)
hue,sat,val=L.to_hsv(rgb)
chin=float(prt["landmarks"]["chin_z"]); hh=float(prt["landmarks"]["head_height"]); hhw=float(prt["landmarks"]["head_half_width"])
r=prt["rules"]
fo=((nrm[:,0]>0.20)&(np.abs(cen[:,1])<=r["face_absy_frac"]*hhw)&(cen[:,2]>=chin-0.005)&(cen[:,2]<=chin+r["face_top_frac"]*hh))
frac=(cen[:,2]-chin)/hh
sl=fo&(lab==0)&(frac<=0.30); skin_ref=np.median(rgb[sl],0)
d_skin=np.linalg.norm(rgb-skin_ref[None,:],axis=1)
res={}
for side,rc in vis["eye_band"]["per_side"].items():
    ay=rc["center_y_mm"]/1000.; az=rc["center_z_mm"]/1000.
    dd=np.hypot(cen[:,1]-ay,cen[:,2]-az)
    s=(lab==0)&(dd<0.016)
    h,e=np.histogram(d_skin[s],bins=20,range=(0,0.8))
    res[side]={"n":int(s.sum()),"hist":[int(x) for x in h],
               "edges":[round(float(x),3) for x in e],
               "rgb_by_band":{}}
    for lo,hi in ((0.0,0.10),(0.10,0.20),(0.20,0.30),(0.30,0.40),(0.40,0.55),(0.55,0.80)):
        mm=s&(d_skin>=lo)&(d_skin<hi)
        if mm.sum()<10: continue
        res[side]["rgb_by_band"]["%.2f-%.2f"%(lo,hi)]={"faces":int(mm.sum()),
          "rgb_med":[round(float(x),3) for x in np.median(rgb[mm],0)],
          "sat_med":round(float(np.median(sat[mm])),3),
          "val_med":round(float(np.median(val[mm])),3),
          "z_med_mm":round(float(np.median(cen[mm,2]))*1000,1)}
L.log("HIST",json.dumps(res,default=float))
sys.stdout.flush(); os._exit(0)

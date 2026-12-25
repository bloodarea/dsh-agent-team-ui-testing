import json,os,sys
HERE=os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0,HERE)
import bpy,numpy as np
import r7_02_lib as L
a=sys.argv[sys.argv.index("--")+1:]
d={}
i=0
while i<len(a):
    if a[i].startswith("--"):
        d[a[i][2:].replace("-","_")]=a[i+1]; i+=2
    else: i+=1
out=d["out"]
prt=json.load(open(os.path.join(out,"r7_02_partition.json"),encoding="utf-8"))
lab=np.load(os.path.join(out,"r7_02_labels.npz"))["labels"]
vis=json.load(open(os.path.join(out,"r7_02_anime_eyevis.json"),encoding="utf-8"))
L.open_blend(d["blend"]); ob=L.mesh_object()[0]
cow,tris,uvs,mi=L.mesh_arrays(ob)
cen,nrm,area=L.face_frames(cow,tris)
rgb,tex=L.face_rgb(ob,uvs,tris,mi); rgb=np.nan_to_num(rgb,nan=0.5)
hue,sat,val=L.to_hsv(rgb)
chin=float(prt["landmarks"]["chin_z"]); hhw=float(prt["landmarks"]["head_half_width"]); hh=float(prt["landmarks"]["head_height"])
rules=prt["rules"]
face_oval=((nrm[:,0]>0.20)&(np.abs(cen[:,1])<=rules["face_absy_frac"]*hhw)&(cen[:,2]>=chin-0.005)&(cen[:,2]<=chin+rules["face_top_frac"]*hh))
frac=(cen[:,2]-chin)/hh
sl=face_oval&(lab==0)&(frac<=0.30)
skin_ref=np.median(rgb[sl],0)
d_skin=np.linalg.norm(rgb-skin_ref[None,:],axis=1)
res={}
for side,rc in vis["eye_band"]["per_side"].items():
    if not rc.get("detected"): continue
    ay,az=rc["center_y_mm"]/1000.,rc["center_z_mm"]/1000.
    dd=np.hypot(cen[:,1]-ay,cen[:,2]-az)
    rec={}
    for R in (0.010,0.014,0.018):
        disc=dd<R
        for L_,nm in ((0,"SKIN"),(1,"HAIR")):
            s=disc&(lab==L_)
            if s.sum()<10: continue
            rec["disc%d_%s"%(int(R*1000),nm)]={"faces":int(s.sum()),
              "x_p05":round(float(np.quantile(cen[s,0],0.05))*1000,2),
              "x_med":round(float(np.median(cen[s,0]))*1000,2),
              "x_p95":round(float(np.quantile(cen[s,0],0.95))*1000,2),
              "d_skin_med":round(float(np.median(d_skin[s])),3),
              "val_med":round(float(np.median(val[s])),3),
              "sat_med":round(float(np.median(sat[s])),3),
              "rgb_med":[round(float(x),3) for x in np.median(rgb[s],0)]}
    # surface x of the pale face in the disc
    pale=dd<0.018
    ps=pale&(d_skin<0.12)
    rec["face_plate_x_med_mm"]=round(float(np.median(cen[ps,0]))*1000,2) if ps.sum()>50 else None
    rec["disc18_all_x_p95_mm"]=round(float(np.quantile(cen[pale,0],0.95))*1000,2)
    res[side]=rec
json.dump({"schema":"r7_02_anime_eyexdepth.v1","blend_sha256":L.fsha(d["blend"]),
           "skin_ref_rgb":[round(float(v),4) for v in skin_ref],"per_side":res},
          open(os.path.join(out,"r7_02_anime_eyexdepth.json"),"w",encoding="utf-8"),indent=1)
L.log("EYEXDEPTH_OK",json.dumps(res,default=float))
sys.stdout.flush(); os._exit(0)

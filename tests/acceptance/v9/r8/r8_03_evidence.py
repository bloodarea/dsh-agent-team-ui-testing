"""Collect small, source-bound R8-03 evidence. Full-size assets stay on E:."""
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from r8_03_baseline import ROOT, WORK, R5, R7, load, sha


DEST = ROOT/'tests/acceptance/evidence/v9/r8/r8-03'


def crop_sheet(items, name, size=(512,512)):
    w,h = size
    canvas = Image.new('RGB',(w*len(items),h+30),(245,245,245))
    draw = ImageDraw.Draw(canvas)
    for i,(title,path,box) in enumerate(items):
        im=Image.open(path).convert('RGB')
        if box:
            im=im.crop(box)
        im.thumbnail(size,Image.Resampling.LANCZOS)
        canvas.paste(im,(i*w+(w-im.width)//2,30+(h-im.height)//2))
        draw.text((i*w+6,10),title,fill='black')
    canvas.save(DEST/name,optimize=True)


def rgb_diff(a,b,box=None):
    a=load(a).astype(np.int16); b=load(b).astype(np.int16)
    if box:
        x0,y0,x1,y1=box; a=a[y0:y1,x0:x1]; b=b[y0:y1,x0:x1]
    d=np.abs(a-b)
    return {'mae255':float(d.mean()),'p99Abs':float(np.percentile(d,99)),
            'fractionMaxGt8':float((d.max(2)>8).mean())}


def region_luma(path,box):
    x0,y0,x1,y1=box
    arr=load(path)[y0:y1,x0:x1].astype(np.float32)
    luma=arr @ np.array([.2126,.7152,.0722],np.float32)
    return {'p05p50p95':np.percentile(luma,[5,50,95]).tolist(),'std':float(luma.std()),
            'rgbMedian':np.median(arr.reshape(-1,3),axis=0).tolist()}


def main():
    DEST.mkdir(parents=True,exist_ok=True)
    result={}
    real=WORK/'real-repair-merged-v2'; real_parts=WORK/'real-repair-parts-v2'
    real_probe=WORK/'real-probe'; anime_probe=WORK/'anime-probe'
    old_real=R5/'v9-r5-realistic-materials-v4'; old_anime=R5/'v9-r5-anime-npr-v8'
    real_hist=WORK/'real-r5-probe2'; anime_hist=WORK/'anime-r5-probe2'
    d02_box=(550,210,920,420)
    crop_sheet([('R5 beauty',old_real/'head_target_face.png',d02_box),
                ('Original Base Color unlit',real_hist/'R5_real_unlit.png',d02_box),
                ('R5 Material ID',real_hist/'R5_real_matid.png',d02_box)],'D02-historical.png',(430,315))
    r5_id=load(real_hist/'R5_real_matid.png')
    for name,box in [('lensBlock',[725,275,785,325]),('whiteStreakControl',[815,280,855,330])]:
        x0,y0,x1,y1=box; a=r5_id[y0:y1,x0:x1];
        result.setdefault('D02_historical_ID',{})[name]={'box':box,'pureBlueFraction':float(((a[:,:,2]>230)&(a[:,:,0]<10)&(a[:,:,1]<10)).mean()),'pureMagentaFraction':float(((a[:,:,0]>230)&(a[:,:,2]>230)&(a[:,:,1]<10)).mean())}
    r7_real=R7/'realistic'
    crop_sheet([('R7 beauty',r7_real/'realistic_face_closeup_tex.png',(500,45,765,300)),
                ('R7 original Color emission',real_probe/'face_closeup_unlit.png',(500,45,765,300)),
                ('R7 Material ID',real_probe/'face_closeup_matid.png',(500,45,765,300)),
                ('R8 same camera',real/'face_closeup_after.png',(500,45,765,300))],'D02-current.png',(300,300))
    result['D02_R7_R8_hair_root']=rgb_diff(r7_real/'realistic_face_closeup_tex.png',real/'face_closeup_after.png',(500,45,765,300))
    crop_sheet([('R7 beauty',r7_real/'realistic_neck_closeup_tex.png',None),
                ('R7 Color emission',real_probe/'neck_closeup_unlit.png',None),
                ('R7 clay',real_probe/'neck_closeup_clay.png',None),
                ('R8 Color emission',real/'neck_closeup_after_unlit.png',None),
                ('R8 beauty',real/'neck_closeup_after.png',None)],'D04-comparison.png',(410,410))
    boxes={'leftCheek':[240,105,340,185],'rightCheekControl':[700,120,785,185],
           'chin':[445,370,580,465],'upperNeck':[435,520,585,590],
           'lowerNeckControl':[435,710,585,790],'leftNeck':[310,550,390,680],
           'rightNeck':[630,550,705,680],'lipControl':[470,224,565,274]}
    result['D04_emission_regions']={name:{'box':box,'before':region_luma(real_probe/'neck_closeup_unlit.png',box),
                                            'after':region_luma(real/'neck_closeup_after_unlit.png',box),
                                            'pixelDiff':rgb_diff(real_probe/'neck_closeup_unlit.png',real/'neck_closeup_after_unlit.png',box)} for name,box in boxes.items()}
    crop_sheet([('R7 before',real_parts/'face_closeup_before.png',None),('R8 repaired',real_parts/'face_closeup_after.png',None),
                ('R8 Color emission',real_parts/'face_closeup_after_unlit.png',None)],'real-parts-before-after.png',(480,480))
    result['real_parts_visualDiff']={view:rgb_diff(real_parts/f'{view}_before.png',real_parts/f'{view}_after.png') for view in ('face_closeup','neck_closeup')}
    crop_sheet([('R5 source UV emission',anime_hist/'R5_anime_unlit.png',None),('R5 zone map',old_anime/'zmap_face.png',None),
                ('R5 without outline',old_anime/'npr_nooutline_face.png',None),('R5 with outline',old_anime/'npr_outline_face.png',None)],'D03-D05-historical.png',(480,480))
    crop_sheet([('R7 PBR',R7/'anime-final/anime_face_closeup_tex.png',None),('R7 Color emission',anime_probe/'face_closeup_unlit.png',None),
                ('R7 material ID',anime_probe/'face_closeup_matid.png',None),('R7 clay',anime_probe/'face_closeup_clay.png',None)],'D03-D05-R7.png',(480,480))
    for dir in sorted(WORK.glob('anime-repair-*')):
        off=dir/'face_closeup_after_nooutline.png'; on=dir/'face_closeup_after_outline.png'
        if not (off.exists() and on.exists()):
            continue
        base=dir/'face_closeup_before.png'
        if not base.exists():
            base=R7/'anime-final/anime_face_closeup_tex.png' if 'merged' in dir.name else WORK/'anime-repair-parts'/'face_closeup_before.png'
        if base.exists():
            crop_sheet([('Locked previous PBR',base,None),('R8 toon, outline off',off,None),('R8 toon, outline on',on,None)],dir.name+'-comparison.png',(480,480))
        before=load(off).astype(np.int16); after=load(on).astype(np.int16)
        added=np.mean(before-after,axis=2)>35
        labels,num=ndimage.label(added,structure=np.ones((3,3),int)); sizes=np.bincount(labels.ravel())[1:]
        face_roi=np.zeros(added.shape,bool); face_roi[300:650,330:680]=True
        bang=after[309:388,468:562]
        result[dir.name]={'outlineOnOffDiff':rgb_diff(off,on),'addedDarkPixels':int(added.sum()),'components':int(num),
                          'componentsUnder10px':int((sizes<10).sum()),'interiorFaceRoiAddedDarkPixels':int((added&face_roi).sum()),
                          'eyeRoiOnOffMAE':float(np.abs(before[375:450,340:675]-after[375:450,340:675]).mean()),
                          'centralBangOrangeFraction':float(((bang[:,:,0]>bang[:,:,1]*1.3)&(bang[:,:,0]>bang[:,:,2]*1.7)).mean())}
        result[dir.name]['otherViews']={}
        for view in ('front','three_quarter'):
            a=dir/f'{view}_after_nooutline.png'; b=dir/f'{view}_after_outline.png'
            if a.exists() and b.exists():
                off2=load(a).astype(np.int16); on2=load(b).astype(np.int16)
                added2=np.mean(off2-on2,axis=2)>35
                labels2,n2=ndimage.label(added2,np.ones((3,3),int))
                s2=np.bincount(labels2.ravel())[1:]
                result[dir.name]['otherViews'][view]={'addedDarkPixels':int(added2.sum()),'components':int(n2),
                                                     'componentsUnder10px':int((s2<10).sum())}
    for name in ('offline-baseline.json','D04-reprojection-v2.json','actual-diagnosis.json','diagnosis-selftest.json'):
        if (WORK/name).exists():
            shutil.copy2(WORK/name,DEST/name)
    for d in WORK.iterdir():
        if not d.is_dir(): continue
        if d.name in ('real-probe','anime-probe','real-r5-probe2','anime-r5-probe2') or 'v2' in d.name or d.name.startswith(('anime-repair','anime-channels')):
            for name in ('probe.json','historical.json','repair.json','resource.json','four-channel-summary.json','channel_input.json','cancelled.json'):
                p=d/name
                if p.is_file(): shutil.copy2(p,DEST/f'{d.name}-{name}')
            if 'channels' in d.name:
                for p in d.glob('*.json'):
                    if p.name.endswith(('-image.json','-memory.json')) or p.name in ('material.json','glb.json'):
                        shutil.copy2(p,DEST/f'{d.name}-{p.name}')
    (DEST/'visual-metrics.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    inputs={}
    for d in WORK.iterdir():
        if d.is_dir() and (d/'repair.json').exists():
            j=json.loads((d/'repair.json').read_text());
            if 'outputSha256' in j:
                inputs[d.name]={k:j[k] for k in ('sourceSha256','outputBlend','outputSha256','changes')}
                inputs[d.name]['status']=('rejected_v1_new_dot_artifacts' if d.name in ('real-repair-merged','real-repair-parts') else
                                          'candidate')
    (DEST/'assets.json').write_text(json.dumps(inputs,indent=2),encoding='utf-8')
    (DEST/'SHA256SUMS').write_text('\n'.join(f'{sha(p)}  {p.name}' for p in sorted(DEST.iterdir()) if p.is_file() and p.name!='SHA256SUMS')+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()

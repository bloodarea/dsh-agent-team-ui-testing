"""Offline A/B multiview pixel comparison and actual before/after contact sheets."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def raster(path):
    data=np.load(path)
    img=Image.new('L',(1024,1024),0)
    draw=ImageDraw.Draw(img)
    xy=data['xy']
    for face in data['triangles']:
        draw.polygon([tuple(p) for p in xy[face]],fill=255)
    return np.asarray(img.filter(ImageFilter.MaxFilter(17)))>0


def metrics(a,b,mask):
    d=np.abs(a.astype(np.float32)-b.astype(np.float32)).mean(axis=2)/255
    v=d[mask]
    return {'pixels':int(v.size),'mae':float(v.mean()),'p99':float(np.percentile(v,99)),
            'fracAbove1Quantization':float((v>1/255).mean()),'max':float(v.max())}


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def main():
    p=argparse.ArgumentParser()
    p.add_argument('workspace',type=Path)
    p.add_argument('evidence',type=Path)
    a=p.parse_args()
    output=a.evidence
    output.mkdir(parents=True,exist_ok=True)
    labels=['before','A','B','B3']
    conditions=[label for label in labels if (a.workspace/f'renders_{label}').exists()]
    record={'conditions':conditions,'shots':{},'pixelMask':'union of projected triangles incident to fixed editable vertices (before and after), 8 px dilation; may contain occluded triangles'}
    for shot in ['front_hidden','oblique_hidden','front_visible','oblique_visible']:
        folders={k:a.workspace/f'renders_{k}' for k in conditions}
        available={k:v for k,v in folders.items() if (v/f'{shot}.png').exists() and (v/f'{shot}.json').exists()}
        if 'before' not in available:
            continue
        images={k:Image.open(v/f'{shot}.png').convert('RGB') for k,v in available.items()}
        arrays={k:np.asarray(v) for k,v in images.items()}
        reports={k:json.loads((v/f'{shot}.json').read_text(encoding='utf-8')) for k,v in available.items()}
        masks={k:raster(v/f'{shot}_projection.npz') for k,v in available.items()}
        comparison={}
        for k in available:
            if k=='before':
                continue
            common=masks[k]|masks['before']
            comparison[k]={'insideTarget':metrics(arrays['before'],arrays[k],common),
                           'outsideTarget':metrics(arrays['before'],arrays[k],~common),
                           'sameCamera':np.array_equal(reports[k]['cameraMatrixWorld'],reports['before']['cameraMatrixWorld']),
                           'sameRig':reports[k]['lightingManifestSha256']==reports['before']['lightingManifestSha256']}
            Image.fromarray((common*255).astype(np.uint8)).save(output/f'{shot}_{k}_target_mask.png')
        record['shots'][shot]={'compares':comparison,'receipts':reports}
        dims=(1024*len(images),1056)
        sheet=Image.new('RGB',dims,(25,25,25))
        draw=ImageDraw.Draw(sheet)
        try:
            font=ImageFont.truetype(r'C:\Windows\Fonts\arial.ttf',22)
        except OSError:
            font=ImageFont.load_default()
        names={'before':'Before','A':'A  Script','B':'B  Native sculpt','B3':'B3  Low-dose native'}
        for i,(k,img) in enumerate(images.items()):
            sheet.paste(img,(1024*i,32))
            draw.text((1024*i+10,4),f'{names[k]} | {shot}',font=font,fill='white')
            shutil.copyfile(available[k]/f'{shot}.png',output/f'{k}_{shot}.png')
        sheet.save(output/f'compare_{shot}.png')
    (output/'pixel_compare.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()

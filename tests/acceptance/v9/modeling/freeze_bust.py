"""One-shot, local head-and-shoulders pre-registration. No model execution."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / 'docs/internal/blender-agent/v9-input/real.png'
OUT = ROOT / 'tests/acceptance/evidence/v9/arms/bust'
RUNS = ROOT / 'tests/acceptance/runs'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, obj):
    with path.open('x', encoding='utf-8', newline='\n') as f:
        print(json.dumps(obj, indent=2), file=f)


def main():
    if any(RUNS.glob('v9-arm-*-*')):
        raise ValueError('a study directory already exists')
    inp = OUT / 'refs'
    inp.mkdir(parents=True, exist_ok=False)
    image = Image.open(SOURCE).convert('RGB')
    assert sha(SOURCE) == 'c9830457b1316024637fff4b35bd80d4ecf2beba340c3437c67ebb6fcab3a6a2'
    refs = {}
    for name, x in [('front', 674), ('side', 1065), ('back', 1442)]:
        box = (x-140, 0, x+140, 280)
        rgba = image.crop(box).convert('RGBA')
        mask = (np.abs(np.asarray(rgba)[:,:,:3].astype(int)-206).max(axis=2)>10).astype('uint8')
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        mask.fill(0)
        cv2.drawContours(mask, [max(contours,key=cv2.contourArea)], -1, 255, -1)
        rgba.putalpha(Image.fromarray(mask))
        dest = inp / (name+'.png')
        rgba.save(dest)
        refs[name] = {'crop':box, 'bbox':rgba.getbbox(), 'sha256':sha(dest)}
    for key, ram, gpu in [('generate',3072,8192), ('render',2048,4096)]:
        write(OUT/(key+'.json'), {'minFreeRamMb':ram, 'minFreeDiskMb':1024, 'minFreeVramMb':gpu})
    frozen = {
        'schema':'v9_arm_preregistration.v2', 'frozenAt':datetime.now(timezone.utc).isoformat(),
        'scope':'R1-B independent bust pilot only. Prior retrospective records excluded.',
        'source': SOURCE.relative_to(ROOT).as_posix(), 'sha256':sha(SOURCE), 'reference':refs,
        'pose':'upright stationary, facing -Y in Blender, gaze forward, arms down, cut at upper chest',
        'targetHeightM':0.49, 'seed':12345, 'frame':1, 'seedScope':'Python + Torch. EEVEE fixed frame, no independent seed setting',
        'camera':{'type':'ORTHO','scale':0.72,'lookAt':[0,0,0.245], 'views':{
            'front':[0,-3,0.245], 'side':[3,0,0.245], 'back':[0,3,0.245], 'iso_3_4':[1.8,-2.4,0.5]}},
        'areaLightsXYZWattsSize':[[-2.5,-4,3.4,420,2],[2.6,-3.5,2.4,220,2.5],[0.5,2.7,3.4,300,1.6]],
        'worldRGBStrength':[0.32,0.34,0.38,0.8], 'engine':'BLENDER_EEVEE', 'color':'AgX', 'resolution':[512,512], 'samples':16,
        'budgets':{k:sha(OUT/(k+'.json')) for k in ['generate','render']}, 'timeoutPerCommandS':240,
        'reserveRamMb':1024,'reserveVramMb':1024, 'execution':'serial, no overlapping GPU workload; refuse before launch on budget shortfall. No retry with reduced budget.',
        'arms':{'A':'humanoid_blockout cropped bust, clay',
                'B':'Hunyuan3D-2mv 3 RGBA views, FP16 steps 30 octree 192 chunks 8000, all-face 0/90/180 preview gate then Blender decimate ratio 0.25 + front UV projection. No plane fallback.',
                'C':'base-mesh hybrid: preserve procedural head and neck topology, rebuild local hair, glasses and collar geometry + materials; no dependency on B'},
        'technicalChecks':['non-empty mesh with depth > 0.08m', '4 non-empty non-flat views without border clipping', 'failure views retained for missing identity or geometry issues'],
        'record':['elapsedMs','GPU sampled used peak MiB','manual edit minutes','AI calls','technical checks','all first attempts including logs and failed views'],
        'failurePolicy':'Preserve all four raw first renders or, if blocked, the raw refusal/error instead. No best-of selection.',
        'blindMetrics':['identity_features','form_proportion','surface_material','overall_completeness','severe_defect'],
        'blindRule':'independent 1-5 median per numeric field, severe defect veto. Null if not reviewed. Never promote C without stable blind advantage and no regression.'}
    doc = OUT / 'preregistration.json'
    write(doc, frozen)
    with (OUT/'preregistration.sha256').open('x') as f:
        print(sha(doc), doc.name, file=f)
    print(frozen['frozenAt'], sha(doc), refs)


if __name__ == '__main__':
    main()

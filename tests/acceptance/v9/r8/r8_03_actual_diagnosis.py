"""Run the reusable diagnostic gate on actual R7 locked neck UV observations."""
import json
from pathlib import Path

import numpy as np
from PIL import Image

from r8_03_diagnosis import diagnostic
from r8_03_baseline import ROOT, WORK, load, sha


def main():
    p = WORK/'real-probe'
    rec = json.loads((p/'probe.json').read_text(encoding='utf-8'))
    images = {i['name']: i for i in rec['inventory']['images']}
    source = images['Color_20b5c646-9306-4972-91ba-9f683e855b3a']
    source_path = Path(source['packedFile'])
    assert sha(source_path) == source['packedSha256']
    uv = np.load(p/'neck_closeup_uv.npy', allow_pickle=False)
    atlas = load(source_path)
    h,w = atlas.shape[:2]
    sample = atlas[np.clip(((1-uv[:,:,1])*h).astype(np.int32),0,h-1),
                   np.clip((uv[:,:,0]*w).astype(np.int32),0,w-1)]
    def image(name):
        return load(p/name).astype(np.float32)
    roi = np.zeros(uv.shape[:2], bool)
    ctl = roi.copy()
    roi[520:590,435:585] = True
    ctl[710:790,435:585] = True
    assert np.max(np.abs(uv[...,2][roi|ctl] - 1/3)) < .005
    mat_records = rec['inventory']['materials']
    mat = next(m for m in mat_records if '20b5c646' in m['name'])
    assert any(l['to'][1] == 'Base Color' and l['from'][1] == 'Color' for l in mat['links'])
    r7 = ROOT/'tests/acceptance/evidence/v9/r7/r7-04/assembled/realistic/realistic_neck_closeup_tex.png'
    beauty = load(r7).astype(np.float32)
    result = diagnostic(sample.astype(np.float32), image('neck_closeup_unlit.png'),
                        image('neck_closeup_matid.png'), image('neck_closeup_clay.png'),
                        beauty, beauty, roi, ctl, True, True, False, True)
    result.update(inputSourceSha256=rec['sourceSha256'], sourceColorSha256=sha(source_path),
                  uvPassSha256=sha(p/'neck_closeup_uv.npy'), referenceBeautySha256=sha(r7),
                  roiXYXY=[435,520,585,590], controlXYXY=[435,710,585,790],
                  originalHasOutline=False,
                  readbackBasis='same manifest, exact head material slot id; direct original Color -> Base Color; pure emission test')
    (WORK/'actual-diagnosis.json').write_text(json.dumps(result, indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__ == '__main__':
    main()

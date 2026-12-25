"""Submit one Qwen-Image 2.1 i2i edit (ComfyUI API) and copy the result out."""
import argparse
import json
import shutil
import time
import urllib.request
from pathlib import Path

WF = Path(r'E:\AI-Assets\workflows\comfyui\t2i-i2i\NoctQ_V4_qwen21_i2i_api.json')
COMFY_OUT = Path(r'D:\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI\output')
API = 'http://127.0.0.1:8188'


def post(path, payload):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(API + path, data=data, headers={'Content-Type': 'application/json'})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def get(path):
    return json.loads(urllib.request.urlopen(API + path, timeout=60).read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--image', required=True)
    ap.add_argument('--prompt', required=True)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--seed', type=int, default=20261215)
    ap.add_argument('--negative', default='artifacts, washed-out colors, low quality, blurry, distorted, extra limbs')
    opt = ap.parse_args()

    wf = json.loads(WF.read_text(encoding='utf-8'))
    wf = {k: v for k, v in wf.items() if isinstance(v, dict) and 'class_type' in v}
    wf['10']['inputs']['image'] = opt.image
    wf['4']['inputs']['prompt'] = opt.prompt
    wf['4']['inputs']['negative_prompt'] = opt.negative
    wf['6']['inputs']['seed'] = opt.seed
    r = post('/prompt', {'prompt': wf, 'client_id': 'dsh-r5'})
    pid = r['prompt_id']
    print('SUBMITTED', pid)
    t0 = time.time()
    while True:
        time.sleep(5)
        h = get('/history/' + pid)
        if pid in h:
            st = h[pid].get('status', {})
            if st.get('completed') or st.get('status_str') == 'success':
                break
        if time.time() - t0 > 900:
            raise SystemExit('TIMEOUT')
    outs = h[pid]['outputs']
    imgs = []
    for nid, o in outs.items():
        for im in o.get('images', []):
            imgs.append(im['filename'])
    print('DONE', round(time.time() - t0, 1), imgs[:3])
    src = COMFY_OUT / imgs[0]
    opt.out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, opt.out)
    print('SAVED', opt.out)


if __name__ == '__main__':
    main()

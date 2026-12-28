"""Verify the foreground lab via its debug provider. No device selection by default."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import uuid

NATIVE = 'lab.offline.integrity.jury'
UNITY = 'lab.offline.fogunity'


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Device:
    def __init__(self, adb, serial, package):
        require(package in (NATIVE, UNITY), 'unexpected application')
        self.command = [adb, '-s', serial, 'shell']
        self.package = package
        self.focus()
        self.identity = None
        self.identity = self.call('capabilities')
        require(self.identity['packageName'] == package, 'wrong package')
        require(self.shell('pidof', package).strip().split() == [str(self.identity['pid'])], 'wrong process')

    def shell(self, *args):
        return subprocess.check_output(self.command + list(args), timeout=10).decode('utf-8', 'replace')

    def focus(self):
        lines = self.shell('dumpsys', 'window').splitlines()
        require(any('mCurrentFocus=' in s and ' '+self.package+'/' in s for s in lines), 'bring the lab to the foreground')

    def call(self, action, **args):
        data = dict(action=action, args=args)
        if self.identity:
            data['instanceId'] = self.identity['instanceId']
        wire = base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip('=')
        reply = self.shell('content', 'call', '--uri', 'content://'+self.package+'.dsh.test', '--method', 'dsh_v1', '--arg', wire)
        match = re.search(r'\bdsh=([a-zA-Z0-9_-]+)', reply)
        require(match, action+' failed: '+reply[:240])
        result = json.loads(base64.urlsafe_b64decode(match[1]+'==='))
        require('error' not in result, action+': '+str(result.get('error')))
        if self.identity:
            require(all(result[k] == self.identity[k] for k in ('pid','instanceId','packageName')), 'identity changed')
        return result

    def fields(self):
        r = self.call('runtime.rows')
        require(r['complete'], 'partial state')
        return {x['id']:x['value'] for x in r['rows']}


def verify_native(d, exercise):
    require({'network','runtime','instrumentation'} <= set(d.identity['groups']), 'missing native SDK groups')
    state = d.fields()
    require(0 <= state['lab.count'] <= 100 and 0 <= state['voyage.hp'] <= 60, 'invalid native state')
    points = [x['id'] for x in d.call('instrumentation.rows')['rows']]
    require({'voyage.render','lab.request'} <= set(points), 'missing points')
    if exercise:
        key = dict(id='lab.count',token=str(uuid.uuid4()))
        value = 42
        require(state['lab.count'] != value, 'restore lab.count before running the 42 test')
        d.focus()
        d.call('runtime.set',value=value,**key)
        try:
            require(d.fields()['lab.count'] == value, 'readback mismatch')
        finally:
            d.call('runtime.restore',**key)
        require(d.fields()['lab.count'] == state['lab.count'], 'restore mismatch')
    return dict(state=state, points=points, writeAndRestore=exercise)


def verify_unity(d, path, expected):
    require(d.identity['adapter']=='Unity' and {'runtime','resource'} <= set(d.identity['groups']), 'missing Unity bridge')
    raw = path.read_bytes()
    state = d.fields()
    require(state['catalogSha256'].lower()==hashlib.sha256(raw).hexdigest(), 'wrong catalog')
    truth = {b['name']:b for b in json.loads(raw)['bundles']}
    response = d.call('resource.rows')
    rows = response['rows']
    require(response['complete'] and len({x['id'] for x in rows})==len(rows), 'incomplete or duplicate rows')
    bundles = {x['id']:x for x in rows if x['id'] in truth}
    require(len(bundles)==state['loadedBundles'], 'bundle count mismatch')
    for name, item in bundles.items():
        deps = set(truth[name]['dependencies'])
        require(deps == set(item['dependencies']) and deps <= bundles.keys(), 'dependency mismatch '+name)
        require(item['state']=='loaded', 'unexpected state '+name)
    require(len(rows)==len(bundles)+sum(len(truth[n]['assets']) for n in bundles), 'asset count mismatch')
    if expected=='all':
        require(bundles.keys()==truth.keys(), 'load all bundles first')
    elif expected=='empty':
        require(not rows, 'unload first')
    require(state==d.fields(), 'state changed during check')
    return dict(state=state,bundles=sorted(bundles),rows=len(rows),expected=expected)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--adb',default='adb')
    p.add_argument('--serial',required=True)
    p.add_argument('--exercise',action='store_true',help='temporarily change and restore the native lab counter')
    p.add_argument('--catalog',type=Path,default=Path(__file__).resolve().parents[1]/'unity-lab/Build/Android/truth.json')
    p.add_argument('mode',choices=['native','unity','all','empty'])
    args=p.parse_args()
    native=args.mode=='native'
    if args.exercise and not native:
        p.error('--exercise requires native')
    d=Device(args.adb,args.serial,NATIVE if native else UNITY)
    result=verify_native(d,args.exercise) if native else verify_unity(d,args.catalog,args.mode)
    d.focus()
    print(json.dumps(dict(identity=d.identity,observed=result),indent=2))


if __name__=='__main__':
    main()

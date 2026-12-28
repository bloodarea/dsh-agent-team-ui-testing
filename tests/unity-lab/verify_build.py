"""Offline checks for the lab's Unity 2022.3 build and deliberately damaged copies."""
from pathlib import Path
import hashlib
import json
import struct
import zipfile
from collections import Counter
from review import GROUPS


def require(ok, label):
    if not ok:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def metadata(data, size):
    # The fixtures use a raw LZ4 block for the UnityFS block directory.
    require(0 < size <= 1048576, 'directory size')
    src = iter(data)
    out = bytearray()
    def length(n):
        if n == 15:
            while True:
                extra = next(src)
                n += extra
                if extra != 255:
                    break
        return n
    for token in src:
        for _ in range(length(token >> 4)):
            out.append(next(src))
        if len(out) == size:
            break
        offset = next(src) + 256 * next(src)
        require(0 < offset <= len(out), 'invalid match')
        count = length(token & 15) + 4
        require(len(out) + count <= size, 'match overflow')
        for _ in range(count):
            out.append(out[-offset])
    require(len(out) == size, 'short directory')
    return out


def modes(data):
    require(data[:12] == b'UnityFS\0\0\0\0\x08', 'header')
    start = data.index(0, data.index(0, 12) + 1) + 1
    total, packed, raw, flags = struct.unpack_from('>QIII', data, start)
    require(total == len(data) and not flags & 128, 'size or layout')
    pos = (start + 35) & ~15
    block = data[pos:pos+packed]
    if flags & 63 in (2, 3):
        block = metadata(block, raw)
    require(len(block) == raw, 'directory')
    n, = struct.unpack_from('>I', block, 16)
    require(0 < n <= (len(block)-20)//10, 'blocks')
    return sorted({struct.unpack_from('>H', block, 28+10*i)[0] & 63 for i in range(n)})


def check_files(catalog, files):
    require(set(files) == set(GROUPS), 'inventory')
    for name, item in catalog.items():
        data = files[name]
        require(len(data) == item['bytes'] and digest(data) == item['sha256'], name)
        require(set(item['dependencies']) <= files.keys(), 'dependency '+name)


def verify(root):
    folder = root/'Android'
    truth = json.loads((folder/'truth.json').read_bytes())
    catalog = {b['name']: b for b in truth['bundles']}
    require(set(catalog)==set(GROUPS) and len(truth['bundles'])==len(GROUPS), 'catalog')
    files = {name:(folder/name).read_bytes() for name in GROUPS}
    check_files(catalog, files)
    broken = (folder/'broken.bundle').read_bytes()
    require(0<len(broken)<len(files['common']) and files['common'].startswith(broken) and digest(broken)==truth['brokenSha256'], 'truncation')
    rejected = []
    for test in ['missing','missing_dependency','truncated','bit_flip']:
        copy = files.copy()
        if test=='missing': del copy['maps']
        elif test=='missing_dependency': del copy['materials']
        elif test=='truncated': copy['common']=broken
        else: copy['video']=files['video'][:-1]+bytes([files['video'][-1]^1])
        try: check_files(catalog,copy)
        except ValueError: rejected.append(test)
        else: raise ValueError(test)
    apk = root/'FogUnity.apk'
    with zipfile.ZipFile(apk) as z:
        require(z.testzip() is None, 'zip crc')
        for abi in ['arm64-v8a','armeabi-v7a']:
            require('lib/'+abi+'/libil2cpp.so' in z.namelist(), abi)
        for name in GROUPS+['truth.json','broken.bundle']:
            require(z.read('assets/Android/'+name)==(folder/name).read_bytes(),name)
        require('assets/Android/missing.bundle' not in z.namelist(), 'reserved missing')
    stats=json.loads((root/'editor-check.json').read_bytes())
    assets=[a for b in catalog.values() for a in b['assets']]
    require(stats['rounds']==5 and stats['loads']==stats['unloads']==5*len(files) and stats['inspections']==5*len(assets), 'editor rounds')
    require(len(stats['variants'])==3,'variants')
    samples={}
    for path,allowed in zip(stats['variants'],[{2,3},{1},{0}]):
        data=(root/'Samples'/path).read_bytes()
        codes=modes(data)
        require(bool(set(codes)&allowed) and set(codes)<=allowed|{0}, path)
        samples[path]=dict(bytes=len(data),blockModes=codes,sha256=digest(data))
    return dict(apkSHA256=digest(apk.read_bytes()),catalogSHA256=digest((folder/'truth.json').read_bytes()),
                groups=len(files),types=Counter(a['type'] for a in assets),samples=samples,rejectedCopies=rejected)


if __name__=='__main__':
    print(json.dumps(verify(Path(__file__).resolve().parent/'Build'),indent=2))

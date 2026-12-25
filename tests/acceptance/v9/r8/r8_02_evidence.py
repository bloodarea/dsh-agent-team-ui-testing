"""Collect R8-02 evidence and hashes without copying large Blender/GLB/NPY files."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def entry(path, root=None):
    with path.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    return {'path': str(path.relative_to(root)) if root else str(path.resolve()),
            'bytes': path.stat().st_size, 'sha256': digest}


def copy(src, dest):
    if src.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace', type=Path)
    parser.add_argument('evidence', type=Path)
    args = parser.parse_args()
    w, e = args.workspace, args.evidence
    e.mkdir(parents=True, exist_ok=True)
    for line in ('real', 'anime'):
        copy(w / f'{line}-uv-stats-v2.json', e / f'{line}-uv-stats.json')
        copy(w / f'{line}-uv' / 'resources.json', e / f'{line}-uv-resources.json')
        copy(w / f'{line}-uv' / 'blender.log', e / f'{line}-uv-extraction.log')
    large = []
    for folder in sorted(w.iterdir()):
        if not folder.is_dir():
            continue
        if '-head-' in folder.name:
            for path in sorted(folder.iterdir()):
                if path.is_file() and path.suffix.lower() in ('.png', '.json', '.log', '.txt'):
                    copy(path, e / folder.name / path.name)
                elif path.is_file() and path.suffix.lower() in ('.blend', '.glb', '.npy', '.exr'):
                    large.append(entry(path))
        elif '-uv-trials' in folder.name:
            for path in sorted(folder.rglob('*.json')):
                if path.name == 'stats.json':
                    copy(path, e / folder.name / f'{path.parent.name}-stats.json')
                elif path.parent == folder:
                    copy(path, e / folder.name / path.name)
            copy(folder / 'blender.log', e / folder.name / 'blender.log')
            if (folder / 'trials.blend').is_file():
                large.append(entry(folder / 'trials.blend'))
        elif '-chart-' in folder.name:
            copy(folder / 'atlas.json', e / f'{folder.name}.json')
            copy(folder / 'preflight-uv.json', e / f'{folder.name}-preflight-uv.json')
            copy(folder / 'exact-overlap.json', e / f'{folder.name}-exact-overlap.json')
            for path in sorted(folder.glob('*.npy')):
                large.append(entry(path))
    copy(w / 'xatlas-failure.log', e / 'xatlas-failure.log')
    (e / 'large-assets-sha256.json').write_text(json.dumps(large, indent=2), encoding='utf-8')
    scripts = [entry(path) for path in sorted(Path(__file__).parent.glob('r8_02_*.py'))]
    (e / 'scripts-sha256.json').write_text(json.dumps(scripts, indent=2), encoding='utf-8')
    checksums = [entry(path, e) for path in sorted(e.rglob('*')) if path.is_file() and path.name != 'SHA256SUMS.txt']
    (e / 'SHA256SUMS.txt').write_text(''.join(f'{item["sha256"]}  {item["path"].replace(chr(92), "/")}\n'
                                              for item in checksums), encoding='utf-8')
    print(f'{len(checksums)} evidence files, {len(large)} large assets hashed')


if __name__ == '__main__':
    main()

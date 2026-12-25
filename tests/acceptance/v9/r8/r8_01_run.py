"""Serialize R8-01 background Blender runs and enforce the R8 resource budget."""
import argparse
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time


ROOT = Path(__file__).resolve().parents[4]
WORK = Path(r'E:\DSH-R8-20261222\topo')
LOCK = WORK.parent / 'blender.lock'
BLENDER = Path(r'D:\Blender 5.3\blender.exe')
GIB = 1024 ** 3
SOURCES = {
    'real': (Path(r'E:\DSH-R7-162770c5\real\v4\fallback\run\parts\r7_02_parts.blend'),
             '22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'),
    'anime': (Path(r'E:\DSH-R7-162770c5\anime\v5b\run\parts\r7_02_parts.blend'),
              '4d95944e42dfe82a79e6f0a6e4b64f88f61f62f63aa7a44baaddb8da1f1a6042'),
}


class PerformanceInfo(C.Structure):
    _fields_ = [('cb', W.DWORD)] + [(name, C.c_size_t) for name in (
        'CommitTotal', 'CommitLimit', 'CommitPeak', 'PhysicalTotal', 'PhysicalAvailable',
        'SystemCache', 'KernelTotal', 'KernelPaged', 'KernelNonpaged', 'PageSize'
    )] + [(name, W.DWORD) for name in ('HandleCount', 'ProcessCount', 'ThreadCount')]


class ProcessMemoryCountersEx(C.Structure):
    _fields_ = [('cb', W.DWORD), ('PageFaultCount', W.DWORD)] + [
        (name, C.c_size_t) for name in (
            'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
            'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage', 'QuotaNonPagedPoolUsage',
            'PagefileUsage', 'PeakPagefileUsage', 'PrivateUsage')]


psapi = C.WinDLL('psapi', use_last_error=True)
kernel32 = C.WinDLL('kernel32', use_last_error=True)
psapi.GetPerformanceInfo.argtypes = [C.POINTER(PerformanceInfo), W.DWORD]
psapi.GetPerformanceInfo.restype = W.BOOL
psapi.GetProcessMemoryInfo.argtypes = [W.HANDLE, C.POINTER(ProcessMemoryCountersEx), W.DWORD]
psapi.GetProcessMemoryInfo.restype = W.BOOL
kernel32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
kernel32.OpenProcess.restype = W.HANDLE
kernel32.CloseHandle.argtypes = [W.HANDLE]
kernel32.CloseHandle.restype = W.BOOL


def commit_free():
    info = PerformanceInfo()
    info.cb = C.sizeof(info)
    if not psapi.GetPerformanceInfo(C.byref(info), info.cb):
        raise C.WinError(C.get_last_error())
    return (info.CommitLimit - info.CommitTotal) * info.PageSize


def process_private(handle):
    info = ProcessMemoryCountersEx()
    info.cb = C.sizeof(info)
    if not psapi.GetProcessMemoryInfo(handle, C.byref(info), info.cb):
        raise C.WinError(C.get_last_error())
    return int(info.PrivateUsage)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def dump(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    os.replace(temp, path)


def source_copy(asset):
    original, expected = SOURCES[asset]
    actual = sha(original)
    if actual != expected:
        raise RuntimeError(f'Locked source hash mismatch: {original}: {actual}')
    directory = WORK / asset
    directory.mkdir(parents=True, exist_ok=True)
    copy = directory / 'r7_input_copy.blend'
    if not copy.exists():
        shutil.copy2(original, copy)
    if sha(copy) != expected:
        raise RuntimeError(f'Work copy hash mismatch: {copy}')
    return original, copy, expected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('asset', choices=SOURCES)
    parser.add_argument('run_name')
    parser.add_argument('--parts', required=True, help='Comma-separated part names or all')
    parser.add_argument('--study', choices=['retopo', 'local', 'component'], default='retopo')
    parser.add_argument('--timeout', type=float, default=420)
    args = parser.parse_args()
    original, source, expected = source_copy(args.asset)
    out = WORK / args.asset / args.run_name
    out.mkdir(exist_ok=False)
    command = [str(BLENDER), '-b', str(source), '-t', '4', '--python-exit-code', '1',
               '--python', str(Path(__file__).with_name('r8_01_' + args.study + '.py')), '--',
               '--asset', args.asset, '--parts', args.parts, '--out', str(out),
               '--source-sha', expected]
    wait_start = time.monotonic()
    print(f'Waiting for Blender lock: {args.asset}/{args.run_name}', flush=True)
    while True:
        try:
            LOCK.mkdir()
            break
        except FileExistsError:
            time.sleep(1)
    lock_wait = time.monotonic() - wait_start
    owner = LOCK / 'owner.txt'
    proc = None
    handle = None
    samples = []
    reason = None
    ret = None
    initial_free = None
    try:
        owner.write_text(f'r8-topo {args.asset}/{args.run_name} pid={os.getpid()}\n', encoding='utf-8')
        # R8 peers share the lock. External projects and live viewport are not owned here.
        initial_free = commit_free()
        if initial_free <= 3.2 * GIB:
            reason = 'commit_free_preflight'
        else:
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
            with (out / 'blender.log').open('wb') as log:
                started = time.monotonic()
                proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env)
                handle = kernel32.OpenProcess(0x0400 | 0x0010, False, proc.pid)
                if not handle:
                    raise C.WinError(C.get_last_error())
                while proc.poll() is None:
                    elapsed = time.monotonic() - started
                    free = commit_free()
                    try:
                        private = process_private(handle)
                    except OSError:
                        if proc.poll() is None:
                            raise
                        break
                    samples.append({'elapsedMs': round(elapsed * 1000, 2),
                                    'privateBytes': private, 'commitFreeBytes': free})
                    # Stop on a small guard margin to avoid a measured hard-budget breach.
                    if private >= 10.8 * GIB or free <= 3.2 * GIB:
                        reason = 'resource_guard'
                        proc.kill()
                        break
                    if elapsed >= args.timeout:
                        reason = 'timeout'
                        proc.kill()
                        break
                    time.sleep(0.1)
                ret = proc.wait()
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        if handle:
            kernel32.CloseHandle(handle)
        if owner.exists():
            owner.unlink()
        LOCK.rmdir()
        maxima = max((s['privateBytes'] for s in samples), default=0)
        minima = min((s['commitFreeBytes'] for s in samples), default=None)
        result = {'command': command, 'sourceOriginal': str(original), 'sourceCopy': str(source),
                  'sourceExpectedSha256': expected, 'sourceAfterSha256': sha(original),
                  'copyAfterSha256': sha(source), 'lockWaitSeconds': round(lock_wait, 3),
                  'exitCode': ret, 'stopReason': reason, 'sampleIntervalMsRequested': 100,
                  'sampleCount': len(samples), 'peakPrivateGiB': maxima/GIB,
                  'commitFreeGiBAtPreflight': initial_free/GIB if initial_free is not None else None,
                  'minCommitFreeGiB': minima/GIB if minima is not None else None,
                  'hardBudgetObserved': bool(samples and maxima <= 11 * GIB and minima > 3 * GIB),
                  'samples': samples}
        dump(out / 'resource.json', result)
        print(json.dumps({k: v for k, v in result.items() if k != 'samples'}, ensure_ascii=False), flush=True)
    return 0 if ret == 0 and reason is None else 1


if __name__ == '__main__':
    raise SystemExit(main())

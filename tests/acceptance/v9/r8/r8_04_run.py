"""Exclusive Blender runner for R8-04, including the R6 isolated desktop route.

Run with python -B. Each invocation owns the R8 lock and logs 100-ms Windows
process-private-memory and system commit-headroom observations.
"""
import argparse
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[4]
LOCK = Path(r'E:\DSH-R8-20261222\blender.lock')
BLENDER = r'D:\Blender 5.3\blender.exe'
K = c.WinDLL('kernel32', use_last_error=True)
P = c.WinDLL('psapi', use_last_error=True)
GIB = 1024**3
PRIVATE_LIMIT = int(10.8*GIB)
COMMIT_MIN = int(3.2*GIB)


class ProcEntry(c.Structure):
    _fields_ = [('dwSize', w.DWORD), ('cntUsage', w.DWORD), ('th32ProcessID', w.DWORD),
                ('th32DefaultHeapID', c.c_size_t), ('th32ModuleID', w.DWORD), ('cntThreads', w.DWORD),
                ('th32ParentProcessID', w.DWORD), ('pcPriClassBase', w.LONG), ('dwFlags', w.DWORD),
                ('szExeFile', w.WCHAR * 260)]


class ProcessMemory(c.Structure):
    _fields_ = [('cb', w.DWORD), ('PageFaultCount', w.DWORD)] + [
        (name, c.c_size_t) for name in ('PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
        'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage', 'QuotaNonPagedPoolUsage', 'PagefileUsage',
        'PeakPagefileUsage', 'PrivateUsage')]


class Perf(c.Structure):
    _fields_ = [('cb', w.DWORD)] + [(name, c.c_size_t) for name in (
        'CommitTotal', 'CommitLimit', 'CommitPeak', 'PhysicalTotal', 'PhysicalAvailable',
        'SystemCache', 'KernelTotal', 'KernelPaged', 'KernelNonpaged', 'PageSize')] + [
        ('HandleCount', w.DWORD), ('ProcessCount', w.DWORD), ('ThreadCount', w.DWORD)]


K.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
K.CreateToolhelp32Snapshot.restype = w.HANDLE
K.Process32FirstW.argtypes = K.Process32NextW.argtypes = [w.HANDLE, c.POINTER(ProcEntry)]
K.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
K.OpenProcess.restype = w.HANDLE
K.CloseHandle.argtypes = [w.HANDLE]
K.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
P.GetProcessMemoryInfo.argtypes = [w.HANDLE, c.POINTER(ProcessMemory), w.DWORD]
P.GetPerformanceInfo.argtypes = [c.POINTER(Perf), w.DWORD]


def blender_descendants(pid):
    snapshot = K.CreateToolhelp32Snapshot(2, 0)
    if snapshot == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    rows = []
    try:
        row = ProcEntry()
        row.dwSize = c.sizeof(row)
        ok = K.Process32FirstW(snapshot, c.byref(row))
        while ok:
            rows.append((row.th32ProcessID, row.th32ParentProcessID, row.szExeFile.lower()))
            ok = K.Process32NextW(snapshot, c.byref(row))
    finally:
        K.CloseHandle(snapshot)
    owned = {pid}
    while (expanded := owned | {child for child, parent, _ in rows if parent in owned}) != owned:
        owned = expanded
    return [child for child, _, name in rows if child in owned and name == 'blender.exe']


def memory_sample(pids):
    perf = Perf()
    perf.cb = c.sizeof(perf)
    if not P.GetPerformanceInfo(c.byref(perf), c.sizeof(perf)):
        raise c.WinError(c.get_last_error())
    samples = {}
    for pid in pids:
        handle = K.OpenProcess(0x0410, False, pid)
        if not handle:
            continue
        try:
            mem = ProcessMemory()
            mem.cb = c.sizeof(mem)
            if P.GetProcessMemoryInfo(handle, c.byref(mem), c.sizeof(mem)):
                samples[str(pid)] = int(mem.PrivateUsage)
        finally:
            K.CloseHandle(handle)
    return samples, int((perf.CommitLimit-perf.CommitTotal)*perf.PageSize)


def terminate(proc, pids):
    for pid in pids:
        handle = K.OpenProcess(1, False, pid)
        if handle:
            K.TerminateProcess(handle, 137)
            K.CloseHandle(handle)
    if proc.poll() is None:
        proc.terminate()
    proc.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['background', 'hidden'])
    parser.add_argument('script')
    parser.add_argument('logs')
    parser.add_argument('args', nargs=argparse.REMAINDER)
    a = parser.parse_args()
    log = Path(a.logs).resolve()
    log.mkdir(parents=True, exist_ok=True)
    script = str(Path(a.script).resolve())
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    blender_cmd = [BLENDER, '--factory-startup', '--gpu-backend', 'opengl', '-t', '2',
                   '--python-exit-code', '1', '--python', script, '--', *a.args]
    if a.mode == 'background':
        cmd = [BLENDER, '-b', *blender_cmd[1:]]
    else:
        # The same launch-win32.ps1 used by R6's r6_hidden_run.mjs. Direct invocation
        # gives us the actual Blender child PID and explicit thread/GPU arguments.
        cmd = [str(Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'),
               '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File',
               str(ROOT/'targets/three-d/launch-win32.ps1')]
        env['DSH_BLENDER_LAUNCH_EXECUTABLE'] = BLENDER
        env['DSH_BLENDER_LAUNCH_COMMAND'] = subprocess.list2cmdline(blender_cmd)
        env['DSH_BLENDER_LAUNCH_HOST_PID'] = str(os.getpid())
    started = time.monotonic()
    owner_value = f'R8-04 pid={os.getpid()} {a.mode}\n'
    while True:
        try:
            LOCK.mkdir()
        except FileExistsError:
            time.sleep(1)
            continue
        _, commit = memory_sample([])
        if commit > COMMIT_MIN:
            break
        LOCK.rmdir()
        time.sleep(2)
    owner = LOCK/'owner.txt'
    proc = None
    pids = []
    summary = {'command': cmd, 'blenderCommand': blender_cmd, 'lockWaitS': time.monotonic()-started, 'privatePeakB': 0,
               'minCommitFreeB': None, 'sampleCount': 0, 'blenderSamples': 0,
               'memoryLimitB': PRIVATE_LIMIT, 'commitFloorB': COMMIT_MIN, 'violation': None}
    try:
        owner.write_text(owner_value, encoding='utf-8')
        with (log/'stdout.log').open('w', encoding='utf-8') as stdout, (log/'stderr.log').open('w', encoding='utf-8') as stderr, (log/'samples.jsonl').open('w', encoding='utf-8') as samples:
            _, commit = memory_sample([])
            if commit <= COMMIT_MIN:
                raise RuntimeError('commit headroom below guard before launch')
            proc = subprocess.Popen(cmd, stdout=stdout, stderr=stderr, stdin=subprocess.DEVNULL,
                                    cwd=ROOT, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
            launch = time.monotonic()
            while proc.poll() is None:
                tick = time.monotonic()
                pids = blender_descendants(proc.pid)
                private, commit = memory_sample(pids)
                summary['sampleCount'] += 1
                summary['blenderSamples'] += bool(private)
                summary['privatePeakB'] = max(summary['privatePeakB'], sum(private.values()))
                summary['minCommitFreeB'] = min(summary['minCommitFreeB'] or commit, commit)
                samples.write(json.dumps({'elapsedS': tick-launch, 'privateB': private, 'commitFreeB': commit})+'\n')
                if len(pids) > 1 or sum(private.values()) > PRIVATE_LIMIT or commit <= COMMIT_MIN:
                    summary['violation'] = 'process count / memory guard exceeded'
                    terminate(proc, pids)
                    break
                time.sleep(max(0, 0.1-(time.monotonic()-tick)))
            summary['returncode'] = proc.wait()
            summary['elapsedS'] = time.monotonic()-launch
        # The isolated desktop launcher returns 0 when Blender itself fails.
        # Preserve the launcher code separately and require a clean stderr.
        if a.mode == 'hidden' and summary['returncode'] == 0:
            error_text = (log/'stderr.log').read_text(encoding='utf-8', errors='replace')
            if any(marker in error_text for marker in ('Traceback (most recent call last)', 'EXCEPTION_ACCESS_VIOLATION', 'Error: script failed')):
                summary['launcherReturncode'] = 0
                summary['returncode'] = 1
    finally:
        if proc is not None and proc.poll() is None:
            terminate(proc, blender_descendants(proc.pid))
        (log/'usage.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
        if owner.exists() and owner.read_text(encoding='utf-8') == owner_value:
            owner.unlink()
            LOCK.rmdir()
        else:
            raise RuntimeError('lock owner changed; refusing to release')
    print(json.dumps(summary, indent=2))
    return 1 if summary['violation'] or not summary['blenderSamples'] else summary.get('returncode', 1)


if __name__ == '__main__':
    raise SystemExit(main())

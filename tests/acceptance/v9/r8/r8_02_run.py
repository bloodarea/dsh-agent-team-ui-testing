"""Exclusive, resource-bounded Blender background runner for R8-02."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import time

import psutil


LOCK = Path(r'E:\DSH-R8-20261222\blender.lock')
BLENDER = Path(r'D:\Blender 5.3\blender.exe')
GIB = 1024 ** 3


class PerformanceInfo(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD)] + [
        (key, ctypes.c_size_t) for key in (
            'CommitTotal', 'CommitLimit', 'CommitPeak', 'PhysicalTotal', 'PhysicalAvailable',
            'SystemCache', 'KernelTotal', 'KernelPaged', 'KernelNonpaged', 'PageSize')
    ] + [(key, wintypes.DWORD) for key in ('HandleCount', 'ProcessCount', 'ThreadCount')]


def commit_free():
    p = PerformanceInfo()
    p.cb = ctypes.sizeof(p)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(p), p.cb):
        raise ctypes.WinError()
    return int((p.CommitLimit - p.CommitTotal) * p.PageSize)


def run(script, output, arguments):
    output.mkdir(parents=True, exist_ok=True)
    queued = time.monotonic()
    while True:
        try:
            LOCK.mkdir()
            break
        except FileExistsError:
            time.sleep(0.2)
    process = None
    start = time.monotonic()
    report = {'script': str(script), 'arguments': arguments, 'lockWaitSeconds': start - queued,
              'intervalMs': 100, 'privateLimitGiB': 10.8, 'commitFreeLimitGiB': 3.2,
              'peakPrivateBytes': 0, 'peakRssBytes': 0, 'minCommitFreeBytes': None,
              'sampleCount': 0}
    owner = LOCK / 'owner.txt'
    try:
        owner.write_text(f'R8-02 bake pid={os.getpid()}\n{script}\n', encoding='utf-8')
        while commit_free() <= 3.2 * GIB:
            time.sleep(0.5)
        report['launchCommitFreeBytes'] = commit_free()
        report['minCommitFreeBytes'] = report['launchCommitFreeBytes']
        command = [str(BLENDER), '-b', '--factory-startup', '--disable-autoexec', '-t', '4',
                   '--python-exit-code', '1', '--python', str(script), '--', *arguments]
        report['command'] = command
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        with (output / 'blender.log').open('wb') as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env)
            monitored = psutil.Process(process.pid)
            previous_sample = None
            max_sample_gap = 0.0
            total_sample_gap = 0.0
            next_sample = time.monotonic()
            while process.poll() is None:
                sample_time = time.monotonic()
                try:
                    memory = monitored.memory_info()
                except psutil.NoSuchProcess:
                    break
                free = commit_free()
                private = int(memory.private)
                report['sampleCount'] += 1
                if previous_sample is not None:
                    gap = sample_time - previous_sample
                    max_sample_gap = max(max_sample_gap, gap)
                    total_sample_gap += gap
                previous_sample = sample_time
                report['peakPrivateBytes'] = max(report['peakPrivateBytes'], private)
                report['peakRssBytes'] = max(report['peakRssBytes'], int(memory.rss))
                report['minCommitFreeBytes'] = min(report['minCommitFreeBytes'], free)
                if private > 10.8 * GIB or free <= 3.2 * GIB:
                    report['abortReason'] = 'resource guard exceeded'
                    process.kill()
                    break
                next_sample += 0.1
                if next_sample < time.monotonic() - 0.1:
                    next_sample = time.monotonic()
                time.sleep(max(0.0, next_sample - time.monotonic()))
            if report['sampleCount'] > 1:
                report['maxSampleGapMs'] = 1000 * max_sample_gap
                report['meanSampleGapMs'] = 1000 * total_sample_gap / (report['sampleCount'] - 1)
            report['returnCode'] = process.wait()
    except BaseException as exc:
        report['error'] = repr(exc)
        raise
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
        report['elapsedSeconds'] = time.monotonic() - start
        try:
            (output / 'resources.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        finally:
            owner.unlink(missing_ok=True)
            LOCK.rmdir()
    return report['returnCode']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('script', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    raise SystemExit(run(args.script.resolve(), args.output.resolve(), args.arguments))

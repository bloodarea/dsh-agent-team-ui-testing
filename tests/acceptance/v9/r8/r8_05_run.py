"""Offline R8-05 runner. All Blender invocations hold the shared R8 lock.

Usage: python -B tests/acceptance/v9/r8/r8_05_run.py audit|render
"""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[4]
R8 = Path(r"E:\DSH-R8-20261222")
ALT = Path(r"E:\DSH-R8-20262222\scene")
OUT = ALT if ALT.is_dir() else R8 / "scene"
LOCK = R8 / "blender.lock"
BLENDER = Path(r"D:\Blender 5.3\blender.exe")
SCRIPT = Path(__file__).with_name("r8_05_scene.py")
SCENES = ("classroom", "canteen", "dorm-building", "dorm-interior", "sports-field", "teaching-building")
GIB = 1024 ** 3
PRIVATE_LIMIT_GIB = 10.8
COMMIT_FREE_GIB = 3.2


class PerformanceInformation(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in (
            "CommitTotal", "CommitLimit", "CommitPeak", "PhysicalTotal", "PhysicalAvailable",
            "SystemCache", "KernelTotal", "KernelPaged", "KernelNonpaged", "PageSize"
        )
    ] + [(name, wintypes.DWORD) for name in ("HandleCount", "ProcessCount", "ThreadCount")]


class ProcessMemoryCountersEx(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in (
            "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage", "PrivateUsage"
        )
    ]


PSAPI = ctypes.WinDLL("psapi", use_last_error=True)
KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)
KERNEL.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
KERNEL.OpenProcess.restype = wintypes.HANDLE
KERNEL.CloseHandle.argtypes = [wintypes.HANDLE]
PSAPI.GetPerformanceInfo.argtypes = [ctypes.POINTER(PerformanceInformation), wintypes.DWORD]
PSAPI.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCountersEx), wintypes.DWORD]


def commit_free():
    info = PerformanceInformation()
    info.cb = ctypes.sizeof(info)
    if not PSAPI.GetPerformanceInfo(ctypes.byref(info), info.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return (info.CommitLimit - info.CommitTotal) * info.PageSize


def private_bytes(handle):
    counters = ProcessMemoryCountersEx()
    counters.cb = ctypes.sizeof(counters)
    if not PSAPI.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return counters.PrivateUsage


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(mode, names):
    tag = mode + "_" + "_".join(names)
    log_dir = OUT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    command = [str(BLENDER), "-b", "--factory-startup", "--gpu-backend", "opengl", "-t", "2",
               "--python-exit-code", "1", "--python", str(SCRIPT), "--", mode, "--out", str(OUT), *names]
    start_wait = time.monotonic()
    while True:
        try:
            LOCK.mkdir()
        except FileExistsError:
            time.sleep(0.5)
            continue
        try:
            available = commit_free() > COMMIT_FREE_GIB * GIB
        except Exception:
            LOCK.rmdir()
            raise
        if available:
            break
        LOCK.rmdir()
        time.sleep(2)
    report = {"mode": mode, "scenes": names, "command": command,
              "waitSeconds": time.monotonic() - start_wait, "sampleIntervalSeconds": 0.1,
              "privateLimitGiB": PRIVATE_LIMIT_GIB, "commitFreeRequiredGtGiB": COMMIT_FREE_GIB, "samples": []}
    process = None
    handle = None
    try:
        (LOCK / "owner.txt").write_text(f"r8-scene {tag} runner_pid={os.getpid()}\n", encoding="utf-8")
        if commit_free() <= COMMIT_FREE_GIB * GIB:
            raise RuntimeError(f"system commit free <={COMMIT_FREE_GIB} GiB before Blender launch")
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        start = time.monotonic()
        with (log_dir / (tag + ".log")).open("w", encoding="utf-8") as log:
            process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            handle = KERNEL.OpenProcess(0x1000 | 0x0400 | 0x0010, False, process.pid)
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            while process.poll() is None:
                try:
                    private = private_bytes(handle)
                except OSError:
                    if process.poll() is not None:
                        break
                    raise
                free = commit_free()
                elapsed = time.monotonic() - start
                report["samples"].append([round(elapsed, 4), private, free])
                if private > PRIVATE_LIMIT_GIB * GIB or free <= COMMIT_FREE_GIB * GIB or elapsed > 420:
                    raise RuntimeError(f"resource/time guard: private={private/GIB:.3f} GiB, commit_free={free/GIB:.3f} GiB, t={elapsed:.1f}s")
                time.sleep(0.1)
            report["returnCode"] = process.wait()
        report["elapsedSeconds"] = time.monotonic() - start
    except Exception as exc:
        report["failure"] = repr(exc)
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
        report["returnCode"] = process.returncode if process is not None else None
    finally:
        if handle:
            KERNEL.CloseHandle(handle)
        samples = report["samples"]
        report["peakPrivateGiB"] = max((x[1] for x in samples), default=0) / GIB
        report["minCommitFreeGiB"] = min((x[2] for x in samples), default=0) / GIB
        dump(log_dir / (tag + ".resources.json"), report)
        (LOCK / "owner.txt").unlink(missing_ok=True)
        LOCK.rmdir()
    print(tag, "returnCode", report.get("returnCode"), "failure", report.get("failure"), flush=True)
    return report.get("returnCode") == 0 and "failure" not in report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("audit", "render", "repair"))
    parser.add_argument("scenes", nargs="*")
    args = parser.parse_args()
    names = args.scenes or list(SCENES)
    if not set(names).issubset(SCENES):
        parser.error("unknown scene name")
    if args.mode == "repair" and names != ["sports-field"]:
        parser.error("repair is scoped to sports-field")
    OUT.mkdir(parents=True, exist_ok=True)
    if args.mode == "audit":
        success = run(args.mode, names)
    else:
        success = all([run(args.mode, [name]) for name in names])
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()

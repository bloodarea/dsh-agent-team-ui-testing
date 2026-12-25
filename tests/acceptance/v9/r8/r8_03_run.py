"""Run offline R8-03 Blender probes under the common R8 process budget."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

from r8_01_run import (BLENDER, GIB, LOCK, commit_free, kernel32,
                       process_private, sha)


WORK = Path(os.environ.get('DSH_R8_WORK', r'E:\DSH-R8-20261222\tex')).expanduser().resolve()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('name')
    parser.add_argument('script', type=Path)
    parser.add_argument('--timeout', type=float, default=900)
    parser.add_argument('script_args', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    out = WORK / args.name
    out.mkdir(parents=True, exist_ok=False)
    script_args = args.script_args
    if script_args and script_args[0] == '--':
        script_args = script_args[1:]
    command = [str(BLENDER), '-b', '--factory-startup', '--gpu-backend', 'opengl',
               '-t', '4', '--python-exit-code', '1', '--python', str(args.script.resolve()),
               '--', *script_args, '--out', str(out)]
    wait_started = time.monotonic()
    print(f'Waiting for Blender lock: texture/{args.name}', flush=True)
    while True:
        try:
            LOCK.mkdir()
            break
        except FileExistsError:
            time.sleep(1)
    lock_wait = time.monotonic() - wait_started
    owner = LOCK / 'owner.txt'
    proc = handle = None
    samples = []
    code = reason = None
    try:
        owner.write_text(f'r8-tex {args.name} pid={os.getpid()}\n', encoding='utf-8')
        if commit_free() <= 3.2 * GIB:
            reason = 'commit_free_preflight'
        else:
            with (out / 'blender.log').open('wb') as log:
                started = time.monotonic()
                proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                        env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
                handle = kernel32.OpenProcess(0x0400 | 0x0010, False, proc.pid)
                if not handle:
                    raise OSError('Unable to open Blender process for resource measurement')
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
                    if private >= 10.8 * GIB or free <= 3.2 * GIB:
                        reason = 'resource_guard'
                        proc.kill()
                        break
                    if elapsed >= args.timeout:
                        reason = 'timeout'
                        proc.kill()
                        break
                    time.sleep(0.1)
                code = proc.wait()
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        if handle:
            kernel32.CloseHandle(handle)
        if owner.exists():
            owner.unlink()
        LOCK.rmdir()
        peak = max((s['privateBytes'] for s in samples), default=0)
        free = min((s['commitFreeBytes'] for s in samples), default=0)
        result = {'command': command, 'lockWaitSeconds': round(lock_wait, 3),
                  'exitCode': code, 'stopReason': reason, 'sampleIntervalMsRequested': 100,
                  'sampleCount': len(samples), 'peakPrivateGiB': peak / GIB,
                  'minCommitFreeGiB': free / GIB,
                  'hardBudgetObserved': bool(samples and peak <= 11 * GIB and free > 3 * GIB),
                  'samples': samples}
        (out / 'resource.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps({k: v for k, v in result.items() if k != 'samples'}), flush=True)
    return 0 if code == 0 and reason is None else 1


if __name__ == '__main__':
    raise SystemExit(main())

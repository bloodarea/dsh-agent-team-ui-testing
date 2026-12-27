"""preflight.v1 — host resource measurement, budget refusal and license table.

Measures memory, disk, process peaks (Windows API supported), optional VRAM
via `nvidia-smi --query-gpu` (read-only query; never starts a GPU workload),
validates a model/license table, and refuses to proceed when any configured
free-resource budget is below its threshold. Only `measure` runs a supplied command.
"""

import argparse
import ctypes
import datetime
import json
import math
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import time

SCHEMA = 'preflight.v1'
TOOL_VERSION = '1.0'

MB = 1024 * 1024


def sha256_file(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tool_sha256():
    return sha256_file(Path(__file__))


def _round(value, digits=3):
    if value is None:
        return None
    value = float(value)
    if not math.isfinite(value):
        return None
    return round(value, digits)


# ---------------------------------------------------------------------------
# Windows / portable resource probes

class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ('dwLength', ctypes.c_ulong),
        ('dwMemoryLoad', ctypes.c_ulong),
        ('ullTotalPhys', ctypes.c_ulonglong),
        ('ullAvailPhys', ctypes.c_ulonglong),
        ('ullTotalPageFile', ctypes.c_ulonglong),
        ('ullAvailPageFile', ctypes.c_ulonglong),
        ('ullTotalVirtual', ctypes.c_ulonglong),
        ('ullAvailVirtual', ctypes.c_ulonglong),
        ('ullAvailExtendedVirtual', ctypes.c_ulonglong),
    ]


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ('cb', ctypes.c_ulong),
        ('PageFaultCount', ctypes.c_ulong),
        ('PeakWorkingSetSize', ctypes.c_size_t),
        ('WorkingSetSize', ctypes.c_size_t),
        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
        ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
        ('PagefileUsage', ctypes.c_size_t),
        ('PeakPagefileUsage', ctypes.c_size_t),
    ]


def read_memory():
    """Total/available physical memory in MB, without touching GPU."""
    if os.name == 'nt':
        try:
            status = _MemoryStatusEx()
            status.dwLength = ctypes.sizeof(_MemoryStatusEx)
            ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            if not ok:
                raise OSError('GlobalMemoryStatusEx failed')
            return {
                'status': 'ok', 'source': 'GlobalMemoryStatusEx',
                'totalMb': _round(status.ullTotalPhys / MB),
                'availableMb': _round(status.ullAvailPhys / MB),
                'loadPercent': int(status.dwMemoryLoad),
                'pageFileTotalMb': _round(status.ullTotalPageFile / MB),
                'pageFileAvailableMb': _round(status.ullAvailPageFile / MB),
            }
        except Exception as exc:
            return {'status': 'unavailable', 'source': 'GlobalMemoryStatusEx',
                    'reason': str(exc)}
    meminfo = Path('/proc/meminfo')
    if meminfo.is_file():
        values = {}
        for line in meminfo.read_text().splitlines():
            if ':' in line:
                key, _, rest = line.partition(':')
                parts = rest.strip().split()
                if parts and parts[0].isdigit():
                    values[key] = int(parts[0]) / 1024.0
        if 'MemTotal' in values and 'MemAvailable' in values:
            return {'status': 'ok', 'source': '/proc/meminfo',
                    'totalMb': _round(values['MemTotal']),
                    'availableMb': _round(values['MemAvailable']),
                    'loadPercent': _round(100.0 * (1 - values['MemAvailable'] / values['MemTotal']), 1)}
    return {'status': 'unavailable', 'source': 'unknown',
            'reason': 'no supported memory probe on this platform'}


def read_process_memory(handle=None):
    """Current process or supplied Windows handle's working set and peak."""
    if os.name == 'nt':
        try:
            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
            kernel32 = ctypes.windll.kernel32
            if handle is None:
                handle = kernel32.GetCurrentProcess()
            try:
                psapi = ctypes.windll.psapi
                get_info = psapi.GetProcessMemoryInfo
            except Exception:
                get_info = kernel32.K32GetProcessMemoryInfo
            get_info.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessMemoryCounters),
                                 ctypes.c_ulong]
            get_info.restype = ctypes.c_int
            ok = get_info(handle, ctypes.byref(counters), counters.cb)
            if not ok:
                raise OSError('GetProcessMemoryInfo failed')
            return {
                'status': 'ok', 'source': 'Win32 GetProcessMemoryInfo',
                'workingSetMb': _round(counters.WorkingSetSize / MB),
                'peakWorkingSetMb': _round(counters.PeakWorkingSetSize / MB),
                'pagefileMb': _round(counters.PagefileUsage / MB),
                'peakPagefileMb': _round(counters.PeakPagefileUsage / MB),
                'pageFaults': int(counters.PageFaultCount),
            }
        except Exception as exc:
            return {'status': 'unavailable', 'source': 'Win32 GetProcessMemoryInfo',
                    'reason': str(exc)}
    try:
        import resource
        usage = resource.getrusage(resource.RUSAGE_SELF)
        peak = usage.ru_maxrss
        # Linux reports KiB, macOS reports bytes.
        divisor = 1024.0 if sys.platform.startswith('linux') else MB
        return {'status': 'ok', 'source': 'getrusage',
                'workingSetMb': None,
                'peakWorkingSetMb': _round(peak / divisor),
                'pagefileMb': None, 'peakPagefileMb': None, 'pageFaults': int(usage.ru_majflt)}
    except Exception as exc:
        return {'status': 'unavailable', 'source': 'getrusage', 'reason': str(exc)}


def read_disk(path='.'):
    path = Path(path).resolve()
    usage = shutil.disk_usage(path)
    return {'status': 'ok', 'path': str(path),
            'totalMb': _round(usage.total / MB),
            'usedMb': _round(usage.used / MB),
            'freeMb': _round(usage.free / MB)}


def read_vram(timeout=5):
    """Read GPU memory via nvidia-smi read-only query; never loads a model."""
    exe = shutil.which('nvidia-smi')
    if not exe:
        return {'status': 'unavailable', 'reason': 'nvidia-smi not found on PATH',
                'gpus': [], 'totalMb': None, 'freeMb': None}
    cmd = [exe, '--query-gpu=index,name,memory.total,memory.free,memory.used,utilization.gpu',
           '--format=csv,noheader,nounits']
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as exc:
        return {'status': 'unavailable', 'reason': f'nvidia-smi failed: {exc}',
                'gpus': [], 'totalMb': None, 'freeMb': None}
    if proc.returncode != 0:
        return {'status': 'unavailable', 'reason':
                f'nvidia-smi exit {proc.returncode}: {proc.stderr.strip()[:200]}',
                'gpus': [], 'totalMb': None, 'freeMb': None}
    gpus = []
    for line in proc.stdout.splitlines():
        parts = [p.strip() for p in line.split(',')]
        if len(parts) < 6:
            continue
        try:
            gpus.append({
                'index': int(parts[0]), 'name': parts[1],
                'totalMb': _round(float(parts[2])),
                'freeMb': _round(float(parts[3])),
                'usedMb': _round(float(parts[4])),
                'utilizationGpuPercent': _round(float(parts[5])),
            })
        except ValueError:
            continue
    if not gpus:
        return {'status': 'unavailable', 'reason': 'nvidia-smi returned no GPU rows',
                'gpus': [], 'totalMb': None, 'freeMb': None}
    return {'status': 'ok', 'source': 'nvidia-smi --query-gpu',
            'gpus': gpus,
            'totalMb': _round(sum(g['totalMb'] for g in gpus)),
            'freeMb': _round(sum(g['freeMb'] for g in gpus)),
            'minGpuFreeMb': _round(min(g['freeMb'] for g in gpus)),
            'gpuCount': len(gpus)}


def _linux_peak(pid):
    """Linux only exposes this while the process is alive."""
    try:
        for line in Path(f'/proc/{pid}/status').read_text(errors='replace').splitlines():
            if line.startswith('VmHWM:'):
                return _round(float(line.split()[1]) / 1024)
    except (OSError, ValueError):
        pass
    return None


class _WindowsJob:
    """Keep launcher descendants in scope even for a Python venv redirector."""
    def __init__(self, child):
        self.kernel = ctypes.windll.kernel32
        self.kernel.CreateJobObjectW.restype = ctypes.c_void_p
        self.kernel.OpenProcess.restype = ctypes.c_void_p
        self.handle = ctypes.c_void_p(self.kernel.CreateJobObjectW(None, None))
        self.direct = ctypes.c_void_p(int(child._handle))  # borrowed Popen handle
        self.pid = child.pid
        self.members = {}
        if not self.handle:
            raise ctypes.WinError()
        # Assign before resuming so even a fast launcher cannot escape the job.
        if not self.kernel.AssignProcessToJobObject(self.handle, self.direct):
            error = ctypes.WinError()
            self.kernel.CloseHandle(self.handle)
            raise error

    def resume(self):
        if ctypes.windll.ntdll.NtResumeProcess(self.direct) != 0:
            raise OSError('NtResumeProcess failed')

    def peaks(self):
        # JOBOBJECT_BASIC_PROCESS_ID_LIST starts with two DWORDs, then ULONG_PTRs.
        buf = ctypes.create_string_buffer(8 + ctypes.sizeof(ctypes.c_size_t) * 1024)
        if not self.kernel.QueryInformationJobObject(self.handle, 3, buf, len(buf), None):
            raise ctypes.WinError()
        count = ctypes.c_ulong.from_buffer(buf, 4).value
        pids = (ctypes.c_size_t * count).from_buffer(buf, 8)
        for pid in pids:
            if pid != self.pid and pid not in self.members:
                handle = ctypes.c_void_p(self.kernel.OpenProcess(0x1000 | 0x10, False, pid))
                if handle:
                    self.members[pid] = handle
        # A retained handle also yields the final peak after process exit.
        peaks = {self.pid: read_process_memory(self.direct).get('peakWorkingSetMb')}
        for pid, handle in list(self.members.items()):
            peaks[pid] = read_process_memory(handle).get('peakWorkingSetMb')
            if pid not in pids:
                self.kernel.CloseHandle(self.members.pop(pid))
        return peaks

    def close(self):
        try:
            if not self.kernel.TerminateJobObject(self.handle, 1):
                raise ctypes.WinError()
        finally:
            for handle in self.members.values():
                self.kernel.CloseHandle(handle)
            self.kernel.CloseHandle(self.handle)


def sample_process_peak(duration_ms=0, interval_ms=100):
    """Sample this process working set; returns observed peak, not a GPU claim."""
    start = read_process_memory()
    peak = start.get('peakWorkingSetMb') if start.get('status') == 'ok' else None
    current = start.get('workingSetMb')
    samples = 1
    started = time.monotonic()
    deadline = started + max(0, duration_ms) / 1000.0
    while duration_ms > 0 and time.monotonic() < deadline:
        time.sleep(min(interval_ms / 1000.0, max(0.0, deadline - time.monotonic())))
        now = read_process_memory()
        samples += 1
        if now.get('status') == 'ok':
            current = now.get('workingSetMb')
            if now.get('peakWorkingSetMb') is not None:
                peak = max(peak or 0.0, now['peakWorkingSetMb'])
    elapsed_ms = _round((time.monotonic() - started) * 1000.0, 1)
    return {
        'status': start.get('status'), 'source': start.get('source'),
        'durationMsRequested': int(duration_ms), 'elapsedMs': elapsed_ms,
        'intervalMs': int(interval_ms), 'samples': samples,
        'startWorkingSetMb': start.get('workingSetMb'),
        'endWorkingSetMb': current, 'peakWorkingSetMb': peak,
        'apiPeakWorkingSetMb': start.get('peakWorkingSetMb'),
    }


# ---------------------------------------------------------------------------
# Budget checks

def evaluate_budget(resources, budget):
    """Refuse when any configured free-resource requirement is not met."""
    if budget is None:
        budget = {}
    if not isinstance(budget, dict):
        raise ValueError('budget must be a JSON object')
    allowed = {'minFreeRamMb', 'minFreeDiskMb', 'minFreeVramMb', 'maxProcessPeakMb'}
    unknown = set(budget) - allowed
    if unknown:
        raise ValueError(f'unknown budget keys: {sorted(unknown)}')
    checks = []
    refusals = []
    warnings = []
    for key, value in budget.items():
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or value < 0:
            raise ValueError(f'invalid budget value for {key}: {value!r}')
        budget[key] = float(value)

    def add(name, observed, required, status='ok', detail=None):
        entry = {'resource': name, 'observedMb': observed, 'requiredMb': required,
                 'ok': status == 'ok',
                 'detail': status if status != 'ok' else None,
                 'reason': detail}
        checks.append(entry)
        if status != 'ok':
            refusals.append(entry)

    if 'minFreeRamMb' in budget and budget['minFreeRamMb'] > 0:
        mem = resources.get('memory', {})
        if mem.get('status') != 'ok' or mem.get('availableMb') is None:
            add('memory', None, budget['minFreeRamMb'], 'unavailable',
                mem.get('reason', 'memory probe unavailable'))
        elif mem['availableMb'] < budget['minFreeRamMb']:
            add('memory', mem['availableMb'], budget['minFreeRamMb'], 'below_budget')
        else:
            add('memory', mem['availableMb'], budget['minFreeRamMb'])
    if 'minFreeDiskMb' in budget and budget['minFreeDiskMb'] > 0:
        disk = resources.get('disk', {})
        observed = disk.get('freeMb')
        if observed is None:
            add('disk', None, budget['minFreeDiskMb'], 'unavailable')
        elif observed < budget['minFreeDiskMb']:
            add('disk', observed, budget['minFreeDiskMb'], 'below_budget')
        else:
            add('disk', observed, budget['minFreeDiskMb'])
    if 'minFreeVramMb' in budget and budget['minFreeVramMb'] > 0:
        vram = resources.get('vram', {})
        if vram.get('status') != 'ok':
            add('vram', None, budget['minFreeVramMb'], 'unavailable',
                vram.get('reason', 'vram probe unavailable'))
        else:
            observed = vram.get('minGpuFreeMb', vram.get('freeMb'))
            if observed is None or observed < budget['minFreeVramMb']:
                add('vram', observed, budget['minFreeVramMb'], 'below_budget')
            else:
                add('vram', observed, budget['minFreeVramMb'])
    if 'maxProcessPeakMb' in budget and budget['maxProcessPeakMb'] > 0:
        proc = resources.get('process', {})
        observed = proc.get('peakWorkingSetMb')
        if observed is None:
            add('process_peak', None, budget['maxProcessPeakMb'], 'unavailable')
        elif observed > budget['maxProcessPeakMb']:
            add('process_peak', observed, budget['maxProcessPeakMb'], 'above_budget')
        else:
            add('process_peak', observed, budget['maxProcessPeakMb'])
    if not checks:
        warnings.append('no active budget thresholds supplied')
    return {'ok': not refusals, 'budget': budget, 'checks': checks,
            'refusals': refusals, 'warnings': warnings,
            'stopOnRefusal': True}


# ---------------------------------------------------------------------------
# License table

LICENSE_COLUMNS = ('id', 'name', 'license', 'source', 'offline', 'vramMb',
                   'assetSizeCompatibility', 'status', 'notes')
COMPAT_VALUES = {'compatible', 'incompatible', 'unknown'}
STATUS_VALUES = {'verified', 'candidate', 'blocked'}


def validate_license_table(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError('license table must be a non-empty list')
    seen = set()
    normalized = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f'license row {index} must be an object')
        missing = [c for c in LICENSE_COLUMNS if c not in row and c != 'notes']
        if missing:
            raise ValueError(f'license row {index} missing fields: {missing}')
        rid = row['id']
        if not isinstance(rid, str) or not rid.strip():
            raise ValueError(f'license row {index} has invalid id')
        if rid in seen:
            raise ValueError(f'duplicate license id: {rid}')
        seen.add(rid)
        if row['status'] not in STATUS_VALUES:
            raise ValueError(f'{rid}: invalid status {row["status"]!r}')
        if row['offline'] not in (True, False, None):
            raise ValueError(f'{rid}: offline must be true/false/null')
        if row['vramMb'] is not None:
            if isinstance(row['vramMb'], bool) or not isinstance(row['vramMb'], (int, float)) \
                    or not math.isfinite(row['vramMb']) or row['vramMb'] < 0:
                raise ValueError(f'{rid}: vramMb must be a non-negative number or null')
        if row['assetSizeCompatibility'] not in COMPAT_VALUES and \
                row['assetSizeCompatibility'] is not None:
            raise ValueError(f'{rid}: invalid assetSizeCompatibility')
        resolved = (
            isinstance(row['license'], str) and row['license'].strip().lower() not in ('', 'unknown', 'unverified', 'tbd')
            and isinstance(row['source'], str) and bool(row['source'].strip())
            and isinstance(row['offline'], bool)
            and isinstance(row['vramMb'], (int, float)) and not isinstance(row['vramMb'], bool)
            and row['assetSizeCompatibility'] in ('compatible', 'incompatible')
        )
        if row['status'] == 'verified' and not resolved:
            raise ValueError(f'{rid}: status verified requires resolved license/source/offline/vramMb/assetSizeCompatibility')
        notes = row.get('notes', '')
        if not isinstance(notes, str):
            raise ValueError(f'{rid}: notes must be a string')
        normalized.append({**row, 'notes': notes, 'resolved': bool(resolved)})
    counts = {status: sum(1 for r in normalized if r['status'] == status)
              for status in sorted(STATUS_VALUES)}
    return {'ok': True, 'count': len(normalized), 'counts': counts, 'rows': normalized}


def default_license_table():
    """Local audit, not a grant of permission. MiB values cite historical samples."""
    return [
        {'id': 'quad-retopology', 'name': 'quad-retopology (reference skill)',
         'license': 'unknown', 'source': 'https://github.com/YILING0013/quad-retopology (references/quad-retopology/README.md)',
         'offline': True, 'vramMb': 0, 'assetSizeCompatibility': 'unknown',
         'status': 'candidate',
         'notes': '本地顶层缺 LICENSE，SKILL/README 未找到 MIT 声明。0 仅指纯 CPU 自测，无真人尺寸验证。'},
        {'id': 'smpl', 'name': 'SMPL', 'license': 'unknown',
         'source': 'https://smpl.is.tue.mpg.de/', 'offline': None,
         'vramMb': None, 'assetSizeCompatibility': 'unknown', 'status': 'candidate',
         'notes': '未核实注册授权与模型条款。不能以 SMPL-H 或 SMPL-X 代替 SMPL 授权。'},
        {'id': 'smpl-x', 'name': 'SMPL-X v1.1', 'license': 'MPI non-commercial research (registration and version to verify)',
         'source': 'https://smpl-x.is.tue.mpg.de/ + models/human/smplx/ARCHIVE.md + SMPLer-X/common/utils/smplx/LICENSE',
         'offline': True, 'vramMb': None, 'assetSizeCompatibility': 'unknown', 'status': 'candidate',
         'notes': '本地 10475 顶点模板。随附软件协议为单用户非转让，仅非商业科研/教育/艺术，商用或第三方提供需另核。未做头肩裁取或权重保留测试。'},
        {'id': 'smpler-x', 'name': 'SMPLer-X-L32', 'license': 'S-Lab License 1.0 (code), weights and SMPL-X separately governed',
         'source': 'https://huggingface.co/caizhongang/SMPLer-X + SMPLer-X/LICENSE', 'offline': True,
         'vramMb': 9975.4, 'assetSizeCompatibility': 'incompatible', 'status': 'candidate',
         'notes': '代码限非商用、留版权和免责声明、不得擅用姓名背书。权重授权未核。ai-3d-assets-env 历史全身 10.46 GB 折算 MiB，非本轮实测。全身估计不适用于本次截断头肩。'},
        {'id': 'hmr-flowhmr', 'name': 'FlowHMR-0.46B latest', 'license': 'Apache-2.0 (code), FlowHMR Model Weights License',
         'source': 'https://huggingface.co/fafsaf1/flowhmr-0.46B + models/human/flowhmr-0.46b/LICENSE + flowhmr/LICENSE',
         'offline': True, 'vramMb': None, 'assetSizeCompatibility': 'incompatible', 'status': 'candidate',
         'notes': '权重限非商业教育/研究/非营利，保留来源和许可。第三方预训练件、SMPL-H 另核。视频动捕管线与头肩静帧不匹配，12 GiB 卡可运行不代表峰值。'},
        {'id': 'hunyuan3d', 'name': 'Hunyuan3D-2mv FP16',
         'license': 'Tencent Hunyuan 3D 2.0 Community License Agreement (2025-01-21) + AUP',
         'source': 'https://huggingface.co/tencent/Hunyuan3D-2mv + models/3d/hunyuan3d-2mv/LICENSE §§1,3–6, Exhibit A',
         'offline': True, 'vramMb': 5560.0, 'assetSizeCompatibility': 'unknown', 'status': 'candidate',
         'notes': '地域排除欧盟、英国、韩国，限制含输出。版本发布日之前一个自然月全部产品/服务 MAU >100 万须腾讯另行明确授权。禁止以输出改进其他 AI（本模型及其衍生模型除外）。分发须核协议副本、修改标示、Notice 和服务主体披露，公开内容须显著标示 AI 生成。未核具体主体授权。ai-3d-assets-env 历史峰值 5.83 GB 折算 MiB，本轮另见 measurement.json，归一化白模须校准尺度，无原始权重可继承。'},
    ]


def _md_cell(value):
    if value is None:
        return 'unknown'
    if isinstance(value, bool):
        return '是' if value else '否'
    return str(value).replace('|', '\\|').replace('\n', ' ')


def license_markdown(rows):
    header = ['id', '名称', '许可', '来源', '离线', '显存(MB)', '资产尺寸兼容', '状态', '备注']
    lines = ['| ' + ' | '.join(header) + ' |',
             '|' + '|'.join(['---'] * len(header)) + '|']
    for r in rows:
        lines.append('| ' + ' | '.join([
            _md_cell(r['id']), _md_cell(r['name']), _md_cell(r['license']),
            _md_cell(r['source']), _md_cell(r['offline']), _md_cell(r['vramMb']),
            _md_cell(r['assetSizeCompatibility']), _md_cell(r['status']),
            _md_cell(r.get('notes', '')),
        ]) + ' |')
    return '\n'.join(lines) + '\n'


# ---------------------------------------------------------------------------
# Full preflight report

def run_preflight(probe_path='.', budget=None, license_rows=None, sample_ms=0):
    probe_path = Path(probe_path).resolve()
    resources = {
        'memory': read_memory(),
        'disk': read_disk(probe_path),
        'process': read_process_memory(),
        'vram': read_vram(),
        'cpu': {'status': 'ok', 'logicalCount': os.cpu_count(),
                'platform': platform.platform(), 'machine': platform.machine(),
                'python': sys.version.split()[0]},
    }
    process_sample = sample_process_peak(duration_ms=sample_ms, interval_ms=100) if sample_ms > 0 else None
    if process_sample and process_sample.get('peakWorkingSetMb') is not None:
        resources['process']['peakWorkingSetMb'] = max(
            resources['process'].get('peakWorkingSetMb') or 0.0,
            process_sample['peakWorkingSetMb'])
        resources['process']['sampledPeakWorkingSetMb'] = process_sample['peakWorkingSetMb']
    if license_rows is None:
        license_rows = default_license_table()
    licenses = validate_license_table(license_rows)
    budget_eval = evaluate_budget(resources, budget or {})
    verdict = 'allow' if budget_eval['ok'] else 'refuse'
    return {
        'schema': SCHEMA, 'toolVersion': TOOL_VERSION, 'toolSha256': tool_sha256(),
        'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
        'probePath': str(probe_path),
        'resources': resources,
        'processSample': process_sample,
        'budget': budget or {},
        'budgetEvaluation': budget_eval,
        'licenses': {'count': licenses['count'], 'counts': licenses['counts'],
                     'rows': licenses['rows'], 'markdown': license_markdown(licenses['rows'])},
        'ok': budget_eval['ok'],
        'verdict': verdict,
        'stopOnBudgetRefusal': True,
        'limitations': [
            'VRAM is read only when nvidia-smi is available; otherwise status=unavailable, never guessed',
            'process peak is this preflight process (PeakWorkingSetSize on Windows), not a model run peak',
            'license rows without local verification stay candidate; no model was installed or executed',
        ],
    }


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                    encoding='utf-8')
    return path


def _sample_child(child, job, out, started, deadline, result, exited):
    now = time.monotonic()
    peaks = job.peaks() if job else {child.pid: _linux_peak(child.pid)}
    # The final handle read covers peaks between polls. Avoid attributing new
    # host readings (or a late GPU query timeout) to a process that has exited.
    final = exited and bool(result['samples'])
    memory = {} if final else read_memory()
    disk = {} if final else read_disk(out)
    remaining = deadline - time.monotonic()
    if final:
        vram = {'status': 'not_sampled'}
    elif remaining > 0:
        vram = read_vram(timeout=min(5, remaining))
    else:
        vram = {'status': 'unavailable', 'reason': 'deadline reached'}
    used = [g['usedMb'] for g in vram.get('gpus', [])]
    sample = {
        'elapsedMs': _round((now - started) * 1000, 1), 'processPeaksMb': peaks, 'exited': exited,
        'availableRamMb': memory.get('availableMb'), 'freeDiskMb': disk.get('freeMb'),
        'vramStatus': vram['status'], 'freeVramMb': vram.get('minGpuFreeMb'),
        'usedVramMb': sum(used) if used else None,
    }
    if vram.get('reason'):
        sample['vramReason'] = vram['reason']
    result['samples'].append(sample)
    for key, value, select in (
            ('minAvailableRamMb', sample['availableRamMb'], min),
            ('minFreeDiskMb', sample['freeDiskMb'], min),
            ('minFreeVramMb', sample['freeVramMb'], min),
            ('peakUsedVramMb', sample['usedVramMb'], max),
            ('directProcessPeakWorkingSetMb', peaks[child.pid], max),
            ('processPeakWorkingSetMb', max((p for p in peaks.values() if p is not None),
                                            default=None), max)):
        if value is not None:
            result[key] = value if result[key] is None else select(result[key], value)
    resources = {'memory': memory, 'vram': vram, 'disk': disk,
                 'process': {'peakWorkingSetMb': result['processPeakWorkingSetMb']}}
    budget = result['runtimeBudget']
    if final:
        budget = {'maxProcessPeakMb': budget['maxProcessPeakMb']}
    return evaluate_budget(resources, budget)['refusals']


def _monitor(child, args, started, result):
    deadline = started + args.timeout_s
    job = None
    try:
        if os.name == 'nt':
            job = _WindowsJob(child)
            job.resume()
        while True:
            tick = time.monotonic()
            exited = child.poll() is not None
            if tick >= deadline and not exited:
                return 'timeout'
            result['refusals'] = _sample_child(child, job, args.out, started, deadline, result, exited)
            if not exited and time.monotonic() >= deadline and child.poll() is None:
                return 'timeout'
            if result['refusals']:
                return 'budget_exceeded'
            if exited:
                return 'completed' if child.returncode == 0 else 'failed'
            wait = min(deadline, tick + args.interval_ms / 1000) - time.monotonic()
            try:
                child.wait(timeout=max(0, wait))
            except subprocess.TimeoutExpired:
                pass
    finally:
        try:
            if job:
                job.close()
            elif os.name != 'nt' and child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        finally:
            if child.poll() is None:
                child.kill()
            result['exitCode'] = child.wait(timeout=5)
            result['elapsedMs'] = _round((time.monotonic() - started) * 1000, 1)


def measure(args, budget):
    if not isinstance(budget, dict):
        raise ValueError('budget must be a JSON object')
    if not math.isfinite(args.timeout_s) or args.timeout_s <= 0 or args.interval_ms <= 0:
        raise ValueError('timeout and interval must be finite and positive')
    if len(args.argv) < 2 or args.argv[0] != '--':
        raise ValueError('measure requires -- CMD ...')
    runtime = {'minFreeRamMb': args.reserve_ram_mb, 'minFreeVramMb': args.reserve_vram_mb,
               'maxProcessPeakMb': budget.get('maxProcessPeakMb', 0)}
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    report = run_preflight(out, budget)
    # Startup headroom and runtime reserve are separate. Both must be available now.
    reserve = evaluate_budget(report['resources'], {k: v for k, v in runtime.items()
                                                     if k != 'maxProcessPeakMb'})
    report['runtimeBudgetEvaluation'] = reserve
    if not reserve['ok']:
        report.update(ok=False, verdict='refuse')
    _write_json(out / 'preflight_report.json', report)
    result = {
        'schema': 'preflight_measurement.v1', 'toolSha256': report['toolSha256'],
        'utc': report['utc'], 'command': args.argv[1:], 'runtimeBudget': runtime,
        'timeoutS': args.timeout_s, 'intervalMs': args.interval_ms,
        'verdict': 'refused', 'launched': False, 'pid': None, 'exitCode': None,
        'elapsedMs': 0, 'samples': [], 'processPeakWorkingSetMb': None,
        'directProcessPeakWorkingSetMb': None, 'minAvailableRamMb': None,
        'minFreeDiskMb': None, 'minFreeVramMb': None, 'peakUsedVramMb': None,
        'processSource': ('Win32 GetProcessMemoryInfo' if os.name == 'nt' else '/proc/pid/status'),
        'refusals': report['budgetEvaluation']['refusals'] + reserve['refusals'],
        'limitations': ['VRAM samples cover all host GPUs. Free is per-device minimum, used is summed.',
                        'Process peak is the largest individual working set observed. Windows includes '
                        'sampled job members. Brief descendants and between-sample host peaks may be missed.'],
    }
    with (out / 'stdout.log').open('wb') as stdout, (out / 'stderr.log').open('wb') as stderr:
        if report['ok']:
            started = time.monotonic()
            try:
                # CREATE_SUSPENDED lets us attach the job before spawning descendants.
                child = subprocess.Popen(result['command'], stdout=stdout, stderr=stderr,
                                         stdin=subprocess.DEVNULL, start_new_session=os.name != 'nt',
                                         creationflags=4 if os.name == 'nt' else 0)
                result.update(launched=True, pid=child.pid)
                result['verdict'] = _monitor(child, args, started, result)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                result.update(verdict='failed', error=str(exc))
    result.update(ok=result['verdict'] == 'completed', sampleCount=len(result['samples']))
    _write_json(out / 'measurement.json', result)
    print(json.dumps({k: v for k, v in result.items() if k not in ('samples', 'command')}))
    return 0 if result['ok'] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('check')
    p.add_argument('--probe-path', type=Path, default=Path('.'))
    p.add_argument('--budget', type=Path)
    p.add_argument('--license-table', type=Path)
    p.add_argument('--sample-ms', type=int, default=0)
    p.add_argument('--out', type=Path)
    p = sub.add_parser('licenses')
    p.add_argument('--input', type=Path)
    p.add_argument('--out', type=Path)
    p = sub.add_parser('measure', help='preflight and monitor a bounded command')
    p.add_argument('--budget', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--timeout-s', type=float, required=True)
    p.add_argument('--interval-ms', type=int, default=400)
    p.add_argument('--reserve-ram-mb', type=float, default=0)
    p.add_argument('--reserve-vram-mb', type=float, default=0)
    p.add_argument('argv', nargs=argparse.REMAINDER, metavar='-- CMD ...')
    args = parser.parse_args(argv)
    try:
        if args.command == 'licenses':
            rows = json.loads(args.input.read_text(encoding='utf-8')) if args.input else None
            if isinstance(rows, dict):
                rows = rows.get('rows', rows.get('licenses'))
            table = validate_license_table(rows if rows is not None else default_license_table())
            md = license_markdown(table['rows'])
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(md, encoding='utf-8')
            print(json.dumps({'ok': True, 'count': table['count'], 'counts': table['counts']}))
            return 0
        budget = json.loads(args.budget.read_text(encoding='utf-8')) if args.budget else {}
        if isinstance(budget, dict) and 'budget' in budget:
            budget = budget['budget']
        if args.command == 'measure':
            return measure(args, budget)
        rows = None
        if args.license_table:
            rows = json.loads(args.license_table.read_text(encoding='utf-8'))
            if isinstance(rows, dict):
                rows = rows.get('rows', rows.get('licenses'))
        report = run_preflight(args.probe_path, budget, rows, args.sample_ms)
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            _write_json(args.out / 'preflight_report.json', report)
            (args.out / 'licenses.md').write_text(report['licenses']['markdown'],
                                                   encoding='utf-8')
        summary = {
            'ok': report['ok'], 'verdict': report['verdict'],
            'memoryAvailableMb': report['resources']['memory'].get('availableMb'),
            'diskFreeMb': report['resources']['disk'].get('freeMb'),
            'vramStatus': report['resources']['vram'].get('status'),
            'processPeakWorkingSetMb': report['resources']['process'].get('peakWorkingSetMb'),
            'refusals': report['budgetEvaluation']['refusals'],
            'licenseCounts': report['licenses']['counts'],
        }
        print(json.dumps(summary, ensure_ascii=False))
        return 0 if report['ok'] else 1
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f'blocked: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

"""Acceptance tests for preflight.v1 (python -B, normal + failure cases)."""

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
TOOL = ROOT / 'tests' / 'acceptance' / 'v9' / '_internal_tools' / 'preflight.py'
sys.path.insert(0, str(TOOL.parent))
import preflight  # noqa: E402


def synthetic_resources(**overrides):
    base = {
        'memory': {'status': 'ok', 'availableMb': 10000},
        'disk': {'status': 'ok', 'freeMb': 50000},
        'vram': {'status': 'ok', 'freeMb': 8000, 'minGpuFreeMb': 8000},
        'process': {'status': 'ok', 'peakWorkingSetMb': 120},
    }
    base.update(overrides)
    return base


class BudgetTests(unittest.TestCase):
    def test_budget_allow_passes(self):
        result = preflight.evaluate_budget(
            synthetic_resources(),
            {'minFreeRamMb': 4096, 'minFreeDiskMb': 2048,
             'minFreeVramMb': 4096, 'maxProcessPeakMb': 512})
        self.assertTrue(result['ok'])
        self.assertEqual(len(result['checks']), 4)
        self.assertEqual(result['refusals'], [])

    def test_budget_low_refuses_each_resource(self):
        res = synthetic_resources()
        r = preflight.evaluate_budget(res, {'minFreeRamMb': 20000})
        self.assertFalse(r['ok'])
        self.assertEqual(r['refusals'][0]['resource'], 'memory')
        self.assertEqual(r['refusals'][0]['detail'], 'below_budget')
        r = preflight.evaluate_budget(res, {'minFreeDiskMb': 999999})
        self.assertFalse(r['ok'])
        self.assertEqual(r['refusals'][0]['resource'], 'disk')
        r = preflight.evaluate_budget(res, {'minFreeVramMb': 16000})
        self.assertFalse(r['ok'])
        self.assertEqual(r['refusals'][0]['resource'], 'vram')
        r = preflight.evaluate_budget(res, {'maxProcessPeakMb': 10})
        self.assertFalse(r['ok'])
        self.assertEqual(r['refusals'][0]['resource'], 'process_peak')

    def test_missing_vram_refuses_when_required_not_faked(self):
        res = synthetic_resources(vram={'status': 'unavailable',
                                        'reason': 'nvidia-smi not found',
                                        'freeMb': None, 'minGpuFreeMb': None})
        r = preflight.evaluate_budget(res, {'minFreeVramMb': 1024})
        self.assertFalse(r['ok'])
        self.assertEqual(r['refusals'][0]['detail'], 'unavailable')
        # A budget that does not require VRAM still passes.
        r2 = preflight.evaluate_budget(res, {'minFreeRamMb': 1024})
        self.assertTrue(r2['ok'])

    def test_invalid_budget_rejected(self):
        with self.assertRaises(ValueError):
            preflight.evaluate_budget(synthetic_resources(), {'minFreeRamMb': -1})
        with self.assertRaises(ValueError):
            preflight.evaluate_budget(synthetic_resources(), {'bogus': 1})
        with self.assertRaises(ValueError):
            preflight.evaluate_budget(synthetic_resources(), {'minFreeRamMb': True})
        with self.assertRaises(ValueError):
            preflight.evaluate_budget(synthetic_resources(), {'minFreeRamMb': float('nan')})


class LicenseTableTests(unittest.TestCase):
    def test_default_table_is_valid_candidates(self):
        table = preflight.validate_license_table(preflight.default_license_table())
        self.assertTrue(table['ok'])
        self.assertEqual(table['count'], 6)
        self.assertEqual(table['counts']['verified'], 0)
        self.assertEqual(table['counts']['candidate'], 6)
        md = preflight.license_markdown(table['rows'])
        self.assertIn('| id | 名称 | 许可 | 来源 |', md)
        self.assertIn('quad-retopology', md)
        self.assertIn('unknown', md)

    def test_verified_row_requires_all_fields_resolved(self):
        row = {'id': 'm', 'name': 'Model', 'license': 'MIT', 'source': 'local',
               'offline': True, 'vramMb': 1024,
               'assetSizeCompatibility': 'compatible', 'status': 'verified'}
        self.assertTrue(preflight.validate_license_table([row])['ok'])
        for field, bad in [('license', 'unknown'), ('source', ''), ('offline', None),
                           ('vramMb', None), ('assetSizeCompatibility', 'unknown')]:
            invalid = dict(row)
            invalid[field] = bad
            with self.assertRaises(ValueError, msg=field):
                preflight.validate_license_table([invalid])

    def test_invalid_license_rows_rejected(self):
        row = {'id': 'm', 'name': 'M', 'license': 'MIT', 'source': 's',
               'offline': True, 'vramMb': 0, 'assetSizeCompatibility': 'unknown',
               'status': 'candidate'}
        with self.assertRaises(ValueError):
            preflight.validate_license_table([row, dict(row)])  # duplicate id
        with self.assertRaises(ValueError):
            preflight.validate_license_table([])
        bad = dict(row, status='maybe')
        with self.assertRaises(ValueError):
            preflight.validate_license_table([bad])
        bad = dict(row, offline='yes')
        with self.assertRaises(ValueError):
            preflight.validate_license_table([bad])
        missing = dict(row)
        del missing['license']
        with self.assertRaises(ValueError):
            preflight.validate_license_table([missing])


class HostResourceTests(unittest.TestCase):
    def test_host_memory_disk_process_probes(self):
        memory = preflight.read_memory()
        self.assertEqual(memory['status'], 'ok', memory)
        self.assertGreater(memory['totalMb'], 0)
        self.assertGreaterEqual(memory['availableMb'], 0)
        disk = preflight.read_disk(ROOT)
        self.assertEqual(disk['status'], 'ok')
        self.assertGreater(disk['freeMb'], 0)
        proc = preflight.read_process_memory()
        self.assertEqual(proc['status'], 'ok', proc)
        self.assertIsNotNone(proc['peakWorkingSetMb'])
        self.assertGreater(proc['peakWorkingSetMb'], 0)
        if os.name == 'nt':
            self.assertIn('GetProcessMemoryInfo', proc['source'])
        vram = preflight.read_vram()
        self.assertIn(vram['status'], ('ok', 'unavailable'))
        if vram['status'] == 'ok':
            self.assertGreater(vram['gpuCount'], 0)
            self.assertIsNotNone(vram['totalMb'])
        else:
            self.assertTrue(vram.get('reason'))

    def test_sample_peak_reports_samples(self):
        sample = preflight.sample_process_peak(duration_ms=120, interval_ms=40)
        self.assertGreaterEqual(sample['samples'], 1)
        self.assertIsNotNone(sample['peakWorkingSetMb'])
        self.assertGreater(sample['peakWorkingSetMb'], 0)

    def test_run_preflight_allow_and_refuse(self):
        allow = preflight.run_preflight(ROOT, {'minFreeRamMb': 1},
                                        preflight.default_license_table())
        self.assertTrue(allow['ok'])
        self.assertEqual(allow['verdict'], 'allow')
        self.assertEqual(allow['licenses']['count'], 6)
        refuse = preflight.run_preflight(ROOT, {'minFreeRamMb': 10 ** 12},
                                         preflight.default_license_table())
        self.assertFalse(refuse['ok'])
        self.assertEqual(refuse['verdict'], 'refuse')
        self.assertTrue(refuse['stopOnBudgetRefusal'])
        self.assertEqual(refuse['budgetEvaluation']['refusals'][0]['resource'], 'memory')


class CliTests(unittest.TestCase):
    def test_cli_normal_then_low_budget_failure(self):
        tmp = Path(tempfile.mkdtemp(prefix='v9-preflight-'))
        normal_budget = tmp / 'ok.json'
        normal_budget.write_text(json.dumps({'minFreeRamMb': 1, 'minFreeDiskMb': 1}),
                                 encoding='utf-8')
        out = tmp / 'out-normal'
        proc = subprocess.run(
            [sys.executable, '-B', str(TOOL), 'check', '--probe-path', str(ROOT),
             '--budget', str(normal_budget), '--out', str(out)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads((out / 'preflight_report.json').read_text(encoding='utf-8'))
        self.assertEqual(report['verdict'], 'allow')
        self.assertTrue((out / 'licenses.md').is_file())
        self.assertIn('quad-retopology', (out / 'licenses.md').read_text(encoding='utf-8'))
        low_budget = tmp / 'low.json'
        low_budget.write_text(json.dumps({'minFreeRamMb': 10 ** 12}), encoding='utf-8')
        out2 = tmp / 'out-low'
        proc2 = subprocess.run(
            [sys.executable, '-B', str(TOOL), 'check', '--probe-path', str(ROOT),
             '--budget', str(low_budget), '--out', str(out2)],
            capture_output=True, text=True)
        self.assertEqual(proc2.returncode, 1)
        report2 = json.loads((out2 / 'preflight_report.json').read_text(encoding='utf-8'))
        self.assertEqual(report2['verdict'], 'refuse')
        self.assertEqual(report2['budgetEvaluation']['refusals'][0]['resource'], 'memory')
        # Fault: invalid license table is an explicit error (non-zero).
        bad_lic = tmp / 'bad_lic.json'
        bad_lic.write_text(json.dumps([{'id': 'x'}]), encoding='utf-8')
        proc3 = subprocess.run(
            [sys.executable, '-B', str(TOOL), 'check', '--probe-path', str(ROOT),
             '--license-table', str(bad_lic)], capture_output=True, text=True)
        self.assertEqual(proc3.returncode, 1)
        self.assertIn('blocked:', proc3.stderr)


class MeasurementTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='v9-measure-')
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.out = self.tmp / 'output'

    def measure(self, code, budget=None, timeout=5, extra=(), expected=0):
        budget_path = self.tmp / 'budget.json'
        budget_path.write_text(json.dumps(budget or {'minFreeRamMb': 1}), encoding='utf-8')
        proc = subprocess.run(
            [sys.executable, '-B', str(TOOL), 'measure', '--budget', str(budget_path),
             '--out', str(self.out), '--timeout-s', str(timeout), '--interval-ms', '100',
             *extra, '--', sys.executable, '-B', '-c', code, str(self.out)],
            capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, expected, proc.stderr)
        result = json.loads((self.out / 'measurement.json').read_text(encoding='utf-8'))
        self.assertEqual(result['schema'], 'preflight_measurement.v1')
        self.assertEqual(result['sampleCount'], len(result['samples']))
        self.assertEqual(result['ok'], expected == 0)
        return result

    def test_measure_preflight_before_launch_and_raw_output(self):
        result = self.measure(
            "import json,sys,time,pathlib; "
            "assert json.loads((pathlib.Path(sys.argv[1])/'preflight_report.json').read_text(encoding='utf-8'))['ok']; "
            "sys.stdout.buffer.write(bytes([255,0,13,10])); sys.stderr.buffer.write(bytes([128])); "
            "x=bytearray(24*1024*1024); time.sleep(0.35)")
        self.assertEqual(result['verdict'], 'completed')
        self.assertTrue(result['launched'])
        self.assertEqual(result['exitCode'], 0)
        self.assertGreaterEqual(result['elapsedMs'], 350)
        self.assertGreaterEqual(result['sampleCount'], 2)
        self.assertGreater(result['minAvailableRamMb'], 0)
        self.assertGreater(result['minFreeDiskMb'], 0)
        self.assertGreater(result['directProcessPeakWorkingSetMb'], 24)
        self.assertEqual((self.out / 'stdout.log').read_bytes(), bytes([255, 0, 13, 10]))
        self.assertEqual((self.out / 'stderr.log').read_bytes(), bytes([128]))
        observed = [s['usedVramMb'] for s in result['samples'] if s['usedVramMb'] is not None]
        self.assertEqual(result['peakUsedVramMb'], max(observed, default=None))

    def test_refusal_never_launches(self):
        result = self.measure("import pathlib,sys; (pathlib.Path(sys.argv[1])/'sentinel').touch()",
                              {'minFreeRamMb': 10**12}, expected=1)
        self.assertEqual(result['verdict'], 'refused')
        self.assertFalse(result['launched'])
        self.assertIsNone(result['exitCode'])
        self.assertEqual(result['sampleCount'], 0)
        self.assertFalse((self.out / 'sentinel').exists())
        report = json.loads((self.out / 'preflight_report.json').read_text(encoding='utf-8'))
        self.assertEqual(report['verdict'], 'refuse')

    def test_impossible_runtime_reserve_refuses_before_launch(self):
        for flag in ('--reserve-ram-mb', '--reserve-vram-mb'):
            result = self.measure('pass', extra=[flag, '1000000000'], expected=1)
            self.assertFalse(result['launched'])
            self.assertTrue(result['refusals'])

    def test_timeout(self):
        result = self.measure('import time; time.sleep(30)', timeout=0.25, expected=1)
        self.assertEqual(result['verdict'], 'timeout')
        self.assertLess(result['elapsedMs'], 4000)
        self.assertNotEqual(result['exitCode'], 0)

    def test_reserve_drop_while_running(self):
        budget = self.tmp / 'budget.json'
        budget.write_text('{}', encoding='utf-8')
        for resource, flag, probe, field in (
                ('memory', '--reserve-ram-mb', 'read_memory', 'availableMb'),
                ('vram', '--reserve-vram-mb', 'read_vram', 'minGpuFreeMb')):
            with self.subTest(resource=resource), contextlib.redirect_stdout(io.StringIO()), \
                    patch.object(preflight, probe, side_effect=[{'status': 'ok', field: 200},
                                                                {'status': 'ok', field: 50}]):
                status = preflight.main(['measure', '--budget', str(budget), '--out', str(self.out),
                                         '--timeout-s', '5', flag, '100', '--', sys.executable,
                                         '-B', '-c', 'import time; time.sleep(30)'])
                result = json.loads((self.out / 'measurement.json').read_text(encoding='utf-8'))
                self.assertEqual(status, 1)
                self.assertTrue(result['launched'])
                self.assertEqual(result['verdict'], 'budget_exceeded')
                self.assertEqual(result['refusals'][0]['resource'], resource)

    def test_failed_child(self):
        result = self.measure('raise SystemExit(7)', expected=1)
        self.assertEqual(result['verdict'], 'failed')
        self.assertEqual(result['exitCode'], 7)

    def test_peak_violation_stops_child(self):
        result = self.measure('import time; x=bytearray(72*1024*1024); time.sleep(30)',
                              {'maxProcessPeakMb': 64}, expected=1)
        self.assertEqual(result['verdict'], 'budget_exceeded')
        self.assertGreater(result['processPeakWorkingSetMb'], 64)
        self.assertEqual(result['refusals'][0]['resource'], 'process_peak')

    @unittest.skipUnless(os.name == 'nt', 'Windows Job Object')
    def test_redirector_descendant_peak(self):
        result = self.measure(
            "import subprocess,sys; subprocess.run([sys.executable, '-B', '-c', "
            "'import time; x=bytearray(32*1024*1024); time.sleep(0.6)'], check=True)")
        self.assertIn('GetProcessMemoryInfo', result['processSource'])
        self.assertGreater(result['processPeakWorkingSetMb'], 32)
        self.assertGreater(result['processPeakWorkingSetMb'], result['directProcessPeakWorkingSetMb'])


if __name__ == '__main__':
    unittest.main(verbosity=2)

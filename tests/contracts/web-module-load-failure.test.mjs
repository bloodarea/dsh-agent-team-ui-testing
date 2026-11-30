/**
 * A broken Web module chain must be diagnosed honestly.
 *
 * Release 0.1.6 shipped without eight Web modules. `ensureWebHostModules()` used one `Promise.all`
 * and threw a single aggregate message, the tool wrapper swallowed it, and the later `FrameSource`
 * construction reported "当前进程未启用 Web 环境" — so a missing file looked like a disabled
 * environment. These checks pin the three distinguishable outcomes and the diagnostic surface.
 *
 * The complete-chain and per-module attribution checks run in a *subprocess against a copy of the
 * tree*: module loading happens once per process, and breaking a module inside this process would
 * poison every later test in the same run.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { cpSync, mkdirSync, mkdtempSync, rmSync, unlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, '..', '..');

/** Everything the Web host can reach: the entry, the host module and the lazy targets. */
const COPY_ROOTS = [
  'index.js', 'browser-safety.js', 'select-control.js', 'context-menu.js', 'frame-source.js',
  'frame-push.js', 'capture-p0.js', 'annotation-capture.js', 'vision-t3.js', 'vision-baseline.js',
  'network-p0.js', 'dynamic-t4.js', 'cookie-store.js', 'security-scope.js', 'attack-surface.js',
  'script-analysis.js', 'runtime-debug.js', 'finding.js', 'security-rules.js', 'business-logic.js',
  'targets/web', 'core', 'integration', 'package.json',
];

function stageCopy() {
  const dir = mkdtempSync(join(tmpdir(), 'dsh-module-chain-'));
  for (const entry of COPY_ROOTS) cpSync(join(ROOT, entry), join(dir, entry), { recursive: true });
  const probe = join(dir, '__probe.mjs');
  writeFileSync(probe, `import { ensureWebHostModules, webHostModuleFacts, FrameSource, AudioSource } from ${JSON.stringify('file:///' + join(dir, 'targets', 'web', 'host.js').replaceAll('\\', '/'))};
const out = {};
try { const ns = await ensureWebHostModules(); out.load = { ok: true, count: Object.keys(ns).length }; }
catch (error) { out.load = { ok: false, code: error.code, message: error.message, details: error.details }; }
out.facts = webHostModuleFacts();
for (const [name, Ctor] of [['frame', FrameSource], ['audio', AudioSource]]) {
  try { new Ctor({ now: () => Date.now() }); out[name] = { ok: true }; }
  catch (error) { out[name] = { ok: false, code: error.code, message: error.message, details: error.details }; }
}
console.log(JSON.stringify(out));`);
  const run = () => JSON.parse(execFileSync(process.execPath, [probe], { cwd: dir, encoding: 'utf8' }));
  return { dir, run, cleanup: () => rmSync(dir, { recursive: true, force: true }) };
}

test('a complete tree loads all 16 Web modules and both lazy constructors', (t) => {
  const staged = stageCopy();
  t.after(staged.cleanup);
  const out = staged.run();
  assert.equal(out.load.ok, true, `expected the chain to load: ${out.load.message}`);
  assert.equal(out.load.count, 16, `expected 16 namespaces, got ${out.load.count}`);
  assert.equal(out.facts.loaded, true);
  assert.equal(out.facts.failed, null);
  assert.equal(out.frame.ok, true, `FrameSource must construct: ${out.frame.message}`);
  assert.equal(out.audio.ok, true, `AudioSource must construct: ${out.audio.message}`);
});

test('a missing module is reported by name as a dependency failure, never as a disabled environment', (t) => {
  const staged = stageCopy();
  t.after(staged.cleanup);
  unlinkSync(join(staged.dir, 'security-rules.js'));
  const out = staged.run();

  assert.equal(out.load.ok, false);
  assert.equal(out.load.code, 'DEPENDENCY_MISSING',
    'a missing file is a dependency problem; ADAPTER_DISABLED is reserved for configuration');
  assert.deepEqual(out.load.details?.failedModules, ['security-rules']);
  assert.equal(out.load.details?.reason, 'module-load-failed');
  assert.match(String(out.load.message), /security-rules/u);
  assert.doesNotMatch(String(out.load.message), /未启用 Web 环境/u);
  // A partially populated chain must not look ready.
  assert.equal(out.facts.loaded, false);
  assert.deepEqual(out.facts.namespaces, []);
  assert.match(String(out.facts.failed), /security-rules/u);
});

test('a broken frame source explains the dependency instead of the environment', (t) => {
  const staged = stageCopy();
  t.after(staged.cleanup);
  unlinkSync(join(staged.dir, 'frame-source.js'));
  const out = staged.run();

  assert.equal(out.frame.ok, false);
  assert.equal(out.frame.code, 'DEPENDENCY_MISSING');
  assert.doesNotMatch(String(out.frame.message), /未启用 Web 环境/u);
  assert.match(String(out.frame.message), /frame-source/u);
  assert.ok((out.frame.details?.failures ?? []).some((entry) => entry.module === 'frame-source'),
    'the refusal must carry the per-module failure report');
});

test('an uninitialized chain says so without claiming the environment is disabled', () => {
  // No load in this process: the gate must distinguish "never demanded" from "broken".
  const host = require_fresh();
  try { new host.FrameSource(); assert.fail('expected a refusal'); } catch (error) {
    assert.equal(error.code, 'ADAPTER_DISABLED');
    assert.equal(error.details?.reason, 'module-chain-not-initialized');
    assert.doesNotMatch(String(error.message), /未启用 Web 环境/u);
  }
});

/** Load a private copy of host.js so its module state is untouched by the other tests. */
function require_fresh() {
  const dir = mkdtempSync(join(tmpdir(), 'dsh-fresh-host-'));
  for (const entry of COPY_ROOTS) {
    const absolute = join(ROOT, entry);
    try { cpSync(absolute, join(dir, entry), { recursive: true }); } catch { /* optional entries */ }
  }
  const entry = join(dir, 'targets', 'web', 'host.js');
  const script = join(dir, '__fresh.mjs');
  writeFileSync(script, `const host = await import(${JSON.stringify('file:///' + entry.replaceAll('\\', '/'))});
try { new host.FrameSource(); console.log(JSON.stringify({ ok: true })); }
catch (error) { console.log(JSON.stringify({ ok: false, code: error.code, message: error.message, details: error.details })); }`);
  try {
    const out = JSON.parse(execFileSync(process.execPath, [script], { cwd: dir, encoding: 'utf8' }));
    return {
      FrameSource: class {
        constructor() {
          if (out.ok) return;
          const error = new Error(out.message);
          error.code = out.code;
          error.details = out.details;
          throw error;
        }
      },
    };
  } finally { rmSync(dir, { recursive: true, force: true }); }
}

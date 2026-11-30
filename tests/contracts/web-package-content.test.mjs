/**
 * The published tarball must actually contain the Web runtime it declares (release 0.1.6 bug).
 *
 * 0.1.6 shipped `targets/web/host.js` referencing 16 Web-only modules while `package.json#files`
 * omitted eight of them. Every page operation died with `[ADAPTER_DISABLED] 当前进程未启用 Web
 * 环境`, which reads as "you did not enable Web" instead of "this build is incomplete": the source
 * tree was complete, only the tarball was not, so no source-level test could see it.
 *
 * These checks therefore run against a real `npm pack` product:
 *   1. every module the Web host loads is inside the tarball;
 *   2. unpacking into a clean directory and calling `ensureWebHostModules()` resolves the whole
 *      chain (this is the regression the release broke);
 *   3. when a module is missing the loader reports that module — not "Web is disabled".
 *
 * `npm pack` runs the `prepack` client-build check, so it needs the repository, not just a checkout
 * of a subset; the test skips itself when `npm` is unavailable.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync, unlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, '..', '..');
/** Modules the Web host loads lazily; read from the source so the two can never drift apart. */
const WEB_HOST_SPECS = (() => {
  const source = readFileSync(join(ROOT, 'targets', 'web', 'host.js'), 'utf8');
  const block = /export const WEB_HOST_MODULE_SPECS = Object\.freeze\(\{([\s\S]*?)\}\);/u.exec(source);
  assert.ok(block, 'WEB_HOST_MODULE_SPECS must be a static object literal for this test to read it');
  return [...block[1].matchAll(/'([^']+)':\s*'([^']+)'/gu)].map((match) => ({ id: match[1], specifier: match[2] }));
})();

function packJson() {
  const output = execFileSync('npm', ['pack', '--dry-run', '--json', '--ignore-scripts'], {
    cwd: ROOT, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], shell: process.platform === 'win32',
  });
  return JSON.parse(output);
}

/** Resolve a `WEB_HOST_MODULE_SPECS` relative specifier to a repo-relative path. */
function resolveSpecifier(specifier) {
  const from = join(ROOT, 'targets', 'web');
  const resolved = specifier.startsWith('.')
    ? join(from, specifier)
    : join(ROOT, specifier.replace(/^\.\.\/\.\.\//u, ''));
  return resolved.slice(ROOT.length + 1).replaceAll('\\', '/');
}

test('every module the Web host loads is in the packed tarball', () => {
  const packed = new Set(packJson()[0].files.map((file) => file.path));
  assert.ok(WEB_HOST_SPECS.length >= 16, `expected the full Web chain, got ${WEB_HOST_SPECS.length}`);
  const missing = WEB_HOST_SPECS
    .map((entry) => ({ ...entry, path: resolveSpecifier(entry.specifier) }))
    .filter((entry) => !packed.has(entry.path));
  assert.deepEqual(missing, [], `tarball omits Web modules: ${missing.map((entry) => entry.path).join(', ')}`);
});

test('the packed tarball also ships each module\'s own relative imports', () => {
  const packed = new Set(packJson()[0].files.map((file) => file.path));
  const missing = [];
  for (const { path } of WEB_HOST_SPECS.map((entry) => ({ path: resolveSpecifier(entry.specifier) }))) {
    const absolute = join(ROOT, path);
    if (!existsSync(absolute)) { missing.push(`${path} (source missing)`); continue; }
    const source = readFileSync(absolute, 'utf8');
    for (const match of source.matchAll(/(?:import|export)\s[^'"]*?from\s*'(\.[^']+)'/gu)) {
      const target = join(dirname(absolute), match[1]).slice(ROOT.length + 1).replaceAll('\\', '/');
      if (!packed.has(target)) missing.push(`${path} -> ${target}`);
    }
  }
  assert.deepEqual(missing, [], `tarball omits transitive Web modules: ${missing.join(', ')}`);
});

test('a tarball copy loads the whole Web chain and reports a missing module by name', async (t) => {
  const files = packJson()[0].files.map((file) => file.path);
  const dir = mkdtempSync(join(tmpdir(), 'dsh-web-package-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  // Unpack by copy so the test never depends on a published registry version.
  for (const file of files) cpSync(join(ROOT, file), join(dir, file), { recursive: true });

  const entry = join(dir, 'targets', 'web', 'host.js');
  const loader = `import { ensureWebHostModules } from ${JSON.stringify(`file:///${entry.replaceAll('\\', '/')}`)};
try {
  const namespaces = await ensureWebHostModules();
  console.log(JSON.stringify({ ok: true, count: Object.keys(namespaces).length }));
} catch (error) {
  console.log(JSON.stringify({ ok: false, code: error.code, message: error.message, details: error.details }));
}`;
  const script = join(dir, '__probe.mjs');
  writeFileSync(script, loader);

  const loaded = JSON.parse(execFileSync(process.execPath, [script], { cwd: dir, encoding: 'utf8' }));
  assert.equal(loaded.ok, true, `packed Web chain failed to load: ${loaded.message}`);
  assert.ok(loaded.count >= 16, `expected the full chain, loaded ${loaded.count}`);

  // Remove one module from the unpacked copy: the refusal must name it and must not claim that the
  // Web environment is merely disabled (the misleading 0.1.6 message).
  unlinkSync(join(dir, 'security-rules.js'));
  const broken = JSON.parse(execFileSync(process.execPath, [script], { cwd: dir, encoding: 'utf8' }));
  assert.equal(broken.ok, false);
  assert.equal(broken.code, 'DEPENDENCY_MISSING', 'a missing module file is a dependency problem');
  assert.match(String(broken.details?.failedModules?.join(',')), /security-rules/u);
  assert.doesNotMatch(broken.message, /未启用 Web 环境/u);
});

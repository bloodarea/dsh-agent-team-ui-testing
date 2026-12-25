import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { APPROVALS_FILE } from '../../cookie-store.js';
import { ensureWebHostModules, Runtime } from '../../targets/web/host.js';
import { createWebRoutes } from '../../targets/web/routes.js';

const ORIGIN = 'https://example.test';
const FIXTURE_HTTP_ONLY = 'fake-fixture-session-0123';
const FIXTURE_ORDINARY = 'fake-fixture-preference-0123';

test('Cookie export consent is authenticated, request-bound, single-use and file-only', async (t) => {
  await ensureWebHostModules();
  const cwd = mkdtempSync(join(tmpdir(), 'dsh-cookie-consent-'));
  const priorConfigDir = process.env.DSH_UI_TESTING_CONFIG_DIR;
  const priorCaptureDir = process.env.DSH_UI_TESTING_CAPTURE_DIR;
  process.env.DSH_UI_TESTING_CONFIG_DIR = cwd;
  process.env.DSH_UI_TESTING_CAPTURE_DIR = cwd;
  t.after(() => {
    if (priorConfigDir === undefined) delete process.env.DSH_UI_TESTING_CONFIG_DIR;
    else process.env.DSH_UI_TESTING_CONFIG_DIR = priorConfigDir;
    if (priorCaptureDir === undefined) delete process.env.DSH_UI_TESTING_CAPTURE_DIR;
    else process.env.DSH_UI_TESTING_CAPTURE_DIR = priorCaptureDir;
    rmSync(cwd, { recursive: true, force: true });
  });

  const logs = [];
  const runtime = new Runtime((line) => logs.push(line), { host: {}, scope: { workspaceId: 'synthetic-workspace' } });
  runtime.cdp = { closed: false };
  runtime.page = { generation: 1, targetId: 'fixture-page' };
  runtime.url = ORIGIN + '/application';
  let reads = 0;
  runtime.send = async (method, params) => {
    reads += 1;
    assert.equal(method, 'Network.getCookies');
    assert.deepEqual(params, { urls: [ORIGIN] });
    return { cookies: [
      { name: 'sid', value: FIXTURE_HTTP_ONLY, domain: 'example.test', path: '/', httpOnly: true },
      { name: 'pref', value: FIXTURE_ORDINARY, domain: 'example.test', path: '/' },
    ] };
  };
  const entry = { viewId: 'primary', runtime };
  const routes = createWebRoutes({ registry: { peek: () => entry } });
  const route = async (body, { scoped = true, foreground = '1', site = 'same-origin', consent = '1' } = {}) => {
    let response;
    const handled = await routes.handleHttp({
      action: '/cookie-consent', scoped, scopeRequest: { mode: 'binding', runtimeId: runtime.runtimeId },
      req: { method: 'POST', headers: {
        'x-ui-testing-gui-foreground': foreground, 'x-ui-testing-cookie-consent': consent,
        ...(site && { 'sec-fetch-site': site }),
      } },
      resolveScopeRequest: () => ({}), assertGuiAllowed: () => {},
      readJson: () => ({ pageGeneration: runtime.pageGeneration(), documentEpoch: runtime.documentEpoch(), ...body }),
      sendJson: (_res, status, payload) => { response = { status, payload }; },
      scopeHttpStatus: () => 500,
    });
    assert.equal(handled, true);
    return response;
  };
  const perform = (out, { sessionId = 'synthetic-agent', allowHttpOnly = false } = {}) => runtime.cookieExport(
    { action: 'export', out, allowHttpOnly }, { meta: { sessionId } },
  );
  const pending = async (out, options) => {
    let id;
    await assert.rejects(perform(out, options), (error) => {
      assert.equal(error.details.reason, 'gui-pending');
      id = error.details.requestId;
      return true;
    });
    return id;
  };

  const out = 'fixtures/ordinary.json';
  const requestId = await pending(out);
  assert.equal(await pending(out), requestId);
  assert.equal(existsSync(join(cwd, 'fixtures')), false);
  const approval = { action: 'approve', requestId, allowHttpOnly: false };
  assert.equal((await route(approval, { scoped: false })).status, 403);
  assert.equal((await route(approval, { foreground: '0' })).status, 403);
  assert.equal((await route(approval, { consent: '' })).status, 403);
  assert.equal((await route(approval, { site: 'cross-site' })).status, 403);
  assert.equal((await route({ ...approval, documentEpoch: 900 })).status, 409);
  assert.equal((await route({ ...approval, allowHttpOnly: true })).status, 403);
  assert.equal((await route({ action: 'list' })).payload.requests[0].requestId, requestId);
  assert.equal(reads, 0);
  assert.equal((await route(approval, { site: null })).status, 200);
  assert.equal((await route(approval)).status, 409);

  assert.notEqual(await pending(out, { sessionId: 'different-agent' }), requestId);
  assert.notEqual(await pending('fixtures/different.json'), requestId);
  assert.notEqual(await pending(out, { allowHttpOnly: true }), requestId);
  assert.equal(reads, 0);
  const first = perform(out);
  await assert.rejects(perform(out), { code: 'COOKIE_APPROVAL_CONSUMED' });
  const result = await first;
  assert.equal(reads, 1);
  assert.equal(result.file.mode, '0600');
  assert.equal(result.file.protection, process.platform === 'win32' ? 'windows-owner-dacl' : 'posix-mode');
  assert.equal(result.approval.approvalId, requestId);
  const ordinaryFile = readFileSync(join(cwd, out), 'utf8');
  assert.equal(ordinaryFile.includes(FIXTURE_ORDINARY), true);
  assert.equal(ordinaryFile.includes(FIXTURE_HTTP_ONLY), false);
  assert.equal(existsSync(join(cwd, APPROVALS_FILE)), false);

  const specialOut = 'fixtures/with-httponly.json';
  const specialId = await pending(specialOut, { allowHttpOnly: true });
  const special = { action: 'approve', requestId: specialId };
  assert.equal((await route(special)).status, 403);
  assert.equal((await route({ ...special, allowHttpOnly: true })).status, 200);
  const specialResult = await perform(specialOut, { allowHttpOnly: true });
  assert.equal(readFileSync(join(cwd, specialOut), 'utf8').includes(FIXTURE_HTTP_ONLY), true);

  const deniedOut = 'fixtures/denied.json';
  const deniedId = await pending(deniedOut);
  assert.equal((await route({ action: 'deny', requestId: deniedId })).status, 200);
  assert.equal((await route({ action: 'approve', requestId: deniedId, allowHttpOnly: false })).status, 409);
  await assert.rejects(perform(deniedOut), (error) => error.details.reason === 'gui-denied');
  const expiredId = await pending('fixtures/expired.json');
  const wallClock = Date.now();
  const clock = t.mock.method(Date, 'now', () => wallClock + 121_000);
  try {
    assert.equal((await route({ action: 'approve', requestId: expiredId, allowHttpOnly: false })).status, 409);
    assert.deepEqual((await route({ action: 'list' })).payload.requests, []);
  } finally {
    clock.mock.restore();
  }
  const staleOut = 'fixtures/stale.json';
  const staleId = await pending(staleOut);
  assert.equal((await route({ action: 'approve', requestId: staleId, allowHttpOnly: false })).status, 200);
  runtime.page = { ...runtime.page, generation: 2 };
  assert.notEqual(await pending(staleOut), staleId);
  assert.equal(reads, 2);
  assert.equal(existsSync(join(cwd, staleOut)), false);

  writeFileSync(join(cwd, APPROVALS_FILE), JSON.stringify({ approvals: [{
    approvalId: 'synthetic-file-authorization', workspaceId: 'synthetic-workspace',
    runtimeId: runtime.runtimeId, tabId: 'primary', origin: ORIGIN, allowHttpOnly: false,
    issuedAt: Date.now() - 1_000, expiresAt: Date.now() + 60_000,
  }] }));
  const legacy = await perform('fixtures/legacy.json');
  assert.equal(legacy.approval.approvalId, 'synthetic-file-authorization');
  assert.equal(Number.isFinite(JSON.parse(readFileSync(join(cwd, APPROVALS_FILE), 'utf8')).approvals[0].consumedAt), true);
  const diagnostics = JSON.stringify({ result, specialResult, legacy, logs });
  assert.equal(diagnostics.includes(FIXTURE_ORDINARY), false);
  assert.equal(diagnostics.includes(FIXTURE_HTTP_ONLY), false);
});

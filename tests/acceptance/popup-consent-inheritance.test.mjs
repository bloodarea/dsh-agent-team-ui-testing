/**
 * 弹窗（真人点击 `target=_blank`）的**接管前置校验**回归。
 *
 * 这里钉的是一条曾经真实存在的缺陷：接管弹窗之前，Host 先校验一次弹窗地址，但那一次校验读的
 * 是**还没创建的子页对象**上的授权集合。读一个 `undefined` 会抛 TypeError，而那个 TypeError
 * 被旁边的空 `catch` 吞掉并统一归类成 `target-forbidden`——于是**任何**弹窗都被拦，面板只显示
 * 「目标地址不允许」，看起来像是站点要打开非法地址，其实是本插件自己的缺陷。
 *
 * 所以本文件同时钉两件事，缺一不可：
 *   1. **合法目标的弹窗必须被接管**（不再被误拦成 target-forbidden）；
 *   2. **非法目标的弹窗仍然必须被拦**（修 bug 不能顺手放宽策略）；
 *   3. **前置校验问的问题，必须和子页出生时得到的答案一致**：私网授权是否继承由人在弹窗里
 *      决定，所以「勾选继承 → 子页能开该私网地址」「不勾选 → 同样要问、同样被拦」。
 *
 * 真值来自真实插件 + 真实 Chromium：点击是真的 CDP 输入，接管是真的子标签页，通知与标签表是
 * Host 的真实投影。靶机绑在本机真实私网地址上，所以「放行后的成功」是页面真的加载了。
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir, networkInterfaces } from 'node:os';
import { join } from 'node:path';
import { createHarness, createFakeConnectionService } from './harness.mjs';

// 本文件要断言「私网地址默认被拦、只有被问到才放行」，所以进程级的私网总开关必须关掉。
// browser-safety.js 在每次调用时读这个变量，所以在这里删掉即可（不影响用户的 3080 实例）。
delete process.env.DSH_UI_TESTING_ALLOW_PRIVATE;

/** 本机真实私网 IPv4（RFC1918）；没有就用回环并跳过私网继承那一条。 */
function findPrivateBindAddress() {
  const override = process.env.DSH_CONSENT_TARGET_IP;
  if (override) return override;
  const candidates = [];
  for (const list of Object.values(networkInterfaces())) {
    for (const entry of list || []) {
      if (entry.family !== 'IPv4' || entry.internal) continue;
      const [a, b] = String(entry.address).split('.').map(Number);
      if (a === 192 && b === 168) candidates.push(entry.address);
      else if (a === 10) candidates.push(entry.address);
      else if (a === 172 && b >= 16 && b <= 31) candidates.push(entry.address);
    }
  }
  return candidates[0] || '';
}

/** 地址命中的网段 id（与 browser-safety.BLOCKED_RANGES 的 key 对齐）。 */
function rangeOf(address) {
  const [a, b] = String(address).split('.').map(Number);
  if (a === 10) return 'private10';
  if (a === 172 && b >= 16 && b <= 31) return 'private172';
  if (a === 192 && b === 168) return 'private192';
  return null;
}

/**
 * 靶机：同一台服务器提供三类页面。
 *   `/`        —— 真人可以点的弹窗链接，指向**合法的** loopback 地址；
 *   `/popup-b` —— 弹窗落地页；
 *   `/lan`     —— 指向**私网地址**的弹窗链接（继承语义那一条用）。
 */
function startFixture() {
  const server = createServer((req, res) => {
    res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
    if (req.url === '/popup-b') { res.end('<!doctype html><title>popup-b</title><h1 id="ok">POPUP B</h1>'); return; }
    if (req.url === '/lan') {
      const host = process.env.DSH_CONSENT_TARGET_IP || findPrivateBindAddress();
      res.end(`<!doctype html><title>lan-link</title><a id="lan-link" href="http://${host}:${server.address().port}/popup-b" target="_blank" rel="noopener">lan</a>`);
      return;
    }
    res.end(`<!doctype html><title>fixture</title>
<a id="popup-link" href="/popup-b" target="_blank" rel="noopener">open popup</a>
<a id="forbidden-link" href="http://169.254.169.254/" target="_blank" rel="noopener">forbidden</a>`);
  });
  return new Promise((resolve, reject) => {
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => resolve({
      server,
      port: server.address().port,
      close: () => new Promise((done) => server.close(done)),
    }));
  });
}

/** 挂一个 fake-ctx 插件实例，拿到与调试面板同一条路的调用能力。 */
async function mountPanel({ root, agentId }) {
  const agent = { id: agentId, session: { header: { cwd: root } } };
  const workspace = { id: 'ws-' + agentId, path: root, sessionIds: [agentId] };
  const peer = { id: 'peer-' + agentId };
  const harness = await createHarness({
    connection: createFakeConnectionService({ admit: () => ({ peer }), browserPeer: peer }),
    services: { agents: { get: (id) => (id === agentId ? agent : null) } },
    workspaceRegistry: {
      list: () => [workspace],
      get: (id) => (id === workspaceId ? workspace : null),
      resolveByPath: (path) => (path === root ? workspace : null),
    },
  });
  const configured = await harness.request({
    method: 'PUT', path: '/plugins/ui-testing/config',
    body: {
      expectedRevision: 0, scope: 'global',
      patch: {
        view: 'web', environment: 'web', enabledEnvironments: ['web'],
        environments: { web: { enabled: true, providers: { chrome: { enabled: true } } } },
      },
    },
  });
  assert.equal(configured.statusCode, 200, JSON.stringify(configured.body));
  const headers = { 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': agentId };
  const request = (path, body) => harness.request({ method: 'POST', path, headers, body });
  return {
    harness,
    headers,
    request,
    exec: { agent, session: { header: { cwd: root } } },
    dispose: async () => { await harness.closeBrowser(); await harness.dispose(); },
  };
}

/** 真实 CDP 输入点击一个选择器（与面板发的是同一种事件）。 */
async function guiClick(panel, selector) {
  const rect = await panel.request('/plugins/ui-testing/eval', {
    expression: `(() => { const node = document.querySelector(${JSON.stringify(selector)}); if (!node) return null; node.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' }); const r = node.getBoundingClientRect(); return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) }; })()`,
  });
  const point = rect.json?.value;
  if (!point) return { clicked: false, reason: 'no-click-point' };
  const input = await panel.request('/plugins/ui-testing/input', {
    events: [
      { kind: 'mouse', type: 'mousePressed', x: point.x, y: point.y, button: 'left', clickCount: 1 },
      { kind: 'mouse', type: 'mouseReleased', x: point.x, y: point.y, button: 'left', clickCount: 1 },
    ],
  });
  return { clicked: input.statusCode === 200, statusCode: input.statusCode, point };
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** 读回标签表与被拦通知（Host 的真实投影）。 */
async function readTabs(panel) {
  const list = await panel.harness.invoke('browser_tabs', { action: 'list' }, panel.exec);
  return { tabs: list.value?.tabs || [], notices: list.value?.notices || [], ok: list.ok, error: list.error };
}

test('合法目标的真人弹窗被接管，不再被误拦成 target-forbidden', async (t) => {
  const root = await mkdtemp(join(tmpdir(), 'popup-precheck-'));
  const fixture = await startFixture();
  t.after(async () => { await rm(root, { recursive: true, force: true }); await fixture.close(); });

  const panel = await mountPanel({ root, agentId: 'popup-precheck' });
  t.after(() => panel.dispose());

  const url = `http://127.0.0.1:${fixture.port}/`;
  const ensured = await panel.request('/plugins/ui-testing/ensure', { url });
  assert.equal(ensured.statusCode, 200, JSON.stringify(ensured.body));

  const click = await guiClick(panel, '#popup-link');
  assert.equal(click.clicked, true, JSON.stringify(click));

  // 弹窗是异步接管的：轮询到子标签页出现为止。
  let state = { tabs: [], notices: [] };
  for (let i = 0; i < 60; i += 1) {
    await sleep(250);
    state = await readTabs(panel);
    if (state.tabs.length > 1) break;
  }

  const child = state.tabs.find((tab) => tab.kind !== 'primary');
  assert.ok(child, '合法目标的真人弹窗必须被接管成子标签页；实际标签：' + JSON.stringify(state.tabs));
  assert.equal(child.source, 'gui-popup');
  assert.equal(child.parentTabId, 'primary');
  assert.match(String(child.url || ''), /\/popup-b$/);
  assert.equal(
    state.notices.some((notice) => notice.reason === 'target-forbidden'), false,
    '合法弹窗不得再产生 target-forbidden 通知；实际通知：' + JSON.stringify(state.notices),
  );
});

test('非法目标的真人弹窗仍然被拦，原因仍是 target-forbidden', async (t) => {
  const root = await mkdtemp(join(tmpdir(), 'popup-forbidden-'));
  const fixture = await startFixture();
  t.after(async () => { await rm(root, { recursive: true, force: true }); await fixture.close(); });

  const panel = await mountPanel({ root, agentId: 'popup-forbidden' });
  t.after(() => panel.dispose());

  const url = `http://127.0.0.1:${fixture.port}/`;
  const ensured = await panel.request('/plugins/ui-testing/ensure', { url });
  assert.equal(ensured.statusCode, 200, JSON.stringify(ensured.body));

  const click = await guiClick(panel, '#forbidden-link');
  assert.equal(click.clicked, true, JSON.stringify(click));

  let state = { tabs: [], notices: [] };
  for (let i = 0; i < 40; i += 1) {
    await sleep(250);
    state = await readTabs(panel);
    if (state.notices.length) break;
  }

  const notice = state.notices.find((row) => row.reason === 'target-forbidden');
  assert.ok(notice, '非法目标的弹窗必须被拦并留下 target-forbidden 通知；实际通知：' + JSON.stringify(state.notices));
  assert.equal(state.tabs.length, 1, '被拦的弹窗不得创建标签页');
});

test('前置校验与子页继承一致：勾选继承则子页能开该私网地址，不勾选则仍被拦', async (t) => {
  const privateHost = findPrivateBindAddress();
  if (!privateHost || !rangeOf(privateHost)) {
    t.skip('本机没有可绑定的 RFC1918 地址，私网继承语义无法在此验证');
    return;
  }
  const root = await mkdtemp(join(tmpdir(), 'popup-inherit-'));
  // 每个子场景自己的工作区根也要登记清理，否则断言失败时会留下临时目录。
  const subRoots = [];
  const subRoot = async (prefix) => {
    const dir = await mkdtemp(join(tmpdir(), prefix));
    subRoots.push(dir);
    return dir;
  };
  t.after(async () => {
    for (const dir of subRoots) await rm(dir, { recursive: true, force: true });
  });
  const fixture = await startFixture();
  t.after(async () => { await rm(root, { recursive: true, force: true }); await fixture.close(); });

  // 靶机额外绑一份在本机私网地址上，这样「放行后的成功」是页面真的加载了。
  const lanServer = createServer((req, res) => {
    res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
    if (req.url === '/popup-b') { res.end('<!doctype html><title>lan-popup</title><h1 id="ok">LAN POPUP</h1>'); return; }
    res.end(`<!doctype html><title>lan-root</title><a id="lan-link" href="http://${privateHost}:${lanPort}/popup-b" target="_blank" rel="noopener">lan</a>`);
  });
  let lanPort = 0;
  await new Promise((resolve, reject) => {
    lanServer.on('error', reject);
    lanServer.listen(0, privateHost, () => { lanPort = lanServer.address().port; resolve(); });
  });
  t.after(async () => { await new Promise((done) => lanServer.close(done)); });

  const lanRange = rangeOf(privateHost);
  const lanUrl = `http://${privateHost}:${lanPort}/`;

  // --- A. 勾选继承：父页授权 + 继承 → 弹窗到该私网地址被接管 ---------------------------
  {
    const panel = await mountPanel({ root: await subRoot('popup-inherit-on-'), agentId: 'popup-inherit-on' });
    try {
      // 先导航到私网页面并授权该网段，同时勾选「子页继承」。
      const allowed = await panel.request('/plugins/ui-testing/navigate', {
        url: lanUrl, allowRanges: [lanRange], inheritConsent: true,
      });
      assert.equal(allowed.statusCode, 200, JSON.stringify(allowed.body));

      const click = await guiClick(panel, '#lan-link');
      assert.equal(click.clicked, true, JSON.stringify(click));

      let state = { tabs: [], notices: [] };
      for (let i = 0; i < 60; i += 1) {
        await sleep(250);
        state = await readTabs(panel);
        if (state.tabs.length > 1 || state.notices.length) break;
      }
      const child = state.tabs.find((tab) => tab.kind !== 'primary');
      assert.ok(child, '勾选继承后，弹窗到已授权私网地址必须被接管；实际标签：' + JSON.stringify(state.tabs)
        + ' 通知：' + JSON.stringify(state.notices));
      assert.equal(
        state.notices.some((notice) => notice.reason === 'target-forbidden'), false,
        '勾选继承后不得再拦同一个已授权网段；实际通知：' + JSON.stringify(state.notices),
      );
    } finally {
      await panel.dispose();
    }
  }

  // --- B. 不勾选继承：同样授权，但子页不继承 → 该私网地址仍被问、仍被拦 ----------------
  {
    const panel = await mountPanel({ root: await subRoot('popup-inherit-off-'), agentId: 'popup-inherit-off' });
    try {
      const allowed = await panel.request('/plugins/ui-testing/navigate', {
        url: lanUrl, allowRanges: [lanRange], inheritConsent: false,
      });
      assert.equal(allowed.statusCode, 200, JSON.stringify(allowed.body));

      const click = await guiClick(panel, '#lan-link');
      assert.equal(click.clicked, true, JSON.stringify(click));

      let state = { tabs: [], notices: [] };
      for (let i = 0; i < 40; i += 1) {
        await sleep(250);
        state = await readTabs(panel);
        if (state.notices.length) break;
      }
      assert.equal(
        state.notices.some((notice) => notice.reason === 'target-forbidden'), true,
        '未勾选继承时，子页不得自动获得父页的私网授权；实际通知：' + JSON.stringify(state.notices));
      assert.equal(state.tabs.length, 1, '被拦的私网弹窗不得创建标签页');
    } finally {
      await panel.dispose();
    }
  }
});

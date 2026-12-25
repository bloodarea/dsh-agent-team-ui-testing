/**
 * 私网网段访问许可的端到端验收（docs/web/browser-runtime.md · 目标访问与数据）。
 *
 * 测的是**真实插件入口**：harness 加载 ../../index.js，起真实 node:http 服务器，
 * 然后像调试面板那样打 `/navigate` 面板路由（带 scope 头 + browserPeer 鉴权）。
 * 断言落在 Host 的真实回答上，不看实现细节：
 *
 *   1. 首次导航 192.168.31.4 → 400，details 里带可供人决定的 private192；
 *   2. 带 allowRanges 重试 → 200，页面真的加载了；
 *   3. 同一实例再开 10.0.0.1 → 仍然 400 且只问 private10（只放行被问到的网段）；
 *   4. 伪造 allowRanges:['ipv4-link-local'] 打开 169.254.169.254 → 仍然 400，且不可询问；
 * 5. 换一个新实例（新 session/workspace）→ 回到初始状态，不继承授权。
 *
 * 目标地址由**本机真实网卡**提供：测试服务器绑在本机私网 IP 上，所以放行后的 200 是"页面真的
 * 加载成功"，不是"策略放行但连不上"。
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir, networkInterfaces } from 'node:os';
import { join } from 'node:path';
import { createHarness, createFakeConnectionService, startPluginHttpServer, waitFor } from './harness.mjs';

/**
 * 被测服务器绑到**本机自己的私网地址**，这样 `http://<私网ip>:port/` 是真的能连上的目标：
 * 断言才有意义（4) 之前都是"策略放行后真的打开了页面"，而不是"策略放行但网络本身不通"。
 *
 * 找不到私网地址时改用回环，并用 `DSH_CONSENT_TARGET_IP` 覆盖——在这种情况下第 2 步的
 * 200 断言会退化为"策略已放行"，测试会显式标记这一点，不假装成成功。
 */
function findPrivateBindAddress() {
  const override = process.env.DSH_CONSENT_TARGET_IP;
  if (override) return override;
  const interfaces = networkInterfaces();
  // 优先 RFC1918 里"最容易真正连得上"的顺序：同网段的 192.168 优先，其次 10/8、172.16/12。
  const candidates = [];
  for (const list of Object.values(interfaces)) {
    for (const entry of list || []) {
      if (entry.family !== 'IPv4' || entry.internal) continue;
      const [a, b] = String(entry.address).split('.').map(Number);
      if (a === 192 && b === 168) candidates.push(entry.address);
      else if (a === 10) candidates.push(entry.address);
      else if (a === 172 && b >= 16 && b <= 31) candidates.push(entry.address);
    }
  }
  return candidates[0] || '127.0.0.1';
}

/** 地址 → 该地址命中的网段 id（与 browser-safety.BLOCKED_RANGES 的 key 对齐）。 */
function rangeOf(address) {
  const [a, b] = String(address).split('.').map(Number);
  if (a === 10) return 'private10';
  if (a === 172 && b >= 16 && b <= 31) return 'private172';
  if (a === 192 && b === 168) return 'private192';
  return null;
}

/** 与 `address` 落在**不同**私网段的另一个地址（用来证明授权是按网段算的）。 */
function otherPrivateAddress(address) {
  const current = rangeOf(address);
  if (current !== 'private10') return '10.9.9.9';
  if (current !== 'private192') return '192.168.9.9';
  return '172.20.9.9';
}

function startPingServer() {
  const host = findPrivateBindAddress();
  let pageRequests = 0;
  const server = createServer((req, res) => {
    if (req.url === '/') pageRequests += 1;
    res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
    res.end('<!doctype html><title>private-lan-target</title><h1 id="ok">LAN OK</h1>');
  });
  return new Promise((resolve, reject) => {
    server.on('error', reject);
    server.listen(0, host, () => resolve({
      server,
      host,
      port: server.address().port,
      get pageRequests() { return pageRequests; },
      close: () => new Promise((done) => server.close(done)),
    }));
  });
}

async function mountPanel({ root, agentId, workspaceId }) {
  const agent = { id: agentId, session: { header: { cwd: root } } };
  const workspace = { id: workspaceId, path: root, sessionIds: [agentId] };
  const peer = { id: 'consent-peer-' + workspaceId };
  const connection = createFakeConnectionService({ admit: () => ({ peer }), browserPeer: peer });
  const harness = await createHarness({
    connection,
    services: { agents: { get: (id) => (id === agentId ? agent : null) } },
    workspaceRegistry: {
      list: () => [workspace],
      get: (id) => (id === workspaceId ? workspace : null),
      resolveByPath: (path) => (path === root ? workspace : null),
    },
  });
  const configured = await harness.request({
    method: 'PUT',
    path: '/plugins/ui-testing/config',
    body: {
      expectedRevision: 0,
      scope: 'global',
      patch: {
        view: 'web', environment: 'web', enabledEnvironments: ['web'],
        environments: { web: { enabled: true, providers: { chrome: { enabled: true } } } },
      },
    },
  });
  assert.equal(configured.statusCode, 200, JSON.stringify(configured.body));
  const server = await startPluginHttpServer(harness);
  const headers = { 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': agentId };
  const request = async (path, body) => {
    const response = await fetch(`${server.url}/plugins/ui-testing/${path}`, body === undefined ? { headers } : {
      method: 'POST', headers: { ...headers, 'content-type': 'application/json' }, body: JSON.stringify(body),
    });
    return { status: response.status, body: await response.json() };
  };
  return {
    harness,
    server,
    request,
    navigate: (url, extra) => request('navigate', { url, ...extra }),
    dispose: async () => { await server.close(); await harness.dispose(); },
  };
}

test('一个 Web 实例内，只放行被问到的那个私网段', async (t) => {
  const root = await mkdtemp(join(tmpdir(), 'consent-e2e-'));
  const ping = await startPingServer();
  t.after(async () => { await rm(root, { recursive: true, force: true }); await ping.close(); });

  const panel = await mountPanel({ root, agentId: 'consent-a', workspaceId: 'ws-consent-a' });
  t.after(() => panel.dispose());

  const lan = `http://${ping.host}:${ping.port}/`;
  const lanRange = rangeOf(ping.host);
  assert.ok(lanRange, '绑定地址必须落在 RFC1918 私网段，否则本用例前提不成立');
  // 第二个地址落在另一个私网段，只断言策略回答（它不会真的发起连接）。
  const other = `http://${otherPrivateAddress(ping.host)}:${ping.port}/`;
  const otherRange = rangeOf(otherPrivateAddress(ping.host));
  const metadata = 'http://169.254.169.254/';

  const ensured = await panel.request('ensure', {});
  assert.equal(ensured.status, 200);
  const runtimeId = ensured.body.state.ui.runtimeId;
  const initialFrame = (await panel.request('frame')).body;

  // 1) 首次被拦，Host 列出可供人决定的网段。
  const first = await panel.navigate(lan);
  assert.equal(first.status, 400, JSON.stringify(first.body));
  const details = first.body.details || {};
  assert.deepEqual(details.ranges, [lanRange]);
  assert.deepEqual(details.consentable, [lanRange]);
  assert.match(String(details.rangesText[0]), /RFC1918/);

  const stale = await panel.navigate(lan, { allowRanges: [lanRange], expectedRuntimeId: 'retired-runtime' });
  assert.equal(stale.status, 404);
  assert.equal((await panel.navigate(lan)).status, 400, '旧标签授权不得写到当前标签');
  assert.equal(ping.pageRequests, 0);

  // 2) 同一次授权重试完成页面提交，静态页面自己向预览发出新帧。
  const allowed = await panel.navigate(lan, { allowRanges: [lanRange], expectedRuntimeId: runtimeId });
  assert.equal(allowed.status, 200, JSON.stringify(allowed.body));
  assert.equal(allowed.body.state.ui.address, lan);
  const frame = await waitFor(async () => {
    const next = (await panel.request(`frame?since=${initialFrame.seq}`)).body;
    return next.image && next.state.ui.address === lan && next.epoch > (initialFrame.epoch ?? 0) && next;
  }, { label: '新文档的预览帧' });
  assert.equal(frame.state.title, 'private-lan-target');
  assert.equal(ping.pageRequests, 1, '授权后只请求一次目标文档');

  // 3) 同一实例的另一个私网段仍然要问，且只问它自己。
  const second = await panel.navigate(other);
  assert.equal(second.status, 400, JSON.stringify(second.body));
  assert.deepEqual(second.body.details.ranges, [otherRange]);
  assert.deepEqual(second.body.details.consentable, [otherRange]);

  // 4) 硬禁段不可授权：伪造 allowRanges 也进不去。
  const forced = await panel.navigate(metadata, { allowRanges: ['ipv4-link-local'] });
  assert.equal(forced.status, 400, JSON.stringify(forced.body));
  assert.deepEqual(forced.body.details.ranges, ['ipv4-link-local']);
  assert.deepEqual(forced.body.details.consentable, []);

  // 5) 授权在实例内生效：放行过的段再导航不需要重问。
  const again = await panel.navigate(lan);
  assert.equal(again.status, 200, JSON.stringify(again.body));
  const pageRequests = ping.pageRequests;
  const anchor = await panel.navigate(lan + '#ok');
  assert.equal(anchor.status, 200, JSON.stringify(anchor.body));
  assert.equal(anchor.body.state.ui.address, lan + '#ok');
  assert.equal(ping.pageRequests, pageRequests, '同文档锚点导航无需等待跨文档提交');
});

test('新 Web 实例不继承上一个实例的私网授权', async (t) => {
  const root = await mkdtemp(join(tmpdir(), 'consent-fresh-'));
  const ping = await startPingServer();
  t.after(async () => { await rm(root, { recursive: true, force: true }); await ping.close(); });

  const lan = `http://${ping.host}:${ping.port}/`;
  const first = await mountPanel({ root, agentId: 'consent-first', workspaceId: 'ws-consent-first' });
  const lanRange = rangeOf(ping.host);
  assert.equal((await first.navigate(lan, { allowRanges: [lanRange] })).status, 200);
  await first.dispose();

  const second = await mountPanel({ root, agentId: 'consent-second', workspaceId: 'ws-consent-second' });
  t.after(() => second.dispose());
  const after = await second.navigate(lan);
  assert.equal(after.status, 400, JSON.stringify(after.body));
  assert.deepEqual(after.body.details.consentable, [lanRange]);
});

test('「子标签页继承授权」由使用者决定：默认不继承，勾选后继承', async (t) => {
  const root = await mkdtemp(join(tmpdir(), 'consent-inherit-'));
  t.after(async () => { await rm(root, { recursive: true, force: true }); });

  // 这一条断言的是授权**真的传到了子页**，所以直接看 Runtime，而不是路由投影：
  // 路由上的 200 只能说明"没被拦"，证明不了"继承发生过"。
  const { Runtime } = await import('../../targets/web/host.js');
  const mk = () => {
    const runtime = Object.create(Runtime.prototype);
    runtime.origins = new Set();
    runtime.allowedPrivateRanges = new Set();
    runtime.inheritConsentToChildren = false;
    return runtime;
  };

  // 1) 默认（复选框未勾选）：父页授权，子页不继承。
  const parentDefault = mk();
  Runtime.prototype.allowPrivateRanges.call(parentDefault, ['private192']);
  const childDefault = mk();
  Runtime.prototype.inheritConsentFrom.call(childDefault, parentDefault);
  assert.deepEqual([...childDefault.allowedPrivateRanges], [],
    '未勾选时子页不得继承任何网段');

  // 2) 勾选：子页出生即带上父页已授权的网段。
  const parentOn = mk();
  Runtime.prototype.setInheritConsent.call(parentOn, true);
  Runtime.prototype.allowPrivateRanges.call(parentOn, ['private192', 'private10']);
  const childOn = mk();
  Runtime.prototype.inheritConsentFrom.call(childOn, parentOn);
  assert.deepEqual([...childOn.allowedPrivateRanges].sort(), ['private10', 'private192'],
    '勾选后子页应继承父页已授权的网段');

  // 3) 继承是拷贝而不是共享：子页再授权不得反向污染父页。
  Runtime.prototype.allowPrivateRanges.call(childOn, ['private172']);
  assert.equal(parentOn.allowedPrivateRanges.has('private172'), false,
    '子页的授权不得回流到父页');
  assert.equal(childOn.allowedPrivateRanges.has('private172'), true);

  // 4) 勾选是一个策略开关，本身不授予任何东西。
  const policyOnly = mk();
  Runtime.prototype.setInheritConsent.call(policyOnly, true);
  assert.deepEqual([...policyOnly.allowedPrivateRanges], [],
    '只勾选继承、没有实际授权时，父页自己什么也没获得');

  // 5) 「本页之后再打开」：勾选**之前**就已存在的子页不会被追溯补上。
  //    弹窗文案说"之后再打开"，这里就把这句话钉成断言。
  const parentLate = mk();
  Runtime.prototype.allowPrivateRanges.call(parentLate, ['private192']);
  const bornBefore = mk();
  Runtime.prototype.inheritConsentFrom.call(bornBefore, parentLate);  // 出生时父页还没勾选
  Runtime.prototype.setInheritConsent.call(parentLate, true);          // 之后才勾选
  assert.deepEqual([...bornBefore.allowedPrivateRanges], [],
    '勾选之前就存在的子页不应被追溯继承');

  // 6) 取消勾选：之后新开的子页又回到"不继承"。
  Runtime.prototype.setInheritConsent.call(parentLate, false);
  const bornAfterUntick = mk();
  Runtime.prototype.inheritConsentFrom.call(bornAfterUntick, parentLate);
  assert.deepEqual([...bornAfterUntick.allowedPrivateRanges], [],
    '取消勾选后新开的子页不再继承');
});

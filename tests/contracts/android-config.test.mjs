import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

import {
  ANDROID_PROVIDERS,
  ANDROID_PROVIDER_IDS,
  DEFAULT_CONFIG,
  ENVIRONMENTS,
  ENVIRONMENT_PROVIDER_IDS,
  ENVIRONMENT_PROVIDER_SUPPORT,
  KNOWN_ENVIRONMENTS,
  ConfigStore,
  capabilitiesForEnvironment,
  environmentCatalog,
  environmentDeclaresProviders,
  environmentProviderIds,
  environmentProviderSupport,
  isExecutingProvider,
  isViewableProvider,
  normalizeConfig,
  resolveSnapshot,
  validatePatch,
} from '../../core/index.js';
import { createFakeConnectionService, createHarness, startPluginHttpServer } from '../acceptance/harness.mjs';

const androidNative = ANDROID_PROVIDERS.NATIVE;
const ANDROID_CAPABILITIES = ['android.p0', 'android.t1', 'android.t2', 'android.t3', 'android.t4',
  'android.network', 'android.memory', 'android.runtime', 'android.resource', 'android.trace', 'android.performance',
  'android.native'];

/* ------------------------------------------------------------------------------------------------
 * 1. provider 词表与支持度
 * ---------------------------------------------------------------------------------------------- */

test('android-native 是 Android 唯一支持执行的 provider', () => {
  assert.equal(androidNative, 'android-native');
  assert.deepEqual([...ANDROID_PROVIDER_IDS], ['android-native']);
  assert.deepEqual(environmentProviderIds(ENVIRONMENTS.ANDROID), ['android-native']);
  assert.equal(environmentDeclaresProviders(ENVIRONMENTS.ANDROID), true);
  assert.equal(environmentProviderSupport(ENVIRONMENTS.ANDROID, 'android-native'), 'supported');
  assert.equal(isViewableProvider(ENVIRONMENTS.ANDROID, 'android-native'), true);
  assert.equal(isExecutingProvider(ENVIRONMENTS.ANDROID, 'android-native'), true);
  for (const notWired of ['android-webview', 'android-flutter', 'react-native']) {
    assert.equal(environmentProviderSupport(ENVIRONMENTS.ANDROID, notWired), null, notWired + ' 不应被声明');
    assert.equal(environmentProviderIds(ENVIRONMENTS.ANDROID).includes(notWired), false);
  }
  // 目录与支持表是同一份词表
  assert.deepEqual([...ENVIRONMENT_PROVIDER_IDS[ENVIRONMENTS.ANDROID]], ['android-native']);
  assert.equal(ENVIRONMENT_PROVIDER_SUPPORT[ENVIRONMENTS.ANDROID]['android-native'], 'supported');
});

/* ------------------------------------------------------------------------------------------------
 * 2. 环境状态与能力目录
 * ---------------------------------------------------------------------------------------------- */

test('Android 环境可启用、可选择并声明 P0 和 T1–T4', () => {
  const meta = KNOWN_ENVIRONMENTS[ENVIRONMENTS.ANDROID];
  assert.equal(meta.status, 'supported');
  assert.equal(meta.planned, false);
  assert.equal(meta.selectable, true);
  assert.equal(meta.enableable, true);
  assert.equal(meta.executable, true);

  const row = environmentCatalog().find((item) => item.id === ENVIRONMENTS.ANDROID);
  assert.equal(row.status, 'supported');
  assert.equal(row.kind, 'environment');

  assert.deepEqual(capabilitiesForEnvironment(ENVIRONMENTS.ANDROID), ANDROID_CAPABILITIES);
});

/* ------------------------------------------------------------------------------------------------
 * 3. 默认配置：新旧配置都能用
 * ---------------------------------------------------------------------------------------------- */

test('默认配置带 Android provider 轴（总开关关闭、android-native 默认勾选），且默认仍选 web', () => {
  assert.deepEqual(DEFAULT_CONFIG.global.environments[ENVIRONMENTS.ANDROID], {
    enabled: false,
    targetId: null,
    providers: { 'android-native': { enabled: true } },
  });
  assert.deepEqual(DEFAULT_CONFIG.global.enabledEnvironments, [ENVIRONMENTS.WEB]);

  // 旧配置（完全没有 android 条目）载入后也会补齐 provider 轴，设置页读得到开关值。
  const upgraded = normalizeConfig({ global: { view: 'web', enabledEnvironments: ['web'] } });
  assert.deepEqual(upgraded.global.environments[ENVIRONMENTS.ANDROID], {
    enabled: false,
    targetId: null,
    providers: { 'android-native': { enabled: true } },
  });
  // 幂等
  assert.deepEqual(normalizeConfig(DEFAULT_CONFIG), structuredClone(DEFAULT_CONFIG));
});

/* ------------------------------------------------------------------------------------------------
 * 4. validatePatch：接受 android-native 开关与 Android 总开关，拒绝未接入的 provider
 * ---------------------------------------------------------------------------------------------- */

test('validatePatch 接受 android provider 开关与总开关，拒绝未接入的 Android provider', () => {
  assert.deepEqual(
    validatePatch({
      scope: 'global',
      patch: { environments: { android: { providers: { 'android-native': { enabled: false } } } } },
    }).environments,
    { android: { providers: { 'android-native': { enabled: false } } } },
  );
  assert.deepEqual(
    validatePatch({ scope: 'global', patch: { environments: { android: { enabled: true } } } }).environments,
    { android: { enabled: true } },
  );
  assert.equal(validatePatch({ scope: 'global', patch: { view: 'android' } }).view, 'android');
  assert.equal(validatePatch({ scope: 'global', patch: { environment: 'android' } }).environment, 'android');

  // 其余 Android 卡片仍未接入：provider 不在词表里 => 写补丁直接报错，不静默接受。
  for (const notWired of ['android-webview', 'android-flutter', 'react-native']) {
    assert.throws(
      () => validatePatch({
        scope: 'global',
        patch: { environments: { android: { providers: { [notWired]: { enabled: true } } } } },
      }),
      (error) => error?.code === 'CONFIG_INVALID',
      notWired + ' 不该被接受',
    );
  }
});

/* ------------------------------------------------------------------------------------------------
 * 5. 落盘：provider 开关与总开关都写进 environments.android.*
 * ---------------------------------------------------------------------------------------------- */

test('Android provider 开关与总开关都能落盘并重载', async (t) => {
  const { mkdtemp, rm } = await import('node:fs/promises');
  const { tmpdir } = await import('node:os');
  const { join } = await import('node:path');
  const dir = await mkdtemp(join(tmpdir(), 'dsh-android-config-'));
  t.after(() => rm(dir, { recursive: true, force: true }));

  const store = new ConfigStore({ dir, now: () => 222 });
  store.load();
  store.write({
    expectedRevision: 0,
    scope: 'global',
    patch: { environments: { android: { enabled: true, providers: { 'android-native': { enabled: false } } } } },
  });

  const reloaded = new ConfigStore({ dir });
  reloaded.load();
  const entry = reloaded.getConfig().global.environments[ENVIRONMENTS.ANDROID];
  assert.equal(entry.enabled, true);
  assert.equal(entry.providers['android-native'].enabled, false);
});

/* ------------------------------------------------------------------------------------------------
 * 6. 选择门禁：只开总开关即可选中；关掉后落到默认视图并拒绝选择
 * ---------------------------------------------------------------------------------------------- */

test('只开 Android 总开关（provider 用默认）即可让 snapshot 选中 android；关掉后回到默认视图', () => {
  const config = normalizeConfig({
    global: {
      view: 'android',
      environments: { android: { enabled: true } },
    },
  });
  const selected = resolveSnapshot(config, {});
  assert.equal(selected.environment, ENVIRONMENTS.ANDROID);
  assert.equal(selected.view, 'android');
  assert.equal(selected.executionAdapterId, ENVIRONMENTS.ANDROID);
  assert.equal(selected.provider, androidNative);
  assert.deepEqual(selected.capabilities, ANDROID_CAPABILITIES);
  assert.deepEqual(selected.enabledProviders, ['android-native']);
  // 注：enabledEnvironments 是"可执行/可尝试"的 allow-list，只由 Host 的 PUT /config 同步
  // （见下面的 Host 集成测试）；纯 resolveSnapshot 只保证选择本身落到 android。

  // 关闭总开关 => 不能选中，回落到默认视图，并如实记录被拒的值。
  const disabled = normalizeConfig({
    global: {
      view: 'android',
      environments: { android: { enabled: false } },
    },
  });
  const fallback = resolveSnapshot(disabled, {});
  assert.equal(fallback.environment, ENVIRONMENTS.DEFAULT);
  assert.equal(fallback.source.rejectedEnvironment, ENVIRONMENTS.ANDROID);
});

test('Host 仅在 Android 会话披露发现入口，环境与 provider 独立控制执行', async (t) => {
  const connection = createFakeConnectionService({
    admit: () => ({ peer: { id: 'android-peer' } }),
    browserPeer: { id: 'android-peer' },
  });
  const adb = {
    resolve: async () => { throw Object.assign(new Error('No ADB in this fixture'), { code: 'ANDROID_ADB_NOT_FOUND' }); },
    run: async () => { throw new Error('The configuration test must not execute ADB commands'); },
  };
  const harness = await createHarness({ name: 'android-config', connection, applyOptions: { android: { adb } } });
  t.after(() => harness.dispose());

  const SESSION = 'android-config-agent';
  const sessionHeaders = { 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': SESSION };
  const request = (method, path, body) => harness.request({
    method, path: '/plugins/ui-testing' + path, body, headers: sessionHeaders,
  });
  const agent = { id: SESSION, session: { header: { cwd: harness.workspaceDir } } };
  const admission = () => harness.evaluateAdmission(agent);
  const switchTo = (environment) => harness.invoke('environment_switch', { action: 'select', environment }, { agent });
  const readPanel = async () => (await request('GET', '/config?view=panel')).json;
  async function configureEnvironment(id, patch) {
    const { revision } = await readPanel();
    const result = await request('PUT', '/config', {
      scope: 'global', expectedRevision: revision, patch: { environments: { [id]: patch } },
    });
    assert.equal(result.statusCode, 200, result.json?.error);
  }
  const discoveryTools = ['android_tools', 'android_capabilities'];
  const androidTools = (admitted) => [...admitted].filter((tool) => tool.startsWith('android_')).sort();

  assert.equal((await readPanel()).resolved.selectableEnvironments.includes(ENVIRONMENTS.ANDROID), false);
  assert.equal((await switchTo(ENVIRONMENTS.ANDROID)).error?.code, 'ADAPTER_DISABLED');
  assert.deepEqual(androidTools(await admission()), []);

  await configureEnvironment(ENVIRONMENTS.ANDROID, { enabled: true });
  assert.ok((await readPanel()).resolved.selectableEnvironments.includes(ENVIRONMENTS.ANDROID));
  assert.deepEqual(androidTools(await admission()), [], 'opening a setting must not switch the Web session');

  const global = (await request('GET', '/config?view=global')).json;
  assert.equal(global.config.global.environments[ENVIRONMENTS.ANDROID].providers[androidNative].enabled, true);
  const readiness = global.readiness.environments.find((item) => item.id === ENVIRONMENTS.ANDROID);
  assert.equal(readiness.support, 'supported');
  assert.equal(readiness.axes.support.status, 'supported');
  assert.equal(readiness.axes.dependency.reason, 'ANDROID_ADB_NOT_FOUND');

  const chosen = await switchTo(ENVIRONMENTS.ANDROID);
  assert.equal(chosen.ok, true, chosen.error?.message);
  assert.equal(chosen.value.current.environment, ENVIRONMENTS.ANDROID);
  const admitted = await admission();
  assert.deepEqual(androidTools(admitted), [...discoveryTools].sort());
  assert.deepEqual([...admitted].filter((tool) => /^(browser|blender)_/u.test(tool)), []);

  const tierTools = {
    p0: 'android_screenshot', t1: 'android_status', t2: 'android_tree',
    t3: 'android_vision_find', t4: 'android_motion_session',
    network: 'android_network_session', memory: 'android_memory_snapshot', runtime: 'android_runtime',
    resource: 'android_resource', trace: 'android_trace_query', performance: 'android_frame_stats',
  };
  const enabledGroups = new Set();
  for (const group of ['t3', 't1', 't2', 't4', 'network', 'memory', 'runtime', 'resource', 'trace', 'performance']) {
    const activated = await harness.invoke('android_tools', { action: 'activate', groups: [group] }, { agent });
    assert.equal(activated.ok, true, activated.error?.message);
    enabledGroups.add(group);
    if (group === 't3') enabledGroups.add('p0');
    const disclosed = await admission();
    for (const [tier, name] of Object.entries(tierTools)) {
      assert.equal(disclosed.has(name), enabledGroups.has(tier), `${group} activation: ${name}`);
    }
  }
  assert.equal((await harness.invoke('android_tools', { action: 'reset' }, { agent })).ok, true);
  assert.deepEqual(androidTools(await admission()), [...discoveryTools].sort());

  await configureEnvironment(ENVIRONMENTS.THREE_D, { enabled: true });
  assert.equal((await switchTo(ENVIRONMENTS.THREE_D)).ok, true);
  assert.deepEqual(androidTools(await admission()), []);
  assert.equal((await switchTo(ENVIRONMENTS.ANDROID)).ok, true);

  const capabilities = harness.tools.get('android_capabilities');
  await configureEnvironment(ENVIRONMENTS.ANDROID, { providers: { [androidNative]: { enabled: false } } });
  await assert.rejects(() => capabilities.execute({}, { agent }), { code: 'ADAPTER_DISABLED' });
  assert.deepEqual(androidTools(await admission()), []);

  await configureEnvironment(ENVIRONMENTS.ANDROID, { enabled: false });
  assert.equal((await readPanel()).resolved.selectableEnvironments.includes(ENVIRONMENTS.ANDROID), false);
  assert.equal((await switchTo(ENVIRONMENTS.ANDROID)).error?.code, 'ADAPTER_DISABLED');
});

test('Android GUI commands and Agent tools share tabs and the selected device', async (t) => {
  const device = {
    id: 'test-device', serial: 'evidence-device', transportId: '1', name: 'Test device',
    auth: 'authorized', channel: 'adb', transport: 'USB 有线',
  };
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ahtkAAAAASUVORK5CYII=', 'base64');
  const uploaded = Buffer.from([0x00, 0xff, 0x23, 0x67]);
  const delivered = [];
  const capturedAt = 1_700_000_000_000;
  let discovered = [];
  const harness = await createHarness({
    name: 'android-panel-routes',
    connection: createFakeConnectionService({
      admit: () => ({ peer: { id: 'android-routes-peer' } }), browserPeer: { id: 'android-routes-peer' },
    }),
    applyOptions: { android: {
      adb: { resolve: async () => 'fixture-adb' },
      devices: {
        list: async () => ({ devices: discovered }),
        connect: async (_workspace, args) => {
          assert.equal(args.id, device.id);
          return { device };
        },
      },
      operations: { async execute(selected, operation, args) {
        assert.equal(selected.serial, device.serial);
        if (operation === 'cleanup') return {};
        if (operation === 'frame') return { png, width: 1, height: 1, rotation: 0, capturedAt, latencyMs: 24 };
        assert.equal(operation, 'upload');
        delivered.push({ name: args.name, contents: await readFile(args.path) });
        return { kind: 'push' };
      } },
    } },
  });
  let server;
  t.after(async () => {
    await server?.close();
    await harness.dispose();
  });
  server = await startPluginHttpServer(harness);
  const id = 'android-routes-agent';
  const headers = { 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': id };
  const agent = { id, session: { header: { cwd: harness.workspaceDir } } };
  const execute = (name, args) => harness.invoke(name, args, { agent });
  const base = new URL('/plugins/ui-testing/', server.url);
  function request(path, options = {}) {
    const { method = 'POST', body, rawBody, extraHeaders } = options;
    return fetch(new URL(path, base), {
      method, headers: { ...headers, ...(body && { 'content-type': 'application/json' }), ...extraHeaders },
      body: body === undefined ? rawBody : JSON.stringify(body),
    });
  }
  async function command(action, args = {}) {
    const response = await request('android/command', { body: { action, args } });
    const value = await response.json();
    assert.equal(response.status, 200, value.error);
    assert.equal(value.ok, true);
    return value;
  }

  const config = await (await request('config?view=panel', { method: 'GET' })).json();
  async function configure(expectedRevision, android) {
    const response = await request('config', { method: 'PUT', body: {
      scope: 'global', expectedRevision, patch: { environments: { android } },
    } });
    const value = await response.json();
    assert.equal(response.status, 200, value.error);
  }
  await configure(config.revision, { enabled: true });
  const selection = await execute('environment_switch', { action: 'select', environment: ENVIRONMENTS.ANDROID });
  assert.equal(selection.ok, true, selection.error?.message);

  const initial = await command('state');
  assert.deepEqual(initial.devices, []);
  assert.equal(initial.tabs.length, 1);
  assert.equal(initial.tabs[0].deviceId, null);
  assert.equal(initial.activeTabId, initial.tabs[0].id);

  discovered = [device];
  const added = await command('tab.add');
  assert.equal(added.tabs.length, 2);
  assert.notEqual(added.activeTabId, initial.activeTabId);
  const connected = await command('device.connect', { id: device.id, tabId: added.activeTabId });
  assert.equal(connected.activeTabId, added.activeTabId);
  const tab = connected.tabs.find(({ id: tabId }) => tabId === connected.activeTabId);
  assert.equal(tab.deviceId, device.id);

  const p0 = await execute('android_tools', { action: 'activate', groups: ['p0'] });
  assert.equal(p0.ok, true, p0.error?.message);
  const listed = await execute('android_tabs', { action: 'list' });
  assert.equal(listed.ok, true, listed.error?.message);
  assert.deepEqual(listed.value.tabs, connected.tabs);
  assert.deepEqual(listed.value.devices, [device]);
  const agentSelection = await execute('android_tabs', { action: 'select', tabId: initial.activeTabId });
  assert.equal(agentSelection.ok, true, agentSelection.error?.message);
  assert.equal(agentSelection.value.activeTabId, initial.activeTabId);
  assert.equal((await command('state')).activeTabId, connected.activeTabId);

  const target = { tabId: tab.id, generation: tab.generation };
  const stale = await request('android/frame', { body: { ...target, generation: tab.generation - 1 } });
  assert.equal(stale.status, 409);
  assert.equal((await stale.json()).code, 'GENERATION_MISMATCH');
  const frame = await request('android/frame', { body: target });
  assert.equal(frame.status, 200);
  assert.equal(frame.headers.get('content-type'), 'image/png');
  assert.equal(frame.headers.get('x-android-width'), '1');
  assert.equal(frame.headers.get('x-android-height'), '1');
  assert.equal(frame.headers.get('x-android-latency-ms'), '24');
  assert.equal(frame.headers.get('x-android-captured-at'), String(capturedAt));
  assert.equal(frame.headers.get('x-android-geometry-version'), '1');
  assert.equal(frame.headers.get('x-android-rotation'), '0');
  assert.deepEqual(Buffer.from(await frame.arrayBuffer()), png);

  const annotation = await command('annotation.read', target);
  const shapes = [{ id: 'screen-outline', type: 'rect', x: 0, y: 0, width: 1, height: 1,
    color: '#ff0000', strokeWidth: 1, fill: false, stroke: true }];
  for (const invalid of [{ x: undefined, x1: 0 }, { strokeWidth: undefined }, { id: 'bad.id' }]) {
    const rejected = await request('android/command', { body: { action: 'annotation.write', args: {
      ...target, geometryVersion: annotation.geometryVersion, expectedRevision: annotation.revision,
      shapes: [{ ...shapes[0], ...invalid }],
    } } });
    assert.equal(rejected.status, 400);
    assert.equal((await command('annotation.read', target)).revision, annotation.revision);
  }
  const written = await command('annotation.write', {
    ...target, geometryVersion: annotation.geometryVersion, expectedRevision: annotation.revision, shapes,
  });
  const agentAnnotation = await execute('android_annotation', { action: 'read', ...target });
  assert.equal(agentAnnotation.ok, true, agentAnnotation.error?.message);
  assert.equal(agentAnnotation.value.revision, written.revision);
  assert.deepEqual(agentAnnotation.value.shapes, shapes);

  const query = new URLSearchParams({ ...target, name: 'evidence.bin' });
  const upload = await request(`android/upload?${query}`, { rawBody: uploaded });
  assert.equal(upload.status, 200, await upload.clone().text());
  assert.equal((await upload.json()).kind, 'push');
  assert.deepEqual(delivered, [{ name: 'evidence.bin', contents: uploaded }]);

  const currentConfig = await (await request('config?view=panel', { method: 'GET' })).json();
  await configure(currentConfig.revision, { providers: { [androidNative]: { enabled: false } } });
  for (const path of ['android/command', 'android/frame', `android/upload?${query}`]) {
    const blocked = await request(path, { body: { action: 'state' } });
    assert.equal(blocked.status, 409);
    assert.equal((await blocked.json()).code, 'ADAPTER_DISABLED');
  }
  assert.equal(delivered.length, 1);
});

test('Android environment tool envelopes preserve the tool-owned capture session id', async (t) => {
  const connection = createFakeConnectionService({
    admit: () => ({ peer: { id: 'android-envelope-peer' } }),
    browserPeer: { id: 'android-envelope-peer' },
  });
  const device = { id: 'fixture-device', serial: 'fixture-serial', transportId: '1', physicalId: 'fixture-physical',
    name: 'Fixture', mode: 'emulator', endpoint: 'fixture-serial', auth: 'authorized', channel: 'adb',
    transport: '模拟器', version: '12', aliases: ['fixture-serial'] };
  const harness = await createHarness({
    name: 'android-session-envelope',
    connection,
    applyOptions: { android: {
      adb: {
        resolve: async () => 'fixture-adb',
        run: async () => Buffer.from(''),
        shell: async () => '** MEMINFO in pid 42 [test.demo] **\n  Native Heap 300 122\n App Summary\n Java Heap: 200 123\n Native Heap: 137 140\n Graphics: 12\n TOTAL PSS: 700 TOTAL RSS: 990 TOTAL SWAP PSS: 32\n Views: 45 ViewRootImpl: 1\n AppContexts: 4 Activities: 1\n WebViews: 0',
      },
      devices: {
        list: async () => ({ devices: [device] }),
        connect: async () => ({ device }),
        verify: async value => value,
        remember: async () => {},
        remove: async () => ({}),
      },
      visual: { drop() {}, dispose() {} },
      operations: { async execute(_device, operation) {
        if (operation === 'cleanup') return {};
        assert.equal(operation, 'status');
        return { package: 'test.demo', pid: 42, component: 'test.demo/.Main', activity: 'test.demo/.Main',
          windowId: 'fixture-window' };
      } },
    } },
  });
  t.after(() => harness.dispose());
  const agentId = 'android-envelope-agent';
  const agent = { id: agentId, session: { header: { cwd: harness.workspaceDir } } };
  const headers = { 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': agentId };
  const request = (method, path, body) => harness.request({ method, path: '/plugins/ui-testing' + path, body, headers });
  const panel = (await request('GET', '/config?view=panel')).json;
  const configured = await request('PUT', '/config', {
    scope: 'global', expectedRevision: panel.revision, patch: { environments: { android: { enabled: true } } },
  });
  assert.equal(configured.statusCode, 200, configured.json?.error);
  assert.equal((await harness.invoke('environment_switch', { action: 'select', environment: ENVIRONMENTS.ANDROID }, { agent })).ok, true);
  for (const [name, args] of [
    ['android_tools', { action: 'activate', groups: ['p0', 'memory'] }],
    ['android_devices', { action: 'connect', id: device.id, channel: 'adb' }],
  ]) {
    const result = await harness.invoke(name, args, { agent });
    assert.equal(result.ok, true, result.error?.message);
  }
  const started = await harness.invoke('android_memory_session', { action: 'start' }, { agent });
  assert.equal(started.ok, true, started.error?.message);
  const value = started.value;
  assert.match(value.sessionId, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/u);
  assert.equal(value.agentSessionId, agentId);
  assert.notEqual(value.sessionId, agentId);
  assert.equal(value.samples[0].package, 'test.demo');
});

test('设置页显示 Android 原生 provider 已接入，另外三张卡片仍为规划中', async () => {
  const catalogSource = await readFile(new URL('../../client/settings/catalog.js', import.meta.url), 'utf8');
  const start = catalogSource.indexOf("id: 'android', title: 'Android 视图'");
  assert.ok(start > 0, '找不到 Android 设置页分组');
  const end = catalogSource.indexOf("id: 'tui', title:", start);
  const block = catalogSource.slice(start, end > start ? end : undefined);

  assert.match(block, /(?:id: 'android-native'|plannedTarget\('android-native')[\s\S]*?state: 'supported'/u);
  for (const planned of ['android-webview', 'android-flutter', 'react-native']) {
    assert.match(block, new RegExp(`plannedTarget\\('${planned}'`, 'u'), planned + ' 必须仍是 planned 卡片');
  }
  assert.equal([...block.matchAll(/state: 'supported'/gu)].length, 1);
});

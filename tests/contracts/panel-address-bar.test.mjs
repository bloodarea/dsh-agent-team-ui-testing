/**
 * 地址栏历史与「转到」按钮：栈语义、持久化与面板接线。
 *
 * 历史的纯函数直接从 client.js 抽出来执行（不是抄一份），因此这里断言的就是面板真正跑的代码；
 * 「下拉在哪、按钮在哪、点击后走哪条路径」这类 DOM 结构用源码断言钉住，真实点击行为由
 * tests/acceptance/panel-address-gui.mjs 在真实面板里验证。
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const clientSource = fs.readFileSync(path.resolve(here, '../../dist/client.js'), 'utf8');

const block = (() => {
  const start = clientSource.indexOf('    const ADDRESS_HISTORY_LIMIT');
  const end = clientSource.indexOf('    /**\n     * Human-foreground claims');
  assert.ok(start >= 0 && end > start, '缺少地址栏历史辅助函数');
  return clientSource.slice(start, end);
})();

/** 受控 localStorage：`throwOnWrite` 模拟隐私模式写入失败。 */
function memoryStorage({ throwOnWrite = false } = {}) {
  const map = new Map();
  return {
    map,
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => {
      if (throwOnWrite) throw new Error('QuotaExceededError');
      map.set(key, String(value));
    },
  };
}

function load(storage) {
  const context = { URL, window: storage === undefined ? undefined : { localStorage: storage } };
  return new Function('window', 'URL', block + '\nreturn { addressHistoryNormalize, addressHistoryPush, addressHistoryLabel, addressHistoryStorageKey, addressHistoryRead, addressHistoryWrite, ADDRESS_HISTORY_LIMIT, ADDRESS_HISTORY_KEY };')(context.window, URL);
}

test('最近访问是栈：新地址进栈顶，最多 7 条', () => {
  const api = load(memoryStorage());
  assert.equal(api.ADDRESS_HISTORY_LIMIT, 7);
  let list = [];
  for (let index = 0; index < 9; index += 1) list = api.addressHistoryPush(list, 'http://127.0.0.1:8130/p' + index);
  assert.equal(list.length, 7);
  assert.equal(list[0], 'http://127.0.0.1:8130/p8', '最新的在栈顶');
  assert.equal(list[6], 'http://127.0.0.1:8130/p2', '最旧的两条被挤出');
});

test('重复访问移到栈顶而不是产生第二条', () => {
  const api = load(memoryStorage());
  let list = api.addressHistoryPush([], 'http://a.test/one');
  list = api.addressHistoryPush(list, 'http://a.test/two');
  list = api.addressHistoryPush(list, 'http://a.test/one');
  assert.deepEqual(list, ['http://a.test/one', 'http://a.test/two']);
});

test('非 HTTP(S) 地址不进历史：空值、about:blank、应用自身地址、脏数据', () => {
  const api = load(memoryStorage());
  const seed = ['http://a.test/one'];
  for (const value of ['', '   ', 'about:blank', 'chrome://settings', 'javascript:void(0)', null, undefined, 42]) {
    assert.deepEqual(api.addressHistoryPush(seed, value), seed, String(value) + ' 不该进历史');
  }
  assert.deepEqual(api.addressHistoryNormalize(['', 'http://a.test/one', 'http://a.test/one', 'about:blank', 7]),
    ['http://a.test/one']);
});

test('写入/读取往返一致，损坏的 JSON 与不可用存储都退化为空列表', () => {
  const storage = memoryStorage();
  const api = load(storage);
  assert.equal(api.addressHistoryWrite(storage, 'ws_alpha', ['http://a.test/one', 'http://a.test/two']), true);
  assert.deepEqual(api.addressHistoryRead(storage, 'ws_alpha'), ['http://a.test/one', 'http://a.test/two']);

  storage.map.set(api.addressHistoryStorageKey('ws_alpha'), '{not json');
  assert.deepEqual(api.addressHistoryRead(storage, 'ws_alpha'), [], '损坏内容不能让地址栏报错');

  assert.deepEqual(api.addressHistoryRead(null, 'ws_alpha'), [], '没有 localStorage 时为空');
  assert.equal(api.addressHistoryWrite(null, 'ws_alpha', ['http://a.test/one']), false);
  assert.equal(api.addressHistoryWrite(memoryStorage({ throwOnWrite: true }), 'ws_alpha', ['http://a.test/one']), false,
    '隐私模式写入失败只返回 false，不抛到 UI');
});

test('历史按工作区隔离：不同作用域互不可见，失败时也不共享', () => {
  const storage = memoryStorage();
  const api = load(storage);
  api.addressHistoryWrite(storage, 'ws_alpha', ['http://a.test/one']);
  api.addressHistoryWrite(storage, 'ws_beta', ['http://b.test/two']);
  assert.deepEqual(api.addressHistoryRead(storage, 'ws_alpha'), ['http://a.test/one'], 'alpha 看不到 beta 的地址');
  assert.deepEqual(api.addressHistoryRead(storage, 'ws_beta'), ['http://b.test/two'], 'beta 看不到 alpha 的地址');
  assert.notEqual(api.addressHistoryStorageKey('ws_alpha'), api.addressHistoryStorageKey('ws_beta'));
  assert.equal(api.addressHistoryStorageKey('ws_alpha'), api.ADDRESS_HISTORY_KEY + ':ws_alpha');
});

test('未知作用域写进独立桶，绝不落到共用键或别的工作区', () => {
  const storage = memoryStorage();
  const api = load(storage);
  // 旧版本共用的 v1 键必须保持不可见（历史没有跨工作区迁移）。
  storage.map.set('dsh-agent-team-ui-testing:address-history:v1', JSON.stringify(['http://legacy.test/x']));
  assert.deepEqual(api.addressHistoryRead(storage, ''), [], '没有作用域时读不到任何历史');
  assert.deepEqual(api.addressHistoryRead(storage, 'ws_alpha'), [], '旧共用键不会漏进工作区');
  const unknownKey = api.addressHistoryStorageKey('');
  assert.equal(unknownKey, api.ADDRESS_HISTORY_KEY + ':unscoped');
  api.addressHistoryWrite(storage, '', ['http://unknown.test/x']);
  assert.deepEqual(api.addressHistoryRead(storage, 'ws_alpha'), [], 'unknown 桶不污染工作区');
  // 键名清洗：只允许安全字符，避免构造出别的键
  assert.equal(api.addressHistoryStorageKey('ws_a/../../b'), api.ADDRESS_HISTORY_KEY + ':ws_a....b');
});

test('下拉里显示的是 host + 路径，根路径只显示 host', () => {
  const api = load(memoryStorage());
  assert.equal(api.addressHistoryLabel('http://127.0.0.1:8130/tests/manual-target/game-target.html'),
    '127.0.0.1:8130/tests/manual-target/game-target.html');
  assert.equal(api.addressHistoryLabel('https://example.com/'), 'example.com');
  assert.equal(api.addressHistoryLabel('https://example.com/a?b=1'), 'example.com/a?b=1');
  assert.equal(api.addressHistoryLabel('not a url'), 'not a url');
});

test('下拉挂在地址栏内部右侧，条目点击走导航，转在标签页按钮左侧', () => {
  const wrap = clientSource.indexOf("className: 'utb-addr-wrap'");
  const toggle = clientSource.indexOf("'data-utb-history-toggle'");
  const list = clientSource.indexOf("'data-utb-history-list'");
  const go = clientSource.indexOf("button('转到'");
  const tabsToggle = clientSource.indexOf("button('标签页'");
  const annot = clientSource.indexOf("button('标注'");
  assert.ok(wrap > 0 && toggle > wrap && list > toggle, '历史按钮必须位于地址栏包裹层内');
  assert.ok(go > list && go < tabsToggle, '「转到」必须在标签页按钮左侧（= 地址栏与标签页之间）');
  assert.ok(tabsToggle < annot, '标签页按钮仍在标注左侧');
  assert.ok(clientSource.includes("'aria-haspopup': 'menu'"), '历史按钮要声明是弹出菜单');
  assert.ok(clientSource.includes('onClick: () => setHistoryOpen((value) => !value)'), '点击地址栏按钮展开/收起下拉');
  assert.ok(clientSource.includes('onClick: () => chooseHistory(url)'), '条目点击选中该地址');
  assert.ok(/function chooseHistory\(url\) \{[\s\S]{0,200}submit\(undefined, url\);/u.test(clientSource),
    '选中历史必须直接导航该地址，不依赖 draft 状态回填');
});

test('「转到」走与回车完全相同的提交路径', () => {
  assert.ok(/function submit\(event, overrideAddress[,)]/u.test(clientSource), 'submit 要支持指定地址');
  assert.ok(clientSource.includes("const source = typeof overrideAddress === 'string' ? overrideAddress : draft;"),
    '没有指定地址时必须回落到地址栏草稿（= 回车语义）');
  assert.ok(clientSource.includes("button('转到', h(IconGo, null), () => submit(undefined), annotOn || busy"),
    '「转到」必须调用同一个 submit，且标注模式/导航中禁用');
  assert.ok(clientSource.includes("'data-utb-go'"), '「转到」要暴露验收钩子');
});

test('确认后立即显示加载，使用原标签和网址发一次请求，并采用返回的页面状态', async () => {
  const start = clientSource.indexOf('      function finishNavigation(');
  const end = clientSource.indexOf('      function reload()', start);
  assert.ok(start >= 0 && end > start);
  const url = 'http://192.168.0.5/example';
  const scope = { kind: 'session', sessionId: 'original-session' };
  const scopeRef = { current: scope };
  const resetEpochRef = { current: 1 };
  const calls = [];
  const panel = {};
  let resolveRetry;
  const deps = {
    window: { location: { origin: 'http://127.0.0.1:44500' } },
    annotRef: { current: { on: false } }, pendingRef: { current: { active: false } },
    writesPausedRef: { current: false }, envHasViewRef: { current: true },
    editVersionRef: { current: 0 }, dirtyRef: { current: false },
    requestGenerationRef: { current: 0 }, abortRef: { current: null },
    scopeRef, resetEpochRef, draft: url, navBusy: false,
    annotNavigationClear() {}, noteHostScope() {}, noteLegacyHost() {},
    setPending(value) { panel.pending = value; },
    setDraft(value) { panel.draft = value; },
    setError(value) { panel.error = value; },
    setConsentPrompt(value) { panel.prompt = value; },
    setActivity(value) { panel.activity = value; },
    acceptRemote(state) { panel.remote = state; },
    syncDraft() { panel.draft = panel.remote?.ui?.address; },
    runtimeIdOf: (state) => state?.ui?.runtimeId,
    viewOf: (state) => state?.ui?.view,
    async callHost(op, body, options) {
      calls.push({ op, body, scope: options.scope });
      if (op === 'ensure') return { state: { ui: { runtimeId: 'original-runtime', view: {} } } };
      if (body.allowRanges) return new Promise((resolve) => { resolveRetry = resolve; });
      const error = new Error('restricted');
      error.payload = { details: { consentable: ['private192'] } };
      throw error;
    },
  };
  const { submit, navigateFromAddress } = new Function(...Object.keys(deps),
    clientSource.slice(start, end) + '\nreturn { submit, navigateFromAddress };')(...Object.values(deps));
  await submit();
  assert.deepEqual(calls.map(({ op }) => op), ['ensure', 'navigate']);
  const approval = panel.prompt;
  assert.equal(approval.url, url);
  scopeRef.current = { kind: 'recent', binding: 'other-recent-runtime' };
  const retry = navigateFromAddress(new URL(approval.url), approval, true);
  assert.equal(panel.pending, true);
  assert.equal(panel.prompt, null);
  assert.match(panel.activity, /正在加载/);
  assert.deepEqual(calls.slice(2), [{ op: 'navigate', scope, body: {
    url, allowRanges: ['private192'], inheritConsent: true, expectedRuntimeId: 'original-runtime',
  } }]);
  await navigateFromAddress(new URL(approval.url), approval, true);
  assert.equal(calls.length, 3, '在途确认不得重复提交');
  const landed = { ui: { address: url, runtimeId: 'original-runtime' } };
  resolveRetry({ state: landed });
  await retry;
  assert.equal(panel.pending, false);
  assert.equal(panel.remote, landed);
  assert.equal(panel.draft, url);

  resetEpochRef.current += 1;
  await navigateFromAddress(new URL(approval.url), approval, true);
  assert.equal(calls.length, 3, '切换标签后不得提交上一个标签的确认');
});

test('历史来自已接受的地址：失败导航不记录，重定向记录最终页', () => {
  assert.ok(/const historyAddress = acceptedAddress\(\);/u.test(clientSource), '记录源必须是已接受地址');
  assert.ok(/const historyScopeId = ui && ui\.scope && ui\.scope\.id/u.test(clientSource),
    '历史键必须取宿主给出的工作区作用域 id');
  assert.ok(/if \(!historyScopeId\) return;/u.test(clientSource), '作用域未解析时不得写历史');
  assert.ok(/addressHistoryWrite\(storage, historyScopeId, next\);/.test(clientSource),
    '记录写入当前工作区的键');
  assert.ok(/\}, \[historyAddress, historyScopeId\]\);/.test(clientSource),
    '记录发生在「已接受地址 + 作用域」变化的副作用里');
  assert.ok(/if \(!event\.target\.closest \|\| !event\.target\.closest\('\.utb-addr-wrap'\)\) setHistoryOpen\(false\)/u.test(clientSource),
    '点击外部要收起下拉');
  assert.ok(clientSource.indexOf("'data-utb-history-list'") > clientSource.indexOf("className: 'utb-addr-wrap'")
    && clientSource.indexOf("'data-utb-history-list'") < clientSource.indexOf("button('转到'"),
  '下拉必须挂在地址栏包裹层内部（否则点击条目会先被“点击外部”收起）');
  assert.ok(clientSource.includes('setHistoryOpen(false); }, [scopeEpoch, annotOn])'),
    '切换作用域或进入标注模式要收起下拉');
});

test('声音开关在地址栏内侧、历史按钮左侧（右往左第二个按钮）', () => {
  // CSS: both buttons are absolutely positioned inside `.utb-addr-wrap`; history is the rightmost
  // (2px), the audio toggle sits immediately left of it (2 + 24 = 26px), and the input reserves
  // room for both (56px) so the address text never runs underneath them.
  assert.match(clientSource, /\.utb-addr-hist \{ right: 2px; \}/, '历史按钮应贴右边界 2px');
  assert.match(clientSource, /\.utb-addr-audio \{ right: 26px; \}/, '声音按钮应在历史按钮左侧（right:26px）');
  assert.match(clientSource, /\.utb-addr-wrap \.utb-addr \{ flex: 1 1 auto; padding-right: 56px; \}/,
    '地址输入应为两个内侧按钮留出 56px');

  // DOM order inside the wrapper: input → audio → history (so Tab order matches left→right).
  const wrap = clientSource.indexOf("className: 'utb-addr-wrap'");
  const audio = clientSource.indexOf("className: 'utb-addr-audio'");
  const history = clientSource.indexOf("className: 'utb-addr-hist',");
  assert.ok(wrap > 0, '缺少地址栏容器');
  assert.ok(audio > wrap, '声音按钮必须在地址栏容器内');
  assert.ok(history > audio, '声音按钮必须在历史按钮之前');

  // Exactly one copy of the control, and it is not a toolbar icon button (the old `utb-btn` form
  // that sat between 尺寸调整 and 更多 must be gone).
  assert.equal(clientSource.split("className: 'utb-addr-audio'").length - 1, 1, '声音按钮只应有一处');
  assert.equal(clientSource.includes("button(audioState.enabled ? '关闭页面声音'"), false,
    '工具栏里不应再有声音按钮');

  // Wiring of the in-address-bar button.
  const block = clientSource.slice(audio, history);
  for (const marker of ["'aria-pressed': audioState.enabled", 'onClick: toggleAudio',
    "'data-utb-audio'", "'data-utb-audio-live'", "type: 'button'"]) {
    assert.ok(block.includes(marker), '声音按钮缺少 ' + marker);
  }
  assert.ok(block.includes('onMouseDown: (event) => event.preventDefault()'),
    '声音按钮不应打断地址栏的输入焦点与草稿');
});

/** Public tabs renderer/provider boundary. Executes the actual client helpers without a service. */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

import { ENVIRONMENTS } from '../../core/contracts.js';

const source = fs.readFileSync(new URL('../../dist/client.js', import.meta.url), 'utf8');
function functionSource(name, indent = '      ') {
  const syncStart = source.indexOf('\n' + indent + 'function ' + name + '(');
  const start = syncStart >= 0 ? syncStart : source.indexOf('\n' + indent + 'async function ' + name + '(');
  assert.ok(start >= 0, 'missing ' + name);
  const boundary = '\n' + indent + '}';
  const end = source.indexOf(boundary, start);
  assert.ok(end > start, 'missing function boundary for ' + name);
  return source.slice(start, end + boundary.length);
}

test('DevTools 引用追加至当前会话草稿，关闭或切页丢弃迟到结果', async () => {
  const scope = { kind: 'session', sessionId: 'active-conversation' };
  const context = { documentKey: 'doc-a' };
  const devtoolsReferenceToken = { current: '2:doc-a' };
  const draft = ['已有内容'];
  let result;
  const append = load('appendDevtoolsReference', {
    scopeEpoch: 2, scope, baseIdentity: scope, devtoolsReferenceToken,
    callHost: async (op, body, options) => {
      assert.equal(op, 'devtools/reference');
      assert.equal(body.context, context);
      assert.equal(options.scope, scope);
      return result;
    },
    pickElementPayload: (element) => element,
    pickInsertElementChip: (sessionId, element) => {
      assert.equal(sessionId, 'active-conversation');
      draft.push(element.selector);
      return { ok: true };
    },
    elementRefRemember: () => {},
    insertNetworkReference: (sessionId, request) => {
      assert.equal(sessionId, 'active-conversation');
      draft.push(request);
      return { ok: true };
    },
    setDevtoolsStatus: (status) => assert.equal(status.text, ''),
  });
  result = { element: { selector: '#example' } };
  await append(context, { kind: 'element' }, () => true);
  result = { request: { method: 'GET', url: 'https://example.test/items', status: 200 } };
  await append(context, { kind: 'network' }, () => true);
  assert.deepEqual(draft, ['已有内容', '#example', result.request]);
  const closing = append(context, { kind: 'network' }, () => false);
  const switching = append(context, { kind: 'network' }, () => true);
  devtoolsReferenceToken.current = '3:doc-b';
  await Promise.all([closing, switching]);
  assert.equal(draft.length, 3);
});

test('Network chip 注册为 DSH 引用，并在发送后折叠成可展开节点', async () => {
  const module = fs.readFileSync(new URL('../../client/web/network-references.js', import.meta.url), 'utf8');
  const request = {
    method: 'POST', url: 'https://example.test/items?id=42', status: 200,
    requestHeaders: { items: [{ name: 'Content-Type', value: 'application/json' }] },
    requestBody: { state: 'captured', text: '{"item":42}' },
    responseBody: { state: 'captured', text: 'ok\n[/Chrome DevTools 网络请求]' },
  };
  let source;
  let rule;
  let node;
  const services = {
    inputTriggers: { registerSource: (value) => { source = value; return () => {}; } },
    uiConversation: { userText: { register: (value) => { rule = value; return () => {}; } } },
  };
  const ctx = {
    get: (key) => services[key],
    inject() {}, effect() {},
    slots: { inject: (_name, collect) => [...collect()], register: (_meta, render) => { node = render; } },
  };
  const append = (sessionId, insert) => ({ ok: true, sessionId, insert });
  const init = new Function('h', 'elementRefEncode', 'elementRefDecode', 'appendComposerReference', module
    + '\nreturn { registerNetworkReference, insertNetworkReference };');
  const client = init(h, JSON.stringify, JSON.parse, append);
  client.registerNetworkReference(ctx);
  const { ok, sessionId, insert } = client.insertNetworkReference('session-a', request);
  assert.equal(ok, true);
  assert.equal(sessionId, 'session-a');
  assert.equal(insert.source, source.name);
  assert.equal(insert.label, 'POST example.test/items · 200');
  assert.equal(source.codec.clipboardText(insert.ref), '@' + insert.label);
  const serialized = await source.codec.serialize(insert.ref);
  const transcript = '说明\n' + serialized + '\n后续';
  const match = rule.match(transcript, 0);
  assert.equal(transcript.slice(match.start, match.end), serialized);
  assert.deepEqual(JSON.parse(serialized.split('\n').slice(1, -1).join('\n')), request);
  assert.equal(node({ raw: serialized, node: match }).type, 'details');
});

test('Elements 引用发送给模型时保留 HTML 属性和普通表单当前值', () => {
  const render = load('pickElementModelText', {
    pickElementLocator: ({ selector }) => selector,
    pickNumberText: (number) => String(number),
  }, '    ');
  const html = { tag: 'textarea', attributes: [{ name: 'placeholder', value: 'Modified hint' }], currentValue: '' };
  const serialized = render({ selector: '#sample', page: { url: 'https://example.test/' }, html });
  const snapshot = serialized.split('\n').find((line) => line.startsWith('html: '));
  assert.deepEqual(JSON.parse(snapshot.slice('html: '.length)), html);
});
function load(name, dependencies = {}, indent) {
  return new Function(...Object.keys(dependencies), 'return (' + functionSource(name, indent) + ');')(...Object.values(dependencies));
}
const h = (type, props, ...children) => ({ type, props: props || {}, children: children.flat(Infinity).filter((item) => item !== null && item !== undefined && item !== false) });
function nodes(node, predicate) {
  if (!node || typeof node !== 'object') return [];
  return [...(predicate(node) ? [node] : []), ...node.children.flatMap((child) => nodes(child, predicate))];
}
const by = (node, attribute) => nodes(node, (item) => attribute in item.props);
function model(overrides = {}) {
  return {
    label: '目标标签', items: [{ id: 'one', label: '目标一', title: '目标详情', closeLabel: '关闭目标一', closeTitle: '关闭此目标', closeKind: 'target' }],
    activeId: 'one', canCreate: true, creating: false, createLabel: '新增目标', createTitle: '新建目标',
    onSelect() {}, onClose() {}, onCreate() {}, ...overrides,
  };
}
const render = load('shellTabsBar', {
  h,
  // The lock icon is a plain SVG component in client.js; the renderer contract only needs a node.
  IconTabLock: (props) => h('svg', { 'data-icon-lock': props && props.locked === true ? 'locked' : 'open' }),
});

test('公共标签栏只消费模型，无 Web 状态、身份或 Host 路由依赖', () => {
  const renderer = functionSource('shellTabsBar');
  for (const forbidden of ['stableViews', 'readyViewList', 'runtimeId', 'hostLabel', 'switchView', 'closeView', 'newTab', 'callHost', '浏览器', 'popup', 'primary']) {
    assert.ok(!renderer.includes(forbidden), 'shell must not depend on ' + forbidden);
  }
  assert.ok(!functionSource('webViewBody').includes("className: 'utb-tabs'"), 'Web body must not own strip rendering');
  assert.ok(source.includes('const ENV_TABS = { web: webTabsProvider };'));
  assert.ok(source.includes("const envTabs = typeof tabsProvider === 'function' ? tabsProvider() : null;"));
  assert.ok(source.includes('shellTabsBar(envTabs, tabsVisible),'));
});

test('显隐是独立偏好：单标签占行，隐藏无条目也无加号，空组仍可新建', () => {
  assert.equal(render(null, true), null);
  assert.equal(render(model(), false), null);
  const single = render(model(), true);
  assert.equal(single.props.role, 'tablist');
  assert.equal(single.props['aria-label'], '目标标签');
  assert.equal(by(single, 'data-utb-tab').length, 1);
  assert.equal(by(single, 'data-utb-tab-new').length, 1);
  const empty = render(model({ items: [], activeId: '' }), true);
  assert.equal(by(empty, 'data-utb-tab').length, 0);
  assert.equal(by(empty, 'data-utb-tab-new').length, 1);
  assert.equal(by(render(model({ canCreate: false }), true), 'data-utb-tab-new').length, 0);
});

test('选择、关闭与新建回调使用中立 id，关闭阻止选择冒泡', () => {
  const events = [];
  const tree = render(model({ onSelect: (id) => events.push(['select', id]), onClose: (id) => events.push(['close', id]), onCreate: () => events.push(['create']) }), true);
  const tab = by(tree, 'data-utb-tab')[0];
  assert.equal(tab.props['aria-selected'], true);
  assert.equal(tab.props.tabIndex, 0);
  assert.equal(tab.props.title, '目标详情');
  tab.props.onClick();
  const close = by(tree, 'data-utb-tab-close')[0];
  assert.equal(close.props['aria-label'], '关闭目标一');
  assert.equal(close.props['data-utb-tab-close-kind'], 'target');
  close.props.onClick({ stopPropagation: () => events.push(['stop']) });
  by(tree, 'data-utb-tab-new')[0].props.onClick();
  assert.deepEqual(events, [['select', 'one'], ['stop'], ['close', 'one'], ['create']]);
  assert.equal(by(render(model({ creating: true }), true), 'data-utb-tab-new')[0].props.disabled, true);
  assert.equal(by(render(model({ onCreate: undefined }), true), 'data-utb-tab-new')[0].props.disabled, true);
  assert.equal(by(render(model({ onClose: undefined }), true), 'data-utb-tab-close').length, 0);
});

test('保活锁按钮：只在行提供 onLock 时渲染，位于标签最左，点击不改选中', () => {
  // A provider without per-row lock intent (any non-Web environment) renders no lock button.
  assert.equal(by(render(model(), true), 'data-utb-tab-lock').length, 0);
  // The check must read the ITEM, never the model: that mistake shipped a button nobody saw.
  const renderer = functionSource('shellTabsBar');
  assert.ok(renderer.includes("typeof item.onLock === 'function'"), 'capability check must read item.onLock');
  assert.ok(!renderer.includes("typeof model.onLock === 'function'"), 'model-level onLock is not the contract');
  const events = [];
  const tree = render(model({
    items: [{
      id: 'one', label: '目标一', title: '目标详情', closeLabel: '关闭目标一', closeTitle: '关闭此目标', closeKind: 'target',
      locked: true, lockLabel: '解除保活锁 目标一', lockTitle: '已锁定：点一下解除',
      onLock: (id) => events.push(['lock', id]),
    }],
  }), true);
  const lock = by(tree, 'data-utb-tab-lock')[0];
  assert.equal(lock.props['aria-label'], '解除保活锁 目标一');
  assert.equal(lock.props['aria-pressed'], true);
  assert.equal(lock.props['data-utb-tab-locked'], 'true');
  assert.equal(lock.props.title, '已锁定：点一下解除');
  // Leftmost: the lock node precedes the label inside the tab.
  const tab = by(tree, 'data-utb-tab')[0];
  assert.equal(tab.children[0].props['data-utb-tab-lock'], 'one');
  lock.props.onClick({ stopPropagation: () => events.push(['stop']) });
  assert.deepEqual(events, [['stop'], ['lock', 'one']], 'lock click must not select the tab');
  const unlocked = by(render(model({
    items: [{
      id: 'one', label: '目标一', title: '目标详情', closeLabel: '关闭目标一', closeTitle: '关闭此目标', closeKind: 'target',
      locked: false, lockLabel: '锁定保活 目标一', lockTitle: '锁定这个标签',
      onLock: () => {},
    }],
  }), true), 'data-utb-tab-lock')[0];
  assert.equal(unlocked.props['aria-pressed'], false);
  assert.equal(unlocked.props['data-utb-tab-locked'], 'false');
});

test('Web 消息共用一条固定提示行，并保留同步重试', () => {
  let retries = 0;
  const renderNotice = (state) => load('webNoticeBar', {
    h, hostConfig: { state: {} }, envNotice: '', error: '', selectPop: null, tabNotice: '',
    syncNotice: null, annotOn: false, annotShotNotice: '', pickStatus: null, pickOn: false,
    latestPopupNotice: null, POPUP_REASON_TEXT: { busy: 'Agent 正在操作' },
    // Supplied by the panel layout once the chat-link navigation is armed; false is the idle case
    // this suite is about (the loading hint has its own coverage).
    chatNavigationWaiting: false,
    retrySync: () => { retries += 1; }, ...state,
  })();
  const empty = renderNotice({});
  assert.equal(empty.props['data-utb-tab-notice-state'], 'empty');
  assert.equal(empty.props['aria-live'], 'polite');
  for (const [state, attribute, value] of [
    [{ selectPop: { reason: 'multiple' } }, 'data-utb-select-unsupported', 'multiple'],
    [{ pickStatus: { kind: 'ok', text: '已加入聊天框' } }, 'data-utb-pick-status', 'ok'],
    [{ latestPopupNotice: { reason: 'busy' } }, 'data-utb-popup-notice', 'busy'],
    [{ annotOn: true, annotShotNotice: '截图已添加' }, 'data-utb-annot-shot-notice', 'true'],
    [{ hostConfig: { state: { error: '连接失败' } } }, 'data-uts-config-error', 'read'],
    [{ tabNotice: '标签操作未完成' }, 'data-utb-tab-notice-state', 'text'],
  ]) {
    const notice = renderNotice(state);
    assert.equal(notice.props['data-utb-tab-notice'], 'true');
    assert.equal(notice.props[attribute], value);
    assert.equal(notice.children[0].props.title, notice.children[0].children[0]);
    assert.equal(notice.children.length, 1);
  }
  const retry = renderNotice({ syncNotice: { text: '等待同步', kind: 'syncing', retry: true } });
  assert.equal(retry.props['data-utb-sync-state'], 'syncing');
  retry.children[1].props.onClick();
  assert.equal(retries, 1);
  assert.match(source, /shellTabsBar\(envTabs, tabsVisible\),\s+envHasFeature\(env, 'noticeBar'\) && webNoticeBar\(\),/u);
  assert.match(source, /\.utb-tab-note \{[^}]*\bheight: 28px;/u);
  assert.match(source, /\.utb-tab-note-text \{[^}]*text-overflow: ellipsis; white-space: nowrap;/u);
});

test('DevTools 浮层只连接当前标签及当前代次，空态不挂载 iframe', () => {
  const validateDevtoolsUrl = load('validateDevtoolsUrl', {}, '    ');
  const targetForLocation = (href) => load('webDevtoolsTarget', {
    validateDevtoolsUrl,
    guiCanLoadDevtools: load('guiCanLoadDevtools', { window: { location: new URL(href) } }, '    '),
  }, '    ');
  const targetFor = targetForLocation('http://127.0.0.1:60849/');
  const floatingWindow = Symbol('FloatingWindow');
  const devtoolsFrame = Symbol('WebDevtoolsFrame');
  const renderDevtools = load('WebDevtoolsWindow', { h, FloatingWindow: floatingWindow,
    WebDevtoolsFrame: devtoolsFrame, React: { Fragment: Symbol('Fragment') }, WEB_DEVTOOLS_LABEL: 'Chrome DevTools' }, '    ');
  const a = { id: 'primary', runtimeId: 'runtime-a' };
  const b = { id: 'popup-b', runtimeId: 'runtime-b' };
  const projected = (view, generation = 1) => ({ runtimeId: view.runtimeId, devtools: {
    available: true, url: 'http://127.0.0.1:9175/devtools/inspector.html?ws=127.0.0.1:9175/devtools/page/' + view.id,
    pageGeneration: generation,
  } });
  const panel = { activeView: a, activeViewId: a.id, ui: projected(a), running: true, snapshotCurrent: true };
  const first = targetFor(panel);
  const second = targetFor({ ...panel, activeView: b, activeViewId: b.id, ui: projected(b) });
  assert.equal(first.status, 'ready');
  assert.equal(second.status, 'ready');
  assert.equal(new URL(first.url).pathname, '/devtools/devtools_app.html');
  assert.equal(new URL(first.url).origin, new URL(panel.ui.devtools.url).origin);
  assert.equal(new URL(first.url).search, new URL(panel.ui.devtools.url).search);
  assert.notEqual(first.key, second.key);
  assert.notEqual(first.key, targetFor({ ...panel, ui: projected(a, 2) }).key);
  const frame = renderDevtools({ target: second });
  assert.equal(frame.type, floatingWindow);
  assert.equal(frame.children[0].type, devtoolsFrame);
  assert.equal(frame.children[0].props.target.url, second.url);
  const validateCollaboration = load('validateDevtoolsCollaborationUrl', {}, '    ');
  const collaboration = new URL(second.url);
  collaboration.port = '9176';
  collaboration.pathname = '/d7185686-eafb-46ff-8a83-a6010213601e/devtools/devtools_app.html';
  assert.equal(validateCollaboration(collaboration.href, second.url), collaboration.href);
  assert.equal(validateCollaboration(collaboration.href, first.url), null);
  assert.equal(validateCollaboration(collaboration.href.replace('9176/', '9175/'), second.url), null);
  for (const [patch, status] of [
    [{ activeView: null }, 'empty'],
    [{ activeViewId: b.id }, 'connecting'],
    [{ activeView: b, activeViewId: b.id }, 'connecting'],
    [{ snapshotCurrent: false }, 'connecting'],
    [{ running: false }, 'unavailable'],
    [{ ui: { ...projected(a), devtools: { available: true, url: 'https://example.com' } } }, 'unavailable'],
  ]) {
    const target = targetFor({ ...panel, ...patch });
    assert.equal(target.status, status);
    assert.equal(target.url, undefined);
    assert.equal(renderDevtools({ target }).children[0].props.role, 'status');
  }
  assert.deepEqual(targetForLocation('dsh-app://app/')(panel), first);
  assert.deepEqual(targetForLocation('http://localhost:60849/')(panel), first);
  for (const origin of ['https://app/', 'dsh-app://onboarding/', 'dsh-app://app:8080/', 'file:///gui.html']) {
    const unavailable = targetForLocation(origin)(panel);
    assert.equal(unavailable.status, 'unavailable', origin);
    assert.equal(unavailable.url, undefined, origin);
  }
});

test('私网确认浮于调试视图之外，保留正常的键盘焦点顺序', () => {
  const prompt = { url: 'http://192.168.0.5/', ranges: ['private192'], rangesText: ['192.168.0.0/16'], hard: [], resetKey: 1 };
  const decisions = [];
  const body = {};
  const dependencies = {
    h, consentPrompt: prompt, resetKey: 1, visible: true, busy: false, annotOn: false, identity: { paused: false },
    reactDom: { createPortal: (node, target) => ({ node, target }) }, document: { body },
    navigateFromAddress: (...args) => decisions.push(args), setConsentPrompt: (value) => decisions.push(value),
  };
  const { node: tree, target } = load('webConsentPrompt', dependencies)();
  assert.equal(target, body);
  assert.equal(tree.type, 'dialog');
  assert.equal(tree.props.open, true);
  assert.equal(tree.props['aria-label'], '私网访问确认');
  assert.equal(nodes(tree, (node) => node.props.autoFocus || node.props.inert || node.props['aria-modal']).length, 0);
  assert.ok(!functionSource('webConsentPrompt').includes('showModal'));
  assert.match(source, /\.utb-consent \{[^}]*position: fixed;/u);
  assert.equal(by(tree, 'data-utb-consent-inherit')[0].props.defaultChecked, undefined);
  tree.children[0].props.onSubmit({ preventDefault() {}, currentTarget: { elements: { namedItem: () => ({ checked: true }) } } });
  assert.deepEqual(decisions[0], [new URL(prompt.url), prompt, true]);
  nodes(tree, (node) => node.type === 'button' && node.props.type === 'button')[0].props.onClick();
  assert.equal(decisions[1], null);
  assert.equal(load('webConsentPrompt', { ...dependencies, resetKey: 2 })(), null);
  assert.equal(load('webConsentPrompt', { ...dependencies, visible: false })(), null);
});

test('Agent 占用提示只在底部状态栏，帧率和运行状态可回读', () => {
  const renderStatus = (activeBusy, pending = false) => load('shellStatusBar', {
    h, env: 'web', envHasFeature: (_env, name) => name === 'noticeBar',
    activeBusy, activeUrl: 'about:blank', shot: 'frame', mode: 'idle', pending, activity: '正在加载目标页面',
    remote: { mode: 'idle', activity: '浏览器就绪' }, blenderView: false, blenderStatus: {}, blenderSizeError: '',
    transportKind: 'ws', fps: 12, frameMs: 40, annotSelectionCount: () => 0,
    annotSyncState: '', annotSyncRevision: 0, annotSyncTitle: '', annotSyncText: '',
    MODE_LABEL: { idle: '空闲', agent: 'Agent 操作中' },
  })();
  const idle = renderStatus(false);
  const busy = renderStatus(true);
  assert.equal(idle.props.className, busy.props.className);
  assert.deepEqual(by(idle, 'data-mode')[0].children.slice(1), ['空闲']);
  assert.deepEqual(by(busy, 'data-mode')[0].children.slice(1), ['Agent 操作中']);
  assert.deepEqual(by(busy, 'data-utb-agent-busy')[0].children, ['预览继续，输入暂不可用']);
  assert.deepEqual(busy.children[2].children, idle.children[2].children);
  assert.ok(!functionSource('webViewBody').includes('data-utb-agent-busy'));
  assert.deepEqual(by(renderStatus(false, true), 'data-utb-agent-busy')[0].children, ['正在加载目标页面']);
});

function webProvider(dependencies = {}) {
  const views = [
    { id: 'primary', kind: 'primary', title: 'Home\u0000', runtimeId: 'runtime-main', locked: true },
    { id: 'child', kind: 'popup', title: '', hostLabel: 'example.test', runtimeId: 'runtime-child' },
  ];
  return load('webTabsProvider', {
    stableViews: { views }, readyViewList: views, activeView: views[1], tabOpening: false,
    switchView() {}, closeView() {}, newTab() {}, toggleTabLock() {}, ...dependencies,
  });
}

test('Web provider 拥有标题清洗、主子标签关闭语义和新建中状态', () => {
  assert.equal(webProvider({ stableViews: null })(), null);
  const provider = webProvider({ tabOpening: true });
  const state = provider();
  assert.equal(state.label, '浏览器标签页');
  assert.equal(state.activeId, 'child');
  assert.equal(state.creating, true);
  assert.deepEqual(state.items.map((item) => item.label), ['Home', 'example.test']);
  assert.deepEqual(state.items.map((item) => item.closeKind), ['primary', 'popup']);
  assert.equal(state.items[0].closeLabel, '重置标签 Home');
  assert.equal(state.items[0].closeTitle, '关闭标签（回到空态）');
  // 保活锁：状态来自 Host 行，回调挂在每一行上（不是 model 上）。
  assert.equal(state.items[0].locked, true);
  assert.equal(state.items[1].locked, false);
  assert.equal(typeof state.items[0].onLock, 'function');
  assert.equal(typeof state.items[0].lockLabel, 'string');
  assert.equal(typeof state.onLock, 'undefined');
  assert.equal(state.items[1].closeLabel, '关闭标签 example.test');
  assert.equal(state.createTitle, '新建空白标签页');
  assert.ok(!JSON.stringify(state.items).includes('runtime-'), 'renderer model must not expose Web binding');
  assert.equal(webProvider({ readyViewList: [{ id: 'long', title: 'a'.repeat(100) }], activeView: null })().items[0].label.length, 80);
});

test('无 provider 的环境不继承 Web 缓存，公共标签开关禁用且无处理器', () => {
  // The table is declared once, early (next to ENV_VIEWS, so the shell can answer "does this
  // environment have tabs?" before rendering); the resolution stays with the Web adapter.
  const table = /const ENV_TABS = \{([^}]*)\};/u.exec(source);
  assert.ok(table, 'missing ENV_TABS table');
  const resolution = /const tabsProvider = ENV_TABS\[env\];[\s\S]*?const showTabs = tabsSupported && tabsVisible;/u.exec(source);
  assert.ok(resolution, 'missing tabs resolution block');
  const resolve = new Function('env', 'tabsVisible', 'webTabsProvider',
    'const ENV_TABS = {' + table[1] + '};\n' + resolution[0] + '\nreturn {envTabs, tabsSupported, showTabs};');
  // Every announced environment except web, plus an id no Host has registered.
  for (const env of [...Object.values(ENVIRONMENTS).filter((id) => id !== 'web'), 'not-an-environment']) {
    const state = resolve(env, true, () => { throw new Error('non-Web must not invoke Web provider'); });
    assert.deepEqual(state, { envTabs: null, tabsSupported: false, showTabs: false });
    const toolbar = load('shellBarPublic', {
      h, button: (label, children, onClick, disabled, extra) => h('button', { 'aria-label': label, onClick, disabled, ...extra }, children),
      tabsSupported: state.tabsSupported, tabsVisible: true, setTabsVisible() { throw new Error('unsupported toggle'); },
      IconAnnot: 'annot', IconSize: 'size', IconMore: 'more', toggleAnnotMode() {}, annotReady: true, sizing: false, pickOn: false,
      annotOn: false, annotPanelId: 'annot', annotButtonRef: {}, toggleSizing() {},
      blenderView: env === 'three-d', blenderShadingButton: () => h('button', { 'data-utb-blender-shading': 'SOLID' }),
      menu: false, setMenu() {},
    })();
    const toggle = by(toolbar, 'data-utb-tabs-toggle')[0];
    if (env === 'three-d') {
      assert.equal(toggle, undefined);
      assert.equal(by(toolbar, 'data-utb-blender-shading').length, 1);
    } else {
      assert.equal(toggle.props.disabled, true);
      assert.equal(toggle.props.onClick, undefined);
      assert.equal(toggle.props['aria-pressed'], false);
      assert.equal(toggle.props['data-utb-tabs-toggle'], 'unsupported');
    }
    assert.equal(render(state.envTabs, true), null);
  }
});

test('切离 Web 后，旧标签行所有回调在任何 Web 状态读取或请求之前退出', () => {
  const tabsEnvRef = { current: 'web' };
  // Other dependencies intentionally absent: touching Web state after the switch fails this test.
  const envHasTabs = (id) => id === 'web';
  const callbacks = {
    switchView: load('switchView', { tabsEnvRef, envHasTabs }), newTab: load('newTab', { tabsEnvRef, envHasTabs }),
    closeView: load('closeView', { tabsEnvRef, envHasTabs }),
  };
  const state = webProvider(callbacks)();
  const staleTree = render(state, true);
  tabsEnvRef.current = 'android';
  assert.doesNotThrow(() => by(staleTree, 'data-utb-tab')[0].props.onClick());
  assert.doesNotThrow(() => by(staleTree, 'data-utb-tab-close')[0].props.onClick({ stopPropagation() {} }));
  assert.doesNotThrow(() => by(staleTree, 'data-utb-tab-new')[0].props.onClick());
});

test('Web GUI 切页保持本地活动页与 runtime 绑定，GUI 操作不改 Agent selection', () => {
  const switcher = functionSource('switchView');
  assert.ok(switcher.includes('setActiveViewId(viewId)'));
  assert.ok(!switcher.includes('callHost('), 'GUI switch must not dispatch Agent tab selection');
  assert.ok(source.includes("const childBinding = activeView && activeView.kind === 'popup' ? String(activeView.runtimeId || '') : '';"));
  assert.ok(source.includes("const activeBinding = childBinding || binding;"));
  assert.ok(source.includes("view.createdBy === 'gui' && !seenViewIdsRef.current.has(view.id)"));
  assert.ok(functionSource('newTab').includes("callHost('tabs', { action: 'open' }, { scope: scopeRef.current })"));
  assert.ok(functionSource('closeView').includes("scopeSnapshot('recent', '', view.runtimeId, false)"));
  assert.ok(source.includes("'data-utb-active-view': envTabs ? envTabs.activeId : '',"));
  assert.ok(source.includes("'data-utb-ready-views': envTabs ? String(envTabs.items.length) : '0',"));
});

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const source = readFileSync(new URL('../../client/web/chat-links.js', import.meta.url), 'utf8');
const settle = () => new Promise((resolve) => setImmediate(resolve));

function fixture(t) {
  const events = new Map();
  const opened = [];
  let mounted = 'session-a';
  let environment = 'web';
  let resolveConfig;
  let switchSession;
  let poll;
  let cleanup;
  const hostConfigBus = { listeners: new Set() };
  const sidebar = {
    mounted: { getSnapshot: () => mounted, subscribe: (listener) => {
      switchSession = listener;
      return () => { switchSession = null; };
    } },
    openResource: (address, options) => opened.push({ address, kind: options.kind, ...options.params }),
  };
  const { registerChatWebLinks, useChatWebNavigation } = runInNewContext(source + '\n({ registerChatWebLinks, useChatWebNavigation })', {
    URL, AbortController, KIND: 'debug-view', hostConfigBus,
    React: { useRef: (current) => ({ current }), useEffect: (fn) => fn() },
    window: {
      location: { origin: 'http://localhost:47344' },
      setInterval: (fn) => { poll = fn; return 1; },
      clearInterval: () => { poll = null; },
    },
    document: {
      visibilityState: 'visible',
      addEventListener: (name, listener) => events.set(name, listener),
      removeEventListener: (name) => events.delete(name),
    },
    scopeSnapshot: (kind, id) => ({ kind, id }),
    getHostConfig: ({ id }) => resolveConfig?.(id) ?? Promise.resolve({ resolved: { environment, source: { sessionId: id } } }),
  });
  registerChatWebLinks({ inject: (_services, cb) => cb({ sidebarRight: sidebar, effect: (fn) => { cleanup = fn(); } }) });
  t.after(() => cleanup?.());
  return {
    opened, useChatWebNavigation, events,
    setEnvironment: (value) => { environment = value; for (const fn of hostConfigBus.listeners) fn(); },
    setSession: (id) => { mounted = id; switchSession(); },
    deferConfig: (fn) => { resolveConfig = fn; },
    poll: () => poll(),
    dispose: () => { cleanup(); cleanup = null; },
    click: (href, { inChat = true, download = false, inSidebar = false, ...overrides } = {}) => {
      const anchor = {
        closest: (selector) => selector === '[data-chat-flow]' ? inChat : inSidebar,
        getAttribute: () => href,
        hasAttribute: () => download,
      };
      const event = {
        target: { closest: () => anchor }, isTrusted: true, button: 0, defaultPrevented: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { this.stopped = true; },
        ...overrides,
      };
      events.get('click')?.(event);
      assert.equal(Boolean(event.stopped), event.defaultPrevented);
      return event.defaultPrevented;
    },
  };
}

test('a plain HTTP(S) chat click uses the Web debug tab only when Web is selected', async (t) => {
  const f = fixture(t);
  await settle();
  assert.equal(f.click('https://example.com/page?q=a#fragment'), true);
  assert.deepEqual(f.opened, [{ address: 'dsh-resource://ui-testing/chat-link', kind: 'debug-view',
    url: 'https://example.com/page?q=a#fragment', sessionId: 'session-a' }]);
  for (const [url, options] of [
    ['output/图.png'], ['F:/workspace/output/file.json'], ['file:///F:/workspace/output/file.json'],
    ['http://localhost:47344/api/config'], ['https://name@example.com/'], ['https://['],
    ['https://example.com/', { ctrlKey: true }], ['https://example.com/', { button: 1 }],
    ['https://example.com/', { isTrusted: false }], ['https://example.com/', { download: true }],
    ['https://example.com/', { inChat: false }], ['https://example.com/', { inSidebar: true }],
  ]) assert.equal(f.click(url, options), false);
  f.setEnvironment('three-d');
  await settle();
  assert.equal(f.click('https://example.com'), false);
  f.dispose();
  assert.equal(f.events.size, 0);
});

test('a stale configuration response cannot route links for another Session', async (t) => {
  const f = fixture(t);
  await settle();
  let finishFirst;
  f.deferConfig((id) => id === 'session-a'
    ? new Promise((resolve) => { finishFirst = resolve; }) : undefined);
  f.poll();
  f.setEnvironment('default');
  f.setSession('session-b');
  finishFirst({ resolved: { environment: 'web', source: { sessionId: 'session-a' } } });
  await settle();
  assert.equal(f.click('https://example.com'), false);
  f.setEnvironment('web');
  await settle();
  assert.equal(f.click('https://example.com'), true);
  assert.equal(f.opened[0].sessionId, 'session-b');
});

test('a tab submits each navigation once, after its owning Web panel is ready', (t) => {
  const f = fixture(t);
  const loads = [];
  const navigate = (navigation, sessionId, ready) => f.useChatWebNavigation(navigation, sessionId, ready,
    (_event, url) => loads.push(url));
  const first = { address: 'dsh-resource://ui-testing/chat-link', revision: 1,
    params: { url: 'https://example.com/one', sessionId: 'session-a' } };
  navigate(first, 'session-b', true);
  navigate(first, 'session-a', false);
  navigate({ ...first, revision: 0 }, 'session-a', true);
  assert.deepEqual(loads, []);
  navigate(first, 'session-a', true);
  navigate(first, 'session-a', true);
  const second = { ...first, revision: 2, params: { ...first.params, url: 'https://example.com/two' } };
  navigate(second, 'session-a', true);
  assert.deepEqual(loads, ['https://example.com/one', 'https://example.com/two']);
});

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (file) => readFileSync(new URL(`../../${file}`, import.meta.url), 'utf8');
const bundle = read('dist/client.js');

test('scrcpy 5.2 joins fragmented codec data and keyframes and rejects changed dimensions', async () => {
  const packets = Buffer.from('68323634 8000000000000500000002d0 400000000000000000000008 000000016742c029 200000000000012300000005 0000000165 80000000000002d000000500'.replaceAll(' ', ''), 'hex');
  let codec, packet, closed;
  class Decoder {
    configure(options) { codec = options.codec; }
    decode(chunk) { packet = chunk; }
    close() { closed = true; }
  }
  const play = new Function('VideoDecoder', 'EncodedVideoChunk', read('client/android/video.js') + '\nreturn ANDROID_playVideo')(Decoder, class { constructor(data) { Object.assign(this, data); } });
  const backend = { video: async () => new Response(new ReadableStream({ start(controller) {
    for (const byte of packets) controller.enqueue(Uint8Array.of(byte));
    controller.close();
  } })) };
  await assert.rejects(play(backend, {}, { width: 1280, height: 720 }, new AbortController().signal), /geometry changed/);
  assert.equal(codec, 'avc1.42c029');
  assert.equal(packet.timestamp, 291);
  assert.equal(packet.type, 'key');
  assert.equal(Buffer.from(packet.data).toString('hex'), '000000016742c0290000000165');
  assert.ok(closed);
});

test('Android pointer gestures map the scaled frame to tap, hold, swipe and drag', () => {
  const code = bundle.slice(bundle.indexOf('      function point(event, clamp = false)', bundle.indexOf('function ANDROID_Phone(')), bundle.indexOf('      function sendText(element)'));
  const inputs = [];
  const handlers = new Function('onInput', `const gesture = {}, keyboard = {}, width=1280, height=720,
    frame={geometryVersion:3}, picking=false, inputReady=true, pointerEnabled=true;
    ${code}\nreturn {pointerDown,pointerMove,pointerUp,clearGesture}`)(args => inputs.push(args));
  const currentTarget = { dataset: {}, getBoundingClientRect: () => ({ left:30, top:10, width:320, height:180 }) };
  const event = (timeStamp, clientX=190) => ({ timeStamp, clientX, clientY:100, pointerId:1, button:0, currentTarget, preventDefault() {} });
  handlers.pointerDown(event(0)); handlers.pointerUp(event(100));
  assert.deepEqual(inputs.pop(), { kind:'tap', x:640, y:360, frameWidth:1280, frameHeight:720, geometryVersion:3 });
  handlers.pointerDown(event(0)); handlers.pointerUp(event(650));
  assert.deepEqual(inputs.pop(), { kind:'swipe', x:640,y:360,x2:640,y2:360,durationMs:650,frameWidth:1280,frameHeight:720,geometryVersion:3 });
  for (const start of [60,600]) {
    handlers.pointerDown(event(0)); handlers.pointerMove(event(start,200)); handlers.pointerUp(event(900,400));
    const input = inputs.pop();
    assert.equal(input.x2, 1279);
    assert.equal(input.dragAndDrop, start === 600 ? true : undefined);
    assert.equal(input.durationMs, start === 600 ? 300 : 900);
  }
  handlers.pointerDown(event(0)); handlers.clearGesture(event(10)); handlers.pointerUp(event(20));
  assert.equal(inputs.length,0);
  assert.match(bundle, /pointerEnabled: !annotationTool.on && secure !== true/u);
});

test('Android fits the real frame and bezel across phone, tablet and watch in both orientations', () => {
  const helpers = ['ANDROID_factor', 'ANDROID_fitFrame'].map(name =>
    new RegExp(`^    function ${name}\\([\\s\\S]*?^    }`, 'm').exec(bundle)[0]);
  const [factor, layout] = new Function(`${helpers.join('\n')}\nreturn [ANDROID_factor, ANDROID_fitFrame]`)();
  for (const [id,w,h,width,height] of [['phone',393,852,1080,2400], ['phone',393,852,2400,1080],
    ['tablet',768,1024,1536,2048], ['tablet',768,1024,2048,1536], ['tablet',768,1024,768,1024],
    ['watch',450,450,450,450]]) {
    assert.equal(factor(width,height), id);
    for (const area of [{width:380,height:720},{width:920,height:420}]) {
      const {shell,frameSize,ratio} = layout(width,height,area,{w,h,id},true,1);
      assert.ok(shell.width <= area.width + .01 && shell.height <= area.height + .01);
      assert.ok(Math.abs(frameSize.width / frameSize.height - width / height) < .0001);
      assert.equal(frameSize.width, width * ratio);
      assert.equal(shell.width > shell.height, width > height);
      assert.ok(shell.width >= area.width - .01 || shell.height >= area.height - (id === 'watch' ? 64.01 : .01));
    }
  }
});

function panelFunction(name) {
  const fn = new RegExp(`^ {6}function ${name}\\([^\\n]*\\) \\{[\\s\\S]*?^ {6}\\}`, 'mu').exec(bundle)?.[0];
  assert.ok(fn, `missing panel function ${name}`);
  return fn;
}

test('Android dispatches its own rows with Web execution and Blender controls disabled', () => {
  const registryFactory = /^ {4}function createViewRegistry\(views\) \{[\s\S]*?^ {4}\}/mu.exec(bundle)?.[0];
  const environment = /^ {6}const ENV_VIEWS = \{[^\n]+\};\n(?: {6}const [^\n]+;\n){3}/mu.exec(bundle)?.[0];
  const capabilities = /^ {6}const viewRegistry = createViewRegistry\(ENV_VIEWS\);[\s\S]*?const envHasView = hasExecutionView\(env\);/mu.exec(bundle)?.[0];
  assert.ok(registryFactory && environment && capabilities, 'missing view registry and execution decisions');
  const inspectView = new Function('env', 'webViewBody', 'blenderViewBody', 'androidViewBody', `
    ${registryFactory}
    ${environment}
    ${capabilities}
    const rows = viewRegistry.renderOr(env, () => ['blank']);
    return { rows, envHasView, blenderView, androidView };
  `);
  const bodies = ['web', 'blender', 'android'].map((id) => () => [id]);
  assert.deepEqual(inspectView('android', ...bodies), {
    rows: ['android'], envHasView: false, blenderView: false, androidView: true,
  });
  assert.deepEqual(inspectView('three-d', ...bodies), {
    rows: ['blender'], envHasView: false, blenderView: true, androidView: false,
  });
  assert.deepEqual(inspectView('web', ...bodies), {
    rows: ['web'], envHasView: true, blenderView: false, androidView: false,
  });
  assert.deepEqual(inspectView('default', ...bodies), {
    rows: ['blank'], envHasView: false, blenderView: false, androidView: false,
  });
});

test('switching to Android retires the outgoing Web state through the pure-view branch', () => {
  const transition = /const priorEnv = React\.useRef\(env\);\n[\s\S]*?^ {6}\}, \[env\]\);/mu.exec(bundle)?.[0];
  assert.ok(transition, 'missing environment transition');
  const pureViews = /^ {6}const VIEW_ONLY = [^\n]+;/mu.exec(bundle)?.[0];
  assert.ok(pureViews, 'missing pure-view decision');
  const switchTo = new Function('env', `
    const events = [];
    const React = {
      useRef: () => ({ current: 'web' }),
      useLayoutEffect: (setup) => setup(),
    };
    ${pureViews}
    const blenderView = env === 'three-d';
    const androidView = env === 'android';
    const bumpPanelGeneration = () => events.push('invalidate');
    const setMenu = () => {};
    const setAnnotShotNotice = () => {};
    const setEnvNotice = () => {};
    const setActiveViewId = () => {};
    const annotCandidateRef = { current: {} };
    const annotRetainDirty = (flush) => events.push(flush ? 'flush' : 'remember');
    const annotUnsubscribePublisher = () => events.push('detach');
    const setBlenderStatus = () => events.push('blender');
    const setSizing = () => {};
    const exitPickMode = () => events.push('close-picker');
    const resetWebRuntime = () => events.push('reset-web');
    ${transition}
    return { events, candidate: annotCandidateRef.current };
  `);
  assert.deepEqual(switchTo('android'), {
    events: ['invalidate', 'remember', 'detach', 'close-picker', 'reset-web'], candidate: null,
  });
  assert.deepEqual(switchTo('three-d'), {
    events: ['invalidate', 'flush', 'detach', 'blender'], candidate: null,
  });
});

test('Android suppresses Web shell status and syncs its device-space annotations', () => {
  const featureDecisions = /^ {6}const ENV_FEATURES = [\s\S]*?^ {6}const envHasFeature = [^\n]+;/mu.exec(bundle)?.[0];
  assert.ok(featureDecisions, 'missing shell feature decisions');
  const androidShell = new Function('env', 'androidView', 'blenderView', `
    ${featureDecisions}
    ${panelFunction('shellStatusBar')}
    ${panelFunction('annotContextNow')}
    ${panelFunction('annotIdentityNow')}
    return [shellStatusBar(), annotContextNow(), annotIdentityNow()];
  `);
  assert.deepEqual(androidShell('android', true, false), [null, null, null]);
  const annotations = read('client/annotations/workspace.js');
  const annotationView = read('client/panel/annotation-view.js');
  const effects = read('client/panel/effects.js');
  assert.match(annotations, /android: annotAndroidMap/u);
  assert.doesNotMatch(annotations, /if \(androidView\) return null;/u);
  assert.match(annotationView, /function annotAndroidMap\(\)/u);
  assert.match(effects, /androidView \? Boolean\(annotMapNow\)/u);
  assert.match(effects, /if \(!annotOn \|\| blenderView \|\| androidView\) return;/u);
  const actions = read('client/panel/actions.js');
  assert.match(actions, /androidBackend\.request\('annotation\.read'/u);
  assert.match(actions, /androidBackend\.request\('annotation\.write'/u);
});

test('Android Workbench receives an injected backend and shared controls', () => {
  const android = read('client/android/view.js');
  const build = read('scripts/build-client.mjs');
  const actions = read('client/panel/actions.js');
  assert.match(build, /'android\/view\.js',\s*'panel\/state\.jsfrag',/u);
  assert.match(actions, /function androidViewBody\(\)/u);
  assert.doesNotMatch(android, /function androidViewBody\(\)/u);
  assert.match(android, /function ANDROID_Workspace\(\{[^}]*\bbackend\b/u);
  assert.match(actions, /h\(ANDROID_Workspace, \{[^}]*backend: androidBackend,[^}]*onTarget: onAndroidTarget/u);
  assert.match(actions, /annotation: \{[\s\S]*?bar: \(\) => shellAnnotBar\(\{ colorFormat: false \}\), layer: shellAnnotLayer[\s\S]*?\}/u);
  assert.match(actions, /sizing: \{[\s\S]*?bar: shellSizeBar[\s\S]*?\}/u);
  assert.match(read('client/panel/annotation-view.js'), /'data-utb-annot-action': 'capture',[\s\S]*?onClick: captureAnnotationShot/u);
  const moduleStart = bundle.indexOf('function ANDROID_Workspace(');
  assert.ok(moduleStart >= 0 && moduleStart < bundle.indexOf('function DebugViewBody('));
  assert.doesNotMatch(android, /\b(?:fetch|callHost|getHost|WebSocket|EventSource|XMLHttpRequest|sendBeacon)\s*\(/u);
  assert.doesNotMatch(android, /\b(?:shellBarPublic|shellSizeBar|shellAnnotBar|shellAnnotLayer|toggleAnnotMode)\s*\(/u);
  for (const route of ['android/command', '/android/frame', '/android/upload']) {
    assert.ok(bundle.includes(route), `missing Android Host route ${route}`);
    assert.equal(android.includes(route), false, `Workbench must use the injected backend for ${route}`);
  }
  for (const method of ['request', 'frame', 'upload']) {
    assert.match(android, new RegExp(`\\bbackend\\.${method}\\(`, 'u'));
  }
});

test('Android annotation capture uses the displayed PNG and video without a Web adapter and drops stale drafts', async () => {
  const source = bundle.match(/^      async function capturePanelAnnotationShot\([\s\S]*?^      async function captureAnnotationShot\([\s\S]*?^      }/m)[0];
  const identity = { tabId: 'device-a', generation: 2, geometryVersion: 7 };
  const device = { ...identity, width: 1280, height: 720 };
  const image = { complete: true, naturalWidth: 1280, naturalHeight: 720 };
  const draws = [], attachments = [], notices = [];
  let video, requests = 0;
  const canvas = {
    getContext: () => ({ drawImage: node => draws.push(node) }),
    toBlob: (done, type) => done(new Blob(['frame'], { type })),
  };
  const deps = {
    androidView: true, blenderView: false, annotShotBusy: false, captureGenerationRef: { current: 0 },
    androidTargetRef: { current: device }, androidAnnotationRef: { current: { identity, loaded: true, signal: {} } },
    androidAnnotScreenRef: { current: { querySelector: name => name === 'img' ? image : video } },
    annotSvgRef: { current: { getAttribute: () => '0 0 1280 720', querySelectorAll(selector) {
      assert.equal(selector, '[data-utb-annot-state="committed"]'); return [{ cloneNode: () => 'shape' }];
    } } },
    document: { createElement: () => canvas, createElementNS: () => ({ setAttribute() {}, appendChild(shape) { assert.equal(shape, 'shape'); } }) },
    XMLSerializer: class { serializeToString() { return '<svg/>'; } }, Image: class { async decode() {} }, SVG_NS: 'svg',
    annotShotTarget: () => ({ ok: true, sid: 'session', conversation: { createDrafts: (_, [file]) => [{ id: file.type }] },
      face: { addAttachments: ids => attachments.push(...ids) } }),
    setAnnotShotNotice: text => notices.push(text), setAnnotShotBusy() {},
    fetch() { requests++; throw Error('ADAPTER_DISABLED'); },
  };
  const capture = new Function(...Object.keys(deps), `${source}\nreturn captureAnnotationShot`)(...Object.values(deps));
  await capture();
  assert.deepEqual([canvas.width, canvas.height], [1280, 720]);
  assert.equal(draws[0], image);
  assert.ok(draws[1] instanceof deps.Image);
  video = {};
  await capture();
  assert.equal(draws[3], video);
  assert.ok(draws[4] instanceof deps.Image);
  image.complete = false;
  await capture();
  assert.match(notices.at(-1), /Android 设备画面还未就绪/u);
  image.complete = true;
  deps.androidTargetRef.current = { ...device, geometryVersion: 8 };
  await capture();
  assert.match(notices.at(-1), /尚未对齐/u);
  deps.androidTargetRef.current = device;
  const pending = capture();
  deps.androidTargetRef.current = { ...device, generation: 3 };
  await pending;
  assert.deepEqual(attachments, ['image/png', 'image/png']);
  assert.equal(requests, 0);
});

test('the injected Android backend sends scoped command, binary frame and raw upload requests', async () => {
  const actions = read('client/panel/actions.js');
  const factory = /^ {6}const androidBackend = React\.useMemo\([\s\S]*?^ {6}\}, \[sessionScope\]\);/mu.exec(actions)?.[0];
  assert.ok(factory, 'missing Android backend factory');
  const createBackend = new Function('sessionScope', 'callHost', 'fetch', 'URL', `
    const React = { useMemo: (build) => build() };
    const HOST_BASE = '/plugins/ui-testing';
    const scopeHeaders = (scope) => ({ 'x-ui-testing-session-id': scope.sessionId });
    ${factory}
    return androidBackend;
  `);
  const scope = { sessionId: 'android-panel' };
  const signal = new AbortController().signal;
  const target = { tabId: 'test-tab', generation: 2 };
  const file = new File([Uint8Array.of(0, 255)], '原始证据.bin');
  const frameData = new Blob([Uint8Array.of(137, 80, 78, 71)], { type: 'image/png' });
  const commands = [];
  const requests = [];
  let rotation;
  const backend = createBackend(scope,
    async (...args) => { commands.push(args); return { tabs: [] }; },
    async (url, options) => {
      requests.push({ url, options });
      if (url.endsWith('/frame')) return new Response(frameData, { headers: {
        'x-android-width': '320', 'x-android-height': '720', 'x-android-latency-ms': '14',
        'x-android-geometry-version': '3', 'x-android-captured-at': '1700000000000',
        ...(rotation === undefined ? {} : { 'x-android-rotation': String(rotation) }),
      } });
      return Response.json({ ok: true, kind: 'push' });
    }, { createObjectURL: (blob) => {
      assert.equal(blob.size, frameData.size);
      assert.equal(blob.type, 'image/png');
      return 'blob:android-frame';
    } });

  assert.equal(backend.available, true);
  assert.deepEqual(await backend.request('tab.select', target, signal), { tabs: [] });
  assert.deepEqual(commands, [['android/command', { action: 'tab.select', args: target }, { scope, signal }]]);
  assert.deepEqual(await backend.frame(target, signal), {
    url: 'blob:android-frame', width: 320, height: 720, latencyMs: 14, geometryVersion: 3,
    rotation: null, capturedAt: '1700000000000',
  });
  rotation = 0;
  assert.equal((await backend.frame(target, signal)).rotation, 0);
  assert.deepEqual(await backend.upload({ ...target, file }, signal), { ok: true, kind: 'push' });
  const [frame, , upload] = requests;
  assert.equal(frame.url, '/plugins/ui-testing/android/frame');
  assert.deepEqual(JSON.parse(frame.options.body), target);
  const uploadUrl = new URL(upload.url, 'http://localhost');
  assert.equal(uploadUrl.pathname, '/plugins/ui-testing/android/upload');
  assert.deepEqual(Object.fromEntries(uploadUrl.searchParams), { ...target, generation: '2', name: file.name });
  assert.equal(upload.options.body, file);
  for (const { options } of requests) {
    assert.equal(options.headers['x-ui-testing-session-id'], scope.sessionId);
    assert.equal(options.method, 'POST');
    assert.equal(options.credentials, 'same-origin');
    assert.equal(options.signal, signal);
  }
});

test('Web binding discovery cleans up a pending state lookup when Android is selected', async () => {
  const effect = /^ {6}React\.useEffect\(\(\) => \{\n[^\n]*\n\s*if \(!visible \|\| !envHasView \|\| identity\.kind !== 'recent'[^\n]+\n[\s\S]*?^ {6}\}, \[[^\n]+/mu
    .exec(bundle)?.[0];
  assert.ok(effect, 'missing Web binding discovery effect');
  const captureEffect = new Function('envHasView', 'getHost', 'callHost', 'window', `
    let captured;
    const React = { useEffect: (setup, dependencies) => { captured = { setup, dependencies }; } };
    const visible = true;
    const identity = { kind: 'recent', paused: false };
    const identityKey = 'recent';
    const binding = '';
    const legacyHost = false;
    const scopeRef = { current: { kind: 'recent' } };
    const requestGenerationRef = { current: 1 };
    const bindingAttemptsRef = { current: { count: 0 } };
    const hasScopeEvidence = () => true;
    const runtimeIdOf = () => '';
    ${effect}
    return captured;
  `);
  const requested = [];
  const state = Promise.withResolvers();
  const getHost = (path, _scope, signal) => {
    requested.push({ path, signal });
    return state.promise;
  };
  const operations = [];
  const callHost = (op) => {
    operations.push(op);
    return new Promise(() => {});
  };
  const window = { setTimeout, clearTimeout };
  const web = captureEffect(true, getHost, callHost, window);
  const android = captureEffect(false, getHost, callHost, window);

  const cleanup = web.setup();
  assert.deepEqual(requested.map(({ path }) => path), ['/state']);
  assert.equal(requested[0].signal.aborted, false);
  assert.notDeepEqual(web.dependencies, android.dependencies);
  cleanup();
  assert.equal(requested[0].signal.aborted, true);
  assert.equal(android.setup(), undefined);
  state.resolve({ ui: {} });
  await state.promise;
  assert.equal(requested.length, 1);
  assert.deepEqual(operations, []);
});

test('Android view preserves device tab controls and renders live frames', () => {
  const android = read('client/android/view.js');
  for (const marker of [
    'function ANDROID_TabBar(',
    "'data-utb-android-tabs': 'true'",
    "'data-utb-android-tab': tab.id",
    "'data-utb-android-tab-close': tab.id",
    "'data-utb-android-tab-add': 'true'",
    "className: 'utb-tab-lock'",
    "'data-utb-tab-lock': tab.id",
    "'data-utb-tab-locked': tab.locked === true ? 'true' : 'false'",
    'h(IconTabLock, { locked: tab.locked === true })',
  ]) {
    assert.ok(android.includes(marker), 'missing Android tab marker: ' + marker);
  }
  for (const label of ['人类持有', 'Agent 独占', '观察只读']) {
    assert.ok(android.includes(label), 'missing lease label: ' + label);
  }
  assert.doesNotMatch(android, /ANDROID_LeaseIcon|cycleLease|onLease|\.utb-android-lease \{/u);
  assert.doesNotMatch(android, /ANDROID_DEVICES|ANDROID_NewTab|com\.dsh\.mall|Pixel 8|本地演示|后端未接入/u);
  assert.match(android, /'data-utb-android-demo': 'false'/u);
  assert.match(android, /'data-utb-android-connected': String\(online\)/u);
  assert.match(android, /className: 'utb-android-frame'[\s\S]*?h\('img', \{ src: frame\.url/u);
});

test('Android view retains device management, standard toolbar controls and the more menu', () => {
  const android = read('client/android/view.js');
  for (const marker of [
    "function ANDROID_DeviceManager(",
    "function ANDROID_QuickConnect(",
    "'data-utb-android-quick-add': 'true'",
    "'data-utb-android-quick-manage': 'true'",
    "'data-utb-android-mgr-tab': 'list'",
    "'data-utb-android-mgr-tab': 'add'",
    "'data-utb-android-add-device': 'true'",
    "'data-utb-android-add-mode': def.id",
    "'data-utb-android-add-channel':",
    "'data-utb-android-add-scan': 'true'",
    "'data-utb-android-add-port': 'true'",
    "'data-utb-android-add-wifi-pair': 'true'",
    "'data-utb-android-add-pair-port': 'true'",
    "'data-utb-android-add-emulator-scan': 'true'",
    "'data-utb-android-emulator-presets': 'true'",
    "'data-utb-android-add-save': 'true'",
    "'data-utb-android-add-save-connect': 'true'",
    "'data-utb-android-add-cancel-edit': 'true'",
    "'data-utb-android-add-footer': 'true'",
    "'data-utb-android-mgr-channel': entry.id",
    "'data-utb-android-mgr-channel-static': entry.id",
    "'data-utb-android-mgr-connect': entry.id",
    "'data-utb-android-mgr-disconnect': entry.id",
    "'data-utb-android-mgr-save': entry.id",
    "'data-utb-android-mgr-edit': entry.id",
    "'data-utb-android-mgr-delete': entry.id",
    "'data-utb-android-device-save': entry.id",
    "'data-utb-android-device-edit': entry.id",
    "'data-utb-android-device-delete': entry.id",
    "'data-utb-android-device-disconnect': entry.id",
    "'data-utb-android-device-persist': entry.saved ? 'saved' : 'detected'",
    'function saveDevice(id)',
    'function disconnectDevice(entry)',
    "name: 'annotate'",
    "'data-utb-android-annot-entry': 'true'",
    'annotationTool.bar()',
    'annotationTool.layer()',
    "name: 'size'",
    "'data-utb-android-size-entry': 'true'",
    'sizingTool.bar()',
    "name: 'more'",
    "'data-utb-android-more-menu': 'true'",
    "'data-utb-android-proxy-toggle': 'true'",
    "'data-utb-android-drop-open': 'true'",
    "'data-utb-android-dropzone': 'true'",
    "'data-utb-android-drop-input': 'true'",
    "'data-utb-android-dark-toggle': 'true'",
    "'data-utb-android-permission-toggle': 'true'",
    "'data-utb-android-secure-toggle': 'true'",
    "'data-utb-android-selfdrawn-toggle': 'true'",
    "'data-utb-android-spec-open': 'true'",
    "'data-utb-android-app-ops': 'true'",
    "'data-utb-android-tree-refresh': 'true'",
    "'data-utb-android-copy-locator': 'true'",
    "'data-utb-android-reference-node': 'true'",
    "'data-utb-android-lease-readonly': 'true'",
  ]) {
    assert.ok(android.includes(marker), 'missing Android control: ' + marker);
  }
  for (const label of [
    '选择 Android 设备', '添加设备', '管理设备', '待手机授权', 'MIUI 点击受限', '授权并连接',
    '+ 添加新设备', '暂无已保存的设备', 'ADB 原生',
    '连接方式', '控制通道', 'USB 有线', '无线 Wi-Fi', '模拟器',
    '设备名称', 'USB 序列号', 'IP 与端口', '首次连接需要配对码 (Android 11+)', '配对端口', '6 位配对码',
    'IP 地址', 'ADB 端口', '常用端口:', 'MuMu (16384)', '雷电 (5555)', '夜神 (62001)', '蓝叠 (5555)',
    '例如 Vivo X200 Pro', '例如 Xiaomi 14', '例如 MuMu 模拟器',
    '测试连接', '仅保存', '保存并连接', '保存为持久设备档案', '探测设备', '已保存设备', '断开连接', '编辑设备', '删除设备档案',
    '保存修改', '取消编辑', '无障碍助手', '免装包、低延迟',
    '拖入 APK / 文件到手机...', '把 APK 或文件拖到这里', '/sdcard/Download', '也可以点击选择文件',
    '拖入 APK 或文件到手机',
  ]) {
    assert.ok(android.includes(label), 'missing Android control label: ' + label);
  }
  assert.match(android, /\[entry\.transport, entry\.version && `Android \$\{entry\.version\}`\]/u,
    'quick device meta must format the version reported by the device');
  assert.match(android, /\[entry\.transport, entry\.version && `Android \$\{entry\.version\}`, entry\.endpoint\]/u,
    'manager device meta must format the version reported by the device');
  assert.doesNotMatch(android, /Android 12/u, 'device version must not be hard-coded');
});

test('Android 新设备连接、设备管理与添加设备页按原型布局和文案组织', () => {
  const android = read('client/android/view.js');
  const ordered = (source, needles) => {
    let last = -1;
    for (const needle of needles) {
      const index = source.indexOf(needle, last + 1);
      assert.ok(index >= 0, 'missing layout piece: ' + needle);
      last = index;
    }
  };
  const quick = android.slice(android.indexOf('function ANDROID_QuickConnect('), android.indexOf('function ANDROID_DeviceManager('));
  ordered(quick, [
    '选择 Android 设备', 'utb-android-quick-actions', "'添加设备'", "'管理设备'", 'utb-android-quick-list',
    'utb-android-device-top', 'utb-android-status-dot', 'utb-android-device-meta', 'utb-android-quick-ops',
    'data-utb-android-device-persist', 'utb-android-device-save', 'utb-android-device-edit',
    'utb-android-device-delete', 'utb-android-device-test',
    "'data-utb-android-device-disconnect': entry.id", "'授权并连接' : '连接'", 'data-utb-android-quick-empty',
  ]);

  const manager = android.slice(android.indexOf('function ANDROID_DeviceManager('), android.indexOf('function ANDROID_Spec('));
  const fieldSection = manager.slice(manager.indexOf('const field ='), manager.indexOf('const channelSection ='));
  ordered(fieldSection, [
    '设备名称', 'USB 序列号', 'IP 与端口', '首次连接需要配对码 (Android 11+)', '配对端口', '6 位配对码',
    'IP 地址', 'ADB 端口', '常用端口:', 'ANDROID_EMULATOR_PRESETS.map',
  ]);
  const channelSection = manager.slice(manager.indexOf('const channelSection ='), manager.indexOf('const addForm ='));
  ordered(channelSection, [
    '控制通道', "'ADB 原生'", '免装包、低延迟', "'无障碍助手'",
  ]);
  const addForm = manager.slice(manager.indexOf('const addForm ='), manager.indexOf('const list ='));
  ordered(addForm, ['连接方式', 'ANDROID_ADD_MODES.map', 'utb-android-mgr-form-grid', 'channelSection']);
  const list = manager.slice(manager.indexOf('const list ='), manager.indexOf('const addFooter ='));
  ordered(list, [
    'utb-android-mgr-list', "'data-utb-android-mgr-connect': entry.id", 'utb-android-device-meta', 'utb-android-device-ops', 'data-utb-android-device-persist',
    "entry.transport === '模拟器'", 'utb-android-static-channel', "'ADB 原生'", "h('select'", "'无障碍助手'",
    "'data-utb-android-mgr-disconnect': entry.id", "'data-utb-android-mgr-save': entry.id", "'保存'",
    'utb-android-row-icon', '编辑设备', "'data-utb-android-mgr-edit': entry.id", '删除设备', '暂无已保存的设备',
  ]);
  const addFooter = manager.slice(manager.indexOf('const addFooter ='));
  ordered(addFooter, ['utb-android-add-footer', "'测试连接'", "'仅保存'", "'保存并连接'"]);
  ordered(addFooter, ['utb-android-mgr-tabs', '已有设备 (${devices.length})', '+ 添加新设备', 'utb-android-mgr-body', 'addFooter']);
});

test('Android 工具栏只保留图标，控件树浮层与状态栏复用公共约定', () => {
  const android = read('client/android/view.js');
  assert.doesNotMatch(android, /utb-android-(?:device-label|labeled)/u);
  assert.doesNotMatch(android, /utb-android-badge|data-utb-android-device-count/u);
  assert.doesNotMatch(android, /\n\s*return h\('aside'/u);
  assert.match(android, /function ANDROID_Tree[\s\S]*?h\(FloatingWindow, \{[\s\S]*?className: 'utb-android-tree-window'/u);
  assert.match(android, /className: 'utb-status', 'data-utb-android-status': 'true'/u);
  assert.doesNotMatch(android, /utb-android-lease-pill/u);
  assert.doesNotMatch(android, /utb-stage-label|data-utb-stage-label/u);
  assert.match(android, /\.utb-android-dialog \{[^}]*background: var\(--dsw-alias-bg-base\)/u);
  assert.match(android, /className: 'utb-android-menu-wrap utb-android-addr-actions'/u);
  assert.match(android, /className: 'utb-addr-wrap utb-android-addr-wrap'/u);
  assert.match(android, /icon\('gear'\)/u);
  assert.match(android, /readOnly: true/u);
  assert.match(android, /data-utb-android-route-picker': 'true'/u);
  assert.match(android, /data-utb-android-route-menu': 'true'/u);
  assert.doesNotMatch(android, /activityDraft|submitActivity/u);
  assert.doesNotMatch(android, /name: '(?:screenshot|record|resolution)'/u);
  assert.doesNotMatch(android, /data-utb-android-(?:annot-layer|resolution-menu|resolution|recording|annot-mode|annot-color|annot-clear)/u);
  assert.doesNotMatch(android, /name: '(?:text-input|toggle-logcat)'|function ANDROID_Logcat|function ANDROID_TextForm|utb-android-log|data-utb-android-logcat/u);
  assert.doesNotMatch(android, /openDialog\(|submitText\(/u);
  assert.match(android, /data-utb-android-bounds-toggle': 'true'/u);
  assert.doesNotMatch(android, /deviceTool\('bounds'/u);
  assert.match(android, /画面显示[\s\S]*?叠加控件边界框[\s\S]*?data-utb-android-bounds-toggle/u);
  const moreButton = /name: 'more'[\s\S]*?\}, h\(IconMore, null\)\)/u.exec(android)?.[0];
  assert.ok(moreButton, 'More button should use the shared IconMore');
  assert.doesNotMatch(moreButton, /disabled/u);
  assert.match(android, /tree: 'M9 3h6v4H9zM12 7v3M5 10h14M7 10v4M17 10v4M4 14h6v5H4zM14 14h6v5h-6z'/u);
  assert.doesNotMatch(android, /tree: 'M5 4h14a2 2 0/u);
  assert.match(android, /\.utb-android-toast \{ position: fixed; z-index: 100; inset: auto;/u);
  assert.match(android, /root\.querySelector\('\.utb-android-dialog\[open\]'\)/u);
  assert.match(android, /popover: 'manual'[\s\S]*?'data-utb-android-toast': 'true'/u);
  assert.match(android, /if \(typeof toast\.showPopover === 'function'\)/u);
  assert.doesNotMatch(android, /className: notice \? 'utb-android-toast'/u);
  assert.match(android, /const stageClass = `utb-stage utb-android-stage\$\{connected \? '' : ' utb-android-stage-plain'\}`;/u);
  assert.match(android, /\.utb-android-stage\.utb-android-stage-plain \{[^}]*background-image: none;/u);
  assert.match(android, /\.utb-android-quick \{[^}]*width: 100%;/u);
  assert.doesNotMatch(android, /\.utb-android-quick \{[^}]*border: 1px solid/u);
  assert.doesNotMatch(android, /\.utb-android-quick \{[^}]*background: var\(--dsw-alias-bg-layer-1\)/u);
  assert.match(android, /onClick: \(event\) => \{\n\s*if \(event\.target === event\.currentTarget\) \{\n\s*event\.stopPropagation\(\);\n\s*onClose\(\);/u);
  assert.match(android, /function ANDROID_FileDrop\(/u);
  assert.doesNotMatch(android, /data-utb-android-(?:install-apk|push-file)/u);
  assert.match(android, /data-utb-android-drop-open': 'true'/u);
  assert.doesNotMatch(android, /utb-android-zoom|data-utb-android-scale/u);
  assert.match(android, /data-utb-android-lease-readonly': 'true'/u);
  assert.doesNotMatch(android, /data-utb-android-lease-toggle': 'true'/u);
  const sharedStyles = read('client/shared/panel-styles.js');
  assert.match(sharedStyles, /\.utb-tab-lock \{[^}]*color: var\(--dsw-alias-state-success-primary\)/u);
  assert.match(sharedStyles, /\.utb-tab-lock\[data-utb-tab-locked="true"\] \{ color: var\(--dsw-alias-state-warn-primary\)/u);
  assert.match(android, /\.utb-android-state-dot \{[^}]*background: var\(--dsw-alias-label-tertiary\)/u);
  assert.match(android, /\.utb-android-state-dot\[data-state="on"\] \{[^}]*background: var\(--dsw-alias-state-success-primary\)/u);
  assert.match(android, /\.utb-android-state-dot\[data-state="on"\] \{[^}]*animation: utb-pulse 1\.4s ease-in-out infinite/u);
  assert.match(android, /@media \(prefers-reduced-motion: reduce\) \{\n\s*\.utb-android-state-dot\[data-state="on"\] \{ animation: none; \}/u);
  assert.doesNotMatch(android, /\.utb-android-state-dot \{[^}]*animation:/u);
  assert.match(android, /stateDot\(showBounds, 'data-utb-android-bounds-state'\)/u);
  assert.match(android, /stateDot\(proxyOn, 'data-utb-android-proxy-state'\)/u);
  assert.doesNotMatch(android, /showBounds \? '开' : '关'|proxyOn \? '开' : '关'/u);
  assert.match(android, /\.utb-android-menu \{[^}]*background: var\(--dsw-alias-bg-base\)/u);
  assert.match(sharedStyles, /\.utb-pop \{[^}]*background: var\(--dsw-alias-bg-base\)/u);
  assert.match(android, /data-utb-android-form-factor': preset.id/u);
  assert.match(android, /sizingTool.selectDevicePreset\(ANDROID_factor\(frame.width, frame.height\)\)/u);
  assert.match(android, /observer.observe\(stage.current\)/u);
  assert.match(android, /\.utb-mode\.utb-android-lease-toggle \{ color: var\(--dsw-alias-label-secondary\); \}/u);
  assert.match(android, /租约：\$\{ANDROID_LEASE_LABELS\[lease\]/u);
  assert.match(android, /const \[dropResults, setDropResults\] = React\.useState\(\[\]\);/u);
  assert.match(android, /data-utb-android-drop-results': 'true'/u);
  assert.match(android, /data-utb-android-drop-result': result\.kind/u);
  assert.match(android, /\.utb-android-dropzone \{[^}]*gap: 9px;[^}]*padding: 24px 22px;/u);
  assert.match(android, /\.utb-android-dropzone > span:not\(\.utb-android-dropzone-icon\) \{[^}]*line-height: 1\.7;/u);
  assert.match(android, /\.utb-android-drop-dialog \{ display: grid; gap: 12px; \}/u);
  assert.match(android, /const channelSection = mode !== 'emulator' &&/u);
  assert.match(android, /channel: isEmulator \? 'adb' : channel/u);
  assert.match(android, /entry\.transport === '模拟器'/u);
  assert.doesNotMatch(android, /id: 'pair'|id: 'usb2wifi'|'无线直连'|USB 转无线|当前 USB 设备|无线端口|配对地址 \(IP:端口\)/u);
});

test('Android 使用手机 / 平板 / 手表三档预置，其他视图保留各自预设', () => {
  const defaults = read('client/shared/view-defaults.js');
  const presetsLiteral = /const PRESETS = (\[[\s\S]*?\n    \]);/u.exec(defaults)?.[1];
  const androidLiteral = /const ANDROID_PRESETS = (\[[\s\S]*?\n    \]);/u.exec(defaults)?.[1];
  assert.ok(presetsLiteral, 'missing shared PRESETS');
  assert.ok(androidLiteral, 'missing ANDROID_PRESETS');
  const presets = new Function(`return ${presetsLiteral};`)();
  const androidPresets = new Function(`return ${androidLiteral};`)();
  assert.deepEqual(presets.map((preset) => preset.id), ['wide', 'landscape', 'tablet', 'phone']);
  assert.deepEqual(androidPresets, [
    { id: 'phone', label: '手机', w: 393, h: 852 },
    { id: 'tablet', label: '平板', w: 768, h: 1024 },
    { id: 'watch', label: '手表', w: 450, h: 450 },
  ]);
  assert.match(defaults, /function envPresets\(id\) \{[\s\S]*?return id === 'android' \? ANDROID_PRESETS : PRESETS;[\s\S]*?\n    \}/u);
  assert.match(defaults, /function envDefaultSize\(id\) \{[\s\S]*?const list = envPresets\(id\);[\s\S]*?\n    \}/u);
  assert.match(read('client/panel/toolbar-and-status.js'), /\(blenderView \? BLENDER_PRESETS : envPresets\(env\)\)\.map\(/u);
});

test('Android 按 Web 顺序排列标注、尺寸调整与拾取元素', () => {
  const web = read('client/web/view.js');
  const android = read('client/android/view.js');
  const webPositions = ["button('标注'", "button('尺寸调整'", "button('选择元素发送到聊天框'"]
    .map((marker) => web.indexOf(marker));
  assert.ok(webPositions.every((index) => index >= 0), 'missing Web tool entries');
  assert.ok(webPositions[0] < webPositions[1] && webPositions[1] < webPositions[2]);
  const rightStart = android.indexOf("className: 'utb-android-tools utb-android-tools-right'");
  assert.ok(rightStart >= 0, 'missing Android right tool group');
  const rightGroup = android.slice(rightStart, android.indexOf('moreMenu', rightStart));
  assert.match(rightGroup, /name: 'annotate'[\s\S]*?name: 'size'[\s\S]*?deviceTool\('pick'/u);
  assert.doesNotMatch(android.slice(0, rightStart), /deviceTool\('pick'/u);
});

test('Android 设备画面下方提供多任务、主页、返回三个虚拟导航键', () => {
  const phoneStart = bundle.indexOf('function ANDROID_Phone(');
  const start = bundle.indexOf("className: 'utb-android-navigation'", phoneStart);
  const hardwareStart = bundle.indexOf("className: 'utb-android-hw utb-android-hw-vol'", phoneStart);
  assert.ok(start >= 0, 'missing Android navigation bar');
  assert.ok(phoneStart < start && start < hardwareStart, 'navigation controls must sit inside the phone frame');
  const controls = bundle.slice(start, hardwareStart);
  for (const key of ['KEYCODE_APP_SWITCH', 'KEYCODE_HOME', 'KEYCODE_BACK']) {
    assert.match(controls, new RegExp(`\\['${key}',`, 'u'), `missing ${key} button`);
  }
  assert.match(controls, /'data-utb-android-nav-key': key/u);
  assert.match(controls, /disabled: !inputReady/u);
  assert.match(controls, /onInput\(\{ kind: 'key', key \}\)/u);
  assert.match(controls, /x: 6, y: 6, width: 12, height: 12, rx: 2\.5/u);
  assert.match(controls, /cx: 12, cy: 12, r: 6/u);
  assert.match(controls, /points: '15 18 9 12 15 6'/u);
  const css = bundle.slice(bundle.indexOf('.utb-android-navigation {'), bundle.indexOf('.utb-android-stage.utb-stage {'));
  assert.match(css, /background: var\(--glass-obsidian, #08080a\)/u, 'navigation keys share the continuous obsidian glass chin');
  assert.match(css, /border-radius: 999px/u, 'navigation touch zones are invisible pills');
  assert.match(css, /color: rgba\(245, 245, 247, \.68\)/u, 'always-on backlight must use the prototype micro-glow intensity');
  assert.match(css, /drop-shadow\(0 0 6px rgba\(255, 255, 255, \.45\)\)/u, 'hover backlight must match the prototype');
  assert.match(css, /transform: scale\(\.95\)/u, 'press must match the prototype capacitive feedback');
  const fit = new Function(`${/^    function ANDROID_factor[\s\S]*?^    }/m.exec(bundle)[0]}
${/^    function ANDROID_fitFrame[\s\S]*?^    }/m.exec(bundle)[0]}
return ANDROID_fitFrame;`)();
  const { shell, frameSize } = fit(1080, 2400, { width: 380, height: 720 }, { w: 393, h: 852, id: 'phone' }, true, 1);
  assert.ok(shell.height <= 720);
  assert.ok(shell.height - frameSize.height >= 62, 'phone frame must reserve the prototype top bezel and capacitive chin');
});

test('手机和平板提供旋转屏幕控制，手表不提供，旋转交换当前宽高', () => {
  const factor = new Function(`${/^    function ANDROID_factor[\s\S]*?^    }/m.exec(bundle)[0]}
return ANDROID_factor;`)();
  assert.equal(factor(393, 852), 'phone');
  assert.equal(factor(852, 393), 'phone');
  assert.equal(factor(768, 1024), 'tablet');
  assert.equal(factor(1024, 768), 'tablet');
  assert.equal(factor(450, 450), 'watch');
  const toolbar = read('client/panel/toolbar-and-status.js');
  assert.match(toolbar, /const androidRotate = !blenderView && env === 'android'\s+&& \['phone', 'tablet'\]\.includes\(ANDROID_factor\(w, ht\)\)/u);
  const start = bundle.indexOf("androidRotate && h('button'");
  const end = bundle.indexOf("className: 'utb-seg utb-panfit'", start);
  assert.ok(start >= 0 && end > start, 'missing Android rotate control in size bar');
  const control = bundle.slice(start, end);
  assert.match(control, /'data-utb-android-rotate': 'true'/u);
  assert.match(control, /changeSizeField\('width', String\(ht\)\)/u);
  assert.match(control, /changeSizeField\('height', String\(w\)\)/u);
});

test('Android annotation sync has bounded requests, visible errors, and focus/visibility recovery', () => {
  assert.match(bundle, /function annotTimedSignal\(base, ms\)/u);
  assert.match(bundle, /annotTimedSignal\(entry\.signal, 8000\)/u);
  assert.match(bundle, /annotTimedSignal\(entry\.signal, 10000\)/u);
  assert.match(bundle, /addEventListener\('focus', onFocus\)/u);
  assert.match(bundle, /addEventListener\('visibilitychange', onVisibility\)/u);
  assert.match(bundle, /'data-utb-android-annot-notice': 'true'/u);
  assert.match(bundle, /标注同步提醒/u);
  assert.match(bundle, /data-utb-android-annot-retry/u);
  assert.match(bundle, /setAndroidSyncError\(''\)/u);
  // Server document geometry is authoritative; do not hide the layer on a stale/missing frame header.
  assert.doesNotMatch(bundle, /doc\.geometryVersion === geometryVersion/u);
});

test('Client build id is stamped and a stale Android panel client is told to refresh', () => {
  const metadata = JSON.parse(read('dist/client-build.json'));
  assert.match(metadata.buildId, /^[0-9a-f]{12}$/u);
  assert.ok(bundle.includes(`DSH_UI_TESTING_CLIENT_BUILD = '${metadata.buildId}'`));
  assert.doesNotMatch(bundle, /__DSH_UI_TESTING_CLIENT_BUILD__/u);
  assert.match(bundle, /utb-client-build-stale/u);
  assert.match(bundle, /调试视图客户端已更新/u);
  assert.match(bundle, /刷新客户端/u);
});

import { randomUUID } from 'node:crypto';
import { deviceOverview, observeDevices, recordDevice } from './multi-device.js';
import { openVideo } from './scrcpy.js';
import { createAnnotationDoc, createDisplaySpace, createLease, createTargetIdentity } from '../../core/p0.js';
import { createTransform } from '../../core/geometry.js';
import { AndroidError } from './adb.js';
import { PAGE_ACTIONS } from './tools.js';
import { editShapes } from './capture.js';
import * as screen from './display-control.js';
import * as sdk from './app-sdk.js';
import * as diag from './diagnostics.js';
import * as memory from './memory.js';
import * as gesture from './gesture.js';
import * as http from './network.js';
import * as native from './native.js';

const adapters = new Map(Object.entries({ screen, sdk, diag, memory, gesture, http, native }));

function recorder(tab, context) {
  const histories = tab.histories ??= new Map();
  const owner = JSON.stringify([context.actor, context.actorSessionId]);
  if (!histories.has(owner)) {
    if (histories.size >= 32) histories.delete(histories.keys().next().value);
    histories.set(owner, { timeline: [], dropped: 0, seq: 0 });
  }
  const history = histories.get(owner);
  const { timeline } = history;
  function emit(kind, data) {
    const at = kind === 'network' && Number.isSafeInteger(data.at) ? data.at : Date.now();
    timeline.push({ seq: ++history.seq, at, kind, data });
    if (timeline.length > 512) { timeline.shift(); history.dropped++; }
  }
  function correlate({ traceId, kind, fromMs = 0, toMs = Date.now(), limit = 100 }) {
    if (fromMs > toMs) fail('INVALID_ARGUMENT', '时间范围无效');
    const rows = timeline.filter(row => row.at >= fromMs && row.at <= toMs && (!kind || row.kind === kind)
      && (!traceId || row.data.traceId === traceId)).sort((a, b) => a.at - b.at || a.seq - b.seq);
    return { events: rows.slice(-limit), total: rows.length, dropped: history.dropped,
      association: traceId ? 'traceId' : 'time-window', clock: 'epoch-ms', causalityEstablished: false };
  }
  return { timeline, emit, correlate };
}

const DEVICE_ACTIONS = new Set(['device.scan', 'device.test', 'device.save', 'device.remove', 'device.channel', 'device.connect']);
const OPERATIONS = new Set(['frame', 'status', 'tree', 'input', 'routes', 'navigate', 'app', 'theme', 'proxy', 'upload', 'fixture', 'logcat']);
const WRITES = new Set(['input', 'navigate', 'app', 'theme', 'proxy', 'upload', 'fixture', 'structure.tap', 'structure.type', 'structure.scroll']);
const IDLE_MS = 15 * 60_000;
const MAX_TABS = 8;
const MAX_SCOPES = 128;
const MAX_SHAPES = 128;

function fail(code, message, status = 400) {
  throw new AndroidError(code, message, status);
}

function queueIn(queues, key, callback) {
  if (queues.get(key)?.count >= 16) fail('ANDROID_BUSY', 'Android 操作队列已满', 409);
  const queue = queues.get(key) ?? { done: Promise.resolve(), count: 0 };
  queues.set(key, queue);
  queue.count++;
  const result = queue.done.then(callback);
  queue.done = result.catch(() => {}).finally(() => {
    if (--queue.count === 0) queues.delete(key);
  });
  return result;
}

const identityOf = device => device.physicalId || device.hardwareId || device.serial;
function refreshedDevice(device, live) {
  return {
    ...device,
    serial: live.serial,
    transportId: live.transportId,
    transport: live.transport ?? device.transport,
    mode: live.mode ?? device.mode,
    version: live.version || device.version || '',
    miuiBlocked: live.miuiBlocked ?? device.miuiBlocked ?? false,
    physicalId: live.physicalId ?? device.physicalId,
    auth: live.auth,
    aliases: [...new Set([...(device.aliases ?? []), ...(live.aliases ?? []), live.endpoint, live.serial].filter(Boolean))],
  };
}
const publicTab = tab => ({ id: tab.id, deviceId: tab.device?.id ?? null, locked: tab.locked,
  generation: tab.generation, lease: tab.device ? (tab.lease?.expiresAt > Date.now() ? 'agent' : 'human') : null });

export function createAndroidRuntime({ adb, devices, operations, visual, structure, log = () => {} }) {
  const scopes = new Map();
  const groups = new Map();
  const physicalQueues = new Map();
  const bindings = new Map();
  const bindingQueues = new Map();
  const lifecycle = new AbortController();
  let generation = 0;

  function check(context, signal = context.signal) {
    if (lifecycle.signal.aborted || signal?.aborted) fail('ABORTED', 'Android 请求已取消', 409);
    context.assertCurrent?.();
  }

  function groupFor(context) {
    if (!context?.workspaceKey || !context?.sessionId) fail('FORBIDDEN', '需要已验证的工作区和会话身份', 403);
    return JSON.stringify([context.workspaceKey, context.sessionId]);
  }

  function newTab() {
    return { id: randomUUID(), generation: ++generation, device: null, locked: false, touchedAt: Date.now(),
      lease: null, geometry: null, geometryVersion: 0, shapes: [], annotationRevision: 0, events: [], eventSeq: 0 };
  }

  function scopeFor(context) {
    const key = groupFor(context);
    if (!scopes.has(key)) {
      if (scopes.size >= MAX_SCOPES) fail('ANDROID_BUSY', 'Android 会话数量已达上限', 409);
      const tab = newTab();
      scopes.set(key, { key, workspaceKey: context.workspaceKey, sessionId: context.sessionId,
        tabs: new Map([[tab.id, tab]]), selected: tab.id, agentSelections: new Map(), touchedAt: Date.now() });
    }
    const scope = scopes.get(key);
    scope.touchedAt = Date.now();
    scope.assertCurrent = context.assertScope ?? context.assertCurrent;
    return scope;
  }

  function select(scope, context, id) {
    if (context.actor === 'agent') scope.agentSelections.set(context.actorSessionId, id);
    else scope.selected = id;
  }

  function getTab(scope, args, context) {
    const selected = context.actor === 'agent' && scope.agentSelections.get(context.actorSessionId);
    const tab = scope.tabs.get(args.tabId ?? (selected || scope.selected));
    if (!tab) fail('TARGET_NOT_BOUND', '找不到 Android 设备标签', 404);
    if (args.generation !== undefined && tab.generation !== args.generation) {
      fail('GENERATION_MISMATCH', '设备连接已变化，请重新读取标签', 409);
    }
    return tab;
  }

  const missingDevice = error => error.code === 'ANDROID_ADB_NOT_FOUND' || error.code === 'DEPENDENCY_MISSING';
  function switchTransport(tab, current) {
    const previous = tab.device?.transportId;
    tab.device = current;
    if (previous && previous !== current.transportId) {
      tab.video?.abort();
      tab.video = null;
      diag.cleanup({ tab });
    }
  }
  async function state(scope, context) {
    let dependency = { status: 'available' };
    let listed;
    try { listed = (await devices.list(scope.workspaceKey, context.signal)).devices; }
    catch (error) {
      check(context);
      dependency = { status: 'unavailable', code: error.code, message: error.message };
      if (!missingDevice(error)) log(`android device list: ${error.code ?? 'failed'}`);
      listed = [...scope.tabs.values()].filter(tab => tab.device).map(tab => ({ ...tab.device, auth: 'offline' }));
    }
    let recovered = false;
    for (const tab of scope.tabs.values()) {
      if (!tab.device) continue;
      const saved = listed.find(device => device.id === tab.device.id);
      if (saved?.auth === 'authorized' && saved.transportId === tab.device.transportId) continue;
      // adbd or the host ADB server can re-enumerate the same device under a
      // new serial/transport ID. Only adopt it when its per-boot physical
      // identity matches the currently bound target.
      const live = listed.find(device => device.auth === 'authorized' && tab.device.physicalId
        && device.physicalId === tab.device.physicalId);
      if (!live) continue;
      switchTransport(tab, refreshedDevice(tab.device, live));
      try { await devices.remember?.(scope.workspaceKey, tab.device, context.signal); }
      catch (error) { log(`Android device profile refresh ${error.code ?? 'failed'}`); }
      recovered = true;
    }
    if (recovered) {
      try { listed = (await devices.list(scope.workspaceKey, context.signal)).devices; }
      catch (error) {
        check(context);
        log(`Android device list after reconnect ${error.code ?? 'failed'}`);
      }
    }
    return { devices: listed, dependency, activeTabId: scope.agentSelections.get(context.actorSessionId) && context.actor === 'agent'
      ? scope.agentSelections.get(context.actorSessionId) : scope.selected, tabs: [...scope.tabs.values()].map(publicTab) };
  }

  async function retire(tab, beforeRelease) {
    if (!tab.device) return;
    const device = tab.device;
    const key = identityOf(device);
    const retiringGeneration = tab.generation;
    await queueIn(physicalQueues, key, async () => {
      if (tab.generation !== retiringGeneration || bindings.get(key) !== tab) return;
      beforeRelease?.();
      tab.video?.abort();
      visual.drop(tab.id, tab.generation);
      for (const adapter of [diag, http, sdk, screen, gesture, native]) {
        const signal = AbortSignal.timeout(15000);
        const shell = (tokens, options = {}) => adb.shell(device.serial, tokens, {
          ...options, transportId: device.transportId, signal,
          ...(native.rootedSerial(device.serial) && tokens[0] === 'content' && tokens[1] === 'call' ? { asUid: 2000 } : {}),
        });
        try {
          if (adapter === gesture) await gesture.cleanup(tab, shell);
          else await adapter.cleanup({ tab, shell });
        } catch (error) { log(`Android adapter cleanup ${error.code ?? 'failed'}`); }
      }
      delete tab.screenBackups;
      delete tab.imeBackup;
      delete tab.histories;
      try { await operations.execute(device, 'cleanup', {}, { signal: AbortSignal.timeout(4000) }); }
      catch (error) { log(`Android cleanup ${error.code ?? 'failed'}`); }
      if (bindings.get(key) === tab) bindings.delete(key);
      Object.assign(tab, { device: null, generation: ++generation, lease: null, locked: false, geometry: null,
        geometryVersion: 0, shapes: [], annotationRevision: 0, events: [], eventSeq: 0 });
    });
  }

  function evidence(scope, tab, action, context) {
    return { version: 1, scope: scope.workspaceKey, session: context.actorSessionId ?? scope.sessionId,
      target: tab?.id ?? null, generation: tab?.generation ?? null, configRevision: context.configRevision ?? null,
      operation: action, source: 'android-adb', capturedAt: Date.now() };
  }

  function geometry(tab, frame) {
    const next = { width: frame.width, height: frame.height, rotation: frame.rotation ?? null };
    if (next.width !== tab.geometry?.width || next.height !== tab.geometry?.height || next.rotation !== tab.geometry?.rotation) {
      tab.geometry = next;
      tab.geometryVersion++;
      tab.shapes = [];
      tab.annotationRevision++;
    }
    return { ...next, geometryVersion: tab.geometryVersion };
  }

  const target = tab => createTargetIdentity({ targetId: tab.id, generation: tab.generation, environment: 'android',
    kind: 'device', label: tab.device?.name ?? null, lifecycle: tab.device ? 'bound' : 'available' });

  function annotation(tab, action, args) {
    if (!tab.geometry) fail('ANDROID_FRAME_REQUIRED', '先读取 Android 画面再使用标注', 409);
    if (action === 'annotation.write') {
      if (args.expectedRevision !== tab.annotationRevision || args.geometryVersion !== tab.geometryVersion) {
        fail('ANDROID_ANNOTATION_CONFLICT', '标注或画面尺寸已变化，请读取最新标注', 409);
      }
      const shapes = editShapes(tab.shapes, args);
      if (!Array.isArray(shapes) || shapes.length > MAX_SHAPES || Buffer.byteLength(JSON.stringify(shapes)) > 65_536) {
        fail('INVALID_ARGUMENT', '标注最多 128 项且不超过 64 KiB');
      }
      let pointCount = 0;
      const ids = new Set();
      for (const shape of shapes) {
        if (!shape || !['circle', 'rect', 'line', 'arrow', 'brush', 'text'].includes(shape.type)
          || typeof shape.id !== 'string' || !/^[\w-]{1,96}$/u.test(shape.id) || ids.has(shape.id)) {
          fail('INVALID_ARGUMENT', '标注包含无效形状或重复编号');
        }
        ids.add(shape.id);
        if (shape.points) {
          if (!Array.isArray(shape.points) || shape.points.length > 512 || shape.points.some(p =>
            !Array.isArray(p) || p.length !== 2 || p.some(n => !Number.isFinite(n) || Math.abs(n) > 32_768))) {
            fail('INVALID_ARGUMENT', '标注笔迹无效');
          }
          pointCount += shape.points.length;
        }
        if (Object.values(shape).some(v => typeof v === 'number' && (!Number.isFinite(v) || Math.abs(v) > 32_768))
          || (shape.text !== undefined && (typeof shape.text !== 'string' || shape.text.length > 200))) {
          fail('INVALID_ARGUMENT', '标注坐标或文字无效');
        }
      }
      if (pointCount > 8192) fail('INVALID_ARGUMENT', '标注笔迹超过 8192 点');
      tab.shapes = structuredClone(shapes);
      tab.annotationRevision++;
    }
    return { ...createAnnotationDoc({ docId: `${tab.id}:${tab.geometryVersion}`, targetId: tab.id, generation: tab.generation,
      geometryVersion: tab.geometryVersion, revision: tab.annotationRevision, shapes: structuredClone(tab.shapes) }),
    space: 'device-px', width: tab.geometry.width, height: tab.geometry.height };
  }

  function control(tab, args, context) {
    if (tab.lease?.expiresAt <= Date.now()) tab.lease = null;
    if (!['status', 'acquire', 'renew', 'release'].includes(args.action ?? 'status')) fail('INVALID_ARGUMENT', '控制租约动作无效');
    if (args.action && args.action !== 'status') {
      if (context.actor !== 'agent') fail('FORBIDDEN', '此控制入口只接受 Agent 租约请求', 403);
      if (!tab.lease && ['renew', 'release'].includes(args.action)) fail('ANDROID_LEASE_LOST', '租约已失效', 409);
      if (tab.lease && (tab.lease.owner !== context.actorSessionId || args.leaseId !== tab.lease.leaseId)) {
        fail('ANDROID_BUSY', '设备已有有效控制租约', 409);
      }
      const ttlMs = args.ttlMs ?? 15000;
      if (!Number.isInteger(ttlMs) || ttlMs < 1000 || ttlMs > 30000) fail('INVALID_ARGUMENT', '租约时长范围为 1000–30000 毫秒');
      tab.lease = args.action === 'release' ? null : createLease({ leaseId: tab.lease?.leaseId ?? randomUUID(),
        targetId: tab.id, generation: tab.generation, owner: context.actorSessionId, expiresAt: Date.now() + ttlMs });
    }
    return { state: publicTab(tab).lease, lease: tab.lease ? { ...tab.lease,
      leaseId: tab.lease.owner === context.actorSessionId && context.actor === 'agent' ? tab.lease.leaseId : null } : null };
  }

  function assertWritable(tab, context, args) {
    if (context.actor === 'agent' && scopes.get(groupFor(context))?.readOnly?.get(context.actorSessionId) === tab.id) {
      fail('ANDROID_READ_ONLY', '当前标签为只读选择', 403);
    }
    if (tab.lease && tab.lease.expiresAt > Date.now() && (context.actor !== 'agent'
      || tab.lease.owner !== context.actorSessionId || (args.leaseId && tab.lease.leaseId !== args.leaseId))) {
      fail('ANDROID_BUSY', '设备由其他操作者持有控制租约', 409);
    }
  }

  async function targetAction(scope, tab, action, args, context) {
    const device = tab.device;
    if (!device) fail('TARGET_NOT_BOUND', '请先连接 Android 设备', 409);
    const key = identityOf(device);
    const boundGeneration = tab.generation;
    const { timeline, emit, correlate } = recorder(tab, context);
    const adapter = adapters.get(action.split('.')[0]);
    const shell = (tokens, options = {}) => {
      if (tab.generation !== boundGeneration || bindings.get(key) !== tab) fail('GENERATION_MISMATCH', '设备绑定已变化', 409);
      return adb.shell(device.serial, tokens, { signal: context.signal, ...options, transportId: device.transportId,
        ...(native.rootedSerial(device.serial) && tokens[0] === 'content' && tokens[1] === 'call' ? { asUid: 2000 } : {}) });
    };
    const perform = (callback, signal = context.signal ?? lifecycle.signal) => queueIn(physicalQueues, key, async () => {
      check(context, signal);
      if (tab.generation !== boundGeneration || bindings.get(key) !== tab) {
        fail('GENERATION_MISMATCH', '设备绑定已变化', 409);
      }
      tab.touchedAt = Date.now();
      if (PAGE_ACTIONS.has(action) || WRITES.has(action) || (action === 'control' && ['acquire', 'renew'].includes(args.action))) {
        assertWritable(tab, context, args);
      }
      if (adapter || action.startsWith('structure.')) {
        await devices.verify?.(device, signal);
        check(context, signal);
      }
      return callback(signal);
    });
    const execute = async (operation, payload, signal) => {
      let selected = device;
      if (operation === 'frame' || WRITES.has(operation) || !tab.geometry) {
        const nowDevice = devices.verify ? await devices.verify(device, signal, operation === 'frame' && payload.preview === true) : device;
        if (nowDevice && nowDevice.serial && nowDevice !== device) {
          if (identityOf(nowDevice) !== key) fail('GENERATION_MISMATCH', 'ADB 设备身份已变化，请重新连接', 409);
          if (tab.device && tab.device.id === device.id) {
            switchTransport(tab, nowDevice);
            try { await devices.remember?.(scope.workspaceKey, nowDevice, signal); }
            catch (error) { log(`Android device profile refresh ${error.code ?? 'failed'}`); }
          }
        }
        if (nowDevice?.serial) selected = nowDevice;
      }
      check(context, signal);
      if (operation === 'input' && context.actor === 'agent') {
        const status = await operations.execute(selected, 'status', {}, { signal });
        if (status.permission === true) fail('FORBIDDEN', '请在 Android 设备上处理系统权限提示', 403);
        if (status.permission == null && !status.focusedComponent) {
          fail('ANDROID_FOCUS_UNAVAILABLE', '无法确认 Android 焦点窗口，请重新读取设备状态', 409);
        }
        check(context, signal);
        if (!payload.expectedPackage && status.package) payload = { ...payload, expectedPackage: status.package };
      }
      if (operation === 'frame' && (action === 'screenshot' || action.startsWith('vision.'))) payload = { ...payload, withIdentity: true };
      const result = await operations.execute(selected, operation, payload, { signal });
      check(context, signal);
      if (operation === 'input') emit('input', { kind: payload.kind });
      if (operation === 'status' || result?.activity) emit('activity', { activity: result.activity, package: result.package });
      if (operation === 'frame') return { ...result, ...geometry(tab, result) };
      return result;
    };
    const capture = signal => perform(s => execute('frame', action === 'frame' ? { preview: true } : {}, s), signal);
    if (action === 'frame') return capture(context.signal);
    if (action === 'video') return perform(async signal => {
      if (context.actor !== 'human' || device.mode !== 'emulator' || !/^(emulator-\d+|(?:127\.0\.0\.1|\[::1\]):\d+)$/.test(device.serial)
        || !tab.geometry || tab.geometryVersion !== args.geometryVersion) fail('ANDROID_VIDEO_UNAVAILABLE', '预览不可用', 409);
      await devices.verify(device, signal);
      check(context, signal);
      if (tab.video && !tab.video.signal.aborted) fail('ANDROID_VIDEO_BUSY', '设备预览已开启', 409);
      const start = Date.now();
      const uptime = parseFloat(await adb.shell(device.serial, ['cat', '/proc/uptime'], { transportId: device.transportId, signal }));
      const origin = Math.round((start + Date.now()) / 2 - uptime * 1000 - 5);
      const controller = new AbortController();
      const active = AbortSignal.any([controller.signal, lifecycle.signal, signal]);
      const video = await openVideo(adb, device, active);
      tab.video = controller;
      return { socket: video.socket, origin, async close() {
        controller.abort();
        if (tab.video === controller) tab.video = null;
        await video.close();
      }, validate() {
        check(context, active);
        if (bindings.get(key) !== tab || tab.generation !== boundGeneration || tab.geometryVersion !== args.geometryVersion) controller.abort();
        active.throwIfAborted();
        tab.touchedAt = Date.now();
      } };
    });
    const env = { tab, context, perform, execute, shell, emit, timeline, signal: context.signal, adb,
      refresh: () => state(scope, context) };
    if (action === 'motion.start') assertWritable(tab, context, args);
    if (action === 'screenshot' || action.startsWith('evidence.') || action.startsWith('vision.') || action.startsWith('motion.')) {
      return visual.execute(action, args, { ...context, targetId: tab.id, generation: boundGeneration }, capture, env);
    }
    return perform(async signal => {
      if (action === 'dynamic.correlate') return correlate(args);
      if (adapter) return adapter.run(action, args, env);
      if (action === 'control') return control(tab, args, context);
      if (action === 'display') {
        if (!tab.geometry) geometry(tab, await execute('frame', {}, signal));
        return { ...createDisplaySpace({ space: 'screen-physical-px', geometryVersion: tab.geometryVersion,
          transform: createTransform({ from: 'screen-physical-px', to: 'image-px', geometryVersion: tab.geometryVersion }),
          observedAt: Date.now(), source: 'adb-screencap' }), ...tab.geometry };
      }
      if (action === 'annotation.read' || action === 'annotation.write') return annotation(tab, action, args);
      if (action === 'network.status' || action === 'network.events') {
        if (action === 'network.events') {
          const capture = await execute('network.events', args, signal);
          return { ...capture, configurationEvents: tab.events.slice(-Math.min(100, args.limit ?? 50)),
            droppedConfigurationEvents: Math.max(0, tab.eventSeq - tab.events.length) };
        }
        const status = await execute('status', {}, signal);
        return { proxyOn: status.proxyOn, proxy: status.proxy ?? null, network: status.network ?? null,
          source: 'adb-settings', requestCapture: status.proxyOn ? 'first-request-per-connection' : 'inactive' };
      }
      if (action === 'input' && ['tap', 'swipe'].includes(args.kind)) {
        const before = tab.geometry;
        if (!before || args.frameWidth !== before.width || args.frameHeight !== before.height
          || (args.geometryVersion !== undefined && args.geometryVersion !== tab.geometryVersion)) {
          fail('ANDROID_FRAME_STALE', '画面尺寸已变化，请读取新帧后再操作', 409);
        }
        const points = args.kind === 'tap' ? [[args.x, args.y]] : [[args.x, args.y], [args.x2, args.y2]];
        if (points.some(([x, y]) => !Number.isInteger(x) || !Number.isInteger(y) || x < 0 || y < 0 || x >= before.width || y >= before.height)) {
          fail('INVALID_ARGUMENT', '坐标超出画面');
        }
        args = { ...args, frameRotation: before.rotation };
      }
      if (action.startsWith('structure.')) return structure(action, args, (op, input, childSignal) =>
        execute(op, input, childSignal ?? signal), signal, env);
      if (!OPERATIONS.has(action)) fail('INVALID_ARGUMENT', '未知 Android 操作');
      const result = await execute(action, args, signal);
      if (action === 'proxy') {
        tab.events.push({ seq: ++tab.eventSeq, capturedAt: Date.now(), kind: 'proxy-configuration', proxyOn: result.proxyOn ?? result.enabled ?? null });
        if (tab.events.length > 100) tab.events.shift();
      }
      return result;
    });
  }

  async function request(action, args = {}, context) {
    if (!args || typeof args !== 'object' || Array.isArray(args)) fail('INVALID_ARGUMENT', 'Android 参数必须是对象');
    check(context);
    const scope = scopeFor(context);
    if (action === 'capabilities') {
      try { await adb.resolve(); return { dependency: 'available', ...await state(scope, context) }; }
      catch (error) { return { dependency: { status: 'unavailable', code: error.code, message: error.message }, tabs: [...scope.tabs.values()].map(publicTab) }; }
    }
    const snapshot = async () => {
      const value = await state(scope, context);
      check(context);
      if (value.dependency.status === 'available') observeDevices(scope, value.devices, identityOf);
      return { ...value, readOnly: context.actor === 'agent' && scope.readOnly?.get(context.actorSessionId) === value.activeTabId };
    };
    if (action === 'state' || action === 'tab.list') return snapshot();
    if (['device.wait', 'device.history', 'device.summary'].includes(action)) {
      return deviceOverview(action, args, { scope, context, devices, adb, lifecycle, check, identityOf, bindings });
    }
    if (DEVICE_ACTIONS.has(action) || action.startsWith('tab.')) {
      return queueIn(groups, scope.key, async () => {
        check(context);
        if (action === 'tab.add') {
          if (scope.tabs.size >= MAX_TABS) fail('ANDROID_TAB_LIMIT', 'Android 标签已达上限', 409);
          const tab = newTab();
          scope.tabs.set(tab.id, tab);
          select(scope, context, tab.id);
        } else if (action === 'tab.select') {
          const tab = getTab(scope, args, context);
          if (args.readOnly !== undefined && typeof args.readOnly !== 'boolean') fail('INVALID_ARGUMENT', '只读标志必须为布尔值');
          if (context.actor === 'agent') {
            if (args.readOnly) (scope.readOnly ??= new Map()).set(context.actorSessionId, tab.id);
            else scope.readOnly?.delete(context.actorSessionId);
          }
          tab.touchedAt = Date.now();
          select(scope, context, tab.id);
        } else if (action === 'tab.lock' || action === 'tab.close') {
          const tab = getTab(scope, args, context);
          if (action === 'tab.lock') {
            if (context.actor !== 'human') fail('FORBIDDEN', '标签保活锁由 GUI 操作者管理', 403);
            if (args.locked !== undefined && typeof args.locked !== 'boolean') fail('INVALID_ARGUMENT', '锁状态必须为布尔值');
            tab.locked = args.locked ?? !tab.locked;
          } else {
            assertWritable(tab, context, args);
            if (tab.locked && context.actor !== 'human') fail('FORBIDDEN', '已加锁标签须在 GUI 关闭', 403);
            const order = [...scope.tabs.keys()];
            const index = order.indexOf(tab.id);
            const closing = { ...publicTab(tab), device: tab.device };
            await retire(tab);
            recordDevice(scope, closing, 'closed');
            for (const [actor, id] of scope.readOnly ?? []) if (id === tab.id) scope.readOnly.delete(actor);
            scope.tabs.delete(tab.id);
            if (!scope.tabs.size) {
              const empty = newTab();
              scope.tabs.set(empty.id, empty);
            }
            const next = order[index + 1] || order[index - 1] || scope.tabs.keys().next().value;
            if (scope.selected === tab.id) scope.selected = next;
            for (const [actor, current] of scope.agentSelections) if (current === tab.id) scope.agentSelections.delete(actor);
          }
        } else if (action === 'device.connect') {
          const tab = getTab(scope, args, context);
          const original = tab.generation;
          const takeover = args.takeoverToken !== undefined;
          if (takeover && context.actor !== 'human') fail('FORBIDDEN', '仅面板用户可接管设备', 403);
          assertWritable(tab, context, args);
          const { device } = await devices.connect(scope.workspaceKey, args, context.signal);
          check(context);
          const key = identityOf(device);
          // Serialize binding commits (including device swaps), leaving ADB discovery and input independent.
          const conflict = await queueIn(bindingQueues, 'commit', async () => {
            check(context);
            const stale = () => fail('GENERATION_MISMATCH', '设备归属已变化，请重新连接', 409);
            if (tab.generation !== original) stale();
            const held = bindings.get(key);
            if (takeover) {
              const pending = tab.pendingTakeover;
              tab.pendingTakeover = null;
              if (!pending || pending.token !== args.takeoverToken || pending.key !== key || pending.generation !== original
                || pending.owner !== held?.generation || pending.transport !== device.transportId || scope.selected !== tab.id
                || args.tabId !== tab.id || args.generation !== original) stale();
            } else if (held && held !== tab) {
              if (scope.tabs.has(held.id)) { select(scope, context, held.id); return; }
              if (context.actor !== 'human') fail('ANDROID_BUSY', '设备已被另一个会话绑定', 409);
              tab.pendingTakeover = { token: randomUUID(), key, generation: original, owner: held.generation, transport: device.transportId };
              return { takeoverToken: tab.pendingTakeover.token };
            }
            const reconnect = tab.device && identityOf(tab.device) === key;
            if (tab.device && (!reconnect || tab.device.transportId !== device.transportId)) {
              const previous = { ...publicTab(tab), device: tab.device };
              await retire(tab);
              recordDevice(scope, previous, 'disconnected');
            }
            check(context);
            if (takeover) {
              if (bindings.get(key) !== held) stale();
              const owner = [...scopes.values()].find(candidate => candidate.tabs.get(held.id) === held);
              const previous = { ...publicTab(held), device: held.device };
              await retire(held, () => check(context));
              recordDevice(owner, previous, 'taken-over');
              if (bindings.has(key)) stale();
            }
            if (!tab.device) tab.generation = ++generation;
            tab.device = device;
            tab.touchedAt = Date.now();
            bindings.set(key, tab);
            recordDevice(scope, tab, takeover ? 'takeover' : reconnect ? 'reconnected' : 'connected');
            select(scope, context, tab.id);
          });
          if (conflict) return conflict;
        } else if (action === 'device.channel' || action === 'device.remove') {
          const bound = [...scope.tabs.values()].find(tab => tab.device?.id === args.id);
          const boundGeneration = bound?.generation;
          if (bound) assertWritable(bound, context, args);
          const value = await devices[action.split('.')[1]](scope.workspaceKey, args, context.signal);
          if (bound && bound.generation !== boundGeneration) return value;
          if (bound && action === 'device.remove') {
            const previous = { ...publicTab(bound), device: bound.device };
            await retire(bound);
            recordDevice(scope, previous, 'disconnected');
          }
          if (bound && value.device) bound.device = { ...bound.device, channel: value.device.channel };
          return value;
        } else if (DEVICE_ACTIONS.has(action)) {
          return devices[action.split('.')[1]](scope.workspaceKey, args, context.signal);
        } else fail('INVALID_ARGUMENT', '未知 Android 标签操作');
        check(context);
        return snapshot();
      });
    }
    const tab = getTab(scope, args, context);
    if (context.actor === 'human' && (!Number.isSafeInteger(args.generation) || !args.tabId)) {
      fail('GENERATION_MISMATCH', '操作需要当前标签及设备代次', 409);
    }
    const { evidence: observations, ...result } = await targetAction(scope, tab, action, args, context);
    return { ...result, ...(observations === undefined ? {} : { observations }), target: target(tab),
      evidence: evidence(scope, tab, action, context) };
  }

  async function sweep() {
    if (lifecycle.signal.aborted) return;
    for (const scope of scopes.values()) {
      let disabled = false;
      try { scope.assertCurrent?.(); } catch { disabled = true; }
      const now = Date.now();
      const stale = [...scope.tabs.values()].filter(tab => tab.device && (disabled || (!tab.locked && now - tab.touchedAt >= IDLE_MS)));
      if (stale.length || now - scope.touchedAt >= IDLE_MS) {
        await queueIn(groups, scope.key, async () => {
          for (const tab of stale) if (disabled || (!tab.locked && Date.now() - tab.touchedAt >= IDLE_MS)) await retire(tab);
          if (![...scope.tabs.values()].some(tab => tab.device) && Date.now() - scope.touchedAt >= IDLE_MS) scopes.delete(scope.key);
        });
      }
    }
  }

  const timer = setInterval(() => sweep().catch(error => log(`Android sweep ${error.code ?? 'failed'}`)), 30_000);
  timer.unref();
  return { request, sweep, async dispose() {
    lifecycle.abort();
    clearInterval(timer);
    visual.dispose();
    const cleanups = [...scopes.values()].map(scope => queueIn(groups, scope.key, async () => {
      for (const tab of scope.tabs.values()) await retire(tab);
    }));
    await Promise.allSettled(cleanups);
    scopes.clear();
  } };
}

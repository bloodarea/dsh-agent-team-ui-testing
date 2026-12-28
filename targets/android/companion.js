import { setTimeout as delay } from 'node:timers/promises';
import { AndroidError } from './adb.js';

const packageName = 'org.dsh.android.companion';
const activity = `${packageName}/.ExperimentActivity`;
const bridge = `content://${packageName}.bridge`;
const scenarios = new Set(['permission', 'secure', 'surface']);
const inputErrors = {
  not_foreground: ['ANDROID_ASSISTANT_NOT_FOREGROUND', '实验输入区域当前不可用。', 409],
  outside: ['ANDROID_ASSISTANT_OUTSIDE', '坐标超出当前实验输入区域。', 400],
  disabled: ['ANDROID_ASSISTANT_DISABLED', '请在设备的 Android 无障碍设置中启用 DSH Experiment Gestures。', 409],
  busy: ['ANDROID_ASSISTANT_BUSY', '无障碍助手正在执行手势。', 409],
  cancelled: ['ANDROID_ASSISTANT_CANCELLED', 'Android 取消了本次手势。', 409],
  rejected: ['ANDROID_ASSISTANT_REJECTED', 'Android 未接受本次手势。', 409],
  timeout: ['ANDROID_ASSISTANT_TIMEOUT', '未收到本次手势的 Android 回执。', 504],
  invalid: ['ANDROID_INVALID_ARGUMENT', '无障碍助手手势参数无效。', 400],
};

function adbTarget(device, signal, timeoutMs = 6000) {
  if (typeof device?.serial !== 'string' || !device.serial) {
    throw new AndroidError('ANDROID_INVALID_ARGUMENT', '缺少 Android 设备序列号。');
  }
  return { signal, timeoutMs, maxBytes: 32768, transportId: device.transportId ?? undefined };
}

function parseBundle(output) {
  const bundle = /^Result:\s*Bundle\[\{([^\r\n]*)\}\]\s*$/mu.exec(output);
  if (!bundle) throw new AndroidError('ANDROID_COMPANION_PROTOCOL', '设备实验组件未返回可识别的回执。', 502);
  const state = Object.create(null);
  for (const entry of bundle[1].split(', ')) {
    const field = /^([a-z][a-zA-Z0-9]*)=([a-zA-Z0-9_-]+)$/u.exec(entry);
    if (!field || Object.hasOwn(state, field[1])) {
      throw new AndroidError('ANDROID_COMPANION_PROTOCOL', '设备实验组件回执字段无效。', 502);
    }
    state[field[1]] = field[2];
  }
  return state;
}

function describe(state) {
  const scenario = state.scenario ?? null;
  const flags = ['foreground', 'secure', 'surfaceReady', 'permissionGranted', 'permissionPending', 'permissionRequested'];
  const validFlag = (key) => ['true', 'false'].includes(state[key]);
  if (state.status !== 'ready' || !validFlag('assistantConnected') || (scenario !== null &&
      (!scenarios.has(scenario) || !flags.every(validFlag) || !/^\d+$/u.test(state.touchCount ?? '')))) {
    throw new AndroidError('ANDROID_COMPANION_PROTOCOL', '设备实验组件状态回执无效。', 502);
  }
  const bounds = ['left', 'top', 'right', 'bottom'];
  const gestureBounds = bounds.every((key) => /^\d+$/u.test(state[key] ?? ''))
    ? Object.fromEntries(bounds.map((key) => [key, Number(state[key])])) : null;
  return {
    scenario,
    packageName,
    activity,
    foreground: state.foreground === 'true',
    secure: state.secure === 'true',
    surfaceReady: state.surfaceReady === 'true',
    permissionGranted: state.permissionGranted === 'true',
    permissionPending: state.permissionPending === 'true',
    permissionRequested: state.permissionRequested === 'true',
    assistantConnected: state.assistantConnected === 'true',
    touchCount: Number(state.touchCount ?? 0),
    gestureBounds,
  };
}

function gestureExtras(args) {
  const { action, x, y, x1 = x, y1 = y, x2, y2, durationMs = 300 } = args ?? {};
  if (action !== 'tap' && action !== 'swipe') {
    throw new AndroidError('ANDROID_INVALID_ARGUMENT', '无障碍助手仅支持 tap 和 swipe。');
  }
  const coordinates = action === 'tap' ? { x1, y1 } : { x1, y1, x2, y2 };
  if (Object.values(coordinates).some((value) => !Number.isInteger(value) || value < 0 || value > 2147483647)) {
    throw new AndroidError('ANDROID_INVALID_ARGUMENT', '手势坐标必须为非负整数像素。');
  }
  if (action === 'swipe' && (!Number.isInteger(durationMs) || durationMs < 50 || durationMs > 1500 ||
      (x1 === x2 && y1 === y2))) {
    throw new AndroidError('ANDROID_INVALID_ARGUMENT', '滑动需要不同坐标和 50 至 1500 毫秒的时长。');
  }
  const fields = action === 'tap' ? coordinates : { ...coordinates, durationMs };
  return Object.entries(fields).flatMap(([field, value]) => ['--extra', `${field}:i:${value}`]);
}

export function createAndroidCompanion({ adb }) {
  async function requireInstalled(device, options) {
    const user = (await adb.shell(device.serial, ['am', 'get-current-user'], options)).trim();
    if (!/^\d+$/u.test(user)) {
      throw new AndroidError('ANDROID_COMPANION_USER_UNKNOWN', '无法确认设备当前 Android 用户。', 502);
    }
    try {
      const output = await adb.shell(device.serial, ['pm', 'path', '--user', user, packageName], options);
      if (/^package:\S+/mu.test(output)) return user;
    } catch (error) {
      if (error.code !== 'ANDROID_ADB_FAILED' || error.exitCode !== 1 || error.stderr?.trim()) throw error;
    }
    throw new AndroidError('ANDROID_COMPANION_REQUIRED', '请先在设备上安装 DSH Android Experiments APK。', 412);
  }

  async function call(device, options, user, method, extras = []) {
    const output = await adb.shell(device.serial,
      ['content', 'call', '--user', user, '--uri', bridge, '--method', method, ...extras], options);
    return parseBundle(output);
  }

  async function fixture(device, { scenario } = {}, { signal } = {}) {
    if (scenario !== 'exit' && !scenarios.has(scenario)) {
      throw new AndroidError('ANDROID_INVALID_ARGUMENT', 'Android 实验场景无效。');
    }
    const options = adbTarget(device, signal);
    const user = await requireInstalled(device, options);
    if (scenario === 'exit') {
      await adb.shell(device.serial, ['am', 'force-stop', '--user', user, packageName], options);
      return { scenario, packageName, exited: true };
    }

    const launch = await adb.shell(device.serial, ['am', 'start', '-W', '--user', user,
      '-f', '0x10008000', '-n', activity, '--es', 'scenario', scenario],
      { ...options, timeoutMs: 15000 });
    if (!/^Status: ok\s*$/mu.test(launch)) {
      throw new AndroidError('ANDROID_COMPANION_LAUNCH_FAILED', 'Android 未确认启动实验活动。', 502);
    }

    for (let attempt = 0; attempt < 5; attempt++) {
      if (attempt) {
        try {
          await delay(100, undefined, { signal });
        } catch (error) {
          if (error.name !== 'AbortError') throw error;
          throw new AndroidError('ANDROID_ABORTED', 'Android 操作已取消。', 499);
        }
      }
      const state = await call(device, options, user, 'status');
      if (state.status !== 'ready' || state.scenario !== scenario) continue;
      const observed = describe(state);
      const complete = scenario === 'secure' ? observed.secure : scenario === 'surface' ? observed.surfaceReady
        : observed.permissionRequested || observed.permissionGranted;
      if (complete || attempt === 4) return observed;
    }
    throw new AndroidError('ANDROID_COMPANION_UNOBSERVED', '未观察到所请求的 Android 实验状态。', 502);
  }

  async function input(device, args, { signal } = {}) {
    const extras = gestureExtras(args);
    const options = adbTarget(device, signal);
    const user = await requireInstalled(device, options);
    const { status } = await call(device, options, user, args.action, extras);
    if (status === 'completed') return { action: args.action, dispatched: true, completed: true };
    if (Object.hasOwn(inputErrors, status)) throw new AndroidError(...inputErrors[status]);
    throw new AndroidError('ANDROID_COMPANION_PROTOCOL', '设备实验组件手势回执无效。', 502);
  }

  async function inspect(device, { signal } = {}) {
    const options = adbTarget(device, signal);
    const user = await requireInstalled(device, options);
    return describe(await call(device, options, user, 'status'));
  }

  async function edit(device, { kind, text, expectedPackage }, { signal } = {}) {
    const needsText = ['unicode', 'replace'].includes(kind);
    if (!['unicode', 'replace', 'clear', 'submit'].includes(kind) || (needsText &&
        (typeof text !== 'string' || !text || Array.from(text).length > 512 || text.includes('\0')))) {
      throw new AndroidError('ANDROID_INVALID_ARGUMENT', '测试输入法需要 1 到 512 字符。');
    }
    const options = adbTarget(device, signal);
    const user = await requireInstalled(device, options);
    const extras = ['--extra', `target:s:${expectedPackage}`];
    if (needsText) extras.push('--extra', `data:s:${Buffer.from(text).toString('base64url')}`);
    const { status } = await call(device, options, user, kind, extras);
    if (status !== 'completed') throw new AndroidError('ANDROID_IME_UNAVAILABLE', '请选用新版 DSH Experiment IME 并聚焦目标应用中的可编辑控件。', 409);
    return { kind, channel: 'experiment-ime', dispatched: true };
  }

  return { fixture, input, inspect, edit };
}

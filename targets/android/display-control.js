import { AndroidError } from './adb.js';

const display = {
  autoRotate: ['system', 'accelerometer_rotation'], rotation: ['system', 'user_rotation'],
  fontScale: ['system', 'font_scale'], stayAwake: ['global', 'stay_on_while_plugged_in'],
  size: ['wm', 'size'], density: ['wm', 'density'],
};
const motion = {
  windowScale: ['global', 'window_animation_scale'], transitionScale: ['global', 'transition_animation_scale'],
  animatorScale: ['global', 'animator_duration_scale'],
};
const specs = { display, motion };
const invalid = () => { throw new AndroidError('INVALID_ARGUMENT', 'Android 显示或动画控制参数无效'); };

export function tools({ read, page, target, writable, integer, number, boolean, object }) {
  const actions = (domain, fields) => ({
    inspect: read(`screen.${domain}.inspect`, target),
    apply: page(`screen.${domain}.apply`, { ...writable, ...fields }, ['tabId', 'generation']),
    restore: page(`screen.${domain}.restore`, writable, ['tabId', 'generation']),
  });
  return {
    android_display_control: ['inspect 查看显示、系统栏和 Insets，apply 至少设置一项并保留原值，restore 恢复。rotation 为相对设备自然方向的度数并关闭自动旋转，stayAwake 仅插电时生效。改后重新截图。', actions('display', {
      autoRotate: boolean, rotation: { type: 'integer', enum: [0, 90, 180, 270] },
      fontScale: number(0.5, 3), stayAwake: boolean, density: integer(120, 960),
      size: object({ width: integer(320, 8192), height: integer(320, 8192) }, ['width', 'height']),
    })],
    android_motion_control: ['inspect 读取全局窗口、过渡与属性动画倍率，apply 至少修改一项，0 为关闭，restore 恢复首次修改前的原值。应用自定义动画时钟需应用调试接口。',
      actions('motion', Object.fromEntries(Object.keys(motion).map(key => [key, number(0, 10)])))],
  };
}

function requested(domain, args) {
  const values = {};
  const bounded = (n, low, high) => Number.isFinite(n) && n >= low && n <= high;
  for (const key of Object.keys(specs[domain])) {
    const value = args[key];
    if (value === undefined) continue;
    if (domain === 'motion') {
      if (!bounded(value, 0, 10)) invalid();
    } else if (key === 'size') {
      if (![value?.width, value?.height].every(n => Number.isInteger(n) && bounded(n, 320, 8192)) || value.width * value.height > 16_777_216) invalid();
      values.size = `${value.width}x${value.height}`;
      continue;
    } else if (key === 'density') {
      if (!Number.isInteger(value) || !bounded(value, 120, 960)) invalid();
    } else if (key === 'fontScale') {
      if (!bounded(value, 0.5, 3)) invalid();
    } else if (key === 'rotation') {
      if (![0, 90, 180, 270].includes(value) || args.autoRotate === true) invalid();
      values.autoRotate = '0';
      values.rotation = String(value / 90);
      continue;
    } else {
      if (typeof value !== 'boolean') invalid();
      values[key] = value ? key === 'stayAwake' ? '7' : '1' : '0';
      continue;
    }
    values[key] = String(value);
  }
  if (!Object.keys(values).length) invalid();
  return values;
}

async function currentUser(shell) {
  const user = (await shell(['am', 'get-current-user'])).trim();
  if (!/^\d{1,8}$/.test(user)) throw new AndroidError('ANDROID_SCREEN_UNAVAILABLE', '无法识别 Android 当前用户');
  return user;
}

async function get(shell, [ns, key], user) {
  if (ns === 'wm') {
    const text = await shell(['wm', key]);
    const pattern = key === 'density' ? '(\\d+)' : '(\\d+x\\d+)';
    const physical = text.match(new RegExp(`Physical ${key}:\\s*${pattern}\\s*$`, 'm'))?.[1];
    const value = text.match(new RegExp(`Override ${key}:\\s*${pattern}\\s*$`, 'm'))?.[1];
    if (physical && (value || !/override/i.test(text))) return { physical, value: value ?? null };
  } else {
    const raw = (await shell(['settings', '--user', user, 'get', ns, key])).trim();
    if (raw === 'null') return { value: null };
    if (/^\d{1,12}(?:\.\d{1,20})?(?:[Ee][+-]?\d{1,2})?$/.test(raw)) return { value: raw };
  }
  throw new AndroidError('ANDROID_SCREEN_UNAVAILABLE', `无法识别 ${key} 配置，未推断默认值`);
}

async function put(shell, [ns, key], user, value) {
  if (ns === 'wm') await shell(['wm', key, value ?? 'reset']);
  else await shell(['settings', '--user', user, value === null ? 'delete' : 'put', ns, key, ...(value === null ? [] : [value])]);
  const result = await get(shell, [ns, key], user);
  if (result.value !== value) throw new AndroidError('ANDROID_SCREEN_VERIFY', `${key} 设置回读不一致`, 409);
  return result;
}

// Only retain geometry, never arbitrary window titles or other dumpsys content.
function insets(text) {
  const displays = text.split(/(?=^\s*Display:\s*mDisplayId=\d+)/m);
  const block = displays.find(s => /^\s*Display:\s*mDisplayId=0\b/.test(s)) ?? (displays.length === 1 ? text : '');
  const rect = /(?:Rect\(|\[)(-?\d+),\s*(-?\d+)(?:\]\[|\s*-\s*)(-?\d+),\s*(-?\d+)[)\]]/;
  const bounds = str => str?.match(rect)?.slice(1).map(Number) ?? null;
  const frame = bounds(block.match(/mDisplayFrame=([^\n]+)/)?.[1]);
  const cutoutInsets = bounds(block.match(/(?:mDisplayCutout|mCutout)=.*?insets=([^\n]+)/i)?.[1]);
  const sources = [];
  for (const line of block.split('\n')) {
    const type = line.match(/(?:mType|type)=((?:ITYPE_)?(?:STATUS_?BARS?|NAVIGATION_?BARS?|DISPLAY_?CUTOUT|IME|SYSTEM_?GESTURES|CAPTION_?BAR))\b/i)?.[1];
    const box = bounds(line.match(/(?:mFrame|frame)=(.*)/)?.[1]);
    if (!type || !box) continue;
    const visible = line.match(/(?:mVisible|visible)=(true|false)/)?.[1];
    sources.push({ type, frame: box, visible: visible === undefined ? null : visible === 'true' });
    if (sources.length >= 32) break;
  }
  const safe = frame && cutoutInsets ? [frame[0] + cutoutInsets[0], frame[1] + cutoutInsets[1], frame[2] - cutoutInsets[2], frame[3] - cutoutInsets[3]] : null;
  const bars = sources.filter(source => /status|navigation|caption/i.test(source.type));
  const content = safe && bars.length && bars.every(source => source.visible !== null) ? [...safe] : null;
  if (content) for (const { visible, frame: [l, t, r, b] } of bars) {
    if (!visible) continue;
    if (l <= frame[0] && r >= frame[2]) {
      if (t <= frame[1]) content[1] = Math.max(content[1], b);
      if (b >= frame[3]) content[3] = Math.min(content[3], t);
    } else if (t <= frame[1] && b >= frame[3]) {
      if (l <= frame[0]) content[0] = Math.max(content[0], r);
      if (r >= frame[2]) content[2] = Math.min(content[2], l);
    }
  }
  return { source: 'dumpsys window displays', frame, cutoutInsets, cutoutSafeFrame: safe,
    estimatedContentFrame: content, sources, coverage: sources.length ? 'partial' : 'unavailable' };
}

function invalidate(tab, domain) {
  if (domain !== 'display') return;
  tab.video?.abort();
  tab.geometry = null;
  tab.shapes = [];
  tab.annotationRevision++;
}

async function restore(tab, shell, domain, saved) {
  const failed = [];
  const restored = {};
  for (const [key, value] of Object.entries(saved.values).reverse()) {
    try {
      restored[key] = await put(shell, specs[domain][key], saved.user, value);
      delete saved.values[key];
    } catch { failed.push(key); }
  }
  invalidate(tab, domain);
  if (failed.length) throw new AndroidError('ANDROID_SCREEN_RESTORE_FAILED', `恢复未完成，请检查连接和权限并重试 restore：${failed.join(', ')}`, 409);
  return restored;
}

export async function run(action, args, { tab, context, shell, signal, emit }) {
  const [, domain, mode] = /^screen\.(display|motion)\.(inspect|apply|restore)$/.exec(action) ?? [];
  if (!domain) invalid();
  const fields = specs[domain];
  const owner = context.actorSessionId ?? context.sessionId;
  const backups = tab.screenBackups ??= {};
  const backup = backups[domain];
  if (mode === 'inspect') {
    const user = await currentUser(shell);
    const settings = {};
    for (const [key, spec] of Object.entries(fields)) {
      try { settings[key] = await get(shell, spec, user); }
      catch (error) { signal?.throwIfAborted(); settings[key] = { unavailable: error.code ?? 'unknown' }; }
    }
    let windows;
    if (domain === 'display') {
      try { windows = insets(await shell(['dumpsys', 'window', 'displays'])); }
      catch (error) { signal?.throwIfAborted(); windows = { coverage: 'unavailable', code: error.code }; }
    }
    return { user, settings, windows, pendingRestore: Object.keys(backup?.values ?? {}) };
  }
  if (args.tabId !== tab.id || args.generation !== tab.generation) throw new AndroidError('GENERATION_MISMATCH', '显示控制需要当前标签与代次', 409);
  if (backup && backup.owner !== owner) throw new AndroidError('ANDROID_BUSY', '其他操作者有待恢复的设置', 409);
  if (mode === 'restore' && !backup) return { restored: {} };
  const user = await currentUser(shell);
  if (backup && user !== backup.user) throw new AndroidError('ANDROID_BUSY', '请切回原 Android 用户再恢复设置', 409);
  if (mode === 'restore') {
    const restored = await restore(tab, shell, domain, backup);
    delete backups[domain];
    emit?.(action, { restored });
    return { restored };
  }
  const values = requested(domain, args);
  const before = {};
  const applied = {};
  for (const key of Object.keys(values)) before[key] = (await get(shell, fields[key], user)).value;
  const saved = backups[domain] ??= { user, owner, values: {} };
  const rollback = { user, values: {} };
  const previous = { ...saved.values };
  invalidate(tab, domain);
  try {
    for (const [key, value] of Object.entries(values)) {
      if (!(key in saved.values)) saved.values[key] = before[key];
      rollback.values[key] = before[key];
      applied[key] = await put(shell, fields[key], user, value);
    }
  } catch (error) {
    await restore(tab, shell, domain, rollback);
    saved.values = previous;
    if (!Object.keys(previous).length) delete backups[domain];
    throw error;
  }
  emit?.(action, { applied });
  return { user, original: { ...saved.values }, applied, requiresNewCapture: domain === 'display' };
}

export async function cleanup({ tab, shell }) {
  const backups = tab.screenBackups;
  delete tab.screenBackups;
  if (!backups || !Object.keys(backups).length) return;
  const user = await currentUser(shell);
  const errors = [];
  for (const [domain, saved] of Object.entries(backups)) {
    try {
      if (saved.user !== user) throw new AndroidError('ANDROID_SCREEN_RESTORE_FAILED', 'Android 用户已变化，未跨用户恢复');
      await restore(tab, shell, domain, saved);
    } catch (error) { errors.push(error); }
  }
  if (errors.length) throw errors[0];
}

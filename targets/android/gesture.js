import { setTimeout as delay } from 'node:timers/promises'
import { AndroidError } from './adb.js'

export function tools({ read, page, integer, number, enumeration, array, object, string, target, writable, packageName, pixel, positivePixel, geometryVersion }) {
  const point = { x: pixel, y: pixel }
  const path = array(object(point, ['x', 'y']), 2, 128)
  const durationMs = integer(50, 5000)
  const common = { ...writable, expectedPackage: packageName, geometryVersion, frameWidth: positivePixel, frameHeight: positivePixel }
  const gesture = (kind, fields) => page(`gesture.${kind}`, { ...common, ...fields },
    ['expectedPackage', 'frameWidth', 'frameHeight', 'geometryVersion', ...Object.keys(fields)])
  const edit = (kind, fields = {}) => page(`gesture.${kind}`, { ...writable, expectedPackage: packageName, ...fields }, ['expectedPackage', ...Object.keys(fields)])
  const radius = integer(1, 16384)
  return {
    android_gesture: ['ADB 设备像素手势，须先读取当前画面尺寸与几何版本。sequence 用相对起点的 atMs，multi 同时播放各路径，pinch/rotate 指定中心与半径。派发后请独立验证。', {
      doubleTap: gesture('doubleTap', point),
      longPress: gesture('longPress', { ...point, durationMs: integer(500, 5000) }),
      drag: gesture('drag', { ...point, x2: pixel, y2: pixel, durationMs }),
      path: gesture('path', { points: path, durationMs }),
      multi: gesture('multi', { paths: array(path, 2, 5), durationMs }),
      pinch: gesture('pinch', { ...point, radius, endRadius: radius, durationMs }),
      rotate: gesture('rotate', { ...point, radius, degrees: number(-360, 360), durationMs }),
      sequence: gesture('sequence', { events: array(object({ ...point, phase: enumeration('down', 'move', 'up'), pointer: integer(0, 4), atMs: integer(0, 5000) }, ['x', 'y', 'phase', 'pointer', 'atMs']), 2, 512) }),
    }],
    android_ime: ['list 列出已启用输入法，select 切换，restore 恢复。聚焦后通过已选 DSH Experiment IME 输入 Unicode、替换或清空。submit 单独执行编辑器提交动作。', {
      list: read('gesture.list', target), select: page('gesture.select', { ...writable, imeId: string(512) }, ['imeId']),
      restore: page('gesture.restore', writable), unicode: edit('unicode', { text: string(512) }), replace: edit('replace', { text: string(512) }),
      clear: edit('clear'), submit: edit('submit'),
    }],
  }
}

function requireValid(condition) {
  if (!condition) throw new AndroidError('INVALID_ARGUMENT', '手势坐标、轨迹、时序或参数无效')
}

export function touchEvents(kind, args) {
  const { x, y, durationMs, degrees, radius, endRadius } = args
  if (kind === 'sequence') return args.events
  if (kind === 'doubleTap') return ['down', 'up', 'down', 'up'].map((phase, i) => ({ x, y, phase, atMs: i * 60, pointer: 0 }))
  requireValid(Number.isInteger(durationMs) && durationMs >= 50 && durationMs <= 5000)
  if (kind === 'longPress') {
    requireValid(durationMs >= 500)
    return [{ x, y, atMs: 0, phase: 'down', pointer: 0 }, { x, y, atMs: durationMs, phase: 'up', pointer: 0 }]
  }
  let paths
  if (kind === 'pinch' || kind === 'rotate') {
    requireValid(kind === 'rotate' ? degrees !== 0 : endRadius !== radius)
    const steps = Math.max(4, Math.ceil(durationMs / 20), Math.ceil(Math.abs(degrees ?? 0) / 10))
    paths = [-1, 1].map(sign => Array.from({ length: steps + 1 }, (_, i) => {
      const t = i / steps
      const r = sign * (radius + ((endRadius ?? radius) - radius) * t)
      const theta = (degrees ?? 0) * t * Math.PI / 180
      return { x: Math.round(x + r * Math.cos(theta)), y: Math.round(y + r * Math.sin(theta)) }
    }))
  } else if (kind === 'multi') paths = args.paths
  else if (kind === 'path') paths = [args.points]
  else requireValid(false)
  requireValid(Array.isArray(paths) && paths.length >= 1 && paths.length <= 5)
  return paths.flatMap((points, pointer) => {
    requireValid(Array.isArray(points) && points.length >= 2 && points.length <= 251)
    const last = points.length - 1
    const steps = Math.max(1, Math.ceil(durationMs / (20 * last)))
    const samples = points.flatMap((point, i) => i === last ? [point] : Array.from({ length: steps }, (_, j) => ({
      x: Math.round(point.x + (points[i + 1].x - point.x) * j / steps),
      y: Math.round(point.y + (points[i + 1].y - point.y) * j / steps),
    })))
    return [...samples.map(({ x, y }, i) => ({ x, y, pointer, atMs: Math.round(i * durationMs / (samples.length - 1)), phase: i === 0 ? 'down' : 'move' })),
      { ...points[last], pointer, atMs: durationMs, phase: 'up' }]
  }).sort((a, b) => a.atMs - b.atMs || (a.phase === 'up') - (b.phase === 'up'))
}

function validateEvents({ events, frameWidth, frameHeight }) {
  requireValid([frameWidth, frameHeight].every(n => Number.isInteger(n) && n > 0 && n <= 32768))
  requireValid(Array.isArray(events) && events.length >= 2 && events.length <= 1900)
  const active = new Set()
  let previous = 0
  for (const { x, y, phase, pointer, atMs } of events) {
    requireValid([x, y, pointer, atMs].every(Number.isInteger) && x >= 0 && y >= 0 && x < frameWidth && y < frameHeight &&
      pointer >= 0 && pointer < 5 && atMs >= previous && atMs <= 5000 && ['down', 'move', 'up'].includes(phase))
    requireValid(phase === 'down' ? !active.has(pointer) : active.has(pointer))
    if (phase === 'down') active.add(pointer)
    if (phase === 'up') active.delete(pointer)
    previous = atMs
  }
  requireValid(active.size === 0)
}

// scrcpy 5.2 TYPE_INJECT_TOUCH_EVENT. A socket write is not an Android input receipt.
export async function dispatchTouch(socket, args, signal) {
  validateEvents(args)
  const active = new Map()
  async function send(event) {
    const { x, y, pointer, phase } = event
    const packet = Buffer.alloc(32)
    packet[0] = 2
    packet[1] = { down: 0, up: 1, move: 2 }[phase]
    packet.writeBigUInt64BE(BigInt(pointer), 2)
    packet.writeInt32BE(x, 10)
    packet.writeInt32BE(y, 14)
    packet.writeUInt16BE(args.frameWidth, 18)
    packet.writeUInt16BE(args.frameHeight, 20)
    packet.writeUInt16BE(phase === 'up' ? 0 : 65535, 22)
    await new Promise((resolve, reject) => socket.write(packet, err => err ? reject(err) : resolve()))
    if (phase === 'up') active.delete(pointer)
    else active.set(pointer, event)
  }
  const start = performance.now()
  try {
    for (const event of args.events) {
      const remaining = start + event.atMs - performance.now()
      if (remaining > 0) await delay(remaining, undefined, { signal })
      signal.throwIfAborted()
      await send(event)
    }
    await delay(60, undefined, { signal })
    return { channel: 'scrcpy', dispatched: true, eventsSent: args.events.length, receipt: 'socket-write-only' }
  } finally {
    for (const event of active.values()) await send({ ...event, phase: 'up' }).catch(() => {})
  }
}

const component = /^[\w.]+\/[\w.$]+$/
async function imeState(shell) {
  const user = (await shell(['am', 'get-current-user'])).trim()
  if (!/^\d+$/.test(user)) throw new AndroidError('ANDROID_IME_UNAVAILABLE', '无法确认 Android 用户')
  const active = (await shell(['settings', '--user', user, 'get', 'secure', 'default_input_method'])).trim()
  // The secure setting is per-user on older Android releases too. Strip subtype IDs.
  const enabled = (await shell(['settings', '--user', user, 'get', 'secure', 'enabled_input_methods'])).trim()
    .split(':').map(value => value.split(';')[0]).filter(s => component.test(s))
  if (!enabled.length || !component.test(active)) throw new AndroidError('ANDROID_IME_UNAVAILABLE', '无法读取当前输入法或已启用列表')
  return { user, active, enabled, testIme: 'org.dsh.android.companion/.ExperimentIme' }
}

async function switchIme(kind, args, { tab, context, shell }) {
  const state = await imeState(shell)
  if (kind === 'list') return state
  const owner = context.actorSessionId ?? context.sessionId
  const previous = tab.imeBackup
  const restore = kind === 'restore'
  if (previous && (previous.owner !== owner || previous.user !== state.user || previous.generation !== tab.generation || previous.selected !== state.active)) {
    throw new AndroidError('ANDROID_IME_CONFLICT', '输入法已被其他操作者更改或属于其他目标，请检查当前配置', 409)
  }
  const selected = restore ? previous?.original : args.imeId
  if (!state.enabled.includes(selected) || !state.enabled.includes(state.active)) throw new AndroidError('ANDROID_IME_UNAVAILABLE', '需选择已启用的输入法且原输入法可恢复')
  if (selected === state.active) return { ...state, changed: false }
  tab.imeBackup = { user: state.user, generation: tab.generation, owner, original: previous?.original ?? state.active, selected }
  await shell(['ime', 'set', '--user', state.user, selected])
  const after = await imeState(shell)
  if (after.active !== selected || after.user !== state.user) {
    if (after.active === state.active) tab.imeBackup = previous
    throw new AndroidError('ANDROID_IME_UNVERIFIED', '未确认输入法切换，请检查设备设置')
  }
  if (selected === tab.imeBackup.original) delete tab.imeBackup
  return { ...after, changed: true, original: state.active }
}

export async function cleanup(tab, shell) {
  if (!tab.imeBackup) return
  try {
    await switchIme('restore', {}, { tab, shell, context: { actorSessionId: tab.imeBackup.owner } })
  } finally { delete tab.imeBackup }
}

export async function run(action, args, env) {
  const { tab, execute, signal } = env
  const kind = action.slice('gesture.'.length)
  if (['list', 'select', 'restore'].includes(kind)) return switchIme(kind, args, env)
  const { expectedPackage, frameWidth, frameHeight, geometryVersion } = args
  requireValid(typeof expectedPackage === 'string' && expectedPackage.length > 0)
  if (['unicode', 'replace', 'clear', 'submit'].includes(kind)) {
    return execute('input', { kind, text: args.text, expectedPackage }, signal)
  }
  if (!tab.geometry || geometryVersion !== tab.geometryVersion || frameWidth !== tab.geometry.width || frameHeight !== tab.geometry.height) {
    throw new AndroidError('ANDROID_FRAME_STALE', '请重新读取设备画面和几何版本', 409)
  }
  const common = { expectedPackage, frameWidth, frameHeight, frameRotation: tab.geometry.rotation }
  if (kind === 'drag') {
    const { x, y, x2, y2, durationMs } = args
    requireValid(x < frameWidth && x2 < frameWidth && y < frameHeight && y2 < frameHeight)
    const fresh = await execute('frame', {}, signal)
    if (fresh.width !== frameWidth || fresh.height !== frameHeight || fresh.rotation !== common.frameRotation) throw new AndroidError('ANDROID_FRAME_STALE', '请重新读取画面', 409)
    return execute('input', { ...common, kind: 'swipe', x, y, x2, y2, durationMs, dragAndDrop: true }, signal)
  }
  const events = touchEvents(kind, args)
  validateEvents({ ...common, events })
  return execute('input', { ...common, kind: 'touchSequence', events }, signal)
}

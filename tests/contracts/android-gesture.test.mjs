import test from 'node:test'
import assert from 'node:assert/strict'
import { dispatchTouch, run, cleanup, touchEvents } from '../../targets/android/gesture.js'
import { createAndroidCompanion } from '../../targets/android/companion.js'
import { createAndroidOperations } from '../../targets/android/operations.js'

const args = { expectedPackage: 'org.example', frameWidth: 400, frameHeight: 600, geometryVersion: 2, x: 80, y: 110, durationMs: 500 }
const tab = { geometryVersion: 2, geometry: { width: 400, height: 600, rotation: 0 } }
const first = { x: 5, y: 3, atMs: 0, pointer: 0, phase: 'down' }
const last = { ...first, atMs: 5, phase: 'up' }

test('gesture rejects stale geometry, off-screen points and malformed contact lifecycles before input', async () => {
  const env = { tab, execute: assert.fail }
  for (const events of [[first, first], [first, { ...last, x: 400 }], [first, { ...last, pointer: 1 }], [last, first], [first, { ...last, atMs: 5001 }]]) {
    await assert.rejects(run('gesture.sequence', { ...args, events }, env), { code: 'INVALID_ARGUMENT' })
  }
  await assert.rejects(run('gesture.doubleTap', { ...args, geometryVersion: 1 }, env), { code: 'ANDROID_FRAME_STALE' })
  await assert.rejects(run('gesture.pinch', { ...args, radius: 10, endRadius: 90 }, env), { code: 'INVALID_ARGUMENT' })
})

test('gesture compiles double tap, long press, native drag, paths, multi, pinch and rotate', async () => {
  const execute = (op, cmd) => op === 'frame' ? tab.geometry : cmd
  const invoke = (kind, extra) => run(`gesture.${kind}`, { ...args, ...extra }, { tab, execute })
  assert.deepEqual((await invoke('doubleTap')).events.map(e => e.phase), ['down', 'up', 'down', 'up'])
  assert.equal((await invoke('longPress')).events.at(-1).atMs, 500)
  assert.equal((await invoke('drag', { x2: 23, y2: 20 })).dragAndDrop, true)
  const points = [{ x: 3, y: 1 }, { x: 60, y: 20 }]
  assert.ok((await invoke('path', { points })).events.length > 3)
  for (const [name, extra] of [['multi', { paths: [points, points] }], ['pinch', { radius: 40, endRadius: 20 }], ['rotate', { radius: 40, degrees: 90 }]]) {
    const { events } = await invoke(name, extra)
    assert.deepEqual(events.slice(0, 2).map(e => e.phase), ['down', 'down'])
    assert.deepEqual(events.slice(-2).map(e => e.phase), ['up', 'up'])
    assert.equal(events.at(-1).atMs, 500)
  }
  assert.equal(touchEvents('rotate', { ...args, radius: 40, degrees: 90 }).at(-1).y, 150)
})

test('scrcpy sends big-endian packets and releases active pointers on cancellation', async () => {
  const controller = new AbortController()
  const packets = []
  const socket = { write(packet, callback) { packets.push(packet); callback(); controller.abort() } }
  await assert.rejects(dispatchTouch(socket, { ...args, events: [first, last] }, controller.signal), { name: 'AbortError' })
  assert.deepEqual(packets.map(p => [p.length, p[0], p[1], p.readUInt16BE(18), p.readUInt16BE(22)]), [[32, 2, 0, 400, 65535], [32, 2, 1, 400, 0]])
})

test('IME selection restores first value, retains user changes and rejects unauthorized selections', async () => {
  let active = 'org.example/.Keyboard'
  const original = active
  const imeId = 'org.dsh.android.companion/.ExperimentIme'
  const shell = async tokens => {
    if (tokens[0] === 'am') return '10'
    if (tokens[0] === 'settings') return tokens.at(-1) === 'enabled_input_methods' ? `${original};1234:${imeId}` : active
    assert.deepEqual(tokens.slice(0, 4), ['ime', 'set', '--user', '10'])
    active = tokens.at(-1)
  }
  const env = { shell, tab: { generation: 4 }, context: { actorSessionId: 'a' } }
  await assert.rejects(run('gesture.select', { imeId: 'other/.Ime' }, env), { code: 'ANDROID_IME_UNAVAILABLE' })
  await run('gesture.select', { imeId }, env)
  assert.equal(active, imeId)
  await cleanup(env.tab, shell)
  assert.equal(active, original)
  await run('gesture.select', { imeId }, env)
  active = original
  await assert.rejects(run('gesture.restore', {}, env), { code: 'ANDROID_IME_CONFLICT' })
  assert.equal(active, original)
})

test('IME shell bridge encodes Unicode and keeps submit separate from text', async () => {
  const calls = []
  const adb = { async shell(serial, tokens, opts) {
    assert.equal(opts.transportId, '12')
    if (tokens[0] === 'am') return '0'
    if (tokens[0] === 'pm') return 'package:/data/app/base.apk'
    calls.push(tokens)
    return 'Result: Bundle[{status=completed}]'
  } }
  const companion = createAndroidCompanion({ adb })
  const device = { serial: 'emulator-1234', transportId: '12' }
  const text = '测试🙂 %s\n'
  const execute = (op, cmd) => companion.edit(device, cmd)
  for (const kind of ['replace', 'unicode', 'clear', 'submit']) {
    await run(`gesture.${kind}`, { ...args, text }, { tab, execute })
    const tokens = calls.at(-1)
    assert.equal(tokens[tokens.indexOf('--method') + 1], kind)
    assert.ok(!tokens.join(' ').includes(text))
    if (kind === 'replace' || kind === 'unicode') assert.equal(Buffer.from(tokens.at(-1).slice(7), 'base64url').toString(), text)
    else assert.equal(tokens.at(-1), 'target:s:org.example')
  }
  const ops = createAndroidOperations({ adb: { async shell() { return '' } }, companion })
  await assert.rejects(ops.execute(device, 'input', { ...args, kind: 'replace', text }), { code: 'ANDROID_FOREGROUND_MISMATCH' })
  assert.equal(calls.length, 4)
})

import assert from 'node:assert/strict'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { inflateSync } from 'node:zlib'
import { createAndroidOperations } from '../../targets/android/operations.js'

const device = { serial: '127.0.0.1:7555', transportId: '17', physicalId: 'emulator-1' }
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9ioAAAAASUVORK5CYII=', 'base64')

test('local preview preserves RGBA, falls back on truncated data and keeps evidence on PNG', async () => {
  const raw = Buffer.from('01000000020000000100000001000000ff0000ff0000ffff', 'hex')
  const calls = []
  const ops = createAndroidOperations({ adb: {
    shell: async () => 'Display: mDisplayId=0\n mRotation=ROTATION_90',
    run: async args => {
      calls.push(args.at(-1))
      return args.at(-1) === '-p' ? png : calls.length === 1 ? raw : raw.subarray(0, -4)
    },
  } })
  const frame = await ops.execute(device, 'frame', { preview: true })
  assert.deepEqual([frame.width, frame.height, frame.rotation], [1, 2, 1])
  assert.deepEqual(inflateSync(frame.png.subarray(41, -16)), Buffer.from('00ff0000ff000000ffff', 'hex'))
  for (const preview of [false, true, true]) assert.equal((await ops.execute(device, 'frame', { preview })).png, png)
  assert.deepEqual(calls, ['screencap', '-p', 'screencap', '-p', '-p'])
})

function mockOperations() {
  const calls = []
  const state = {
    focused: 'org.example/.Details', flags: 'KEEP_SCREEN_ON SECURE', dark: false, reverse: null,
    global: new Map([['http_proxy', 'proxy.example:3128']]),
    xml: '<?xml version="1.0"?><hierarchy rotation="2"><node class="android.widget.FrameLayout" bounds="[0,0][500,800]"><node class="android.widget.EditText" resource-id="org.example:id/query" text="A &amp; B" bounds="[1,2][10,20]" enabled="true" focused="true" ' + 'pass' + 'word="false" /></node></hierarchy>',
  }
  const adb = {
    async shell(serial, command, options) {
      assert.equal(serial, device.serial)
      assert.equal(options.transportId, device.transportId)
      calls.push(command)
      const action = command.slice(0, 3).join(' ')
      if (action === 'dumpsys activity activities') return `topResumedActivity=ActivityRecord{be u0 ${state.focused} t9}`
      if (action === 'dumpsys activity top') return `ACTIVITY ${state.focused} 123 pid=723`
      if (action === 'dumpsys window windows') return `Window #0 Window{aa u0 ${state.focused}}:\n    mAttrs={\n      fl=${state.flags}\n    }\n mCurrentFocus=Window{aa u0 ${state.focused}}`
      if (action === 'dumpsys window displays') return 'Display: mDisplayId=0 (organized)\n  mRotation=ROTATION_180'
      if (action === 'dumpsys uimode') return `mCurUiMode=${state.dark ? '0x21' : '0x11'}`
      if (action === 'cmd uimode night') { state.dark = command[3] === 'yes'; return '' }
      if (action === 'cmd package resolve-activity') return 'org.example/.Home'
      if (action === 'cmd package query-activities') {
        if (command.includes('android.intent.action.GET_CONTENT')) return [true, false].map((exported, i) =>
          `Activity #${i}:\n  ActivityInfo:\n    name=org.example.Picker${i}\n    packageName=org.example\n    enabled=true exported=${exported}`).join('\n')
        return command.includes('android.intent.action.MAIN') ? 'org.example/.Home'
          : 'Activity #0:\n  ActivityInfo:\n    name=org.example.Home\n    packageName=org.example\n    enabled=true exported=true'
      }
      if (action === 'dumpsys package org.example') return '  ef org.example/.Home filter bf\n   Action: "android.intent.action.VIEW"\n   Category: "android.intent.category.BROWSABLE"\n   Scheme: "sample"\n   Authority: "items": -1\n   Path: "PatternMatcher{LITERAL: /featured}"'
      if (action === 'wm size') return 'Physical size: 500x800'
      if (command[0] === 'cat') return state.xml
      if (action === 'settings list global') return [...state.global].map(pair => pair.join('=')).join('\n')
      if (action === 'settings put global') { state.global.set(command[3], command[4]); return '' }
      if (action === 'settings delete global') { state.global.delete(command[3]); return '' }
      if (action === 'am start -W') return 'Status: ok\n'
      if (action === 'pm list packages') return command[3] === '-3' ? 'package:org.example' : ''
      if (action === 'pm clear org.example') return 'Success\n'
      if (action === 'ls -d /sdcard/Download') return '/sdcard/Download\n'
      if (command[0] === 'sh' && command[1] === '-c') return state.uploadConflict ? 'staged\n' : 'moved\n'
      if (command[0] === 'logcat') return '12-01 11:20:01.113 723 724 I Tag: first\n12-01 11:20:01.114 789 789 I Tag: other\n12-01 11:20:01.115 723 724 I Tag: last'
      return ''
    },
    async run(command) {
      assert.deepEqual(command.slice(0, 2), ['-t', device.transportId])
      const args = command.slice(2)
      calls.push(args)
      if (args[0] === 'exec-out') return png
      if (args[1] === '--list') return Buffer.from(state.reverse ? `UsbFfs tcp:8888 ${state.reverse}\n` : '')
      if (args[1] === '--no-rebind') state.reverse = args[3]
      if (args[1] === '--remove') state.reverse = null
      if (['install', 'uninstall'].includes(args[0])) return Buffer.from('Success\n')
      return Buffer.alloc(0)
    },
  }
  const operations = createAndroidOperations({ adb, checkProxy: async () => true })
  return { execute: (action, args) => operations.execute(device, action, args), operations, calls, state }
}

test('frame and native hierarchy preserve real dimensions, rotation, and evidence', async () => {
  const { execute, state } = mockOperations()
  const frame = await execute('frame')
  assert.deepEqual(frame.png, png)
  assert.deepEqual([frame.width, frame.height, frame.rotation], [1, 1, 2])
  assert.ok(frame.latencyMs >= 0 && Number.isFinite(Date.parse(frame.capturedAt)))
  const tree = await execute('tree')
  assert.equal(tree.secure, true)
  assert.equal(tree.permission, false)
  assert.equal(tree.selfDrawn, null)
  assert.deepEqual([tree.width, tree.height, tree.rotation, tree.frameWidth, tree.frameHeight, tree.frameRotation], [500, 800, 2, 1, 1, 2])
  const [root, query] = tree.nodes
  assert.equal(query.parentId, root.id)
  assert.equal(query.depth, 1)
  assert.equal(query.text, 'A & B')
  assert.equal(query.isPassword, false)
  assert.equal(query.focused, true)
  assert.deepEqual(query.bounds, [1, 2, 10, 20])
  assert.equal(query.locator, "//*[@resource-id='org.example:id/query']")
  state.xml = '<hierarchy rotation="0"></hierarchy>'
  state.focused = 'com.android.permissioncontroller/.permission.ui.GrantPermissionsActivity'
  state.flags = '0x0'
  const empty = await execute('tree')
  assert.deepEqual(empty.nodes, [])
  assert.equal(empty.availability, 'empty')
  assert.equal(empty.permission, true)
  assert.equal(empty.secure, false)
  assert.equal(empty.selfDrawn, null)
})

test('routes come from foreground, launcher and exported resolver evidence', async () => {
  const { execute, calls } = mockOperations()
  const result = await execute('routes')
  assert.deepEqual(result.routes.map(route => route.value), ['org.example/org.example.Details', 'org.example/org.example.Home', 'org.example/org.example.Picker0', 'sample://items/featured'])
  await assert.rejects(execute('navigate', { kind: 'activity', value: 'org.other/.Home' }), { code: 'ANDROID_FOREGROUND_MISMATCH' })
  await assert.rejects(execute('navigate', { kind: 'deeplink', value: 'intent://items' }), { code: 'ANDROID_INVALID_ARGUMENT' })
  assert.equal(calls.some(call => call[0] === 'am'), false)
  const opened = await execute('navigate', { kind: 'deeplink', value: 'sample://items/featured', package: 'org.example' })
  assert.equal(opened.expectedPackage, 'org.example')
  assert.ok(calls.some(call => call.join(' ').endsWith('-p org.example')))
  assert.ok(calls.some(call => call.join(' ').startsWith('am start -W') && call.at(-1) === 'org.example/org.example.Home'))
})

test('input, package expectations, protected packages and native priority limits fail closed', async () => {
  const { execute, operations, calls } = mockOperations()
  await assert.rejects(execute('input', { kind: 'text', text: '中文' }), { code: 'ANDROID_INVALID_ARGUMENT' })
  await assert.rejects(execute('input', { kind: 'key', key: 99 }), { code: 'ANDROID_INVALID_ARGUMENT' })
  await assert.rejects(operations.execute({ serial: device.serial }, 'input', { kind: 'key', key: 'BACK' }), { code: 'ANDROID_TRANSPORT_REQUIRED' })
  await assert.rejects(execute('input', { kind: 'tap', x: 2, y: 3, expectedRotation: 0 }), { code: 'ANDROID_FRAME_STALE' })
  await assert.rejects(execute('input', { kind: 'tap', x: 2, y: 3, expectedRotation: 2, frameRotation: 0 }), { code: 'ANDROID_FRAME_STALE' })
  await assert.rejects(execute('input', { kind: 'key', key: 'BACK', expectedPackage: 'org.other' }), { code: 'ANDROID_FOREGROUND_MISMATCH' })
  await assert.rejects(execute('app', { operation: 'uninstall', package: 'com.android.systemui' }), { code: 'ANDROID_PROTECTED_PACKAGE' })
  await assert.rejects(execute('app', { operation: 'clear', package: 'org.other' }), { code: 'ANDROID_PROTECTED_PACKAGE' })
  await assert.rejects(execute('app', { operation: 'stop', package: 'org.other' }), { code: 'ANDROID_FOREGROUND_MISMATCH' })
  assert.equal(calls.some(call => ['input', 'uninstall'].includes(call[0]) || call[1] === 'clear' || call[1] === 'force-stop'), false)
  await execute('input', { kind: 'text', text: "one two's" })
  assert.deepEqual(calls.at(-1), ['input', 'text', "one%stwo's"])
  await execute('input', { kind: 'key', key: 'KEYCODE_BACK' })
  assert.deepEqual(calls.at(-1), ['input', 'keyevent', '4'])
  await execute('input', { kind: 'tap', x: 2, y: 3, expectedRotation: 2, frameRotation: 2, expectedPackage: 'org.example' })
  assert.deepEqual(calls.at(-1), ['input', 'tap', '2', '3'])
  const log = await execute('logcat', { limit: 1 })
  assert.equal(log.pid, 723)
  assert.equal(log.entries.length, 1)
  assert.equal(log.entries[0].message, 'last')
  assert.equal(log.truncated, true)
  assert.notEqual(log.completeHistory, true)
  assert.ok(calls.at(-1).includes('--pid=723'))
})

test('proxy retains previous setting and only releases a reverse it owns', async () => {
  const { execute, state, calls } = mockOperations()
  state.reverse = 'tcp:9000'
  await assert.rejects(execute('proxy', { enabled: true }), { code: 'ANDROID_PROXY_REVERSE_IN_USE' })
  assert.equal(state.reverse, 'tcp:9000')
  assert.equal((await execute('cleanup')).restored, false)
  assert.equal(calls.some(call => call[1] === '--remove'), false)
  state.reverse = null
  assert.equal((await execute('proxy', { enabled: true })).proxyOn, true)
  assert.equal(state.global.get('http_proxy'), '127.0.0.1:8888')
  assert.equal((await execute('status')).proxyOn, true)
  assert.equal((await execute('cleanup')).restored, true)
  assert.equal(state.global.get('http_proxy'), 'proxy.example:3128')
  assert.equal(state.reverse, null)
  assert.equal((await execute('theme', { enabled: true })).darkTheme, true)
})

test('APK and files follow distinct dispatch paths and stage cleanup', async () => {
  const { execute, state, calls } = mockOperations()
  const dir = await mkdtemp(join(tmpdir(), 'android-operations-test-'))
  try {
    const path = join(dir, 'upload.apk')
    await writeFile(path, 'staged upload')
    await assert.rejects(execute('upload', { path, name: '../file' }), { code: 'ANDROID_INVALID_ARGUMENT' })
    assert.equal(calls.length, 0)
    assert.equal((await execute('upload', { path, name: 'example.apk' })).installed, true)
    assert.deepEqual(calls.at(-1), ['install', path])
    const pushed = await execute('upload', { path, name: 'project data.txt' })
    assert.equal(pushed.destination, '/sdcard/Download/project data.txt')
    assert.equal(pushed.bytes, 13)
    const [, source, staged] = calls.find(call => call[0] === 'push')
    assert.equal(source, path)
    assert.match(staged, /^\/sdcard\/Download\/\.dsh-upload-/)
    assert.deepEqual(calls.at(-1), ['rm', '-f', staged])
    state.uploadConflict = true
    await assert.rejects(execute('upload', { path, name: 'project data.txt' }), { code: 'ANDROID_UPLOAD_DESTINATION_EXISTS' })
    assert.deepEqual(calls.at(-1).slice(0, 2), ['rm', '-f'])
  } finally {
    await rm(dir, { recursive: true, force: true })
  }
})

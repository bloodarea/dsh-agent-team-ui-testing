import { randomUUID } from 'node:crypto'
import { lstat } from 'node:fs/promises'
import { isAbsolute } from 'node:path'
import { performance } from 'node:perf_hooks'
import { AndroidError } from './adb.js'
import { previewPng } from './preview.js'
import { openTouch } from './scrcpy.js'
import { dispatchTouch } from './gesture.js'
import {
  componentOf, componentsIn, displayDimensions, displaySize, foregroundEvidence, nativeRotation,
  packagePattern, parseNativeTree, readLogEntries,
} from './operation-evidence.js'
import { createProxyOperations, probeProxyListener } from './operation-proxy.js'

const maximumArtifactBytes = 64 * 1024 * 1024
const maximumTreeNodes = 5000
const requiresTransport = new Set(['input', 'navigate', 'app', 'theme', 'upload', 'fixture', 'proxy', 'cleanup'])
const criticalPackages = new Set(['android', 'com.android.shell', 'com.android.systemui', 'com.android.phone'])
const keyCodes = new Map(Object.entries({
  HOME: 3, BACK: 4, DPAD_UP: 19, DPAD_DOWN: 20, DPAD_LEFT: 21, DPAD_RIGHT: 22,
  DPAD_CENTER: 23, VOLUME_UP: 24, VOLUME_DOWN: 25, POWER: 26, TAB: 61,
  ENTER: 66, DEL: 67, MENU: 82, ESCAPE: 111, APP_SWITCH: 187,
}))

function fail(code, message) {
  return new AndroidError(code, message, code === 'ANDROID_INVALID_ARGUMENT' ? 400 : 409)
}

function invalid(message) {
  return fail('ANDROID_INVALID_ARGUMENT', message)
}

function integer(value, min, max, name) {
  if (!Number.isSafeInteger(value) || value < min || value > max) throw invalid(`${name} must be an integer between ${min} and ${max}`)
  return String(value)
}

function validatePackage(value) {
  if (typeof value !== 'string' || value.length > 255 || !packagePattern.test(value)) throw invalid('A valid expected Android package is required')
  return value
}

function checkCommand(output, code) {
  if (/^\s*(?:Error(?:\b|:)|Security exception:|Exception occurred|Failure(?:\[|\b)|java\.[\w.]+Exception:)/im.test(output)) {
    throw fail(code, 'Android rejected the requested operation')
  }
  return output
}

function validateRoute(value) {
  if (typeof value !== 'string' || value.length > 2048 || /[\p{Cc}\p{Cf} ]/u.test(value)) throw invalid('A valid Android deep link is required')
  let parsed
  try { parsed = new URL(value) } catch { throw invalid('A valid Android deep link is required') }
  if (!/^[A-Za-z][A-Za-z0-9+.-]*:\/\//.test(value) || !parsed.hostname || parsed.username || parsed.password ||
      /^(?:about|adb|android-app|blob|content|data|file|ftp|intent|javascript|market|package|ws|wss):$/i.test(parsed.protocol)) {
    throw invalid('Use an HTTP(S) or application deep link with an explicit host')
  }
  return value
}

function launchableComponents(result, packageName) {
  return componentsIn(result).filter(route => route.package === packageName)
}

function hasExportedResolver(result, packageName) {
  return result.split(/(?=^\s*Activity #\d+:)/m).some(activity =>
    activity.split(/\r?\n/).some(line => line.trim() === `packageName=${packageName}`) &&
    /\bexported=true\b/.test(activity))
}

function getManifestCandidates(report) {
  // `dumpsys package` exposes filters but does not attach an export guarantee.
  // Build only exact host/path candidates and query the actual resolver separately.
  const result = new Set()
  for (const filter of report.split(/(?=^\s*[\da-f]+\s+\S+\/\S+\s+filter\s+[\da-f]+)/m)) {
    if (!filter.includes('"android.intent.action.VIEW"') || !filter.includes('"android.intent.category.BROWSABLE"')) continue
    const schemes = Array.from(filter.matchAll(/^[ \t]*Scheme: "([a-zA-Z][\w+.-]*)"\s*$/gm), match => match[1])
    const hosts = Array.from(filter.matchAll(/^[ \t]*Authority: "([\w.-]+)":\s*(-1|[0-9]+)\s*$/gm), match => match[2] === '-1' ? match[1] : `${match[1]}:${match[2]}`)
    const paths = [...filter.matchAll(/^[ \t]*Path: "PatternMatcher\{LITERAL: (\/[^\s"}]+|\/)\}"\s*$/gm)].map(match => match[1])
    if (!paths.length && /(?:^|\n)\s*(?:Path|SchemeSpecificPart):/.test(filter)) continue
    for (const scheme of schemes.slice(0, 12)) {
      for (const host of hosts.slice(0, 12)) {
        for (const path of (paths.length ? paths.slice(0, 12) : [''])) {
          try { result.add(validateRoute(`${scheme}://${host}${path}`)) } catch { /* Unsupported intent URI */ }
          if (result.size === 12) return result
        }
      }
    }
  }
  return result
}

export function createAndroidOperations({ adb, companion, checkProxy = probeProxyListener }) {
  const observed = new Map()
  const proxyWork = new Map()
  const captureByDevice = new Map()
  const deviceKey = device => `${device.physicalId || device.serial}:${device.transportId ?? ''}`
  const shell = (device, command, options = {}) => adb.shell(device.serial, command, { ...options, transportId: device.transportId ?? undefined })
  const raw = (device, command, options = {}) => adb.run([
    ...(device.transportId == null ? ['-s', device.serial] : ['-t', String(device.transportId)]), ...command,
  ], options)
  const proxy = createProxyOperations({ raw, shell, fail, checkProxy })

  async function optionalShell(device, command, options) {
    try { return await shell(device, command, options) } catch {
      options.signal?.throwIfAborted()
      return ''
    }
  }

  function remember(device, route) {
    if (!route) return
    const key = deviceKey(device)
    if (observed.has(key)) {
      const byComponent = observed.get(key)
      byComponent.delete(route.value)
      byComponent.set(route.value, route)
      if (byComponent.size > 64) byComponent.delete(byComponent.keys().next().value)
    } else {
      observed.set(key, new Map([[route.value, route]]))
      if (observed.size > 32) observed.delete(observed.keys().next().value)
    }
  }

  async function foreground(device, options) {
    const [activityDump, windowDump] = await Promise.all([
      shell(device, ['dumpsys', 'activity', 'activities'], options),
      optionalShell(device, ['dumpsys', 'window', 'windows'], options),
    ])
    const result = foregroundEvidence(activityDump, windowDump)
    remember(device, componentOf(result.component))
    return result
  }

  async function getPid(device, current, options) {
    if (!current.package) return null
    const report = await optionalShell(device, ['dumpsys', 'activity', 'top'], options)
    for (const row of report.matchAll(/^\s*ACTIVITY\s+(\S+)\s+[^\r\n]*?\bpid=(\d+)\b/gm)) {
      if (componentOf(row[1])?.value === current.component) return Number(row[2]) || null
    }
    const rawPid = (await optionalShell(device, ['pidof', current.package], options)).trim()
    return /^[1-9]\d*$/.test(rawPid) ? Number(rawPid) : null
  }

  async function observeDisplayRotation(device, options) {
    const displayDump = await optionalShell(device, ['dumpsys', 'window', 'displays'], { ...options, maxBytes: 512 * 1024, timeoutMs: 1500 })
    const builtinDisplay = displayDump.split(/(?=^\s*Display: mDisplayId=)/m).find(part => /^\s*Display: mDisplayId=0\b/.test(part))
    const angle = /\b(?:mRotation|mDisplayRotation|rotation)\s*=\s*(?:ROTATION_)?(270|180|90|[0-3])\b/.exec(builtinDisplay || '')?.[1]
    return angle === undefined ? null : Number(angle) > 3 ? Number(angle) / 90 : Number(angle)
  }

  const fallbackUntil = new Map()
  async function preview(device, options) {
    const id = deviceKey(device)
    if (/^(?:emulator-\d+|(?:127\.0\.0\.1|\[::1\]):\d+)$/.test(device.serial) && !(fallbackUntil.get(id) > Date.now())) {
      try {
        const pixels = await raw(device, ['exec-out', 'screencap'], { ...options, maxBytes: 16777232, timeoutMs: 2500 })
        const png = await previewPng(pixels)
        if (png) return png
      } catch { options.signal?.throwIfAborted() }
      fallbackUntil.set(id, Date.now() + 60000)
      if (fallbackUntil.size > 32) fallbackUntil.delete(fallbackUntil.keys().next().value)
    }
    return raw(device, ['exec-out', 'screencap', '-p'], options)
  }

  async function frame(device, args, options) {
    const start = performance.now()
    const settings = { ...options, maxBytes: maximumArtifactBytes, timeoutMs: 12000 }
    const image = (args.preview ? preview(device, settings) : raw(device, ['exec-out', 'screencap', '-p'], settings)).then(png => ({
      png, latencyMs: Math.round((performance.now() - start) * 10) / 10, capturedAt: new Date().toISOString(),
    }))
    const [{ png, latencyMs, capturedAt }, rotation, identity] = await Promise.all([image, observeDisplayRotation(device, options),
      args.withIdentity ? foreground(device, options).catch(() => null) : null])
    const dimensions = displayDimensions(png)
    if (!dimensions) {
      const current = await foreground(device, options)
      if (current.secure === true) throw fail('ANDROID_CAPTURE_SECURE', 'FLAG_SECURE 阻止了设备画面采集', 409)
      throw fail('ANDROID_CAPTURE_INVALID', 'ADB did not return a complete Android PNG')
    }
    captureByDevice.set(deviceKey(device), { ...dimensions, rotation })
    if (captureByDevice.size > 32) captureByDevice.delete(captureByDevice.keys().next().value)
    return { png, ...dimensions, rotation, latencyMs, capturedAt, ...(args.withIdentity ? {
      package: identity?.package ?? null, activity: identity?.activity ?? null, windowId: identity?.windowId ?? null } : {}) }
  }

  async function tree(device, _args, options) {
    const dumpPath = `/data/local/tmp/dsh-hierarchy-${randomUUID()}.xml`
    const start = performance.now()
    const before = await foreground(device, options)
    let xml = ''
    let dumpFailed = false
    try {
      const report = await shell(device, ['uiautomator', 'dump', dumpPath], { ...options, timeoutMs: 15000 })
      if (/^\s*(?:ERROR|Exception)/im.test(report)) dumpFailed = true
      else xml = await shell(device, ['cat', dumpPath], { ...options, maxBytes: 8 * 1024 * 1024 })
    } catch {
      options.signal?.throwIfAborted()
      dumpFailed = true
    } finally {
      try { await shell(device, ['rm', '-f', dumpPath], { timeoutMs: 3000 }) } catch { /* Device departed during collection */ }
    }
    const [current, sizeReport] = await Promise.all([
      foreground(device, options), optionalShell(device, ['wm', 'size'], options),
    ])
    const decoded = dumpFailed ? null : parseNativeTree(xml)
    const nodes = decoded?.slice(0, maximumTreeNodes) ?? []
    const truncated = (decoded?.length ?? 0) > nodes.length
    const foregroundChanged = before.component !== current.component || before.windowId !== current.windowId
    const rotation = nativeRotation(xml)
    const dimensions = displaySize(sizeReport, rotation)
    const surfaceMarker = current.package === 'org.dsh.android.companion' && nodes.some(node =>
      node.resourceId === 'org.dsh.android.companion:id/experiment_title' && node.text === 'SurfaceView experiment')
    const surfaceNode = nodes.some(node => /(?:^|\.)(?:SurfaceView|GLSurfaceView)$/.test(node.type))
    const evidence = []
    if (current.secure === true) evidence.push('focused-window-flag-secure')
    if (current.permission === true) evidence.push('focused-permission-controller-grant-activity')
    if (surfaceMarker) evidence.push('companion-surface-fixture-title')
    if (surfaceNode) evidence.push('native-surface-view-node')
    if (dumpFailed) evidence.push('uiautomator-dump-failed')
    else if (!decoded) evidence.push('uiautomator-output-invalid')
    else if (!nodes.length) evidence.push('uiautomator-returned-empty-hierarchy')
    if (truncated) evidence.push('native-tree-response-node-limit')
    if (foregroundChanged) evidence.push('foreground-changed-during-native-tree-sample')
    const lastFrameSize = captureByDevice.get(deviceKey(device))
    return {
      nodes, ...dimensions, rotation, frameWidth: lastFrameSize?.width ?? null, frameHeight: lastFrameSize?.height ?? null,
      frameRotation: lastFrameSize?.rotation ?? null,
      availability: nodes.length ? (truncated || foregroundChanged ? 'partial' : 'available') : decoded ? 'empty' : 'unavailable',
      observedNodeCount: decoded?.length ?? null, truncated,
      latencyMs: Math.round((performance.now() - start) * 10) / 10, sampledAt: new Date().toISOString(),
      windowId: current.windowId, package: current.package, activity: current.activity, secure: current.secure, permission: current.permission,
      selfDrawn: surfaceMarker ? true : null, evidence,
    }
  }

  async function darkMode(device, options) {
    const report = await optionalShell(device, ['dumpsys', 'uimode'], options)
    const flag = /\bmCurUiMode=(0x[0-9a-f]+|\d+)/i.exec(report)?.[1]
    if (flag !== undefined) {
      const mode = Number(flag) & 0x30
      if (mode === 0x20 || mode === 0x10) return mode === 0x20
    }
    const fallback = (await optionalShell(device, ['cmd', 'uimode', 'night'], options)).trim()
    if (/\b(?:mode|night):\s*(yes|no)$/i.test(fallback)) return /yes$/i.test(fallback)
    return null
  }

  async function networkStatus(device, _args, options) {
    const [routes, proxyState] = await Promise.all([
      optionalShell(device, ['ip', 'route', 'show', 'default'], options),
      proxy.status(device, options).catch(() => null),
    ])
    options.signal?.throwIfAborted()
    const interfaces = [...new Set(Array.from(routes.matchAll(/^default\b[^\r\n]*\bdev\s+([\w.-]+)/gm), row => row[1]))]
    return { defaultRouteObserved: interfaces.length > 0 ? true : null, interfaces, proxyOn: proxyState?.proxyOn ?? null, proxy: proxyState }
  }

  async function status(device, _args, options) {
    const current = await foreground(device, options)
    const companionState = current.package === 'org.dsh.android.companion' && companion?.inspect
      ? companion.inspect(device, options).catch(() => null) : null
    const [pid, darkTheme, network, observedFixture] = await Promise.all([
      getPid(device, current, options), darkMode(device, options), networkStatus(device, {}, options),
      companionState,
    ])
    options.signal?.throwIfAborted()
    const selfDrawn = observedFixture?.foreground && observedFixture.scenario === 'surface' && observedFixture.surfaceReady ? true : null
    return { ...current, pid, darkTheme, proxyOn: network.proxyOn, proxy: network.proxy, selfDrawn, network }
  }

  async function routeQuery(device, type, intent, options) {
    return optionalShell(device, ['cmd', 'package', type, '--brief', '--components', ...intent], options)
  }

  async function routes(device, _args, options) {
    const current = await foreground(device, options)
    if (!current.package) return { package: null, current: null, routes: [] }
    const packageName = current.package
    const intent = ['-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LAUNCHER', '-p', packageName]
    const [launchers, report, pickers] = await Promise.all([
      routeQuery(device, 'query-activities', intent, options),
      optionalShell(device, ['dumpsys', 'package', packageName], options),
      optionalShell(device, ['cmd', 'package', 'query-activities', '-a', 'android.intent.action.GET_CONTENT',
        '-c', 'android.intent.category.OPENABLE', '-t', '*/*', '-p', packageName], options),
    ])
    const items = new Map()
    for (const route of observed.get(deviceKey(device))?.values() || []) {
      if (route.package === packageName) items.set(route.value, { kind: 'activity', value: route.value, label: route.activity.split('.').at(-1), evidence: 'observed-foreground' })
    }
    for (const route of launchableComponents(launchers, packageName)) {
      items.set(route.value, { kind: 'activity', value: route.value, label: route.activity.split('.').at(-1), evidence: 'launcher-resolver' })
    }
    for (const entry of pickers.split(/(?=^\s*Activity #\d+:)/m)) {
      const name = /^\s*name=(\S+)/m.exec(entry)?.[1]
      if (!name || !hasExportedResolver(entry, packageName) || !/\benabled=true\b/.test(entry)) continue
      const route = componentOf(`${packageName}/${name}`)
      if (route && !items.has(route.value)) items.set(route.value, { kind: 'activity', value: route.value, label: route.activity.split('.').at(-1), evidence: 'content-resolver' })
    }
    for (const value of getManifestCandidates(report)) {
      const exactIntent = ['-a', 'android.intent.action.VIEW', '-c', 'android.intent.category.BROWSABLE', '-d', value, '-p', packageName]
      const resolver = await optionalShell(device, ['cmd', 'package', 'query-activities', ...exactIntent], options)
      if (hasExportedResolver(resolver, packageName)) {
        items.set(value, { kind: 'deeplink', value, label: value, evidence: 'browsable-resolver' })
      }
    }
    return { package: packageName, current: current.component, routes: [...items.values()] }
  }

  async function startActivity(device, intent, options) {
    const report = checkCommand(await shell(device, ['am', 'start', '-W', ...intent], { ...options, timeoutMs: 20000 }), 'ANDROID_NAVIGATION_REJECTED')
    if (!/^Status:\s*ok\s*$/m.test(report)) throw fail('ANDROID_NAVIGATION_REJECTED', 'Android did not complete the requested navigation')
  }

  async function navigate(device, { kind, value, package: packageArg, expectedPackage }, options) {
    if (!['activity', 'deeplink'].includes(kind)) throw invalid('Route kind must be activity or deeplink')
    if (packageArg !== undefined && expectedPackage !== undefined && packageArg !== expectedPackage) throw invalid('Conflicting expected Android packages')
    let packageName = packageArg ?? expectedPackage
    if (packageName !== undefined) packageName = validatePackage(packageName)
    const component = kind === 'activity' ? componentOf(value) : null
    if (kind === 'activity') {
      if (!component || value.length > 512) throw invalid('A valid package/activity component is required')
      value = component.value
    } else value = validateRoute(value)
    const before = await foreground(device, options)
    packageName ??= before.package
    if (!packageName || before.package !== packageName || (component && component.package !== packageName)) {
      throw fail('ANDROID_FOREGROUND_MISMATCH', 'The Android route must belong to the current expected package')
    }
    if (component) await startActivity(device, ['-n', component.value], options)
    else {
      const intent = ['-a', 'android.intent.action.VIEW', '-c', 'android.intent.category.BROWSABLE', '-d', value]
      const resolved = await routeQuery(device, 'resolve-activity', [...intent, '-p', packageName], options)
      const launch = launchableComponents(resolved, packageName)[0]
      if (!launch) throw fail('ANDROID_ROUTE_UNAVAILABLE', 'Android did not resolve this deep link within the current package')
      if ((await foreground(device, options)).package !== packageName) throw fail('ANDROID_FOREGROUND_MISMATCH', 'The expected Android package is no longer in the foreground')
      await startActivity(device, [...intent, '-n', launch.value], options)
    }
    // Launcher and deep-link trampolines often finish immediately after am start -W.
    await new Promise(resolve => setTimeout(resolve, 350))
    const current = await foreground(device, options)
    return { kind, value, activity: current.activity, package: current.package, expectedPackage: packageName, component: current.component }
  }

  async function input(device, args, options) {
    const { kind, x, y, x2, y2, durationMs = 350, key, text, expectedPackage, frameRotation, expectedRotation } = args
    const useCompanion = (kind === 'tap' || kind === 'swipe') && ['accessibility', 'companion'].includes(device.channel ?? device.controlChannel)
    let command
    switch (kind) {
      case 'touchSequence': {
        if ((device.channel ?? 'adb') !== 'adb') throw fail('ANDROID_GESTURE_UNAVAILABLE', '复杂手势需要 ADB 通道')
        const expected = validatePackage(expectedPackage)
        const signal = AbortSignal.any([options.signal, AbortSignal.timeout(20000)].filter(Boolean))
        const channel = await openTouch(adb, device, AbortSignal.timeout(22000))
        try {
          const fresh = await frame(device, {}, { signal })
          if (fresh.width !== args.frameWidth || fresh.height !== args.frameHeight || fresh.rotation !== frameRotation) {
            throw fail('ANDROID_FRAME_STALE', '屏幕方向或尺寸已变化')
          }
          const current = await foreground(device, { signal })
          if (current.package !== expected || current.permission === true) throw fail('ANDROID_FOREGROUND_MISMATCH', '前台目标变化')
          return await dispatchTouch(channel.socket, args, signal)
        } finally { await channel.close() }
      }
      case 'unicode':
      case 'submit':
      case 'replace':
      case 'clear':
        validatePackage(expectedPackage)
        if (!companion?.edit) throw fail('ANDROID_IME_UNAVAILABLE', '需要测试输入法')
        break
      case 'tap':
      case 'swipe': {
        const points = [integer(x, 0, 32767, 'x'), integer(y, 0, 32767, 'y')]
        if (kind === 'swipe') points.push(integer(x2, 0, 32767, 'x2'), integer(y2, 0, 32767, 'y2'), integer(durationMs, 1, 10000, 'durationMs'))
        const drag = kind === 'swipe' && args.dragAndDrop === true
        if (drag && useCompanion) throw fail('ANDROID_DRAG_UNAVAILABLE', '长按拖放需要 ADB 原生通道')
        command = [drag ? 'draganddrop' : kind, ...points]
        break
      }
      case 'key': {
        const code = typeof key === 'string' ? keyCodes.get(key.replace(/^KEYCODE_/, '')) : key
        if (![...keyCodes.values()].includes(code)) throw invalid('Unsupported Android key')
        command = ['keyevent', String(code)]
        break
      }
      case 'text':
        if (typeof text !== 'string' || !/^[\x20-\x7e]{1,512}$/.test(text) || text.includes('%s')) {
          throw invalid('ADB text accepts 1–512 printable ASCII characters and reserves the sequence %s')
        }
        command = ['text', text.replaceAll(' ', '%s')]
        break
      default:
        throw invalid('Input kind must be tap, swipe, key, or text')
    }
    const rotation = expectedRotation ?? frameRotation
    if (frameRotation != null && expectedRotation != null && frameRotation !== expectedRotation) {
      throw fail('ANDROID_FRAME_STALE', 'Android UI hierarchy and expected frame rotation disagree')
    }
    if (rotation != null) {
      integer(rotation, 0, 3, 'expectedRotation')
      if (rotation !== await observeDisplayRotation(device, options)) {
        throw fail('ANDROID_FRAME_STALE', 'Android display rotation changed or could not be verified')
      }
    }
    if (expectedPackage !== undefined) {
      const expected = validatePackage(expectedPackage)
      const current = await foreground(device, options)
      if (current.package !== expected || current.permission === true || (args.expectedWindowId != null && current.windowId !== args.expectedWindowId)) {
        throw fail('ANDROID_FOREGROUND_MISMATCH', 'The expected application is no longer an eligible Android input target')
      }
    }
    if (['unicode', 'replace', 'clear', 'submit'].includes(kind)) return companion.edit(device, args, options)
    if (useCompanion) {
      if (!companion?.input) throw fail('ANDROID_COMPANION_UNAVAILABLE', 'The selected Android accessibility channel is unavailable')
      return { kind, channel: 'accessibility', ...await companion.input(device, { action: kind, x, y, x1: x, y1: y, x2, y2, durationMs }, options) }
    }
    checkCommand(await shell(device, ['input', ...command], options), 'ANDROID_INPUT_REJECTED')
    return { kind, dispatched: true, channel: 'adb' }
  }

  async function app(device, { operation, package: expectedPackage }, options) {
    if (!['stop', 'restart', 'clear', 'uninstall'].includes(operation)) throw invalid('Unsupported Android app operation')
    const packageName = validatePackage(expectedPackage)
    if (criticalPackages.has(packageName)) throw fail('ANDROID_PROTECTED_PACKAGE', 'Android protects this core system package')
    if (operation === 'clear' || operation === 'uninstall') {
      const [thirdParty, system] = await Promise.all([
        shell(device, ['pm', 'list', 'packages', '-3', packageName], options),
        shell(device, ['pm', 'list', 'packages', '-s', packageName], options),
      ])
      const list = output => output.split(/\r?\n/).map(line => line.trim())
      if (!list(thirdParty).includes(`package:${packageName}`) || list(system).includes(`package:${packageName}`)) {
        throw fail('ANDROID_PROTECTED_PACKAGE', 'Android clear and uninstall require a verified non-system package')
      }
    }
    let launch = null
    if (operation === 'restart') {
      const intent = ['-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LAUNCHER', '-p', packageName]
      launch = launchableComponents(await routeQuery(device, 'resolve-activity', intent, options), packageName)[0]
      if (!launch) throw fail('ANDROID_LAUNCHER_UNAVAILABLE', 'Android did not resolve a launcher activity for the expected app')
    }
    const before = await foreground(device, options)
    if (before.package !== packageName) throw fail('ANDROID_FOREGROUND_MISMATCH', 'The expected Android package is no longer in the foreground')
    if (operation === 'clear' || operation === 'uninstall') {
      if (operation === 'uninstall' && !/^Success\s*$/m.test(await raw(device, ['uninstall', packageName], options))) {
        throw fail('ANDROID_APP_OPERATION_FAILED', 'Android did not confirm uninstall')
      }
      if (operation === 'clear' && !/^Success\s*$/m.test(await shell(device, ['pm', 'clear', packageName], options))) {
        throw fail('ANDROID_APP_OPERATION_FAILED', 'Android did not confirm clearing app data')
      }
    } else {
      checkCommand(await shell(device, ['am', 'force-stop', packageName], options), 'ANDROID_APP_OPERATION_FAILED')
      if (launch) {
        await startActivity(device, ['-n', launch.value], options)
      }
    }
    const after = await foreground(device, options)
    return { operation, package: packageName, expectedPackage, before: before.component, after: after.component, foregroundPackage: after.package, changed: true }
  }

  async function theme(device, { enabled }, options) {
    const before = await darkMode(device, options)
    checkCommand(await shell(device, ['cmd', 'uimode', 'night', enabled ? 'yes' : 'no'], options), 'ANDROID_THEME_REJECTED')
    const darkTheme = await darkMode(device, options)
    if (darkTheme !== enabled) throw fail('ANDROID_THEME_UNVERIFIED', 'Android did not report the requested theme')
    return { enabled: darkTheme, darkTheme, changed: before !== darkTheme }
  }

  async function upload(device, { path, name }, options) {
    if (typeof path !== 'string' || !isAbsolute(path) || typeof name !== 'string' || !name || Buffer.byteLength(name) > 240 ||
        /^\.|[<>:"/\\|?*\p{Cc}\p{Cf}]/u.test(name) || /[ .]$/.test(name)) throw invalid('Upload requires an absolute staged file path and a safe filename')
    const source = await lstat(path).catch(() => null)
    if (!source?.isFile() || source.size > 256 * 1024 * 1024) throw invalid('Staged upload must be a regular file no larger than 256 MiB')
    if (/\.apk$/i.test(name)) {
      const result = (await raw(device, ['install', path], { ...options, timeoutMs: 60000 })).toString('utf8')
      if (!/^Success\s*$/m.test(result)) throw fail('ANDROID_INSTALL_FAILED', 'Android did not confirm APK installation')
      return { name, operation: 'install', installed: true }
    }
    const destination = `/sdcard/Download/${name}`
    const inspection = await shell(device, ['ls', '-d', '/sdcard/Download'], options)
    if (!inspection.includes('/sdcard/Download')) throw fail('ANDROID_UPLOAD_DIRECTORY_UNAVAILABLE', 'Android Download directory is unavailable')
    const staging = `/sdcard/Download/.dsh-upload-${randomUUID()}`
    try {
      await raw(device, ['push', path, staging], { ...options, timeoutMs: 60000 })
      // Keep the existing destination when Android reports a name conflict.
      checkCommand(await shell(device, ['mv', '-n', '-T', staging, destination], options), 'ANDROID_UPLOAD_FAILED')
      const moved = (await shell(device, ['sh', '-c', 'if [ -e "$1" ]; then echo staged; elif [ -f "$2" ]; then echo moved; fi', 'dsh-upload', staging, destination], options)).trim()
      if (moved === 'staged') throw fail('ANDROID_UPLOAD_DESTINATION_EXISTS', 'A file with the requested name already exists in Android Download')
      if (moved !== 'moved') throw fail('ANDROID_UPLOAD_FAILED', 'Android did not confirm the uploaded file')
    } finally {
      try { await shell(device, ['rm', '-f', staging], { timeoutMs: 3000 }) } catch { /* Device departed during cleanup */ }
    }
    return { name, operation: 'push', destination, bytes: source.size }
  }

  async function fixture(device, { scenario }, options) {
    if (!['permission', 'secure', 'surface', 'exit'].includes(scenario)) throw invalid('Unsupported Android fixture scenario')
    if (!companion?.fixture) throw fail('ANDROID_COMPANION_UNAVAILABLE', 'The Android experiment companion is unavailable')
    return companion.fixture(device, { scenario }, options)
  }

  async function logcat(device, { limit = 100, level, foregroundOnly = true }, options) {
    integer(limit, 1, 500, 'limit')
    if (typeof foregroundOnly !== 'boolean' || (level !== undefined && !['V', 'D', 'I', 'W', 'E', 'F', 'S'].includes(level))) {
      throw invalid('Logcat requires a valid minimum priority and a Boolean foregroundOnly')
    }
    const current = foregroundOnly ? await foreground(device, options) : { package: null }
    const pid = foregroundOnly ? await getPid(device, current, options) : null
    if (foregroundOnly && !pid) throw fail('ANDROID_FOREGROUND_PID_UNAVAILABLE', 'A verified Android foreground PID is required for scoped logcat')
    const command = ['logcat', '-v', 'threadtime', '-b', 'main', '-b', 'system', '-b', 'crash', '-t', String(limit + 1)]
    if (pid) command.push(`--pid=${pid}`)
    if (level) command.push(`*:${level}`)
    const output = checkCommand(await shell(device, command, { ...options, maxBytes: 4 * 1024 * 1024 }), 'ANDROID_LOGCAT_REJECTED')
    const parsed = readLogEntries(output).filter(entry => pid == null || entry.pid === pid)
    const entries = parsed.slice(-limit).map(entry => ({ ...entry, message: entry.message.slice(0, 4096), messageTruncated: entry.message.length > 4096 }))
    return {
      entries, limit, level: level ?? null, foregroundOnly, pid, package: current.package,
      history: 'adb-recent-ring-buffer', completeHistory: false, truncated: parsed.length > limit || entries.some(entry => entry.messageTruncated),
      sampledAt: new Date().toISOString(),
    }
  }

  function queueProxy(device, callback) {
    const key = deviceKey(device)
    const previous = proxyWork.get(key) || Promise.resolve()
    const pending = previous.catch(() => {}).then(callback)
    proxyWork.set(key, pending)
    return pending.finally(() => { if (proxyWork.get(key) === pending) proxyWork.delete(key) })
  }

  const handlers = new Map(Object.entries({
    frame, tree, input, status, routes, navigate, app, theme, upload, fixture, logcat, 'network.status': networkStatus,
    'network.events': (device, args) => proxy.events(device, args),
    proxy: (device, args, options) => queueProxy(device, () => proxy.set(device, args, options)),
    cleanup: (device, _args, options) => queueProxy(device, () => proxy.cleanup(device, options)),
  }))

  async function execute(device, action, args = {}, { signal } = {}) {
    signal?.throwIfAborted()
    if (!device || typeof device.serial !== 'string' || !/^[A-Za-z0-9_.:\[\]%+-]{1,256}$/.test(device.serial) ||
        (device.transportId != null && !/^[1-9]\d*$/.test(String(device.transportId)))) throw invalid('An identified Android device is required')
    if (!args || typeof args !== 'object' || Array.isArray(args)) throw invalid('Android operation arguments must be an object')
    const handler = handlers.get(action)
    if (!handler) throw invalid('Unsupported Android operation')
    if (requiresTransport.has(action) && device.transportId == null) throw fail('ANDROID_TRANSPORT_REQUIRED', 'A verified ADB transport is required for this operation')
    if ((action === 'theme' || action === 'proxy') && typeof args.enabled !== 'boolean') throw invalid('enabled must be a Boolean')
    return handler(device, args, { signal })
  }

  return { execute }
}

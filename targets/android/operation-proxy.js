import { createConnection } from 'node:net'
import { emptyProxyEvents, proxyHost, proxyPort, startProxyObserver } from './proxy-observe.js'

const endpoint = `${proxyHost}:${proxyPort}`
const address = `tcp:${proxyPort}`
const settings = ['http_proxy', 'global_http_proxy_host', 'global_http_proxy_port', 'global_http_proxy_exclusion_list', 'global_proxy_pac_url']

export function probeProxyListener({ signal } = {}) {
  signal?.throwIfAborted()
  return new Promise(resolve => {
    const socket = createConnection({ host: proxyHost, port: proxyPort })
    function finish(reachable) {
      signal?.removeEventListener('abort', abort)
      socket.destroy()
      resolve(reachable)
    }
    function abort() { finish(false) }
    signal?.addEventListener('abort', abort, { once: true })
    socket.setTimeout(1200, () => finish(false))
    socket.once('connect', () => finish(true))
    socket.once('error', () => finish(false))
  })
}

function parseSettings(output) {
  const observed = new Map()
  for (const line of output.split(/\r?\n/)) {
    const separator = line.indexOf('=')
    const key = line.slice(0, separator)
    if (separator >= 0 && settings.includes(key)) observed.set(key, line.slice(separator + 1))
  }
  return observed
}

function hasLoopbackProxy(state) {
  return state.get('http_proxy') === endpoint &&
    (!state.get('global_http_proxy_host') || state.get('global_http_proxy_host') === '127.0.0.1') &&
    (!state.get('global_http_proxy_port') || state.get('global_http_proxy_port') === '8888') && !state.get('global_proxy_pac_url')
}

export function createProxyOperations({ shell, raw, fail, checkProxy }) {
  const owned = new Map()

  const deviceKey = device => `${device.physicalId || device.serial}:${device.transportId ?? ''}`
  const getSettings = async (device, options) => parseSettings(await shell(device, ['settings', 'list', 'global'], options))
  const reverseTarget = async (device, options) => {
    const result = (await raw(device, ['reverse', '--list'], options)).toString('utf8')
    for (const line of result.split(/\r?\n/)) {
      const fields = line.trim().split(/\s+/)
      if (fields.at(-2) === address) return fields.at(-1)
    }
    return null
  }

  async function restore(device, state, options) {
    state.ready = false
    await state.relay?.close()
    if (state.settingsTouched) {
      const current = await getSettings(device, options)
      // A different effective proxy belongs to the outside actor that configured it.
      if (current.get('http_proxy') === endpoint || state.restoring) {
        state.restoring = true
        const errors = []
        for (const key of [...settings.slice(1), 'http_proxy']) {
          const action = state.prior.has(key) ? ['put', 'global', key, state.prior.get(key)] : ['delete', 'global', key]
          try { await shell(device, ['settings', ...action], options) } catch (error) { errors.push(error) }
        }
        const restored = await getSettings(device, options)
        if (errors.length || settings.some(key => restored.get(key) !== state.prior.get(key))) {
          throw fail('ANDROID_PROXY_RESTORE_FAILED', 'Could not verify restoration of all previous Android proxy settings')
        }
      }
      state.settingsTouched = false
    }
    if (state.reverseTouched) {
      if (await reverseTarget(device, options) === state.reverseAddress) {
        await raw(device, ['reverse', '--remove', address], options)
      }
      state.reverseTouched = false
    }
    owned.delete(deviceKey(device))
  }

  async function status(device, options) {
    const state = owned.get(deviceKey(device))
    const wasReady = state?.ready
    try {
      const configured = await getSettings(device, options)
      const proxyOn = Boolean(wasReady && hasLoopbackProxy(configured) &&
        await reverseTarget(device, options) === state.reverseAddress && state.ready && state.relay.listening)
      if (wasReady && !proxyOn) await state.relay.close()
      return { proxyOn, enabled: proxyOn, configured: Boolean(configured.get('global_http_proxy_host') || configured.get('global_proxy_pac_url') || (configured.get('http_proxy') && configured.get('http_proxy') !== ':0')) }
    } catch (error) {
      if (wasReady && !options?.signal?.aborted) await state.relay.close()
      throw error
    }
  }

  async function set(device, { enabled }, options = {}) {
    const key = deviceKey(device)
    const previous = owned.get(key)
    if (!enabled) {
      if (previous) await restore(device, previous, options)
      return { ...await status(device, options), changed: Boolean(previous) }
    }
    if (previous) {
      if ((await status(device, options)).proxyOn) return { proxyOn: true, enabled: true, endpoint, changed: false }
      throw fail('ANDROID_PROXY_STATE_CHANGED', 'Android proxy or ADB reverse has changed since activation. Disable it before enabling again.')
    }
    if (!await checkProxy(options)) {
      options.signal?.throwIfAborted()
      throw fail('ANDROID_PROXY_UNREACHABLE', 'The trusted proxy listener at 127.0.0.1:8888 is unavailable')
    }
    const prior = await getSettings(device, options)
    if (await reverseTarget(device, options)) throw fail('ANDROID_PROXY_REVERSE_IN_USE', 'The device TCP port 8888 already has an ADB reverse mapping')
    if (prior.get('http_proxy') === endpoint) throw fail('ANDROID_PROXY_STATE_CHANGED', 'Android already uses this loopback proxy outside the plugin')
    const state = { prior, reverseTouched: false, settingsTouched: false }
    // Reject an independently configured PAC instead of attempting to take it over.
    if (prior.get('global_proxy_pac_url')) throw fail('ANDROID_PROXY_PAC_CONFIGURED', 'Disable the current Android PAC configuration before enabling this proxy')
    owned.set(key, state)
    try {
      try { state.relay = await startProxyObserver() } catch {
        throw fail('ANDROID_PROXY_RELAY_FAILED', 'Could not start the local Android proxy relay')
      }
      state.reverseAddress = `tcp:${state.relay.port}`
      options.signal?.throwIfAborted()
      // Record successful writes before reacting to caller cancellation.
      const commitOptions = { timeoutMs: 3500 }
      // ADB can time out after installing the mapping. Rollback still checks
      // the target before removing it, even when the write outcome is unknown.
      state.reverseTouched = true
      await raw(device, ['reverse', '--no-rebind', address, state.reverseAddress], commitOptions)
      options.signal?.throwIfAborted()
      state.settingsTouched = true
      await shell(device, ['settings', 'put', 'global', 'http_proxy', endpoint], commitOptions)
      options.signal?.throwIfAborted()
      if (!hasLoopbackProxy(await getSettings(device, options)) ||
        await reverseTarget(device, options) !== state.reverseAddress || !state.relay.listening) {
        throw fail('ANDROID_PROXY_NOT_APPLIED', 'Android did not report the requested proxy settings and reverse mapping')
      }
      state.ready = true
      return { proxyOn: true, enabled: true, endpoint, changed: true }
    } catch (error) {
      try { await restore(device, state, {}) } catch {
        throw fail('ANDROID_PROXY_RESTORE_FAILED', 'Could not roll back Android proxy activation. Retry cleanup for this device.')
      }
      throw error
    }
  }

  async function cleanup(device, options) {
    const state = owned.get(deviceKey(device))
    if (state) await restore(device, state, options)
    return { restored: Boolean(state) }
  }

  function events(device, options) {
    const state = owned.get(deviceKey(device))
    return state?.ready && state.relay.listening ? state.relay.events(options) : emptyProxyEvents()
  }

  return { status, set, cleanup, events }
}

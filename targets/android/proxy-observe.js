import { createConnection, createServer } from 'node:net'
import { performance } from 'node:perf_hooks'

export const proxyHost = '127.0.0.1'
export const proxyPort = 8888

const maxConnections = 16
const maxConnectionBytes = 128 * 1024 * 1024
const maxLineBytes = 4096
const maxEvents = 256
const idleMs = 120_000
const methods = new Set(['CONNECT', 'GET', 'HEAD', 'POST', 'PUT', 'DELETE', 'OPTIONS', 'PATCH', 'TRACE'])
const versions = new Set(['HTTP/1.0', 'HTTP/1.1'])

// Inspect one CRLF-terminated line. Only the two bounded tokens used for
// classification are buffered; request targets and reason phrases are skipped.
function firstLine(request, onParsed) {
  let first = ''
  let second = ''
  let field = 0
  let length = 0
  let target = false
  let cr = false
  return data => {
    for (const byte of data) {
      if (++length > maxLineBytes) return true
      if (cr) {
        if (byte === 10 && request && field === 2 && methods.has(first) && versions.has(second)) {
          onParsed(first, first === 'CONNECT' ? 'connect' : 'http')
        }
        if (byte === 10 && !request && field >= 1 && versions.has(first) && /^[1-5][0-9]{2}$/.test(second)) {
          onParsed(Number(second))
        }
        return true
      }
      if (byte === 13) {
        cr = true
      } else if (!request && field === 2) {
        if ((byte < 32 && byte !== 9) || byte === 127) return true
      } else if (byte === 32) {
        if (field === 2 || (field === 0 && !first) || (field === 1 && !(request ? target : second))) return true
        field++
      } else if (request && field === 1) {
        if (byte < 33 || byte > 126) return true
        target = true
      } else if (byte >= 33 && byte <= 126) {
        if (field === 0 && first.length < 8) first += String.fromCharCode(byte)
        else if (field !== 0 && second.length < (request ? 8 : 3)) second += String.fromCharCode(byte)
        else return true
      } else {
        return true
      }
    }
    return false
  }
}

export function emptyProxyEvents() {
  return { events: [], total: 0, dropped: 0, source: 'adb-proxy-relay', requestCapture: 'first-request-per-connection' }
}

export async function startProxyObserver() {
  const openedAt = performance.now()
  const now = () => Math.round(performance.now() - openedAt)
  const active = new Set()
  const events = []
  let total = 0
  let dropped = 0
  let closePromise

  const server = createServer({ allowHalfOpen: true }, client => {
    if (closePromise) {
      client.destroy()
      return
    }
    const seq = ++total
    if (active.size >= maxConnections) {
      dropped++
      client.destroy()
      return
    }
    if (events.length >= maxEvents) {
      events.shift()
      dropped++
    }
    const event = {
      seq, protocol: 'unknown', openedAtMs: now(), requestAtMs: null, responseAtMs: null,
      closedAtMs: null, clientBytes: 0, upstreamBytes: 0, maxGapMs: 0,
    }
    events.push(event)
    let response
    let lastAtMs = event.openedAtMs
    let parseClient = firstLine(true, (method, protocol) => {
      event.method = method
      event.protocol = protocol
      event.requestAtMs = lastAtMs
      if (response) Object.assign(event, response)
    })
    let parseUpstream = firstLine(false, code => {
      response = { status: code, responseAtMs: lastAtMs }
      if (event.method) Object.assign(event, response)
    })

    const upstream = createConnection({ host: proxyHost, port: proxyPort, allowHalfOpen: true })
    client.unref()
    upstream.unref()
    let closedSides = 0
    function finish(reason) {
      if (!active.delete(finish)) return
      event.closedAtMs = now()
      event.maxGapMs = Math.max(event.maxGapMs, event.closedAtMs - lastAtMs)
      event.endReason = reason
      parseClient = null
      parseUpstream = null
      client.destroy()
      upstream.destroy()
    }
    active.add(finish)

    function forward(from, to, bytesField, inspect) {
      from.setTimeout(idleMs, () => finish('idle-timeout'))
      from.on('error', () => finish('socket-error'))
      from.on('close', () => {
        if (!from.readableEnded) finish('socket-closed')
        else if (++closedSides === 2) finish('closed')
      })
      from.on('end', () => to.end())
      to.on('drain', () => from.resume())
      from.on('data', data => {
        if (!active.has(finish)) return
        if (event.clientBytes + event.upstreamBytes + data.length > maxConnectionBytes) {
          finish('byte-limit')
          return
        }
        event[bytesField] += data.length
        const received = now()
        event.maxGapMs = Math.max(event.maxGapMs, received - lastAtMs)
        lastAtMs = received
        inspect(data)
        if (!to.write(data)) from.pause()
      })
    }
    forward(client, upstream, 'clientBytes', data => { if (parseClient?.(data)) parseClient = null })
    forward(upstream, client, 'upstreamBytes', data => { if (parseUpstream?.(data)) parseUpstream = null })
  })

  function close() {
    if (closePromise) return closePromise
    closePromise = new Promise(resolve => server.close(() => resolve()))
    for (const finish of active) finish('stopped')
    events.length = 0
    total = 0
    dropped = 0
    return closePromise
  }

  server.on('error', () => { void close() })
  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen({ host: proxyHost, port: 0, backlog: maxConnections, exclusive: true }, () => {
      server.removeListener('error', reject)
      resolve()
    })
  })
  server.unref()

  return {
    port: server.address().port,
    get listening() { return server.listening },
    close,
    events({ limit = maxEvents } = {}) {
      const count = Number.isInteger(limit) ? Math.max(0, Math.min(limit, maxEvents)) : maxEvents
      return {
        ...emptyProxyEvents(),
        events: events.slice(Math.max(0, events.length - count)).map(event => ({ ...event })),
        total,
        dropped,
      }
    },
  }
}

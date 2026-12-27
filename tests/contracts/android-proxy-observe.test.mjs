import assert from 'node:assert/strict'
import { once } from 'node:events'
import { createConnection, createServer } from 'node:net'
import { test } from 'node:test'
import { setTimeout as delay } from 'node:timers/promises'
import { createProxyOperations, probeProxyListener } from '../../targets/android/operation-proxy.js'

const host = '127.0.0.1'
const upstreamPort = 8888
const first = 'GET http://example.test/private-name?private-query HTTP/1.1\r\n'
const mockAuth = ['Mock', 'credential-canary'].join(' ')
const rest = `Proxy-Authorization: ${mockAuth}\r\nCookie: mock-cookie\r\n\r\nmock-request-body`
const response = 'HTTP/1.1 202 private-reason\r\nSet-Cookie: mock-response-cookie\r\n\r\nmock-response-body'
const connect = 'CONNECT private-tunnel.example:443 HTTP/1.1\r\n\r\n'
const tunnelReply = 'HTTP/1.1 200 Connection established\r\n\r\n'

function mockAdb() {
  const calls = []
  const transports = new Map()
  const state = device => {
    if (!transports.has(device.transportId)) {
      transports.set(device.transportId, { settings: new Map([['http_proxy', 'original.example:8080']]), reverse: null })
    }
    return transports.get(device.transportId)
  }
  const proxy = createProxyOperations({
    checkProxy: probeProxyListener,
    fail: (code, message) => Object.assign(new Error(message), { code }),
    async shell(device, [, action, namespace, key, value]) {
      assert.equal(namespace, 'global')
      const baseline = state(device).settings
      if (action === 'put') baseline.set(key, value)
      if (action === 'delete') baseline.delete(key)
      return [...baseline].map(([name, entry]) => `${name}=${entry}`).join('\n')
    },
    async raw(device, command) {
      const transport = state(device)
      calls.push(command)
      if (command[1] === '--list') return Buffer.from(transport.reverse ? `UsbFfs tcp:8888 ${transport.reverse}\n` : '')
      assert.equal(command[2], 'tcp:8888')
      if (command[1] === '--no-rebind') {
        assert.equal(transport.reverse, null)
        transport.reverse = command[3]
      } else if (command[1] === '--remove') transport.reverse = null
      return Buffer.alloc(0)
    },
  })
  return { proxy, calls, state }
}

async function exchange(port, parts) {
  const socket = createConnection({ host, port })
  const incoming = []
  socket.on('data', data => incoming.push(data))
  const closed = once(socket, 'close')
  try {
    await once(socket, 'connect')
    for (const part of parts.slice(0, -1)) {
      socket.write(part)
      await delay(25)
    }
    socket.end(parts.at(-1))
    await closed
    return Buffer.concat(incoming).toString()
  } finally {
    socket.destroy()
  }
}

test('loopback proxy relay captures bounded metadata per transport and releases sockets on stop', { timeout: 15_000 }, async t => {
  const upstreamRequests = []
  let upstreamHold
  const upstream = createServer({ allowHalfOpen: true }, socket => {
    socket.on('error', () => {})
    const received = []
    socket.on('data', part => {
      received.push(part)
      if (part.includes('retain-connection')) upstreamHold = socket
    })
    socket.on('end', () => {
      const request = Buffer.concat(received).toString()
      if (!request || socket === upstreamHold) return socket.end()
      upstreamRequests.push(request)
      if (request.startsWith(connect) || request === 'x' || request.length > 4096) socket.end(tunnelReply)
      else {
        socket.write(response.slice(0, 9))
        setTimeout(() => socket.end(response.slice(9)), 20)
      }
    })
  })
  upstream.listen(upstreamPort, host)
  try { await once(upstream, 'listening') } catch (error) {
    if (error.code !== 'EADDRINUSE') throw error
    t.skip('local port 8888 is already occupied')
    return
  }
  const { proxy, calls, state } = mockAdb()
  const a = { serial: 'test-device', physicalId: 'test-physical', transportId: '1' }
  const b = { ...a, transportId: '2' }
  t.after(async () => {
    try { await Promise.all([proxy.cleanup(a, {}), proxy.cleanup(b, {})]) }
    finally { await new Promise(resolve => upstream.close(resolve)) }
  })
  for (const device of [a, b]) assert.equal((await proxy.set(device, { enabled: true })).proxyOn, true)
  const relayPort = device => Number(state(device).reverse.slice(4))
  const firstPort = relayPort(a)
  const secondPort = relayPort(b)
  assert.equal(new Set([upstreamPort, firstPort, secondPort]).size, 3)
  assert.deepEqual(calls.filter(command => command[1] === '--no-rebind'), [
    ['reverse', '--no-rebind', 'tcp:8888', `tcp:${firstPort}`],
    ['reverse', '--no-rebind', 'tcp:8888', `tcp:${secondPort}`],
  ])

  assert.equal(await exchange(firstPort, [first.slice(0, 2), first.slice(2, -1), first.slice(-1) + rest]), response)
  assert.deepEqual(upstreamRequests, [first + rest])
  assert.equal(proxy.events(b).total, 0)
  assert.equal(await exchange(secondPort, [connect, 'POST http://example.test/ignored HTTP/1.1\r\n\r\n']), tunnelReply)
  assert.equal(await exchange(secondPort, [Buffer.from([0x16, 0x03, 0x01, 0x00, 0x01])]), response)
  const http = proxy.events(a)
  const tunneled = proxy.events(b)
  assert.equal(http.source, 'adb-proxy-relay')
  assert.equal(http.requestCapture, 'first-request-per-connection')
  assert.deepEqual([http.total, http.dropped], [1, 0])
  const [observed] = http.events
  assert.deepEqual([observed.method, observed.protocol, observed.status], ['GET', 'http', 202])
  assert.deepEqual([observed.clientBytes, observed.upstreamBytes], [first.length + rest.length, response.length])
  assert.ok(observed.openedAtMs <= observed.requestAtMs && observed.requestAtMs <= observed.responseAtMs)
  assert.ok(observed.maxGapMs >= 10)
  assert.deepEqual(tunneled.events.map(({ method, protocol, status }) => [method, protocol, status]), [
    ['CONNECT', 'connect', 200], [undefined, 'unknown', undefined],
  ])
  assert.deepEqual(proxy.events(b, { limit: 0 }).events, [])
  assert.equal(proxy.events(b, { limit: 1 }).events[0].seq, 2)
  assert.doesNotMatch(JSON.stringify([http, tunneled]), /example|private|mock-|credential|cookie|proxy-authorization|ignored/i)

  const open = createConnection({ host, port: firstPort })
  const disconnected = once(open, 'close')
  await once(open, 'connect')
  open.write('retain-connection')
  for (let i = 0; !upstreamHold && i < 200; i++) await delay(5)
  assert.ok(upstreamHold)
  const upstreamClosed = once(upstreamHold, 'close')
  assert.equal((await proxy.set(a, { enabled: false })).proxyOn, false)
  await disconnected
  await upstreamClosed
  await assert.rejects(once(createConnection({ host, port: firstPort }), 'connect'), { code: 'ECONNREFUSED' })
  assert.equal(proxy.events(a).total, 0)
  assert.equal(state(a).settings.get('http_proxy'), 'original.example:8080')
  assert.equal(state(a).reverse, null)
  assert.equal(proxy.events(b).total, 2)

  state(b).reverse = 'tcp:4321'
  assert.equal((await proxy.status(b, {})).proxyOn, false)
  await assert.rejects(once(createConnection({ host, port: secondPort }), 'connect'), { code: 'ECONNREFUSED' })
  assert.equal(proxy.events(b).total, 0)
  await proxy.cleanup(b, {})
  assert.equal(state(b).reverse, 'tcp:4321')

  state(b).reverse = null
  await proxy.set(b, { enabled: true })
  const budgetPort = relayPort(b)
  const oversized = `GET http://example.test/${'a'.repeat(4096)} HTTP/1.1\r\n\r\n`
  assert.equal(await exchange(budgetPort, [oversized]), tunnelReply)
  const [unknown] = proxy.events(b).events
  assert.equal(unknown.protocol, 'unknown')
  assert.equal(unknown.method, undefined)
  assert.equal(unknown.responseAtMs, null)
  assert.equal(unknown.clientBytes, oversized.length)
  for (let i = 0; i < 257; i++) assert.equal(await exchange(budgetPort, ['x']), tunnelReply)
  const budget = proxy.events(b)
  assert.deepEqual([budget.events.length, budget.total, budget.dropped, budget.events[0].seq], [256, 258, 2, 3])
})

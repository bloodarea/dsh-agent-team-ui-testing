// Genymobile scrcpy 5.2, Apache-2.0. See scrcpy-LICENSE and https://github.com/Genymobile/scrcpy/releases/tag/v5.2
import { createHash, randomInt } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { connect } from 'node:net'
import { setTimeout as wait } from 'node:timers/promises'

const server = fileURLToPath(new URL('./scrcpy-server-v5.2', import.meta.url))
const digest = '24c077cb675b72adfa759e9d46a561585201a999fba172e196de85c71aae7e56'

export async function openVideo(adb, device, signal) {
  return openChannel(adb, device, signal, false)
}

export function openTouch(adb, device, signal) {
  return openChannel(adb, device, signal, true)
}

async function openChannel(adb, device, signal, control) {
  if (!/^\d+$/.test(device.transportId) || createHash('sha256').update(await readFile(server)).digest('hex') !== digest) throw Error('scrcpy server unavailable')
  const scid = randomInt(1, 0x7fffffff).toString(16).padStart(8, '0')
  const remote = `/data/local/tmp/utb-${scid}.jar`
  const run = (args, options = {}) => adb.run(['-t', String(device.transportId), ...args], { signal, ...options })
  const stop = new AbortController()
  let socket, port, closed = false
  async function close() {
    if (closed) return
    closed = true
    socket?.destroy()
    stop.abort()
    if (port) await run(['forward', '--remove', `tcp:${port}`], { signal: undefined }).catch(() => {})
    await run(['shell', 'rm', '-f', remote], { signal: undefined }).catch(() => {})
  }
  try {
    await run(['push', server, remote])
    const value = String(await run(['forward', 'tcp:0', `localabstract:scrcpy_${scid}`])).trim()
    if (!/^\d{1,5}$/.test(value)) throw Error('invalid ADB port')
    port = Number(value)
    const active = AbortSignal.any([signal, stop.signal])
    let ended = false
    const channel = control ? ['control=true', 'video=false', 'clipboard_autosync=false']
      : ['control=false', 'video_codec=h264', 'max_fps=30', 'video_bit_rate=6000000']
    run(['shell', `CLASSPATH=${remote}`, 'app_process', '/', 'com.genymobile.scrcpy.Server', '5.2', `scid=${scid}`, 'tunnel_forward=true', 'audio=false', ...channel, 'send_device_meta=false', 'cleanup=false', 'power_on=false'], { signal: active, timeoutMs: control ? 30000 : 600000 }).catch(() => {}).finally(() => { ended = true; socket?.destroy() })
    for (let attempt = 0; attempt < 60 && !ended; attempt++) {
      await wait(70, undefined, { signal: active })
      socket = connect({ host: '127.0.0.1', port, signal: active })
      socket.on('error', () => {})
      const ready = await new Promise(resolve => {
        socket.setTimeout(1800, () => socket.destroy())
        socket.once('readable', () => { const b = socket.read(1); resolve(b?.[0] === 0) })
        socket.once('close', () => resolve(false))
      })
      if (ready) {
        socket.setTimeout(0)
        socket.setNoDelay(true)
        return { socket, close }
      }
      socket.destroy()
    }
    throw Error('scrcpy unavailable')
  } catch (error) { await close(); throw error }
}

import { crc32, deflate } from 'node:zlib'
import { promisify } from 'node:util'

const compress = promisify(deflate)
function chunk(type, bytes) {
  const result = Buffer.allocUnsafe(bytes.length + 12)
  result.writeUInt32BE(bytes.length)
  result.write(type, 4, 'ascii')
  bytes.copy(result, 8)
  result.writeUInt32BE(crc32(result.subarray(4, -4)), result.length - 4)
  return result
}

// Accept the 16-byte screencap header only. Legacy or ambiguous layouts use PNG.
export async function previewPng(raw) {
  if (!Buffer.isBuffer(raw) || raw.length < 16 || raw.readUInt32LE(8) !== 1) return null
  const w = raw.readUInt32LE(0), h = raw.readUInt32LE(4)
  if (!w || !h || w * h > 4194304) return null
  const stride = w * 4, offset = raw.length - stride * h
  if (offset !== 16 || raw.readUInt32LE(12) > 1) return null
  const header = Buffer.alloc(13)
  header.writeUInt32BE(w)
  header.writeUInt32BE(h, 4)
  header[8] = 8
  header[9] = 6
  const rows = Buffer.allocUnsafe((stride + 1) * h)
  for (let y = 0; y < h; y++) {
    const start = y * (stride + 1)
    rows[start] = 0
    raw.copy(rows, start + 1, offset + y * stride, offset + (y + 1) * stride)
  }
  const data = await compress(rows, { level: 1 })
  return Buffer.concat([Buffer.from('89504e470d0a1a0a', 'hex'), chunk('IHDR', header), chunk('IDAT', data), chunk('IEND', Buffer.alloc(0))])
}

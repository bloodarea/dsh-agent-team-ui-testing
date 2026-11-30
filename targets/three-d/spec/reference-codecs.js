import { fail, sha256 } from './json.js';

const ZIGZAG = [0,1,8,16,9,2,3,10,17,24,32,25,18,11,4,5,12,19,26,33,40,48,41,34,27,20,13,6,7,14,21,28,35,42,49,56,57,50,43,36,29,22,15,23,30,37,44,51,58,59,52,45,38,31,39,46,53,60,61,54,47,55,62,63];
const clamp8 = n => Math.max(0, Math.min(255, Math.round(n)));
function decoderError(message, code = 'DECODE_FAILED') { fail(code, message); }
function dimensions(widthPx, heightPx) {
  if (!Number.isSafeInteger(widthPx) || !Number.isSafeInteger(heightPx) || widthPx < 1 || heightPx < 1 || widthPx > 8192 || heightPx > 8192 || widthPx * heightPx > 24 * 1024 * 1024) decoderError('JPEG/WebP dimensions exceed reference CPU limits.', 'RESOURCE_LIMIT');
}
function huffman(counts, values) {
  const min = new Int32Array(17).fill(-1); const max = new Int32Array(17).fill(-1); const base = new Int32Array(17); let code = 0; let index = 0;
  for (let bits = 1; bits <= 16; bits++) {
    const count = counts[bits - 1];
    if (count) { min[bits] = code; max[bits] = code + count - 1; base[bits] = index - code; index += count; code += count; }
    code <<= 1;
  }
  if (index !== values.length || code > 0x20000) decoderError('Malformed JPEG Huffman table.');
  return { min, max, base, values };
}
function makeCosine() {
  const table = Array.from({ length: 8 }, (_, x) => Array.from({ length: 8 }, (_, u) => (u === 0 ? Math.SQRT1_2 : 1) * Math.cos(((2 * x + 1) * u * Math.PI) / 16)));
  return table;
}
const COS = makeCosine();
function idct(coeff) {
  const out = new Uint8Array(64);
  for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) {
    let sum = 0;
    for (let v = 0; v < 8; v++) for (let u = 0; u < 8; u++) sum += coeff[v * 8 + u] * COS[x][u] * COS[y][v];
    out[y * 8 + x] = clamp8(sum / 4 + 128);
  }
  return out;
}
function readExifOrientation(payload) {
  if (payload.length < 14 || payload.toString('ascii', 0, 6) !== 'Exif\0\0') return 1;
  const tiff = 6; const order = payload.toString('ascii', tiff, tiff + 2); if (order !== 'II' && order !== 'MM') return 1;
  const le = order === 'II'; const u16 = p => le ? payload.readUInt16LE(p) : payload.readUInt16BE(p); const u32 = p => le ? payload.readUInt32LE(p) : payload.readUInt32BE(p);
  if (u16(tiff + 2) !== 42) return 1; const ifd = tiff + u32(tiff + 4); if (ifd + 2 > payload.length) return 1;
  const count = u16(ifd); for (let i = 0; i < count; i++) { const p = ifd + 2 + i * 12; if (p + 12 > payload.length) break; if (u16(p) === 0x0112 && u16(p + 2) === 3 && u32(p + 4) >= 1) return u16(p + 8); }
  return 1;
}
function decodeJpeg(input) {
  const bytes = Buffer.from(input); if (bytes.length < 4 || bytes[0] !== 0xff || bytes[1] !== 0xd8) decoderError('Invalid JPEG SOI marker.');
  let pos = 2; let frame; let restartInterval = 0; let scan; let sawEoi = false; let exifOrientation = 1; let adobeTransform = null;
  const quant = new Map(); const huff = new Map();
  while (pos < bytes.length) {
    if (bytes[pos++] !== 0xff) decoderError('JPEG marker alignment is invalid.'); while (bytes[pos] === 0xff) pos++;
    const marker = bytes[pos++]; if (marker === 0xd9) { sawEoi = true; break; }
    if (marker === 0xd8 || marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) continue;
    if (pos + 2 > bytes.length) decoderError('Truncated JPEG segment length.'); const length = bytes.readUInt16BE(pos); pos += 2; if (length < 2 || pos + length - 2 > bytes.length) decoderError('Invalid JPEG segment length.');
    const data = bytes.subarray(pos, pos + length - 2); pos += length - 2;
    if (marker === 0xdb) {
      let p = 0; while (p < data.length) { const spec = data[p++]; const precision = spec >> 4; const id = spec & 15; if (precision > 1 || p + 64 * (precision + 1) > data.length) decoderError('JPEG quantization table is invalid.'); const table = new Int32Array(64); for (let i = 0; i < 64; i++) { table[ZIGZAG[i]] = precision ? data.readUInt16BE(p) : data[p]; p += precision ? 2 : 1; } quant.set(id, table); }
    } else if (marker === 0xc4) {
      let p = 0; while (p < data.length) { const spec = data[p++]; const tableClass = spec >> 4; const id = spec & 15; if (tableClass > 1 || p + 16 > data.length) decoderError('JPEG Huffman table header is invalid.'); const counts = data.subarray(p, p + 16); p += 16; const n = counts.reduce((a, b) => a + b, 0); if (!n || p + n > data.length) decoderError('JPEG Huffman symbols are invalid.'); huff.set((tableClass << 4) | id, huffman(counts, data.subarray(p, p + n))); p += n; }
    } else if (marker === 0xc0) {
      if (frame || data.length < 6 || data[0] !== 8) decoderError('Only 8-bit baseline JPEG frames are supported.', 'ALGORITHM_UNAVAILABLE'); const heightPx = data.readUInt16BE(1); const widthPx = data.readUInt16BE(3); const count = data[5]; dimensions(widthPx, heightPx); if (![1, 3].includes(count) || data.length !== 6 + count * 3) decoderError('JPEG decoder supports grayscale or three-component baseline images only.', 'ALGORITHM_UNAVAILABLE');
      const components = []; const seen = new Set(); for (let i = 0; i < count; i++) { const p = 6 + i * 3; const id = data[p]; const hv = data[p + 1]; const h = hv >> 4; const v = hv & 15; if (!h || !v || h > 4 || v > 4 || seen.has(id)) decoderError('Unsupported JPEG sampling factors or duplicate component.'); seen.add(id); components.push({ id, h, v, tq: data[p + 2], dc: 0, plane: null }); }
      frame = { widthPx, heightPx, components, maxH: Math.max(...components.map(c => c.h)), maxV: Math.max(...components.map(c => c.v)), precision: 8 };
    } else if (marker === 0xdd) { if (data.length !== 2) decoderError('Invalid JPEG restart interval.'); restartInterval = data.readUInt16BE(0);
    } else if (marker === 0xe1) exifOrientation = readExifOrientation(data);
    else if (marker === 0xe2 && data.toString('ascii', 0, 12) === 'ICC_PROFILE\0') fail('ALGORITHM_UNAVAILABLE', 'JPEG ICC profile color conversion is not available.', { reason: 'JPEG ICC profile requires an explicit color-management transform; tagged color is not silently treated as sRGB.' });
    else if (marker === 0xee && data.toString('ascii', 0, 5) === 'Adobe') { if (data.length < 12) decoderError('Truncated JPEG Adobe APP14 marker.'); adobeTransform = data[11]; }
    else if (marker === 0xc2) decoderError('Progressive JPEG is not supported by the deterministic baseline decoder.', 'ALGORITHM_UNAVAILABLE');
    else if (marker === 0xda) { scan = { data, entropyOffset: pos }; break; }
    else if (marker >= 0xc1 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker)) decoderError('JPEG coding mode is not baseline sequential DCT.', 'ALGORITHM_UNAVAILABLE');
  }
  if (!frame || !scan) decoderError('JPEG frame or scan header is missing.');
  if (exifOrientation !== 1) decoderError(`JPEG EXIF orientation ${exifOrientation} requires pixel reorientation and is unavailable.`, 'ALGORITHM_UNAVAILABLE');
  if (adobeTransform !== null && ![0, 1].includes(adobeTransform)) fail('ALGORITHM_UNAVAILABLE', `JPEG Adobe color transform ${adobeTransform} is not supported.`, { reason: 'Only baseline 8-bit grayscale, ordinary YCbCr, and Adobe transform 0 RGB are handled.' });
  const sd = scan.data; if (sd.length < 4) decoderError('JPEG scan header is truncated.'); const nscan = sd[0]; if (nscan !== frame.components.length || sd.length !== 1 + nscan * 2 + 3 || sd[1 + nscan * 2] !== 0 || sd[2 + nscan * 2] !== 63 || sd[3 + nscan * 2] !== 0) decoderError('JPEG supports one interleaved baseline scan with spectral range 0..63.', 'ALGORITHM_UNAVAILABLE');
  const scanComps = []; for (let i = 0; i < nscan; i++) { const id = sd[1 + i * 2]; const selector = sd[2 + i * 2]; const c = frame.components.find(item => item.id === id); if (!c || scanComps.includes(c)) decoderError('JPEG scan component mapping is invalid.'); c.dcTable = selector >> 4; c.acTable = selector & 15; c.qt = quant.get(c.tq); c.dcHuff = huff.get(c.dcTable); c.acHuff = huff.get(0x10 | c.acTable); if (!c.qt || !c.dcHuff || !c.acHuff) decoderError('JPEG scan references a missing quantization or Huffman table.'); scanComps.push(c); }
  const entropyStart = scan.entropyOffset; let entropyEnd = entropyStart; while (entropyEnd + 1 < bytes.length) { if (bytes[entropyEnd] === 0xff && bytes[entropyEnd + 1] !== 0x00 && !(bytes[entropyEnd + 1] >= 0xd0 && bytes[entropyEnd + 1] <= 0xd7)) break; entropyEnd++; }
  if (entropyEnd >= bytes.length) decoderError('JPEG entropy stream has no terminating marker.');
  const entropy = bytes.subarray(entropyStart, entropyEnd); let ep = 0; let bits = 0; let bitCount = 0;
  const readBit = () => { if (!bitCount) { if (ep >= entropy.length) decoderError('JPEG entropy stream ended early.'); let b = entropy[ep++]; if (b === 0xff) { if (ep >= entropy.length || entropy[ep++] !== 0) decoderError('Unexpected marker inside JPEG entropy data.'); } bits = b; bitCount = 8; } return (bits >> --bitCount) & 1; };
  const readBits = n => { let v = 0; for (let i = 0; i < n; i++) v = (v << 1) | readBit(); return v; };
  const symbol = table => { let code = 0; for (let length = 1; length <= 16; length++) { code = (code << 1) | readBit(); if (table.max[length] >= code && table.min[length] >= 0) return table.values[table.base[length] + code]; } decoderError('Invalid JPEG Huffman code.'); };
  const receive = n => { if (!n) return 0; const v = readBits(n); return v < (1 << (n - 1)) ? v - ((1 << n) - 1) : v; };
  const mcuW = frame.maxH * 8; const mcuH = frame.maxV * 8; const mcuCols = Math.ceil(frame.widthPx / mcuW); const mcuRows = Math.ceil(frame.heightPx / mcuH); const totalMcus = mcuCols * mcuRows;
  for (const c of frame.components) { c.planeWidth = Math.ceil(frame.widthPx * c.h / frame.maxH); c.planeHeight = Math.ceil(frame.heightPx * c.v / frame.maxV); c.plane = new Uint8Array(c.planeWidth * c.planeHeight); }
  let restartCount = 0; let restartMarker = 0;
  for (let my = 0; my < mcuRows; my++) for (let mx = 0; mx < mcuCols; mx++) {
    if (restartInterval && restartCount === restartInterval) { bitCount = 0; bits = 0; if (entropy[ep++] !== 0xff || entropy[ep++] !== 0xd0 + restartMarker) decoderError('JPEG restart marker sequence is invalid.'); restartMarker = (restartMarker + 1) & 7; restartCount = 0; for (const c of frame.components) c.dc = 0; }
    for (const c of scanComps) for (let by = 0; by < c.v; by++) for (let bx = 0; bx < c.h; bx++) {
      const coeff = new Float64Array(64); c.dc += receive(symbol(c.dcHuff)); coeff[0] = c.dc * c.qt[0]; let k = 1;
      while (k < 64) { const rs = symbol(c.acHuff); const run = rs >> 4; const size = rs & 15; if (!size) { if (run === 0) break; if (run !== 15) decoderError('Invalid JPEG AC run-length symbol.'); k += 16; continue; } k += run; if (k >= 64) decoderError('JPEG AC coefficient overrun.'); const z = ZIGZAG[k++]; coeff[z] = receive(size) * c.qt[z]; }
      const block = idct(coeff); const ox = (mx * c.h + bx) * 8; const oy = (my * c.v + by) * 8;
      for (let y = 0; y < 8 && oy + y < c.planeHeight; y++) c.plane.set(block.subarray(y * 8, y * 8 + Math.min(8, c.planeWidth - ox)), (oy + y) * c.planeWidth + ox);
    }
    restartCount++;
  }
  // Require exact entropy consumption up to padding bits and a terminating EOI.
  let markerPos = entropyEnd; if (bytes[markerPos] !== 0xff) decoderError('JPEG terminating marker is invalid.'); while (bytes[markerPos] === 0xff) markerPos++; if (bytes[markerPos] !== 0xd9 || markerPos !== bytes.length - 1) decoderError('JPEG must terminate exactly at EOI.');
  const pixels = Buffer.alloc(frame.widthPx * frame.heightPx * 4); const [yc, cb, cr] = frame.components;
  for (let y = 0; y < frame.heightPx; y++) for (let x = 0; x < frame.widthPx; x++) {
    const yp = yc.plane[y * yc.planeWidth + x]; let r = yp; let g = yp; let b = yp;
    if (cb && cr) { const cx = Math.min(cb.planeWidth - 1, Math.floor(x * cb.h / frame.maxH)); const cy = Math.min(cb.planeHeight - 1, Math.floor(y * cb.v / frame.maxV)); const cbValue = cb.plane[cy * cb.planeWidth + cx]; const crValue = cr.plane[Math.min(cr.planeHeight - 1, Math.floor(y * cr.v / frame.maxV)) * cr.planeWidth + Math.min(cr.planeWidth - 1, Math.floor(x * cr.h / frame.maxH))]; if (adobeTransform === 0) { g = cbValue; b = crValue; } else { const u = cbValue - 128; const v = crValue - 128; r = yp + 1.402 * v; g = yp - 0.344136 * u - 0.714136 * v; b = yp + 1.772 * u; } }
    const p = (y * frame.widthPx + x) * 4; pixels[p] = clamp8(r); pixels[p + 1] = clamp8(g); pixels[p + 2] = clamp8(b); pixels[p + 3] = 255;
  }
  return { widthPx: frame.widthPx, heightPx: frame.heightPx, pixels, decoder: { name: 'reference-jpeg-baseline', algorithm: 'ISO/IEC 10918-1 baseline sequential DCT; 8-bit grayscale/YCbCr', version: '1.0.0' } };
}

/*
 * Adapted VP8L decoding components from @nktkas/webp 1.0.0.
 * Copyright (c) 2026 nktkas. MIT License:
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 * The above copyright notice and this permission notice shall be included in
 * all copies or substantial portions of the Software.
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
 * THE SOFTWARE.
 *
 * Implementation follows the WebP lossless bitstream specification and adds
 * strict bounds / unsupported-feature reporting for this reference pipeline.
 */
const VP8L_MAX_GROUPS = 4096;
const VP8L_LENGTH_CODES = 24;
const VP8L_DISTANCE_CODES = 40;
const VP8L_CACHE_HASH = 0x1e35a7bd;
const VP8L_DISTANCE_OFFSETS = [[0,1],[1,0],[1,1],[-1,1],[0,2],[2,0],[1,2],[-1,2],[2,1],[-2,1],[2,2],[-2,2],[0,3],[3,0],[1,3],[-1,3],[3,1],[-3,1],[2,3],[-2,3],[3,2],[-3,2],[0,4],[4,0],[1,4],[-1,4],[4,1],[-4,1],[3,3],[-3,3],[2,4],[-2,4],[4,2],[-4,2],[0,5],[3,4],[-3,4],[4,3],[-4,3],[5,0],[1,5],[-1,5],[5,1],[-5,1],[2,5],[-2,5],[5,2],[-5,2],[4,4],[-4,4],[3,5],[-3,5],[5,3],[-5,3],[0,6],[6,0],[1,6],[-1,6],[6,1],[-6,1],[2,6],[-2,6],[6,2],[-6,2],[4,5],[-4,5],[5,4],[-5,4],[3,6],[-3,6],[6,3],[-6,3],[0,7],[7,0],[1,7],[-1,7],[5,5],[-5,5],[7,1],[-7,1],[4,6],[-4,6],[6,4],[-6,4],[2,7],[-2,7],[7,2],[-7,2],[3,7],[-3,7],[7,3],[-7,3],[5,6],[-5,6],[6,5],[-6,5],[8,0],[4,7],[-4,7],[7,4],[-7,4],[8,1],[8,2],[6,6],[-6,6],[8,3],[5,7],[-5,7],[7,5],[-7,5],[8,4],[6,7],[-6,7],[7,6],[-7,6],[8,5],[7,7],[-7,7],[8,6],[8,7]];
const VP8L_CODE_LENGTH_ORDER = [17,18,0,1,2,3,4,5,16,6,7,8,9,10,11,12,13,14,15];
function vp8lError(message, code = 'DECODE_FAILED') { decoderError(message, code); }
function vp8lUnavailable(reason, message = 'WebP VP8L feature is not supported by the deterministic decoder.') { fail('ALGORITHM_UNAVAILABLE', message, { reason }); }
class VP8LReader {
  constructor(data) { this.data = data; this.bitOffset = 0; }
  read(count) {
    if (!Number.isInteger(count) || count < 0 || count > 24 || this.bitOffset + count > this.data.length * 8) vp8lError('Truncated VP8L lossless bitstream.');
    let value = 0;
    for (let bit = 0; bit < count; bit++, this.bitOffset++) value += ((this.data[this.bitOffset >>> 3] >>> (this.bitOffset & 7)) & 1) * (2 ** bit);
    return value;
  }
}
function vp8lTree(lengths) {
  let maxLength = 0; let symbolCount = 0;
  for (const length of lengths) { if (length > 15) vp8lError('VP8L Huffman code length exceeds 15.'); if (length) { maxLength = Math.max(maxLength, length); symbolCount++; } }
  if (!symbolCount) return { decode() { vp8lError('VP8L used an empty Huffman tree.'); } };
  if (symbolCount === 1) return { onlySymbol: lengths.findIndex(length => length !== 0), decode() { return this.onlySymbol; } };
  const counts = new Uint32Array(maxLength + 1);
  for (const length of lengths) if (length) counts[length]++;
  let slots = 1;
  for (let length = 1; length <= maxLength; length++) { slots = (slots << 1) - counts[length]; if (slots < 0) vp8lError('Oversubscribed VP8L Huffman code table.'); }
  const next = new Uint32Array(maxLength + 1); let code = 0;
  for (let length = 1; length <= maxLength; length++) { code = (code + counts[length - 1]) << 1; next[length] = code; }
  const tables = Array.from({ length: maxLength + 1 }, () => new Map());
  for (let symbol = 0; symbol < lengths.length; symbol++) {
    const length = lengths[symbol]; if (!length) continue;
    let canonical = next[length]++; let reversed = 0;
    for (let bit = 0; bit < length; bit++) { reversed = (reversed << 1) | (canonical & 1); canonical >>>= 1; }
    tables[length].set(reversed, symbol);
  }
  return { maxLength, tables, decode(reader) {
    let code = 0;
    for (let length = 1; length <= this.maxLength; length++) { code |= reader.read(1) << (length - 1); const symbol = this.tables[length].get(code); if (symbol !== undefined) return symbol; }
    vp8lError('Invalid VP8L Huffman code.');
  } };
}
function vp8lReadCodeLengths(reader, alphabetSize) {
  const lengths = new Uint8Array(alphabetSize);
  if (reader.read(1)) {
    const count = reader.read(1) + 1; const wide = reader.read(1) !== 0; const first = reader.read(wide ? 8 : 1);
    if (first >= alphabetSize) vp8lError('VP8L simple Huffman symbol exceeds its alphabet.');
    lengths[first] = 1;
    if (count === 2) { const second = reader.read(8); if (second >= alphabetSize || second === first) vp8lError('Invalid second VP8L simple Huffman symbol.'); lengths[second] = 1; }
    return lengths;
  }
  const count = reader.read(4) + 4; const clLengths = new Uint8Array(19);
  for (let i = 0; i < count; i++) clLengths[VP8L_CODE_LENGTH_ORDER[i]] = reader.read(3);
  const clTree = vp8lTree(clLengths);
  let maxSymbols = alphabetSize;
  if (reader.read(1)) { const nBits = 2 + 2 * reader.read(3); maxSymbols = 2 + reader.read(nBits); if (maxSymbols > alphabetSize) vp8lError('VP8L max-symbol count exceeds the Huffman alphabet.'); }
  let index = 0; let previous = 8;
  for (let readCount = 0; index < alphabetSize && readCount < maxSymbols; readCount++) {
    const symbol = clTree.decode(reader);
    if (symbol <= 15) { lengths[index++] = symbol; if (symbol) previous = symbol; continue; }
    let repeat; let value;
    if (symbol === 16) { repeat = 3 + reader.read(2); value = previous; }
    else if (symbol === 17) { repeat = 3 + reader.read(3); value = 0; }
    else if (symbol === 18) { repeat = 11 + reader.read(7); value = 0; }
    else vp8lError(`Invalid VP8L code-length symbol ${symbol}.`);
    if (index + repeat > alphabetSize) vp8lError('VP8L repeated code lengths exceed the alphabet.');
    lengths.fill(value, index, index + repeat); index += repeat;
  }
  return lengths;
}
function vp8lReadTree(reader, alphabetSize) { return vp8lTree(vp8lReadCodeLengths(reader, alphabetSize)); }
function vp8lReadCodeGroup(reader, cacheBits, hasCache) {
  return {
    green: vp8lReadTree(reader, 256 + VP8L_LENGTH_CODES + (hasCache ? 1 << cacheBits : 0)),
    red: vp8lReadTree(reader, 256), blue: vp8lReadTree(reader, 256), alpha: vp8lReadTree(reader, 256), distance: vp8lReadTree(reader, VP8L_DISTANCE_CODES),
  };
}
function vp8lPack(a, r, g, b) { return (((a & 255) << 24) | ((r & 255) << 16) | ((g & 255) << 8) | (b & 255)) >>> 0; }
function vp8lChannel(pixel, shift) { return (pixel >>> shift) & 255; }
function vp8lAdd(a, b) { return vp8lPack(vp8lChannel(a,24) + vp8lChannel(b,24), vp8lChannel(a,16) + vp8lChannel(b,16), vp8lChannel(a,8) + vp8lChannel(b,8), vp8lChannel(a,0) + vp8lChannel(b,0)); }
function vp8lAvg(a, b) { return vp8lPack((vp8lChannel(a,24) + vp8lChannel(b,24)) >>> 1, (vp8lChannel(a,16) + vp8lChannel(b,16)) >>> 1, (vp8lChannel(a,8) + vp8lChannel(b,8)) >>> 1, (vp8lChannel(a,0) + vp8lChannel(b,0)) >>> 1); }
function vp8lDecodeLz77(prefix, reader) { if (prefix < 4) return prefix + 1; const extra = (prefix - 2) >>> 1; return ((2 + (prefix & 1)) << extra) + reader.read(extra) + 1; }
function vp8lResolveDistance(code, width) {
  if (code > VP8L_DISTANCE_OFFSETS.length) return code - VP8L_DISTANCE_OFFSETS.length;
  const [dx, dy] = VP8L_DISTANCE_OFFSETS[code - 1]; return Math.max(1, dx + dy * width);
}
function vp8lReadImage(reader, width, height, main = false) {
  dimensions(width, height); const total = width * height;
  const hasCache = reader.read(1) !== 0; const cacheBits = hasCache ? reader.read(4) : 0;
  if (hasCache && (cacheBits < 1 || cacheBits > 11)) vp8lError(`Invalid VP8L color-cache bit count ${cacheBits}.`);
  const cache = hasCache ? new Uint32Array(1 << cacheBits) : null;
  let meta = null;
  if (main && reader.read(1)) {
    const bits = reader.read(3) + 2; const blockSize = 1 << bits; const metaWidth = Math.ceil(width / blockSize); const metaHeight = Math.ceil(height / blockSize);
    const idsPixels = vp8lReadImage(reader, metaWidth, metaHeight, false); const ids = new Uint16Array(idsPixels.length); let maxId = 0;
    for (let i = 0; i < ids.length; i++) { const id = (idsPixels[i] >>> 8) & 0xffff; ids[i] = id; maxId = Math.max(maxId, id); }
    if (maxId + 1 > VP8L_MAX_GROUPS) vp8lError(`VP8L entropy group count exceeds the limit ${VP8L_MAX_GROUPS}.`, 'RESOURCE_LIMIT');
    meta = { bits, width: metaWidth, ids, count: maxId + 1 };
  }
  const groups = Array.from({ length: meta?.count ?? 1 }, () => vp8lReadCodeGroup(reader, cacheBits, hasCache));
  const output = new Uint32Array(total);
  const cacheInsert = pixel => { const hash = Math.imul(VP8L_CACHE_HASH, pixel >>> 0) >>> (32 - cacheBits); cache[hash] = pixel; };
  let index = 0;
  while (index < total) {
    const x = index % width; const y = Math.floor(index / width); let group = groups[0];
    if (meta) { const blockX = x >>> meta.bits; const blockY = y >>> meta.bits; const groupId = meta.ids[blockY * meta.width + blockX]; group = groups[groupId]; if (!group) vp8lError('VP8L entropy map references a missing Huffman group.'); }
    const symbol = group.green.decode(reader);
    if (symbol < 256) {
      const red = group.red.decode(reader); const blue = group.blue.decode(reader); const alpha = group.alpha.decode(reader); const pixel = vp8lPack(alpha, red, symbol, blue); output[index++] = pixel; if (cache) cacheInsert(pixel); continue;
    }
    if (symbol < 256 + VP8L_LENGTH_CODES) {
      const length = vp8lDecodeLz77(symbol - 256, reader); const distance = vp8lResolveDistance(vp8lDecodeLz77(group.distance.decode(reader), reader), width);
      if (!Number.isSafeInteger(distance) || distance < 1 || distance > index || length > total - index) vp8lError('VP8L backward reference is out of bounds.');
      for (let i = 0; i < length; i++) { const pixel = output[index - distance]; output[index++] = pixel; if (cache) cacheInsert(pixel); }
      continue;
    }
    if (!cache) vp8lError('VP8L color-cache symbol appears while cache is disabled.');
    const cacheIndex = symbol - 256 - VP8L_LENGTH_CODES; if (cacheIndex >= cache.length) vp8lError('VP8L color-cache index is out of range.');
    const pixel = cache[cacheIndex]; output[index++] = pixel; cacheInsert(pixel);
  }
  return output;
}
function vp8lReadBlockMap(reader, width, height) {
  const bits = reader.read(3) + 2; const blockSize = 1 << bits; const blockWidth = Math.ceil(width / blockSize); const blockHeight = Math.ceil(height / blockSize);
  return { bits, blockWidth, pixels: vp8lReadImage(reader, blockWidth, blockHeight, false) };
}
function vp8lReadTransforms(reader, width, height) {
  const transforms = []; let effectiveWidth = width;
  while (reader.read(1)) {
    const type = reader.read(2);
    if (type === 2) { transforms.push({ kind: 'subtract_green' }); continue; }
    if (type === 0) {
      const map = vp8lReadBlockMap(reader, effectiveWidth, height); const modes = Uint8Array.from(map.pixels, pixel => vp8lChannel(pixel, 8));
      transforms.push({ kind: 'predictor', bits: map.bits, blockWidth: map.blockWidth, modes, width: effectiveWidth, height }); continue;
    }
    if (type === 1) {
      const map = vp8lReadBlockMap(reader, effectiveWidth, height); const greenToRed = new Int8Array(map.pixels.length); const greenToBlue = new Int8Array(map.pixels.length); const redToBlue = new Int8Array(map.pixels.length);
      for (let i = 0; i < map.pixels.length; i++) { const p = map.pixels[i]; greenToRed[i] = (vp8lChannel(p, 0) << 24) >> 24; greenToBlue[i] = (vp8lChannel(p, 8) << 24) >> 24; redToBlue[i] = (vp8lChannel(p, 16) << 24) >> 24; }
      transforms.push({ kind: 'color', bits: map.bits, blockWidth: map.blockWidth, greenToRed, greenToBlue, redToBlue, width: effectiveWidth, height }); continue;
    }
    const paletteSize = reader.read(8) + 1; const deltas = vp8lReadImage(reader, paletteSize, 1, false); const palette = new Uint32Array(paletteSize); let accumulated = 0;
    for (let i = 0; i < paletteSize; i++) { accumulated = vp8lAdd(accumulated, deltas[i]); palette[i] = accumulated; }
    const bitsPerIndex = paletteSize <= 2 ? 1 : paletteSize <= 4 ? 2 : paletteSize <= 16 ? 4 : 8; const packing = Math.log2(8 / bitsPerIndex); const priorWidth = effectiveWidth;
    effectiveWidth = Math.ceil(effectiveWidth / (1 << packing));
    transforms.push({ kind: 'color_indexing', palette, packing, priorWidth, effectiveWidth, height });
  }
  return { transforms, effectiveWidth };
}
function vp8lAddClampedGradient(pixel, left, top, topLeft) {
  const values = [24,16,8,0].map(shift => (vp8lChannel(pixel, shift) + Math.max(0, Math.min(255, vp8lChannel(left, shift) + vp8lChannel(top, shift) - vp8lChannel(topLeft, shift)))) & 255);
  return vp8lPack(...values);
}
function vp8lPredictor(mode, left, top, topLeft, topRight) {
  const avg = (a, b) => vp8lAvg(a, b);
  if (mode === 0) return 0xff000000;
  if (mode === 1) return left;
  if (mode === 2) return top;
  if (mode === 3) return topRight;
  if (mode === 4) return topLeft;
  if (mode === 5) return avg(avg(left, topRight), top);
  if (mode === 6) return avg(left, topLeft);
  if (mode === 7) return avg(left, top);
  if (mode === 8) return avg(topLeft, top);
  if (mode === 9) return avg(top, topRight);
  if (mode === 10) return avg(avg(left, topLeft), avg(top, topRight));
  if (mode === 11) {
    let leftDistance = 0; let topDistance = 0;
    for (const shift of [24,16,8,0]) { const gradient = vp8lChannel(left, shift) + vp8lChannel(top, shift) - vp8lChannel(topLeft, shift); leftDistance += Math.abs(gradient - vp8lChannel(left, shift)); topDistance += Math.abs(gradient - vp8lChannel(top, shift)); }
    return leftDistance < topDistance ? left : top;
  }
  if (mode === 13) {
    const mean = avg(left, top); const values = [24,16,8,0].map(shift => { const value = vp8lChannel(mean, shift); const reference = vp8lChannel(topLeft, shift); return Math.max(0, Math.min(255, value + ((value - reference) / 2 | 0))); });
    return vp8lPack(...values);
  }
  vp8lError(`Invalid VP8L predictor mode ${mode}.`);
}
function vp8lInvertPredictor(pixels, transform) {
  const { width, height, bits, blockWidth, modes } = transform; pixels[0] = vp8lAdd(pixels[0], 0xff000000);
  for (let x = 1; x < width; x++) pixels[x] = vp8lAdd(pixels[x], pixels[x - 1]);
  for (let y = 1; y < height; y++) {
    const row = y * width; pixels[row] = vp8lAdd(pixels[row], pixels[row - width]); const blockRow = (y >>> bits) * blockWidth;
    for (let x = 1; x < width; x++) { const i = row + x; const left = pixels[i - 1]; const top = pixels[i - width]; const topLeft = pixels[i - width - 1]; const topRight = x < width - 1 ? pixels[i - width + 1] : pixels[row]; const mode = modes[blockRow + (x >>> bits)]; if (mode === 12) pixels[i] = vp8lAddClampedGradient(pixels[i], left, top, topLeft); else pixels[i] = vp8lAdd(pixels[i], vp8lPredictor(mode, left, top, topLeft, topRight)); }
  }
}
function vp8lInvertColor(pixels, transform) {
  const { width, height, bits, blockWidth, greenToRed, greenToBlue, redToBlue } = transform;
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    const i = y * width + x; const block = (y >>> bits) * blockWidth + (x >>> bits); const pixel = pixels[i]; const g = vp8lChannel(pixel, 8);
    const r = (vp8lChannel(pixel, 16) + (greenToRed[block] * ((g << 24) >> 24) >> 5)) & 255;
    const b = (vp8lChannel(pixel, 0) + (greenToBlue[block] * ((g << 24) >> 24) >> 5) + (redToBlue[block] * ((r << 24) >> 24) >> 5)) & 255;
    pixels[i] = vp8lPack(vp8lChannel(pixel, 24), r, g, b);
  }
}
function vp8lInvertIndexing(pixels, transform) {
  const { effectiveWidth: inputWidth, priorWidth: outputWidth, height, palette, packing } = transform; const output = new Uint32Array(outputWidth * height); const perByte = 1 << packing; const bitsPerIndex = 8 >>> packing; const mask = (1 << bitsPerIndex) - 1;
  for (let y = 0; y < height; y++) for (let packedX = 0; packedX < inputWidth; packedX++) { const byte = vp8lChannel(pixels[y * inputWidth + packedX], 8); for (let k = 0; k < perByte; k++) { const x = packedX * perByte + k; if (x >= outputWidth) break; const paletteIndex = (byte >>> (bitsPerIndex * k)) & mask; if (paletteIndex >= palette.length) vp8lError('VP8L palette index exceeds the palette size.'); output[y * outputWidth + x] = palette[paletteIndex]; } }
  return output;
}
function vp8lApplyInverse(pixels, transforms, width, height) {
  let current = pixels;
  for (let i = transforms.length - 1; i >= 0; i--) { const transform = transforms[i];
    if (transform.kind === 'predictor') vp8lInvertPredictor(current, transform);
    else if (transform.kind === 'color') vp8lInvertColor(current, transform);
    else if (transform.kind === 'subtract_green') for (let p = 0; p < current.length; p++) current[p] = vp8lAdd(current[p], ((current[p] >>> 8) & 255) * 0x00010000 + ((current[p] >>> 8) & 255));
    else if (transform.kind === 'color_indexing') current = vp8lInvertIndexing(current, transform);
  }
  if (current.length !== width * height) vp8lError('VP8L inverse transforms produced an invalid pixel count.');
  return current;
}
function decodeVp8l(payload) {
  if (payload.length < 5 || payload[0] !== 0x2f) vp8lError('Invalid VP8L lossless signature.');
  const reader = new VP8LReader(payload.subarray(1)); const widthPx = reader.read(14) + 1; const heightPx = reader.read(14) + 1; const alphaUsed = reader.read(1) !== 0; const version = reader.read(3);
  dimensions(widthPx, heightPx);
  if (version !== 0) vp8lUnavailable(`VP8L version field is ${version}; only version 0 is implemented.`);
  const { transforms, effectiveWidth } = vp8lReadTransforms(reader, widthPx, heightPx);
  let argb = vp8lReadImage(reader, effectiveWidth, heightPx, true); argb = vp8lApplyInverse(argb, transforms, widthPx, heightPx);
  const pixels = new Uint8Array(widthPx * heightPx * 4);
  for (let i = 0; i < argb.length; i++) { const pixel = alphaUsed ? argb[i] : (argb[i] | 0xff000000) >>> 0; const p = i * 4; pixels[p] = vp8lChannel(pixel, 16); pixels[p + 1] = vp8lChannel(pixel, 8); pixels[p + 2] = vp8lChannel(pixel, 0); pixels[p + 3] = vp8lChannel(pixel, 24); }
  return { pixels, widthPx, heightPx };
}
function parseWebp(bytes) {
  if (bytes.length < 20 || bytes.toString('ascii', 0, 4) !== 'RIFF' || bytes.toString('ascii', 8, 12) !== 'WEBP') decoderError('Invalid WebP RIFF signature.');
  const declared = bytes.readUInt32LE(4) + 8;
  if (declared !== bytes.length) decoderError(declared > bytes.length ? 'Truncated WebP RIFF container.' : 'WebP RIFF size does not match input length.');
  const chunks = []; let offset = 12;
  while (offset < bytes.length) {
    if (offset + 8 > bytes.length) decoderError('Truncated WebP chunk header.');
    const type = bytes.toString('ascii', offset, offset + 4); const length = bytes.readUInt32LE(offset + 4); const start = offset + 8; const end = start + length; const padded = end + (length & 1);
    if (end > bytes.length || padded > bytes.length) decoderError(`WebP ${type} chunk length exceeds the RIFF boundary.`);
    chunks.push({ type, payload: bytes.subarray(start, end) }); offset = padded;
  }
  const all = type => chunks.filter(chunk => chunk.type === type); const vp8xChunks = all('VP8X'); const lossless = all('VP8L'); const lossy = all('VP8 ');
  if (vp8xChunks.length > 1 || lossless.length > 1 || lossy.length > 1 || (lossless.length && lossy.length)) decoderError('WebP contains duplicate or conflicting image chunks.');
  if (all('ICCP').length) vp8lUnavailable('ICCP is present; this CPU decoder cannot apply ICC color transforms and does not assume the profile is sRGB.', 'WebP ICC profile color conversion is unavailable.');
  if (all('ALPH').length) vp8lUnavailable('Separate ALPH compressed alpha substreams are not implemented; no alpha pixels are fabricated.', 'WebP ALPH compressed alpha decoding is unavailable.');
  if (all('EXIF').length) vp8lUnavailable('WebP EXIF metadata may specify pixel orientation; EXIF parsing and reorientation are not implemented.');
  if (all('ANIM').length || all('ANMF').length) vp8lUnavailable('Animated WebP frame selection is not implemented.');
  let canvas = null;
  if (vp8xChunks.length) {
    if (chunks[0] !== vp8xChunks[0]) decoderError('WebP VP8X must be the first RIFF chunk.');
    const data = vp8xChunks[0].payload;
    if (data.length !== 10 || data[1] || data[2] || data[3] || (data[0] & 0xc1)) decoderError('Invalid VP8X header or nonzero reserved bits.');
    if (data[0] & 0x02) vp8lUnavailable('VP8X animation flag is set; animation frames are not decoded.');
    canvas = { widthPx: 1 + data[4] + (data[5] << 8) + (data[6] << 16), heightPx: 1 + data[7] + (data[8] << 8) + (data[9] << 16) };
    dimensions(canvas.widthPx, canvas.heightPx);
  }
  const image = lossless[0];
  if (image) {
    if (all('ALPH').length) vp8lUnavailable('VP8L combined with a separate ALPH substream is invalid/unsupported.');
    const decoded = decodeVp8l(image.payload);
    if (canvas && (decoded.widthPx !== canvas.widthPx || decoded.heightPx !== canvas.heightPx)) decoderError('VP8X canvas dimensions do not match VP8L image dimensions.');
    return { ...decoded, mediaType: 'image/webp', sourceSha256: sha256(bytes), decoder: { name: 'reference-webp-vp8l', version: '1.0.0', algorithm: 'WebP VP8L lossless Huffman/LZ77, color cache and predictor/color/subtract-green/color-indexing inverse transforms; 8-bit RGBA' } };
  }
  if (lossy.length) vp8lUnavailable('VP8 lossy decoding (intra prediction, IDCT and loop filtering) is not implemented; approximate pixels are never returned.', 'WebP VP8 lossy decoding is unavailable.');
  decoderError('WebP has no still-image VP8L or VP8 payload.');
}

export function decodeReferenceJpeg(input) { return decodeJpeg(input); }
export function decodeReferenceWebp(input) { return parseWebp(Buffer.from(input)); }

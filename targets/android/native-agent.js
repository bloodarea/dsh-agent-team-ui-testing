import Java from 'frida-java-bridge';

'use strict';

// Runs inside the authorized Android process through Frida. All values that
// leave this script are plain JSON; NativePointer instances never cross RPC.
const state = { search: null, freezes: new Map(), hooks: new Map(), patches: new Map(), next: 1 };

const TYPES = {
  i8: { size: 1, read: p => p.readS8(), write: (p, v) => p.writeS8(v), set: (d, v) => d.setInt8(0, v) },
  u8: { size: 1, read: p => p.readU8(), write: (p, v) => p.writeU8(v), set: (d, v) => d.setUint8(0, v) },
  i16: { size: 2, read: p => p.readS16(), write: (p, v) => p.writeS16(v), set: (d, v) => d.setInt16(0, v, true) },
  u16: { size: 2, read: p => p.readU16(), write: (p, v) => p.writeU16(v), set: (d, v) => d.setUint16(0, v, true) },
  i32: { size: 4, read: p => p.readS32(), write: (p, v) => p.writeS32(v), set: (d, v) => d.setInt32(0, v, true) },
  u32: { size: 4, read: p => p.readU32(), write: (p, v) => p.writeU32(v), set: (d, v) => d.setUint32(0, v, true) },
  i64: { size: 8, read: p => p.readS64().toString(), write: (p, v) => p.writeS64(v), set: (d, v) => d.setBigInt64(0, BigInt(v), true) },
  u64: { size: 8, read: p => p.readU64().toString(), write: (p, v) => p.writeU64(v), set: (d, v) => d.setBigUint64(0, BigInt(v), true) },
  f32: { size: 4, read: p => p.readFloat(), write: (p, v) => p.writeFloat(v), set: (d, v) => d.setFloat32(0, v, true) },
  f64: { size: 8, read: p => p.readDouble(), write: (p, v) => p.writeDouble(v), set: (d, v) => d.setFloat64(0, v, true) },
};

function fail(message) { throw new Error(message); }
function nextId(prefix) { return prefix + '-' + state.next++; }
function typeOf(type) { const t = TYPES[type]; if (!t) fail('不支持的数据类型：' + type); return t; }
function finite(value) { if (typeof value !== 'number' || !Number.isFinite(value)) fail('value 必须是有限数字'); return value; }
function addr(text, name) {
  if (typeof text !== 'string' || !text.trim()) fail(name + ' 需要地址字符串');
  const value = text.trim();
  let p;
  if (/^0x[0-9a-f]+$/iu.test(value)) p = ptr(value);
  else if (/^[0-9]+$/u.test(value)) {
    try { p = ptr(BigInt(value).toString(16)); } catch (_) { p = ptr(Number(value).toString(16)); }
  } else fail(name + ' 地址无效');
  return p;
}
function bytesOf(value) {
  if (value instanceof Uint8Array) return value;
  if (value instanceof ArrayBuffer) return new Uint8Array(value);
  return new Uint8Array(value);
}
function hexOf(bytes) { return Array.from(bytes).map(b => b.toString(16).padStart(2, '0')).join(''); }
function parseHex(hex, max) {
  if (typeof hex !== 'string' || !hex.length || hex.length > max * 2 || !/^(?:[0-9a-f]{2})+$/iu.test(hex)) fail('hex 无效或过长');
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return out;
}
function encode(type, value) {
  const t = typeOf(type);
  finite(value);
  if ((type === 'i64' || type === 'u64') && !Number.isSafeInteger(value)) fail('64 位扫描值必须在安全整数范围内');
  const buffer = new ArrayBuffer(t.size);
  t.set(new DataView(buffer), value);
  return new Uint8Array(buffer);
}
function same(a, b) {
  if (typeof a === 'number' && typeof b === 'number') return a === b || (Number.isNaN(a) && Number.isNaN(b));
  return String(a) === String(b);
}
function numericValue(type, value) {
  const t = typeOf(type);
  if (typeof value === 'number') return value;
  return Number(value);
}
function rangeOf(p) { return Process.findRangeByAddress(p); }
function readableRanges() {
  const rows = new Map();
  for (const protection of ['r--', 'rw-', 'r-x', 'rwx']) {
    try {
      for (const range of Process.enumerateRanges(protection)) {
        rows.set(range.base.toString() + ':' + range.size, range);
      }
    } catch (_) { /* exact protection may not be enumerable on some ports */ }
  }
  return [...rows.values()].filter(r => r.protection.indexOf('r') === 0);
}
function rangePlan(args) {
  const writableOnly = args.writableOnly !== false;
  const start = args.rangeStart === undefined ? null : addr(args.rangeStart, 'rangeStart');
  const end = args.rangeEnd === undefined ? null : addr(args.rangeEnd, 'rangeEnd');
  if (start && end && start.compare(end) >= 0) fail('rangeStart 必须小于 rangeEnd');
  const ranges = readableRanges().filter(r => r.protection.indexOf('r') === 0
    && (!writableOnly || r.protection.indexOf('w') === 1));
  const planned = [];
  for (const range of ranges.sort((a, b) => Number(Boolean(a.file)) - Number(Boolean(b.file)) || a.base.compare(b.base))) {
    let base = range.base;
    let finish = range.base.add(range.size);
    if (start && base.compare(start) < 0) base = start;
    if (end && finish.compare(end) > 0) finish = end;
    if (base.compare(finish) >= 0) continue;
    planned.push({ base, size: finish.sub(base).toUInt32 ? finish.sub(base).toUInt32() : Number(finish.sub(base).toString()), protection: range.protection, file: range.file || null });
  }
  return planned;
}
function toNumberPointer(p) { return Number(p.toString()); }
function aligned(p, size) { return size <= 1 ? true : p.and(ptr(size - 1)).isNull(); }
function readCurrent(p, type) { return typeOf(type).read(p); }
function readBytes(p, length) {
  const buffer = p.readByteArray(length);
  if (!buffer) fail('无法读取目标内存');
  return new Uint8Array(buffer);
}
function writeBytes(p, bytes) {
  const range = rangeOf(p);
  if (!range) fail('目标地址没有可用的内存范围');
  if (range.protection.indexOf('x') >= 0) {
    Memory.patchCode(p, bytes.length, code => code.writeByteArray(Array.from(bytes)));
  } else {
    if (range.protection.indexOf('w') < 0) {
      const page = Process.pageSize;
      const offset = p.and(ptr(page - 1)).toUInt32();
      const start = p.sub(offset);
      const span = Math.ceil((offset + bytes.length) / page) * page;
      const protection = range.protection[0] + 'w' + (range.protection[2] === 'x' ? 'x' : '-');
      Memory.protect(start, span, protection);
      try { p.writeByteArray(Array.from(bytes)); }
      finally { Memory.protect(start, span, range.protection); }
    } else p.writeByteArray(Array.from(bytes));
  }
}

const utf8 = {
  encode(value) {
    const out = [];
    for (let i = 0; i < value.length; i++) {
      let c = value.charCodeAt(i);
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xc0 | (c >> 6), 0x80 | (c & 63));
      else if (c >= 0xd800 && c <= 0xdbff && i + 1 < value.length) {
        const next = value.charCodeAt(++i);
        const cp = 0x10000 + ((c & 0x3ff) << 10) + (next & 0x3ff);
        out.push(0xf0 | (cp >> 18), 0x80 | ((cp >> 12) & 63), 0x80 | ((cp >> 6) & 63), 0x80 | (cp & 63));
      } else out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    }
    return Uint8Array.from(out);
  },
  decode(bytes) {
    let out = '';
    for (let i = 0; i < bytes.length;) {
      const c = bytes[i++];
      if (c < 0x80) out += String.fromCharCode(c);
      else if (c < 0xe0) out += String.fromCharCode(((c & 31) << 6) | (bytes[i++] & 63));
      else if (c < 0xf0) out += String.fromCharCode(((c & 15) << 12) | ((bytes[i++] & 63) << 6) | (bytes[i++] & 63));
      else {
        const cp = ((c & 7) << 18) | ((bytes[i++] & 63) << 12) | ((bytes[i++] & 63) << 6) | (bytes[i++] & 63);
        out += String.fromCodePoint(cp);
      }
    }
    return out;
  },
};

function noSearch() { fail('尚未开始数值搜索'); }
function searchResult(includePreview) {
  const s = state.search;
  if (!s) return { active: false, candidates: 0 };
  return { active: true, searchId: s.id, type: s.type, value: s.value, operation: s.operation,
    candidates: s.candidates.length, truncated: s.truncated, scannedBytes: s.scannedBytes, ranges: s.ranges,
    elapsedMs: s.elapsedMs || 0, ...(includePreview ? { values: s.candidates.slice(0, includePreview).map(item => ({ address: item.address.toString(), value: item.lastValue })) } : {}) };
}
function searchStart(args) {
  const type = args.type || 'i32';
  const value = finite(args.value);
  const t = typeOf(type);
  const encoded = encode(type, value);
  const pattern = Array.from(encoded).map(b => b.toString(16).padStart(2, '0')).join(' ');
  const maxBytes = args.maxBytes === undefined ? 128 * 1024 * 1024 : Math.max(1, Math.min(512 * 1024 * 1024, args.maxBytes));
  const maxResults = args.maxResults === undefined ? 100000 : Math.max(1, Math.min(1000000, args.maxResults));
  const alignment = args.alignment === undefined ? t.size : Math.max(1, Math.min(8, args.alignment));
  const started = Date.now();
  let remaining = maxBytes, scanned = 0, truncated = false, ranges = 0;
  const rangesPlan = rangePlan({ ...args, writableOnly: args.writableOnly !== false });
  const candidates = [];
  for (const range of rangesPlan) {
    if (remaining <= 0) break;
    const size = Math.min(range.size, remaining);
    if (size < t.size) continue;
    let matches;
    try { matches = Memory.scanSync(range.base, size, pattern); } catch (_) { continue; }
    ranges++;
    scanned += size;
    remaining -= size;
    for (const match of matches) {
      if (!aligned(match.address, alignment)) continue;
      let current;
      try { current = readCurrent(match.address, type); } catch (_) { continue; }
      if (!same(current, value)) continue;
      if (candidates.length >= maxResults) { truncated = true; break; }
      candidates.push({ address: match.address, lastValue: current });
    }
    if (truncated) break;
  }
  state.search = { id: nextId('search'), type, value, operation: 'start', candidates, truncated, scannedBytes: scanned, ranges, elapsedMs: Date.now() - started };
  return searchResult(12);
}
function searchRefine(args) {
  const s = state.search;
  if (!s) noSearch();
  const operation = args.operation || 'equal';
  if (!['equal', 'changed', 'unchanged', 'greater', 'less'].includes(operation)) fail('不支持的筛选操作');
  const needs = ['equal', 'greater', 'less'].includes(operation);
  const wanted = needs ? finite(args.value) : null;
  const kept = [];
  for (const item of s.candidates) {
    let current;
    try { current = readCurrent(item.address, s.type); } catch (_) { continue; }
    let ok;
    if (operation === 'equal') ok = same(current, wanted);
    else if (operation === 'changed') ok = !same(current, item.lastValue);
    else if (operation === 'unchanged') ok = same(current, item.lastValue);
    else ok = operation === 'greater' ? numericValue(s.type, current) > wanted : numericValue(s.type, current) < wanted;
    if (ok) kept.push({ address: item.address, lastValue: current });
  }
  s.candidates = kept;
  s.operation = operation;
  if (needs) s.value = wanted;
  return searchResult(12);
}
function memoryRead(args) {
  const p = addr(args.address, 'address');
  const range = rangeOf(p);
  if (!range) fail('目标地址没有可用的内存范围');
  const type = args.type || 'i32';
  if (type === 'bytes' || type === 'utf8') {
    const length = args.length === undefined ? 64 : Math.max(1, Math.min(4096, args.length));
    const bytes = readBytes(p, length);
    return { address: p.toString(), type, length, hex: hexOf(bytes), ...(type === 'utf8' ? { value: utf8.decode(bytes) } : {}),
      range: { base: range.base.toString(), size: range.size, protection: range.protection } };
  }
  const t = typeOf(type);
  return { address: p.toString(), type, value: readCurrent(p, type), size: t.size,
    range: { base: range.base.toString(), size: range.size, protection: range.protection } };
}
function memoryWrite(args) {
  const p = addr(args.address, 'address');
  const type = args.type || 'i32';
  let bytes;
  if (type === 'bytes') bytes = parseHex(args.hex, 256);
  else if (type === 'utf8') {
    if (typeof args.text !== 'string' || !args.text.length || args.text.length > 1024) fail('utf8 写入需要 1–1024 个字符的 text');
    bytes = utf8.encode(args.text);
  } else bytes = encode(type, finite(args.value));
  const range = rangeOf(p);
  if (!range) fail('目标地址没有可用的内存范围');
  const before = readBytes(p, bytes.length);
  writeBytes(p, bytes);
  const after = readBytes(p, bytes.length);
  if (hexOf(before) === hexOf(after) && before.length && hexOf(after) !== hexOf(bytes)) fail('写入回读不一致');
  if (hexOf(after) !== hexOf(bytes)) fail('写入回读不一致');
  return { address: p.toString(), type, length: bytes.length, before: hexOf(before), after: hexOf(after),
    verified: true, range: { base: range.base.toString(), size: range.size, protection: range.protection } };
}
function freezeSet(args) {
  const p = addr(args.address, 'address');
  const type = args.type || 'i32';
  const value = finite(args.value);
  const bytes = encode(type, value);
  writeBytes(p, bytes);
  const existing = [...state.freezes.values()].find(item => item.address.equals(p) && item.type === type);
  if (existing) {
    existing.value = value;
    return freezeSummary(existing);
  }
  const t = typeOf(type);
  const entry = { id: nextId('freeze'), address: p, type, value, bytes, writes: 1, errors: 0,
    createdAt: Date.now(), timer: null };
  entry.timer = setInterval(() => {
    try { entry.address.writeByteArray(Array.from(entry.bytes)); entry.writes++; }
    catch (e) { entry.errors++; }
  }, 50);
  state.freezes.set(entry.id, entry);
  return freezeSummary(entry);
}
function freezeSummary(entry) {
  return { freezeId: entry.id, address: entry.address.toString(), type: entry.type, value: entry.value,
    writes: entry.writes, errors: entry.errors, intervalMs: 50 };
}
function freezeClear(id) {
  let cleared = 0;
  for (const [key, entry] of [...state.freezes.entries()]) {
    if (id && key !== id) continue;
    clearInterval(entry.timer);
    state.freezes.delete(key);
    cleared++;
  }
  if (id && !cleared) fail('未找到冻结项：' + id);
  return { cleared, active: [...state.freezes.values()].map(freezeSummary) };
}

function scanPointerSlots(sought, args, deadline) {
  const maxOffset = args.maxOffset === undefined ? 256 : Math.max(0, Math.min(4096, args.maxOffset));
  const limit = args.maxResults === undefined ? 1000 : Math.max(1, Math.min(100000, args.maxResults));
  const outer = 2 * maxOffset + 2;
  const wild = Math.max(1, Math.min(4, Math.ceil(Math.log2(outer) / 8)));
  const pattern = address => {
    const bytes = [];
    for (let i = 0; i < 8; i++) bytes.push(i < wild ? '??' : address.shr(i * 8).and(ptr(0xff)).toUInt32().toString(16).padStart(2, '0'));
    return bytes.join(' ');
  };
  const bounds = [sought.sub(maxOffset), sought.add(maxOffset)];
  const patterns = [...new Set(bounds.map(pattern))];
  const ranges = rangePlan({ ...args, writableOnly: args.writableOnly !== false });
  let budget = args.maxBytes === undefined ? 128 * 1024 * 1024 : Math.max(1, Math.min(512 * 1024 * 1024, args.maxBytes));
  const hits = new Map();
  for (const range of ranges) {
    if (Date.now() > deadline) fail('指针链扫描超时；请缩小 rangeStart/rangeEnd 或 maxBytes');
    if (budget <= 0 || hits.size >= limit) break;
    const size = Math.min(range.size, budget);
    for (const pat of patterns) {
      let matches;
      try { matches = Memory.scanSync(range.base, size, pat); } catch (_) { continue; }
      for (const match of matches) {
        if (!aligned(match.address, Process.pointerSize)) continue;
        let value;
        try { value = match.address.readPointer(); } catch (_) { continue; }
        // Signed distance check without relying on 64-bit Number precision.
        let diff;
        try { diff = BigInt(sought.toString()) - BigInt(value.toString()); } catch (_) { diff = delta.toInt32(); }
        if (diff < -maxOffset || diff > maxOffset) continue;
        hits.set(match.address.toString(), { slot: match.address, value, delta: Number(diff) });
        if (hits.size >= limit) break;
      }
      if (hits.size >= limit) break;
    }
    budget -= size;
  }
  return [...hits.values()];
}
function pointerResolve(args) {
  let base;
  if (typeof args.base === 'string' && args.base.includes('+') && !/^0x[0-9a-f]+$/iu.test(args.base)) {
    const match = /^([^+]+)\+(-?0x[0-9a-f]+|-?[0-9]+)$/iu.exec(args.base.trim());
    if (!match) fail('base 必须是地址或“模块名+偏移”');
    const moduleBase = (Module.findBaseAddress ? Module.findBaseAddress(match[1]) : Module.getBaseAddress(match[1]));
    if (!moduleBase) fail('未找到模块：' + match[1]);
    base = moduleBase.add(match[2].startsWith('-') ? match[2] : match[2]);
  } else base = addr(args.base, 'base');
  const offsets = args.offsets;
  if (!Array.isArray(offsets) || !offsets.length || offsets.length > 16 || offsets.some(v => !Number.isInteger(v))) fail('offsets 需要 1–16 个整数');
  let address = base;
  const steps = [];
  for (let i = 0; i < offsets.length; i++) {
    address = address.add(offsets[i]);
    if (i < offsets.length - 1) {
      const range = rangeOf(address);
      if (!range || range.protection.indexOf('r') !== 0) fail('链中地址不可读：' + address);
      const pointer = address.readPointer();
      steps.push({ index: i, at: address.toString(), pointer: pointer.toString() });
      address = pointer;
    }
  }
  const result = { base: base.toString(), offsets, finalAddress: address.toString(), steps };
  if (args.valueType) {
    const range = rangeOf(address);
    if (!range) fail('最终地址不可读');
    result.valueType = args.valueType;
    result.value = readCurrent(address, args.valueType);
  }
  return result;
}
function pointerScan(args) {
  const target = addr(args.target, 'target');
  const depth = args.maxDepth === undefined ? 1 : Math.max(1, Math.min(4, args.maxDepth));
  const maxOffset = args.maxOffset === undefined ? 256 : Math.max(0, Math.min(4096, args.maxOffset));
  const limit = args.limit === undefined ? 10 : Math.max(1, Math.min(100, args.limit));
  const deadline = Date.now() + (args.timeoutMs === undefined ? 25000 : Math.max(1000, Math.min(60000, args.timeoutMs)));
  let frontier = [{ slot: target, chain: [], root: target }];
  for (let level = 0; level < depth; level++) {
    const next = [];
    const seen = new Set();
    for (const node of frontier) {
      const offsets = scanPointerSlots(node.slot, { ...args, maxOffset, maxResults: Math.max(limit * 8, 64) }, deadline);
      for (const hit of offsets) {
        const key = hit.slot.toString();
        if (seen.has(key)) continue;
        seen.add(key);
        // From root slot: deref once, then add delta ... ending at the original target.
        next.push({ slot: hit.slot, chain: [hit.delta, ...node.chain], root: hit.slot });
        if (next.length >= Math.max(limit * 8, 64)) break;
      }
      if (next.length >= Math.max(limit * 8, 64)) break;
    }
    frontier = next;
    if (!frontier.length) break;
  }
  const chains = frontier.slice(0, limit).map(node => ({
    root: node.root.toString(), offsets: [0, ...node.chain],
    resolveBase: node.root.toString(), finalAddress: target.toString(),
  }));
  return { target: target.toString(), maxDepth: depth, maxOffset, chains, candidateNodes: frontier.length,
    note: '根地址为绝对地址；resolve 时 base=root, offsets=[0,...]。只覆盖所列可写/可读范围与超时预算。' };
}

function safeValue(value) {
  if (value === null || value === undefined) return null;
  if (typeof value === 'number' || typeof value === 'string' || typeof value === 'boolean') return value;
  try {
    const text = String(value);
    return text.length > 240 ? text.slice(0, 237) + '…' : text;
  } catch (_) { return '<unprintable>'; }
}
function saveHookEvent(hook, event) {
  hook.events.push(event);
  while (hook.events.length > (hook.maxEvents || 20)) hook.events.shift();
}
function hookSummary(hook) {
  return { hookId: hook.id, kind: hook.kind, target: hook.target, count: hook.count, errors: hook.errors || 0,
    active: hook.active, calls: hook.events.slice(-(hook.maxEvents || 20)) };
}
function hookJava(args) {
  if (!args.className || !args.method) fail('Java Hook 需要 className 和 method');
  const hook = { id: nextId('hook'), kind: 'java', target: args.className + '.' + args.method, count: 0, errors: 0,
    events: [], active: true, maxEvents: args.maxEvents === undefined ? 20 : Math.max(1, Math.min(100, args.maxEvents)), members: [] };
  Java.perform(() => {
    const Cls = Java.use(args.className);
    let overloads = Cls[args.method].overloads;
    if (Array.isArray(args.overloads) && args.overloads.length) {
      overloads = overloads.filter(overload => {
        const sig = overload.argumentTypes.map(t => t.className).join(',');
        return args.overloads.some(want => want.replace(/\s+/gu, '') === sig.replace(/\s+/gu, ''));
      });
      if (!overloads.length) fail('未找到匹配的 Java 重载');
    }
    for (const overload of overloads) {
      const signature = overload.argumentTypes.map(t => t.className).join(',');
      overload.implementation = function () {
        const argsArray = Array.prototype.slice.call(arguments);
        let result;
        try {
          // The overload object is itself callable. With the bridge's pending
          // replacement tracked on the current thread this dispatches the
          // original JNI method without recursing into our replacement.
          result = overload.apply(this, argsArray);
        } catch (e) {
          hook.errors++;
          saveHookEvent(hook, { at: Date.now(), signature, args: argsArray.map(safeValue), threw: safeValue(e),
            stack: e && e.stack ? String(e.stack).slice(0, 900) : null });
          throw e;
        }
        hook.count++;
        saveHookEvent(hook, { at: Date.now(), signature, args: argsArray.slice(0, 8).map(safeValue), result: safeValue(result) });
        return result;
      };
      hook.members.push({ overload, signature });
    }
  });
  if (!hook.members.length) fail('未挂接到任何 Java 重载');
  state.hooks.set(hook.id, hook);
  return hookSummary(hook);
}
  function findExportAddress(moduleName, symbol) {
    // Frida 17 removed the static Module.findExportByName helper. Prefer the module
    // object's own lookup, then the global lookup, and only then the legacy helper.
    try {
      const module = Process.findModuleByName(moduleName);
      if (module && typeof module.findExportByName === 'function') {
        const address = module.findExportByName(symbol);
        if (address) return address;
      }
    } catch (_) { /* fall through */ }
    if (typeof Module.findGlobalExportByName === 'function') {
      try { const address = Module.findGlobalExportByName(symbol); if (address) return address; } catch (_) { /* fall through */ }
    }
    if (typeof Module.findExportByName === 'function') {
      try { return Module.findExportByName(moduleName, symbol); } catch (_) { /* not found */ }
    }
    return null;
  }

  function hookExport(args) {
    if (!args.module || !args.symbol) fail('export Hook 需要 module 和 symbol');
    const address = findExportAddress(args.module, args.symbol);
  if (!address) fail('未找到导出符号：' + args.module + '!' + args.symbol);
  const hook = { id: nextId('hook'), kind: 'export', target: args.module + '!' + args.symbol, count: 0, errors: 0,
    events: [], active: true, maxEvents: args.maxEvents === undefined ? 20 : Math.max(1, Math.min(100, args.maxEvents)), members: [] };
  const listener = Interceptor.attach(address, {
    onEnter(rawArgs) {
      this._dshArgs = [0, 1, 2, 3].map(i => { try { return rawArgs[i].toString(); } catch (_) { return null; } });
    },
    onLeave(retval) {
      hook.count++;
      saveHookEvent(hook, { at: Date.now(), args: this._dshArgs || [], result: retval.toString() });
    },
  });
  hook.members.push({ listener });
  state.hooks.set(hook.id, hook);
  return hookSummary(hook);
}
function hookAttach(args) {
  if (args.kind === 'java') return hookJava(args);
  if (args.kind === 'export') return hookExport(args);
  fail('hook kind 必须是 java 或 export');
}
function hookDetach(id) {
  const hook = state.hooks.get(id);
  if (!hook) fail('未找到 Hook：' + id);
  for (const member of hook.members) {
    if (hook.kind === 'java') {
      try { member.overload.implementation = null; } catch (_) { /* already restored */ }
    } else if (hook.kind === 'export') {
      try { member.listener.detach(); } catch (_) { }
    }
  }
  hook.active = false;
  state.hooks.delete(id);
  return hookSummary(hook);
}
function patchSummary(p) {
  return { patchId: p.id, address: p.address.toString(), length: p.before.length, before: hexOf(p.before),
    after: hexOf(p.after), current: hexOf(p.current), protection: p.protection, code: p.code,
    appliedAt: p.appliedAt, reverted: p.reverted === true };
}
function patchApply(args) {
  const p = addr(args.address, 'address');
  const bytes = parseHex(args.hex, 256);
  const range = rangeOf(p);
  if (!range) fail('目标地址没有可用的内存范围');
  const before = readBytes(p, bytes.length);
  writeBytes(p, bytes);
  const after = readBytes(p, bytes.length);
  if (hexOf(after) !== hexOf(bytes)) fail('补丁回读不一致');
  const entry = { id: nextId('patch'), address: p, before, after, current: after, protection: range.protection,
    code: range.protection.indexOf('x') >= 0, appliedAt: Date.now(), reverted: false };
  state.patches.set(entry.id, entry);
  return patchSummary(entry);
}
function patchRevert(id) {
  const entry = state.patches.get(id);
  if (!entry) fail('未找到补丁：' + id);
  writeBytes(entry.address, entry.before);
  entry.current = readBytes(entry.address, entry.before.length);
  entry.reverted = hexOf(entry.current) === hexOf(entry.before);
  if (!entry.reverted) fail('补丁恢复回读不一致');
  return patchSummary(entry);
}
function patchSelftest() {
  const arch = Process.arch;
  const code42 = arch === 'x64' ? [0xb8, 0x2a, 0x00, 0x00, 0x00, 0xc3]
    : arch === 'arm64' ? [0x40, 0x05, 0x80, 0x52, 0xc0, 0x03, 0x5f, 0xd6] : null;
  const code77 = arch === 'x64' ? [0xb8, 0x4d, 0x00, 0x00, 0x00, 0xc3]
    : arch === 'arm64' ? [0xa0, 0x09, 0x80, 0x52, 0xc0, 0x03, 0x5f, 0xd6] : null;
  if (!code42) fail('代码补丁自检不支持当前架构：' + arch);
  const page = Memory.alloc(Process.pageSize);
  if (!Memory.protect(page, Process.pageSize, 'rwx')) fail('无法分配可执行测试页');
  const writeCode = bytes => Memory.patchCode(page, bytes.length, code => code.writeByteArray(bytes));
  writeCode(code42);
  const fn = new NativeFunction(page, 'int', []);
  const first = fn();
  writeCode(code77);
  const patched = fn();
  writeCode(code42);
  const restored = fn();
  const ok = first === 42 && patched === 77 && restored === 42;
  return { arch, ok, first, patched, restored, page: page.toString(),
    note: '在目标进程内分配可执行页，写入 42 桩，改为 77，再恢复为 42；自检页保留到脚本卸载。' };
}

const handlers = {
  'system.info': () => ({ pid: Process.id, arch: Process.arch, pointerSize: Process.pointerSize, pageSize: Process.pageSize }),
  'search.start': searchStart,
  'search.refine': searchRefine,
  'search.list': args => { if (!state.search) noSearch(); return searchResult(args.limit === undefined ? 20 : Math.max(1, Math.min(100, args.limit))); },
  'search.reset': () => { state.search = null; return { reset: true }; },
  'memory.read': memoryRead,
  'memory.write': memoryWrite,
  'freeze.set': freezeSet,
  'freeze.list': () => ({ active: [...state.freezes.values()].map(freezeSummary) }),
  'freeze.clear': args => freezeClear(args.freezeId),
  'pointer.resolve': pointerResolve,
  'pointer.scan': pointerScan,
  'pointer.list': () => ({ available: true, note: 'pointer.list 不在设备留存历史；请使用 pointer.scan 返回的 chains。' }),
  'hook.attach': hookAttach,
  'hook.list': args => ({ hooks: [...state.hooks.values()].filter(h => !args.hookId || h.id === args.hookId).map(hookSummary) }),
  'hook.detach': args => hookDetach(args.hookId),
  'patch.apply': patchApply,
  'patch.revert': args => patchRevert(args.patchId),
  'patch.list': () => ({ patches: [...state.patches.values()].map(patchSummary) }),
  'patch.selftest': patchSelftest,
};
rpc.exports = {
  invoke(method, args) {
    const handler = handlers[method];
    if (!handler) throw new Error('未知的进程级操作：' + method);
    try { return handler(args || {}); }
    catch (error) { throw new Error(error && error.message ? error.message : String(error)); }
  },
};

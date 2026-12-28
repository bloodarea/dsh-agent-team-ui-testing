import { createHash, randomUUID } from 'node:crypto';
import { mkdir, readFile, rename, unlink, writeFile } from 'node:fs/promises';
import { createConnection, isIP } from 'node:net';
import path from 'node:path';
import { performance } from 'node:perf_hooks';
import { AndroidError } from './adb.js';

const TRANSPORT = { usb: 'USB', wifi: 'Wi-Fi', emulator: '模拟器' };
const PRESET_EMULATOR_PORTS = [16384, 5555, 62001];
const SERIAL_PATTERN = /^[a-z0-9\[][a-z0-9._:%\[\]-]{0,253}$/iu;
const HOST_PATTERN = /^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*$/iu;
const BOOT_ID_PATTERN = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/iu;
const BOOT_ID_PATH = '/proc/sys/kernel/random/boot_id';
// Some Android builds restrict procfs. A device-specific ID paired with the
// Android runtime's boot timestamp provides a second per-boot identity.
const IDENTITY_SCRIPT = `cat ${BOOT_ID_PATH} 2>/dev/null || ` +
  `printf 'android:%s:%s:%s\\n' "$(settings get secure android_id 2>/dev/null)" "$(getprop ro.boot.serialno)" "$(getprop ro.runtime.firstboot)"`;
const METADATA_SCRIPT = [
  IDENTITY_SCRIPT,
  'getprop ro.product.model',
  'getprop ro.build.version.release',
  'getprop ro.miui.ui.version.name',
  'getprop ro.mi.os.version.name',
  'getprop ro.kernel.qemu',
  'getprop ro.boot.qemu',
].map((command) => `${command};`).join(' ');

function hash(value) {
  return createHash('sha256').update(value).digest('hex');
}

function checkpoint(signal) {
  if (signal?.aborted) throw new AndroidError('ANDROID_ABORTED', 'Android 操作已取消。', 499);
}

function invalid(message) {
  throw new AndroidError('ANDROID_INVALID_ARGUMENT', message);
}

function notFound() {
  return new AndroidError('ANDROID_DEVICE_NOT_FOUND', '未找到该 Android 设备。', 404);
}

function stateError(auth) {
  if (auth === 'unauthorized') {
    return new AndroidError('ANDROID_DEVICE_UNAUTHORIZED', '请在 Android 设备上允许 USB 调试授权。', 403);
  }
  return new AndroidError('ANDROID_DEVICE_OFFLINE', 'Android 设备当前离线。', 409);
}

function parsePort(value) {
  const port = typeof value === 'string' && /^[0-9]{1,5}$/u.test(value) ? Number(value) : value;
  if (!Number.isInteger(port) || port < 1 || port > 65535) invalid('ADB 端口须为 1 至 65535 的整数。');
  return port;
}

function parseAddress(value, providedPort) {
  const address = value.trim();
  let host = address;
  let port = providedPort;
  const bracketed = /^\[([^\]]+)\](?::([^:]*))?$/u.exec(address);
  if (bracketed) {
    host = bracketed[1];
    if (bracketed[2] !== undefined) port = parsePort(bracketed[2]);
  } else if (!isIP(address)) {
    const withPort = /^([^:]+):([^:]*)$/u.exec(address);
    if (withPort) {
      host = withPort[1];
      port = parsePort(withPort[2]);
    }
  }
  if ((!isIP(host) && !HOST_PATTERN.test(host)) || (bracketed && isIP(host) !== 6)) invalid('ADB 主机地址无效。');
  if (port !== undefined) port = parsePort(port);
  if (providedPort !== undefined && port !== parsePort(providedPort)) invalid('ADB 地址中的端口与指定端口不一致。');
  return { host: host.toLowerCase(), port };
}

function formatAddress(host, port) {
  return `${isIP(host) === 6 ? `[${host}]` : host}:${port}`;
}

function selectedChannel(mode, channel = 'adb') {
  if (channel !== 'adb' && channel !== 'accessibility') invalid('Android 控制通道无效。');
  return mode === 'emulator' ? 'adb' : channel;
}

function parseProfile(args) {
  const profile = args.profile ?? args;
  const { mode, name, port, pairPort, pairCode } = profile;
  let endpoint = profile.endpoint ?? profile.host;
  if (!Object.hasOwn(TRANSPORT, mode)) invalid('Android 连接方式无效。');
  if (name !== undefined && (typeof name !== 'string' || name.length > 160 || /[\x00-\x1f]/u.test(name))) {
    invalid('Android 设备名称无效。');
  }
  if (endpoint !== undefined && (typeof endpoint !== 'string' || endpoint.length > 270)) invalid('ADB 地址无效。');
  endpoint = endpoint?.trim() || (mode === 'emulator' ? '127.0.0.1' : '');
  let host;
  if (mode === 'usb' || (mode === 'emulator' && /^emulator-\d+$/u.test(endpoint))) {
    if (!SERIAL_PATTERN.test(endpoint) || port !== undefined) invalid('ADB 设备序列号无效。');
  } else {
    const address = parseAddress(endpoint, port === '' ? undefined : port);
    host = address.host;
    const targetPort = address.port ?? (mode === 'emulator' ? 16384 : undefined);
    if (targetPort === undefined) invalid('请填写 Android 无线调试界面上的 IP 地址和连接端口。');
    endpoint = formatAddress(host, targetPort);
  }
  const channel = selectedChannel(mode, args.channel ?? profile.channel);
  let pairing;
  const hasCode = pairCode !== undefined && pairCode !== '';
  const hasPairPort = pairPort !== undefined && pairPort !== '';
  if (hasCode || hasPairPort) {
    if (mode !== 'wifi' || !hasPairPort || typeof pairCode !== 'string' || !/^\d{6}$/u.test(pairCode)) {
      invalid('无线配对需要配对端口和 6 位数字配对码。');
    }
    pairing = { endpoint: formatAddress(host, parsePort(pairPort)), code: pairCode };
  }
  return { profile: { name: name?.trim(), endpoint, mode, channel }, pairing };
}

function parseRows(data) {
  const rows = [];
  for (const line of data.toString('utf8').split(/\r?\n/u)) {
    const match = /^(\S+)\s+(device|unauthorized|authorizing|offline|no permissions|recovery|sideload|bootloader)(?:\s+(.*))?$/u.exec(line.trim());
    if (!match || !SERIAL_PATTERN.test(match[1])) continue;
    const [, serial, state, detail = ''] = match;
    const transportId = /(?:^|\s)transport_id:([1-9]\d*)(?:\s|$)/u.exec(detail)?.[1] ?? null;
    const model = /(?:^|\s)model:(\S+)/u.exec(detail)?.[1]?.replaceAll('_', ' ');
    const network = serial.includes(':') || /\._adb-tls-connect\._tcp\.?$/iu.test(serial);
    const emulator = /^emulator-\d+$/u.test(serial) || /^(?:127\.0\.0\.1|\[::1\]):\d+$/u.test(serial);
    const mode = emulator ? 'emulator' : network ? 'wifi' : 'usb';
    const auth = state === 'device' ? 'authorized'
      : ['unauthorized', 'authorizing', 'no permissions'].includes(state) ? 'unauthorized' : 'offline';
    rows.push({ serial, transportId, model, mode, auth });
  }
  return rows;
}

function endpointKey(endpoint) {
  if (endpoint.includes(':') || /\._adb-tls-connect\._tcp\.?$/iu.test(endpoint)) return endpoint.toLowerCase();
  return endpoint;
}

function aliasesOf(device) {
  return [...new Set([device.endpoint, device.serial, ...(device.aliases ?? [])].filter(Boolean))];
}

function sharesEndpoint(device, expected) {
  const aliases = new Set(aliasesOf(device).map(endpointKey));
  return aliasesOf(expected).some((alias) => aliases.has(endpointKey(alias)));
}

function findLive(live, expected) {
  const endpoint = endpointKey(expected.endpoint);
  const direct = live.find((entry) => aliasesOf(entry).some((alias) => endpointKey(alias) === endpoint));
  if (direct) return direct;
  const related = live.filter((entry) => sharesEndpoint(entry, expected));
  if (related.length === 1) return related[0];
  // A saved endpoint (for example 127.0.0.1:16384) can disappear after an ADB
  // server restart while the same emulator remains reachable by another ADB
  // serial. The per-boot physical identity survives that transport change.
  const physical = expected.physicalId
    ? live.filter((entry) => entry.physicalId === expected.physicalId) : [];
  return physical.length === 1 ? physical[0] : undefined;
}

function physicalFrom(identity) {
  if (!BOOT_ID_PATTERN.test(identity) && !/^android:[a-f0-9]{8,32}:[a-z0-9._-]{0,100}:[1-9]\d{9,15}$/iu.test(identity)) return null;
  return `android_${hash(identity.toLowerCase()).slice(0, 32)}`;
}

function view(row) {
  const { serial, mode, model, version, auth, transportId, physicalId, miuiBlocked } = row;
  return {
    id: `device_${hash(serial).slice(0, 24)}`,
    name: model || serial,
    transport: TRANSPORT[mode],
    mode, version: version ?? '', endpoint: serial, serial, transportId, physicalId: physicalId ?? null,
    channel: 'adb', auth, miuiBlocked: miuiBlocked ?? false, saved: false, aliases: [serial],
  };
}

function applySaved(profile, device) {
  return {
    ...device,
    id: profile.id,
    name: profile.name || device?.name || profile.endpoint,
    transport: TRANSPORT[profile.mode],
    mode: profile.mode,
    version: device?.version || profile.version || '',
    endpoint: profile.endpoint,
    serial: device?.serial || profile.endpoint,
    transportId: device?.transportId ?? null,
    physicalId: device?.physicalId ?? profile.physicalId ?? null,
    channel: profile.channel,
    auth: device?.auth ?? 'offline',
    miuiBlocked: device?.miuiBlocked ?? profile.miuiBlocked ?? false,
    saved: true,
    aliases: [...new Set([...aliasesOf(profile), ...(device ? aliasesOf(device) : [])])],
  };
}

function scanSocket(host, port, signal) {
  checkpoint(signal);
  return new Promise((resolve, reject) => {
    const socket = createConnection({ host, port });
    function finish(open) {
      signal?.removeEventListener('abort', cancel);
      socket.destroy();
      resolve(open);
    }
    function cancel() {
      socket.destroy();
      try { checkpoint(signal); } catch (error) { reject(error); }
    }
    socket.setTimeout(350);
    socket.once('connect', () => finish(true));
    socket.once('timeout', () => finish(false));
    socket.once('error', () => finish(false));
    signal?.addEventListener('abort', cancel, { once: true });
  });
}

export function createAndroidDevices({ adb, dir }) {
  const writes = new Map();

  function filename(scope) {
    if (typeof scope !== 'string' || !scope.trim()) invalid('缺少 Android 档案工作区。');
    return path.join(dir, `android-devices-${hash(scope)}.json`);
  }

  async function readProfiles(file) {
    try {
      const saved = JSON.parse(await readFile(file, 'utf8'));
      if (saved.version !== 1 || !Array.isArray(saved.profiles)) throw new Error('Invalid Android profiles');
      return saved.profiles.map(({ id, name, endpoint, mode, channel, version, miuiBlocked, physicalId, aliases }) => ({
        id, name, endpoint, mode, channel, version, miuiBlocked, physicalId: physicalId ?? null, aliases,
      }));
    } catch (error) {
      if (error.code === 'ENOENT') return [];
      throw new AndroidError('ANDROID_PROFILE_STORAGE', '无法读取当前工作区的 Android 设备档案。', 500);
    }
  }

  async function updateProfiles(scope, signal, update) {
    const file = filename(scope);
    const previous = writes.get(file) ?? Promise.resolve();
    const task = previous.catch(() => {}).then(async () => {
      checkpoint(signal);
      const { profiles, result } = update(await readProfiles(file));
      checkpoint(signal);
      try {
        await mkdir(dir, { recursive: true, mode: 0o700 });
        const temporary = `${file}.${randomUUID()}.tmp`;
        try {
          await writeFile(temporary, JSON.stringify({ version: 1, profiles }), { mode: 0o600, flag: 'wx' });
          checkpoint(signal);
          await rename(temporary, file);
        } finally {
          await unlink(temporary).catch(() => {});
        }
      } catch (error) {
        checkpoint(signal);
        throw new AndroidError('ANDROID_PROFILE_STORAGE', '无法保存当前工作区的 Android 设备档案。', 500);
      }
      return result;
    });
    writes.set(file, task);
    try {
      return await task;
    } finally {
      if (writes.get(file) === task) writes.delete(file);
    }
  }

  async function rows(signal) {
    checkpoint(signal);
    return parseRows(await adb.run(['devices', '-l'], { signal, timeoutMs: 5000, maxBytes: 256 * 1024 }));
  }

  async function inspect(row, signal) {
    if (row.auth !== 'authorized') return view(row);
    let metadata;
    try {
      metadata = await adb.shell(row.serial, ['sh', '-c', METADATA_SCRIPT], {
        transportId: row.transportId ?? undefined, signal, timeoutMs: 1800, maxBytes: 8192,
      });
    } catch (error) {
      checkpoint(signal);
      return view(row);
    }
    const [bootId = '', model, version, miui, hyperos, qemu, bootQemu] = metadata.split(/\r?\n/u).map((line) => line.trim());
    return view({ ...row, model: model || row.model, version, miuiBlocked: Boolean(miui || hyperos),
      mode: qemu === '1' || bootQemu === '1' ? 'emulator' : row.mode, physicalId: physicalFrom(bootId) });
  }

  async function inventory(signal, { tolerateMissing = false } = {}) {
    let entries;
    try {
      entries = await rows(signal);
    } catch (error) {
      if (tolerateMissing && error.code === 'ANDROID_ADB_NOT_FOUND') return [];
      throw error;
    }
    const live = [];
    for (let index = 0; index < entries.length; index += 8) {
      live.push(...await Promise.all(entries.slice(index, index + 8).map((row) => inspect(row, signal))));
    }
    const byInstance = new Map();
    for (const device of live) {
      const key = device.physicalId ?? endpointKey(device.serial);
      const current = byInstance.get(key);
      if (!current) {
        byInstance.set(key, device);
        continue;
      }
      const preferNew = (device.mode === 'usb' && current.mode !== 'usb') ||
        (/^emulator-\d+$/u.test(device.serial) && current.mode === 'emulator');
      const canonical = preferNew ? device : current;
      byInstance.set(key, { ...canonical, aliases: [...new Set([...current.aliases, ...device.aliases])] });
    }
    return [...byInstance.values()];
  }

  function merge(profiles, live) {
    const matched = new Set();
    const result = [];
    for (const profile of profiles) {
      const device = findLive(live, profile);
      if (!device || !matched.has(device.id)) result.push(applySaved(profile, device));
      if (device) matched.add(device.id);
    }
    return result.concat(live.filter((device) => !matched.has(device.id)));
  }

  async function list(scope, signal) {
    const [profiles, live] = await Promise.all([readProfiles(filename(scope)), inventory(signal)]);
    return { devices: merge(profiles, live) };
  }

  async function scan(scope, args = {}, signal) {
    const file = filename(scope);
    const mode = args.mode ?? args.profile?.mode ?? 'usb';
    if (!Object.hasOwn(TRANSPORT, mode)) invalid('Android 扫描方式无效。');
    const suppliedHost = args.host ?? args.profile?.endpoint;
    const suppliedPort = args.port ?? args.profile?.port;
    let live = await inventory(signal);
    let requestedEndpoints = [];
    if (mode !== 'usb' && (mode === 'emulator' || suppliedHost)) {
      if ((suppliedHost !== undefined && typeof suppliedHost !== 'string') || (mode === 'wifi' && !suppliedHost)) {
        invalid('ADB 主机地址无效。');
      }
      const address = parseAddress(suppliedHost?.trim() || '127.0.0.1', suppliedPort === '' ? undefined : suppliedPort);
      const isLoopback = ['127.0.0.1', '::1', 'localhost'].includes(address.host);
      if (address.port === undefined && (mode !== 'emulator' || !isLoopback)) {
        invalid('扫描非本地模拟器或无线调试设备时须指定端口。');
      }
      const ports = address.port === undefined ? PRESET_EMULATOR_PORTS : [address.port];
      if (address.port !== undefined) requestedEndpoints = [formatAddress(address.host, address.port)];
      await Promise.all(ports.map(async (port) => {
        const endpoint = formatAddress(address.host, port);
        if (live.some((device) => sharesEndpoint(device, { endpoint }))) return;
        if (await scanSocket(address.host, port, signal)) {
          try {
            await adb.run(['connect', endpoint], { signal, timeoutMs: 1200, maxBytes: 8192 });
          } catch (error) {
            checkpoint(signal);
          }
        }
      }));
      live = await inventory(signal);
    }
    const devices = merge(await readProfiles(file), live).flatMap((device) => {
      const current = findLive(live, device);
      if (!current) return [];
      if (requestedEndpoints.length) {
        const endpoint = requestedEndpoints.find((candidate) => sharesEndpoint(current, { endpoint: candidate }));
        return endpoint ? [{ ...device, endpoint, mode, transport: TRANSPORT[mode], channel: selectedChannel(mode, device.channel) }] : [];
      }
      return device.mode === mode || current.mode === mode ? [device] : [];
    });
    return { devices };
  }

  async function resolveTarget(scope, args, signal, options) {
    const file = filename(scope);
    const editing = args.id !== undefined && args.profile !== undefined;
    const parsed = args.id === undefined || editing ? parseProfile(args) : null;
    const [saved, live] = await Promise.all([readProfiles(file), inventory(signal, options)]);
    if (parsed) {
      const { profile, pairing } = parsed;
      if (editing && (typeof args.id !== 'string' || !args.id)) invalid('Android 设备 ID 无效。');
      const previous = editing ? saved.find((candidate) => candidate.id === args.id)
        : saved.find((candidate) => sharesEndpoint(candidate, profile));
      if (editing && !previous) throw notFound();
      const effective = editing ? { ...profile, name: profile.name || previous.name } : profile;
      const device = findLive(live, previous ? { ...previous, ...effective } : effective);
      return { profile: effective, pairing, previous, device };
    }
    if (typeof args.id !== 'string' || !args.id) invalid('Android 设备 ID 无效。');
    const previous = saved.find((profile) => profile.id === args.id);
    const device = previous ? findLive(live, previous) : live.find((entry) => entry.id === args.id);
    if (!previous && !device) throw notFound();
    const base = previous ?? device;
    const profile = { name: base.name, endpoint: base.endpoint, mode: base.mode,
      channel: selectedChannel(base.mode, args.channel ?? base.channel) };
    return { profile, previous, device };
  }

  function refreshed(device, live) {
    return {
      ...device,
      serial: live.serial,
      transportId: live.transportId,
      transport: live.transport,
      mode: live.mode,
      version: live.version || device.version || '',
      miuiBlocked: live.miuiBlocked ?? device.miuiBlocked ?? false,
      physicalId: live.physicalId,
      auth: live.auth,
      aliases: [...new Set([...aliasesOf(device), ...aliasesOf(live)].map(endpointKey))],
    };
  }

  async function remember(scope, device, signal) {
    if (!device?.id || !device?.aliases?.length) return;
    await updateProfiles(scope, signal, (profiles) => {
      const current = profiles.find((entry) => entry.id === device.id);
      if (!current) return { profiles, result: null };
      const aliases = [...new Set([...aliasesOf(current), ...aliasesOf(device)].map(endpointKey))];
      const physicalId = device.physicalId ?? current.physicalId ?? null;
      if (current.physicalId === physicalId && current.aliases.length === aliases.length
        && aliases.every((alias) => current.aliases.includes(alias))) {
        return { profiles, result: current };
      }
      const next = { ...current, aliases, physicalId };
      return { profiles: profiles.map((entry) => entry.id === current.id ? next : entry), result: next };
    });
  }

  async function verify(device, signal, _parallel = false) {
    checkpoint(signal);
    if (!device || typeof device.serial !== 'string' || !device.transportId || !device.physicalId) {
      throw new AndroidError('ANDROID_DEVICE_IDENTITY_UNAVAILABLE', '无法验证 Android 设备连接身份。', 409);
    }
    const changed = () => new AndroidError('ANDROID_DEVICE_CHANGED', 'Android 设备连接已变化，请重新连接。', 409);
    const readIdentity = async (row = device) => adb.shell(row.serial, ['sh', '-c', IDENTITY_SCRIPT], {
      transportId: row.transportId, signal, timeoutMs: 1800, maxBytes: 2048,
    });
    const listed = await rows(signal);
    const exact = listed.find((row) => row.serial === device.serial && row.transportId === String(device.transportId));
    if (exact) {
      if (exact.auth !== 'authorized') throw stateError(exact.auth);
      let bootId;
      try {
        bootId = await readIdentity();
      } catch (error) {
        checkpoint(signal);
        throw changed();
      }
      if (physicalFrom(bootId.trim()) !== device.physicalId) throw changed();
      return device;
    }
    // Prefer a new transport incarnation of the same ADB serial. If that serial
    // now belongs to a different boot, fail rather than selecting another alias.
    const sameSerial = listed.filter((row) => row.serial === device.serial);
    if (sameSerial.length) {
      if (!sameSerial.some((row) => row.auth === 'authorized')) throw stateError(sameSerial[0].auth);
      for (const row of sameSerial) {
        if (row.auth !== 'authorized') continue;
        let live;
        try { live = await inspect(row, signal); } catch (error) { checkpoint(signal); continue; }
        if (live.physicalId === device.physicalId) return refreshed(device, live);
      }
      throw changed();
    }
    // The saved endpoint may vanish when adbd or the host ADB server restarts.
    // Rebind only after proving it is the same per-boot physical device.
    for (const row of listed) {
      if (row.auth !== 'authorized') continue;
      let live;
      try { live = await inspect(row, signal); } catch (error) { checkpoint(signal); continue; }
      if (live.physicalId === device.physicalId) return refreshed(device, live);
    }
    throw changed();
  }

  async function connect(scope, args = {}, signal) {
    const start = performance.now();
    const { profile, pairing, previous, device } = await resolveTarget(scope, args, signal);
    let live = device;
    if (live?.auth !== 'authorized' && profile.mode !== 'usb' && profile.endpoint.includes(':')) {
      if (pairing) {
        let output;
        try {
          output = await adb.run(['pair', pairing.endpoint], {
            input: `${pairing.code}\n`, signal, timeoutMs: 15000, maxBytes: 8192,
          });
        } catch (error) {
          checkpoint(signal);
          throw new AndroidError('ANDROID_ADB_PAIR_FAILED', 'ADB 无线配对失败，请检查配对端口与配对码。', 502);
        }
        if (!/\bsuccessfully paired to\b/iu.test(output.toString('utf8'))) {
          throw new AndroidError('ANDROID_ADB_PAIR_FAILED', 'ADB 无线配对失败，请检查配对端口与配对码。', 502);
        }
      }
      await adb.run(['connect', profile.endpoint], { signal, timeoutMs: 5000, maxBytes: 8192 });
      live = findLive(await inventory(signal), profile);
    }
    if (!live) throw notFound();
    if (live.auth !== 'authorized') throw stateError(live.auth);
    const selector = live.transportId ? ['-t', live.transportId] : ['-s', live.serial];
    const state = await adb.run([...selector, 'get-state'], { signal, timeoutMs: 2500, maxBytes: 2048 });
    if (state.toString('utf8').trim() !== 'device') throw stateError('offline');
    const observed = { ...live, ...profile, name: profile.name || live.name, transport: TRANSPORT[profile.mode] };
    const connected = previous ? applySaved({ ...previous, ...profile }, live) : observed;
    if (previous) await remember(scope, connected, signal);
    return { device: connected, latencyMs: Math.max(0, Math.round(performance.now() - start)) };
  }

  async function save(scope, args = {}, signal) {
    const { profile, previous, device } = await resolveTarget(scope, args, signal, { tolerateMissing: true });
    return updateProfiles(scope, signal, (profiles) => {
      const aliases = [...new Set([...(previous ? aliasesOf(previous) : []), ...aliasesOf(profile), ...(device ? aliasesOf(device) : [])])];
      const duplicate = (entry) => entry.id === previous?.id || sharesEndpoint(entry, { aliases });
      const existing = profiles.find((entry) => entry.id === previous?.id) ?? profiles.find(duplicate);
      const newProfile = {
        id: existing?.id ?? device?.id ?? `device_${hash(profile.endpoint).slice(0, 24)}`,
        ...profile,
        name: profile.name || existing?.name || device?.name || profile.endpoint,
        version: device?.version || existing?.version || '',
        physicalId: device?.physicalId ?? existing?.physicalId ?? null,
        miuiBlocked: device?.miuiBlocked ?? existing?.miuiBlocked ?? false,
        aliases,
      };
      return { profiles: [...profiles.filter((entry) => !duplicate(entry)), newProfile], result: { device: applySaved(newProfile, device) } };
    });
  }

  async function remove(scope, args = {}, signal) {
    const { id } = args;
    const profile = id === undefined ? parseProfile(args).profile : null;
    if (!profile && (typeof id !== 'string' || !id)) invalid('Android 设备 ID 无效。');
    return updateProfiles(scope, signal, (profiles) => {
      const saved = profiles.find((entry) => profile ? sharesEndpoint(entry, profile) : entry.id === id);
      if (!saved) throw notFound();
      return { profiles: profiles.filter((entry) => entry.id !== saved.id), result: { id: saved.id } };
    });
  }

  return {
    list, scan, test: connect, save, remove, connect, verify, remember,
    async channel(scope, args = {}, signal) {
      if (args.channel === undefined && args.profile?.channel === undefined) invalid('请指定 Android 控制通道。');
      return save(scope, args, signal);
    },
  };
}

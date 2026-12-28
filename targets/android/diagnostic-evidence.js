import { componentsIn, foregroundEvidence } from './operation-evidence.js';

export function windowEvidence(activities, windows, ime) {
  const top = foregroundEvidence(activities, windows);
  const shown = /\b(?:mInputShown|mIsInputViewShown)=(true|false)/.exec(ime)?.[1];
  return { ...top, keyboardVisible: shown === undefined ? null : shown === 'true',
    ime: /\bmCurMethodId=([\w.$/]+)/.exec(ime)?.[1] ?? null,
    history: [...new Set(componentsIn(activities.split('\n').filter(line => /Hist #|ActivityRecord\{/.test(line)).join('\n')).map(c => c.value))].slice(0, 50),
    bars: windows.split('\n').filter(line => /(?:statusBars|navigationBars|ITYPE_STATUS_BAR|ITYPE_NAVIGATION_BAR)/i.test(line))
      .slice(0, 12).map(line => line.trim().slice(0, 240)) };
}

// Android may insert new CSV columns or print more than one window. Never infer
// column numbers, nor treat incomplete frames or flagged rows as valid timings.
export function frameEvidence(dump, slowMs = 16.67) {
  let columns, excluded = 0, blocks = 0;
  const frames = [];
  for (const line of dump.split(/\r?\n/)) {
    const row = line.trim().split(',');
    if (row[0] === 'Flags') {
      columns = ['Flags', 'IntendedVsync', 'FrameCompleted'].map(name => row.indexOf(name));
      if (columns.includes(-1)) columns = null;
      else blocks++;
    } else if (columns && /^\d+$/.test(row[0])) {
      const [flag, start, end] = columns.map(i => row[i]);
      if (flag !== '0' || ![start, end].every(s => /^[1-9]\d{0,18}$/.test(s) && s !== '9223372036854775807') || BigInt(end) <= BigInt(start)) {
        excluded++; continue;
      }
      frames.push({ windowIndex: blocks - 1, intendedVsyncNs: start, completedNs: end, durationMs: Number(BigInt(end) - BigInt(start)) / 1e6 });
    } else if (row[0] === '---PROFILEDATA---') columns = null;
  }
  const durations = frames.map(frame => frame.durationMs).sort((a, b) => a - b);
  const percentile = p => durations[Math.ceil(durations.length * p) - 1] ?? null;
  return { source: 'dumpsys gfxinfo framestats', clock: 'device-monotonic-ns', windows: blocks, excluded, slowMs,
    count: frames.length, slow: frames.filter(f => f.durationMs > slowMs).length, frozen: frames.filter(f => f.durationMs >= 700).length,
    p50Ms: percentile(.50), p95Ms: percentile(.95), maxMs: durations.at(-1) ?? null, frames };
}

export function processEvidence(ps, cpu, mem, pkg) {
  const processes = [];
  for (const line of ps.trim().split('\n')) {
    const [pid, ppid, rss, name] = line.trim().split(/\s+/);
    if (!/^\d+$/.test(pid) || !(name === pkg || name?.startsWith(`${pkg}:`))) continue;
    const sample = cpu.split('\n').find(row => row.includes(` ${pid}/${name}:`));
    processes.push({ pid: +pid, parentPid: +ppid || null, rssKiB: +rss || null, name,
      cpuPercent: sample && /^\s*[\d.]+%/.test(sample) ? Number(/^\s*([\d.]+)%/.exec(sample)[1]) : null });
  }
  const amount = pattern => Number(pattern.exec(mem)?.[1] ?? NaN);
  const memoryKiB = { pss: amount(/TOTAL PSS:\s*(\d+)/), rss: amount(/TOTAL RSS:\s*(\d+)/),
    javaHeap: amount(/Java Heap:\s*(\d+)/), nativeHeap: amount(/Native Heap:\s*(\d+)/), graphics: amount(/Graphics:\s*(\d+)/) };
  if (!Number.isFinite(memoryKiB.pss)) memoryKiB.pss = amount(/^\s*TOTAL\s+(\d+)/m);
  for (const key in memoryKiB) if (!Number.isFinite(memoryKiB[key])) memoryKiB[key] = null;
  return { processes: processes.slice(0, 32), memoryKiB, cpuWindow: cpu.match(/CPU usage from [^\r\n]{1,180}/)?.[0] ?? null };
}

export function exitEvidence(report, pkg) {
  const exits = [];
  for (const block of report.split(/(?=ApplicationExitInfo #\d+)/)) {
    if (!block.startsWith('ApplicationExitInfo #')) continue;
    const process = /\bprocess=([^\s]+)/.exec(block)?.[1];
    if (process !== pkg && !process?.startsWith(`${pkg}:`)) continue;
    const code = /\breason=(\d+)/.exec(block)?.[1];
    exits.push({ process, pid: Number(/\bpid=(\d+)/.exec(block)?.[1]) || null,
      deviceTime: /timestamp=([\d :./-]+)/.exec(block)?.[1]?.trim() ?? null,
      reason: code == null ? null : +code, category: ({ 3: 'low-memory', 4: 'crash', 5: 'native-crash', 6: 'anr', 12: 'dependency-died' })[code] ?? 'other-exit' });
  }
  return exits.slice(0, 50);
}

export function systemEvents(report, pkg) {
  const events = [];
  for (const row of report.split('\n')) {
    const match = /^\s*(\d+\.\d+)\s+\d+\s+\d+\s+\w\s+((?:am|wm)_(?:anr|crash|proc_died|proc_start|activity_launch_time|resume_activity|pause_activity|create_activity|destroy_activity|on_resume_called|on_paused_called))\s*:\s*\[(.*)\]\s*$/.exec(row);
    if (!match) continue;
    const fields = match[3].split(',').map(s => s.trim());
    const identified = fields.find(s => s === pkg || s.startsWith(`${pkg}:`) || s.startsWith(`${pkg}/`));
    if (!identified) continue;
    const startup = match[2].endsWith('activity_launch_time');
    events.push({ deviceAt: Math.round(+match[1] * 1000), kind: match[2], component: identified.slice(0, 256),
      ...(startup && /^\d+$/.test(fields[3]) ? { launchMs: +fields[3] } : {}),
      ...(!startup && /^\d+$/.test(fields[1]) && /proc_|anr|crash/.test(match[2]) ? { pid: +fields[1] } : {}) });
  }
  return events;
}

export function logEvidence(report, pid) {
  const entries = [];
  for (const row of report.split('\n')) {
    const match = /^\s*(\d+\.\d+)\s+(\d+)\s+(\d+)\s+([VDIWEFA])\s+([^:]+):\s?(.*)/.exec(row);
    if (!match || +match[2] !== pid) continue;
    const message = match[6].replace(/\b(authorization|cookie|set-cookie)\s*[:=].*/gi, '$1=[redacted]')
      .replace(/\b(pass(?:word|wd)|token|secret|api[_-]?key)["']?\s*[:=].*/gi, '$1=[redacted]');
    entries.push({ deviceAt: Math.round(+match[1] * 1000), pid, tid: +match[3], level: match[4], tag: match[5].trim().slice(0, 128),
      message: message.slice(0, 1024), messageTruncated: message.length > 1024 });
  }
  return entries;
}

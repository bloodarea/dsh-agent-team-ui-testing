const packageSource = '[A-Za-z][A-Za-z0-9_]*(?:\\.[A-Za-z][A-Za-z0-9_]*)*'
const classSource = '\\.?[A-Za-z_$][\\w$]*(?:\\.[A-Za-z_$][\\w$]*)*'
const componentSource = `(${packageSource})/(${classSource})`

export const packagePattern = new RegExp(`^(?:${packageSource})$`)

export function componentOf(value) {
  const match = typeof value === 'string' && new RegExp(`^${componentSource}$`).exec(value)
  if (!match) return null
  const [, packageName, className] = match
  const activity = className.startsWith('.') ? `${packageName}${className}` : className
  return { package: packageName, activity, value: `${packageName}/${activity}` }
}

export function componentsIn(text) {
  return Array.from(text.matchAll(new RegExp(`(?:^|[\\s{])(${componentSource})(?=[\\s},]|$)`, 'gm')), match => componentOf(match[1]))
}

function componentOnLine(line) {
  return componentsIn(line)[0] || null
}

export function foregroundEvidence(activities, windows) {
  const resumed = Array.from(activities.matchAll(/^.*\b(topResumedActivity|mTopResumedActivity|mResumedActivity|ResumedActivity)\s*[:=].*$/gm))
  const primary = resumed.find(match => /top/i.test(match[1]) && componentOnLine(match[0]))
  const focusPattern = /\bmCurrentFocus\s*[:=]\s*Window\{([^\s}]+)([^\r\n]*)/u
  const focusedWindow = focusPattern.exec(windows) || focusPattern.exec(activities)
  const focused = focusedWindow && componentOnLine(focusedWindow[2])
  const normalResumed = resumed.map(match => componentOnLine(match[0])).filter(Boolean)
  const current = focused || (primary && componentOnLine(primary[0])) || normalResumed[0] || null
  let secure = null
  if (focusedWindow) {
    const blocks = windows.split(/(?=^\s*Window #\d+ Window\{)/m)
    const block = blocks.find(part => /^\s*Window #\d+ Window\{/.test(part) && part.trimStart().split(/\s+/)[2] === `Window{${focusedWindow[1]}`)
    const flags = /(?:^|\s)(?:fl|flags)=(0x[\da-fA-F]+|[A-Z_][A-Z_0-9| \t]*)(?=\s|[}\r\n]|$)/m.exec(block || '')
    if (flags) secure = flags[1].toLowerCase().startsWith('0x')
      ? Boolean(Number.parseInt(flags[1], 16) & 0x2000)
      : /(?:^|[|\s])(?:FLAG_)?SECURE(?=[|\s]|$)/.test(flags[1])
    // A security flag may also be rendered as its own field on some releases.
    if (/\bisSecure\s*[:=]\s*true\b/.test(block || '')) secure = true
  }
  const permission = focused
    ? /(?:permissioncontroller|packageinstaller)$/i.test(focused.package) && /(?:^|\.)GrantPermissionsActivity$/.test(focused.activity)
    : null
  return {
    activity: current?.activity ?? null,
    package: current?.package ?? null,
    component: current?.value ?? null,
    focusedComponent: focused?.value ?? null,
    windowId: focusedWindow?.[1] ?? null,
    resumedComponent: (primary && componentOnLine(primary[0])?.value) || normalResumed[0]?.value || null,
    secure,
    permission,
  }
}

const entities = { amp: '&', lt: '<', gt: '>', apos: "'", quot: '"' }

function decodeXml(value) {
  return value.replace(/&(#(?:[0-9]+|x[\da-f]+)|amp|lt|gt|apos|quot);/gi, (original, entity) => {
    if (entity[0] !== '#') return entities[entity] ?? original
    const number = entity.slice(0, 2).toLowerCase() === '#x'
      ? Number.parseInt(entity.slice(2), 16) : Number(entity.slice(1))
    return number > 0 && number <= 0x10ffff && (number < 0xd800 || number > 0xdfff)
      ? String.fromCodePoint(number) : '\uFFFD'
  })
}

function xpathLiteral(value) {
  if (!value.includes("'")) return `'${value}'`
  if (!value.includes('"')) return `"${value}"`
  return `concat(${value.split("'").map(part => `'${part}'`).join(',"\'",')})`
}

export function parseNativeTree(xml) {
  if (!/<hierarchy\b[^>]*>/.test(xml) || !/<\/hierarchy>\s*$/.test(xml)) return null
  const nodes = []
  const stack = []
  const roots = { nextChild: 0, locator: '/hierarchy' }
  const counts = new Map()
  for (const tag of xml.matchAll(/<\/node\s*>|<node\b(?:"[^"]*"|'[^']*'|[^'"<>])*?>/g)) {
    if (tag[0].startsWith('</')) {
      if (!stack.pop()) return null
      continue
    }
    const attrs = Object.fromEntries(Array.from(tag[0].matchAll(/([\w-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g), match => [match[1], decodeXml(match[2] ?? match[3])]))
    const bounds = /^\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]$/.exec(attrs.bounds || '')?.slice(1).map(Number)
    if (!bounds?.every(Number.isSafeInteger) || bounds[0] > bounds[2] || bounds[1] > bounds[3]) return null
    const parent = stack.at(-1) || roots
    const locator = `${parent.locator}/node[${++parent.nextChild}]`
    const resourceId = attrs['resource-id'] || ''
    const flag = name => attrs[name] === 'true' ? true : attrs[name] === 'false' ? false : null
    const isPassword = flag('pass' + 'word')
    const node = {
      id: String(nodes.length + 1),
      parentId: parent.id ?? null,
      type: attrs.class || '',
      depth: stack.length,
      resourceId,
      text: isPassword === true ? '' : attrs.text || '',
      contentDescription: isPassword === true ? '' : attrs['content-desc'] || '',
      package: attrs.package || '',
      visibleToUser: flag('visible-to-user'),
      enabled: flag('enabled'),
      clickable: flag('clickable'),
      scrollable: flag('scrollable'),
      focused: flag('focused'),
      focusable: flag('focusable'),
      isPassword,
      editable: flag('editable') ?? (attrs.class === 'android.widget.EditText' ? true : null),
      checked: flag('checked'),
      checkable: flag('checkable'),
      selected: flag('selected'),
      bounds,
      locator,
    }
    nodes.push(node)
    if (resourceId) counts.set(resourceId, (counts.get(resourceId) || 0) + 1)
    if (!tag[0].endsWith('/>')) stack.push({ id: node.id, locator, nextChild: 0 })
  }
  if (stack.length) return null
  for (const node of nodes) {
    if (counts.get(node.resourceId) === 1) node.locator = `//*[@resource-id=${xpathLiteral(node.resourceId)}]`
  }
  return nodes
}

export function nativeRotation(xml) {
  const rotation = /<hierarchy\b[^>]*\brotation=["']([0-3])["']/.exec(xml)?.[1]
  return rotation === undefined ? null : Number(rotation)
}

export function displaySize(output, rotation) {
  const size = /Override size:\s*(\d+)x(\d+)/.exec(output) || /Physical size:\s*(\d+)x(\d+)/.exec(output)
  if (!size || rotation === null) return { width: null, height: null }
  const [width, height] = size.slice(1).map(Number)
  return rotation % 2 ? { width: height, height: width } : { width, height }
}

export function readLogEntries(text) {
  const entries = []
  for (const line of text.split(/\r?\n/)) {
    const row = /^(\d\d-\d\d\s+\d\d:\d\d:\d\d\.\d+)\s+(\d+)\s+(\d+)\s+([VDIWEFS])\s+(.*?):\s?(.*)$/.exec(line)
    if (row) {
      const [, timestamp, pid, tid, level, tag, message] = row
      entries.push({ timestamp, pid: Number(pid), tid: Number(tid), level, tag: tag.trim(), message })
    }
  }
  return entries
}

export function displayDimensions(png) {
  if (!Buffer.isBuffer(png) || png.length < 45 || !png.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])) ||
      png.readUInt32BE(8) !== 13 || png.toString('ascii', 12, 16) !== 'IHDR') return null
  const width = png.readUInt32BE(16)
  const height = png.readUInt32BE(20)
  if (!width || !height) return null
  let hasImage = false
  for (let offset = 8; offset + 12 <= png.length;) {
    const length = png.readUInt32BE(offset)
    const end = offset + length + 12
    if (end > png.length) return null
    const kind = png.toString('ascii', offset + 4, offset + 8)
    if (kind === 'IDAT' && length > 0) hasImage = true
    if (kind === 'IEND') return hasImage && !length && end === png.length ? { width, height } : null
    offset = end
  }
  return null
}

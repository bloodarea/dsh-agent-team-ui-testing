import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { BrowserError, redactText } from '../../browser-safety.js';

const ENTRY = 'devtools_app.html';
const ADDON = 'dsh-context.mjs';
const MAX_VIEWS = 64;

/** A separate loopback origin for the bundled Chromium front end and our menu provider. */
export async function startDevtoolsFrontend(debugPort) {
  const addon = await readFile(new URL('./devtools-context.mjs', import.meta.url));
  const debuggerHost = `127.0.0.1:${debugPort}`;
  const views = new Map();
  const server = createServer((req, res) => {
    void serve(req, res).catch(() => {
      if (res.headersSent) res.destroy();
      else res.writeHead(502).end();
    });
  });
  let origin;

  async function serve(req, res) {
    const pathname = req.url || '';
    const match = /^\/([a-f0-9-]{36})\/devtools\/([\w.-]+(?:\/[\w.-]+)*)(\?[^#]*)?$/.exec(pathname);
    const view = match && views.get(match[1]);
    if (req.method !== 'GET' || req.headers.host !== new URL(origin).host || !view?.current()) {
      res.writeHead(404).end();
      return;
    }
    const [, , asset, query] = match;
    if (asset.split('/').some((part) => part === '.' || part === '..') || (/\.html$/i.test(asset) && asset !== ENTRY)) {
      res.writeHead(404).end();
      return;
    }
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    if (asset === ADDON) {
      res.writeHead(200, { 'Content-Type': 'text/javascript; charset=utf-8' }).end(addon);
      return;
    }
    const websocket = `${debuggerHost}/devtools/page/${view.targetId}`;
    if (asset === ENTRY && query !== `?ws=${encodeURIComponent(websocket)}`) {
      res.writeHead(404).end();
      return;
    }
    // Only bundled assets on the already identified Chromium listener. Do not forward user headers,
    // cookies, redirects, query strings, or requests to the browser's other HTTP endpoints.
    const upstream = await fetch(`http://${debuggerHost}/devtools/${asset}`, {
      redirect: 'error', signal: AbortSignal.timeout(10000),
    });
    if (!view.current() || !upstream.ok || !upstream.body) {
      await upstream.body?.cancel();
      res.writeHead(404).end();
      return;
    }
    const type = upstream.headers.get('content-type') || 'application/octet-stream';
    if (asset === ENTRY) {
      const html = await upstream.text();
      if (!type.toLowerCase().startsWith('text/html') || !/<script\b/i.test(html)) {
        res.writeHead(502).end();
        return;
      }
      res.setHeader('Content-Security-Policy', [
        "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:", "font-src 'self' data:", "worker-src 'self' blob:",
        `connect-src 'self' ws://${debuggerHost}`, "object-src 'none'", "base-uri 'none'",
        "form-action 'none'", 'frame-ancestors dsh-app://app http://127.0.0.1:* http://localhost:* http://[::1]:* https://127.0.0.1:* https://localhost:* https://[::1]:*',
      ].join('; '));
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' })
        .end(`${html}\n<script type="module" src="./${ADDON}"></script>`);
      return;
    }
    res.setHeader('Content-Type', type);
    await pipeline(Readable.fromWeb(upstream.body), res);
  }

  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  origin = `http://127.0.0.1:${server.address().port}`;
  server.unref();
  return {
    origin,
    open(targetId, current) {
      if (!/^[A-Za-z0-9_-]{1,128}$/.test(targetId) || !current()) return null;
      for (const [id, view] of views) if (!view.current()) views.delete(id);
      if (views.size >= MAX_VIEWS) views.delete(views.keys().next().value);
      const id = randomUUID();
      views.set(id, { targetId, current });
      const ws = encodeURIComponent(`${debuggerHost}/devtools/page/${targetId}`);
      return `${origin}/${id}/devtools/${ENTRY}?ws=${ws}`;
    },
    close() {
      views.clear();
      server.close();
      server.closeAllConnections();
    },
  };
}

export function devtoolsNetworkReference(request, network) {
  const { method, status } = request;
  let url;
  try { url = new URL(request.url); } catch { /* report only the field, not the submitted value */ }
  if (!url || !['http:', 'https:'].includes(url.protocol) || url.href.length > 32768
    || typeof method !== 'string' || !/^[A-Z]{1,24}$/.test(method)
    || !Number.isInteger(status) || status < 0 || status > 599) {
    throw new BrowserError('INVALID_ARGUMENT', '无法读取该网络请求');
  }
  const requestHeaders = referenceHeaders(request.requestHeaders, url, network);
  const responseHeaders = referenceHeaders(request.responseHeaders, url, network);
  return {
    method, url: referenceRequestUrl(url, network), status,
    statusText: safeSingleLine(request.statusText, 128), protocol: safeSingleLine(request.protocol, 32),
    remoteAddress: safeSingleLine(request.remoteAddress, 128), requestHeaders, responseHeaders,
    requestBody: referenceBody(request.requestBody, requestHeaders.items, network),
    responseBody: referenceBody(request.responseBody, responseHeaders.items, network),
    cookies: Object.fromEntries(['sent', 'received', 'blockedRequest', 'blockedResponse']
      .map((kind) => [kind, referenceCookies(request.cookies?.[kind])])),
    initiator: referenceInitiator(request.initiator, network),
    timing: {
      durationMs: finiteOrNull(request.durationMs), latencyMs: finiteOrNull(request.latencyMs),
      phases: Object.fromEntries(['proxyStart', 'proxyEnd', 'dnsStart', 'dnsEnd', 'connectStart', 'connectEnd',
        'sslStart', 'sslEnd', 'workerStart', 'workerReady', 'workerFetchStart', 'workerRespondWithSettled',
        'sendStart', 'sendEnd', 'pushStart', 'pushEnd', 'receiveHeadersStart', 'receiveHeadersEnd']
        .filter((key) => Number.isFinite(request.timing?.[key])).map((key) => [key, request.timing[key]])),
    },
  };
}

function referenceHeaders(source, url, network) {
  const sourceHeaders = Array.isArray(source?.items) ? source.items : [];
  let truncated = source?.truncated === true || sourceHeaders.length > 128;
  const headers = [];
  let headerBytes = 0;
  for (const entry of sourceHeaders.slice(0, 128)) {
    if (typeof entry?.name !== 'string' || !/^:?[!#$%&'*+.^_`|~0-9A-Za-z-]{1,128}$/.test(entry.name)
      || ['__proto__', 'constructor', 'prototype'].includes(entry.name.toLowerCase()) || typeof entry.value !== 'string') {
      truncated = true;
      continue;
    }
    const name = entry.name.toLowerCase();
    const cleaned = network.sanitizeHeaders({ [name]: entry.value }, { maxValueBytes: 8192 });
    let value = cleaned.headers[name];
    if (name === 'set-cookie' || name === 'cookie') {
      value = '***';
    } else if (['referer', 'referrer', 'location', ':path'].includes(name)) {
      try { value = referenceRequestUrl(new URL(value, url.origin), network, name === ':path'); }
      catch { value = '***'; }
    } else {
      value = redactText(value);
    }
    headerBytes += Buffer.byteLength(name + value, 'utf8');
    if (headerBytes > 32768) { truncated = true; break; }
    headers.push({ name: entry.name, value });
    truncated ||= cleaned.truncated;
  }
  return { items: headers, truncated };
}

const REFERENCE_SECRET = /token|secret|pass(?:word|wd)|auth|cookie|api[-_]?key|session|credential|signature|^sig$/i;

function referenceRequestUrl(url, network, pathOnly = false) {
  const query = referenceForm(url.search.slice(1), network, true);
  return (pathOnly ? '' : url.origin) + url.pathname + (query ? '?' + query : '');
}

function referenceForm(text, network, query = false) {
  return text.split('&').map((field) => {
    const separator = field.indexOf('=');
    if (separator < 0) return field;
    const key = field.slice(0, separator);
    const [name, value] = new URLSearchParams(field).entries().next().value || ['', ''];
    if (REFERENCE_SECRET.test(name) || (query && network.sanitizeUrl('https://example.invalid/?' + key + '=value').applied)) {
      return key + '=***';
    }
    let sanitized = redactText(value);
    if (/^\s*[[{]/.test(value)) {
      const body = referenceRequestBody(value, 'application/json', network);
      sanitized = body.state === 'captured' ? body.text : '***';
    }
    return sanitized === value ? field : key + '=' + encodeURIComponent(sanitized);
  }).join('&');
}

const finiteOrNull = (value) => Number.isFinite(value) && value >= 0 ? value : null;
const safeSingleLine = (value, limit) => typeof value === 'string'
  ? redactText(value.slice(0, limit).replace(/[\r\n\x00-\x1f]/g, '')) : '';

function referenceInitiator(raw, network) {
  if (!raw || typeof raw !== 'object') return null;
  const frame = (entry) => {
    let url = '';
    try {
      if (typeof entry?.url === 'string' && entry.url.length <= 4096 && /^https?:/i.test(entry.url)) {
        url = referenceRequestUrl(new URL(entry.url), network);
      }
    } catch { /* unavailable */ }
    return { url, lineNumber: finiteOrNull(entry?.lineNumber), columnNumber: finiteOrNull(entry?.columnNumber) };
  };
  const stack = Array.isArray(raw.stack) ? raw.stack.slice(0, 32) : [];
  return { type: safeSingleLine(raw.type, 32), ...frame(raw),
    stack: stack.map((entry) => ({ functionName: safeSingleLine(entry?.functionName, 128), ...frame(entry) })) };
}

function referenceCookies(cookies) {
  if (!Array.isArray(cookies)) return [];
  return cookies.slice(0, 128).map((cookie) => ({
    name: safeSingleLine(cookie?.name, 256), domain: safeSingleLine(cookie?.domain, 256),
    path: safeSingleLine(cookie?.path, 512), sameSite: safeSingleLine(cookie?.sameSite, 32),
    expires: finiteOrNull(cookie?.expires), httpOnly: cookie?.httpOnly === true, secure: cookie?.secure === true,
    ...(Array.isArray(cookie?.blockedReasons) && { blockedReasons: cookie.blockedReasons.slice(0, 16)
      .map((reason) => safeSingleLine(reason, 64)) }),
  }));
}

function referenceBody(body, headers, network) {
  if (body?.state === 'captured' && typeof body.text === 'string') {
    const type = headers.find(({ name }) => name.toLowerCase() === 'content-type')?.value || '';
    return referenceRequestBody(body.text, type, network);
  }
  if (body?.state === 'omitted') return { state: 'omitted', reason: body.reason === 'binary' ? 'binary' : 'size-limit' };
  return { state: 'unavailable', ...(body?.reason === 'pending' && { reason: 'pending' }) };
}

function referenceRequestBody(text, contentType, network) {
  if (Buffer.byteLength(text, 'utf8') > 65536) return { state: 'omitted', reason: 'size-limit' };
  if (!text) return { state: 'captured', text: '' };
  if (/multipart|octet-stream/i.test(contentType)) return { state: 'omitted', reason: 'binary-or-multipart' };
  try {
    let json;
    const isJson = /json/i.test(contentType) || /^\s*[[{]/.test(text);
    // Reject deeply nested JSON before it exceeds the shared sanitizer's recursion limit.
    if (isJson) {
      const deep = (value, depth) => value && typeof value === 'object'
        && (depth >= 12 || Object.values(value).some((item) => deep(item, depth + 1)));
      json = JSON.parse(text);
      if (deep(json, 0)) return { state: 'omitted', reason: 'nesting-limit' };
    } else if (/x-www-form-urlencoded/i.test(contentType)) {
      text = referenceForm(text, network);
    }
    const body = network.sanitizeBody(text, contentType, { maskRules: ['password', 'signature', 'sig'] });
    if (body.payloadOmitted) return { state: 'omitted', reason: 'unsupported-content' };
    const safe = redactText(isJson && body.text === JSON.stringify(json) ? text : body.text);
    return { state: 'captured', text: safe, ...(body.kind === 'text' && body.bytes > Buffer.byteLength(body.text, 'utf8')
      && body.redacted === 'none' ? { truncated: true } : {}) };
  } catch {
    return { state: 'omitted', reason: 'malformed-content' };
  }
}

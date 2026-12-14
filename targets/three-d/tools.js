import { randomUUID, createHash } from 'node:crypto';
import { createReadStream } from 'node:fs';
import { readFile, realpath, rm, stat } from 'node:fs/promises';
import { dirname, isAbsolute, relative, resolve, sep } from 'node:path';
import { isDeepStrictEqual } from 'node:util';
import { inflateSync } from 'node:zlib';
import { AdapterError, ERROR_TAXONOMY } from '../../core/errors.js';
import { blenderManifest, getSchema, toolDefinitions, validateToolInput, validateToolOutput } from '../../tools/blender/schema.js';
import { compileScene, hashJson, canonicalize, parseStrictJson, normalizeReferenceImage, createRoiMapping, encodeRgbaPng, analyzeReferenceWhiteboxV2, referenceDiff } from './spec/index.js';
import { normalizeCaptureImage } from './spec/reference.js';

const fail = (code, message, details = {}) => {
  const error = new AdapterError(code, message, { details: { effectState: 'none', ...details } });
  if (code === 'CONTROL_PAUSED') { error.code = code; error.retryable = false; error.category = 'state'; }
  throw error;
};

const manifestCostProfiles = Object.fromEntries(blenderManifest.tools.map(tool => [tool.toolName,
  Object.fromEntries(tool.actions.map(action => [action.action, action.costProfile]))]));
const manifestCostProfileVariants = Object.fromEntries(blenderManifest.tools
  .filter(tool => tool.actions.some(action => action.costProfileVariants))
  .map(tool => [tool.toolName, Object.fromEntries(tool.actions
    .filter(action => action.costProfileVariants)
    .map(action => [action.action, action.costProfileVariants]))]));

/** DSH enforces a small output-schema dialect at registration. Keep its declarations
 * self-contained, retaining fields and discriminators; the frozen Draft 2020-12 schemas
 * remain authoritative in assertBlenderInput/envelope, including every omitted bound.
 */
function hostSchema(schema, document = schema, references = new Set()) {
  if (schema.$ref) {
    const [id, fragment = ''] = schema.$ref.split('#');
    const source = id ? getSchema(id) : document;
    const reference = `${source.$id ?? ''}#${fragment}`;
    if (references.has(reference)) throw new TypeError(`Circular Blender schema reference: ${reference}`);
    const target = fragment.split('/').slice(1).reduce((node, key) => node[decodeURIComponent(key).replace(/~1/g, '/').replace(/~0/g, '~')], source);
    const { $ref, ...siblings } = schema;
    return hostSchema({ ...target, ...siblings }, source, new Set([...references, reference]));
  }
  const annotations = Object.fromEntries(['description', 'title', 'default', 'examples'].filter(key => Object.hasOwn(schema, key)).map(key => [key, schema[key]]));
  const alternatives = schema.oneOf ?? schema.anyOf;
  if (alternatives) {
    const { oneOf, anyOf, ...common } = schema;
    const branches = alternatives.map(branch => hostSchema({ ...common, ...branch }, document, references));
    // The frozen anyOf declarations join disjoint JSON types (object/array, etc.).
    // Fail closed if a future schema needs a union the host cannot express exactly.
    if (anyOf && (branches.some(branch => !branch.type) || new Set(branches.map(branch => branch.type === 'integer' ? 'number' : branch.type)).size !== branches.length)) throw new TypeError('Blender anyOf projection requires disjoint types.');
    return branches.length === 1 ? branches[0] : { ...annotations, oneOf: branches };
  }
  if (Array.isArray(schema.type)) return { ...annotations, oneOf: schema.type.map(type => hostSchema({ ...schema, type }, document, references)) };
  const values = Object.hasOwn(schema, 'const') ? [schema.const] : schema.enum;
  const scalarType = value => value === null ? 'null' : typeof value;
  const type = schema.type ?? (values?.length ? scalarType(values[0]) : undefined);
  const result = { ...annotations, ...(type ? { type } : {}) };
  if (type === 'object') {
    if (schema.properties) result.properties = Object.fromEntries(Object.entries(schema.properties).map(([key, value]) => [key, hostSchema(value, document, references)]));
    if (schema.required) result.required = [...schema.required];
    if (Object.hasOwn(schema, 'additionalProperties')) result.additionalProperties = schema.additionalProperties !== false;
  } else if (type === 'array') {
    if (schema.items && typeof schema.items === 'object') result.items = hostSchema(schema.items, document, references);
  } else if (type) {
    if (schema.enum) result.enum = [...schema.enum];
    if (Object.hasOwn(schema, 'const')) result.const = schema.const;
  }
  return result;
}

/** Model gateways expect an object at the root of function parameters. Action-specific
 * requirements are described here and enforced by the original schema at dispatch.
 */
function hostParameters(schema) {
  const { oneOf: branches, ...root } = hostSchema(schema);
  if (!branches) return root;

  const actions = new Set();
  const fields = new Map();
  for (const branch of branches) {
    const action = branch.properties?.action?.const;
    if (branch.type !== 'object' || typeof action !== 'string' || actions.has(action)
      || !branch.required?.includes('action') || branch.additionalProperties !== false) {
      throw new TypeError('Blender parameter alternatives require closed objects with distinct action values.');
    }
    actions.add(action);
    for (const [name, property] of Object.entries(branch.properties)) {
      if (name === 'action') continue;
      if (!fields.has(name)) fields.set(name, { property, allowed: [], required: [] });
      const field = fields.get(name);
      if (!isDeepStrictEqual(property, field.property)) {
        throw new TypeError(`Blender parameter ${name} has different schemas across actions.`);
      }
      field.allowed.push(action);
      if (branch.required.includes(name)) field.required.push(action);
    }
  }

  const required = ['action'];
  const properties = Object.fromEntries([...fields].map(([name, field]) => {
    const description = [field.property.description];
    if (field.allowed.length < actions.size) description.push(`Available only for ${field.allowed.join(', ')}.`);
    if (field.required.length === actions.size) required.push(name);
    else if (field.required.length) description.push(`Required for ${field.required.join(', ')}.`);
    const text = description.filter(Boolean).join(' ');
    return [name, text ? { ...field.property, description: text } : field.property];
  }));
  return {
    ...root,
    type: 'object',
    properties: { action: { type: 'string', enum: [...actions] }, ...properties },
    required,
    additionalProperties: false,
  };
}

export const blenderAction = (name, args = {}) => args.action ?? (name.includes('scene_apply') || name.includes('spec_apply') ? 'apply' : 'status');
export function blenderExecutionClassFor(name, args = {}) {
  if ((name === 'blender_scene_apply' || name === 'blender_spec_apply') && args.mode === 'plan') return 'blender-main-read';
  if (name === 'blender_spec_revision' && args.action === 'get') return 'cold-read';
  return blenderManifest.tools.find(row => row.toolName === name)?.actions.find(row => row.action === blenderAction(name, args))?.executionClass ?? null;
}
export function assertBlenderInput(name, args) {
  const result = validateToolInput(name, args);
  if (!result.valid) {
    const location = result.errors.find(error => error.keyword === 'unitQuaternion') ?? result.errors[0];
    fail('SCHEMA_INVALID', `Invalid ${name} input.`, { instancePath: location?.instancePath ?? '', errors: result.errors });
  }
  const finite = (value, pointer = '') => {
    if (typeof value === 'number' && !Number.isFinite(value)) fail('SCHEMA_INVALID', 'Numbers must be finite.', { instancePath: pointer });
    if (value && typeof value === 'object') for (const [key, child] of Object.entries(value)) finite(child, `${pointer}/${key}`);
  };
  finite(args);
  const unitQuaternion = (rotation, instancePath) => {
    if (rotation !== undefined && Math.abs(rotation.reduce((sum, value) => sum + value * value, 0) - 1) > 1e-4) {
      fail('SCHEMA_INVALID', 'Rotation must be a unit quaternion (wxyz).', { instancePath });
    }
  };
  if (name === 'blender_scene_apply') {
    args.ops.forEach((step, index) => {
      if (step.opId === 'object.transform') unitQuaternion(step.args.rotation, `/ops/${index}/args/rotation`);
    });
  }
  if (name === 'blender_view' && args.action === 'set') unitQuaternion(args.changes.rotation, '/changes/rotation');
}
export const BLENDER_RUNTIME_ERROR_MAP = Object.freeze({
  CHECKPOINT_NOT_FOUND: 'REVISION_CONFLICT', CHECKPOINT_UNREACHABLE: 'REVISION_CONFLICT',
  BLENDER_BUSY: 'BUSY', CONTROL_PAUSED: 'CONTROL_PAUSED', CAPABILITY_UNAVAILABLE: 'CAPABILITY_UNAVAILABLE',
  BLENDER_STALE_RUNTIME: 'GENERATION_MISMATCH', BLENDER_STALE_FRAME: 'GENERATION_MISMATCH', TARGET_MISMATCH: 'GENERATION_MISMATCH',
  OVERWRITE_REQUIRED: 'PROJECT_CONFLICT', UNMANAGED_WRITE: 'FORBIDDEN', TIMEOUT: 'OPERATION_TIMEOUT',
  SIMULATION_TIMEOUT: 'OPERATION_TIMEOUT', SIMULATION_TRUNCATED: 'OPERATION_TIMEOUT', SIMULATION_FRAME_LIMIT: 'OPERATION_TIMEOUT',
  PHYSICS_TIMEOUT: 'OPERATION_TIMEOUT', PHYSICS_TRUNCATED: 'OPERATION_TIMEOUT', PHYSICS_FRAME_LIMIT: 'OPERATION_TIMEOUT',
  INSTANCE_LIMIT_EXCEEDED: 'RESOURCE_LIMIT',
  NODE_SOCKET_UNSUPPORTED: 'CAPABILITY_UNAVAILABLE', NODE_INPUT_UNAVAILABLE: 'CAPABILITY_UNAVAILABLE',
  BLENDER_VERSION_UNSUPPORTED: 'DEPENDENCY_MISSING', BLENDER_DEPENDENCY_MISSING: 'DEPENDENCY_MISSING', BLENDER_PROBE_FAILED: 'DEPENDENCY_MISSING',
  BLENDER_COMMAND_UNKNOWN: 'OPERATION_TIMEOUT', BLENDER_COMMAND_NOT_SENT: 'OPERATION_TIMEOUT', BLENDER_TIMEOUT: 'OPERATION_TIMEOUT',
  BLENDER_PROTOCOL_MISMATCH: 'WORKER_LOST', BLENDER_HANDSHAKE_REQUIRED: 'CAPABILITY_UNAVAILABLE', BLENDER_COMMAND_FAILED: 'SEMANTIC_INVALID',
  BLENDER_FRAME_FAILED: 'EVIDENCE_INCOMPLETE', BLENDER_VIEWPORT_FAILED: 'WORKER_LOST', BLENDER_DESKTOP_FAILED: 'CAPABILITY_UNAVAILABLE',
  BLENDER_PLATFORM_UNSUPPORTED: 'CAPABILITY_UNAVAILABLE', BLENDER_PREFERENCES_UNAVAILABLE: 'CAPABILITY_UNAVAILABLE',
  BLENDER_PROJECT_INVALID: 'SCHEMA_INVALID', ABORTED: 'OPERATION_TIMEOUT',
  PERMISSION_DENIED: 'FORBIDDEN', SCHEMA_VALIDATION_FAILED: 'SCHEMA_INVALID', UNSAFE_PATH: 'PATH_OUTSIDE_WORKSPACE',
  RESOURCE_LIMIT: 'OUTPUT_LIMIT', ALGORITHM_UNAVAILABLE: 'ALGORITHM_UNAVAILABLE', ASSET_LOAD_FAILED: 'EVIDENCE_INCOMPLETE',
  ASSET_UNAVAILABLE: 'EVIDENCE_INCOMPLETE', ASSET_EXPIRED: 'EVIDENCE_INCOMPLETE', SCENE_NOT_FOUND: 'EVIDENCE_INCOMPLETE', STORE_CORRUPT: 'EVIDENCE_INCOMPLETE',
  ROLLBACK_FAILED: 'WORKER_LOST', SANDBOX_REJECTED: 'FORBIDDEN', SCRIPT_ERROR: 'SEMANTIC_INVALID',
});

export const BLENDER_ASSET_ERROR_MAP = Object.freeze({
  ASSET_WORKSPACE_UNBOUND: 'CAPABILITY_UNAVAILABLE', ASSET_PATH_ESCAPE: 'FORBIDDEN', ASSET_TYPE_MISMATCH: 'SCHEMA_INVALID',
  ASSET_MAGIC_MISMATCH: 'SCHEMA_INVALID', ASSET_TOO_LARGE: 'RESOURCE_LIMIT', ASSET_COLORSPACE_INVALID: 'SCHEMA_INVALID',
});

/** Resolve a Blender/kernel runtime code to its stable public AdapterError code. */
export function mapBlenderErrorCode(runtimeCode) {
  return BLENDER_ASSET_ERROR_MAP[runtimeCode] ?? BLENDER_RUNTIME_ERROR_MAP[runtimeCode]
    ?? (Object.hasOwn(ERROR_TAXONOMY, runtimeCode ?? '') ? runtimeCode : null);
}

function mappedError(error, committed = 0) {
  if (error instanceof AdapterError) return error;
  const code = mapBlenderErrorCode(error?.code) ?? (error?.name === 'SpecError' ? 'SEMANTIC_INVALID' : 'INTERNAL');
  const effectState = error?.details?.effectState ?? error?.effectState ?? (committed ? 'partial' : 'none');
  const mapped = new AdapterError(code, error?.message ?? 'Blender operation failed.', { details: { ...error?.details, effectState, committedSteps: committed, runtimeCode: error?.code ?? null } });
  // These V6 codes are specific to the Blender contract; preserve them even when
  // the host-wide AdapterError taxonomy has no matching entry yet.
  if (error?.code === 'ALGORITHM_UNAVAILABLE' || code === 'RESOURCE_LIMIT') {
    mapped.code = error.code === 'ALGORITHM_UNAVAILABLE' ? 'ALGORITHM_UNAVAILABLE' : 'RESOURCE_LIMIT';
    mapped.category = mapped.code === 'RESOURCE_LIMIT' ? 'resource' : 'capability'; mapped.retryable = false;
    delete mapped.details.requestedCode;
  }
  return mapped;
}

function legacyPreconditions(args) {
  const keys = ['grantId', 'leaseId', 'expectSceneRevision', 'expectViewRevision', 'expectControlRevision', 'planId', 'idemKey', 'approvalGrantId'];
  return keys.some(key => Object.hasOwn(args ?? {}, key)) || keys.some(key => Object.hasOwn(args?.write ?? {}, key));
}

function mapKernelOperation(op) {
  if (!op || typeof op !== 'object') return op;
  const args = op.args && typeof op.args === 'object' ? op.args : {};
  if (op.opId === 'uv.unwrap' && typeof args.method === 'string') {
    const methods = { smart_project: 'SMART_PROJECT', cube_project: 'CUBE_PROJECT', angle_based: 'ANGLE_BASED' };
    return { ...op, args: { ...args, method: methods[args.method] ?? args.method } };
  }
  return op;
}

function mapProjectPayload(action, args) {
  const payload = { action };
  if (args.path !== undefined) payload.path = args.path;
  if (args.overwrite !== undefined) payload.overwrite = args.overwrite;
  if (args.keepDefaultObjects !== undefined) payload.keepDefaults = args.keepDefaultObjects;
  if (args.selectedOnly !== undefined) payload.selectedOnly = args.selectedOnly;
  if (args.applyModifiers !== undefined) payload.applyModifiers = args.applyModifiers;
  if (args.embedTextures !== undefined) payload.embedTextures = args.embedTextures;
  if (args.format !== undefined) payload.format = args.format;
  if (args.axis !== undefined) {
    if (args.axis === 'Y-up') payload.axisUp = 'Y';
    else if (args.axis === 'Z-up') { payload.axisUp = 'Z'; payload.axisForward = '-Y'; }
  }
  if (action === 'loadAsset') {
    payload.assetKind = args.assetKind;
    if (args.colorspace !== undefined) payload.colorspace = args.colorspace;
    if (args.name !== undefined) payload.name = args.name;
  }
  return payload;
}


const insideWorkspace = (root, target) => {
  const part = relative(root, target);
  return part !== '..' && !part.startsWith(`..${sep}`) && !isAbsolute(part);
};
async function workspaceProjectPath(context, requested) {
  if (!context.workspaceRoot) fail('CAPABILITY_UNAVAILABLE', 'Project file validation requires a proven workspace root.');
  const root = resolve(context.workspaceRoot); const target = resolve(root, requested);
  if (!insideWorkspace(root, target)) fail('PATH_OUTSIDE_WORKSPACE', 'Project path must stay inside the workspace root.');
  const canonicalRoot = await realpath(root);
  // Resolve the nearest existing ancestor as well, so missing targets under escaping symlinks/junctions are rejected.
  let ancestor = target; let canonical;
  while (!canonical) {
    try { canonical = resolve(await realpath(ancestor), relative(ancestor, target)); }
    catch (error) {
      if (error.code !== 'ENOENT' || dirname(ancestor) === ancestor) throw error;
      ancestor = dirname(ancestor);
    }
  }
  if (!insideWorkspace(canonicalRoot, canonical)) fail('PATH_OUTSIDE_WORKSPACE', 'Resolved project path escapes the workspace root.');
  return canonical;
}
async function workspaceAssetPath(context, requested) {
  try { return await workspaceProjectPath(context, requested); }
  catch (error) {
    if (error.code === 'PATH_OUTSIDE_WORKSPACE') fail('FORBIDDEN', 'Asset path must stay inside the proven workspace root.');
    throw error;
  }
}
async function projectFileHash(path) {
  try {
    if (!(await stat(path)).isFile()) fail('SEMANTIC_INVALID', 'Project path must identify a regular file.');
    const hash = createHash('sha256');
    for await (const bytes of createReadStream(path)) hash.update(bytes);
    return hash.digest('hex');
  } catch (error) { if (error.code === 'ENOENT') return null; throw error; }
}

/** Process-local registry for bounded offline jobs. No job is created merely by querying it. */
export function createBlenderJobStore() {
  const jobs = new Map(); const ledger = new Map();
  const scope = context => {
    if (!context?.workspaceKey || !context?.owner) fail('AUTHORIZATION_REQUIRED', 'Job scope requires a workspace and caller.');
    return hashJson([context.workspaceKey, context.owner]);
  };
  const find = (jobId, context) => {
    const item = jobs.get(jobId);
    // Same error for absent and foreign jobs; do not reveal another caller's work.
    if (!item || item.scope !== scope(context)) fail('TARGET_GONE', 'No accessible job with this identity.');
    return item;
  };
  const view = item => structuredClone({ jobId: item.jobId, state: item.state, status: item.state === 'succeeded' ? 'complete' : item.state, progress: item.progress, effectState: item.effectState,
    ...(item.result ? { result: item.result } : {}), ...(item.error ? { error: item.error } : {}) });
  return {
    register({ idemKey, input, ...context }) {
      if (typeof idemKey !== 'string' || !idemKey || Buffer.byteLength(idemKey) > 128) fail('SCHEMA_INVALID', 'A 1–128 byte job idemKey is required.');
      const ownerScope = scope(context); const key = hashJson([ownerScope, idemKey]); const digest = hashJson(input);
      const prior = ledger.get(key);
      if (prior) { if (prior.digest !== digest) fail('IDEMPOTENCY_CONFLICT', 'Job idemKey was used with different input.'); return view(jobs.get(prior.jobId)); }
      const item = { jobId: `job_${randomUUID()}`, scope: ownerScope, state: 'queued', progress: 0, effectState: 'none' };
      jobs.set(item.jobId, item); ledger.set(key, { jobId: item.jobId, digest }); return view(item);
    },
    start(jobId, context) {
      const item = find(jobId, context);
      if (item.state !== 'queued') fail('REVISION_CONFLICT', 'Only a queued job can start.');
      item.state = 'running'; return view(item);
    },
    settle(jobId, context, { result, error, effectState = 'none' } = {}) {
      const item = find(jobId, context);
      if (item.state === 'cancelled') return view(item);
      if (item.state !== 'running') fail('REVISION_CONFLICT', 'Only a running job can settle.');
      if (!['none', 'partial', 'committed', 'unknown'].includes(effectState) || Number(Boolean(result)) + Number(Boolean(error)) !== 1) fail('SCHEMA_INVALID', 'Provide one job result or error and a valid effectState.');
      item.state = error ? 'failed' : 'succeeded'; item.progress = 1; item.effectState = effectState;
      if (error) item.error = structuredClone(error); else item.result = structuredClone(result);
      return view(item);
    },
    // Library-only: frozen blender_job schemas do not include reconciliation or its audit fields.
    reconcile(jobId, context, { observed } = {}) {
      if (typeof context?.owner !== 'string' || !context.owner.trim()) fail('AUTHORIZATION_REQUIRED', 'Reconciliation requires an identified caller.');
      scope(context);
      const item = find(jobId, context);
      if (!observed || typeof observed !== 'object' || Array.isArray(observed)
        || !['applied', 'not-applied', 'still-unknown'].includes(observed.kind)
        || !observed.evidence || typeof observed.evidence !== 'object' || Array.isArray(observed.evidence)
        || !Object.keys(observed.evidence).length) fail('SCHEMA_INVALID', 'Provide an observed conclusion and non-empty external evidence.');
      const auditedView = () => structuredClone({ ...view(item), ...item.reconciliation });
      const previous = item.reconciliation;
      // Terminal retries are the sole exception to the unknown-only admission rule.
      if (previous && previous.observed.kind !== 'still-unknown') {
        if (previous.observed.kind !== observed.kind) fail('IDEMPOTENCY_CONFLICT', 'Job reconciliation already established a different conclusion.');
        return auditedView();
      }
      if (item.effectState !== 'unknown') fail('SCHEMA_INVALID', 'Only jobs with unknown effects can be reconciled.');
      let observation;
      try { observation = structuredClone(observed); }
      catch { fail('SCHEMA_INVALID', 'Observed evidence must be independently cloneable.'); }
      const from = view(item);
      const to = observed.kind === 'applied' ? { state: 'succeeded', effectState: 'committed' }
        : observed.kind === 'not-applied' ? { state: 'failed', effectState: 'none' }
          : { state: item.state, effectState: item.effectState };
      const audit = { reconciledAt: new Date().toISOString(), reconciledBy: context.owner, observed: observation, from, to };
      if (observed.kind !== 'still-unknown') {
        Object.assign(item, to, { progress: 1 });
        // Keep genuine receipts only; an observation is not an execution result or error.
        if (observed.kind === 'applied') delete item.error;
        else delete item.result;
      }
      item.reconciliation = { ...audit, reconciliationHistory: [...(previous?.reconciliationHistory ?? []), audit] };
      return auditedView();
    },
    execute(args, context) {
      const item = find(args.jobId, context);
      if (args.action === 'cancel' && ['queued', 'running'].includes(item.state)) {
        // Running work is not claimed rolled back; late receipts cannot turn cancellation into success.
        item.effectState = item.state === 'running' ? 'unknown' : 'none'; item.state = 'cancelled';
      }
      if (args.action === 'result' && ['queued', 'running'].includes(item.state)) fail('BUSY', 'Job has no terminal result yet.');
      return view(item);
    },
    dispose() { jobs.clear(); ledger.clear(); },
  };
}


const PNG_SIGNATURE = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
const INSPECTION_COLORS = new Map([
  ['front', '#ff3b30'], ['right', '#34c759'], ['top', '#007aff'], ['iso_3_4', '#ffcc00'],
]);
const EXTRA_INSPECTION_COLORS = ['#af52de', '#ff9500', '#5ac8fa', '#ff2d55', '#a2845e', '#32ade6', '#ffd60a', '#30d158'];

function paethPredictor(a, b, c) {
  const p = a + b - c; const pa = Math.abs(p - a); const pb = Math.abs(p - b); const pc = Math.abs(p - c);
  return pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
}

function decodeInspectionPng(input) {
  const png = input?.png ?? input;
  if (!Buffer.isBuffer(png) && !(png instanceof Uint8Array)) fail('BLENDER_FRAME_FAILED', 'Blender did not return PNG bytes for an inspection view.');
  const bytes = Buffer.from(png);
  if (bytes.length < 33 || !bytes.subarray(0, 8).equals(PNG_SIGNATURE)) fail('BLENDER_FRAME_FAILED', 'Inspection view is not a valid PNG.');
  let width; let height; let bitDepth; let colorType; let interlace; const idat = [];
  for (let offset = 8; offset + 12 <= bytes.length;) {
    const length = bytes.readUInt32BE(offset); const end = offset + 12 + length;
    if (end > bytes.length) fail('BLENDER_FRAME_FAILED', 'Inspection PNG contains a truncated chunk.');
    const type = bytes.toString('ascii', offset + 4, offset + 8); const data = bytes.subarray(offset + 8, offset + 8 + length);
    if (type === 'IHDR') {
      if (length !== 13) fail('BLENDER_FRAME_FAILED', 'Inspection PNG has an invalid IHDR chunk.');
      width = data.readUInt32BE(0); height = data.readUInt32BE(4); bitDepth = data[8]; colorType = data[9]; interlace = data[12];
      if (!width || !height || bitDepth !== 8 || ![2, 6].includes(colorType) || data[10] !== 0 || data[11] !== 0 || interlace !== 0) {
        fail('BLENDER_FRAME_FAILED', 'Inspection PNG must be 8-bit, non-interlaced RGB or RGBA.');
      }
    } else if (type === 'IDAT') idat.push(data);
    else if (type === 'IEND') break;
    offset = end;
  }
  if (!width || !height || !idat.length) fail('BLENDER_FRAME_FAILED', 'Inspection PNG is missing image data.');
  const channels = colorType === 6 ? 4 : 3; const stride = width * channels;
  let raw;
  try { raw = inflateSync(Buffer.concat(idat)); }
  catch { fail('BLENDER_FRAME_FAILED', 'Inspection PNG IDAT data could not be inflated.'); }
  if (raw.length !== (stride + 1) * height) fail('BLENDER_FRAME_FAILED', 'Inspection PNG scanline data has an unexpected size.');
  const decoded = new Uint8Array(stride * height);
  for (let y = 0; y < height; y++) {
    const filter = raw[y * (stride + 1)]; const rowStart = y * (stride + 1) + 1; const destStart = y * stride;
    if (filter > 4) fail('BLENDER_FRAME_FAILED', `Inspection PNG uses unsupported filter type ${filter}.`);
    for (let x = 0; x < stride; x++) {
      const value = raw[rowStart + x]; const left = x >= channels ? decoded[destStart + x - channels] : 0;
      const above = y > 0 ? decoded[destStart + x - stride] : 0;
      const upperLeft = y > 0 && x >= channels ? decoded[destStart + x - stride - channels] : 0;
      const predictor = filter === 0 ? 0 : filter === 1 ? left : filter === 2 ? above : filter === 3 ? Math.floor((left + above) / 2) : paethPredictor(left, above, upperLeft);
      decoded[destStart + x] = (value + predictor) & 0xff;
    }
  }
  const pixels = new Uint8Array(width * height * 4);
  for (let src = 0, dst = 0; src < decoded.length; src += channels, dst += 4) {
    pixels[dst] = decoded[src]; pixels[dst + 1] = decoded[src + 1]; pixels[dst + 2] = decoded[src + 2];
    pixels[dst + 3] = channels === 4 ? decoded[src + 3] : 255;
  }
  return { width, height, pixels };
}

function inspectionColor(label, index) {
  const named = INSPECTION_COLORS.get(label);
  return named ?? EXTRA_INSPECTION_COLORS[(index - 4 + EXTRA_INSPECTION_COLORS.length) % EXTRA_INSPECTION_COLORS.length];
}

function rgbaFromHex(hex) { return [1, 3, 5].map(index => Number.parseInt(hex.slice(index, index + 2), 16)).concat(255); }

function blitInspectionCell(source, target, targetWidth, x0, y0, cellWidth, cellHeight) {
  for (let y = 0; y < cellHeight; y++) {
    const sy = Math.min(source.height - 1, Math.floor((y + 0.5) * source.height / cellHeight));
    for (let x = 0; x < cellWidth; x++) {
      const sx = Math.min(source.width - 1, Math.floor((x + 0.5) * source.width / cellWidth));
      const src = (sy * source.width + sx) * 4; const dst = ((y0 + y) * targetWidth + x0 + x) * 4;
      target[dst] = source.pixels[src]; target[dst + 1] = source.pixels[src + 1]; target[dst + 2] = source.pixels[src + 2]; target[dst + 3] = source.pixels[src + 3];
    }
  }
}

function composeInspectionSheet(frames, labels, layout, shading) {
  if (!frames.length || frames.length !== labels.length) fail('BLENDER_FRAME_FAILED', 'Inspection sheet has no matching view frames.');
  if (layout === '2x2' && frames.length !== 4) fail('SCHEMA_INVALID', 'The 2x2 inspection layout requires exactly four views.');
  if (!['2x2', '1xN'].includes(layout)) fail('SCHEMA_INVALID', `Unsupported inspection layout ${layout}.`);
  const decoded = frames.map(decodeInspectionPng); const cellWidth = decoded[0].width; const cellHeight = decoded[0].height;
  const columns = layout === '2x2' ? 2 : decoded.length; const rows = layout === '2x2' ? 2 : 1;
  const width = columns * cellWidth; const height = rows * cellHeight; const pixels = new Uint8Array(width * height * 4); const views = [];
  decoded.forEach((frame, index) => {
    const x = (index % columns) * cellWidth; const y = Math.floor(index / columns) * cellHeight;
    blitInspectionCell(frame, pixels, width, x, y, cellWidth, cellHeight);
    const cornerColor = inspectionColor(labels[index], index); const [red, green, blue, alpha] = rgbaFromHex(cornerColor);
    for (let cy = 0; cy < Math.min(8, cellHeight); cy++) for (let cx = 0; cx < Math.min(8, cellWidth); cx++) {
      const offset = ((y + cy) * width + x + cx) * 4;
      pixels[offset] = red; pixels[offset + 1] = green; pixels[offset + 2] = blue; pixels[offset + 3] = alpha;
    }
    const shadingUnavailable = frames[index]?.shadingUnavailable === true;
    const frameShading = shadingUnavailable ? undefined : frames[index]?.shading ?? shading;
    if (!shadingUnavailable && !frameShading) fail('BLENDER_FRAME_FAILED', 'Inspection view did not report its shading mode.');
    views.push({ label: labels[index], cornerColor, rect: [x, y, cellWidth, cellHeight],
      ...(shadingUnavailable ? { shadingUnavailable: true } : { shading: frameShading }) });
  });
  return { png: encodeRgbaPng(width, height, pixels), width, height, layout, views };
}

/* ----------------------------------------------------------------------------------------------------
 * 已发布采集图的附件引用。
 *
 * 采集值本身受 `additionalProperties: false` 的输出 schema 约束，塞不进附件字段；
 * 而 render 只拿得到 (args, value)。所以附件引用按 artifactId 记在进程内的有界表里，
 * render 用 value 里的 artifactId 回查。表只服务于“刚结束的这次调用/这个 job”，
 * 不承担历史回放：历史卡片的图片来自会话里已经落盘的 content 块，重启后照样显示。
 * ---------------------------------------------------------------------------------------------------- */
const CAPTURE_ATTACHMENT_LIMIT = 32;
const captureAttachments = new Map();

/** 记住一次采集的附件引用，超出上限时丢最旧的，避免长时间运行后无界增长。 */
function rememberCaptureAttachment(artifactId, attachment) {
  if (typeof artifactId !== 'string' || !artifactId) return;
  captureAttachments.delete(artifactId);
  captureAttachments.set(artifactId, attachment);
  while (captureAttachments.size > CAPTURE_ATTACHMENT_LIMIT) {
    const oldest = captureAttachments.keys().next();
    if (oldest.done) break;
    captureAttachments.delete(oldest.value);
  }
}

/**
 * 把 Host 附件引用投影成纯 JSON 字段。
 *
 * Host 的值快照拒绝类实例与 getter-only 对象，所以这里逐字段取原始值；没有
 * `attachmentId`（也没有验收 fake 提供的 `id`）就当作没有附件，宁可不显示图片。
 */
function projectCaptureAttachment(attachment) {
  if (!attachment || typeof attachment !== 'object') return undefined;
  const pick = key => (attachment[key] === undefined ? undefined : attachment[key]);
  const projected = {
    id: pick('id'), attachmentId: pick('attachmentId'), mediaType: pick('mediaType'),
    bytes: pick('bytes'), width: pick('width'), height: pick('height'), name: pick('name'),
    originalDimensions: pick('originalDimensions'), sha256: pick('sha256'),
  };
  // 工具结果要求无损 JSON：`undefined` 字段会以 "non-lossless JSON" 被拒，
  // 所以只保留真正有值的字段（与 Web 侧 losslessJson 的效果一致）。
  for (const key of Object.keys(projected)) {
    if (projected[key] === undefined) delete projected[key];
  }
  return projected.attachmentId || projected.id ? projected : undefined;
}

/** 采集值里可用于回查附件的 artifactId：同步采集在 data 上，任务结果在 data.result 上。 */
function captureArtifactIdOf(value) {
  const data = value && typeof value === 'object' ? value.data : undefined;
  if (!data || typeof data !== 'object') return undefined;
  if (typeof data.artifactId === 'string') return data.artifactId;
  const result = data.result;
  return result && typeof result === 'object' && typeof result.artifactId === 'string' ? result.artifactId : undefined;
}

/** Publish a frame from the already-bound workspace instance as immutable evidence. */
export function createBlenderCapture({ getViewport, getArtifactStore, getAttachments }) {
  return async (args, context, exec) => {
    const source = args.source === 'agentView' || args.source === 'humanView' ? 'live' : args.source;
    if (!['live', 'inspection_sheet', 'render'].includes(source)) fail('CAPABILITY_UNAVAILABLE', `Capture source ${args.source} is not connected.`);
    if (args.checkpointId || args.sequence || args.editorId || args.cameraId) fail('CAPABILITY_UNAVAILABLE', 'Requested capture selector is not connected.');
    const viewport = getViewport(); const status = viewport.status(context.workspaceKey);
    const connection = status?.connection;
    if (!connection?.connected) fail('TARGET_NOT_BOUND', 'This workspace has no running Blender target; capture never starts one.');
    const size = args.resolution ?? args.size ?? { width: 960, height: 540 };
    const frameSize = Array.isArray(size) ? size : [size.width, size.height];
    const send = (op, payload) => {
      if (op === 'render.still') exec?.onJobDispatch?.();
      return viewport.command({ id: randomUUID(), targetId: args.targetId, generation: args.generation,
        runtimeGeneration: connection.runtimeGeneration, op, payload, ...(exec?.deadlineMs ? { deadlineMs: exec.deadlineMs } : {}) }, exec?.signal, context.workspaceKey, context.projectPath, context.workspaceRoot);
    };
    // Human panel frames can be available even when the runtime cannot admit Agent commands.
    if (!connection.hello) await send('hello', {});
    let png; let views; let outputWidth = frameSize[0]; let outputHeight = frameSize[1]; let layout; let workspace; let shading; let shadingUnavailable = false;
    if (source === 'inspection_sheet') {
      const presets = args.views ?? ['front', 'right', 'top', 'iso_3_4'];
      layout = args.layout ?? '2x2';
      const before = await send('view.get', {});
      const beforeView = before?.view ?? before;
      const beforeViewAvailable = before?.viewAvailable ?? beforeView?.viewAvailable;
      const frames = [];
      try {
        if (beforeViewAvailable === false) {
          if (args.restoreWorkspaceOnCapture !== true) {
            fail('CAPABILITY_UNAVAILABLE', 'inspection_sheet requires a workspace with a VIEW_3D region; switch to modeling or shading, or set restoreWorkspaceOnCapture=true.', {
              workspace: beforeView?.workspace ?? null, viewAvailable: false,
            });
          }
          await send('view.set', { changes: { workspace: 'modeling' } });
          const switched = await send('view.get', {});
          const switchedView = switched?.view ?? switched;
          const switchedViewAvailable = switched?.viewAvailable ?? switchedView?.viewAvailable;
          if (switchedViewAvailable !== true) {
            fail('CAPABILITY_UNAVAILABLE', 'inspection_sheet could not switch to modeling with a usable VIEW_3D region; switch to modeling or shading manually.', {
              workspace: switchedView?.workspace ?? 'modeling', viewAvailable: switchedViewAvailable ?? null,
            });
          }
        }
        if (args.shading) await send('view.set', { changes: { shading: args.shading } });
        for (const preset of presets) {
          await send('view.preset', { preset });
          const frame = await viewport.frame({ input: [], size: frameSize, editors: [] }, exec?.signal, context.workspaceKey, context.projectPath, context.workspaceRoot);
          if (!frame?.shading) {
            const observed = await send('view.get', {});
            const view = observed?.view ?? observed;
            const unavailable = (observed?.viewAvailable ?? view?.viewAvailable) === false;
            frames.push({ png: frame?.png ?? frame, workspace: frame?.workspace ?? view?.workspace,
              ...(unavailable ? { shadingUnavailable: true } : { shading: view?.shading }) });
          } else frames.push(frame);
        }
        const frameHashes = frames.map(frame => createHash('sha256').update(frame?.png ?? frame).digest('hex'));
        if (new Set(frameHashes).size !== frameHashes.length) {
          fail('BLENDER_FRAME_FAILED', 'Inspection sheet captured duplicate frames; refusing to compose pseudo views.', {
            frameCount: frameHashes.length, uniqueFrameCount: new Set(frameHashes).size,
          });
        }
      } finally {
        const restore = before?.view ?? before;
        if (restore && typeof restore === 'object') {
          // The runtime accepts a closed set of change keys; forwarding the whole view.get payload
          // (which carries e.g. viewRevision) would be rejected and the restore silently lost.
          const allowed = ['workspace', 'shading', 'overlays', 'rotation', 'location', 'distance', 'projection'];
          const changes = {};
          for (const key of allowed) if (restore[key] !== undefined) changes[key] = restore[key];
          const shading = before?.shading ?? restore.shading;
          if (changes.shading === undefined && shading !== undefined) changes.shading = shading;
          if (Object.keys(changes).length) await send('view.set', { changes }).catch(() => {});
        }
      }
      const sheet = composeInspectionSheet(frames, presets, layout, args.shading ?? beforeView?.shading);
      png = sheet.png; views = sheet.views; outputWidth = sheet.width; outputHeight = sheet.height;
      workspace = frames[0]?.workspace ?? beforeView?.workspace;
      shadingUnavailable = frames[0]?.shadingUnavailable === true;
      shading = shadingUnavailable ? undefined : frames[0]?.shading ?? args.shading ?? beforeView?.shading;
    } else if (source === 'render') {
      const result = await send('render.still', { engine: args.engine ?? 'EEVEE', size: frameSize, ...(args.samples !== undefined ? { samples: args.samples } : {}) });
      if (!result || typeof result.filepath !== 'string') fail('BLENDER_FRAME_FAILED', 'Blender did not return a still-render filepath.');
      try {
        png = await readFile(result.filepath);
      } catch (error) {
        fail('BLENDER_FRAME_FAILED', 'Blender still render output could not be read.', { runtimeCode: error?.code ?? null });
      } finally {
        await rm(result.filepath, { force: true }).catch(() => {});
      }
    } else {
      const request = { input: [], size: frameSize, editors: [] };
      const result = await viewport.frame(request, exec?.signal, context.workspaceKey, context.projectPath, context.workspaceRoot);
      png = result?.png ?? result;
      workspace = result?.workspace;
      shading = result?.shading;
      if (!workspace || !shading) {
        const observed = await send('view.get', {});
        const view = observed?.view ?? observed;
        workspace ??= view?.workspace;
        shadingUnavailable = (observed?.viewAvailable ?? view?.viewAvailable) === false;
        shading = shadingUnavailable ? undefined : shading ?? view?.shading;
      }
      if (!workspace || (!shadingUnavailable && !shading)) fail('BLENDER_FRAME_FAILED', 'Live capture did not report its workspace and shading.');
    }
    if (!Buffer.isBuffer(png)) fail('BLENDER_FRAME_FAILED', 'Blender did not return a PNG frame.');
    const byteLength = png.length;
    if (byteLength > (args.budget?.maxOutputBytes ?? Infinity)) fail('OUTPUT_LIMIT', 'Captured PNG exceeds maxOutputBytes.');
    if (outputWidth * outputHeight > (args.budget?.maxTotalPixels ?? Infinity)) fail('OUTPUT_LIMIT', 'Captured frame exceeds maxTotalPixels.');
    const store = getArtifactStore?.();
    if (!store) fail('CAPABILITY_UNAVAILABLE', 'Capture artifact publisher is not connected.');
    const binding = { workspaceId: context.workspaceKey, actor: context.owner, targetId: args.targetId, generation: args.generation, runtimeGeneration: connection.runtimeGeneration };
    // Direct-call governance: capture publication stays bound to the caller workspace/target but no
    // longer needs a manually issued grant. An explicit grantId is still validated when supplied.
    const published = await store.put({ ...binding, bytes: png, mediaType: 'image/png',
      ...(typeof args.grantId === 'string' && args.grantId ? { grantId: args.grantId } : { grantId: 'artifact:direct-call' }),
      // disk.js requires authorize() to resolve exactly `true`; assertCaptureScope resolves undefined.
      authorizeStore: async (request) => {
        if (context.assertCaptureScope) await context.assertCaptureScope();
        return request.workspaceId === context.workspaceKey && request.actor === context.owner;
      },
    });
    // 图片交付：附件只是“给模型和卡片看的一份副本”，原始证据仍以 ArtifactStore 为准。
    // 附件服务缺失或保存失败时静默降级为纯文本结果，不影响采集本身已经提交的产物。
    try {
      const attachments = getAttachments?.();
      if (attachments && typeof attachments.saveImage === 'function') {
        const saved = await attachments.saveImage({
          data: png, mediaType: 'image/png', name: `blender-capture-${published.artifactId}.png`,
        });
        const attachment = projectCaptureAttachment(saved);
        if (attachment) rememberCaptureAttachment(published.artifactId, attachment);
      }
    } catch { /* 降级为纯文本：artifactId/sha256 仍然完整返回 */ }
    return { artifactId: published.artifactId, sha256: published.sha256, mediaType: 'image/png', width: outputWidth, height: outputHeight,
      ...(workspace ? { workspace } : {}), ...(shading ? { shading } : {}),
      ...(shadingUnavailable ? { shadingUnavailable: true, limitations: ['no VIEW_3D region: shading is not observable in this workspace'] } : {}),
      capturedAt: new Date().toISOString(), source: args.source, ...(views ? { layout, views } : {}), ...(args.engine ? { engine: args.engine } : {}), ...(args.samples ? { samples: args.samples } : {}) };
  };
}

/** Tool fields are supplied only by the schema SSOT; this module owns behavior, not a second schema. */
export function createBlenderTools({ getViewport, coordinator, resolveContext, getDisclosure = () => null, specStore = null, artifactStore = null, getSpecStore = () => specStore, getArtifactStore = () => artifactStore, getAttachments = () => undefined, referenceAnalyze = null, verify = null, capture = null, job = null, jobStore = createBlenderJobStore() } = {}) {
  const plans = new Map();
  const captureService = capture ?? (getArtifactStore() ? createBlenderCapture({ getViewport, getArtifactStore, getAttachments }) : null);
  const jobRuns = new Map();
  async function runJob({ name, action, args, context, exec, operation, resultOf = value => value, finished = () => {} }) {
    if (!jobStore) fail('CAPABILITY_UNAVAILABLE', 'Long operations require a job registry.');
    if (exec?.signal?.aborted) fail('ABORTED', 'Operation was cancelled before job registration.');
    // Register before scheduling even when trying the synchronous fast path. The same promise
    // survives its caller's budget; neither handoff nor cancellation replays/aborts the command.
    const registered = jobStore.register({ ...context, idemKey: args.idemKey ?? args.write?.idemKey ?? randomUUID(), input: { name, args } });
    const receipt = envelope(name, action, { jobId: registered.jobId, status: 'queued', ...(name === 'blender_capture' ? { source: 'render' } : {}) });
    let pending = jobRuns.get(registered.jobId);
    if (!pending && registered.state === 'queued') {
      let submitted = false;
      const workerExec = { ...exec, signal: undefined, deadlineMs: args.timeoutMs > 30000 ? args.timeoutMs : 3600000,
        onJobDispatch: () => { submitted = true; } };
      pending = new Promise(resolveJob => setImmediate(async () => {
        let value; let error;
        try {
          if (jobStore.execute({ action: 'status', jobId: registered.jobId }, context).state === 'cancelled') return;
          jobStore.start(registered.jobId, context);
          value = await operation(workerExec);
          jobStore.settle(registered.jobId, context, { result: resultOf(value), effectState: 'committed' });
        } catch (cause) {
          error = mappedError(cause);
          // Once submitted, a failed render/export can have changed files or scene state.
          // A negative/unknown receipt is not proof of rollback, even if a lower layer defaults to none.
          const effectState = submitted ? (error.details?.effectState === 'committed' ? 'committed' : 'unknown') : error.details?.effectState ?? 'none';
          error.details.effectState = effectState;
          jobStore.settle(registered.jobId, context, { error: { code: error.code, message: error.message, details: error.details }, effectState });
        } finally {
          finished(value ?? receipt, error);
          resolveJob({ value, error });
          jobRuns.delete(registered.jobId);
        }
      }));
      jobRuns.set(registered.jobId, pending);
    }
    if (!pending || args.async === true || args.timeoutMs > 30000) return receipt;
    let timer;
    try {
      const outcome = await Promise.race([pending, new Promise(resolveBudget => { timer = setTimeout(() => resolveBudget(null), args.timeoutMs ?? 30000); })]);
      if (!outcome) return receipt;
      // Preserve the existing synchronous receipt when only job-result evidence was missing;
      // the job itself remains failed and never advertises an unverified file as its product.
      if (outcome.error && !outcome.value) throw outcome.error;
      return outcome.value ?? receipt;
    } finally { clearTimeout(timer); }
  }

  const unavailable = (name, action) => {
    const missing = { blender_project: 'an in-process project lifecycle handler for the requested action', blender_scene_query: 'runtime serializer for requested kind/fields/cursor', blender_scene_apply: 'runtime object.ensure mesh implementation (use mesh.primitive)', blender_spec_apply: 'authorized immutable artifact reader', blender_spec_revision: 'authorized SpecStore service', blender_view: 'runtime handler for requested view fields', blender_capture: 'authorized capture/checkpoint artifact publisher', blender_verify: 'independent assertion observer and report publisher', blender_reference_analyze: 'reference analysis pipeline service', blender_job: 'background worker job registry' }[name] ?? 'verified runtime implementation';
    fail('CAPABILITY_UNAVAILABLE', `${name}.${action} requires ${missing}.`, { tool: name, action, missingService: missing, recovery: 'Inspect blender_capabilities; choose an implemented action.' });
  };
  async function contextFor(exec) {
    const context = await resolveContext(exec);
    if (!context?.workspaceKey || !context?.owner) fail('AUTHORIZATION_REQUIRED', 'A proven session and workspace are required.');
    return context;
  }
  function storageRequest(context, record, args, exec) {
    const generation = record.generation;
    // Direct-call governance: artifact/spec publication stays bound to the caller workspace and target.
    // An explicit grantId is still validated strictly; without one the binding identity is the authorization.
    const directGrant = typeof args.grantId === 'string' && args.grantId ? args.grantId : 'artifact:direct-call';
    return { workspaceId: context.workspaceKey, actor: context.owner, grantId: directGrant, direct: !args.grantId,
      authorizeStore: async request => {
        const fresh = await contextFor(exec);
        if (fresh.workspaceKey !== context.workspaceKey || fresh.owner !== context.owner) fail('CONFIG_STALE', 'Storage caller or workspace changed.');
        if (request.workspaceId !== context.workspaceKey || request.actor !== context.owner) return false;
        if (['artifact:write', 'spec:create', 'spec:commit'].includes(request.action)) {
          const current = coordinator.record(fresh);
          if (current.generation !== generation) fail('GENERATION_MISMATCH', 'Storage authorization target changed.');
          // Only "artifact:direct-call" is skipped: it is a presence marker for disk.js, never a real grant.
          const effectiveGrant = request.direct ? null : (request.grantId ?? args.grantId);
          if (effectiveGrant && effectiveGrant !== 'artifact:direct-call') coordinator.assertGrant(effectiveGrant, fresh, current, 'scene');
        }
        return true;
      } };
  }
  async function analyzeBasic(args, context, record, exec, artifactStore) {
    if (args.grantId) coordinator.assertGrant(args.grantId, context, record, 'scene');
    const profile = args.profile ?? 'basic';
    if (profile !== 'basic' && profile !== 'whitebox_v2' || profile === 'basic' && args.pipelineVersion && args.pipelineVersion !== 'cpu-basic-png-1.0.0') fail('CAPABILITY_UNSUPPORTED', 'Only basic and whitebox_v2 reference profiles are implemented.');
    const request = storageRequest(context, record, args, exec);
    const sourceIds = new Set(args.references.map(item => item.sourceId));
    if (sourceIds.size !== args.references.length || (args.regions ?? []).some(region => !sourceIds.has(region.sourceId)) || (args.anchors ?? []).some(anchor => !sourceIds.has(anchor.sourceId))) fail('SEMANTIC_INVALID', 'Reference source IDs must be unique and every ROI/anchor must name an input source.');
    if (profile === 'whitebox_v2') {
      const results = [];
      for (const reference of args.references) {
        if (!reference.artifactId || reference.gallery) fail('EVIDENCE_INCOMPLETE', 'whitebox_v2 requires a frozen reference artifact.');
        const frozen = await artifactStore.get({ ...request, artifactId: reference.artifactId, ...(reference.sha256 ? { sha256: reference.sha256 } : {}) });
        const normalized = normalizeReferenceImage(frozen.bytes, { frameIndex: reference.frameIndex });
        const anchors = (args.anchors ?? []).filter(anchor => anchor.sourceId === reference.sourceId);
        if (anchors.some(anchor => !Array.isArray(anchor.p1) || !Array.isArray(anchor.p2) || !Number.isFinite(anchor.lengthMeters))) fail('SCHEMA_INVALID', 'whitebox_v2 anchors require normalized p1/p2 and lengthMeters.');
        const analysis = analyzeReferenceWhiteboxV2(normalized, { anchors: anchors.map(({ p1, p2, lengthMeters }) => ({ p1, p2, lengthMeters })) });
        const maskArtifact = await artifactStore.put({ ...request, bytes: Buffer.from(analysis.mask.bytes), mediaType: 'application/x-dsh-blender-mask' });
        const edgeArtifact = await artifactStore.put({ ...request, bytes: Buffer.from(analysis.edges.bytes), mediaType: 'application/x-dsh-blender-edges' });
        const { bytes: _maskBytes, ...mask } = analysis.mask; const { bytes: _edgeBytes, ...edges } = analysis.edges;
        results.push({ sourceId: reference.sourceId, sourceArtifactId: reference.artifactId, sourceSha256: normalized.sourceSha256,
          result: { ...analysis, mask: { ...mask, artifactId: maskArtifact.artifactId }, edges: { ...edges, artifactId: edgeArtifact.artifactId } } });
      }
      const report = { contractVersion: 1, profile: 'whitebox_v2', source: 'frozen-artifact', results };
      const published = await artifactStore.put({ ...request, bytes: canonicalize(report), mediaType: 'application/json' });
      const first = results[0].result;
      const { mask, edges } = first;
      return { runId: `reference_${randomUUID()}`, profile, resultArtifactId: published.artifactId, sha256: published.sha256,
        status: first.calibration.status, completedStages: ['normalize', 'whitebox-v2', 'metric-calibration'],
        unresolved: first.calibration.status === 'undecidable' ? first.undecidable.map(detail => ({ stageId: 'metric-calibration', code: 'METRIC_UNCALIBRATED', detail })) : [],
        mask, edges, bbox: first.bbox, aspectRatio: first.aspectRatio, centroidPx: first.centroidPx, symmetryScore: first.symmetryScore,
        palette: first.palette, specularRatio: first.specularRatio, surfaceSuggestion: first.surfaceSuggestion, calibration: first.calibration,
        undecidable: first.undecidable, elapsedMs: first.elapsedMs };
    }
    const inputs = []; const unresolved = [];
    for (const reference of args.references) {
      if (!reference.artifactId || reference.gallery) fail('EVIDENCE_INCOMPLETE', 'CPU basic analysis requires a frozen input artifact; gallery IDs are not artifact identities.');
      const frozen = await artifactStore.get({ ...request, artifactId: reference.artifactId, ...(reference.sha256 ? { sha256: reference.sha256 } : {}) });
      const normalized = normalizeReferenceImage(frozen.bytes, { frameIndex: reference.frameIndex });
      const product = await artifactStore.put({ ...request, bytes: normalized.bytes, mediaType: normalized.mediaType });
      const regions = (args.regions ?? []).filter(region => region.sourceId === reference.sourceId).map(region => ({ regionId: region.regionId, ...createRoiMapping({ widthPx: normalized.widthPx, heightPx: normalized.heightPx, rectPx: region.rectPx }) }));
      const readPixels = mapping => {
        const [left, top, width, height] = mapping.rectPx; const sums = [0, 0, 0, 0];
        for (let y = top; y < top + height; y++) for (let x = left; x < left + width; x++) for (let c = 0; c < 4; c++) sums[c] += normalized.pixels[(y * normalized.widthPx + x) * 4 + c];
        return { meanRgba: sums.map(value => value / (width * height)), sampledPixels: width * height };
      };
      const whole = createRoiMapping({ widthPx: normalized.widthPx, heightPx: normalized.heightPx });
      inputs.push({ sourceId: reference.sourceId, source: { artifactId: frozen.artifactId, sha256: frozen.sha256 }, artifactId: product.artifactId, sha256: product.sha256,
        widthPx: normalized.widthPx, heightPx: normalized.heightPx, decoder: normalized.decoder, configSha256: normalized.configSha256,
        confidence: { dimensions: 1, pixelRead: 1, geometry: null }, undecidable: ['physical scale', 'hidden geometry', 'material identity'], assumptions: normalized.assumptions,
        pixels: readPixels(whole), regions: regions.map(region => ({ ...region, pixels: readPixels(region) })) });
    }
    for (const anchor of args.anchors ?? []) unresolved.push({ stageId: 'metric-calibration', code: 'CAPABILITY_UNSUPPORTED', sourceIds: [anchor.sourceId], detail: 'CPU basic does not infer 3D scale from anchors.' });
    const report = { contractVersion: 1, profile: 'basic', pipelineVersion: 'cpu-basic-png-1.0.0', source: 'frozen-artifact', confidence: { pixelRead: 1, geometry: null },
      undecidable: ['3D geometry and physical dimensions require additional observations.'], inputs, unresolved };
    const published = await artifactStore.put({ ...request, bytes: canonicalize(report), mediaType: 'application/json' });
    return { resultArtifactId: published.artifactId, sha256: published.sha256, status: unresolved.length ? 'partial' : 'complete', completedStages: ['normalize', 'roi-mapping', 'pixel-read'], unresolved };
  }
  async function verifyBasic(args, context, record, exec, artifactStore) {
    // Verification is read-only evidence: an explicit grantId is still validated, but no manual
    // grant is required for a direct call.
    if (args.grantId) coordinator.assertGrant(args.grantId, context, record, 'scene');
    for (const assertion of args.assertions) {
      if (assertion.kind === 'exists' && typeof assertion.expected !== 'boolean') fail('SEMANTIC_INVALID', 'exists assertion expected must be boolean.');
    }
    const request = storageRequest(context, record, args, exec); let observation = null; let reason = null;
    if (args.source === 'live') {
      const bvhAssertions = args.assertions.filter(item => item.kind === 'bvh_intersection');
      const relations = args.assertions.some(item => ['no_overlap', 'contact', 'clearance', 'assembly'].includes(item.kind));
      const ids = [...new Set(args.assertions.flatMap(item => [typeof item.subject === 'string' ? item.subject : item.subject?.stableId ?? item.subject?.name,
        ...(['no_overlap', 'contact', 'clearance', 'assembly', 'bvh_intersection'].includes(item.kind) ? [item.reference] : [])]).filter(Boolean))];
      const bvhPairs = bvhAssertions.filter(item => item.reference).map(item => ({
        meshA: typeof item.subject === 'string' ? item.subject : item.subject?.stableId ?? item.subject?.name,
        meshB: item.reference,
        ...(Array.isArray(item.expected?.frames) ? { frames: item.expected.frames } : {}),
        toleranceMm: item.expected?.toleranceMm ?? 0,
        useEvaluated: true,
        maxIntersectingPairs: item.expected?.maxIntersectingPairs ?? 0,
        minSignedDistanceMm: item.expected?.minSignedDistanceMm ?? 0,
        maxNegativeVertices: item.expected?.maxNegativeVertices ?? 0,
      })).filter(pair => pair.meshA);
      const sampleFrames = [...new Set(args.assertions.filter(item => item.kind === 'animation')
        .flatMap(item => item.expected?.sampleFrames ?? item.expected?.frames ?? []))]
        .filter(Number.isSafeInteger).slice(0, 32);
      const kinds = ['full'];
      if (args.assertions.some(item => item.kind === 'material')) kinds.push('nodes');
      if (args.assertions.some(item => item.kind === 'animation')) kinds.push('animation');
      const rows = [];
      let base = null;
      for (const kind of kinds) {
        const queried = await execute('blender_scene_query', { action: 'query', live: { targetId: args.targetId ?? record.targetId, generation: args.generation ?? record.generation },
          kind, ids, limit: 1000, ...(kind === 'full' && relations ? { relations: true } : {}),
          ...(kind === 'full' && bvhPairs.length ? { bvhPairs } : {}),
          ...(kind === 'animation' && sampleFrames.length ? { sampleFrames } : {}) }, exec);
        const data = queried.data ?? queried;
        rows.push(data); if (kind === 'full') base = data;
      }
      const merged = new Map();
      for (const data of rows) for (const item of data.items ?? []) {
        const key = item.stableId ?? item.name;
        merged.set(key, { ...(merged.get(key) ?? {}), ...item });
      }
      const animation = rows.find(data => data.frameCurrent !== undefined || data.sampleFramesApplied !== undefined);
      observation = { ...(base ?? {}), ...(animation ?? {}), items: [...merged.values()], truncated: rows.some(data => data.truncated === true) };
    } else if (args.source === 'artifact') {
      if (!args.artifactId || !args.sha256) fail('SEMANTIC_INVALID', 'Artifact verification requires artifactId and sha256.');
      const frozen = await artifactStore.get({ ...request, artifactId: args.artifactId, sha256: args.sha256 });
      if (frozen.mediaType !== 'application/json') fail('EVIDENCE_INCOMPLETE', 'Structural verification requires a JSON scene-query artifact.');
      observation = parseStrictJson(frozen.bytes.toString('utf8'));
      if (!Array.isArray(observation.items) || typeof observation.truncated !== 'boolean') fail('EVIDENCE_INCOMPLETE', 'Artifact lacks scene-query items and explicit completeness.');
    } else reason = 'Checkpoint reader is unavailable; live memory cannot prove persistence.';
    const items = observation?.items ?? [];
    const selected = subject => {
      const key = typeof subject === 'string' ? subject : subject?.stableId ?? subject?.name;
      return items.find(item => item.stableId === key || item.name === key);
    };
    const tolerance = assertion => assertion.tolerance?.value ?? 0;
    const close = (actual, expected, tol) => Array.isArray(expected) && Array.isArray(actual) && expected.length === actual.length && expected.every((value, index) => typeof value === 'number' ? Math.abs(actual[index] - value) <= tol : actual[index] === value);
    const boundsDimensions = item => item?.bboxWorld?.min && item?.bboxWorld?.max ? item.bboxWorld.max.map((value, i) => value - item.bboxWorld.min[i]) : null;
    const numericClose = (actual, expected, tol) => typeof expected === 'number' && Number.isFinite(actual) && Number.isFinite(expected)
      ? Math.abs(actual - expected) <= tol
      : Array.isArray(actual) && Array.isArray(expected) && actual.length === expected.length
        ? expected.every((value, index) => numericClose(actual[index], value, tol)) : isDeepStrictEqual(actual, expected);
    const assertions = await Promise.all(args.assertions.map(async assertion => {
      const item = selected(assertion.subject); let status = 'unknown'; let actual = null; let limitation = reason;
      if (!reason && assertion.kind === 'exists') { actual = Boolean(item); if (item || observation?.truncated === false) { status = actual === assertion.expected ? 'pass' : 'fail'; } else limitation = 'Truncated observation cannot prove absence.'; }
      else if (!reason && ['transform', 'dimension', 'dimensions'].includes(assertion.kind) && item) {
        const expected = assertion.expected; const actualValue = assertion.kind === 'transform' ? item.scale : item.dimensions ?? boundsDimensions(item); actual = actualValue;
        if (Array.isArray(expected)) status = close(actualValue, expected, tolerance(assertion)) ? 'pass' : 'fail';
        else if (expected && typeof expected === 'object' && Array.isArray(expected.scale)) status = close(item.scale, expected.scale, tolerance(assertion)) ? 'pass' : 'fail';
        else limitation = 'Expected dimensions must be an array or scale object.';
      } else if (!reason && assertion.kind === 'grounded' && item) {
        actual = item.bboxWorld?.min?.[2] !== undefined ? item.bboxWorld.min[2] <= tolerance(assertion) : null;
        if (actual !== null) status = actual === assertion.expected ? 'pass' : 'fail'; else limitation = 'Object has no bboxWorld evidence.';
      } else if (!reason && ['contact', 'clearance', 'no_overlap'].includes(assertion.kind) && item) {
        const field = assertion.kind === 'no_overlap' ? 'noOverlap' : assertion.kind;
        const reference = assertion.reference ? selected(assertion.reference) : null;
        const table = observation?.relations?.[field] ?? {};
        const pair = reference ? [item.stableId || item.name, reference.stableId || reference.name] : [];
        // Read either orientation; Python and JavaScript order non-BMP names differently.
        const pairKey = pair.length ? [pair.join('|'), [...pair].reverse().join('|')].find(key => Object.hasOwn(table, key)) : null;
        const evidence = pairKey ? table[pairKey] : null;
        const valid = assertion.kind === 'clearance' ? typeof evidence === 'number' && Number.isFinite(evidence) && evidence >= 0 : typeof evidence === 'boolean';
        if (valid) {
          actual = evidence;
          if (assertion.kind === 'clearance') {
            const tol = tolerance(assertion) * ({ m: 1, cm: 0.01, mm: 0.001 }[assertion.tolerance?.unit ?? 'm'] ?? NaN);
            const expected = assertion.expected;
            if (!Number.isFinite(tol)) limitation = 'Clearance tolerance requires m, cm or mm.';
            else if (typeof expected === 'number' && Number.isFinite(expected)) status = Math.abs(actual - expected) <= tol ? 'pass' : 'fail';
            else if (Array.isArray(expected) && expected.length === 2 && expected.every(Number.isFinite) && expected[0] <= expected[1]) status = actual >= expected[0] - tol && actual <= expected[1] + tol ? 'pass' : 'fail';
            else limitation = 'Expected clearance must be a number in metres or an inclusive [min, max] interval.';
          } else if (assertion.kind === 'contact' && assertion.tolerance && assertion.tolerance.value * ({ m: 1, cm: 0.01, mm: 0.001 }[assertion.tolerance.unit] ?? NaN) !== 0.002) {
            limitation = 'Contact relation evidence uses a fixed 0.002 m tolerance; the requested tolerance was not observed.';
          } else if (typeof assertion.expected === 'boolean') status = actual === assertion.expected ? 'pass' : 'fail';
          else limitation = 'Expected relation must be boolean.';
        } else limitation = `Runtime observation has no valid ${field} evidence for subject/reference pair.`;
      } else if (assertion.kind === 'bvh_intersection') {
        const expected = assertion.expected && typeof assertion.expected === 'object' ? assertion.expected : {};
        const meshA = typeof assertion.subject === 'string' ? assertion.subject : assertion.subject?.stableId ?? assertion.subject?.name;
        const meshB = assertion.reference;
        const reference = meshB ? selected(meshB) : null;
        const evidence = Array.isArray(observation?.bvhIntersections)
          ? observation.bvhIntersections.find(pair => pair.meshA === meshA && pair.meshB === meshB) : null;
        const report = evidence?.available === true ? evidence.report : null;
        const frames = Array.isArray(report?.frames) ? report.frames : null;
        actual = report ? { meshA, meshB, intersectingPairs: report.intersectingPairs ?? null,
          minSignedDistanceMm: report.minSignedDistanceMm ?? null, negativeVertices: report.negativeVertices ?? null,
          deepPenetratingVertices: report.deepPenetratingVertices ?? null, frames, toleranceMm: report.toleranceMm ?? null,
          use_evaluated: report.use_evaluated ?? null } : null;
        if (!item || !reference) limitation = 'BVH subject or reference object is not present in the scene observation.';
        else if (!Array.isArray(observation?.bvhIntersections)) limitation = 'Scene-query did not return BVH evidence.';
        else if (!evidence) limitation = 'Scene-query returned no BVH evidence for the requested directed pair.';
        else if (evidence.available !== true) limitation = evidence.reason ?? 'BVH evidence is unavailable.';
        else if (!frames || (Array.isArray(expected.frames) && expected.frames.some(frame => !frames.some(sample => sample.frame === frame))))
          limitation = 'One or more requested BVH frames were not evaluated.';
        else {
          const maxPairs = expected.maxIntersectingPairs ?? 0;
          const minDistance = expected.minSignedDistanceMm ?? 0;
          const maxNegative = expected.maxNegativeVertices ?? 0;
          const metrics = [actual.intersectingPairs, actual.minSignedDistanceMm, actual.negativeVertices];
          if (!Number.isInteger(maxPairs) || maxPairs < 0 || !Number.isFinite(minDistance) || !Number.isInteger(maxNegative) || maxNegative < 0
            || !Number.isInteger(metrics[0]) || !Number.isFinite(metrics[1]) || !Number.isInteger(metrics[2])) {
            limitation = 'BVH report or requested thresholds lack valid metric evidence.';
          } else {
            status = actual.intersectingPairs <= maxPairs && actual.minSignedDistanceMm >= minDistance
              && actual.negativeVertices <= maxNegative ? 'pass' : 'fail';
          }
        }
      } else if (!reason && assertion.kind === 'topology' && item) {
        actual = { vertices: item.vertices, edges: item.edges, faces: item.faces, triangles: item.triangles, nonManifoldEdges: item.nonManifoldEdges, looseParts: item.looseParts, hasNormalsFlipped: item.hasNormalsFlipped, uvLayers: item.uvLayers, activeUvLayer: item.activeUvLayer };
        const expected = assertion.expected && typeof assertion.expected === 'object' ? assertion.expected : {};
        const keys = Object.keys(expected);
        status = keys.length && keys.every(key => key === 'maxTriangles'
          ? typeof expected[key] === 'number' && Number.isFinite(expected[key]) && actual.triangles <= expected[key]
          : JSON.stringify(actual[key]) === JSON.stringify(expected[key])) ? 'pass' : 'fail';
      } else if (!reason && assertion.kind === 'rig' && item) {
        actual = item.rig ?? null; const expected = assertion.expected && typeof assertion.expected === 'object' ? assertion.expected : {};
        const keys = Object.keys(expected); status = actual && keys.length && keys.every(key => JSON.stringify(actual[key]) === JSON.stringify(expected[key])) ? 'pass' : 'fail';
      } else if (!reason && assertion.kind === 'material' && item) {
        const expected = assertion.expected && typeof assertion.expected === 'object' ? assertion.expected : {};
        const slots = Array.isArray(item.materialSlots) ? item.materialSlots : null;
        const chosen = expected.slotIndex === undefined ? slots : slots?.filter((slot, index) => index === expected.slotIndex);
        const checks = []; const gaps = [];
        const check = (label, value, predicate) => { if (value === undefined || value === null) gaps.push(label); else checks.push(predicate(value)); };
        actual = { materialSlotCount: item.materialSlotCount ?? slots?.length ?? null,
          emptySlotCount: item.emptySlotCount ?? item.emptyMaterialSlotCount ?? (slots ? slots.filter(slot => !slot || slot.hasMaterial === false).length : null),
          smoothRatio: item.smoothRatio ?? null, materialSlots: slots };
        check('material slot count', actual.materialSlotCount, value => expected.materialSlotCount === undefined ? value > 0 : value === expected.materialSlotCount);
        check('empty material slots', actual.emptySlotCount, value => value === (expected.emptySlotCount ?? expected.emptyMaterialSlotCount ?? 0));
        if (!chosen?.length) gaps.push('requested material slot');
        for (const slot of chosen ?? []) {
          if (!slot || slot.hasMaterial === false) { checks.push(false); continue; }
          check('Principled presence', slot.principledPresent, value => value === (expected.principledPresent ?? true));
          check('Principled output connection', slot.principledConnected, value => value === (expected.principledConnected ?? true));
          if (!Array.isArray(slot.imageTextures)) gaps.push('image texture existence');
          else if (expected.imageExists !== undefined) {
            if (!slot.imageTextures.length) gaps.push('no image texture exists to verify imageExists');
            else for (const image of slot.imageTextures) check('imageExists', image.imageExists, value => value === expected.imageExists);
          } else for (const image of slot.imageTextures) check('imageExists', image.imageExists, value => value === true);
          if (expected.imageTextures && Array.isArray(slot.imageTextures)) for (const texture of expected.imageTextures) {
            const observed = slot.imageTextures.find(image => image.imageDatablockName === (typeof texture === 'string' ? texture : texture.imageDatablockName));
            if (!observed) { if (slot.truncated) gaps.push('truncated image texture list'); else checks.push(false); }
          }
          for (const key of ['roughness', 'metallic', 'baseColor', 'baseColorLinear']) if (expected[key] !== undefined) {
            const socket = { roughness: 'Roughness', metallic: 'Metallic', baseColor: 'Base Color', baseColorLinear: 'Base Color' }[key];
            const parameter = slot.principled?.[socket];
            if (parameter?.linked) gaps.push(`${key} is linked; default scalar is not evaluated surface evidence`);
            else check(key, slot.principled?.[key === 'baseColor' ? 'baseColorLinear' : key] ?? parameter?.value,
              value => numericClose(value, expected[key], tolerance(assertion)));
          }
          if (slot.truncated) gaps.push('truncated material graph');
        }
        if (expected.minSmoothRatio !== undefined) check('smoothRatio', item.smoothRatio, value => Number.isFinite(value) && value >= expected.minSmoothRatio);
        const supported = new Set(['materialSlotCount', 'emptySlotCount', 'emptyMaterialSlotCount', 'slotIndex', 'principledPresent', 'principledConnected', 'imageTextures', 'imageExists', 'roughness', 'metallic', 'baseColor', 'baseColorLinear', 'minSmoothRatio']);
        for (const key of Object.keys(expected)) if (!supported.has(key)) gaps.push(`unsupported material expectation: ${key}`);
        status = checks.includes(false) ? 'fail' : gaps.length ? 'unknown' : checks.length ? 'pass' : 'unknown';
        if (gaps.length) limitation = `Incomplete material evidence: ${gaps.join(', ')}.`;
      } else if (!reason && assertion.kind === 'animation' && item) {
        const expected = assertion.expected && typeof assertion.expected === 'object' ? assertion.expected : {};
        const checks = []; const gaps = [];
        const check = (label, value, predicate) => { if (value === undefined || value === null) gaps.push(label); else checks.push(predicate(value)); };
        actual = { frameCurrent: observation.frameCurrent ?? null, frameStart: observation.frameStart ?? null,
          frameEnd: observation.frameEnd ?? null, fps: observation.fps ?? null, actionName: item.actionName ?? null,
          keyframeCount: item.keyframeCount ?? null, animationSamples: item.animationSamples ?? null,
          sampleFramesApplied: observation.sampleFramesApplied ?? null, sampleFramesClamped: observation.sampleFramesClamped ?? null };
        check('timeline start', observation.frameStart, value => Number.isInteger(value));
        check('timeline end', observation.frameEnd, value => Number.isInteger(value) && value >= observation.frameStart);
        if (Object.hasOwn(item, 'actionName')) checks.push(typeof item.actionName === 'string' && item.actionName.length > 0); else gaps.push('Action');
        check('keyframeCount', item.keyframeCount, value => Number.isInteger(value) && value >= Math.max(1, expected.minKeyframes ?? 1));
        for (const key of ['frameCurrent', 'frameStart', 'frameEnd', 'fps', 'actionName']) if (expected[key] !== undefined)
          check(key, actual[key], value => numericClose(value, expected[key], tolerance(assertion)));
        if (expected.minDisplacement !== undefined || expected.minRotation !== undefined || expected.minRotationRadians !== undefined) {
          const frames = expected.sampleFrames ?? expected.frames;
          const samples = item.animationSamples;
          if (!Array.isArray(frames) || frames.length < 2 || !Array.isArray(samples) || frames.some(frame => !samples.some(sample => sample.frame === frame))
            || observation.sampleFramesClamped === true || samples.some(sample => sample.truncated)) gaps.push('complete requested animation samples');
          else {
            const poses = frames.map(frame => samples.find(sample => sample.frame === frame)).map(sample => expected.boneName ? sample.bones?.find(bone => bone.name === expected.boneName) : sample);
            if (expected.minDisplacement !== undefined) {
              if (poses.some(pose => !Array.isArray(pose?.worldLocation) || pose.worldLocation.length !== 3 || !pose.worldLocation.every(Number.isFinite))) gaps.push('world position samples');
              else {
                actual.displacement = Math.max(...poses.flatMap(a => poses.map(b => Math.hypot(...a.worldLocation.map((value, i) => value - b.worldLocation[i])))));
                checks.push(actual.displacement >= expected.minDisplacement);
              }
            }
            if (expected.minRotation !== undefined || expected.minRotationRadians !== undefined) {
              if (poses.some(pose => !Array.isArray(pose?.rotationWxyz) || pose.rotationWxyz.length !== 4 || !pose.rotationWxyz.every(Number.isFinite) || Math.abs(Math.hypot(...pose.rotationWxyz) - 1) > 1e-4)) gaps.push('unit quaternion samples');
              else {
                actual.rotationRadians = Math.max(...poses.flatMap(a => poses.map(b => 2 * Math.acos(Math.min(1, Math.abs(a.rotationWxyz.reduce((sum, value, i) => sum + value * b.rotationWxyz[i], 0)))))));
                checks.push(actual.rotationRadians >= (expected.minRotationRadians ?? expected.minRotation * (assertion.tolerance?.unit === 'deg' ? Math.PI / 180 : 1)));
              }
            }
          }
        }
        const supported = new Set(['frameCurrent', 'frameStart', 'frameEnd', 'fps', 'actionName', 'minKeyframes', 'sampleFrames', 'frames', 'minDisplacement', 'minRotation', 'minRotationRadians', 'boneName']);
        for (const key of Object.keys(expected)) if (!supported.has(key)) gaps.push(`unsupported animation expectation: ${key}`);
        status = checks.includes(false) ? 'fail' : gaps.length ? 'unknown' : 'pass';
        if (gaps.length) limitation = `Incomplete animation evidence: ${gaps.join(', ')}.`;
      } else if (!reason && assertion.kind === 'assembly' && item) {
        const reference = selected(assertion.reference);
        const expected = typeof assertion.expected === 'boolean' ? { support: assertion.expected } : assertion.expected ?? {};
        const relations = observation.relations;
        const pair = reference ? [item.stableId || item.name, reference.stableId || reference.name] : [];
        const containsPair = reference ? [reference.stableId || reference.name, item.stableId || item.name] : [];
        const key = pair.length ? pair.join('|') : null; const containsKey = containsPair.length ? containsPair.join('|') : null;
        const checks = []; const gaps = [];
        actual = { support: key ? relations?.support?.[key] ?? null : null, contains: containsKey ? relations?.contains?.[containsKey] ?? null : null, evidence: relations?.evidence ?? null, limitations: relations?.limitations ?? [] };
        if (!reference) gaps.push('assembly reference');
        if (relations?.limitations?.includes('insufficient-bounds-evidence')) gaps.push('insufficient-bounds-evidence');
        for (const [relation, value] of Object.entries(expected)) {
          if (!['support', 'contains'].includes(relation) || typeof value !== 'boolean') { gaps.push(`unsupported assembly expectation: ${relation}`); continue; }
          if (typeof actual[relation] !== 'boolean') gaps.push(`${relation} has no definitive evidence`);
          else checks.push(actual[relation] === value);
        }
        status = gaps.length ? 'unknown' : checks.length ? checks.every(Boolean) ? 'pass' : 'fail' : 'unknown';
        if (status === 'unknown') limitation = `Incomplete assembly evidence: ${gaps.join(', ') || 'declare support or contains'}.`;
      } else if (assertion.kind === 'reference_diff') {
        const expected = assertion.expected && typeof assertion.expected === 'object' ? assertion.expected : {};
        const referenceArtifactId = assertion.referenceArtifactId ?? expected.referenceArtifactId ?? assertion.reference;
        const captureArtifactId = assertion.captureArtifactId ?? expected.captureArtifactId ?? (typeof assertion.subject === 'string' ? assertion.subject : null);
        if (!referenceArtifactId || !captureArtifactId) limitation = 'reference_diff requires frozen referenceArtifactId and captureArtifactId.';
        else {
          const reference = await artifactStore.get({ ...request, artifactId: referenceArtifactId });
          const capture = await artifactStore.get({ ...request, artifactId: captureArtifactId });
          const result = referenceDiff(normalizeReferenceImage(reference.bytes), normalizeCaptureImage(capture.bytes), {
            ...(expected.background ? { background: expected.background } : {}), ...(expected.thresholds ? { thresholds: expected.thresholds } : {}),
            ...(expected.previewSize ? { previewSize: expected.previewSize } : {}), expected: { minIoU: expected.minIoU ?? 0.9, tolerance: assertion.tolerance?.value ?? expected.tolerance ?? 0.1 } });
          const comparison = await artifactStore.put({ ...request, bytes: result.comparisonPng, mediaType: 'image/png' });
          actual = { mode: assertion.mode ?? expected.mode ?? 'silhouette', silhouetteIoU: result.silhouetteIoU, aspectRatioDelta: result.aspectRatioDelta, centroidShift: result.centroidShift,
            paletteDistance: result.paletteDistance, diffArtifactId: comparison.artifactId, judgment: result.judgment };
          if (result.referenceAspectRatio === null || result.captureAspectRatio === null) limitation = 'No foreground found in one or both images.';
          else { status = result.judgment.verdict; limitation = null; }
        }
      } else if (!reason && assertion.kind === 'relation' && item) {
        actual = { parentName: item.parentName, parentId: item.parentId }; status = JSON.stringify(actual) === JSON.stringify(assertion.expected) ? 'pass' : 'fail';
      } else if (!reason && !item) limitation = observation?.truncated ? 'Truncated observation cannot prove subject absence.' : 'Subject not present in observation.';
      return { id: assertion.id, kind: assertion.kind, subject: assertion.subject, ...(assertion.reference ? { reference: assertion.reference } : {}), expected: assertion.expected, status, actual, ...(limitation ? { limitation } : {}) };
    }));
    const status = assertions.some(item => item.status === 'fail') ? 'fail' : assertions.some(item => item.status === 'unknown') ? 'inconclusive' : 'pass';
    const report = { contractVersion: 1, source: args.source, ...(args.source === 'live' ? { targetId: record.targetId, generation: record.generation, runtimeGeneration: record.runtimeGeneration, sceneRevision: observation?.sceneRevision } : { artifactId: args.artifactId ?? null, sha256: args.sha256 ?? null, checkpointId: args.checkpointId ?? null }), status, assertions, observation };
    const published = await artifactStore.put({ ...request, bytes: canonicalize(report), mediaType: 'application/json' });
    return { reportArtifactId: published.artifactId, status, assertions, summary: 'Structural evidence is derived from scene.query; unsupported or incomplete observations remain unknown.' };
  }
  async function command(record, context, op, payload, exec, beforeSend = null, token = null) {
    // The transport owns the command timeout. The coordinator is a longer fallback
    // for lost continuations; renew per batch and honor its abort before dispatch.
    token?.renew((exec?.deadlineMs ?? 30000) + 1000);
    const refreshed = await contextFor(exec);
    if (refreshed.workspaceKey !== context.workspaceKey || refreshed.owner !== context.owner) fail('CONFIG_STALE', 'Calling workspace or principal changed.');
    const viewport = getViewport();
    if (!/^[a-f0-9]{32}$/.test(record.runtimeGeneration ?? '')) fail('GENERATION_MISMATCH', 'Runtime generation has not been observed as a 32 digit hex token.');
    // Reads must never call ensure() on a cold workspace. The manager owns the sole process pool.
    if (!viewport.status(context.workspaceKey)?.connection?.connected) fail('TARGET_NOT_BOUND', 'No running Blender target in this workspace.');
    const send = (operation, body) => {
      const current = viewport.status(context.workspaceKey);
      if (!current?.connection?.connected || current.connection.runtimeGeneration !== record.runtimeGeneration) fail('GENERATION_MISMATCH', 'Running workspace target changed before dispatch.');
      if (token?.error) throw token.error;
      if (operation === op) exec?.onJobDispatch?.();
      const signal = token ? AbortSignal.any([token.signal, ...(exec?.signal ? [exec.signal] : [])]) : exec?.signal;
      return viewport.command({ id: randomUUID(), targetId: record.targetId, generation: record.generation,
        runtimeGeneration: record.runtimeGeneration, op: operation, payload: body, ...(exec?.deadlineMs ? { deadlineMs: exec.deadlineMs } : {}) }, signal, context.workspaceKey, context.projectPath, context.workspaceRoot);
    };
    try {
      if (op !== 'hello' && !viewport.status(context.workspaceKey).connection.hello) await send('hello', {});
      if (beforeSend) await beforeSend(refreshed);
      const result = await send(op, payload);
      token?.renew();
      return result;
    } catch (error) {
      if (token?.error) throw token.error;
      const mapped = mappedError(error);
      if (!['hello', 'scene.query', 'view.get'].includes(op) && ['BLENDER_COMMAND_FAILED', 'BLENDER_COMMAND_UNKNOWN', 'BLENDER_PROTOCOL_MISMATCH'].includes(error?.code)) mapped.details.effectState = 'unknown';
      throw mapped;
    }
  }
  function envelope(name, action, data, effectState = 'none') {
    const value = { tool: name, action, ok: true, data, evidenceIds: [], effectState };
    const checked = validateToolOutput(name, value);
    if (!checked.valid) fail('EVIDENCE_INCOMPLETE', 'Tool result failed the declared output contract.', { errors: checked.errors });
    return value;
  }
  async function execute(name, args, exec = {}) {
    // Validation precedes context, probing, process lookup, grants, and all I/O.
    assertBlenderInput(name, args);
    const action = blenderAction(name, args);
    const specStore = getSpecStore(); const artifactStore = getArtifactStore();
    if (name === 'blender_tools') {
      const disclosure = getDisclosure();
      if (!disclosure) fail('CAPABILITY_UNAVAILABLE', 'Tool disclosure is not connected.');
      const status = disclosure.execute({ action: args.action, ...(args.groups ? { groups: args.groups } : {}) }, exec.agent);
      return envelope(name, action, { enabledGroups: status.selected, availableTools: status.nextRequestTools.filter(tool => tool.startsWith('blender_')) });
    }
    if (name === 'blender_capabilities') {
      let dependency;
      try { dependency = await getViewport().probe(); }
      catch (error) { dependency = { available: false, code: 'DEPENDENCY_MISSING', reason: error.message }; }
      const context = await resolveContext(exec).catch(() => null);
      const status = context?.workspaceKey ? getViewport().status(context.workspaceKey) : null;
      return envelope(name, action, {
        catalogVersion: blenderManifest.catalogVersion, blenderBaseline: blenderManifest.blenderBaseline,
        operations: blenderManifest.operations.filter(op => !args.opId || op.opId === args.opId),
        declaration: { tools: blenderManifest.tools, implementedCommands: ['hello', 'scene.query', 'scene.apply', 'script.exec', 'project.lifecycle', 'project.save', 'asset.io', 'view.get', 'view.set', 'view.preset', 'view.focus', 'control.checkpoint', 'control.rollback', 'control.status', 'render.still'],
          limitations: ['Authorization tokens are optional for direct calls; explicit legacy grant/lease/revision fields remain strictly validated.', 'OBJ export does not support embedTextures; glTF exporter options are checked by the Blender runtime.', 'Inspection sheets capture a bounded set of views and restore the caller view after capture.', 'Checkpoint and sequence capture selectors are not connected; live, inspection_sheet and render sources are implemented.', 'Blender 5.x EEVEE engine RNA identifiers are probed at runtime and require real-Blender confirmation.', 'Verification remains evidence-based and reports unknown when the runtime observation is incomplete.', 'Reference analysis and jobs remain service-backed and bounded by their configured stores.'],
          unavailableActions: [...(!specStore ? ['spec_revision.create', 'spec_revision.get', 'spec_revision.commit'] : []), ...(!artifactStore ? ['spec_apply.artifact', 'capture'] : []), ...(!referenceAnalyze && !artifactStore ? ['reference_analyze'] : []), ...(!verify && !artifactStore ? ['verify'] : []), ...(!job && !jobStore ? ['job.status', 'job.result', 'job.cancel'] : []), 'capture.checkpoint', 'capture.sequence'] },
        readiness: { support: { status: 'supported' }, enabled: { status: 'true' }, dependency: { status: dependency.available && dependency.compatible ? 'ok' : 'failed', evidence: dependency }, connection: { status: status?.connection?.connected ? 'ok' : 'not-probed' }, target: { status: status?.connection?.connected ? 'ok' : 'unbound' }, capability: { status: status?.connection?.hello ? 'partial' : 'not-probed' } },
        limits: { sceneBatch: 32, sceneRequest: 100, syncTimeoutMs: 30000 },
        costProfile: manifestCostProfiles,
        ...(Object.keys(manifestCostProfileVariants).length ? { costProfileVariants: manifestCostProfileVariants } : {}),
        observed: status?.connection?.hello ? { ...status.connection.hello, runtimeGeneration: status.connection.runtimeGeneration } : null,
      });
    }
    // `start` exists because every other 3D action refuses without a running instance ("capture
    // never starts one"), which left an Agent unable to bring Blender up at all. It is the only
    // action that may run with no live target, so it is dispatched before the live-target gate and
    // it stays explicit: no read starts a process.
    if (name === 'blender_project' && action === 'start') {
      const startContext = await contextFor(exec);
      const viewport = getViewport();
      if (typeof viewport.start !== 'function') fail('CAPABILITY_UNAVAILABLE', 'This Blender runtime cannot start an instance.');
      const started = await viewport.start(startContext.workspaceKey, exec?.signal, startContext.projectPath ?? undefined);
      const record = coordinator.record(startContext);
      // Launching is not the same as being usable: until the runtime acknowledges `hello`, every
      // scene/view call fails with GENERATION_MISMATCH. The handshake is completed here so `start`
      // returns a target the caller can actually read from.
      let hello = null;
      let helloError = null;
      try {
        const current = coordinator.record(startContext);
        if (!viewport.status(startContext.workspaceKey).connection.hello) {
          await viewport.command({
            id: randomUUID(), targetId: current.targetId, generation: current.generation,
            runtimeGeneration: current.runtimeGeneration, op: 'hello', payload: {},
          }, exec.signal, startContext.workspaceKey, startContext.projectPath, startContext.workspaceRoot);
        }
        hello = viewport.status(startContext.workspaceKey).connection.hello ?? null;
      } catch (error) {
        helloError = mappedError(error);
      }
      const generation = Number.isInteger(started?.generation) ? started.generation : null;
      return envelope(name, action, {
        started: true,
        // The schema declares an integer generation; a null simply means no handshake yet, which is
        // reported through `connection` instead of being smuggled in as a string.
        ...(generation === null ? {} : { generation }),
        connection: viewport.status(startContext.workspaceKey)?.connection ?? started?.connection ?? null,
        ...(hello ? {} : { handshake: { ok: false, error: helloError ? { code: helloError.code, message: helloError.message } : { code: 'BLENDER_HANDSHAKE_REQUIRED', message: 'The instance is up but did not acknowledge hello.' } } }),
      });
    }
    const context = await contextFor(exec);
    const record = coordinator.record(context);
    const live = args.live ?? (args.targetId ? { targetId: args.targetId, generation: args.generation } : null);
    if (typeof args.grantId === 'string' && args.grantId.startsWith('evidence_') && ((['blender_scene_apply', 'blender_spec_apply'].includes(name) && args.mode === 'apply') || (name === 'blender_view' && action === 'set'))) fail('GRANT_SCOPE_MISMATCH', 'Evidence publication tokens cannot authorize scene or view writes.');
    if (name === 'blender_control') {
      if (action === 'pause' || action === 'resume') {
        const data = coordinator.control(args, context, record);
        if (record.connected) {
          try {
            await command(record, context, 'control.state', { paused: data.paused }, exec);
            if (action === 'resume') {
              const view = await command(record, context, 'view.get', {}, exec);
              const controlState = view?.humanControlState;
              if (controlState === 'idle' || controlState === 'interacting') {
                data.controlState = controlState;
                data.humanControlState = controlState;
                data.status = controlState;
              }
            }
          } catch { /* Node-side pause remains authoritative when the runtime cannot be reached. */ }
        }
        return envelope(name, action, data);
      }
      if (action === 'checkpoint' || action === 'rollback') {
        coordinator.assertLive(live ?? { targetId: record.targetId, generation: record.generation }, record);
        const token = coordinator.begin(args, context, record, 'scene');
        if (token.replay) return structuredClone(token.replay);
        try {
          const result = await command(record, context, action === 'checkpoint' ? 'control.checkpoint' : 'control.rollback', action === 'checkpoint' ? { ...(args.label ? { label: args.label } : {}) } : { ...(args.checkpointId ? { checkpointId: args.checkpointId } : {}) }, exec, null, token);
          const CONTROL_ALLOWED = ['checkpointId', 'checkpoints', 'controlRevision', 'sceneRevision', 'status', 'resource', 'humanControlState', 'paused', 'reason', 'owner', 'leaseId', 'challenge', 'expiresAt'];
          const projected = Object.fromEntries(CONTROL_ALLOWED.filter(key => result?.[key] !== undefined && result?.[key] !== null).map(key => [key, result[key]]));
          const value = envelope(name, action, { ...projected, status: action === 'checkpoint' ? 'checkpointed' : 'rolled_back', sceneRevision: record.sceneRevision }, 'committed');
          coordinator.finish(token, value); return value;
        } catch (error) { coordinator.finish(token, null, error); throw error; }
      }
      const data = coordinator.control(args, context, record);
      if (action === 'status') {
        // The kernel owns the checkpoint inventory and real control-flow state; Node must not
        // infer interaction from stale coordinator memory.
        const state = record.connected ? await command(record, context, 'control.status', {}, exec) : { checkpoints: [] };
        if (!Array.isArray(state.checkpoints)) fail('EVIDENCE_INCOMPLETE', 'Runtime checkpoint inventory was not returned.');
        data.checkpoints = state.checkpoints;
        if (record.connected) {
          const view = await command(record, context, 'view.get', {}, exec);
          if (['idle', 'interacting', 'paused'].includes(view?.humanControlState)) {
            data.controlState = view.humanControlState;
            data.humanControlState = view.humanControlState;
            data.status = view.humanControlState;
            data.paused = view.humanControlState === 'paused';
          }
        }
      }
      return envelope(name, action, data);
    }
    if (name === 'blender_project' && action === 'list') return envelope(name, action, { projects: record.connected ? [{ live: { targetId: record.targetId, generation: record.generation } }] : [] });
    if (name === 'blender_project' && action === 'status') {
      coordinator.assertLive(live, record);
      return envelope(name, action, { live, sceneRevision: record.sceneRevision, dirty: record.dirty, status: record.connected ? 'open' : 'closed' });
    }
    if (name === 'blender_scene_query') {
      coordinator.assertLive(live, record);
      const kind = args.kind === 'hierarchy' ? 'scene' : args.kind;
      const value = await command(record, context, 'scene.query', {
        ...(args.ids ? { ids: args.ids } : {}), limit: args.limit ?? 1000,
        ...(args.cursor !== undefined ? { cursor: args.cursor } : {}),
        ...(kind ? { kind } : {}), ...(args.includeUnmanaged !== undefined ? { includeUnmanaged: args.includeUnmanaged } : {}),
        ...(args.relations !== undefined ? { relations: args.relations } : {}),
        ...(args.sampleFrames !== undefined ? { sampleFrames: args.sampleFrames } : {}),
        ...(args.bvhPairs !== undefined ? { bvhPairs: args.bvhPairs } : {}),
        ...(args.fields?.length ? { fields: args.fields } : {}),
        // Public `meshSource` is the V5 spelling; the runtime flag is the boolean `evaluated`.
        ...(args.evaluated !== undefined ? { evaluated: args.evaluated } : (args.meshSource ? { evaluated: args.meshSource === 'evaluated' } : {})),
      }, exec);
      let items = value.items ?? value.objects ?? [];
      if (args.fields?.length) items = items.map(item => Object.fromEntries(args.fields.filter(field => Object.hasOwn(item, field)).map(field => [field, item[field]])));
      return envelope(name, action, { sceneRevision: record.sceneRevision, items, ...(value.relations ? { relations: value.relations } : {}),
        ...(value.bvhIntersections ? { bvhIntersections: value.bvhIntersections } : {}),
        ...Object.fromEntries(['frameCurrent', 'frameStart', 'frameEnd', 'fps', 'sampleFramesApplied', 'sampleFramesClamped']
          .filter(field => value[field] !== undefined).map(field => [field, value[field]])),
        truncated: value.truncated ?? false, nextCursor: value.nextCursor ?? null });
    }
    if (name === 'blender_view' && action === 'get') {
      coordinator.assertLive(live, record);
      const result = await command(record, context, 'view.get', {}, exec);
      const rawView = result?.view ?? result;
      const normalized = rawView && typeof rawView === 'object' ? {
        ...rawView,
        ...(rawView.projection ? { projection: { ORTHO: 'orthographic', PERSP: 'perspective', CAMERA: 'camera' }[rawView.projection] ?? rawView.projection } : {}),
      } : {};
      const allowed = ['workspace', 'shading', 'overlays', 'rotation', 'location', 'distance', 'projection', 'humanControlState', 'viewAvailable', 'viewWarning', 'warning'];
      const projected = Object.fromEntries(allowed.filter(key => normalized[key] !== undefined && normalized[key] !== null).map(key => [key, normalized[key]]));
      return envelope(name, action, { view: projected, viewRevision: record.viewRevision, ...projected });
    }
    if (name === 'blender_scene_apply' || name === 'blender_spec_apply') {
      coordinator.assertLive(live, record);
      let ops = args.ops; let compilation;
      if (name === 'blender_spec_apply') {
        if (Number(args.scene !== undefined) + Number(args.artifactId !== undefined) !== 1) fail('SCHEMA_INVALID', 'Provide exactly one of scene or artifactId.', { instancePath: '/scene' });
        let scene = args.scene;
        if (!scene) {
          if (!artifactStore) return unavailable(name, 'artifact');
          const artifact = await artifactStore.get({ ...storageRequest(context, record, args, exec), artifactId: args.artifactId });
          scene = parseStrictJson(artifact.bytes.toString('utf8'));
        }
        compilation = compileScene(scene, { binding: { targetId: record.targetId, generation: record.generation, sceneRevision: record.sceneRevision } });
        if (compilation.unresolved.some(item => item.status === 'blocked')) fail('SEMANTIC_INVALID', 'Specification contains blocked operations.', { unresolved: compilation.unresolved });
        ops = compilation.ops.map((op, index) => ({ opId: op.opId, args: op.args, opVersion: 1, stepId: `step_${index}` }));
      }
      if (!ops?.length) fail('SEMANTIC_INVALID', 'Plan contains no executable operations.');
      if (new Set(ops.map(op => op.stepId)).size !== ops.length) fail('SEMANTIC_INVALID', 'stepId must be unique.', { instancePath: '/ops' });
      const normalized = ops.map(op => {
        const mapped = mapKernelOperation(op);
        if (mapped.opId !== 'mesh.primitive') return mapped;
        const shapeDefaults = {
          cylinder: { segments: 32 }, frustum: { segments: 32 },
          sphere: { segments: 32 }, cone: { segments: 32 }, plane: { segments: 32 },
          icosphere: { subdivisions: 2 }, torus: { majorSegments: 48, minorSegments: 12 }, grid: {},
        };
        const defaults = shapeDefaults[mapped.args.shape.kind] ?? {};
        return { ...mapped, args: { ...mapped.args, shape: { ...defaults, ...mapped.args.shape } } };
      });
      const inputHash = hashJson({ name, input: args.scene ?? args.artifactId ?? args.ops });
      if (args.mode === 'plan') {
        const planId = `plan_${randomUUID()}`;
        const plan = { planId, inputHash, owner: context.owner, workspaceKey: context.workspaceKey, targetId: record.targetId, generation: record.generation, sceneRevision: record.sceneRevision, ops: normalized };
        plan.planHash = hashJson(plan); plans.set(planId, plan);
        return envelope(name, action, { planId, planHash: plan.planHash, sceneRevision: record.sceneRevision, steps: normalized, status: 'planned', ...(compilation ? { sceneId: compilation.sceneId, specRevision: compilation.specRevision } : {}) });
      }
      const plan = args.planId ? plans.get(args.planId) : null;
      const token = coordinator.begin(args, context, record, 'scene');
      if (token.replay) return structuredClone(token.replay);
      const executable = plan?.ops ?? normalized;
      try {
        if (args.planId && (!plan || plan.owner !== context.owner || plan.workspaceKey !== context.workspaceKey || plan.targetId !== record.targetId || plan.generation !== record.generation || plan.sceneRevision !== record.sceneRevision || plan.inputHash !== inputHash)) fail('PLAN_STALE', 'Plan is missing, changed or stale.');
        if (args.planHash !== undefined && (!plan || args.planHash !== plan.planHash)) fail('PLAN_STALE', 'Plan hash does not match the cached plan.');
        const results = []; let createdObjects = [], modifiedObjects = [], deletedObjects = [], totalTriangles = 0, bboxChanges = [];
        for (let offset = 0; offset < executable.length; offset += 32) {
          const batch = executable.slice(offset, offset + 32).map(({ opId, args: opArgs }) => ({ opId, args: opArgs }));
          let result;
          try { result = await command(record, context, 'scene.apply', { ops: batch }, exec, null, token); }
          catch (error) {
            const committed = results.length;
            error.details = {
              ...error.details,
              effectState: committed > 0 ? 'unknown' : (error.details?.effectState ?? 'none'),
              committedSteps: committed,
            };
            throw error;
          }
          results.push(...(result.results ?? []));
          // The declared output contract types these lists as objectSelector strings (name or stableId),
          // while the runtime reports full object snapshots; project down instead of widening the schema.
          const selectorOf = entry => typeof entry === 'string' ? entry
            : entry?.stableId ?? entry?.name ?? entry?.id?.stableId ?? entry?.id?.name ?? null;
          for (const row of result.results ?? []) {
            for (const [list, key] of [[createdObjects, 'createdObjects'], [modifiedObjects, 'modifiedObjects'], [deletedObjects, 'deletedObjects']]) {
              for (const entry of row[key] ?? []) { const selector = selectorOf(entry); if (selector) list.push(selector); }
            }
            if (Number.isFinite(row.totalTriangles)) totalTriangles += row.totalTriangles;
            if (Array.isArray(row.bboxChanges)) bboxChanges.push(...row.bboxChanges);
          }
          if (result.checkpointId) token.checkpointId = result.checkpointId;
          record.sceneRevision++; record.dirty = true;
        }
        const value = envelope(name, action, { ...(plan ? { planId: plan.planId, planHash: plan.planHash } : {}), sceneRevision: record.sceneRevision, steps: results, status: 'committed',
          ...(createdObjects.length ? { createdObjects } : {}), ...(modifiedObjects.length ? { modifiedObjects } : {}), ...(deletedObjects.length ? { deletedObjects } : {}),
          ...(totalTriangles ? { totalTriangles } : {}), ...(bboxChanges.length ? { bboxChanges } : {}), ...(token.checkpointId ? { checkpointId: token.checkpointId } : {}),
          ...(compilation ? { sceneId: compilation.sceneId, specRevision: compilation.specRevision } : {}) }, 'committed');
        coordinator.finish(token, value); return value;
      } catch (error) { coordinator.finish(token, null, error); throw error; }
    }
    if (name === 'blender_view' && ['set', 'focus', 'preset', 'restore'].includes(action)) {
      const token = coordinator.begin(args, context, record, 'view');
      if (token.replay) return structuredClone(token.replay);
      try {
        let op; let payload; let payloadPath = null;
        if (action === 'set') {
          if (!Object.keys(args.changes).length) fail('SCHEMA_INVALID', 'changes must not be empty.');
          const changes = { ...args.changes };
          if (changes.projection) changes.projection = { perspective: 'PERSP', orthographic: 'ORTHO', camera: 'CAMERA' }[changes.projection] ?? changes.projection;
          op = 'view.set'; payload = { changes };
        } else if (action === 'focus') { op = 'view.focus'; payload = { targets: args.targets ?? null, ...(args.padding !== undefined ? { padding: args.padding } : {}) }; }
        else if (action === 'preset') { op = 'view.preset'; payload = { preset: args.preset, ...(args.target !== undefined ? { target: args.target === 'all' || args.target === 'global' ? null : args.target } : {}) }; }
        else { op = 'view.set'; payload = { changes: args.view ?? {} }; }
        const result = await command(record, context, op, payload, exec, null, token);
        record.viewRevision++;
        const view = result?.view ?? result;
        const normalizedView = view && typeof view === 'object' ? { ...view, ...(view.projection ? { projection: { PERSP: 'perspective', ORTHO: 'orthographic', CAMERA: 'camera' }[view.projection] ?? view.projection } : {}) } : view;
        const allowed = ['workspace', 'shading', 'overlays', 'projection', 'rotation', 'location', 'distance', 'humanControlState'];
        const projected = Object.fromEntries(allowed.filter(key => normalizedView?.[key] != null).map(key => [key, normalizedView[key]]));
        const value = envelope(name, action, { view: normalizedView, viewRevision: record.viewRevision, changed: true, ...projected }, 'committed');
        coordinator.finish(token, value); return value;
      } catch (error) { coordinator.finish(token, null, error); throw error; }
    }
    if (name === 'blender_project' && ['new', 'open', 'save', 'saveAs', 'reload', 'close', 'import', 'export', 'loadAsset'].includes(action)) {
      const targetLive = live ?? { targetId: record.targetId, generation: record.generation };
      coordinator.assertLive(targetLive, record);
      if (['import', 'export'].includes(action)) {
        if (args.format === 'obj' && args.embedTextures === true) fail('CAPABILITY_UNAVAILABLE', 'OBJ export does not support embedded textures.', { retryable: false });
      }
      const token = coordinator.begin(args, context, record, 'project');
      if (token.replay) return structuredClone(token.replay);
      try {
        let op; let payload; let payloadPath = null; let beforeSend = null;
        if (action === 'save') {
          // Bound saves dispatch the runtime's own save op; the resolved path is needed for the
          // post-write digest so the envelope keeps the pre-existing fileHash field.
          const boundPath = getViewport().status(context.workspaceKey)?.projectPath;
          if (!boundPath) fail('SEMANTIC_INVALID', 'Project save requires a bound project path.');
          op = 'project.save'; payload = {}; payloadPath = await workspaceProjectPath(context, boundPath);
        }
        else if (['import', 'export', 'loadAsset'].includes(action)) { op = 'asset.io'; payload = mapProjectPayload(action, args); }
        else { op = 'project.lifecycle'; payload = mapProjectPayload(action, args); }
        // Canonicalize against the same proven workspace root as project files. The kernel
        // independently authorizes assets against DSH_BLENDER_WORKSPACE_ROOT, never a payload root.
        if (payload.path) payload.path = action === 'loadAsset' ? await workspaceAssetPath(context, payload.path) : await workspaceProjectPath(context, payload.path);
        if (['save', 'saveAs'].includes(action)) {
          const hashPath = action === 'save' ? payloadPath : payload.path;
          const initialFileHash = await projectFileHash(hashPath);
          if (args.expectedFileHash !== undefined && args.expectedFileHash !== initialFileHash) {
            fail('PROJECT_CONFLICT', 'Project file hash changed before the save was dispatched.', {
              expectedFileHash: args.expectedFileHash, actualFileHash: initialFileHash,
            });
          }
          beforeSend = async refreshed => {
            const currentPath = action === 'save'
              ? getViewport().status(refreshed.workspaceKey)?.projectPath
              : args.path;
            if (!currentPath) fail('PROJECT_CONFLICT', 'Project path changed before the save was dispatched.', {
              expectedFileHash: args.expectedFileHash ?? initialFileHash, actualFileHash: null,
            });
            const revalidatedPath = await workspaceProjectPath(refreshed, currentPath);
            const actualFileHash = await projectFileHash(revalidatedPath);
            const expectedFileHash = args.expectedFileHash ?? initialFileHash;
            if (revalidatedPath !== hashPath || actualFileHash !== expectedFileHash) {
              fail('PROJECT_CONFLICT', 'Project path or file hash changed before the save was dispatched.', {
                expectedFileHash, actualFileHash,
              });
            }
          };
        }
        const perform = async workerExec => {
          const result = await command(record, context, op, payload, workerExec, beforeSend, token);
          if (['save', 'saveAs'].includes(action) && result?.saved !== true) {
            fail('EVIDENCE_INCOMPLETE', 'Blender did not confirm that the project was saved.', { effectState: 'unknown' });
          }
          if (action === 'loadAsset') {
            if (result?.loaded !== true) fail('EVIDENCE_INCOMPLETE', 'Blender did not confirm asset registration.', { effectState: 'unknown' });
            record.sceneRevision++; record.dirty = true;
            const fields = ['loaded', 'datablockName', 'width', 'height', 'channels', 'colorspace', 'sha256', 'sourceExt', 'assetKind'];
            return envelope(name, action, { project: result, live: targetLive, sceneRevision: record.sceneRevision, dirty: record.dirty,
              ...Object.fromEntries(fields.filter(key => result[key] !== undefined).map(key => [key, result[key]])) }, 'committed');
          }
          if (['new', 'open', 'reload', 'close', 'import'].includes(action)) record.sceneRevision++;
          if (['new', 'open', 'reload', 'close', 'import', 'export'].includes(action)) record.dirty = action === 'import';
          // Dirty stays set until the post-write digest is verified below: a save whose file cannot be
          // read back must not be reported as a clean project.
          // The runtime reports its own digest; the Node layer re-reads the file so downstream evidence
          // never depends on a single writer's claim. Fields stay at the pre-existing names.
          const savedPath = result?.projectPath ?? payload.path ?? null;
          const hashPath = payload.path ?? payloadPath ?? null;
          let fileHash = ['save', 'saveAs', 'export'].includes(action) && hashPath ? await projectFileHash(hashPath).catch(() => null) : null;
          if (['save', 'saveAs'].includes(action) && !fileHash) {
            fail('EVIDENCE_INCOMPLETE', 'The saved project file could not be read back for SHA-256 verification.', { effectState: 'unknown' });
          }
          if (action === 'save' || action === 'saveAs') record.dirty = false;
          const data = { project: result, live: { targetId: record.targetId, generation: record.generation }, sceneRevision: record.sceneRevision,
            status: action === 'save' ? 'saved' : action === 'saveAs' ? 'saved' : action === 'reload' ? 'reloaded' : action === 'new' ? 'new' : action === 'close' ? 'closed' : action === 'import' ? 'imported' : 'exported', dirty: record.dirty,
            ...(savedPath ? { path: savedPath } : {}), ...(result?.sha256 ? { sha256: result.sha256 } : {}), ...(fileHash ? { fileHash } : {}), ...(result?.format ? { format: result.format } : {}),
            ...(action === 'export' && fileHash ? { sha256: fileHash, format: args.format, bytes: (await stat(hashPath)).size } : {}) };
          return envelope(name, action, data, 'committed');
        };
        if (action === 'export') return await runJob({ name, action, args, context, exec, operation: perform,
          resultOf: value => {
            const { path, fileHash: sha256, format, bytes } = value.data;
            if (!sha256 || !Number.isSafeInteger(bytes)) fail('EVIDENCE_INCOMPLETE', 'Exported file could not be independently read back.', { effectState: 'unknown' });
            return { path, sha256, format, bytes };
          },
          finished: (value, error) => coordinator.finish(token, value, error) });
        const value = await perform(exec); coordinator.finish(token, value); return value;
      } catch (error) { coordinator.finish(token, null, error); throw error; }
    }
    if (name === 'blender_spec_revision' && specStore) {
      if (action !== 'get' && record.paused) fail('CONTROL_PAUSED', 'Blender writes are paused.', { retryable: false, effectState: 'none' });
      const request = { ...args, ...storageRequest(context, record, args, exec) };
      if (action !== 'get') coordinator.assertGrant(args.grantId, context, record, 'scene');
      const result = await specStore[action](request);
      const data = Object.fromEntries(Object.entries(result).filter(([key]) => ['sceneId', 'revision', 'artifactId', 'sha256', 'receiptId', 'scene', 'patch'].includes(key)));
      return envelope(name, action, data, action === 'get' ? 'none' : 'committed');
    }
    const service = { blender_reference_analyze: referenceAnalyze, blender_capture: captureService, blender_verify: verify, blender_job: job }[name];
    if (typeof service === 'function') {
      let assertCaptureScope;
      if (name === 'blender_capture') {
        coordinator.assertLive(live, record);
        assertCaptureScope = async () => {
          const fresh = await contextFor(exec);
          if (fresh.workspaceKey !== context.workspaceKey || fresh.owner !== context.owner) fail('GRANT_SCOPE_MISMATCH', 'Evidence publication caller or workspace changed.');
          coordinator.assertLive(live, coordinator.record(fresh));
          // Explicit grants remain strict optimistic locks; the direct-call marker is not a grant.
          const explicit = typeof args.grantId === 'string' && args.grantId && args.grantId !== 'artifact:direct-call' ? args.grantId : null;
          if (explicit) coordinator.assertGrant(explicit, fresh, coordinator.record(fresh), 'scene');
        };
      }
      if (name === 'blender_capture' && args.source === 'render') {
        const renderArgs = { ...args, engine: args.engine ?? 'EEVEE', samples: args.samples ?? 64 };
        return runJob({ name, action, args, context, exec,
          operation: async workerExec => {
            await assertCaptureScope();
            return envelope(name, action, await service(renderArgs, { ...context, exec: workerExec, assertCaptureScope }, workerExec));
          },
          resultOf: value => value.data });
      }
      return envelope(name, action, await service(args, { ...context, exec, ...(assertCaptureScope ? { assertCaptureScope } : {}) }, exec));
    }
    if (name === 'blender_reference_analyze' && artifactStore) return envelope(name, action, await analyzeBasic(args, context, record, exec, artifactStore));
    if (name === 'blender_verify' && artifactStore) return envelope(name, action, await verifyBasic(args, context, record, exec, artifactStore));
    if (name === 'blender_job' && jobStore) {
      if (action === 'cancel' && record.paused) fail('CONTROL_PAUSED', 'Blender writes are paused.', { retryable: false, effectState: 'none' });
      if (action === 'cancel' && args.grantId) coordinator.assertGrant(args.grantId, context, record, 'scene');
      const result = jobStore.execute(args, context);
      return envelope(name, action, result, result.effectState);
    }
    return unavailable(name, action);
  }
  /**
   * 采集图跟随工具结果一起交付：能回查到附件时先给 `image` 块，随后仍是原样的 JSON。
   *
   * 只对 `blender_capture` 与 `blender_job` 生效——其余 Blender 工具不产出图片，保持
   * 纯文本；`blender_job` 的进度查询、失败、取消，以及非渲染任务都没有附图可查，
   * 自然退回纯文本。收据（queued）阶段图片还没产生，也不伪造。
   */
  const renderToolValue = (name, value) => {
    const text = { type: 'text', text: JSON.stringify(value) };
    if (name !== 'blender_capture' && name !== 'blender_job') return [text];
    const artifactId = captureArtifactIdOf(value);
    const attachment = artifactId === undefined ? undefined : captureAttachments.get(artifactId);
    return attachment === undefined ? [text] : [{ type: 'image', attachment }, text];
  };
  return toolDefinitions.map(definition => ({ ...definition, parameters: hostParameters(definition.parameters), output: { schema: hostSchema(definition.outputSchema),
    render: (_args, value) => renderToolValue(definition.name, value) }, execute: (args, exec) => execute(definition.name, args, exec).catch(error => { throw mappedError(error); }) }));
}

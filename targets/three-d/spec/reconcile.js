import { deriveVerifyAssertions } from './derive-checks.js';
import { hashJson } from './json.js';

const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const finite = value => typeof value === 'number' && Number.isFinite(value);
const entries = value => Object.entries(isRecord(value) ? value : {}).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0);
const pointer = value => String(value).replace(/~/g, '~0').replace(/\//g, '~1');
const closeEnough = (actual, expected, tolerance) => Math.abs(actual - expected) <= tolerance;
const delta = (actual, expected) => Number((actual - expected).toPrecision(15));
const directionForDelta = value => value > 0 ? 'over' : 'under';

function partsOf(scene) {
  if (Array.isArray(scene?.parts)) return scene.parts.map((part, index) => [String(part?.id ?? part?.stableId ?? index), part]);
  return entries(scene?.parts);
}

function observedObjects(observation) {
  const objects = observation?.objects ?? observation?.items ?? observation?.data?.objects ?? [];
  if (Array.isArray(objects)) return objects;
  return Object.entries(isRecord(objects) ? objects : {}).map(([id, object]) => ({ stableId: id, ...object }));
}

function findObserved(subject, part, objects) {
  const keys = new Set([subject, part?.name, part?.label].filter(value => typeof value === 'string'));
  return objects.find(item => [item?.stableId, item?.id, item?.name].some(value => keys.has(value)));
}

function dimensionsOf(item) {
  const direct = item?.dimensions ?? item?.topology?.dimensions;
  if (Array.isArray(direct) && direct.length === 3 && direct.every(finite)) return direct;
  const min = item?.bboxWorld?.min; const max = item?.bboxWorld?.max;
  if (Array.isArray(min) && Array.isArray(max) && min.length === 3 && max.length === 3 && min.every(finite) && max.every(finite)) return max.map((value, index) => value - min[index]);
  return null;
}

function relationValue(relations, kind, subject, reference, reverse = false) {
  const table = relations?.[kind];
  if (isRecord(table)) {
    const first = reverse ? `${reference}|${subject}` : `${subject}|${reference}`;
    const second = reverse ? `${subject}|${reference}` : `${reference}|${subject}`;
    if (Object.hasOwn(table, first)) return table[first];
    if (Object.hasOwn(table, second)) return table[second];
  }
  if (Array.isArray(table)) {
    const row = table.find(item => (item.subjectId === subject && item.objectId === reference) || (item.subjectId === reference && item.objectId === subject));
    if (row) return row.value ?? row.actual ?? row.expected ?? row[kind];
  }
  return undefined;
}

const DIMENSION_AXES = Object.freeze({ width: 0, sizeX: 0, x: 0, length: 1, sizeY: 1, y: 1, height: 2, sizeZ: 2, z: 2 });

function dimensionPatchTarget(scene, partId, part) {
  const partPath = `/parts/${pointer(partId)}`;
  let vectorTarget = null;
  if (Array.isArray(part?.dimensions) || isRecord(part?.dimensions)) vectorTarget = { path: `${partPath}/dimensions` };
  else if (Array.isArray(part?.size) || isRecord(part?.size)) vectorTarget = { path: `${partPath}/size` };
  else {
    const size = part?.geometry?.size;
    if (typeof size === 'string' && scene?.claims?.[size]) vectorTarget = { path: `/claims/${pointer(size)}/value` };
    else if (Array.isArray(size) || isRecord(size)) vectorTarget = { path: `${partPath}/geometry/size` };
  }
  const constraintTargets = entries(scene?.constraints)
    .filter(([, constraint]) => constraint?.kind === 'dimension' && constraint.partId === partId && constraint.severity === 'hard')
    .map(([id, constraint]) => ({ axis: DIMENSION_AXES[constraint.parameter], claimId: constraint.targetLength, id }))
    .filter(target => target.axis !== undefined && typeof target.claimId === 'string' && scene?.claims?.[target.claimId]);
  return vectorTarget || constraintTargets.length ? { vectorTarget, constraintTargets } : null;
}

function addPatch(patch, entry) {
  if (!patch.some(item => item.op === entry.op && item.path === entry.path)) patch.push(entry);
}

function relationMissing(missing, assertion, reason) {
  missing.push({ id: assertion.id, path: `/relations/${pointer(assertion.id)}`, subject: assertion.subject, reference: assertion.reference, expected: assertion.expected, actual: null, reason });
}

/** Compare a Scene Spec with an observed blender_scene_query payload without mutating either input. */
export function reconcileSpec(scene, observation, { toleranceM = 0.002, at, operator, observationSha256 } = {}) {
  if (!finite(toleranceM) || toleranceM < 0) throw new TypeError('toleranceM must be a finite non-negative number.');
  if (typeof at !== 'string' || !/^\d{4}-\d{2}-\d{2}T/.test(at) || !Number.isFinite(Date.parse(at))) throw new TypeError('at must be a caller-provided ISO timestamp.');
  const { assertions } = deriveVerifyAssertions(scene, { toleranceM });
  const parts = new Map(partsOf(scene));
  const objects = observedObjects(observation);
  const satisfied = [];
  const drifted = [];
  const missing = [];
  const patch = [];
  const missingParts = new Set();

  if (observation?.truncated !== true && observation?.complete !== false) {
    for (const [partId, part] of parts) {
      if (findObserved(partId, part, objects)) continue;
      const partPath = `/parts/${pointer(partId)}`;
      missingParts.add(partId);
      missing.push({ id: `${partId}__missing`, path: partPath, subject: partId, expected: part, actual: null, reason: 'Expected part is absent from the complete observation.' });
      addPatch(patch, { op: 'remove', path: partPath, value: null, reason: 'Observed scene does not contain this Spec part; consider removing or revising its constraints.' });
    }
  }

  for (const assertion of assertions) {
    const subject = typeof assertion.subject === 'string' ? assertion.subject : assertion.subject?.stableId ?? assertion.subject?.name;
    const part = parts.get(subject);
    const item = findObserved(subject, part, objects);
    const partPath = `/parts/${pointer(subject)}`;
    if (!item) {
      if (observation?.truncated !== true && observation?.complete !== false) {
        if (!missingParts.has(subject)) {
          missingParts.add(subject);
          missing.push({ id: assertion.id, path: partPath, subject, expected: assertion.expected, actual: null, reason: 'Expected part is absent from the complete observation.' });
          addPatch(patch, { op: 'remove', path: partPath, value: null, reason: 'Observed scene does not contain this Spec part; consider removing or revising its constraints.' });
        }
      }
      continue;
    }

    if (assertion.kind === 'dimension') {
      const actual = dimensionsOf(item);
      if (!actual) {
        missing.push({ id: assertion.id, path: `${partPath}/dimensions`, subject, expected: assertion.expected, actual: null, reason: 'Observation has no dimensions or world bounding box.' });
        continue;
      }
      const expected = assertion.expected;
      const tolerance = assertion.tolerance?.value ?? toleranceM;
      const misses = [];
      for (let axis = 0; axis < 3; axis += 1) {
        const diff = delta(actual[axis], expected[axis]);
        if (!closeEnough(actual[axis], expected[axis], tolerance)) {
          misses.push({ axis, expected: expected[axis], actual: actual[axis], deltaM: diff, direction: directionForDelta(diff) });
        }
      }
      if (!misses.length) {
        satisfied.push({ id: assertion.id, kind: assertion.kind, path: `${partPath}/dimensions`, subject, expected, actual });
      } else {
        for (const miss of misses) drifted.push({ id: assertion.id, kind: assertion.kind, path: `${partPath}/dimensions/${miss.axis}`, subject, expected: miss.expected, actual: miss.actual, deltaM: miss.deltaM, direction: miss.direction });
        const target = dimensionPatchTarget(scene, subject, part);
        if (target?.vectorTarget) addPatch(patch, { op: 'replace', path: target.vectorTarget.path, value: actual, reason: 'Observed dimensions differ from the Spec; review the measured three-axis dimensions before applying.' });
        for (const miss of misses) {
          const matching = target?.constraintTargets.find(candidate => candidate.axis === miss.axis);
          if (matching) addPatch(patch, { op: 'replace', path: `/claims/${pointer(matching.claimId)}/value`, value: actual[miss.axis], reason: 'Observed dimension differs from the hard Spec target; review the measured value before applying.' });
        }
      }
      continue;
    }

    if (assertion.kind === 'grounded') {
      const actual = item?.bboxWorld?.min?.[2];
      if (!finite(actual)) {
        missing.push({ id: assertion.id, path: `${partPath}/grounded`, subject, expected: 0, actual: null, reason: 'Observation has no world-space bottom Z coordinate.' });
        continue;
      }
      if (closeEnough(actual, 0, toleranceM)) satisfied.push({ id: assertion.id, kind: assertion.kind, path: `${partPath}/grounded`, subject, expected: 0, actual });
      else {
        const diff = delta(actual, 0);
        drifted.push({ id: assertion.id, kind: assertion.kind, path: `${partPath}/grounded`, subject, expected: 0, actual, deltaM: diff, direction: directionForDelta(diff) });
        if (part?.grounded !== undefined) addPatch(patch, { op: 'replace', path: `${partPath}/grounded`, value: false, reason: 'Observed bottom is outside the grounding tolerance; review the grounding requirement.' });
      }
      continue;
    }

    if (assertion.kind === 'topology') {
      const triangles = item?.topology?.triangles ?? item?.triangles;
      const maxTriangles = assertion.expected?.maxTriangles;
      if (!finite(triangles)) {
        missing.push({ id: assertion.id, path: `${partPath}/topology/triangles`, subject, expected: maxTriangles, actual: null, reason: 'Observation has no triangle count.' });
        continue;
      }
      if (triangles <= maxTriangles) satisfied.push({ id: assertion.id, kind: assertion.kind, path: `${partPath}/topology/maxTriangles`, subject, expected: maxTriangles, actual: triangles });
      else {
        drifted.push({ id: assertion.id, kind: assertion.kind, path: `${partPath}/topology/maxTriangles`, subject, expected: maxTriangles, actual: triangles, deltaM: null, direction: 'over' });
        const budgetPath = part?.topology?.maxTriangles !== undefined ? `${partPath}/topology/maxTriangles`
          : part?.maxTriangles !== undefined ? `${partPath}/maxTriangles` : `/topology/${pointer(subject)}/maxTriangles`;
        addPatch(patch, { op: 'replace', path: budgetPath, value: triangles, reason: 'Observed triangle count exceeds the Spec budget; review whether the budget or mesh should change.' });
      }
      continue;
    }

    if (assertion.kind === 'contact' || assertion.kind === 'clearance') {
      const kind = assertion.kind;
      const actual = relationValue(observation?.relations, kind, subject, assertion.reference);
      const path = `/relations/${pointer(assertion.id)}`;
      if (kind === 'contact' && typeof actual !== 'boolean') {
        relationMissing(missing, assertion, 'Observation has no definitive contact evidence for this pair.');
        continue;
      }
      if (kind === 'clearance' && !finite(actual)) {
        relationMissing(missing, assertion, 'Observation has no finite clearance evidence for this pair.');
        continue;
      }
      const expected = assertion.expected;
      const pass = kind === 'contact' ? actual === expected
        : typeof expected === 'number' ? closeEnough(actual, expected, assertion.tolerance?.value ?? toleranceM)
          : Array.isArray(expected) && actual >= expected[0] - (assertion.tolerance?.value ?? toleranceM) && actual <= expected[1] + (assertion.tolerance?.value ?? toleranceM);
      if (pass) satisfied.push({ id: assertion.id, kind, path, subject, reference: assertion.reference, expected, actual });
      else {
        const diff = kind === 'clearance' ? actual - (Array.isArray(expected) ? actual > expected[1] ? expected[1] : expected[0] : expected) : null;
        drifted.push({ id: assertion.id, kind, path, subject, reference: assertion.reference, expected, actual, deltaM: diff, direction: kind === 'clearance' ? directionForDelta(diff) : expected === true ? 'under' : 'over' });
        const [relationId, relation] = entries(scene?.relations).find(([id]) => assertion.id.startsWith(`${id}__`)) ?? [];
        if (relation?.expected !== undefined) addPatch(patch, { op: 'replace', path: `/relations/${pointer(relationId)}/expected`, value: actual, reason: 'Observed relation differs from the Spec expectation; review the measured pair result.' });
      }
      continue;
    }

    if (assertion.kind === 'assembly') {
      const expected = assertion.expected ?? {};
      const results = [];
      for (const [relation, value] of Object.entries(expected)) {
        if (relation !== 'support' && relation !== 'contains') continue;
        const actual = relationValue(observation?.relations, relation, subject, assertion.reference, relation === 'contains');
        if (typeof actual !== 'boolean') {
          relationMissing(missing, assertion, `Observation has no definitive ${relation} evidence for this pair.`);
          results.length = 0;
          break;
        }
        results.push({ relation, expected: value, actual });
      }
      if (!results.length) continue;
      const failed = results.filter(result => result.expected !== result.actual);
      if (!failed.length) satisfied.push({ id: assertion.id, kind: assertion.kind, path: `/relations/${pointer(assertion.id)}`, subject, reference: assertion.reference, expected, actual: Object.fromEntries(results.map(result => [result.relation, result.actual])) });
      else for (const result of failed) drifted.push({ id: assertion.id, kind: assertion.kind, path: `/relations/${pointer(assertion.id)}/${result.relation}`, subject, reference: assertion.reference, expected: result.expected, actual: result.actual, deltaM: null, direction: result.expected ? 'under' : 'over' });
    }
  }

  const reasons = [
    ...drifted.map(item => `${item.path}: observed value differs from expected value.`),
    ...missing.map(item => `${item.path}: ${item.reason}`),
  ];
  const history = {
    at: at ?? null,
    operator: operator ?? null,
    observationSha256: observationSha256 ?? hashJson(observation ?? null),
    satisfiedCount: satisfied.length,
    driftedCount: drifted.length,
    reasons,
  };
  return { satisfied, drifted, missing, patch, history };
}

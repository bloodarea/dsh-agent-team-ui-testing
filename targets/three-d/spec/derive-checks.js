import { knownValue } from './validation.js';

const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const finite = value => typeof value === 'number' && Number.isFinite(value);
const orderedEntries = value => Object.entries(isRecord(value) ? value : {}).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0);
const escapePointer = value => String(value).replace(/~/g, '~0').replace(/\//g, '~1');

function recordEntries(value, idField = 'id') {
  if (Array.isArray(value)) return value.map((record, index) => [String(record?.[idField] ?? record?.stableId ?? index), record]);
  return orderedEntries(value);
}

function claimValue(scene, value) {
  if (typeof value === 'string' && isRecord(scene?.claims) && Object.hasOwn(scene.claims, value)) return knownValue(scene, value);
  return value;
}

function vector3(scene, value) {
  const resolved = claimValue(scene, value);
  const candidate = Array.isArray(resolved) ? resolved
    : isRecord(resolved) ? [resolved.x ?? resolved.width, resolved.y ?? resolved.length, resolved.z ?? resolved.height]
      : null;
  return Array.isArray(candidate) && candidate.length === 3 && candidate.every(finite) ? [...candidate] : null;
}

function partDimensions(scene, part) {
  for (const candidate of [part?.dimensions, part?.size, part?.geometry?.dimensions, part?.geometry?.size]) {
    const value = vector3(scene, candidate);
    if (value) return value;
  }
  return null;
}

const DIMENSION_AXES = Object.freeze({
  width: 0, sizeX: 0, x: 0,
  length: 1, sizeY: 1, y: 1,
  height: 2, sizeZ: 2, z: 2,
});

function resolveHardDimensions(scene, partId, part, skipped) {
  let dimensions = partDimensions(scene, part);
  const constraints = orderedEntries(scene?.constraints).filter(([, constraint]) =>
    constraint?.kind === 'dimension' && constraint.partId === partId && constraint.severity === 'hard');
  if (!constraints.length) return dimensions;

  const axisTargets = new Map();
  for (const [constraintId, constraint] of constraints) {
    const path = `/constraints/${escapePointer(constraintId)}`;
    const axis = DIMENSION_AXES[constraint.parameter];
    const target = claimValue(scene, constraint.targetLength);
    const tolerance = claimValue(scene, constraint.tolerance);
    if (axis === undefined) {
      skipped.push({ reason: `Dimension parameter ${String(constraint.parameter)} cannot be represented as a three-axis dimension assertion.`, path: `${path}/parameter` });
      continue;
    }
    if (!finite(target)) {
      skipped.push({ reason: 'Hard dimension target is missing or unresolved.', path: `${path}/targetLength` });
      continue;
    }
    if (!finite(tolerance) || tolerance < 0) {
      skipped.push({ reason: 'Hard dimension tolerance is missing or unresolved.', path: `${path}/tolerance` });
      continue;
    }
    const current = axisTargets.get(axis) ?? [];
    current.push({ target, tolerance, path });
    axisTargets.set(axis, current);
  }

  if (!dimensions) dimensions = [undefined, undefined, undefined];
  for (const [axis, targets] of axisTargets) {
    const first = targets[0];
    if (targets.some(item => item.target !== first.target)) {
      for (const item of targets) skipped.push({ reason: 'Conflicting hard dimension targets for the same axis cannot be combined safely.', path: item.path });
      continue;
    }
    dimensions[axis] = first.target;
  }
  return dimensions.every(finite) ? dimensions : null;
}

function addAssertion(assertions, id, kind, subject, expected, tolerance) {
  assertions.push({ id, kind, subject, expected, ...(tolerance ? { tolerance } : {}) });
}

function relationPredicate(scene, relation) {
  const predicate = claimValue(scene, relation?.predicate);
  return typeof predicate === 'string' ? predicate.toLowerCase() : String(relation?.kind ?? relation?.type ?? '').toLowerCase();
}

function addRelationAssertions(scene, assertions, skipped, toleranceM) {
  for (const [relationId, relation] of recordEntries(scene?.relations)) {
    if (!isRecord(relation)) continue;
    const predicate = relationPredicate(scene, relation);
    const unresolvedPredicate = typeof relation.predicate === 'string' && isRecord(scene?.claims) && Object.hasOwn(scene.claims, relation.predicate)
      && claimValue(scene, relation.predicate) === undefined && !relation.kind && !relation.type;
    const subject = relation.subjectId ?? relation.subject;
    const reference = relation.objectId ?? relation.reference;
    const path = `/relations/${escapePointer(relationId)}`;
    if (predicate === 'grounded' || predicate === 'onground' || predicate === 'groundedon') {
      if (subject) assertions.push({ id: `${relationId}__grounded`, kind: 'grounded', subject, expected: 0, tolerance: { value: toleranceM, unit: 'm' } });
      else skipped.push({ reason: 'Grounding relation subject is missing.', path: `${path}/subjectId` });
      continue;
    }
    if (unresolvedPredicate) {
      skipped.push({ reason: 'Relation predicate claim is missing or unresolved.', path: `${path}/predicate` });
      continue;
    }
    if (!subject || !reference) {
      if (['contact', 'clearance', 'supports', 'support', 'contains', 'nested'].includes(predicate)) skipped.push({ reason: 'Relation subject or reference is missing.', path });
      continue;
    }
    if (predicate === 'contact' || predicate === 'touching') {
      const expected = typeof relation.expected === 'boolean' ? relation.expected : true;
      assertions.push({ id: `${relationId}__contact`, kind: 'contact', subject, reference, expected });
    } else if (predicate === 'clearance') {
      const expected = relation.expected ?? relation.range ?? relation.clearance;
      const valid = (Array.isArray(expected) && expected.length === 2 && expected.every(finite) && expected[0] <= expected[1]) || finite(expected);
      if (!valid) skipped.push({ reason: 'Clearance expectation must explicitly provide a finite value or [min, max] interval.', path: `${path}/expected` });
      else assertions.push({ id: `${relationId}__clearance`, kind: 'clearance', subject, reference, expected, tolerance: { value: finite(relation.toleranceM) && relation.toleranceM >= 0 ? relation.toleranceM : toleranceM, unit: 'm' } });
    } else if (predicate === 'supports' || predicate === 'support') {
      assertions.push({ id: `${relationId}__assembly`, kind: 'assembly', subject, reference, expected: { support: true } });
    } else if (predicate === 'contains' || predicate === 'nested') {
      assertions.push({ id: `${relationId}__assembly`, kind: 'assembly', subject, reference, expected: { contains: true } });
    } else if (predicate === 'assembly' && isRecord(relation.expected)) {
      assertions.push({ id: `${relationId}__assembly`, kind: 'assembly', subject, reference, expected: relation.expected });
    }
  }
}

/** Derive deterministic, directly consumable blender_verify assertions from a Scene Spec. */
export function deriveVerifyAssertions(scene, { toleranceM = 0.002 } = {}) {
  if (!finite(toleranceM) || toleranceM < 0) throw new TypeError('toleranceM must be a finite non-negative number.');
  const assertions = [];
  const skipped = [];
  const parts = recordEntries(scene?.parts);

  for (const [partId, part] of parts) {
    if (!isRecord(part)) {
      skipped.push({ reason: 'Part record is missing or invalid.', path: `/parts/${escapePointer(partId)}` });
      continue;
    }
    const dims = resolveHardDimensions(scene, partId, part, skipped);
    if (dims) {
      const hard = orderedEntries(scene?.constraints).filter(([, constraint]) => constraint?.kind === 'dimension' && constraint.partId === partId && constraint.severity === 'hard');
      const resolvedTolerances = hard.map(([, constraint]) => claimValue(scene, constraint.tolerance)).filter(value => finite(value) && value >= 0);
      addAssertion(assertions, `${partId}__dimension`, 'dimension', partId, dims, { value: resolvedTolerances.length ? Math.min(...resolvedTolerances) : toleranceM, unit: 'm' });
    } else if (part.dimensions !== undefined || part.size !== undefined || part.geometry?.dimensions !== undefined || part.geometry?.size !== undefined
      || orderedEntries(scene?.constraints).some(([, constraint]) => constraint?.kind === 'dimension' && constraint.partId === partId && constraint.severity === 'hard')) {
      skipped.push({ reason: 'A complete three-axis dimension vector could not be determined from known Spec values.', path: `/parts/${escapePointer(partId)}` });
    }

    const grounded = part.grounded === true || part.grounded === 0 || part.grounding === true
      || part.grounding?.expected === 0 || part.constraints?.grounded === true;
    if (grounded) addAssertion(assertions, `${partId}__grounded`, 'grounded', partId, 0, { value: toleranceM, unit: 'm' });

    const maxTriangles = part.topology?.maxTriangles ?? part.maxTriangles ?? scene?.topology?.[partId]?.maxTriangles;
    if (finite(maxTriangles) && maxTriangles >= 0) addAssertion(assertions, `${partId}__topology`, 'topology', partId, { maxTriangles });
    else if (part.topology?.maxTriangles !== undefined || part.maxTriangles !== undefined || scene?.topology?.[partId]?.maxTriangles !== undefined) {
      skipped.push({ reason: 'Triangle budget must be a finite non-negative number.', path: `/parts/${escapePointer(partId)}/topology/maxTriangles` });
    }

    if (part.parentId) assertions.push({ id: `${partId}__assembly`, kind: 'assembly', subject: partId, reference: part.parentId, expected: { contains: true } });
    for (const [linkIndex, link] of (Array.isArray(part.assemblyLinks) ? part.assemblyLinks : []).entries()) {
      const reference = link?.reference ?? link?.parentId;
      const expected = link?.expected ?? (link?.kind === 'support' ? { support: true } : link?.kind === 'contains' || link?.kind === 'nested' ? { contains: true } : null);
      if (reference && isRecord(expected) && Object.keys(expected).length) assertions.push({ id: `${partId}__assembly_${linkIndex}`, kind: 'assembly', subject: partId, reference, expected });
      else skipped.push({ reason: 'Assembly link needs a reference and explicit support/contains expectation.', path: `/parts/${escapePointer(partId)}/assemblyLinks/${linkIndex}` });
    }
  }

  addRelationAssertions(scene, assertions, skipped, toleranceM);
  for (const [linkIndex, link] of (Array.isArray(scene?.assembly?.links) ? scene.assembly.links : []).entries()) {
    const subject = link?.subject ?? link?.childId;
    const reference = link?.reference ?? link?.parentId;
    const expected = link?.expected ?? (link?.kind === 'support' ? { support: true } : link?.kind === 'contains' || link?.kind === 'nested' ? { contains: true } : null);
    if (subject && reference && isRecord(expected) && Object.keys(expected).length) assertions.push({ id: `assembly_link_${linkIndex}`, kind: 'assembly', subject, reference, expected });
    else skipped.push({ reason: 'Assembly link needs subject, reference and explicit support/contains expectation.', path: `/assembly/links/${linkIndex}` });
  }

  if (!assertions.length && !skipped.length) skipped.push({ reason: 'Scene Spec contains no supported verification constraints.', path: '/' });
  return { assertions, skipped };
}

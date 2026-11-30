import test from 'node:test';
import assert from 'node:assert/strict';
import { deriveVerifyAssertions } from '../../targets/three-d/spec/derive-checks.js';
import { reconcileSpec } from '../../targets/three-d/spec/reconcile.js';

const timestamp = '2026-11-28T04:00:00.000Z';

function fixture() {
  return {
    kind: 'scene',
    schemaVersion: '1.0.0',
    sceneId: 'scn_fixture',
    revision: 1,
    parts: {
      part_shell: { label: 'Shell', dimensions: [1, 2, 3] },
      part_foot: { label: 'Foot', grounded: true },
      part_mesh: { label: 'Mesh', topology: { maxTriangles: 120 } },
    },
  };
}

function observation() {
  return {
    objects: [
      { stableId: 'part_shell', name: 'Shell', dimensions: [1, 2, 3], triangles: 12 },
      { stableId: 'part_foot', name: 'Foot', bboxWorld: { min: [0, 0, 0], max: [1, 1, 0.2] } },
      { stableId: 'part_mesh', name: 'Mesh', topology: { triangles: 100 } },
    ],
    relations: {},
    truncated: false,
  };
}

const reconcileOptions = {
  at: timestamp,
  operator: 'acceptance-test',
  observationSha256: 'a'.repeat(64),
};

test('derives stable dimension, grounding and triangle-budget assertions', () => {
  const spec = fixture();
  const result = deriveVerifyAssertions(spec);
  assert.equal(result.assertions.length, 3);
  assert.deepEqual(result.assertions.map(item => item.id), [
    'part_foot__grounded',
    'part_mesh__topology',
    'part_shell__dimension',
  ]);
  assert.deepEqual(result.assertions.find(item => item.id === 'part_shell__dimension'), {
    id: 'part_shell__dimension', kind: 'dimension', subject: 'part_shell', expected: [1, 2, 3], tolerance: { value: 0.002, unit: 'm' },
  });
  assert.deepEqual(result.assertions.find(item => item.id === 'part_foot__grounded'), {
    id: 'part_foot__grounded', kind: 'grounded', subject: 'part_foot', expected: 0, tolerance: { value: 0.002, unit: 'm' },
  });
  assert.deepEqual(result.assertions.find(item => item.id === 'part_mesh__topology').expected, { maxTriangles: 120 });
  assert.deepEqual(result.skipped, []);
});

test('reconciles an all-satisfied observation without patch suggestions', () => {
  const spec = fixture();
  const seen = observation();
  const result = reconcileSpec(spec, seen, reconcileOptions);
  assert.equal(result.satisfied.length, 3);
  assert.deepEqual(result.drifted, []);
  assert.deepEqual(result.missing, []);
  assert.deepEqual(result.patch, []);
  assert.deepEqual(result.history, {
    at: timestamp,
    operator: 'acceptance-test',
    observationSha256: 'a'.repeat(64),
    satisfiedCount: 3,
    driftedCount: 0,
    reasons: [],
  });
  assert.deepEqual(result, reconcileSpec(spec, seen, reconcileOptions));
});

test('reports an oversized dimension as a failing assertion and a precise over-drift', () => {
  const spec = fixture();
  const derived = deriveVerifyAssertions(spec).assertions.find(item => item.id === 'part_shell__dimension');
  const seen = observation();
  seen.objects.find(item => item.stableId === 'part_shell').dimensions = [1.05, 2, 3];
  const simulatedStatus = derived.expected.every((expected, index) => Math.abs(seen.objects[0].dimensions[index] - expected) <= derived.tolerance.value) ? 'pass' : 'fail';
  assert.equal(simulatedStatus, 'fail');

  const result = reconcileSpec(spec, seen, reconcileOptions);
  assert.equal(result.drifted.length, 1);
  assert.deepEqual(result.drifted[0], {
    id: 'part_shell__dimension', kind: 'dimension', path: '/parts/part_shell/dimensions/0', subject: 'part_shell',
    expected: 1, actual: 1.05, deltaM: 0.05, direction: 'over',
  });
  assert.equal(result.patch[0].op, 'replace');
  assert.equal(result.patch[0].path, '/parts/part_shell/dimensions');
  assert.deepEqual(result.patch[0].value, [1.05, 2, 3]);
});

test('records a missing part and recommends a read-only remove patch', () => {
  const spec = fixture();
  const seen = observation();
  seen.objects = seen.objects.filter(item => item.stableId !== 'part_mesh');
  const result = reconcileSpec(spec, seen, reconcileOptions);
  assert.equal(result.missing.length, 1);
  assert.equal(result.missing[0].subject, 'part_mesh');
  assert.ok(result.patch.some(item => item.op === 'remove' && item.path === '/parts/part_mesh'));
  assert.equal(result.drifted.length, 0);
});

test('uses resolved hard-size claims and skips incomplete constraints safely', () => {
  const spec = {
    parts: { part_box: { label: 'Box', geometry: { kind: 'box', size: 'clm_size' } } },
    claims: {
      clm_size: { status: 'known', value: [1, 2, 3] },
      clm_width: { status: 'known', value: 1.25 },
      clm_tol: { status: 'known', value: 0.001 },
    },
    constraints: {
      con_width: { kind: 'dimension', partId: 'part_box', parameter: 'sizeX', targetLength: 'clm_width', tolerance: 'clm_tol', severity: 'hard' },
    },
  };
  const result = deriveVerifyAssertions(spec);
  assert.deepEqual(result.assertions[0], {
    id: 'part_box__dimension', kind: 'dimension', subject: 'part_box', expected: [1.25, 2, 3], tolerance: { value: 0.001, unit: 'm' },
  });
  assert.deepEqual(result.skipped, []);

  const incomplete = deriveVerifyAssertions({ parts: { part_unknown: { geometry: { kind: 'box', size: 'clm_unknown' } } }, claims: {} });
  assert.deepEqual(incomplete.assertions, []);
  assert.ok(incomplete.skipped.some(item => item.path === '/parts/part_unknown'));
});

test('derives contact, clearance and pairwise assembly checks from explicit relations', () => {
  const result = deriveVerifyAssertions({
    parts: { part_parent: {}, part_child: { parentId: 'part_parent' } },
    relations: {
      rel_contact: { kind: 'contact', subjectId: 'part_child', objectId: 'part_parent', expected: true },
      rel_gap: { kind: 'clearance', subjectId: 'part_child', objectId: 'part_parent', expected: [0.01, 0.02] },
      rel_support: { kind: 'supports', subjectId: 'part_parent', objectId: 'part_child' },
      rel_ground: { kind: 'grounded', subjectId: 'part_child' },
    },
  });
  assert.ok(result.assertions.some(item => item.id === 'rel_contact__contact' && item.expected === true));
  assert.ok(result.assertions.some(item => item.id === 'rel_gap__clearance' && item.expected[0] === 0.01));
  assert.ok(result.assertions.some(item => item.id === 'part_child__assembly' && item.expected.contains === true));
  assert.ok(result.assertions.some(item => item.id === 'rel_support__assembly' && item.expected.support === true));
  assert.ok(result.assertions.some(item => item.id === 'rel_ground__grounded' && item.expected === 0));
});

test('empty and unconstrained Specs return a reason instead of throwing', () => {
  for (const spec of [{}, { parts: { part_unknown: { label: 'Unknown' } } }]) {
    const result = deriveVerifyAssertions(spec);
    assert.deepEqual(result.assertions, []);
    assert.ok(result.skipped.length > 0);
    assert.ok(result.skipped.every(item => typeof item.reason === 'string' && typeof item.path === 'string'));
  }
});

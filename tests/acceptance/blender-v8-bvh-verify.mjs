import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createBlenderTools } from '../../targets/three-d/tools.js';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';

const context = { workspaceKey: 'bvh-offline-acceptance', workspaceRoot: process.cwd(), owner: 'offline-test' };
const body = { name: 'body', stableId: 'obj_body', type: 'MESH' };
const garment = { name: 'garment', stableId: 'obj_garment', type: 'MESH' };
let observation = null;
let lastQuery = null;
const viewport = {
  status: () => ({ connection: { connected: true, runtimeGeneration: '0123456789abcdef0123456789abcdef', hello: true } }),
  command: async request => {
    assert.equal(request.op, 'scene.query');
    lastQuery = request.payload;
    return observation;
  },
};
const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
let published = 0;
const artifactStore = { put: async () => ({ artifactId: `art_bvh_${++published}`, sha256: 'a'.repeat(64) }) };
const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator,
  resolveContext: async () => context, artifactStore }).map(tool => [tool.name, tool]));
const record = coordinator.record(context);
const live = { targetId: record.targetId, generation: record.generation };
const baseAssertion = (expected = {}, frames = undefined) => ({ id: 'bvh_test', kind: 'bvh_intersection',
  subject: 'obj_body', reference: 'obj_garment', expected: { ...expected, ...(frames ? { frames } : {}) } });
const report = ({ intersectingPairs = 0, minSignedDistanceMm = 1, negativeVertices = 0,
  deepPenetratingVertices = 0, frames = [1] } = {}) => ({ meshA: 'body', meshB: 'garment',
  intersectingPairs, minSignedDistanceMm, negativeVertices, deepPenetratingVertices,
  toleranceMm: 0, use_evaluated: true, frames: frames.map((frame, i) => ({ frame,
    intersectingPairs: i === 0 ? intersectingPairs : 0, minSignedDistanceMm: i === 0 ? minSignedDistanceMm : 1,
    negativeVertices: i === 0 ? negativeVertices : 0, deepPenetratingVertices: i === 0 ? deepPenetratingVertices : 0 })) });
async function run({ metrics, assertions = [baseAssertion()], missingEvidence = false, items = [body, garment] }) {
  observation = { sceneRevision: 4, objects: items, truncated: false,
    ...(!missingEvidence ? { bvhIntersections: [{ meshA: 'obj_body', meshB: 'obj_garment', available: true, report: metrics }] } : {}) };
  const result = await tools.get('blender_verify').execute({ action: 'verify', source: 'live', ...live, assertions }, {});
  return result.data;
}
function verdict(result, id = 'bvh_test') { return result.assertions.find(item => item.id === id); }

try {
  // Normal evidence projects the runtime report metrics without renaming or loss.
  let result = await run({ metrics: report({ intersectingPairs: 0, minSignedDistanceMm: 0, negativeVertices: 0 }) });
  assert.equal(verdict(result).status, 'pass');
  assert.deepEqual({ pairs: verdict(result).actual.intersectingPairs, distance: verdict(result).actual.minSignedDistanceMm,
    negative: verdict(result).actual.negativeVertices }, { pairs: 0, distance: 0, negative: 0 });
  assert.deepEqual(lastQuery.bvhPairs, [{ meshA: 'obj_body', meshB: 'obj_garment', toleranceMm: 0,
    useEvaluated: true, maxIntersectingPairs: 0, minSignedDistanceMm: 0, maxNegativeVertices: 0 }]);

  // Each metric has a pass/fail boundary: pair count 0/1; signed gap 0/-epsilon; negatives 0/1.
  for (const [label, positive, negative] of [
    ['intersectingPairs', { intersectingPairs: 0 }, { intersectingPairs: 1 }],
    ['minSignedDistanceMm', { minSignedDistanceMm: 0 }, { minSignedDistanceMm: -0.001 }],
    ['negativeVertices', { negativeVertices: 0 }, { negativeVertices: 1 }],
  ]) {
    const p = await run({ metrics: report(positive) });
    assert.equal(verdict(p).status, 'pass', `${label} pass boundary`);
    const f = await run({ metrics: report(negative) });
    assert.equal(verdict(f).status, 'fail', `${label} fail boundary`);
  }

  // Expected thresholds accept values up to their inclusive bounds.
  result = await run({ metrics: report({ intersectingPairs: 2, minSignedDistanceMm: -2, negativeVertices: 3 }),
    assertions: [baseAssertion({ maxIntersectingPairs: 2, minSignedDistanceMm: -2, maxNegativeVertices: 3 })] });
  assert.equal(verdict(result).status, 'pass');

  // Missing evidence, absent objects, and an un-evaluated requested frame remain unknown.
  result = await run({ metrics: report(), missingEvidence: true });
  assert.equal(verdict(result).status, 'unknown');
  assert.match(verdict(result).limitation, /did not return BVH evidence/);
  result = await run({ metrics: report(), items: [body] });
  assert.equal(verdict(result).status, 'unknown');
  assert.match(verdict(result).limitation, /not present/);
  result = await run({ metrics: report({ frames: [1] }), assertions: [baseAssertion({}, [1, 20])] });
  assert.equal(verdict(result).status, 'unknown');
  assert.match(verdict(result).limitation, /not evaluated/);

  // Multi-frame report aggregates worst values: max pairs, minimum signed gap, max negative vertices.
  const multi = report({ intersectingPairs: 1, minSignedDistanceMm: -0.75, negativeVertices: 2,
    frames: [1, 20, 40] });
  multi.frames = [
    { frame: 1, intersectingPairs: 0, minSignedDistanceMm: 0.5, negativeVertices: 0 },
    { frame: 20, intersectingPairs: 1, minSignedDistanceMm: -0.25, negativeVertices: 1 },
    { frame: 40, intersectingPairs: 0, minSignedDistanceMm: -0.75, negativeVertices: 2 },
  ];
  result = await run({ metrics: multi, assertions: [baseAssertion({ maxIntersectingPairs: 1,
    minSignedDistanceMm: -1, maxNegativeVertices: 2 }, [1, 20, 40])] });
  assert.equal(verdict(result).status, 'pass');
  assert.deepEqual(verdict(result).actual.frames.map(sample => sample.frame), [1, 20, 40]);
  assert.deepEqual([verdict(result).actual.intersectingPairs, verdict(result).actual.minSignedDistanceMm,
    verdict(result).actual.negativeVertices], [1, -0.75, 2]);
  assert.deepEqual(lastQuery.bvhPairs[0].frames, [1, 20, 40]);

  // Exercise the Python runtime bridge with AST-isolated Blender/kit mocks (always -B).
  const runtimeProbe = String.raw`
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path.cwd() / 'targets' / 'three-d'))
from agent_runtime_selftest import kernel
ns = kernel()
body, garment = ns['bpy'].context.scene.objects
body.name, garment.name = 'body', 'garment'
body['dsh.stable_id'], garment['dsh.stable_id'] = 'obj_body', 'obj_garment'
ns['_object_info'] = lambda obj, evaluated=False: {'name': obj.name, 'stableId': obj.get('dsh.stable_id')}
seen = {}
report = {'intersectingPairs': 2, 'minSignedDistanceMm': -0.5, 'negativeVertices': 3, 'deepPenetratingVertices': 1,
          'frames': [{'frame': 1}, {'frame': 20}, {'frame': 40}]}
def bvh(a, b, **kwargs):
    seen.update(meshA=a.name, meshB=b.name, **kwargs)
    return report
ns['kit'] = SimpleNamespace(qa=SimpleNamespace(bvh_intersection_report=bvh))
pair = {'meshA': 'obj_body', 'meshB': 'obj_garment', 'frames': [1, 20, 40], 'toleranceMm': 0.25,
        'useEvaluated': True, 'maxIntersectingPairs': 2, 'minSignedDistanceMm': -0.5, 'maxNegativeVertices': 3}
result = ns['_query']({'kind': 'full', 'bvhPairs': [pair]})
evidence = result['bvhIntersections'][0]
assert evidence['available'] is True and evidence['report'] == report
assert seen == {'meshA': 'body', 'meshB': 'garment', 'frames': [1, 20, 40], 'tolerance_mm': 0.25,
                'use_evaluated': True, 'max_intersecting_pairs': 2, 'min_signed_distance_mm': -0.5,
                'max_negative_vertices': 3}
missing = ns['_query']({'kind': 'full', 'bvhPairs': [{'meshA': 'obj_missing', 'meshB': 'obj_garment'}]})['bvhIntersections'][0]
assert missing['available'] is False and 'missing' in missing['reason']
print('runtime mock: PASS')
`;
  const python = spawnSync(process.env.PYTHON ?? 'python', ['-B', '-c', runtimeProbe], { encoding: 'utf8' });
  assert.equal(python.status, 0, python.stderr || python.stdout || 'Python runtime mock failed');
  assert.match(python.stdout, /runtime mock: PASS/);

  console.log('blender-v8-bvh-verify: PASS (projection, threshold boundaries, unknown evidence, object absence, frame aggregation, runtime mock)');
} finally {
  coordinator.dispose();
}

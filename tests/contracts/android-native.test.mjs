import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { tools as nativeTools, NATIVE_TOOL_NAMES, rootedSerial } from '../../targets/android/native.js';
import { ANDROID_TOOL_GROUPS } from '../../integration/tool-disclosure.js';
import { CAPABILITY_IDS, ENVIRONMENT_CAPABILITIES } from '../../core/contracts.js';

function helpers() {
  const string = (maxLength, description, minLength = 1) => ({ type: 'string', maxLength, minLength, description });
  const integer = (minimum, maximum, description) => ({ type: 'integer', minimum, maximum, description });
  const number = (minimum, maximum) => ({ type: 'number', minimum, maximum });
  const boolean = { type: 'boolean' };
  const enumeration = (...values) => ({ type: 'string', enum: values });
  const array = (items, minItems, maxItems) => ({ type: 'array', items, minItems, maxItems });
  const read = (runtime, properties = {}, required = []) => ({ runtime, executionClass: 'readOnly', properties, required });
  const page = (runtime, properties = {}, required = []) => ({ runtime, executionClass: 'page',
    properties: { leaseId: string(128, 'lease'), ...properties }, required });
  return { target: { tabId: string(128, 'tab'), generation: integer(1, 100, 'generation') },
    string, integer, number, boolean, enumeration, array, read, page };
}

test('native Android group exposes exactly the seven process capabilities', () => {
  const schema = nativeTools(helpers());
  assert.deepEqual(Object.keys(schema).sort(), [...NATIVE_TOOL_NAMES].sort());
  assert.deepEqual(ANDROID_TOOL_GROUPS.native.tools, [...NATIVE_TOOL_NAMES]);
  assert.deepEqual(ANDROID_TOOL_GROUPS.native.requires, ['p0']);
  assert.equal(rootedSerial('not-rooted'), false);
  assert.ok(ENVIRONMENT_CAPABILITIES.android.includes(CAPABILITY_IDS.ANDROID.NATIVE));
  for (const name of NATIVE_TOOL_NAMES) {
    for (const action of Object.values(schema[name][1])) {
      assert.match(action.runtime, /^native\./u, name);
      assert.ok(action.properties.tabId, `${name} accepts tabId`);
      if (action.executionClass === 'page') assert.ok(action.properties.leaseId, `${name} page action accepts leaseId`);
    }
  }
});

test('native action contracts keep writes page-gated and expose verifiable inputs', () => {
  const schema = nativeTools(helpers());
  const actions = name => schema[name][1];
  assert.deepEqual(Object.keys(actions('android_memory_search')), ['start', 'refine', 'list', 'reset']);
  for (const action of ['start', 'refine', 'list', 'reset']) assert.equal(actions('android_memory_search')[action].executionClass, 'readOnly');
  assert.deepEqual(actions('android_memory_search').start.required, ['type', 'value']);
  assert.equal(actions('android_memory_search').start.runtime, 'native.search.start');
  assert.equal(actions('android_memory_search').start.properties.type.enum.includes('f64'), true);
  assert.equal(actions('android_memory_search').refine.properties.operation.enum.includes('unchanged'), true);
  assert.equal(actions('android_memory_rw').read.properties.type.enum.includes('utf8'), true);
  assert.equal(actions('android_memory_rw').write.executionClass, 'page');
  assert.equal(actions('android_memory_rw').write.properties.hex.pattern, '^(?:[0-9a-fA-F]{2})+$');
  assert.deepEqual(actions('android_pointer_chain').resolve.required, ['base', 'offsets']);
  assert.equal(actions('android_pointer_chain').scan.properties.maxDepth.maximum, 4);
  assert.equal(actions('android_memory_freeze').clear.executionClass, 'page');
  assert.equal(actions('android_hook_intercept').attach.properties.kind.enum.includes('java'), true);
  assert.equal(actions('android_hook_intercept').attach.properties.kind.enum.includes('export'), true);
  assert.equal(actions('android_code_inject').load.executionClass, 'page');
  assert.equal(actions('android_code_inject').load.properties.script.maxLength, 65536);
  assert.equal(actions('android_code_patch').apply.executionClass, 'page');
  assert.deepEqual(actions('android_code_patch').selftest.required, []);
  assert.equal(actions('android_code_patch').list.executionClass, 'readOnly');
});

test('native agent export lookup is Frida 17 compatible (no unguarded removed static helper)', () => {
  for (const file of ['targets/android/native-agent.js', 'targets/android/native-agent.bundle.js']) {
    const source = readFileSync(new URL(`../../${file}`, import.meta.url), 'utf8');
    assert.match(source, /findExportAddress/u, file);
    assert.match(source, /Process\.findModuleByName\(moduleName\)/u, file);
    assert.match(source, /Module\.findGlobalExportByName\(symbol\)/u, file);
    assert.match(source, /typeof Module\.findExportByName === ['"]function['"]/u, file);
    assert.doesNotMatch(source, /const address = Module\.findExportByName\(args\.module, args\.symbol\)/u, file);
  }
});

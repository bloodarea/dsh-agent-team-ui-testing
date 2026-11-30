/**
 * `blender_project {action:"start"}` — the one 3D action that may run without a live target.
 *
 * Every other 3D entry point refuses when nothing is running ("capture never starts one"), so an
 * Agent could not bring Blender up at all. These checks pin the contract that fixes that: `start`
 * is declared, needs no project grant, and never sends a scene command on its own.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const projectSchema = JSON.parse(readFileSync(new URL('../../schemas/blender/tools/v1/blender_project.input.schema.json', import.meta.url), 'utf8'));
const projectOutput = JSON.parse(readFileSync(new URL('../../schemas/blender/tools/v1/blender_project.output.schema.json', import.meta.url), 'utf8'));
const manifest = JSON.parse(readFileSync(new URL('../../schemas/blender/manifest.v1.json', import.meta.url), 'utf8'));

test('blender_project declares an explicit start action', () => {
  const actions = projectSchema.oneOf.map((variant) => variant.properties.action.const);
  assert.ok(actions.includes('start'), `start missing from ${actions.join(',')}`);
});

test('start is a cold-read with no grant and no lease', () => {
  const tool = manifest.tools.find((row) => row.toolName === 'blender_project');
  const action = tool.actions.find((row) => row.action === 'start');
  assert.ok(action, 'manifest must declare start');
  // Launching a configured executable into a temporary profile writes no workspace file, so it
  // must not demand project:write (that would block an Agent that only wants to view).
  assert.equal(action.executionClass, 'cold-read');
  assert.deepEqual(action.grantScopes, []);
  assert.equal(action.leaseResource, null);
});

test('start can report the handshake outcome without breaking the output contract', () => {
  const properties = projectOutput.properties.data.properties;
  for (const field of ['started', 'connection', 'handshake']) {
    assert.ok(field in properties, `output schema is missing ${field}`);
  }
  // `project` stays an object (never null) so an empty start result still validates.
  assert.equal(properties.project.type, 'object');
});

import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, readFile, rm, writeFile } from 'node:fs/promises';
import { saveBlenderProjectPreview } from '../../targets/three-d/projects.js';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { createHarness, createFakeConnectionService, startPluginHttpServer } from './harness.mjs';

const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aT1sAAAAASUVORK5CYII=', 'base64');

test('workspace-scoped picker routes list, preview and create-folder requests', async t => {
  const root = await mkdtemp(join(tmpdir(), 'blender-picker-http-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  await mkdir(join(root, 'Models'));
  await writeFile(join(root, 'Models', 'Robot.blend'), 'blend');
  assert.equal(await saveBlenderProjectPreview(root, 'Models/Robot.blend', png), true);
  const agentId = 'picker-http-session';
  const agent = { id: agentId, session: { header: { cwd: root } } };
  const workspace = { id: 'picker-workspace', path: root, sessionIds: [agentId] };
  const peer = { id: 'picker-http-peer' };
  const connection = createFakeConnectionService({ admit: () => ({ peer }), browserPeer: peer });
  const harness = await createHarness({ connection,
    services: { agents: { get: id => id === agentId ? agent : null } },
    workspaceRegistry: { list: () => [workspace], get: id => id === workspace.id ? workspace : null,
      resolveByPath: path => path === root ? workspace : null } });
  t.after(() => harness.dispose());
  const configured = await harness.request({ method: 'PUT', path: '/plugins/ui-testing/config', body: {
    expectedRevision: 0, scope: 'global', patch: { view: 'three-d', environment: 'three-d', enabledEnvironments: ['web', 'three-d'],
      environments: { 'three-d': { enabled: true, providers: { blender: { enabled: true } } } } },
  } });
  assert.equal(configured.statusCode, 200, configured.body);
  const server = await startPluginHttpServer(harness);
  t.after(() => server.close());
  const headers = { 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': agentId };
  const listingResponse = await fetch(`${server.url}/plugins/ui-testing/blender/projects`, { headers });
  assert.equal(listingResponse.status, 200);
  const listing = await listingResponse.json();
  assert.deepEqual(listing.projects, ['Models/Robot.blend']);
  assert.equal(listing.projectDetails[0].hasPreview, true);
  const browse = directory => fetch(`${server.url}/plugins/ui-testing/blender/projects?directory=${encodeURIComponent(directory)}`, { headers });
  const top = await browse('').then(response => response.json());
  assert.deepEqual(top.directories, ['Models']);
  assert.deepEqual(top.projects, []);
  const nested = await browse('Models').then(response => response.json());
  assert.deepEqual(nested.projects, ['Models/Robot.blend']);
  assert.equal(Object.hasOwn(nested.projectDetails[0], 'hasPreview'), false);
  assert.equal((await browse('../')).status, 404);
  const search = (directory, query) => fetch(`${server.url}/plugins/ui-testing/blender/projects?${new URLSearchParams({ directory, q: query })}`, { headers });
  const matches = await search('', 'rObOt').then(response => response.json());
  assert.deepEqual(matches.projects, ['Models/Robot.blend']);
  assert.deepEqual(matches.directories, []);
  assert.equal(Object.hasOwn(matches.projectDetails[0], 'hasPreview'), false);
  const folders = await search('', 'Models').then(response => response.json());
  assert.deepEqual(folders.directories, ['Models']);
  assert.deepEqual(folders.projects, []);
  assert.equal((await search('../', 'Robot')).status, 404);
  const previewResponse = await fetch(`${server.url}/plugins/ui-testing/blender/project-preview?project=${encodeURIComponent('Models/Robot.blend')}`, { headers });
  assert.equal(previewResponse.status, 200);
  assert.equal(previewResponse.headers.get('content-type'), 'image/png');
  const sidecar = join(root, 'Models', 'Robot_preview.png');
  const originalPreview = await readFile(sidecar);
  assert.deepEqual(Buffer.from(await previewResponse.arrayBuffer()), originalPreview);
  await writeFile(join(root, 'Models', 'Robot.blend'), 'updated blend');
  const changedListing = await fetch(`${server.url}/plugins/ui-testing/blender/projects`, { headers }).then(response => response.json());
  assert.equal(changedListing.projectDetails[0].hasPreview, false);
  const stalePreview = await fetch(`${server.url}/plugins/ui-testing/blender/project-preview?project=Models%2FRobot.blend`, { headers });
  assert.equal(stalePreview.status, 404);
  assert.deepEqual(await readFile(sidecar), originalPreview);
  const invalidPreview = await fetch(`${server.url}/plugins/ui-testing/blender/project-preview?project=${encodeURIComponent('../outside.blend')}`, { headers });
  assert.equal(invalidPreview.status, 404);
  const createResponse = await fetch(`${server.url}/plugins/ui-testing/blender/project-directory`, {
    method: 'POST', headers: { ...headers, 'content-type': 'application/json' }, body: JSON.stringify({ parent: 'Models', name: 'Props' }),
  });
  assert.equal(createResponse.status, 201, await createResponse.text());
  const noScope = await fetch(`${server.url}/plugins/ui-testing/blender/projects`);
  assert.equal(noScope.status, 401);
});

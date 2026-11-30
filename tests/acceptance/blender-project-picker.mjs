import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, readFile, rm, symlink, utimes, writeFile } from 'node:fs/promises';
import { crc32 } from 'node:zlib';
import { blenderProjectVersion } from '../../targets/three-d/projects.js';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { listBlenderProjects, readBlenderProjectPreview, resolveBlenderProject, saveBlenderProjectPreview,
  createBlenderProjectDirectory } from '../../targets/three-d/projects.js';

const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aT1sAAAAASUVORK5CYII=', 'base64');
const signal = AbortSignal.timeout(5000);

async function fixture(t) {
  const root = await mkdtemp(join(tmpdir(), 'blender-project-picker-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  await mkdir(join(root, 'Assets'));
  await writeFile(join(root, 'Scene.blend'), 'blend');
  await writeFile(join(root, 'Assets', 'Character.blend'), 'nested blend');
  return root;
}

test('workspace picker lists only in-root Blender files and includes file metadata', async t => {
  const root = await fixture(t);
  const listing = await listBlenderProjects(root, signal);
  assert.deepEqual(listing.projects, ['Assets/Character.blend', 'Scene.blend'].sort(new Intl.Collator(undefined, { numeric: true }).compare));
  assert.deepEqual(listing.projectDetails.map(item => item.name), listing.projects);
  assert.deepEqual(listing.directories, ['Assets']);
  assert.ok(listing.rootLabel);
  assert.ok(listing.projectDetails.every(item => item.size > 0 && Number.isFinite(item.modifiedAt) && !item.hasPreview));
  assert.equal(await resolveBlenderProject(root, '../outside.blend'), null);
});

test('directory browsing returns every eligible entry beyond both recursive scan limits', async t => {
  const root = await fixture(t);
  const folder = join(root, 'Assets');
  const files = [
    ...Array.from({ length: 501 }, (_, index) => `Project-${index}.blend`),
    ...Array.from({ length: 12001 }, (_, index) => `Other-${index}.txt`),
  ];
  for (let offset = 0; offset < files.length; offset += 64) {
    await Promise.all(files.slice(offset, offset + 64).map(name => writeFile(join(folder, name), '')));
  }
  const listing = await listBlenderProjects(root, AbortSignal.timeout(10000), 'Assets');
  assert.equal(listing.truncated, false);
  assert.equal(listing.projects.length, 502);
  assert.equal(listing.projectDetails.length, 502);
  assert.ok(listing.projects.includes('Assets/Project-500.blend'));
  assert.ok(listing.projectDetails.every(item => !Object.hasOwn(item, 'hasPreview')));
});

test('preview embeds the source version in PNG metadata and updates only when a new frame is supplied on open', async t => {
  const root = await fixture(t);
  const project = join(root, 'Scene.blend');
  const sidecar = join(root, 'Scene_preview.png');
  const hasPreview = async () => (await listBlenderProjects(root, signal)).projectDetails.find(item => item.name === 'Scene.blend').hasPreview;
  await writeFile(sidecar, png);
  assert.equal(await hasPreview(), false, 'legacy preview has no source version');
  assert.deepEqual(await readFile(sidecar), png, 'listing does not rewrite legacy previews');
  const version = await blenderProjectVersion(project);
  assert.equal(await saveBlenderProjectPreview(root, 'Scene.blend', png, version), true);
  assert.equal(await saveBlenderProjectPreview(root, 'Scene.blend', png, version), false);
  const stored = await readBlenderProjectPreview(root, 'Scene.blend');
  const end = 41 + stored.readUInt32BE(33);
  assert.equal(stored.toString('ascii', 37, 41), 'tEXt');
  const [word, metadata] = stored.toString('ascii', 41, end).split('\0');
  assert.equal(word, 'DSH Blend Project');
  assert.deepEqual(JSON.parse(metadata), { name: 'Scene.blend', ...version });
  assert.equal(stored.readUInt32BE(end), crc32(stored.subarray(37, end)));
  assert.deepEqual(Buffer.concat([stored.subarray(0, 33), stored.subarray(end + 4)]), png, 'PNG image bytes are unchanged');
  assert.equal(await hasPreview(), true);
  await utimes(project, new Date(), new Date(Date.now() - 5000));
  const changed = await blenderProjectVersion(project);
  assert.equal(changed.size, version.size);
  assert.notEqual(changed.mtimeNs, version.mtimeNs);
  assert.equal(await hasPreview(), false);
  assert.equal(await readBlenderProjectPreview(root, 'Scene.blend'), null);
  assert.equal(await saveBlenderProjectPreview(root, 'Scene.blend', png, version), false, 'refuse a frame from a superseded load');
  assert.deepEqual(await readFile(sidecar), stored);
  assert.equal(await saveBlenderProjectPreview(root, 'Scene.blend', png, changed), true);
  assert.equal(await hasPreview(), true);
  assert.notDeepEqual(await readFile(sidecar), stored);
});

test('preview and new-folder helpers reject traversal, links and invalid PNG files', async t => {
  const root = await fixture(t);
  assert.equal(await saveBlenderProjectPreview(root, '../escape.blend', png), false);
  assert.equal(await saveBlenderProjectPreview(root, 'Scene.blend', Buffer.from('not png')), false);
  await assert.rejects(createBlenderProjectDirectory(root, '', '../escape'), /文件夹名称无效/u);
  assert.equal(await createBlenderProjectDirectory(root, 'Assets', 'New Folder'), 'Assets/New Folder');
  await assert.rejects(createBlenderProjectDirectory(root, '', 'Scene.blend'), /同名文件或文件夹/u);
  try {
    await symlink(root, join(root, 'linked'), 'junction');
    assert.equal(await resolveBlenderProject(root, 'linked/Scene.blend'), null);
    assert.equal(await saveBlenderProjectPreview(root, 'linked/Scene.blend', png), false);
  } catch (error) {
    if (!['EPERM', 'EACCES', 'ENOTSUP'].includes(error.code)) throw error;
  }
});

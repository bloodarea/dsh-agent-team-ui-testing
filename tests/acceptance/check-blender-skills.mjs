#!/usr/bin/env node
/** Bundled Blender Skill visibility and resource closure; never launches Blender. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, readdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { BrowserError, asBrowserError } from '../../browser-safety.js';
import { createCrossEnvironment } from '../../integration/cross-environment.js';
import { BlenderSkillCatalogError, validateBlenderSkillCatalog } from '../../integration/blender-skill-catalog.js';
import { OP_IDS, TOOL_NAMES } from '../../tools/blender/schema.js';

const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const resourceBase = join(REPO_ROOT, 'skills/blender-director');
const catalog = JSON.parse(readFileSync(join(resourceBase, 'catalog.json'), 'utf8'));
const validate = (value) => validateBlenderSkillCatalog(value, { resourceBase });
const forged = { locator: { dir: 'blender-director' } };

function fixture(t, { testEnvironments = false, legacy = false } = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'blender-skill-config-'));
  const root = createCrossEnvironment({
    BrowserError, asBrowserError,
    env: { DSH_UI_TESTING_CONFIG_DIR: dir, ...(testEnvironments ? { DSH_UI_TESTING_ALLOW_TEST_ENV: '1' } : {}) },
  });
  let provider;
  let invalidations = 0;
  const registrations = [];
  const disposers = [];
  const skills = legacy ? {
    register: (value) => { registrations.push(value); return () => {}; },
  } : {
    registerProvider: (factory) => {
      provider = factory({ invalidate: () => { invalidations += 1; } });
      return () => {};
    },
  };
  root.registerSkills({ skills, effect: (callback) => { const dispose = callback(); disposers.push(dispose); return dispose; } });
  t.after(async () => {
    for (const dispose of disposers.reverse()) if (typeof dispose === 'function') dispose();
    await root.dispose();
    rmSync(dir, { recursive: true, force: true });
  });
  const write = (patch, extra = {}) => root.configStore.write({
    scope: 'global', expectedRevision: root.configStore.getConfig().revision, patch, ...extra,
  });
  const select = (environment = 'three-d', enabled = true, master = true) => write({
    view: environment,
    enabledEnvironments: master ? ['web', 'three-d'] : ['web'],
    environments: { 'three-d': { enabled: master, providers: { blender: { enabled } } } },
  });
  return { root, provider, write, select, registrations, invalidations: () => invalidations };
}

const names = async (provider, options) => (await provider.list(options)).map((entry) => entry.name);
const errorAt = (code, pointer, id) => (error) => {
  assert.ok(error instanceof BlenderSkillCatalogError);
  assert.equal(error.code, 'INVALID_SKILL_CATALOG');
  assert.ok(error.errors.some((item) => item.code === code && item.pointer.includes(pointer) && (!id || item.entryId === id)), error.message);
  assert.match(error.message, /\/entries\//);
  return true;
};

test('three-d + Blender enabled: list summary and get body without an attached runtime', async (t) => {
  const f = fixture(t);
  f.select();
  const list = await f.provider.list();
  const entry = list.find((item) => item.name === 'blender-director');
  assert.ok(entry);
  assert.ok(entry.description.length > 30);
  assert.equal(Object.hasOwn(entry, 'content'), false, 'discovery stays short');
  assert.equal(entry.resourceBase.path, resourceBase);
  const loaded = await f.provider.get(entry);
  assert.ok(loaded.content.includes('briefId'));
  for (const marker of ['新建资产路径', '已有模型修改路径', 'script.exec', 'inspection_sheet']) assert.ok(loaded.content.includes(marker), marker);
  assert.equal(loaded.invocation.modelInvocable, true);
  assert.equal(loaded.invocation.userInvocable, true);
  assert.equal(f.root.environments.peek('three-d'), null, 'reading a Skill must not instantiate Blender');
});

test('provider-only disable hides list/get including a previously listed locator; invalidation refreshes it', async (t) => {
  const f = fixture(t);
  f.select();
  const entry = (await f.provider.list()).find((item) => item.name === 'blender-director');
  const before = f.invalidations();
  f.write({ environments: { 'three-d': { providers: { blender: { enabled: false } } } } });
  assert.ok(f.invalidations() > before);
  assert.equal(f.root.isViewEnabled('three-d'), true);
  assert.equal(f.root.isProviderEnabled('three-d', 'blender'), false);
  assert.ok(!(await names(f.provider)).includes('blender-director'));
  assert.equal(await f.provider.get(entry), undefined);
  assert.equal(await f.provider.get(forged), undefined);
  f.write({ environments: { 'three-d': { providers: { blender: { enabled: true } } } } });
  assert.ok((await names(f.provider)).includes('blender-director'));
  assert.ok((await f.provider.get(entry)).content.length > 500);
});

test('three-d master disabled or another selected environment denies Blender discovery and load', async (t) => {
  const f = fixture(t);
  for (const [environment, master] of [['web', true], ['default', true], ['three-d', false]]) {
    f.select(environment, true, master);
    assert.ok(!(await names(f.provider)).includes('blender-director'), `${environment}/${master}`);
    assert.equal(await f.provider.get(forged), undefined);
    assert.ok((await names(f.provider)).includes('ui-testing-common'));
  }
  f.select('web');
  assert.ok((await names(f.provider)).includes('ui-testing-web'));
  assert.equal(await f.provider.get({ locator: { dir: '../blender-director' } }), undefined);
});

test('scope is rechecked for each agent and preserves existing Common/Web/Fake filtering', async (t) => {
  const f = fixture(t, { testEnvironments: true });
  f.select();
  f.root.configStore.select({ scope: 'session', agentId: 'web-agent', view: 'web' });
  f.root.configStore.select({ scope: 'session', agentId: 'blender-agent', view: 'three-d' });
  assert.ok(!(await names(f.provider, { scope: { id: 'web-agent' } })).includes('blender-director'));
  assert.equal(await f.provider.get(forged, { scope: { id: 'web-agent' } }), undefined);
  assert.ok((await names(f.provider, { scope: { id: 'blender-agent' } })).includes('blender-director'));
  f.write({ view: 'fake', enabledEnvironments: ['web', 'three-d', 'fake'], environments: { fake: { enabled: true } } });
  assert.deepEqual((await names(f.provider)).sort(), ['ui-testing-common', 'ui-testing-fake']);
  assert.ok((await f.provider.get({ locator: { dir: 'ui-testing-fake' } })).content.length > 100);
  f.write({ environments: { fake: { enabled: false } }, enabledEnvironments: ['web', 'three-d'] });
  assert.equal(await f.provider.get({ locator: { dir: 'ui-testing-fake' } }), undefined);
});

test('legacy host registers only historical Web fallback, never global Blender', (t) => {
  const f = fixture(t, { legacy: true });
  f.select();
  assert.deepEqual(f.registrations.map((entry) => entry.name), ['ui-testing-web']);
});

test('bundled catalog closes every resource, routes four workflows and uses registered operations', () => {
  assert.deepEqual(validate(catalog), { valid: true, version: catalog.version, entryCount: catalog.entries.length });
  const systems = catalog.entries.filter((entry) => entry.kind === 'system');
  for (const id of ['modeling-topology', 'modifiers-geometry-nodes', 'uv-material-texture', 'rig-skin-animation', 'physics', 'lighting-camera-render', 'optimization-export-qa']) {
    assert.ok(systems.some((entry) => entry.id === id), `missing system: ${id}`);
  }
  const workflows = catalog.entries.filter((entry) => entry.kind === 'workflow');
  assert.deepEqual(workflows.map((entry) => entry.id).sort(), ['character', 'environment', 'model-editing', 'prop']);
  assert.equal(catalog.entries.filter((entry) => entry.kind === 'director').length + systems.length + workflows.length, catalog.entries.length);
  const director = catalog.entries.find((entry) => entry.id === 'blender-director');
  assert.equal(director?.kind, 'director');
  for (const id of ['character', 'environment', 'prop', 'model-editing']) {
    const workflow = workflows.find((entry) => entry.id === id);
    assert.ok(workflow, `missing workflow: ${id}`);
    assert.ok(workflow.pipelineIds.includes(id), `missing self route: ${id}`);
    assert.ok(director.optional.includes(id), `missing optional workflow: ${id}`);
    assert.ok(director.pipelineIds.includes(id), `missing director route: ${id}`);
  }
  for (const workflow of workflows) assert.ok(readFileSync(join(resourceBase, workflow.path), 'utf8').length > 0, workflow.path);
  assert.ok(OP_IDS.includes('script.exec'));
  for (const system of systems) assert.ok(system.requiredOps.some((op) => op.opId === 'script.exec'), system.id);
  for (const entry of catalog.entries) for (const op of entry.requiredOps) assert.ok(OP_IDS.includes(op.opId));
});

test('dangling resource path is rejected with entry ID and pointer', () => {
  const bad = structuredClone(catalog);
  bad.entries[1].path = 'systems/missing.md';
  assert.throws(() => validate(bad), errorAt('RESOURCE_READ', '/entries/1/path', 'modeling-topology'));
});

test('duplicate ID is rejected with exact entry pointer', () => {
  const bad = structuredClone(catalog);
  bad.entries.push(structuredClone(bad.entries[1]));
  assert.throws(() => validate(bad), errorAt('DUPLICATE_ID', `/entries/${catalog.entries.length}/id`, 'modeling-topology'));
});

test('requires cycle is rejected and exposes the dependency chain', () => {
  const bad = structuredClone(catalog);
  bad.entries[1].requires = ['prop'];
  assert.throws(() => validate(bad), (error) => {
    errorAt('REQUIRES_CYCLE', '/requires')(error);
    assert.match(error.message, /modeling-topology -> prop -> modeling-topology/);
    return true;
  });
});

test('unknown opId is rejected instead of accepting a proposed professional operation', () => {
  const bad = structuredClone(catalog);
  bad.entries[2].requiredOps = [{ opId: 'nodes.not-registered', minOpVersion: 1 }];
  assert.throws(() => validate(bad), errorAt('UNKNOWN_OP', '/entries/2/requiredOps/0/opId', 'modifiers-geometry-nodes'));
});

test('dangling dependency and unknown pipeline ID are rejected', () => {
  for (const key of ['requires', 'optional', 'pipelineIds']) {
    const bad = structuredClone(catalog);
    bad.entries[1][key] = ['missing-id'];
    assert.throws(() => validate(bad), errorAt('DANGLING_REFERENCE', `/entries/1/${key}/0`, 'modeling-topology'));
  }
  const bad = structuredClone(catalog);
  bad.entries[1].pipelineIds = ['modeling-topology'];
  assert.throws(() => validate(bad), errorAt('DANGLING_REFERENCE', '/entries/1/pipelineIds/0'));
});

test('path traversal, absolute paths and Windows path variants cannot escape resourceBase', () => {
  for (const path of ['../SKILL.md', '/tmp/SKILL.md', 'C:/SKILL.md', 'C:\\SKILL.md', '\\\\server\\share\\SKILL.md', 'systems/../../SKILL.md', 'systems/../SKILL.md', 'systems/file.md:stream', 'systems\\modeling-topology.md']) {
    const bad = structuredClone(catalog);
    bad.entries[1].path = path;
    assert.throws(() => validate(bad), errorAt('RESOURCE_PATH', '/entries/1/path', 'modeling-topology'));
  }
});

test('linked resources are rejected even when an on-disk file exists behind the link', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'blender-skill-link-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const base = join(dir, 'base');
  const outside = join(dir, 'outside');
  mkdirSync(base);
  mkdirSync(outside);
  writeFileSync(join(outside, 'SKILL.md'), '# Outside\n');
  symlinkSync(outside, join(base, 'linked'), process.platform === 'win32' ? 'junction' : 'dir');
  const bad = { version: '1.0.0', entries: [{ id: 'linked', kind: 'director', path: 'linked/SKILL.md', requires: [], optional: [], pipelineIds: [], requiredOps: [] }] };
  assert.throws(() => validateBlenderSkillCatalog(bad, { resourceBase: base }), errorAt('RESOURCE_READ', '/entries/0/path', 'linked'));
});

test('versioned metadata is checked against catalog and validates its own requiredOps', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'blender-skill-metadata-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const bad = { version: '1.0.0', entries: [{ id: 'resource', kind: 'system', path: 'system.md', requires: [], optional: [], pipelineIds: [], requiredOps: [] }] };
  writeFileSync(join(dir, 'system.md'), '# System\n\n```json\n{"id":"resource","version":"1.0.0","requiredOps":[{"opId":"bad.op","minOpVersion":1}]}\n```\n');
  assert.throws(() => validateBlenderSkillCatalog(bad, { resourceBase: dir }), errorAt('UNKNOWN_OP', '/path#requiredOps', 'resource'));
});

test('manual resources have closed links, stage contracts and no internal/process references', () => {
  for (const entry of catalog.entries) {
    const text = readFileSync(join(resourceBase, entry.path), 'utf8');
    assert.doesNotMatch(text, /docs\/internal|tests\/acceptance\/(runs|evidence)|第[一二三四五六七八九十\d]+轮|复跑计数|F:\\|D:\\/);
    for (const match of text.matchAll(/\]\(([^)]+)\)/g)) {
      assert.ok(!match[1].includes('://'), 'manual references stay within bundled resources');
      assert.ok(readFileSync(resolve(resourceBase, dirname(entry.path), match[1]), 'utf8').length > 0);
    }
    if (entry.kind === 'director') continue;
    for (const pattern of [/输入/, /输出/, /门槛/, /指标/, /单位/, /来源/, /容差/, /证据/, /unknown/, /blockers?/i]) assert.match(text, pattern, entry.path);
  }
  const director = readFileSync(join(resourceBase, 'SKILL.md'), 'utf8');
  for (const match of director.matchAll(/\bblender_[a-z_]+\b/g)) assert.ok(TOOL_NAMES.includes(match[0]), match[0]);
  for (const field of ['briefId', 'assetType', 'goal', 'specRef', 'projectRef', 'budgets', 'deliverables', 'acceptance', 'assumptions', 'stages', 'needs', 'checks']) assert.ok(director.includes(field), field);
  for (const marker of ['新建资产路径', '已有模型修改路径', 'script.exec', 'inspection_sheet', '免手动 grantId/leaseId 直调', 'AST 沙箱', '三角面预算', 'maxTriangles', 'allowUnmanaged=true', 'kit.geo.', '`kit` 比例', 'paused']) {
    assert.ok(director.includes(marker), marker);
  }
  assert.match(director, /显式传入旧参数[\s\S]*仍严格校验/);
  assert.doesNotMatch(director, /所有实时写入必须|不得执行模型生成的 Python|script\.run 不属于可用执行路径/);
});

// Public kit recipes are derived from the shipped Python implementation, so any recipe a Skill
// teaches must exist as a real top-level function. V6 contract recipes that are still landing in
// the kit are declared here and merged into the allowlist.
const KIT_ROOT = join(REPO_ROOT, 'targets/three-d/dsh_blender_kit');
const KIT_CONTRACT_V6 = {
  material: ['pbr_pbr_maps'],
  uv: ['uv_stats'],
  qa: ['check_external_images', 'check_connectivity'],
  gn: ['scatter_on_surface', 'grid_array', 'curve_array'],
  anim: ['set_pose_bone_rotation', 'keyframe_object_transform', 'create_turntable_camera', 'sample_pose_frames'],
  physics: ['setup_rigid_body', 'setup_cloth_with_pin', 'step_simulation_bounded'],
  texture: ['bake_procedural_pbr'],
};
function implementedKitFunctions() {
  const modules = {};
  for (const file of readdirSync(KIT_ROOT)) {
    if (!file.endsWith('.py') || file.startsWith('_')) continue;
    const module = file.slice(0, -3);
    const names = [...readFileSync(join(KIT_ROOT, file), 'utf8').matchAll(/^def ([a-z][a-z0-9_]*)\(/gm)].map((match) => match[1]);
    modules[module] = [...names];
  }
  return modules;
}
function implementedKitSignatures() {
  const modules = {};
  for (const file of readdirSync(KIT_ROOT)) {
    if (!file.endsWith('.py') || file.startsWith('_')) continue;
    const module = file.slice(0, -3);
    const source = readFileSync(join(KIT_ROOT, file), 'utf8');
    modules[module] = Object.fromEntries([...source.matchAll(/^def ([a-z][a-z0-9_]*)\(([\s\S]*?)\):/gm)]
      .map((match) => [match[1], match[2]]));
  }
  return modules;
}
const KIT_IMPLEMENTED = implementedKitFunctions();
const KIT_IMPLEMENTED_SIGNATURES = implementedKitSignatures();
const KIT_FUNCTIONS = { ...KIT_IMPLEMENTED };
for (const [module, names] of Object.entries(KIT_CONTRACT_V6)) {
  KIT_FUNCTIONS[module] = [...new Set([...(KIT_FUNCTIONS[module] ?? []), ...names])];
}
// Recipes the manuals must keep teaching: modelling core plus V6/V7/V8 additions.
const KIT_MUST_DOCUMENT = [
  'kit.geo.make_box', 'kit.geo.make_cylinder', 'kit.geo.make_sphere', 'kit.geo.make_torus',
  'kit.geo.lathe_profile', 'kit.geo.loft_sections', 'kit.geo.sweep_tube',
  'kit.geo.hard_surface_bevel_cut', 'kit.geo.boolean_clean', 'kit.geo.mirror_and_weld',
  'kit.character.humanoid_blockout', 'kit.character.symmetrize_mesh',
  'kit.character.create_rig_from_anchors', 'kit.character.bind_automatic_weights_clean',
  'kit.material.pbr_metal', 'kit.material.pbr_wood', 'kit.material.pbr_fabric',
  'kit.material.pbr_glass', 'kit.material.pbr_skin', 'kit.material.pbr_painted',
  'kit.material.pbr_emissive', 'kit.material.from_image_texture',
  'kit.uv.smart_uv_project', 'kit.uv.pack_islands', 'kit.uv.ensure_uv_layer',
  'kit.qa.world_bbox', 'kit.qa.place_on', 'kit.qa.recalc_normals_outside',
  'kit.qa.check_manifold', 'kit.qa.scene_stats',
  'kit.material.pbr_pbr_maps', 'kit.uv.uv_stats', 'kit.texture.bake_procedural_pbr',
  'kit.lookdev.frame_camera', 'kit.lookdev.setup_lighting', 'kit.lookdev.clean_world_bg',
  'kit.character.build_organic_base', 'kit.character.create_garment_shell',
  'kit.material.pbr_ceramic', 'kit.material.pbr_stone', 'kit.physics.create_cape',
  'kit.mesh_asset.normalize_external_mesh', 'kit.mesh_asset.remesh_decimate',
  'kit.mesh_asset.smart_uv_rebuild', 'kit.mesh_asset.bake_maps', 'kit.mesh_asset.project_views_bake',
  'kit.human_rig_motion.parse_smplh_npz', 'kit.human_rig_motion.build_armature_from_motion',
  'kit.human_rig_motion.align_mesh_to_rig',
  'kit.scene_spatial_ref.apply_intrinsics_to_camera', 'kit.scene_spatial_ref.build_ground_from_depth',
  'kit.scene_spatial_ref.build_anchor_proxy_boxes',
  'kit.cloth_collision.build_occluded_vertex_group', 'kit.cloth_collision.apply_mask_modifier',
  'kit.cloth_collision.transfer_weights_corrective_smooth', 'kit.cloth_collision.bvh_between_meshes',
];
// Exact Python parameter declarations, mirrored from the shipped top-level functions.
const KIT_SIGNATURES = {
  'kit.geo.lathe_profile': 'points, segments=48, *, name="Lathe", cap_ends=True,\n                  location=(0, 0, 0), collection=None',
  'kit.geo.loft_sections': 'sections, *, name="Loft", cap_ends=True,\n                  location=(0, 0, 0), collection=None',
  'kit.geo.sweep_tube': 'points, radius=0.05, bevel=4, *, name="Tube", closed=False, collection=None',
  'kit.character.humanoid_blockout': 'height=1.75, proportions=None, *, name="Humanoid", collection=None',
  'kit.uv.smart_uv_project': 'objs, angle_limit=66.0, island_margin=0.02',
  'kit.qa.world_bbox': 'obj',
  'kit.qa.place_on': 'obj, target_or_z=None, offset=0',
  'kit.lookdev.frame_camera': "targets, *, azimuth_deg=35.0, elevation_deg=22.0, fill_ratio=0.65, lens=50.0, name='LookdevCamera'",
  'kit.lookdev.setup_lighting': "targets, *, mood='studio', key_energy=None, environment_strength=0.6",
  'kit.lookdev.clean_world_bg': 'color=(0.14, 0.14, 0.16), strength=0.6',
  'kit.character.build_organic_base': "height=1.75, proportions=None, *, name='CharacterBody', collection=None,\n                       eye_offset_ratio=-.15",
  'kit.character.create_garment_shell': "body_obj, *, z_min=None, z_max=None, clearance=0.008, thickness=0.01, name='Garment'",
  'kit.physics.create_cape': 'body_obj, *, shoulder_width=None, length=None, thickness=0.006,\n                softness=0.65, mass=0.35, columns=17, rows=41,\n                settle_frames=24, max_ms=10_000, clearance=0.004,\n                name="Cape"',
  'kit.material.pbr_ceramic': 'name="Ceramic", base_color=(0.46, 0.67, 0.64), roughness=0.2,\n                *, glaze=0.85, glaze_scale=7.0, micro_detail=0.12',
  'kit.material.pbr_stone': 'name="Stone", base_color=(0.32, 0.30, 0.26), roughness=0.78,\n              *, weathering=0.55, pore_scale=95.0, bump_strength=0.35',
  'kit.mesh_asset.normalize_external_mesh': 'objs, *, target_height_m=None, up_axis="Y", forward_axis="-Y", recalc_normals=True, merge_doubles=1e-5, drop_loose=True',
  'kit.mesh_asset.remesh_decimate': 'obj, *, target_faces=None, voxel_size=None, method="DECIMATE", preserve_uv=False',
  'kit.mesh_asset.smart_uv_rebuild': 'obj, *, angle_limit=66.0, island_margin=0.02, uv_name="UVMap"',
  'kit.mesh_asset.bake_maps': 'high_objs, low_obj, *, channels=("BASE_COLOR", "NORMAL", "ROUGHNESS", "AO"), size=1024, samples=16, margin_px=8',
  'kit.mesh_asset.project_views_bake': 'obj, views, *, size=1024, blend_mode="FRONT_FIRST", camera_gap_m=2.0',
  'kit.human_rig_motion.parse_smplh_npz': 'path, *, model="smplh"',
  'kit.human_rig_motion.build_armature_from_motion': 'motion, *, fps=30, name="MotionRig", bone_scale=1.0, collection=None',
  'kit.human_rig_motion.align_mesh_to_rig': 'mesh_objs, armature_obj, *, bind=True, height_normalize=True, clearance=0.002',
  'kit.scene_spatial_ref.apply_intrinsics_to_camera': 'intrinsics_norm, *, width=None, height=None, camera=None, position=None, rotation=None, scale_factor=1.0, name="SpatialRefCamera"',
  'kit.scene_spatial_ref.build_ground_from_depth': 'depth, *, intrinsics_norm, scale_factor=1.0, patch_size=16, name="GroundPlane"',
  'kit.scene_spatial_ref.build_anchor_proxy_boxes': 'anchors, *, scale_factor=1.0, collection=None, prefix="Anchor"',
  'kit.cloth_collision.build_occluded_vertex_group': 'body_obj, garment_obj, *, name="Occluded", offset_m=0.002',
  'kit.cloth_collision.apply_mask_modifier': 'body_obj, group_name="Occluded", *, invert=True',
  'kit.cloth_collision.transfer_weights_corrective_smooth': 'garment_obj, body_obj, *, transfer_data_type="VGROUP_WEIGHTS", smooth_factor=0.5, smooth_repeat=3',
  'kit.cloth_collision.bvh_between_meshes': 'mesh_a, mesh_b, *, frames=None, tolerance_mm=0.0, use_evaluated=True',
};

// Read the frozen inspect.signature strings rather than maintaining a second V8 inventory.
// Fail closed below if the authority's structure changes or a function is omitted here.
const KIT_FROZEN_V8 = {};
const v8Contract = readFileSync(join(KIT_ROOT, 'tests/test_kit_contract_v8.py'), 'utf8');
for (const [, module, functions] of v8Contract.matchAll(/^    "(\w+)": \{\r?\n([\s\S]*?)^    \},/gm)) {
  for (const [, fn, signature] of functions.matchAll(/^        "(\w+)": "(\(.+\))",\r?$/gm)) {
    KIT_FROZEN_V8[`kit.${module}.${fn}`] = signature;
  }
}

function kitReferenceErrors(text) {
  return [...text.matchAll(/\bkit\.(\w+)\.(\w+)/g)]
    .filter(([, module, fn]) => !KIT_FUNCTIONS[module]?.includes(fn))
    .map(([reference]) => reference);
}

function splitTopLevelArguments(text) {
  const parts = [];
  let start = 0;
  let depth = 0;
  let quote = '';
  let escaped = false;
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (quote) {
      if (escaped) escaped = false;
      else if (char === '\\') escaped = true;
      else if (char === quote) quote = '';
      continue;
    }
    if (char === "'" || char === '"') quote = char;
    else if ('([{'.includes(char)) depth += 1;
    else if (')]}'.includes(char)) depth -= 1;
    else if (char === ',' && depth === 0) {
      parts.push(text.slice(start, index).trim());
      start = index + 1;
    }
  }
  const last = text.slice(start).trim();
  if (last) parts.push(last);
  return parts;
}

function signatureParameters(signature) {
  let keywordOnly = false;
  return splitTopLevelArguments(signature).flatMap((part) => {
    if (part === '*') { keywordOnly = true; return []; }
    if (part === '/') return [];
    if (part.startsWith('**')) return [];
    if (part.startsWith('*')) { keywordOnly = true; return []; }
    const equals = part.indexOf('=');
    return [{ name: (equals < 0 ? part : part.slice(0, equals)).trim(), required: equals < 0, keywordOnly }];
  });
}

function kitCallMatches(signature, args) {
  const parameters = signatureParameters(signature);
  const byName = new Map(parameters.map((parameter) => [parameter.name, parameter]));
  const positional = parameters.filter((parameter) => !parameter.keywordOnly);
  const provided = new Set();
  let position = 0;
  let sawKeyword = false;
  for (const argument of splitTopLevelArguments(args)) {
    // Recipes must show concrete expressions; dynamic argument expansion cannot be checked here.
    if (!argument || argument === '...' || argument.startsWith('*')) return false;
    const keyword = /^([A-Za-z_]\w*)\s*=(?!=)/.exec(argument);
    if (keyword) {
      if (!argument.slice(keyword[0].length).trim()) return false;
      sawKeyword = true;
      const parameter = byName.get(keyword[1]);
      if (!parameter || provided.has(parameter.name)) return false;
      provided.add(parameter.name);
    } else {
      if (sawKeyword || !positional[position]) return false;
      provided.add(positional[position].name);
      position += 1;
    }
  }
  return parameters.every((parameter) => !parameter.required || provided.has(parameter.name));
}

function kitCalls(text) {
  const calls = [];
  for (const match of text.matchAll(/\b(kit\.\w+\.\w+)\(/g)) {
    const open = match.index + match[0].length - 1;
    let depth = 0;
    let quote = '';
    let escaped = false;
    for (let index = open; index < text.length; index += 1) {
      const char = text[index];
      if (quote) {
        if (escaped) escaped = false;
        else if (char === '\\') escaped = true;
        else if (char === quote) quote = '';
        continue;
      }
      if (char === "'" || char === '"') quote = char;
      else if (char === '(') depth += 1;
      else if (char === ')' && --depth === 0) {
        calls.push([match[1], text.slice(open + 1, index)]);
        break;
      }
    }
  }
  return calls;
}

test('manual kit function references close over the public API and preserve documented signatures', () => {
  const seen = new Set();
  const signatureSeen = new Set();
  for (const entry of catalog.entries) {
    const text = readFileSync(join(resourceBase, entry.path), 'utf8');
    const invalidReferences = kitReferenceErrors(text);
    const diagnostics = invalidReferences.map((reference) => {
      const line = text.slice(0, text.indexOf(reference)).split('\n').length;
      return `${entry.path}:${line}: unknown kit reference ${reference}`;
    });
    assert.deepEqual(invalidReferences, [], diagnostics.join('\n') || entry.path);
    for (const [reference] of text.matchAll(/\bkit\.\w+\.\w+/g)) seen.add(reference);
    for (const [reference, args] of kitCalls(text)) {
      if (!Object.hasOwn(KIT_SIGNATURES, reference)) continue;
      assert.ok(kitCallMatches(KIT_SIGNATURES[reference], args), `${entry.path}: invalid arguments for ${reference}(${args})`);
      signatureSeen.add(reference);
    }
  }
  for (const reference of KIT_MUST_DOCUMENT) assert.ok(seen.has(reference), `manual kit recipes must document ${reference}`);
  assert.ok([...seen].every((reference) => { const [, module, fn] = reference.split('.'); return KIT_FUNCTIONS[module]?.includes(fn); }), 'documented kit recipes must exist in the shipped kit');
  for (const [reference, signature] of Object.entries(KIT_SIGNATURES)) {
    const [, module, fn] = reference.split('.');
    assert.ok(KIT_IMPLEMENTED[module]?.includes(fn), `${reference} must exist in the shipped kit`);
    assert.equal(KIT_IMPLEMENTED_SIGNATURES[module]?.[fn], signature, `${reference} signature must match the shipped kit exactly`);
  }
  assert.deepEqual([...signatureSeen].sort(), Object.keys(KIT_SIGNATURES).sort());
  assert.deepEqual(kitReferenceErrors('kit.geo.lathe_profiles kit.io.load'), ['kit.geo.lathe_profiles', 'kit.io.load']);
  assert.equal(kitCallMatches(KIT_SIGNATURES['kit.lookdev.frame_camera'], 'targets, fill_ratio=chosen_fill'), true);
  assert.equal(kitCallMatches(KIT_SIGNATURES['kit.lookdev.frame_camera'], 'targets, mood="studio"'), false);
});

test('V8 frozen inventory covers all 15 continuation interfaces without omissions', () => {
  const references = Object.keys(KIT_FROZEN_V8).sort();
  assert.equal(references.length, 15, 'frozen V8 contract must yield all 15 interfaces');
  const modules = ['mesh_asset', 'human_rig_motion', 'scene_spatial_ref', 'cloth_collision'];
  const exported = modules.flatMap((module) => {
    const source = readFileSync(join(KIT_ROOT, `${module}.py`), 'utf8');
    const declaration = /^__all__\s*=\s*\[([\s\S]*?)\]/m.exec(source);
    assert.ok(declaration, `${module} must declare its frozen public exports`);
    return [...declaration[1].matchAll(/["']([a-z]\w*)["']/g)].map(([, fn]) => {
      assert.ok(KIT_IMPLEMENTED[module]?.includes(fn), `${module}.${fn} export must be implemented`);
      return `kit.${module}.${fn}`;
    });
  }).sort();
  assert.deepEqual(references, exported, 'every public V8 export must be covered by the frozen contract');
  for (const reference of references) {
    assert.equal(KIT_MUST_DOCUMENT.filter((item) => item === reference).length, 1, `${reference} must be mandatory exactly once`);
    assert.ok(Object.hasOwn(KIT_SIGNATURES, reference), `${reference} must have an exact source signature guard`);
  }
});

for (const [reference, signature] of Object.entries(KIT_FROZEN_V8)) {
  test(`V8 mandatory manual call and frozen signature: ${reference}`, () => {
    const entry = catalog.entries.find((item) => item.id === 'model-editing');
    assert.ok(entry, 'model-editing must remain a catalog-scanned resource');
    const text = readFileSync(join(resourceBase, entry.path), 'utf8');
    const fn = reference.split('.').at(-1);
    const line = text.slice(0, text.indexOf(`${fn}${signature}`)).split('\n').length;
    const location = `${entry.path}:${line}`;
    assert.ok(text.includes(`${fn}${signature}`), `${location}: frozen declaration missing for ${reference}${signature}`);
    const calls = kitCalls(text).filter(([called]) => called === reference);
    assert.ok(calls.length > 0, `${location}: missing required reference ${reference} in a concrete call`);
    for (const [, args] of calls) {
      assert.ok(kitCallMatches(KIT_SIGNATURES[reference], args), `${location}: invalid arguments for ${reference}(${args})`);
    }
  });
}

test('character workflow preserves eye anchors and recommended globe radius', () => {
  const character = readFileSync(join(resourceBase, 'workflows/character.md'), 'utf8');
  for (const marker of ['eye.L', 'eye.R', 'kit.eye_radius']) {
    assert.ok(character.includes(marker), `character workflow must document ${marker}`);
  }
});

test('cape recipe preserves the free-hanging API and upper-edge collision warning', () => {
  const relativePath = 'references/lookdev-and-garment.md';
  const location = `skills/blender-director/${relativePath}`;
  const garment = readFileSync(join(resourceBase, relativePath), 'utf8');
  const defaultRows = /\brows=(\d+)/.exec(KIT_SIGNATURES['kit.physics.create_cape'])?.[1];
  assert.equal(defaultRows, '41', 'cape safety contract must retain the shipped rows default');
  const markers = [
    '自由垂坠件（披风）', 'kit.physics.create_cape', 'create_garment_shell', '贴身衣壳',
    '半宽', 'PIN_Collar', 'kit.simulation_truncated', 'use_even_offset=False',
    '1 / 0.75 / 0.5 / 0.25', '三行额外未 pin', `默认 ${defaultRows} 行`, `rows=${defaultRows}`,
    `rows=cape_spec.get('rows', ${defaultRows})`, '尚未在真机验证',
    '横向卷边', '中央暗缝', '真实 BVH 相交', '自行建模', '布料模拟', 'signed distance',
    '顶点 signed distance 全正不能排除面相交',
    '不能把增加 `clearance`、改锚到颈部或缩窄披风当作已验证的修复',
  ];
  const assertSafety = (text) => {
    const start = text.indexOf('## 自由垂坠件（披风）');
    const end = text.indexOf('\n## ', start + 1);
    const cape = text.slice(start, end < 0 ? undefined : end);
    for (const marker of markers) {
      assert.ok(cape.includes(marker), `${location}: cape recipe must document ${marker}`);
    }
    assert.doesNotMatch(cape, /12 对 BVH 相交|78–92mm|当前无参数可消除/,
      `${location}: obsolete cape outcomes must not replace current validation boundaries`);
  };
  assertSafety(garment);
  for (const marker of markers) {
    assert.throws(() => assertSafety(garment.replaceAll(marker, '')),
      { message: `${location}: cape recipe must document ${marker}` },
      `removing cape safety marker must be rejected: ${marker}`);
  }
  for (const stale of ['12 对 BVH 相交', '78–92mm', '当前无参数可消除']) {
    assert.throws(() => assertSafety(garment.replace('### 上缘折痕与交付边界', `### 上缘折痕与交付边界\n${stale}`)),
      { message: `${location}: obsolete cape outcomes must not replace current validation boundaries` },
      `reintroducing obsolete cape outcome must be rejected: ${stale}`);
  }
  const calls = kitCalls(garment).filter(([reference]) => reference === 'kit.physics.create_cape');
  assert.ok(calls.length > 0, 'cape recipe must include a concrete create_cape call');
  for (const [reference, args] of calls) assert.ok(kitCallMatches(KIT_SIGNATURES[reference], args), 'cape recipe must match the shipped signature');
});

test('kit examples accept variables, nested expressions and multiline calls without weakening argument contracts', () => {
  const valid = [
    ['kit.geo.lathe_profile', 'profile_points, segments=radial_segments, name="Cup"'],
    ['kit.qa.place_on', 'hero, support_surface, offset=surface_gap'],
    ['kit.lookdev.frame_camera', 'targets, fill_ratio=brief.get("fill_ratio", 0.65)'],
    ['kit.lookdev.clean_world_bg', 'color=(0.14, 0.14, 0.16), strength=world_strength'],
    ['kit.character.build_organic_base', 'height=brief["height_m"], proportions={"heads": 7.5}'],
    ['kit.character.create_garment_shell', 'body, z_min=lower, z_max=upper, clearance=gap, thickness=wall'],
    ['kit.material.pbr_ceramic', 'base_color=ceramic_color, glaze=glaze_amount'],
    ['kit.material.pbr_stone', 'base_color=stone_color, weathering=weathering_amount'],
  ];
  for (const [reference, args] of valid) assert.equal(kitCallMatches(KIT_SIGNATURES[reference], args), true, reference);
  const snippet = 'camera = kit.lookdev.frame_camera(\n  targets, fill_ratio=brief.get("fill_ratio", 0.65))';
  assert.deepEqual(kitCalls(snippet), [['kit.lookdev.frame_camera', '\n  targets, fill_ratio=brief.get("fill_ratio", 0.65)']]);
  for (const args of ['', 'targets, 35.0', 'targets, mood="studio"', 'targets, targets=again', 'targets, fill_ratio=0.65, fill_ratio=0.7', 'fill_ratio=0.65, targets', 'targets, fill_ratio=', '...', '*targets']) {
    assert.equal(kitCallMatches(KIT_SIGNATURES['kit.lookdev.frame_camera'], args), false, args);
  }
});

test('V7 recipes are implemented APIs and typo references remain rejected with plausible arguments', () => {
  const additions = [
    'kit.lookdev.frame_camera', 'kit.lookdev.setup_lighting', 'kit.lookdev.clean_world_bg',
    'kit.character.build_organic_base', 'kit.character.create_garment_shell',
    'kit.material.pbr_ceramic', 'kit.material.pbr_stone',
  ];
  for (const reference of additions) {
    const [, module, fn] = reference.split('.');
    assert.ok(KIT_MUST_DOCUMENT.includes(reference), reference);
    assert.ok(KIT_IMPLEMENTED[module]?.includes(fn), reference);
  }
  const bad = additions.map((reference) => `${reference}_missing`);
  assert.deepEqual(kitReferenceErrors(bad.map((reference) => `${reference}(targets, fill_ratio=0.65)`).join('\n')), bad);
});

const TOOL_FIELD_VALUES = {
  'blender_control.action': ['status', 'pause', 'resume', 'checkpoint', 'rollback', 'acquire', 'renew', 'release'],
  'blender_project.action': ['list', 'status', 'new', 'open', 'save', 'saveAs', 'reload', 'close', 'import', 'export', 'loadAsset'],
  'blender_project.assetKind': ['image', 'hdri'],
  'blender_view.action': ['get', 'set', 'focus', 'preset', 'restore'],
  'blender_capture.source': ['live', 'inspection_sheet', 'render', 'agentView', 'humanView'],
  'blender_scene_query.kind': ['scene', 'hierarchy', 'object', 'mesh', 'material', 'modifier', 'uv', 'rig', 'full', 'nodes', 'animation', 'physics'],
  'blender_verify.kind': ['exists', 'transform', 'dimension', 'material', 'relation', 'pixel', 'dimensions', 'grounded', 'contact', 'clearance', 'no_overlap', 'topology', 'rig', 'animation', 'assembly', 'reference_diff'],
  'blender_reference_analyze.profile': ['basic', 'whitebox_v2', 'spatial', 'multiview'],
};

test('manual explicit tool action, capture source and query kind references are valid', () => {
  let references = 0;
  for (const entry of catalog.entries) {
    const text = readFileSync(join(resourceBase, entry.path), 'utf8');
    for (const [, field, value] of text.matchAll(/\b(blender_\w+\.(?:action|source|kind))\s*=\s*([A-Za-z_]+)/g)) {
      assert.ok(TOOL_FIELD_VALUES[field]?.includes(value), `${entry.path}: ${field}=${value}`);
      references += 1;
    }
    for (const [, field, values] of text.matchAll(/^\| (blender_\w+\.(?:action|source|kind)) \| ([^|]+) \|$/gm)) {
      for (const [value] of values.matchAll(/[A-Za-z_]\w*/g)) {
        assert.ok(TOOL_FIELD_VALUES[field]?.includes(value), `${entry.path}: ${field}=${value}`);
        references += 1;
      }
    }
  }
  assert.ok(references > 0, 'the manuals must actually demonstrate tool use');
});

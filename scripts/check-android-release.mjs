import { readFileSync, readdirSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
let failed = false;
const run = (args) => {
  const result = spawnSync(process.execPath, args, { cwd: root, stdio: 'inherit' });
  if (result.status !== 0) failed = true;
};

run(['scripts/build-client.mjs', '--check']);
const bundle = readFileSync(path.join(root, 'dist/client.js'), 'utf8');
const metadata = JSON.parse(readFileSync(path.join(root, 'dist/client-build.json'), 'utf8'));
if (!/^[0-9a-f]{12}$/.test(metadata.buildId || '')) {
  console.error('invalid dist/client-build.json buildId');
  failed = true;
}
if (!bundle.includes(`DSH_UI_TESTING_CLIENT_BUILD = '${metadata.buildId}'`)) {
  console.error('client bundle build stamp does not match dist/client-build.json');
  failed = true;
}
if (bundle.includes('__DSH_UI_TESTING_CLIENT_BUILD__')) {
  console.error('client bundle still contains the build placeholder');
  failed = true;
}
if (!bundle.includes('utb-client-build-stale') || !bundle.includes('标注同步失败：')) {
  console.error('client bundle lacks stale-build or annotation-error UI');
  failed = true;
}

const contractDir = path.join(root, 'tests/contracts');
const tests = [
  ...readdirSync(contractDir).filter(name => /^android-.*\.test\.mjs$/.test(name)).sort()
    .map(name => path.join('tests/contracts', name)),
  'tests/contracts/panel-annotation-selection.test.mjs',
  'tests/contracts/tool-disclosure.test.mjs',
  'tests/image-tool-cards.test.mjs',
];
run(['--test', '--test-isolation=none', ...tests]);
if (failed) {
  console.error('android release check failed');
  process.exit(1);
}
console.log(`android release check passed (client ${metadata.buildId})`);

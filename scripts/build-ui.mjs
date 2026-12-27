import {createRequire} from 'node:module';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import fs from 'node:fs';
import os from 'node:os';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const checkOnly = process.argv.includes('--check');
if (process.argv.slice(2).some(argument => argument !== '--check')) {
  throw new Error('Supported argument: --check (compile and compare without modifying web/app).');
}
let compilerRoot;
try { compilerRoot = path.dirname(require.resolve('typescript/package.json')); }
catch {
  if (process.env.PSKB_TYPESCRIPT_PATH) compilerRoot = path.resolve(process.env.PSKB_TYPESCRIPT_PATH);
  else throw new Error('Run npm ci before building.');
}
const requiredVersion = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8')).devDependencies.typescript;
const observedVersion = JSON.parse(fs.readFileSync(path.join(compilerRoot, 'package.json'), 'utf8')).version;
if (observedVersion !== requiredVersion) throw new Error(`TypeScript ${requiredVersion} is required; found ${observedVersion}.`);

function filesIn(directory, relative = '') {
  return fs.readdirSync(path.join(directory, relative), {withFileTypes: true}).flatMap(entry => {
    const child = path.join(relative, entry.name);
    if (entry.isSymbolicLink()) throw new Error('UI build inputs must not contain symbolic links.');
    return entry.isDirectory() ? filesIn(directory, child) : [child];
  }).sort();
}

const staged = checkOnly ? fs.mkdtempSync(path.join(os.tmpdir(), 'pskb-ui-check-')) : null;
try {
  const args = [path.join(compilerRoot, 'bin/tsc'), '--project', path.join(root, 'tsconfig.json')];
  if (staged) args.push('--outDir', staged);
  const result = spawnSync(process.execPath, args, {stdio: 'inherit', cwd: root});
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`TypeScript compilation failed (exit ${result.status}).`);
  const output = path.join(root, 'web/app');
  if (staged) {
    const expected = filesIn(staged);
    const actual = filesIn(output);
    const changed = [...new Set([...expected, ...actual])].filter(file =>
      !expected.includes(file) || !actual.includes(file) ||
      !fs.readFileSync(path.join(staged, file)).equals(fs.readFileSync(path.join(output, file))));
    if (changed.length) throw new Error(`Precompiled UI differs from source: ${changed.join(', ')}. Run npm run build, review the diff, then retest.`);
    console.log('Precompiled UI matches the pinned TypeScript build; no source files changed.');
  } else {
    if (!fs.existsSync(path.join(output, 'main.js'))) throw new Error('UI entry point was not built.');
    console.log('Production ESM UI built. All runtime modules are local; no CDN is required.');
  }
} finally {
  if (staged) fs.rmSync(staged, {recursive: true, force: true});
}

import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {execFileSync} from 'node:child_process';
const root = path.resolve(import.meta.dirname, '..');
const errors = [];
const excluded = new Set(['.git','.venv','.build-tools','.nw','node_modules','target','build','__pycache__','.pytest_cache','.coverage','evidence']);
function inspect(directory) {
  for (const entry of fs.readdirSync(directory, {withFileTypes:true})) {
    if (excluded.has(entry.name)) continue;
    const filename = path.join(directory,entry.name);
    // Photoshoot workspaces contain disposable lock/data files, not source inputs.
    if(filename === path.join(root,'.photoshoot','runtime')) continue;
    if(entry.isDirectory()) { if(filename !== path.join(root,'web','vendor') && filename !== path.join(root,'web','app') && filename !== path.join(root,'src-tauri','gen','schemas')) inspect(filename); continue; }
    if(!/\.(py|tsx?|mjs|cjs|json|toml|md|rs|ps1|css|html|txt|lock|cmd)$/.test(filename)) continue;
    const value = fs.readFileSync(filename,'utf8');
    if(!value.endsWith('\n')) errors.push(`${filename}: missing final newline`);
    if(/^\s*(<{7}|={7}|>{7})/m.test(value)) errors.push(`${filename}: conflict marker`);
    if(/[\t ]+$/m.test(value)) errors.push(`${filename}: trailing whitespace`);
    if(filename.endsWith('.json')) {try {JSON.parse(value);}catch {errors.push(`${filename}: invalid JSON`);}}
  }
}
inspect(root);
const lock = JSON.parse(fs.readFileSync(path.join(root,'web/vendor/vendor-lock.json'),'utf8'));
const observed = crypto.createHash('sha256').update(fs.readFileSync(path.join(root,'web/vendor/react-runtime.js'))).digest('hex');
if(observed !== lock.runtimeSha256) errors.push('Vendored runtime integrity check failed');
if(errors.length) { console.error(errors.join('\n'));process.exit(1); }
const localPython=path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
execFileSync(fs.existsSync(localPython)?localPython:'python',[path.join(root,'scripts/check-python.py')],{cwd:root,stdio:'inherit'});
console.log('Source structure, whitespace, JSON, Python AST, and vendored-runtime integrity checks passed.');

/* Test-only CommonJS bundling. Production continues to use local ESM files. */
const fs = require('node:fs'); const path = require('node:path');
const ts = require(process.env.PSKB_TYPESCRIPT_PATH || 'typescript');
const root = path.resolve(__dirname,'..'); const modules=[];
function walk(folder) { for(const name of fs.readdirSync(folder)) {const p=path.join(folder,name);if(fs.statSync(p).isDirectory())walk(p);else if(/\.tsx?$/.test(name)){
 let source=fs.readFileSync(p,'utf8');
 if(name==='api.ts')source=source.replace('return `/api/projects/${encodeURIComponent(project)}/media/${encodeURIComponent(hash)}`;', 'return window.__mediaBank[project + "/" + hash] || "";');
 const code=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.React}}).outputText;
 modules.push(JSON.stringify(path.relative(path.join(root,'ui'),p).replace(/\.tsx?$/,'.js').replaceAll('\\','/'))+':function(require,module,exports){\n'+code+'\n}');
}}}
walk(path.join(root,'ui'));
const bundle=`(function(){const modules={${modules.join(',\n')}};const cache={};function load(id){if(cache[id])return cache[id].exports;const module=cache[id]={exports:{}};modules[id](request=>{const parts=id.split('/');parts.pop();for(const p of request.split('/')){if(p==='..')parts.pop();else if(p!=='.')parts.push(p);}return load(parts.join('/'));},module,module.exports);return module.exports;}load('main.js');})();`;
fs.writeFileSync(process.argv[2] || '/tmp/sketchbook-browser-harness.js',bundle);

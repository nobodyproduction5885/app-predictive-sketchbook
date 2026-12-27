"""Normalize repository text whitespace; preserve all comments and semantics."""
from pathlib import Path
root=Path(__file__).resolve().parents[1]
for path in root.rglob('*'):
    if any(part in {'.git','.venv','.build-tools','.nw','node_modules','target','build','__pycache__','.pytest_cache','evidence','vendor','app'} for part in path.relative_to(root).parts):
        continue
    if path.is_file() and path.suffix in {'.py','.ts','.tsx','.mjs','.cjs','.json','.toml','.md','.rs','.ps1','.css','.html','.txt','.lock','.cmd'}:
        text=path.read_text(encoding='utf-8')
        path.write_text('\n'.join(line.rstrip() for line in text.splitlines()).rstrip()+'\n',encoding='utf-8')

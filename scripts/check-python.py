"""Dependency-free structural lint. It does not claim to replace Ruff or a type checker."""
import ast
from pathlib import Path

root = Path(__file__).resolve().parents[1]
errors = []
for folder in ('sketchbook', 'tests', 'scripts'):
    for path in (root / folder).glob('*.py'):
        source = path.read_text(encoding='utf-8')
        tree = ast.parse(source, filename=str(path))
        compile(tree, str(path), 'exec')
        if folder == 'sketchbook':
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name) and node.func.id in {'eval', 'exec'}:
                        errors.append(f'{path.name}:{node.lineno}: dynamic code execution is prohibited')
                    if any(item.arg == 'shell' and isinstance(item.value, ast.Constant) and item.value.value is True for item in node.keywords):
                        errors.append(f'{path.name}:{node.lineno}: shell=True is prohibited')
if errors:
    raise SystemExit('\n'.join(errors))
print('Python source parses; runtime code contains no eval, exec, or shell=True calls.')

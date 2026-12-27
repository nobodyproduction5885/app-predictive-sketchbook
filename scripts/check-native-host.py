"""Inspect the built PyInstaller archive, not the development environment."""
import argparse
from pathlib import Path
import zipfile


FORBIDDEN = (
    'pytest', '_pytest', 'coverage', 'iniconfig', 'pluggy', 'pygments',
    'anyio.pytest_plugin', 'httpx._main',
)


def bundled_modules(executable: Path) -> set[str]:
    # PyInstaller is a pinned build dependency, not needed for source validation.
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(executable))
    modules = set()
    for name, entry in archive.toc.items():
        if entry[-1] == 'z':
            modules.update(archive.open_embedded_archive(name).toc)
        elif entry[-1] in {'s', 'm', 'M'}:
            modules.add(name)
    if 'sketchbook.api' not in modules:
        raise ValueError('Expected Sketchbook host modules are missing from the archive')
    # Also inspect loose modules and zip archives in the onedir payload.
    internal = executable.parent / '_internal'
    for path in internal.rglob('*'):
        if path.suffix.lower() in {'.py', '.pyc', '.pyd'}:
            parts = list(path.relative_to(internal).parts)
            parts[-1] = parts[-1].split('.')[0]
            modules.add('.'.join(parts))
        elif path.suffix.lower() == '.zip':
            with zipfile.ZipFile(path) as zipped:
                modules.update(name.rsplit('.', 1)[0].replace('/', '.') for name in zipped.namelist())
    return modules


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    args = parser.parse_args()
    modules = bundled_modules(args.executable)
    forbidden = sorted(name for name in modules
                       if any(name == prefix or name.startswith(prefix + '.') for prefix in FORBIDDEN))
    if forbidden:
        raise SystemExit(f'{len(forbidden)} development-only modules in native host: '
                         + ', '.join(forbidden[:10]))
    print(f'Native host module check passed ({len(modules)} modules; no test helpers or HTTPX CLI).')


if __name__ == '__main__':
    main()

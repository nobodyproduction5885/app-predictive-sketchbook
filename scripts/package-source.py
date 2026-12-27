"""Build one source ZIP, excluding dependencies, runtime state, and private data."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {'.git', '.venv', '.build-tools', '.nw', 'node_modules', '__pycache__', '.pytest_cache', 'target', 'build', 'dist', 'htmlcov', '.mypy_cache', '.ruff_cache'}


def source_files():
    for path in sorted(ROOT.rglob('*')):
        relative = path.relative_to(ROOT)
        if any(part in EXCLUDED for part in relative.parts) or not path.is_file():
            continue
        if relative.parts[:2] == ('.photoshoot', 'runtime'):
            continue
        if path.is_symlink():
            raise ValueError(f'Symlinks are not source package inputs: {relative}')
        if path.name in {'.coverage', 'FILE_MANIFEST.json', 'tauri.bundle.json'} or path.name.startswith('.env'):
            continue
        if path.suffix.lower() in {'.pyc', '.log', '.tmp', '.dpapi', '.sqlite', '.pskb', '.ttf', '.otf', '.woff', '.woff2'}:
            continue
        if path.suffix.lower() in {'.zip', '.sketchasset'} and not (relative.parts[0] == 'examples' and path.suffix == '.sketchasset'):
            continue
        yield path, relative.as_posix()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.is_relative_to(ROOT):
        raise SystemExit('Write the ZIP outside the source directory.')
    entries = {}
    hashes = {}
    for path, relative in source_files():
        data = path.read_bytes()
        entries[relative] = data
        hashes[relative] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
    manifest = {'schema': 'source-file-manifest/v1', 'files': hashes, 'note': 'This manifest excludes itself to avoid circular hashing.'}
    entries['FILE_MANIFEST.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for relative, data in sorted(entries.items()):
            item = zipfile.ZipInfo(ROOT.name + '/' + relative, date_time=(2026, 9, 23, 0, 0, 0))
            item.external_attr = 0o100644 << 16
            item.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(item, data)
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        for relative, specification in hashes.items():
            data = archive.read(ROOT.name + '/' + relative)
            assert len(data) == specification['bytes']
            assert hashlib.sha256(data).hexdigest() == specification['sha256']
    checksum = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(output.suffix + '.sha256').write_text(checksum + '  ' + output.name + '\n')
    print(json.dumps({'archive': str(output), 'files': len(entries), 'bytes': output.stat().st_size, 'sha256': checksum, 'integrity': 'verified'}, indent=2))


if __name__ == '__main__':
    main()

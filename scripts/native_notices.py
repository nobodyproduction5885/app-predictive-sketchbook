"""Generate and verify notices from the actual Windows host and locked build inputs.

This is a build tool, not an application runtime dependency. Supplemental upstream
materials are reviewed, version-bound inputs in notices/native-inputs.json.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import html
from html.parser import HTMLParser
import importlib.metadata as metadata
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tomllib


ROOT = Path(__file__).resolve().parents[1]
NOTICE_NAME = 'THIRD_PARTY_NOTICES.html'
FORMAT = 'predictive-sketchbook-native-notices/v1'
LICENSE_NAME = re.compile(r'^(licen[cs]e|copying|copyright|notice)([._-]|$)', re.I)


class NoticeError(ValueError):
    """A payload input has missing or inconsistent attribution coverage."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def normalized_name(name: str) -> str:
    return re.sub(r'[-_.]+', '-', name).lower()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise NoticeError(message)


def relative(path: Path, parent: Path) -> bool:
    return path.resolve().is_relative_to(parent.resolve())


def verify_file_set(directory: Path, expected: set[str]) -> None:
    actual = {p.relative_to(directory).as_posix() for p in directory.rglob('*') if p.is_file()
              and p.relative_to(directory).as_posix() != NOTICE_NAME}
    require(actual == expected, 'Unaccounted or missing host payload files: ' + ', '.join(sorted(actual ^ expected)))


class Inventory:
    def __init__(self):
        self.components = {}
        self.texts = {}

    def text(self, data: bytes, source: str) -> dict:
        digest = sha256(data)
        # Decode strictly: replacing undecodable copyright characters is unsafe.
        text = data.decode('utf-8-sig')
        require(bool(text.strip()), 'Empty license/notice text: ' + source)
        self.texts[digest] = {'sha256': digest, 'text': text}
        return {'sha256': digest, 'source': source}

    def component(self, identity: str, **fields) -> str:
        require(identity not in self.components, 'Duplicate component: ' + identity)
        require(bool(fields.get('licenses')), 'No notice text for ' + identity)
        self.components[identity] = {'id': identity, **fields}
        return identity

    def finish(self, **fields) -> dict:
        return {'schema': FORMAT,
                'source_license': 'No project-wide source license has been selected. '
                                  'Third-party terms do not license original application source.',
                'components': sorted(self.components.values(), key=lambda x: x['id']),
                'license_texts': sorted(self.texts.values(), key=lambda x: x['sha256']), **fields}


def supplemental(root: Path, inventory: Inventory) -> dict:
    directory = root / 'notices'
    policy = json.loads((directory / 'native-inputs.json').read_text(encoding='utf-8'))
    for key, material in policy['materials'].items():
        path = directory / material['file']
        require(relative(path, directory), 'Supplemental notice path escapes notices directory')
        data = path.read_bytes()
        require(sha256(data) == material['sha256'], 'Supplemental notice hash mismatch: ' + key)
        material['reference'] = inventory.text(data, material['source'])
    for item in policy['components']:
        fields = {k: v for k, v in item.items() if k not in {'id', 'materials'}}
        inventory.component(item['id'], licenses=[policy['materials'][key]['reference']
                                                 for key in item['materials']], **fields)
    return policy


def package_license_files(dist, vendored=False) -> list:
    result = []
    for path in dist.files or []:
        name = path.as_posix()
        if not LICENSE_NAME.match(path.name):
            continue
        if not vendored and '/_vendor/' in name:
            continue
        if path.suffix in {'.py', '.pyc'}:
            continue
        result.append(path)
    return sorted(result, key=str)


def python_inputs(inventory: Inventory):
    distributions = list(metadata.distributions())
    setuptools = metadata.distribution('setuptools')
    vendor_root = Path(setuptools.locate_file('setuptools/_vendor'))
    vendors = list(metadata.distributions(path=[str(vendor_root)]))
    owners = {}
    registry = {}
    for vendored, items in ((False, distributions), (True, vendors)):
        for dist in items:
            name, version = dist.metadata['Name'], dist.version
            identity = ('python-vendored/' if vendored else 'python/') + normalized_name(name) + '/' + version
            registry[identity] = (dist, vendored)
            for path in dist.files or []:
                owners[Path(dist.locate_file(path)).resolve()] = identity

    def include(identity):
        if identity in inventory.components:
            return identity
        dist, vendored = registry[identity]
        licenses = [inventory.text(Path(dist.locate_file(p)).read_bytes(),
                                   f'installed-wheel:{identity}/{p.as_posix()}')
                    for p in package_license_files(dist, vendored)]
        inventory.component(identity, name=dist.metadata['Name'], version=dist.version,
                            category='python-vendored' if vendored else 'python',
                            distribution='bundled', declared_license=dist.metadata.get('License-Expression')
                            or dist.metadata.get('License') or 'See supplied license text',
                            source=f'https://pypi.org/project/{dist.metadata["Name"]}/{dist.version}/',
                            licenses=licenses)
        return identity
    return owners, include


def host_inventory(root: Path, host: Path, work: Path, inventory: Inventory, policy: dict) -> dict:
    from PyInstaller.archive.readers import CArchiveReader

    spec = importlib.util.spec_from_file_location('native_host_check', root / 'scripts/check-native-host.py')
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    modules = checker.bundled_modules(host)
    require(not any(m == p or m.startswith(p + '.') for m in modules for p in checker.FORBIDDEN),
            'Development-only modules entered the native host')
    owners, include = python_inputs(inventory)
    python_root = Path(sys.base_prefix)
    cpython = 'runtime/cpython/' + '.'.join(map(str, sys.version_info[:3]))
    inventory.component(cpython, name='CPython Windows runtime and standard library',
                        version='.'.join(map(str, sys.version_info[:3])), category='runtime',
                        distribution='bundled', licenses=[inventory.text(
                            (python_root / 'LICENSE.txt').read_bytes(), 'installed-cpython:LICENSE.txt')])
    require(cpython == policy['cpython'], 'Unreviewed CPython native notice inputs')

    def owner(source: Path) -> str:
        source = source.resolve()
        if source in owners:
            return include(owners[source])
        if relative(source, python_root):
            return cpython
        if relative(source, root / 'sketchbook') or relative(source, root / 'web'):
            return 'application'
        if source in {(root / 'scripts/host_entry.py').resolve(),
                      (root / 'build/integration-identity/_sketchbook_build_identity.py').resolve(),
                      (root / 'build/integration-identity/integration-identity.json').resolve()}:
            return 'application'
        raise NoticeError('Unmapped packaged input: ' + source.name)

    analysis = ast.literal_eval((work / 'Analysis-00.toc').read_text(encoding='utf-8'))
    pure = ast.literal_eval((work / 'PYZ-00.toc').read_text(encoding='utf-8'))[1]
    collect = ast.literal_eval((work / 'COLLECT-00.toc').read_text(encoding='utf-8'))[0]
    source_modules = {}
    # TOCs are PyInstaller's actual analyzed/collected inputs, not a lockfile guess.
    for section in analysis:
        if isinstance(section, list):
            for row in section:
                if isinstance(row, tuple) and len(row) == 3 and row[2] in {'PYMODULE', 'PYSOURCE', 'PYMODULE-1', 'PYMODULE-2'}:
                    source_modules[row[0]] = Path(row[1])
    source_modules.update({name: Path(path) for name, path, kind in pure if path})
    pyinstaller = metadata.distribution('pyinstaller')
    pyinstaller_id = include('python/pyinstaller/' + pyinstaller.version)
    module_records = []
    for module in sorted(modules):
        source = source_modules.get(module)
        if source and source.is_file():
            identities = [owner(source)]
        elif module in {'pyiboot01_bootstrap', 'pyimod01_archive', 'pyimod02_importers', 'pyimod03_ctypes',
                        'pyimod04_pywin32', 'struct'}:
            identities = [cpython if module == 'struct' else pyinstaller_id]
        elif module.split('.')[0] in sys.stdlib_module_names:
            identities = [cpython]
        else:
            candidates = [p for name, p in source_modules.items()
                          if name.startswith(module + '.') and p.is_file()]
            identities = sorted({owner(p) for p in candidates})
            # Extension module names are determined by the loose-file inventory below.
            if not identities:
                candidates = [Path(path) for name, path, kind in collect
                              if kind == 'EXTENSION' and name.replace('\\', '/').split('.')[0].replace('/', '.') == module]
                identities = sorted({owner(p) for p in candidates})
        require(bool(identities), 'Unmapped packaged module: ' + module)
        module_records.append({'name': module, 'components': identities})

    archive = CArchiveReader(str(host))
    pyz = next(archive.open_embedded_archive(name) for name, entry in archive.toc.items() if entry[-1] == 'z')
    require(set(pyz.toc) <= set(source_modules), 'Embedded modules absent from build provenance')
    require('_sketchbook_build_identity' in pyz.toc, 'Application identity binding missing')

    files = []
    for name, original, kind in collect:
        name = name.replace('\\', '/')
        destination = name if kind == 'EXECUTABLE' else '_internal/' + name
        path, source = host.parent / destination, Path(original)
        require(path.is_file() and source.is_file(), 'Missing packaged input: ' + destination)
        data = path.read_bytes()
        require(data == source.read_bytes(), 'Payload differs from collected input: ' + destination)
        if kind == 'EXECUTABLE':
            identity = 'application'
        elif name == 'base_library.zip':
            identity = cpython
        elif name.lower().startswith('api-ms-') or name.lower() == 'ucrtbase.dll':
            identity = policy['microsoft_ucrt']
        elif name.lower().startswith('vcruntime'):
            identity = policy['microsoft_vc']
        elif name == 'web/vendor/react-runtime.js':
            identity = 'frontend/react-runtime'
            lock = json.loads((root / 'web/vendor/vendor-lock.json').read_text(encoding='utf-8'))
            require(sha256(data) == lock['runtimeSha256'], 'React runtime hash mismatch')
        else:
            identity = owner(source)
        require(identity == 'application' or identity in inventory.components, 'Missing file notice: ' + destination)
        files.append({'path': destination, 'sha256': sha256(data), 'bytes': len(data), 'component': identity})
    expected = {item['path'] for item in files}
    verify_file_set(host.parent, expected)
    for name, digest in policy['native_binary_hashes'].items():
        require(sha256((host.parent / name).read_bytes()) == digest, 'Unreviewed native binary: ' + name)
    return {'files': sorted(files, key=lambda x: x['path']), 'modules': module_records,
            'pyinstaller_version': pyinstaller.version}


def cargo_inventory(root: Path, inventory: Inventory, policy: dict) -> dict:
    command = ['cargo', 'metadata', '--locked', '--manifest-path', str(root / 'src-tauri/Cargo.toml'),
               '--format-version', '1', '--filter-platform', 'x86_64-pc-windows-msvc',
               '--features', 'tauri/custom-protocol']
    result = subprocess.run(command, capture_output=True, check=True)
    graph = json.loads(result.stdout)
    packages = {p['id']: p for p in graph['packages']}
    nodes = {p['id']: p for p in graph['resolve']['nodes']}
    start = graph['resolve']['root']

    def reachable(runtime):
        found = set()
        def visit(key):
            if key in found: return
            found.add(key)
            for dep in nodes[key]['deps']:
                kinds = {d['kind'] for d in dep['dep_kinds']}
                if not (kinds & ({None} if runtime else {None, 'build'})): continue
                if runtime and any('proc-macro' in t['kind'] for t in packages[dep['pkg']]['targets']): continue
                visit(dep['pkg'])
        visit(start)
        return found
    runtime, all_inputs = reachable(True), reachable(False)
    artifact_path = root / 'build/native-notices/cargo-artifacts.jsonl'
    require(artifact_path.is_file(), 'Missing Cargo compiler-artifact inventory')
    artifacts = []
    for line in artifact_path.read_text(encoding='utf-8-sig').splitlines():
        if line.startswith('{'):
            event = json.loads(line)
            if event.get('reason') == 'compiler-artifact':
                artifacts.append(event)
    compiled = {a['package_id'] for a in artifacts}
    require(start in compiled and all(key in packages for key in compiled), 'Cargo build/metadata identity mismatch')
    require(compiled <= all_inputs, 'Compiled crate is absent from the locked Windows input graph')
    all_inputs &= compiled
    lock = tomllib.loads((root / 'src-tauri/Cargo.lock').read_text(encoding='utf-8'))
    checksums = {(p['name'], p['version']): p['checksum'] for p in lock['package'] if 'checksum' in p}
    records = []
    for key in sorted(all_inputs - {start}):
        package = packages[key]
        name, version = package['name'], package['version']
        identity = f'cargo/{name}/{version}'
        directory = Path(package['manifest_path']).parent
        checksum = checksums[name, version]
        archive_path = directory.parents[2] / 'cache' / directory.parent.name / f'{name}-{version}.crate'
        require(sha256(archive_path.read_bytes()) == checksum, 'Cargo archive differs from lock: ' + identity)
        with tarfile.open(archive_path) as archive:
            members = sorted((m for m in archive.getmembers() if m.isfile() and LICENSE_NAME.match(Path(m.name).name)),
                             key=lambda m: m.name)
            refs = [inventory.text(archive.extractfile(m).read(), f'crate:{name}/{version}/' + m.name.split('/', 1)[1])
                    for m in members]
        fallback = policy['crate_fallbacks'].get(name + '/' + version)
        if fallback:
            refs += [policy['materials'][m]['reference'] for m in fallback['materials']]
        require(bool(refs), 'Crate has no supplied notice text: ' + identity)
        inventory.component(identity, name=name, version=version, category='cargo',
                            distribution='windows-runtime-input' if key in runtime else 'build-input-only',
                            declared_license=package['license'], authors=package['authors'],
                            source=f'https://crates.io/api/v1/crates/{name}/{version}/download',
                            package_sha256=checksum, features=sorted(nodes[key]['features']), licenses=refs,
                            notes=fallback.get('notes', '') if fallback else '')
        records.append(identity)
    for check in policy['input_checks']:
        package = next((p for p in packages.values() if p['name'] == check['crate'] and p['version'] == check['version']), None)
        require(package is not None, 'Supplemental native input version changed')
        base = Path(package['manifest_path']).parent
        path = base / check['path']
        require(relative(path, base) and sha256(path.read_bytes()) == check['sha256'],
                'Supplemental native input bytes changed: ' + check['crate'])
    sysroot = Path(subprocess.check_output(['rustc', '--print', 'sysroot'], text=True).strip())
    rust_version = subprocess.check_output(['rustc', '-Vv'], text=True).strip().splitlines()
    license_root = sysroot / 'share/doc/rust'
    refs = [inventory.text((license_root / 'COPYRIGHT-library.html').read_bytes(), 'installed-rust:COPYRIGHT-library.html')]
    refs += [inventory.text(p.read_bytes(), 'installed-rust:licenses/' + p.name)
             for p in sorted((license_root / 'licenses').iterdir()) if p.is_file()]
    inventory.component('runtime/rust-standard-library', name='Rust standard library and compiler-builtins notices',
                        version=rust_version[0], category='runtime', distribution='bundled', licenses=refs,
                        notes='The toolchain supplies the standard-library copyright inventory; the compiler itself is not distributed.')
    return {'target': 'x86_64-pc-windows-msvc', 'features': ['tauri/custom-protocol'],
            'lock_sha256': sha256((root / 'src-tauri/Cargo.lock').read_bytes()),
            'runtime_graph_count': len(runtime & compiled) - 1, 'build_only_graph_count': len(all_inputs - runtime),
            'compiler_artifact_packages': len(compiled) - 1,
            'components': sorted(records), 'rustc': rust_version}


def installer_inventory(root: Path, inventory: Inventory, policy: dict) -> list:
    tools = root / 'src-tauri/target/.tauri/NSIS'
    records = []
    for name, expected in sorted(policy['nsis_files'].items()):
        path = tools / 'Plugins/x86-unicode' / ('additional' if name == 'nsis_tauri_utils.dll' else '') / name
        data = path.read_bytes()
        require(sha256(data) == expected, 'Unreviewed installer plugin: ' + name)
        records.append({'name': name, 'sha256': expected, 'bytes': len(data),
                        'component': 'installer/nsis-tauri-utils' if name == 'nsis_tauri_utils.dll' else 'installer/nsis'})
    require((tools / 'COPYING').read_bytes() == next(
        (root / 'notices' / m['file']).read_bytes() for key, m in policy['materials'].items() if key == 'nsis'),
        'NSIS license source changed')
    return records


def validate_inventory(document: dict) -> None:
    require(document['schema'] == FORMAT, 'Unsupported native notice format')
    components = {c['id']: c for c in document['components']}
    require(len(components) == len(document['components']), 'Duplicate component identity')
    texts = {t['sha256'] for t in document['license_texts']}
    for identity, component in components.items():
        require(bool(component.get('licenses')), 'Missing attribution: ' + identity)
        require(all(r['sha256'] in texts for r in component['licenses']), 'Missing license body: ' + identity)
    for item in document['host']['files']:
        require(item['component'] == 'application' or item['component'] in components,
                'Unknown payload owner: ' + item['path'])
    for item in document['host']['modules']:
        require(bool(item['components']) and all(i == 'application' or i in components for i in item['components']),
                'Unknown module owner: ' + item['name'])


class PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
    def handle_data(self, data):
        self.parts.append(data)


def render(document: dict) -> bytes:
    validate_inventory(document)
    escaped_json = canonical(document).decode('utf-8').replace('<', '\\u003c')
    output = ['<!doctype html><html lang="en"><meta charset="utf-8">',
              '<title>Predictive Sketchbook — third-party notices</title>',
              '<style>body{max-width:1000px;margin:3rem auto;padding:0 1rem;font:16px system-ui;line-height:1.5}'
              'pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px monospace}'
              'table{border-collapse:collapse}td,th{padding:.4rem;border:1px solid #ccc;text-align:left}'
              'details{margin:1rem 0}a{color:#145ca3}</style>',
              '<h1>Predictive Sketchbook: native third-party notices</h1>',
              '<p>' + html.escape(document['source_license']) + '</p>',
              '<p>This inventory covers the actual host files/modules and the locked Windows build inputs. '
              'Runtime-input graphs are conservative source-input coverage, not a claim that every function survives linking. '
              'Build-only tools are identified separately. SPDX declarations are metadata; full supplied texts follow.</p>',
              '<h2>External prerequisites — not bundled</h2>']
    for component in document['external']:
        output.append('<p><b>' + html.escape(component['name']) + '</b>: ' + html.escape(component['notes']) + '</p>')
    output.append('<h2>Components and supplied notices</h2><table><tr><th>Component</th><th>Version</th><th>Scope</th><th>Texts</th></tr>')
    for component in document['components']:
        links = ' '.join(f'<a href="#license-{r["sha256"]}">{i+1}</a>' for i, r in enumerate(component['licenses']))
        output.append('<tr>' + ''.join('<td>' + html.escape(str(component[k])) + '</td>' for k in ('name', 'version', 'distribution'))
                      + '<td>' + links + '</td></tr>')
    output.append('</table><h2>Additional attribution and source availability</h2>')
    for note in document['attributions']:
        output.append('<p>' + html.escape(note) + '</p>')
    for component in document['components']:
        if component.get('notes'):
            output.append('<p><b>' + html.escape(component['id']) + '</b>: ' + html.escape(component['notes']) + '</p>')
    output.append('<h2>License and notice texts</h2>')
    for item in document['license_texts']:
        text = item['text']
        if text.lstrip().lower().startswith(('<!doctype html', '<html')):
            parser = PlainHTML()
            parser.feed(text)
            text = ''.join(parser.parts)
        output.append('<details id="license-' + item['sha256'] + '"><summary>Text SHA-256: '
                      + item['sha256'] + '</summary><pre>' + html.escape(text) + '</pre></details>')
    output += ['<h2>Machine-readable inventory</h2><p>The embedded JSON records component identities, source locations, '
               'license text hashes and every payload file/module. No build-machine paths or timestamps are recorded.</p>',
               '<script type="application/json" id="native-notice-inventory">' + escaped_json + '</script>', '</html>\n']
    return '\n'.join(output).encode('utf-8')


def generate(root: Path, host: Path, work: Path) -> bytes:
    inventory = Inventory()
    policy = supplemental(root, inventory)
    host_data = host_inventory(root, host, work, inventory, policy)
    cargo_data = cargo_inventory(root, inventory, policy)
    installer_data = installer_inventory(root, inventory, policy)
    document = inventory.finish(host=host_data, cargo=cargo_data, external=policy['external'],
                                installer_plugins=installer_data, python_native_source=policy['pydantic_core_source'],
                                attributions=policy['attributions'],
                                notice_inputs_sha256=sha256((root / 'notices/native-inputs.json').read_bytes()))
    output = render(document)
    for private in {str(root.resolve()), str(Path.home()), str(Path(sys.base_prefix))}:
        require(private not in output.decode('utf-8'), 'Private build path in notice output')
    return output


def write_or_check(target: Path, data: bytes, check: bool) -> None:
    if check:
        require(target.is_file() and target.read_bytes() == data, 'Native notices are absent or stale')
    else:
        target.write_bytes(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', type=Path, default=ROOT / 'build/host/predictive-sketchbook-host/predictive-sketchbook-host.exe')
    parser.add_argument('--work', type=Path, default=ROOT / 'build/pyinstaller/predictive-sketchbook-host')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    try:
        data = generate(ROOT, args.host.resolve(), args.work.resolve())
        target = args.host.parent / NOTICE_NAME
        write_or_check(target, data, args.check)
        print(f'Native notices {"verified" if args.check else "generated"}: {len(data)} bytes; SHA-256 {sha256(data)}')
    except (NoticeError, OSError, UnicodeError, subprocess.CalledProcessError) as error:
        raise SystemExit('Native notice coverage failed: ' + str(error)) from None


if __name__ == '__main__':
    main()

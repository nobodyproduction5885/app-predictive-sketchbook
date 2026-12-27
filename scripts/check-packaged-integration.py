"""Exercise the frozen manifest and fail-closed behavior in a disposable host copy."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sketchbook.integration import IDENTITY_RECORD_NAME, integration_manifest, integration_schema


def check_host(executable: Path) -> None:
    expected = integration_manifest()
    with tempfile.TemporaryDirectory(prefix='sketchbook-identity-') as temporary:
        directory = Path(temporary)
        host = directory / 'host'
        shutil.copytree(executable.resolve().parent, host)
        command = [str(host / executable.name), 'integration-manifest']

        def export():
            return subprocess.run(command, cwd=directory, capture_output=True, timeout=30,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)

        first, second = export(), export()
        if first.returncode or second.returncode or first.stdout != second.stdout:
            raise RuntimeError('Packaged manifest export failed or is not repeatable')
        manifest = json.loads(first.stdout)
        Draft202012Validator(integration_schema()).validate(manifest)
        if manifest != expected:
            raise RuntimeError('Packaged manifest differs from current source bytes')
        record_path = host / '_internal/sketchbook' / IDENTITY_RECORD_NAME
        original = record_path.read_bytes()
        record_path.unlink()
        for invalid in (None, b'{', original.replace(b'sha256', b'sha257', 1)):
            if invalid is not None:
                record_path.write_bytes(invalid)
            result = export()
            if result.returncode == 0 or result.stdout or b'Packaged integration identity' not in result.stderr:
                raise RuntimeError('Invalid packaged identity did not fail closed')
    print('Packaged integration manifest: source parity, repeatability, schema, and 3 negative probes passed.')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    args = parser.parse_args()
    check_host(args.executable)


if __name__ == '__main__':
    main()

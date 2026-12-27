"""Generate minimal deterministic identity data and its frozen-host digest binding."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sketchbook.integration import IDENTITY_RECORD_NAME, _canonical, _digest, source_identity_record


def prepare_identity(output_dir: Path) -> None:
    data = _canonical(source_identity_record()) + b'\n'
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / IDENTITY_RECORD_NAME).write_bytes(data)
    # Only this digest is compiled into the host; no source bytes or paths.
    (output_dir / '_sketchbook_build_identity.py').write_bytes(
        f'IDENTITY_SHA256 = "{_digest(data)}"\n'.encode('ascii')
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'build/integration-identity')
    args = parser.parse_args()
    prepare_identity(args.output_dir)
    print('Prepared integration identity record and host digest binding.')


if __name__ == '__main__':
    main()

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PHOTOSHOOT_ROOT = (ROOT / ".photoshoot").resolve()
RUNTIME_ROOT = (PHOTOSHOOT_ROOT / "runtime").resolve()


def main() -> int:
    parser = argparse.ArgumentParser(description="Start a disposable Sketchbook target for Repo Photoshoot.")
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()

    if RUNTIME_ROOT.parent != PHOTOSHOOT_ROOT:
        raise SystemExit("Refusing to clean a Photoshoot runtime outside .photoshoot.")
    if not 1024 <= args.port <= 65535:
        raise SystemExit("Photoshoot target port must be between 1024 and 65535.")

    if RUNTIME_ROOT.exists():
        shutil.rmtree(RUNTIME_ROOT)
    RUNTIME_ROOT.mkdir(parents=True, exist_ok=False)

    command = [
        sys.executable,
        "-m",
        "sketchbook",
        "--port",
        str(args.port),
        "--data-dir",
        str(RUNTIME_ROOT),
    ]
    return subprocess.call(command, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())

from pathlib import Path
import json
import subprocess
import sys


ROOT = Path(__file__).parents[1]


def test_prepare_value_benchmark(tmp_path):
    output = tmp_path / "benchmark"
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "prepare-value-benchmark.py"), str(output)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    manifest = json.loads((output / "benchmark-manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "predictive-sketchbook-value-benchmark/v1"
    assert manifest["fixture"]["fps"] == 24
    assert manifest["fixture"]["ticks"] == [2, 2, 2, 2, 2]
    assert (output / manifest["direct_route"]["project"]).is_file()
    static = manifest["sketchbook_route"]["static"]
    flipbook = manifest["sketchbook_route"]["flipbook"]
    assert len(static["sha256"]) == 64
    assert len(flipbook["sha256"]) == 64
    assert static["readiness"]["representation"] == "static.rgba"
    assert flipbook["readiness"]["representation"] == "flipbook.rgba"
    assert flipbook["readiness"]["clips"][0]["total_ticks"] == 10
    assert "asset.publish.static" in manifest["sketchbook_route"]["operations"]
    assert "asset.publish.flipbook" in manifest["sketchbook_route"]["operations"]

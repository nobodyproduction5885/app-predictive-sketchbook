"""Prepare deterministic provider-free inputs for the Sketchbook value benchmark.

This is maintainer/development tooling, not a product runtime integration. It never
imports ai-video or accesses another repository. The generated ordinary raster
project can be consumed directly by ai-video, while the generated .sketchasset
publications exercise Sketchbook's own review/publication contracts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sketchbook.media import diagnostics, png_bytes
from sketchbook.models import AssetCreate, ProjectCreate, PublishRequest
from sketchbook.packages import assess_package, publish_asset
from sketchbook.store import ProjectStore, canonical


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def benchmark_frame(offset: int) -> bytes:
    image = Image.new("RGBA", (128, 96), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((28, 74, 100, 91), fill=(20, 30, 40, 72))
    draw.rounded_rectangle((34 + offset, 19, 94 + offset, 77), radius=20,
                           fill=(224, 218, 198, 255), outline=(42, 47, 52, 255), width=3)
    draw.ellipse((45 + offset, 32, 61 + offset, 50), fill=(250, 248, 238, 255),
                 outline=(42, 47, 52, 255), width=2)
    draw.ellipse((68 + offset, 32, 84 + offset, 50), fill=(250, 248, 238, 255),
                 outline=(42, 47, 52, 255), width=2)
    draw.ellipse((51 + offset, 38, 56 + offset, 44), fill=(42, 47, 52, 255))
    draw.ellipse((74 + offset, 38, 79 + offset, 44), fill=(42, 47, 52, 255))
    draw.polygon([(62 + offset, 51), (68 + offset, 51), (65 + offset, 57)],
                 fill=(173, 132, 77, 255))
    draw.line((48 + offset, 67, 81 + offset, 67), fill=(111, 107, 96, 180), width=2)
    return png_bytes(image)


def publication_bytes(store: ProjectStore, publication_id: str) -> bytes:
    with store.connection() as db:
        row = db.execute("SELECT archive FROM publications WHERE id=?", (publication_id,)).fetchone()
    if row is None:
        raise RuntimeError("Benchmark publication is missing.")
    return row[0]


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare provider-free Sketchbook value-benchmark inputs.")
    parser.add_argument("output", type=Path, help="New output directory; must not already exist.")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)

    source = output / "source"
    direct = output / "direct"
    sketch = output / "sketchbook"
    source.mkdir()
    (direct / "assets").mkdir(parents=True)
    sketch.mkdir()

    offsets = [0, 3, 6, 3, 0]
    frames = [benchmark_frame(offset) for offset in offsets]
    ticks = [2, 2, 2, 2, 2]
    anchor = frames[0]

    (source / "anchor.png").write_bytes(anchor)
    for index, data in enumerate(frames):
        (source / f"frame-{index:03}.png").write_bytes(data)
        (direct / "assets" / f"frame-{index:03}.png").write_bytes(data)
    (direct / "assets" / "anchor.png").write_bytes(anchor)

    direct_project = {
        "schema": "ai-video-project/v2",
        "title": "Sketchbook value benchmark — direct raster baseline",
        "canvas": {"width": 320, "height": 180, "fps": 24},
        "assets": {
            "anchor": {"type": "image", "path": "assets/anchor.png"},
            "motion": {
                "type": "sequence",
                "fps": 24,
                "frames": [
                    {"path": f"assets/frame-{index:03}.png", "ticks": tick}
                    for index, tick in enumerate(ticks)
                ],
            },
        },
        "scenes": [
            {
                "id": "static",
                "frames": 24,
                "background": "#F5F2E8",
                "layers": [{
                    "id": "subject",
                    "source": {"type": "asset", "asset": "anchor", "fit": "contain"},
                    "transform": {"x": 0.30, "y": 0.18, "width": 0.40, "height": 0.64},
                }],
            },
            {
                "id": "motion",
                "frames": 24,
                "background": "#E3EFEA",
                "layers": [{
                    "id": "subject",
                    "source": {"type": "asset", "asset": "motion", "fit": "contain", "end_mode": "loop"},
                    "transform": {"x": 0.30, "y": 0.18, "width": 0.40, "height": 0.64},
                }],
            },
        ],
    }
    write_json(direct / "project.json", direct_project)

    project_path = sketch / "benchmark.pskb"
    store = ProjectStore.create(project_path, ProjectCreate(title="Provider-free value benchmark"))
    operations: list[str] = []

    asset = store.add_asset(AssetCreate(
        name="Benchmark subject",
        description="Deterministic provider-free benchmark fixture.",
        identity="Rounded graphite-like subject with two eyes and transparent background.",
        depiction="fictional",
    ))
    operations.append("asset.create")

    anchor_record = store.add_anchor(asset["id"], anchor, {
        "origin": "value-benchmark-fixture",
        "notice": "Deterministic synthetic media; no provider call.",
    })
    operations.append("anchor.create")
    store.review_anchor(anchor_record["id"], "approved", store.asset(asset["id"])["revision"],
                        "Benchmark anchor approval")
    operations.append("anchor.review.approve")

    static_pub = publish_asset(
        store,
        asset["id"],
        PublishRequest(
            expected_revision=store.asset(asset["id"])["revision"],
            version="1.0.0",
            clip_ids=[],
            rights_acknowledged=True,
        ),
    )
    operations.append("asset.publish.static")
    static_bytes = publication_bytes(store, static_pub["id"])
    static_path = sketch / "benchmark-static-1.0.0.sketchasset"
    static_path.write_bytes(static_bytes)

    clip = store.add_clip(
        asset["id"],
        frames,
        ticks,
        24,
        "Benchmark loop",
        {"origin": "value-benchmark-fixture", "notice": "Deterministic synthetic media; no provider call."},
        {
            "entry_state": "neutral",
            "exit_state": "neutral",
            "loop_requested": True,
            "diagnostics": diagnostics(frames),
        },
    )
    operations.append("clip.create")
    store.review_clip(clip["id"], "approved", store.asset(asset["id"])["revision"],
                      "Benchmark motion approval")
    operations.append("clip.review.approve")

    flip_pub = publish_asset(
        store,
        asset["id"],
        PublishRequest(
            expected_revision=store.asset(asset["id"])["revision"],
            version="1.1.0",
            clip_ids=[clip["id"]],
            rights_acknowledged=True,
        ),
    )
    operations.append("asset.publish.flipbook")
    flip_bytes = publication_bytes(store, flip_pub["id"])
    flip_path = sketch / "benchmark-flipbook-1.1.0.sketchasset"
    flip_path.write_bytes(flip_bytes)

    backup_path = sketch / "benchmark-copy.pskb"
    store.backup(backup_path)
    operations.append("project.backup")

    _, static_readiness = assess_package(static_bytes)
    flip_manifest, flip_readiness = assess_package(flip_bytes)

    manifest = {
        "schema": "predictive-sketchbook-value-benchmark/v1",
        "purpose": "Provider-free comparison of direct raster production versus Sketchbook review/publication.",
        "fixture": {
            "dimensions": [128, 96],
            "fps": 24,
            "ticks": ticks,
            "source_sha256": {
                "anchor.png": sha256(anchor),
                **{f"frame-{index:03}.png": sha256(data) for index, data in enumerate(frames)},
            },
        },
        "direct_route": {
            "project": "direct/project.json",
            "asset_count": 2,
            "source_media_bytes": sum(len(data) for data in frames) + len(anchor),
        },
        "sketchbook_route": {
            "project": "sketchbook/benchmark.pskb",
            "operations": operations,
            "asset_id": asset["id"],
            "final_asset_revision": store.asset(asset["id"])["revision"],
            "static": {
                "path": static_path.relative_to(output).as_posix(),
                "sha256": sha256(static_bytes),
                "bytes": len(static_bytes),
                "readiness": static_readiness,
            },
            "flipbook": {
                "path": flip_path.relative_to(output).as_posix(),
                "sha256": sha256(flip_bytes),
                "bytes": len(flip_bytes),
                "clip_id": flip_manifest["clips"][0]["id"],
                "readiness": flip_readiness,
            },
            "backup": backup_path.relative_to(output).as_posix(),
        },
        "comparison_questions": [
            "Does Sketchbook add useful review/approval state beyond the direct production bundle?",
            "Does asset-level versioning/readiness reduce ambiguity enough to justify the extra operations?",
            "Are those benefits redundant with ai-video's own hash-pinned project/delivery semantics?",
            "Can the same frozen asset be reused across multiple productions with less rework?",
            "What additional human steps are required for each route?",
        ],
    }
    write_json(output / "benchmark-manifest.json", manifest)

    # Verify the direct assets are exact copies of the shared benchmark source.
    for source_file in sorted(source.glob("*.png")):
        direct_file = direct / "assets" / source_file.name
        if not direct_file.exists():
            if source_file.name == "anchor.png":
                raise RuntimeError("Direct anchor is missing.")
            continue
        if direct_file.read_bytes() != source_file.read_bytes():
            raise RuntimeError(f"Direct benchmark media changed: {source_file.name}")

    print(canonical({
        "output": str(output),
        "manifest": str(output / "benchmark-manifest.json"),
        "static_package_sha256": sha256(static_bytes),
        "flipbook_package_sha256": sha256(flip_bytes),
        "operations": len(operations),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

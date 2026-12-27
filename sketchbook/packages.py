from __future__ import annotations

import io
import json
import re
import time
import zipfile
from pathlib import PurePosixPath

from .errors import AppError, Conflict
from .contracts import AssetManifest
from .media import deterministic_zip, diagnostics, read_image
from .models import PublishRequest
from .store import ProjectStore, canonical, digest, new_id

SUPPORTED = {"transform.2d", "clip.play"}


def _image_readiness(data: bytes) -> dict:
    image = read_image(data)
    try:
        alpha = image.getchannel("A")
        histogram = alpha.histogram()
        pixels = image.width * image.height
        transparent = histogram[0]
        translucent = sum(histogram[1:255])
        nonopaque = transparent + translucent
        bounds = alpha.getbbox()
        normalized_bounds = None
        if bounds:
            left, top, right, bottom = bounds
            normalized_bounds = {
                "x": round(left / image.width, 6),
                "y": round(top / image.height, 6),
                "width": round((right - left) / image.width, 6),
                "height": round((bottom - top) / image.height, 6),
            }
        return {
            "width": image.width,
            "height": image.height,
            "alpha_mode": "opaque" if nonopaque == 0 else "contains_transparency",
            "transparent_fraction": round(transparent / pixels, 6),
            "translucent_fraction": round(translucent / pixels, 6),
            "nonopaque_fraction": round(nonopaque / pixels, 6),
            "visible_fraction": round((pixels - histogram[0]) / pixels, 6),
            "content_bounds": normalized_bounds,
        }
    finally:
        image.close()


def _readiness_from_files(manifest: dict, files: dict[str, bytes]) -> dict:
    anchor = _image_readiness(files[f"media/{manifest['anchor_hash']}.png"])
    warnings: list[str] = []
    if anchor["visible_fraction"] == 0:
        warnings.append("The approved anchor has no visible pixels.")
    clip_reports = []
    for clip in manifest["clips"]:
        images = [files[f"media/{frame['hash']}.png"] for frame in clip["frames"]]
        findings = diagnostics(images)
        clip_warnings = list(findings["warnings"])
        warnings.extend(f"{clip['name']}: {warning}" for warning in clip_warnings)
        total_ticks = sum(frame["ticks"] for frame in clip["frames"])
        clip_reports.append({
            "id": clip["id"],
            "name": clip["name"],
            "fps": clip["fps"],
            "drawing_count": len(clip["frames"]),
            "total_ticks": total_ticks,
            "duration_seconds": round(total_ticks / clip["fps"], 6),
            "dimensions": _image_readiness(images[0]),
            "entry_state": clip["entry_state"],
            "exit_state": clip["exit_state"],
            "loop_requested": clip["loop_requested"],
            "max_adjacent_change": round(max(findings["adjacent_change"], default=0), 6),
            "loop_difference": round(findings["loop_difference"], 6),
            "warnings": clip_warnings,
        })
    reviews = ["visual_quality"]
    if manifest["clips"]:
        reviews.extend(["visual_identity", "motion_intent"])
    if manifest["rights"]["status"] != "user_reviewed":
        reviews.append("usage_rights")
    if manifest["semantics"]["depiction"] in {"schematic", "technical"}:
        reviews.append("technical_accuracy")
    return {
        "schema": "asset-readiness/v1",
        "structural_status": "ready_with_warnings" if warnings else "ready",
        "asset_id": manifest["asset"]["id"],
        "version": manifest["asset"]["version"],
        "representation": manifest["asset"]["representation"],
        "anchor": anchor,
        "clips": clip_reports,
        "warnings": warnings,
        "human_review_required": reviews,
        "diagnostic_scope": "pixel/timing structure only; not identity, instruction, rights, or factual verification",
    }


def publish_asset(store: ProjectStore, identifier: str, request: PublishRequest) -> dict:
    if not request.rights_acknowledged:
        raise AppError("Review the asset's usage rights before publishing a package.")
    with store.connection(True) as db:
        asset = store.asset(identifier, db)
        if asset["revision"] != request.expected_revision:
            raise Conflict()
        if asset["rights"] == "restricted":
            raise AppError("This asset is marked restricted. Review its rights before publishing.")
        anchor = db.execute("SELECT * FROM anchors WHERE id=? AND asset_id=? AND status='approved'",
                            (asset["anchor_id"], identifier)).fetchone()
        if not anchor:
            raise AppError("Approve an anchor before publishing.")
        if db.execute("SELECT id FROM publications WHERE asset_id=? AND version=?", (identifier, request.version)).fetchone():
            raise Conflict("That published version already exists. Choose a new version.")
        if len(set(request.clip_ids)) != len(request.clip_ids):
            raise AppError("A clip was selected more than once.")
        files: dict[str, bytes] = {}
        keys = {anchor["media_hash"]}
        clips = []
        provenance = []
        for clip_id in request.clip_ids:
            row = db.execute("SELECT * FROM clips WHERE id=? AND asset_id=? AND status='approved'",
                             (clip_id, identifier)).fetchone()
            if not row:
                raise AppError("Publish only approved clips belonging to this asset.")
            content = json.loads(row["data"])
            keys.update(frame["hash"] for frame in content["frames"])
            clips.append({"id": clip_id, "name": content["name"], "fps": content["fps"],
                          "frames": content["frames"], "entry_state": content.get("entry_state", "unspecified"),
                          "exit_state": content.get("exit_state", "unspecified"),
                          "loop_requested": content.get("loop_requested", False)})
            provenance.append(json.loads(row["provenance"]))
        provenance.insert(0, json.loads(anchor["provenance"]))
        if not request.include_private_provenance:
            provenance = [{key: value for key, value in item.items()
                           if key in {"origin", "source_origin", "provider", "model", "seed", "workflow_hash", "normalization"}}
                          for item in provenance]
        for key in keys:
            row = db.execute("SELECT data,mime FROM media WHERE hash=?", (key,)).fetchone()
            if not row or row["mime"] != "image/png" or digest(row["data"]) != key:
                raise AppError("Referenced media is missing or corrupt.", "corrupt_media")
            files[f"media/{key}.png"] = row["data"]
        manifest = {
            "schema": "asset-package/v1", "contract_status": "proposed; consumer conformance required",
            "asset": {"id": identifier, "name": asset["name"], "version": request.version,
                      "class": asset["asset_class"], "representation": "flipbook.rgba" if clips else "static.rgba",
                      "source_revision": asset["revision"]},
            "capabilities": ["transform.2d"] + (["clip.play"] if clips else []),
            "coordinates": {"origin": "top-left", "x_direction": "right", "y_direction": "down", "units": "normalized"},
            "anchor_hash": anchor["media_hash"], "anchors": asset["anchors"], "clips": clips,
            "semantics": {"depiction": asset["depiction"], "technical_review": "not_verified",
                          "source_notes": asset["source_notes"] if request.include_private_provenance else ""},
            "rights": {"status": asset["rights"], "publication_acknowledged": True},
            "integrity": "files.json", "provenance": "provenance.json",
        }
        AssetManifest.model_validate(manifest)
        readiness = _readiness_from_files(manifest, files)
        provenance.append({"origin": "sketchbook-readiness", "schema": "asset-readiness/v1", "report": readiness})
        files["manifest.json"] = canonical(manifest).encode()
        files["provenance.json"] = canonical({"records": provenance, "private_details_included": request.include_private_provenance}).encode()
        files["files.json"] = canonical({name: {"sha256": digest(data), "size": len(data)}
                                        for name, data in sorted(files.items())}).encode()
        archive = deterministic_zip(files)
        # Publication must satisfy the same contract as import. Validation is
        # inside the transaction so rejected packages leave no revision behind.
        validate_package(archive)
        sha = digest(archive)
        publication_id = "pub-" + sha[:24]
        db.execute("INSERT INTO publications VALUES (?,?,?,?,?,?)",
                   (publication_id, identifier, request.version, canonical(manifest), archive, sha))
        store._bump(db, identifier, request.expected_revision)
        store._journal(db, "asset.publish", identifier, None, {"version": request.version, "hash": sha})
    return {"id": publication_id, "asset_id": identifier, "version": request.version, "hash": sha, "manifest": manifest,
            "readiness": {**readiness, "package_hash": sha}}


def validate_package(data: bytes) -> tuple[dict, dict[str, bytes]]:
    if len(data) > 512 * 1024 * 1024:
        raise AppError("Asset package exceeds 512 MiB.")
    files = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 1500 or sum(entry.file_size for entry in entries) > 512 * 1024 * 1024:
                raise AppError("Expanded package exceeds resource limits.")
            for entry in entries:
                path = PurePosixPath(entry.filename)
                if (path.is_absolute() or ".." in path.parts or "\\" in entry.filename or ":" in entry.filename
                        or str(path) != entry.filename or entry.is_dir() or entry.filename in files
                        or (entry.external_attr >> 16) & 0o170000 == 0o120000):
                    raise AppError("Unsafe or duplicate asset package path.")
                if entry.filename not in {"manifest.json", "files.json", "provenance.json"} and not re.fullmatch(r"media/[0-9a-f]{64}\.png", entry.filename):
                    raise AppError("Packages may contain only declarative manifests and hashed PNG media.")
                files[entry.filename] = archive.read(entry)
        for required in ["manifest.json", "files.json", "provenance.json"]:
            if required not in files or len(files[required]) > 2_000_000:
                raise AppError("Missing or oversized package metadata.")
        provenance = json.loads(files["provenance.json"])
        if (not isinstance(provenance, dict) or set(provenance) != {"records", "private_details_included"}
                or not isinstance(provenance["records"], list)
                or any(not isinstance(record, dict) for record in provenance["records"])
                or type(provenance["private_details_included"]) is not bool):
            raise AppError("Invalid package provenance record.")
        manifest = json.loads(files["manifest.json"])
        AssetManifest.model_validate(manifest)
        index = json.loads(files["files.json"])
        if not isinstance(index, dict) or set(index) != set(files) - {"files.json"}:
            raise AppError("Package file index does not match its contents.")
        for name, specification in index.items():
            if specification != {"sha256": digest(files[name]), "size": len(files[name])}:
                raise AppError("Asset package integrity check failed.")
        if not isinstance(manifest, dict) or manifest.get("schema") != "asset-package/v1":
            raise AppError("Unsupported asset package schema.")
        if set(manifest.get("capabilities", [])) - SUPPORTED:
            raise AppError("Package declares unsupported or executable capabilities.")
        asset = manifest["asset"]
        if not isinstance(asset, dict) or not isinstance(manifest.get("clips"), list):
            raise AppError("Malformed asset metadata.")
        if manifest.get("semantics", {}).get("depiction") not in {"fictional", "decorative", "schematic", "technical"}:
            raise AppError("Unknown asset depiction category.")
        expected_capabilities = {"transform.2d"} | ({"clip.play"} if manifest["clips"] else set())
        if set(manifest.get("capabilities", [])) != expected_capabilities:
            raise AppError("Capabilities must match the supplied media representation.")
        expected_representation = "flipbook.rgba" if manifest["clips"] else "static.rgba"
        if asset.get("representation") != expected_representation:
            raise AppError("Unsupported or inconsistent asset representation.")
        if not isinstance(manifest.get("anchors"), list) or len(manifest["anchors"]) > 24:
            raise AppError("Invalid asset anchor definitions.")
        if not isinstance(asset.get("name"), str) or not asset["name"] or len(asset["name"]) > 120:
            raise AppError("Invalid asset name.")
        if asset.get("class") not in {"character.2d", "prop.2d", "background.2d", "diagram.2d"}:
            raise AppError("Unknown asset class.")
        if not re.fullmatch(r"\d+\.\d+\.\d+", asset.get("version", "")):
            raise AppError("Invalid asset version.")
        referenced = {manifest["anchor_hash"]}
        if len(manifest["clips"]) > 64:
            raise AppError("Too many clips in a package.")
        if len({clip["id"] for clip in manifest["clips"]}) != len(manifest["clips"]):
            raise AppError("Duplicate clip identifiers.")
        for clip in manifest["clips"]:
            if set(clip) != {"id", "name", "fps", "frames", "entry_state", "exit_state", "loop_requested"}:
                raise AppError("Unknown clip fields cannot override local asset identity.")
            if not isinstance(clip["entry_state"], str) or len(clip["entry_state"]) > 80 or not isinstance(clip["exit_state"], str) or len(clip["exit_state"]) > 80:
                raise AppError("Invalid clip transition labels.")
            if type(clip["loop_requested"]) is not bool:
                raise AppError("Invalid loop request flag.")
            if not isinstance(clip.get("name"), str) or not 1 <= len(clip["name"]) <= 120:
                raise AppError("Invalid clip name.")
            if type(clip["fps"]) is not int or not 4 <= clip["fps"] <= 60 or not 1 <= len(clip["frames"]) <= 600:
                raise AppError("Invalid clip timing or frame count.")
            for frame in clip["frames"]:
                if set(frame) != {"hash", "ticks"}:
                    raise AppError("Unknown frame fields.")
                if type(frame["ticks"]) is not int or not 1 <= frame["ticks"] <= 600:
                    raise AppError("Invalid exposure duration.")
                referenced.add(frame["hash"])
            if sum(frame["ticks"] for frame in clip["frames"]) > 3600:
                raise AppError("Clip duration exceeds the supported limit.")
        expected_media = {f"media/{key}.png" for key in referenced}
        if {name for name in files if name.startswith("media/")} != expected_media:
            raise AppError("Package media must exactly match the manifest references.")
        dimensions = {}
        for key in referenced:
            if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
                raise AppError("Invalid media hash.")
            image = files.get(f"media/{key}.png")
            if image is None or digest(image) != key:
                raise AppError("Referenced media is missing or corrupted.")
            if not image.startswith(b"\x89PNG\r\n\x1a\n"):
                raise AppError("Packaged media must be PNG, not another format under a PNG filename.")
            dimensions[key] = read_image(image).size
        for clip in manifest["clips"]:
            sizes = {dimensions[frame["hash"]] for frame in clip["frames"]}
            if len(sizes) != 1:
                raise AppError("All frames in a clip must have the same dimensions.")
        from .models import AnchorPoint
        points = [AnchorPoint.model_validate(point) for point in manifest["anchors"]]
        if len({point.name for point in points}) != len(points):
            raise AppError("Duplicate anchor names.")
        return manifest, files
    except AppError:
        raise
    except (zipfile.BadZipFile, ValueError, TypeError, KeyError, AttributeError, OverflowError, RuntimeError) as error:
        raise AppError("The asset package is invalid or unsupported.") from error


def assess_package(data: bytes) -> tuple[dict, dict]:
    manifest, files = validate_package(data)
    readiness = _readiness_from_files(manifest, files)
    return manifest, {**readiness, "package_hash": digest(data)}


def import_package(store: ProjectStore, data: bytes) -> str:
    manifest, files = validate_package(data)
    identifier = new_id("asset")
    anchor_id = new_id("anchor")
    with store.connection(True) as db:
        asset_data = {"name": manifest["asset"]["name"], "asset_class": manifest["asset"]["class"],
                      "description": "Imported published asset", "identity": "", "depiction": manifest["semantics"]["depiction"],
                      "anchor_id": anchor_id, "anchors": manifest["anchors"], "source_notes": "Imported package: " + digest(data),
                      "rights": "pending"}
        db.execute("INSERT INTO assets VALUES (?,0,?)", (identifier, canonical(asset_data)))
        for name, blob in files.items():
            if name.startswith("media/"):
                store.add_media(blob, db=db)
        provenance = {"origin": "imported-package", "upstream_asset": manifest["asset"], "package_hash": digest(data)}
        db.execute("INSERT INTO anchors VALUES (?,?,?,?,?,?)",
                   (anchor_id, identifier, manifest["anchor_hash"], "approved", canonical(provenance), time.time()))
        for clip in manifest["clips"]:
            content = {k: v for k, v in clip.items() if k != "id"}
            db.execute("INSERT INTO clips VALUES (?,?,?,?,?,?)",
                       (new_id("clip"), identifier, canonical(content), "approved", canonical(provenance), time.time()))
        store._journal(db, "package.import", identifier, None, {"package_hash": digest(data)})
    return identifier

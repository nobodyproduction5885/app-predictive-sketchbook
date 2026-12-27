"""Deterministic product-owned organization integration manifest.

This module exports product facts only. It performs no network discovery, registry
update, adapter invocation, provider call, or cross-repository import.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys

from . import __version__

ROOT = Path(__file__).resolve().parents[1]
IDENTITY_FILES = (
    "sketchbook/__init__.py",
    "sketchbook/__main__.py",
    "sketchbook/api.py",
    "sketchbook/contracts.py",
    "sketchbook/errors.py",
    "sketchbook/jobs.py",
    "sketchbook/media.py",
    "sketchbook/models.py",
    "sketchbook/packages.py",
    "sketchbook/providers.py",
    "sketchbook/sample.py",
    "sketchbook/secrets.py",
    "sketchbook/store.py",
    "sketchbook/workorders.py",
)
CONTRACT_FILES = {
    "asset-package/v1": "schemas/asset-package.schema.json",
    "asset-request/v1": "schemas/asset-request.schema.json",
    "work-order/v1": "schemas/work-order.schema.json",
}
IDENTITY_RECORD_NAME = "integration-identity.json"
IDENTITY_RECORD_SCHEMA = "predictive-sketchbook-build-identity/v1"
IDENTITY_RECORD_LIMIT = 64 * 1024


class PackagedIdentityError(ValueError):
    """The frozen host cannot attest its packaged integration identity record."""


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def integration_schema() -> dict:
    """Return the standalone JSON Schema for predictive-sketchbook-integration/v1."""
    string = {"type": "string"}
    sha = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
    nullable_sha = {"anyOf": [sha, {"type": "null"}]}
    nullable_string = {"anyOf": [string, {"type": "null"}]}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "schema", "product", "source_identity", "contracts", "capabilities",
            "provider_profiles", "outputs", "dependencies", "acceptance", "non_goals",
        ],
        "properties": {
            "schema": {"const": "predictive-sketchbook-integration/v1"},
            "product": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "package", "version", "role", "boundary_status", "generation_quality_status"],
                "properties": {
                    "name": {"const": "Predictive Sketchbook"},
                    "package": {"const": "predictive-sketchbook"},
                    "version": string,
                    "role": {"const": "visual-asset-review-publication"},
                    "boundary_status": {"const": "supported-by-provider-free-stage-a"},
                    "generation_quality_status": {"enum": ["not-benchmarked", "benchmarked-supported", "benchmarked-not-supported"]},
                },
            },
            "source_identity": {
                "type": "object",
                "additionalProperties": False,
                "required": ["kind", "algorithm", "sha256", "manifest_schema_sha256", "files"],
                "properties": {
                    "kind": {"const": "integration-relevant-source/v1"},
                    "algorithm": {"const": "sha256"},
                    "sha256": sha,
                    "manifest_schema_sha256": sha,
                    "files": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["path", "sha256"],
                            "properties": {"path": string, "sha256": sha},
                        },
                    },
                },
            },
            "contracts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["name", "direction", "status", "schema_path", "schema_sha256"],
                    "properties": {
                        "name": string,
                        "direction": {"enum": ["input", "output", "output-metadata"]},
                        "status": string,
                        "schema_path": nullable_string,
                        "schema_sha256": nullable_sha,
                    },
                },
            },
            "capabilities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "status", "requires"],
                    "properties": {
                        "id": string,
                        "status": {"enum": ["accepted", "implemented", "implemented-unbenchmarked"]},
                        "requires": {"type": "array", "items": string},
                    },
                },
            },
            "provider_profiles": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "kind", "scope", "required", "quality_status"],
                    "properties": {
                        "id": string,
                        "kind": {"enum": ["external", "local-service"]},
                        "scope": {"type": "array", "items": string},
                        "required": {"type": "boolean"},
                        "quality_status": {"enum": ["not-benchmarked", "benchmarked-supported", "benchmarked-not-supported"]},
                    },
                },
            },
            "outputs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "format", "status"],
                    "properties": {"id": string, "format": string, "status": string},
                },
            },
            "dependencies": {
                "type": "object",
                "additionalProperties": False,
                "required": ["core", "optional", "organization_runtime"],
                "properties": {
                    "core": {"type": "array", "items": string},
                    "optional": {"type": "array", "items": string},
                    "organization_runtime": {"type": "array", "maxItems": 0},
                },
            },
            "acceptance": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "status", "identity", "scope"],
                    "properties": {
                        "id": string,
                        "status": {"enum": ["accepted", "not-run"]},
                        "identity": nullable_string,
                        "scope": string,
                    },
                },
            },
            "non_goals": {"type": "array", "items": string},
        },
    }


def source_identity_record() -> dict:
    """Hash the v1 allowlist's raw source/schema bytes, independent of build output."""
    file_records = [
        {"path": relative, "sha256": _digest((ROOT / relative).read_bytes())}
        for relative in IDENTITY_FILES
    ]
    return {
        "schema": IDENTITY_RECORD_SCHEMA,
        "product_version": __version__,
        "source_identity": {
            "kind": "integration-relevant-source/v1",
            "algorithm": "sha256",
            "sha256": _digest(_canonical(file_records)),
            "manifest_schema_sha256": _digest(_canonical(integration_schema())),
            "files": file_records,
        },
        "contract_schema_hashes": {
            relative: _digest((ROOT / relative).read_bytes())
            for relative in CONTRACT_FILES.values()
        },
    }


def _unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate identity field")
        result[key] = value
    return result


def _sha256(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _validate_identity_record(data: bytes, expected_sha256: str) -> dict:
    if len(data) > IDENTITY_RECORD_LIMIT or not _sha256(expected_sha256) or _digest(data) != expected_sha256:
        raise ValueError("Identity record digest mismatch")
    record = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(record, dict) or set(record) != {
        "schema", "product_version", "source_identity", "contract_schema_hashes",
    }:
        raise ValueError("Unexpected identity record fields")
    if record["schema"] != IDENTITY_RECORD_SCHEMA or record["product_version"] != __version__:
        raise ValueError("Identity record version mismatch")
    identity = record["source_identity"]
    if not isinstance(identity, dict) or set(identity) != {
        "kind", "algorithm", "sha256", "manifest_schema_sha256", "files",
    }:
        raise ValueError("Unexpected source identity fields")
    if identity["kind"] != "integration-relevant-source/v1" or identity["algorithm"] != "sha256":
        raise ValueError("Unexpected source identity algorithm")
    files = identity["files"]
    if not isinstance(files, list) or len(files) != len(IDENTITY_FILES):
        raise ValueError("Source identity file count mismatch")
    for entry, relative in zip(files, IDENTITY_FILES):
        if (not isinstance(entry, dict) or set(entry) != {"path", "sha256"}
                or entry["path"] != relative or not _sha256(entry["sha256"])):
            raise ValueError("Unexpected source identity file")
    if identity["sha256"] != _digest(_canonical(files)):
        raise ValueError("Source identity aggregate mismatch")
    if identity["manifest_schema_sha256"] != _digest(_canonical(integration_schema())):
        raise ValueError("Manifest schema mismatch")
    contracts = record["contract_schema_hashes"]
    if (not isinstance(contracts, dict) or set(contracts) != set(CONTRACT_FILES.values())
            or not all(_sha256(value) for value in contracts.values())):
        raise ValueError("Unexpected contract schema identity")
    return record


def _packaged_identity_record() -> dict:
    try:
        # Generated by build preparation and embedded as bytecode in the host.
        from _sketchbook_build_identity import IDENTITY_SHA256

        with (ROOT / "sketchbook" / IDENTITY_RECORD_NAME).open("rb") as stream:
            data = stream.read(IDENTITY_RECORD_LIMIT + 1)
        return _validate_identity_record(data, IDENTITY_SHA256)
    except (ImportError, OSError, ValueError, TypeError, RecursionError):
        # Do not fall back to a checkout, or echo paths/untrusted record contents.
        raise PackagedIdentityError(
            "Packaged integration identity is missing or invalid. Rebuild the Windows host."
        ) from None


def integration_manifest() -> dict:
    record = _packaged_identity_record() if getattr(sys, "frozen", False) else source_identity_record()
    contracts = []
    for name, relative in CONTRACT_FILES.items():
        contracts.append({
            "name": name,
            "direction": "output" if name == "asset-package/v1" else "input",
            "status": "frozen-v1-semantics" if name == "asset-package/v1" else "implemented",
            "schema_path": relative,
            "schema_sha256": record["contract_schema_hashes"][relative],
        })
    contracts.append({
        "name": "asset-readiness/v1",
        "direction": "output-metadata",
        "status": "implemented-optional",
        "schema_path": None,
        "schema_sha256": None,
    })
    return {
        "schema": "predictive-sketchbook-integration/v1",
        "product": {
            "name": "Predictive Sketchbook",
            "package": "predictive-sketchbook",
            "version": __version__,
            "role": "visual-asset-review-publication",
            "boundary_status": "supported-by-provider-free-stage-a",
            "generation_quality_status": "not-benchmarked",
        },
        "source_identity": record["source_identity"],
        "contracts": contracts,
        "capabilities": [
            {"id": "project.snapshot", "status": "accepted", "requires": ["local-project"]},
            {"id": "asset.anchor.import", "status": "accepted", "requires": ["local-project"]},
            {"id": "asset.anchor.review", "status": "accepted", "requires": ["local-project"]},
            {"id": "asset.clip.import", "status": "accepted", "requires": ["ffmpeg", "ffprobe"]},
            {"id": "asset.clip.derive", "status": "accepted", "requires": ["local-project"]},
            {"id": "asset.clip.review", "status": "accepted", "requires": ["local-project"]},
            {"id": "asset.package.publish", "status": "accepted", "requires": ["approved-anchor"]},
            {"id": "asset.package.validate", "status": "accepted", "requires": []},
            {"id": "asset.package.import", "status": "accepted", "requires": []},
            {"id": "asset.readiness.inspect", "status": "accepted", "requires": ["asset-package/v1"]},
            {"id": "asset-request.plan", "status": "implemented", "requires": ["running-local-host", "local-project"]},
            {"id": "asset-request.candidate.ingest", "status": "implemented",
             "requires": ["running-local-host", "resolved-asset-request"]},
            {"id": "work-order.plan", "status": "implemented", "requires": ["running-local-host"]},
            {"id": "work-order.submit", "status": "implemented-unbenchmarked", "requires": ["provider-profile", "explicit-authorization"]},
            {"id": "anchor.generate", "status": "implemented-unbenchmarked", "requires": ["provider-profile", "explicit-authorization"]},
            {"id": "motion.generate", "status": "implemented-unbenchmarked", "requires": ["provider-profile", "approved-anchor", "explicit-authorization"]},
        ],
        "provider_profiles": [
            {
                "id": "openai",
                "kind": "external",
                "scope": ["anchor.generate", "anchor.edit"],
                "required": False,
                "quality_status": "not-benchmarked",
            },
            {
                "id": "fal",
                "kind": "external",
                "scope": ["motion.generate"],
                "required": False,
                "quality_status": "not-benchmarked",
            },
            {
                "id": "comfyui",
                "kind": "local-service",
                "scope": ["reviewed-workflow.generate"],
                "required": False,
                "quality_status": "not-benchmarked",
            },
        ],
        "outputs": [
            {"id": "project-snapshot", "format": ".pskb", "status": "implemented"},
            {"id": "asset-package", "format": ".sketchasset", "status": "accepted"},
            {"id": "clip-video", "format": "mp4|webm|gif", "status": "accepted"},
            {"id": "clip-frames", "format": "png-sequence|contact-sheet", "status": "accepted"},
        ],
        "dependencies": {
            "core": ["python", "fastapi", "pydantic", "pillow"],
            "optional": [
                "ffmpeg", "ffprobe", "openai-credential", "fal-credential",
                "comfyui-loopback", "tauri-windows-shell",
            ],
            "organization_runtime": [],
        },
        "acceptance": [
            {
                "id": "windows-core",
                "status": "accepted",
                "identity": "unconfigured",
                "scope": "source/served-edge/native-build-install/dpapi/recovery/core-media",
            },
            {
                "id": "asset-package-conformance",
                "status": "accepted",
                "identity": "unconfigured",
                "scope": "real static/flipbook first-consumer conformance and frozen v1 policy",
            },
            {
                "id": "provider-free-value-stage-a",
                "status": "accepted",
                "identity": "unconfigured",
                "scope": "standalone boundary supported for asset review/publication only",
            },
            {
                "id": "live-generation-stage-b",
                "status": "not-run",
                "identity": None,
                "scope": "generation quality/correction workflow requires separate authorization",
            },
        ],
        "non_goals": [
            "multi-scene video production",
            "render farm",
            "general-purpose drawing",
            "general-purpose rigging",
            "organization registry authority",
            "runtime dependency on ai-video",
            "runtime dependency on org-standards or Topology",
            "runtime dependency on dev-powershell-toolkit or build tooling",
        ],
    }

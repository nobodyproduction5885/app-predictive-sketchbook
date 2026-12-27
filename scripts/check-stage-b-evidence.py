"""Validate local Stage B evidence structure; never execute or approve a benchmark."""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

FORMAT = "sketchbook-stage-b-evidence/v1"
CASES = ("anchor-identity", "controlled-edit", "short-motion")
ROUTES = ("direct", "sketchbook")
MAX_BYTES = 1024 * 1024
MAX_ATTEMPTS_PER_CASE = 200
HASH = re.compile(r"[0-9a-f]{64}")
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
TOP_FIELDS = {"format", "recordKind", "authorizationEvidenceSha256", "cases"}
CASE_FIELDS = {
    "caseId", "comparison", "differencesSha256", "assessmentEvidenceSha256", "attempts"
}
ATTEMPT_FIELDS = {
    "id", "route", "retryOf", "configurationSha256", "directionSha256",
    "requestEvidenceSha256", "outcome", "resultSha256", "reviewEvidenceSha256",
    "publicationSha256", "elapsedSeconds", "reviewSeconds", "cost",
}


class EvidenceError(ValueError):
    """A fixed, path-free diagnostic safe to print without input contents."""


def require(condition: bool, code: str) -> None:
    if not condition:
        raise EvidenceError(code)


def fields(value: Any, expected: set[str]) -> None:
    require(isinstance(value, dict) and set(value) == expected, "invalid_fields")


def choice(value: Any, options: tuple[str, ...]) -> None:
    require(isinstance(value, str) and value in options, "invalid_choice")


def digest(value: Any) -> None:
    require(isinstance(value, str) and HASH.fullmatch(value) is not None, "invalid_sha256")


def metric(value: Any) -> None:
    # Unknown is null, not zero. Bool is deliberately not a numeric measurement.
    require(
        value is None or (
            type(value) in (int, float) and 0 <= value <= 1_000_000_000_000
            and math.isfinite(value)
        ),
        "invalid_metric",
    )


def validate_evidence(record: Any, *, require_recorded: bool = False) -> dict[str, Any]:
    """Check declarations only. Hashes and authorization evidence are NOT attested."""
    fields(record, TOP_FIELDS)
    require(record["format"] == FORMAT, "unsupported_format")
    choice(record["recordKind"], ("template", "recorded"))
    template = record["recordKind"] == "template"
    require(not (template and require_recorded), "recorded_evidence_required")
    cases = record["cases"]
    require(isinstance(cases, list) and len(cases) == len(CASES), "incomplete_cases")
    if template:
        require(record["authorizationEvidenceSha256"] is None, "template_contains_results")
    else:
        digest(record["authorizationEvidenceSha256"])

    seen_cases: set[str] = set()
    seen_ids: set[str] = set()
    total = 0
    unknown_costs = 0
    unknown_elapsed = 0
    unknown_review = 0
    for case in cases:
        fields(case, CASE_FIELDS)
        choice(case["caseId"], CASES)
        require(case["caseId"] not in seen_cases, "duplicate_case")
        seen_cases.add(case["caseId"])
        attempts = case["attempts"]
        require(isinstance(attempts, list), "invalid_attempts")
        if template:
            require(
                not attempts and case["comparison"] is None
                and case["differencesSha256"] is None
                and case["assessmentEvidenceSha256"] is None,
                "template_contains_results",
            )
            continue

        require(2 <= len(attempts) <= MAX_ATTEMPTS_PER_CASE, "invalid_attempt_count")
        choice(case["comparison"], ("matched", "disclosed-differences", "not-comparable"))
        digest(case["assessmentEvidenceSha256"])
        if case["comparison"] == "matched":
            require(case["differencesSha256"] is None, "unexpected_difference_record")
        else:
            digest(case["differencesSha256"])
        previous: dict[str, str] = {}
        route_inputs: dict[str, set[tuple[str, str]]] = {route: set() for route in ROUTES}
        for attempt in attempts:
            fields(attempt, ATTEMPT_FIELDS)
            attempt_id = attempt["id"]
            require(
                isinstance(attempt_id, str) and IDENTIFIER.fullmatch(attempt_id) is not None,
                "invalid_attempt_id",
            )
            require(attempt_id not in seen_ids, "duplicate_attempt")
            seen_ids.add(attempt_id)
            route = attempt["route"]
            choice(route, ROUTES)
            retry_of = attempt["retryOf"]
            if retry_of is not None:
                require(
                    isinstance(retry_of, str) and previous.get(retry_of) == route,
                    "invalid_retry_reference",
                )
            previous[attempt_id] = route
            for name in ("configurationSha256", "directionSha256", "requestEvidenceSha256"):
                digest(attempt[name])
            route_inputs[route].add((attempt["configurationSha256"], attempt["directionSha256"]))
            outcome = attempt["outcome"]
            choice(outcome, ("accepted", "rejected", "failed", "uncertain"))
            reviewed = outcome in ("accepted", "rejected")
            if reviewed:
                digest(attempt["resultSha256"])
                digest(attempt["reviewEvidenceSha256"])
            else:
                require(
                    attempt["resultSha256"] is None and attempt["reviewEvidenceSha256"] is None,
                    "unreviewed_result",
                )
            if attempt["publicationSha256"] is not None:
                require(route == "sketchbook" and outcome == "accepted", "unexpected_publication")
                digest(attempt["publicationSha256"])
            metric(attempt["elapsedSeconds"])
            metric(attempt["reviewSeconds"])
            cost = attempt["cost"]
            fields(cost, {"amount", "currency"})
            metric(cost["amount"])
            if cost["amount"] is None:
                require(cost["currency"] is None, "unknown_cost_currency")
            else:
                require(
                    isinstance(cost["currency"], str)
                    and re.fullmatch(r"[A-Z]{3}", cost["currency"]) is not None,
                    "invalid_currency",
                )
            total += 1
            unknown_costs += cost["amount"] is None
            unknown_elapsed += attempt["elapsedSeconds"] is None
            unknown_review += attempt["reviewSeconds"] is None
        require(all(route_inputs.values()), "missing_route")
        if case["comparison"] == "matched":
            require(route_inputs["direct"] == route_inputs["sketchbook"], "unmatched_inputs")

    return {
        "status": "NOT_RUN_TEMPLATE_VALID" if template else "RECORDED_STRUCTURE_VALID",
        "structuralOnly": True,
        "authorizesExecution": False,
        "attestsEvidence": False,
        "caseCount": len(seen_cases),
        "attemptCount": total,
        "unknownCostCount": unknown_costs,
        "unknownElapsedCount": unknown_elapsed,
        "unknownReviewCount": unknown_review,
    }


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_key")
        result[key] = value
    return result


def invalid_constant(_value: str) -> Any:
    raise EvidenceError("nonfinite_json")


def load_evidence(path: Path) -> Any:
    """Read one explicit regular local file, bounded to 1 MiB; follow no references."""
    require(path.is_file() and not path.is_symlink(), "input_not_regular_file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES, "input_too_large")
    return json.loads(
        raw.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=invalid_constant
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Local UTF-8 evidence JSON file; no URLs.")
    parser.add_argument("--require-recorded", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = validate_evidence(load_evidence(args.input), require_recorded=args.require_recorded)
    except EvidenceError as error:
        result = {"status": "INVALID", "error": str(error), "authorizesExecution": False}
    except (OSError, UnicodeError, ValueError, RecursionError):
        result = {"status": "INVALID", "error": "unreadable_or_invalid_json", "authorizesExecution": False}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 1 if result["status"] == "INVALID" else 0


if __name__ == "__main__":
    sys.exit(main())

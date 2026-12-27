"""Offline synthetic structure tests, not live-generation benchmark evidence."""
from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("stage_b_evidence_checker", ROOT / "scripts/check-stage-b-evidence.py")
assert SPEC is not None and SPEC.loader is not None
CHECKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECKER)
TEMPLATE = ROOT / "docs/benchmarks/stage-b-evidence.template.json"


def template() -> dict:
    return json.loads(TEMPLATE.read_text(encoding="utf-8"))


def recorded() -> dict:
    """Invented hash declarations test structure only; they are not evidence."""
    record = template()
    record["recordKind"] = "recorded"
    record["authorizationEvidenceSha256"] = "a" * 64
    for case in record["cases"]:
        case["comparison"] = "matched"
        case["assessmentEvidenceSha256"] = "b" * 64
        for route in CHECKER.ROUTES:
            case["attempts"].append({
                "id": f"{case['caseId']}-{route}-1", "route": route, "retryOf": None,
                "configurationSha256": "c" * 64, "directionSha256": "d" * 64,
                "requestEvidenceSha256": "e" * 64, "outcome": "accepted",
                "resultSha256": "f" * 64, "reviewEvidenceSha256": "1" * 64,
                "publicationSha256": "2" * 64 if route == "sketchbook" else None,
                "elapsedSeconds": None, "reviewSeconds": None,
                "cost": {"amount": None, "currency": None},
            })
    return record


class StageBEvidenceTests(unittest.TestCase):
    def reject(self, record: object, code: str | None = None) -> None:
        with self.assertRaises(CHECKER.EvidenceError) as caught:
            CHECKER.validate_evidence(record)
        if code is not None:
            self.assertEqual(str(caught.exception), code)

    def test_blank_template_is_not_run(self) -> None:
        result = CHECKER.validate_evidence(template())
        self.assertEqual(result["status"], "NOT_RUN_TEMPLATE_VALID")
        self.assertEqual(result["attemptCount"], 0)
        self.assertFalse(result["authorizesExecution"])

    def test_require_recorded_refuses_template(self) -> None:
        with self.assertRaisesRegex(CHECKER.EvidenceError, "recorded_evidence_required"):
            CHECKER.validate_evidence(template(), require_recorded=True)

    def test_recorded_structure_is_not_attestation(self) -> None:
        record = recorded()
        before = copy.deepcopy(record)
        result = CHECKER.validate_evidence(record, require_recorded=True)
        self.assertEqual(record, before)
        self.assertEqual(result["status"], "RECORDED_STRUCTURE_VALID")
        self.assertEqual(result["attemptCount"], 6)
        self.assertTrue(result["structuralOnly"])
        self.assertFalse(result["authorizesExecution"])
        self.assertFalse(result["attestsEvidence"])

    def test_unknown_metrics_are_not_zero(self) -> None:
        record = recorded()
        result = CHECKER.validate_evidence(record)
        for key in ("unknownCostCount", "unknownElapsedCount", "unknownReviewCount"):
            self.assertEqual(result[key], 6)
        attempt = record["cases"][0]["attempts"][0]
        attempt.update(elapsedSeconds=0, reviewSeconds=0, cost={"amount": 0, "currency": "USD"})
        result = CHECKER.validate_evidence(record)
        for key in ("unknownCostCount", "unknownElapsedCount", "unknownReviewCount"):
            self.assertEqual(result[key], 5)

    def test_incomplete_or_duplicate_cases_fail(self) -> None:
        for mutate in (lambda r: r["cases"].pop(), lambda r: r["cases"].__setitem__(1, r["cases"][0])):
            with self.subTest(mutate=mutate):
                record = recorded()
                mutate(record)
                self.reject(record)

    def test_template_cannot_contain_authorization_or_results(self) -> None:
        record = template()
        record["authorizationEvidenceSha256"] = "a" * 64
        self.reject(record, "template_contains_results")
        record = template()
        record["cases"][0]["attempts"] = recorded()["cases"][0]["attempts"]
        self.reject(record, "template_contains_results")

    def test_renaming_template_to_recorded_is_not_evidence(self) -> None:
        record = template()
        record["recordKind"] = "recorded"
        record["authorizationEvidenceSha256"] = "a" * 64
        self.reject(record)

    def test_unknown_fields_and_bad_types_fail(self) -> None:
        for value in (None, [], "private text", 1, True):
            with self.subTest(value=value):
                self.reject(value)
        record = recorded()
        record["apiKey"] = "must-not-be-echoed"
        self.reject(record, "invalid_fields")
        for value in (None, {}, 1, True):
            with self.subTest(value=value):
                record = recorded()
                record["cases"][0]["caseId"] = value
                self.reject(record)

    def test_hashes_are_required_and_bounded(self) -> None:
        for value in (None, "", "F" * 64, "g" * 64, "a" * 63, {}, True):
            with self.subTest(value=value):
                record = recorded()
                record["cases"][0]["attempts"][0]["resultSha256"] = value
                self.reject(record, "invalid_sha256")

    def test_duplicate_ids_across_cases_fail(self) -> None:
        record = recorded()
        record["cases"][1]["attempts"][0]["id"] = record["cases"][0]["attempts"][0]["id"]
        self.reject(record, "duplicate_attempt")

    def test_missing_route_fails(self) -> None:
        record = recorded()
        attempt = record["cases"][0]["attempts"][1]
        attempt.update(route="direct", publicationSha256=None)
        self.reject(record, "missing_route")

    def test_matched_inputs_must_match(self) -> None:
        for field in ("configurationSha256", "directionSha256"):
            with self.subTest(field=field):
                record = recorded()
                record["cases"][0]["attempts"][0][field] = "9" * 64
                self.reject(record, "unmatched_inputs")

    def test_disclosed_difference_and_not_comparable_are_records_not_passes(self) -> None:
        for comparison in ("disclosed-differences", "not-comparable"):
            with self.subTest(comparison=comparison):
                record = recorded()
                case = record["cases"][0]
                case["comparison"] = comparison
                self.reject(record, "invalid_sha256")
                case["differencesSha256"] = "3" * 64
                case["attempts"][0]["configurationSha256"] = "9" * 64
                self.assertEqual(CHECKER.validate_evidence(record)["status"], "RECORDED_STRUCTURE_VALID")

    def test_publication_requires_accepted_sketchbook_result(self) -> None:
        record = recorded()
        record["cases"][0]["attempts"][0]["publicationSha256"] = "3" * 64
        self.reject(record, "unexpected_publication")
        record = recorded()
        record["cases"][0]["attempts"][1]["publicationSha256"] = None
        self.assertEqual(CHECKER.validate_evidence(record)["attemptCount"], 6)
        record["cases"][0]["attempts"][1]["publicationSha256"] = "invalid"
        self.reject(record, "invalid_sha256")

    def test_failure_uncertainty_and_rejection_are_preserved(self) -> None:
        for outcome in ("failed", "uncertain", "rejected"):
            with self.subTest(outcome=outcome):
                record = recorded()
                attempt = record["cases"][0]["attempts"][1]
                attempt.update(outcome=outcome, publicationSha256=None)
                if outcome != "rejected":
                    attempt.update(resultSha256=None, reviewEvidenceSha256=None)
                self.assertEqual(CHECKER.validate_evidence(record)["attemptCount"], 6)

    def test_retry_requires_earlier_same_case_same_route(self) -> None:
        record = recorded()
        case = record["cases"][0]
        retry = copy.deepcopy(case["attempts"][0])
        retry.update(id="anchor-retry", retryOf=case["attempts"][0]["id"])
        case["attempts"].append(retry)
        self.assertEqual(CHECKER.validate_evidence(record)["attemptCount"], 7)
        for reference in (retry["id"], case["attempts"][1]["id"], "missing", {}):
            with self.subTest(reference=reference):
                retry["retryOf"] = reference
                self.reject(record, "invalid_retry_reference")

    def test_attempt_count_is_bounded(self) -> None:
        record = recorded()
        record["cases"][0]["attempts"] *= CHECKER.MAX_ATTEMPTS_PER_CASE
        self.reject(record, "invalid_attempt_count")

    def test_invalid_metrics_fail(self) -> None:
        for value in (-1, True, "0", float("nan"), float("inf"), 10**400, [], {}):
            for field in ("elapsedSeconds", "reviewSeconds", "cost"):
                with self.subTest(value=value, field=field):
                    record = recorded()
                    attempt = record["cases"][0]["attempts"][0]
                    if field == "cost":
                        attempt[field] = {"amount": value, "currency": "USD"}
                    else:
                        attempt[field] = value
                    self.reject(record, "invalid_metric")

    def test_currency_and_unknown_cost_are_consistent(self) -> None:
        for cost in ({"amount": None, "currency": "USD"}, {"amount": 0, "currency": None},
                     {"amount": 0, "currency": "usd"}, {"amount": 0, "currency": []}):
            with self.subTest(cost=cost):
                record = recorded()
                record["cases"][0]["attempts"][0]["cost"] = cost
                self.reject(record)

    def cli(self, path: Path, *args: str) -> tuple[int, dict]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = CHECKER.main([str(path), *args])
        return code, json.loads(output.getvalue())

    def test_cli_template_and_recorded_gate(self) -> None:
        self.assertEqual(self.cli(TEMPLATE)[0], 0)
        code, result = self.cli(TEMPLATE, "--require-recorded")
        self.assertEqual(code, 1)
        self.assertEqual(result["error"], "recorded_evidence_required")

    def test_cli_sanitizes_errors_and_rejects_bad_json(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private-secret-evidence.json"
            for payload in (b'{"secret":', b'\xff', b'{"x":1,"x":2}', b'{"x":NaN}',
                            b'{"x":Infinity}', b'[]', b'[' * 2000, b' ' * (CHECKER.MAX_BYTES + 1)):
                with self.subTest(payload=payload[:20]):
                    path.write_bytes(payload)
                    code, result = self.cli(path)
                    self.assertEqual(code, 1)
                    self.assertNotIn("private-secret", json.dumps(result))
                    self.assertNotIn(directory, json.dumps(result))
            path.unlink()
            self.assertEqual(self.cli(path)[0], 1)
            self.assertEqual(self.cli(Path(directory))[0], 1)

    def test_cli_does_not_modify_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.json"
            original = json.dumps(recorded()).encode()
            path.write_bytes(original)
            self.assertEqual(self.cli(path, "--require-recorded")[0], 0)
            self.assertEqual(path.read_bytes(), original)

    def test_symlink_rejected_without_privilege_requirement(self) -> None:
        with patch.object(Path, "is_file", return_value=True), patch.object(Path, "is_symlink", return_value=True):
            self.assertEqual(self.cli(Path("unopened-input.json"))[1]["error"], "input_not_regular_file")


if __name__ == "__main__":
    unittest.main()

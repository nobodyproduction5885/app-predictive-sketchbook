"""Post-import integrity regressions. All generation uses an offline test double."""
from __future__ import annotations

import io
import json
import threading
import time
import zipfile

import pytest
from PIL import Image

from conftest import png
from sketchbook.errors import AppError
from sketchbook.jobs import Jobs
from sketchbook.media import deterministic_zip
from sketchbook.models import GenerationPlan, JobSubmit, PublishRequest, SettingsPatch
from sketchbook.packages import import_package, publish_asset, validate_package
from sketchbook.providers import ProviderOutput
from sketchbook.store import ProjectStore, canonical, digest


class ProviderDouble:
    def __init__(self):
        self.calls = []

    def openai(self, plan, prompt, reference):
        self.calls.append((plan.model, prompt))
        return ProviderOutput(png(), "image/png", {"origin": "synthetic-test-fixture"})


@pytest.fixture
def controller(book):
    provider = ProviderDouble()
    jobs = Jobs(book[0], provider)
    jobs.secrets.set("openai", "synthetic-test-credential")
    jobs.update_settings(SettingsPatch(cloud_enabled=True, session_budget_cents=200))
    try:
        yield jobs, provider
    finally:
        jobs.shutdown()


def approved_request(book, jobs):
    plan = GenerationPlan(
        kind="anchor", provider="openai", asset_id=book[3],
        expected_revision=book[2].asset(book[3])["revision"], direction="Draw the same owl",
        reservation_cents=50, acknowledge_external_processing=True,
    )
    resolved = jobs.plan(book[1], plan)
    return JobSubmit(plan=GenerationPlan.model_validate(resolved["plan"]),
                     plan_hash=resolved["plan_hash"], idempotency_key="review-regression")


def wait_for_result(jobs, identifier):
    for _ in range(300):
        result = jobs.get(identifier)
        if result["state"] not in {"queued", "submitting", "running", "processing", "cancel_requested"}:
            return result
        time.sleep(0.01)
    raise AssertionError("Offline test job did not finish")


@pytest.mark.parametrize("field,value", [
    ("resolved_prompt", "This prompt was never approved"),
    ("model", "unapproved-model"),
])
def test_submission_executes_the_server_resolved_plan(book, controller, field, value):
    jobs, provider = controller
    request = approved_request(book, jobs)
    expected_model, expected_prompt = request.plan.model, request.plan.resolved_prompt
    setattr(request.plan, field, value)
    result = wait_for_result(jobs, jobs.submit(book[1], request)["id"])
    assert result["state"] == "awaiting_review"
    assert digest(canonical(result["plan"]).encode()) == result["plan_hash"]
    assert provider.calls == [(expected_model, expected_prompt)]


@pytest.mark.parametrize("state,cached,remote,expected,reservation", [
    ("cancel_requested", False, None, "outcome_unknown", 50),
    ("cancel_requested", False, {"request_id": "known"}, "resume_required", 50),
    ("cancel_requested", True, None, "resume_required", 50),
    ("queued", True, None, "resume_required", 50),
    ("queued", False, None, "cancelled", 0),
    ("processing", False, None, "outcome_unknown", 50),
])
def test_restart_preserves_submission_uncertainty(book, controller, monkeypatch,
                                                  state, cached, remote, expected, reservation):
    jobs, provider = controller
    monkeypatch.setattr(jobs, "_launch", lambda identifier: None)
    identifier = jobs.submit(book[1], approved_request(book, jobs))["id"]
    jobs.update(identifier, state=state, remote=remote)
    if cached:
        jobs._save_output(identifier, ProviderOutput(png(), "image/png", {"origin": "synthetic-test-fixture"}))
    jobs.shutdown()
    recovered = Jobs(book[0], provider)
    try:
        record = recovered.get(identifier)
        assert record["state"] == expected
        assert record["reservation"] == reservation
        assert not provider.calls
    finally:
        recovered.shutdown()


def test_resume_never_resubmits_after_cached_output_disappears(book, controller, monkeypatch):
    jobs, provider = controller
    monkeypatch.setattr(jobs, "_launch", lambda identifier: None)
    identifier = jobs.submit(book[1], approved_request(book, jobs))["id"]
    jobs._save_output(identifier, ProviderOutput(png(), "image/png", {"origin": "synthetic-test-fixture"}))
    jobs.update(identifier, state="resume_required")
    monkeypatch.setattr(jobs, "_launch", Jobs._launch.__get__(jobs))
    scheduled = []
    monkeypatch.setattr(jobs.executor, "submit", lambda fn, *args: scheduled.append((fn, args)))
    jobs.resume(identifier)
    (jobs.result_dir / (identifier + ".zip")).unlink()
    fn, args = scheduled.pop()
    fn(*args)
    record = jobs.get(identifier)
    assert not provider.calls
    assert record["state"] == "outcome_unknown"
    assert record["reservation"] == 50


def published_files(book):
    store, asset_id = book[2], book[3]
    result = publish_asset(store, asset_id, PublishRequest(
        expected_revision=store.asset(asset_id)["revision"], version="1.0.0",
        clip_ids=[], rights_acknowledged=True,
    ))
    with store.connection() as db:
        archive = db.execute("SELECT archive FROM publications WHERE id=?", (result["id"],)).fetchone()[0]
    with zipfile.ZipFile(io.BytesIO(archive)) as source:
        return {name: source.read(name) for name in source.namelist()}


def repack(files):
    files["files.json"] = canonical({
        name: {"sha256": digest(data), "size": len(data)}
        for name, data in files.items() if name != "files.json"
    }).encode()
    return deterministic_zip(files)


@pytest.mark.parametrize("extra", [b"not an image", png((210, 120, 70, 255))])
def test_package_rejects_unreferenced_media_atomically(book, extra):
    files = published_files(book)
    files[f"media/{digest(extra)}.png"] = extra
    before = book[2].state()
    with pytest.raises(AppError):
        import_package(book[2], repack(files))
    assert book[2].state() == before


def test_package_rejects_jpeg_disguised_as_png(book):
    files = published_files(book)
    manifest = json.loads(files["manifest.json"])
    output = io.BytesIO()
    Image.new("RGB", (64, 64)).save(output, format="JPEG")
    jpeg = output.getvalue()
    files.pop(f"media/{manifest['anchor_hash']}.png")
    manifest["anchor_hash"] = digest(jpeg)
    files[f"media/{digest(jpeg)}.png"] = jpeg
    files["manifest.json"] = canonical(manifest).encode()
    with pytest.raises(AppError):
        validate_package(repack(files))


@pytest.mark.parametrize("provenance", [b"not json", b"[]", b'{"records":"wrong","private_details_included":false}'])
def test_package_rejects_invalid_provenance(book, provenance):
    files = published_files(book)
    files["provenance.json"] = provenance
    with pytest.raises(AppError):
        validate_package(repack(files))


def test_valid_package_round_trip_still_works(book, tmp_path):
    data = repack(published_files(book))
    imported = import_package(book[2], data)
    assert book[2].asset(imported)["anchor_id"]
    snapshot = tmp_path / "round-trip.pskb"
    book[2].backup(snapshot)
    ProjectStore.validate_import(snapshot)


@pytest.mark.parametrize("defaults", [[], {"unknown-class": {}}, {"character.2d": {"fps": "24"}}])
def test_project_import_validates_class_defaults(book, tmp_path, defaults):
    snapshot = tmp_path / "untrusted.pskb"
    book[2].backup(snapshot)
    with ProjectStore(snapshot).connection(True) as db:
        db.execute("UPDATE meta SET value=? WHERE key='class_defaults'", (canonical(defaults),))
    with pytest.raises(AppError):
        ProjectStore.validate_import(snapshot)


def test_publication_validates_before_committing(book, monkeypatch):
    import sketchbook.packages as packages
    before = book[2].state()
    def reject(_archive):
        raise AppError("Synthetic publication validation failure")
    monkeypatch.setattr(packages, "validate_package", reject)
    with pytest.raises(AppError):
        publish_asset(book[2], book[3], PublishRequest(
            expected_revision=book[2].asset(book[3])["revision"], version="1.0.0",
            clip_ids=[], rights_acknowledged=True,
        ))
    assert book[2].state() == before

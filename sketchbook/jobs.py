from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .errors import AppError, Conflict, UnknownOutcome
from .media import decode_video, diagnostics, executable, normalize_image, protect_outside
from .models import GenerationPlan, JobSubmit, SettingsPatch
from .providers import FAL_MODEL, LocalCancellation, ProviderOutput, ProviderService, comfy_origin, validate_workflow
from .secrets import SecretStore
from .store import Workspace, canonical, digest, new_id

ACTIVE_STATES = {"queued", "submitting", "running", "processing", "cancel_requested"}


class Jobs:
    def __init__(self, workspace: Workspace, provider: ProviderService | None = None):
        self.workspace = workspace
        self.path = workspace.root / "control.sqlite"
        self.lock = threading.RLock()
        self.secrets = SecretStore(workspace.root)
        self.provider = provider or ProviderService(self.secrets)
        self.result_dir = workspace.root / "job-results"
        self.result_dir.mkdir(exist_ok=True)
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="sketchbook")
        self.cancels: dict[str, threading.Event] = {}
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs(
                  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, idempotency_key TEXT NOT NULL,
                  plan_hash TEXT NOT NULL, plan TEXT NOT NULL, state TEXT NOT NULL,
                  reservation INTEGER NOT NULL, remote TEXT, output TEXT, error TEXT,
                  created REAL NOT NULL, updated REAL NOT NULL, UNIQUE(project_id,idempotency_key));
            """)
            db.execute("INSERT OR IGNORE INTO settings VALUES ('config',?)", (canonical(SettingsPatch().model_dump()),))
            for kind in ["anchor", "motion"]:
                db.execute("INSERT OR IGNORE INTO settings VALUES (?, 'null')", (f"workflow_{kind}",))
            # Inspect durable evidence BEFORE releasing an allocation. In particular,
            # a queued resumption can already have a paid result in the local cache.
            rows = db.execute("SELECT id,state,remote,reservation FROM jobs WHERE state IN "
                              "('queued','submitting','running','processing','cancel_requested',"
                              "'outcome_unknown','resume_required')").fetchall()
            for row in rows:
                cached = self._cached_output(row["id"])
                if row["remote"] is not None or cached is not None:
                    state = "resume_required"
                    message = "Application restarted; resume retrieval/processing without a new submission."
                    reservation = row["reservation"]
                elif row["state"] == "queued":
                    state = "cancelled"
                    message = "Application restarted before submission; allocation released."
                    reservation = 0
                else:
                    state = "outcome_unknown"
                    message = "Application restarted; provider outcome is unresolved. No request was resubmitted."
                    reservation = row["reservation"]
                db.execute("UPDATE jobs SET state=?,error=?,reservation=?,updated=? WHERE id=?",
                           (state, message, reservation, time.time(), row["id"]))
            db.commit()

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            connection = sqlite3.connect(self.path, timeout=15)
            connection.row_factory = sqlite3.Row
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    def config(self) -> dict:
        with self.db() as db:
            return json.loads(db.execute("SELECT value FROM settings WHERE key='config'").fetchone()[0])

    def settings(self) -> dict:
        config = self.config()
        with self.db() as db:
            reserved = db.execute("SELECT COALESCE(SUM(reservation),0) FROM jobs").fetchone()[0]
        return {**config, "allocated_cents": reserved,
                "credentials": {p: self.secrets.available(p) for p in ["openai", "fal"]},
                "credential_storage": "Windows DPAPI" if os.name == "nt" else "session memory / environment",
                "workflows": {kind: self.workflow(kind) is not None for kind in ["anchor", "motion"]}}

    def update_settings(self, specification: SettingsPatch) -> dict:
        comfy_origin(specification.comfy_url)
        if any("\n" in name or "\r" in name for name in [specification.ffmpeg, specification.ffprobe]):
            raise AppError("Invalid tool path.")
        with self.db() as db:
            db.execute("UPDATE settings SET value=? WHERE key='config'", (canonical(specification.model_dump()),))
        return self.settings()

    def workflow(self, kind: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (f"workflow_{kind}",)).fetchone()
        return json.loads(row[0]) if row else None

    def save_workflow(self, value: dict) -> dict:
        profile = validate_workflow(value)
        with self.db() as db:
            db.execute("UPDATE settings SET value=? WHERE key=?", (canonical(profile), f"workflow_{profile['kind']}"))
        return {"kind": profile["kind"], "hash": digest(canonical(profile).encode())}

    def plan(self, project_id: str, specification: GenerationPlan) -> dict:
        store = self.workspace.get(project_id)
        asset = store.asset(specification.asset_id)
        if asset["revision"] != specification.expected_revision:
            raise Conflict()
        config = self.config()
        plan = specification.model_copy(deep=True)
        if plan.reference_id:
            anchor = store.anchor(plan.reference_id)
            if anchor["asset_id"] != plan.asset_id or anchor["status"] != "approved":
                raise AppError("Use an approved reference belonging to this asset.")
        if plan.provider == "openai":
            plan.model = config["openai_model"]
        elif plan.provider == "fal":
            plan.model = FAL_MODEL
        else:
            profile = self.workflow(plan.kind)
            if not profile:
                raise AppError("Import a reviewed ComfyUI API workflow profile in Settings first.", "workflow_missing", 409)
            plan.model = "comfyui-reviewed-workflow"
            plan.workflow_hash = digest(canonical(profile).encode())
            if plan.kind == "anchor" and plan.reference_id and "image" not in profile["bindings"]:
                raise AppError("This ComfyUI anchor workflow does not bind a reference image.")
        prompt = f"{store.metadata()['style']}\nSubject: {asset['description']}\nIdentity: {asset['identity']}\nDirection: {plan.direction}"
        if plan.kind == "motion":
            prompt += "\nSubtle coherent sketch motion; preserve subject identity and composition."
        if plan.loop_requested:
            prompt += "\nReturn to the starting pose for a loop."
        plan.resolved_prompt = prompt
        warnings = []
        if plan.loop_requested:
            warnings.append("Loop return is requested as guidance, not guaranteed by this generation profile.")
        if plan.provider == "fal":
            warnings.append("Motion generation is opaque video; transparency must be prepared separately.")
        if plan.provider == "comfyui":
            warnings.append("The reviewed workflow controls output dimensions and duration. Its node settings are not silently rewritten.")
        if plan.provider != "comfyui":
            warnings.append("Inputs leave this device. Reservation is a user-set allocation, not a quoted provider price or billing cap.")
        warnings.append("Visual identity and instruction completion require human review.")
        if plan.editable_region:
            warnings.append("Outside-region pixels will be restored from a resized anchor. This may create seams or block intended motion.")
        resolved = plan.model_dump()
        return {"plan": resolved, "plan_hash": digest(canonical(resolved).encode()), "warnings": warnings,
                "beats": [part.strip() for part in plan.direction.replace(" then ", ", ").split(",") if part.strip()],
                "duration_seconds": plan.settings.frames / plan.settings.fps}

    def get(self, identifier: str) -> dict:
        with self.db() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise AppError("Job not found.", "not_found", 404)
        result = dict(row)
        for key in ["plan", "remote", "output"]:
            result[key] = json.loads(result[key]) if result[key] else None
        result["can_resume"] = result["state"] in {"resume_required", "failed", "cancelled"} and bool(
            result["remote"] or (self.result_dir / (identifier + ".zip")).is_file())
        return result

    def list(self, project_id: str | None = None) -> list[dict]:
        with self.db() as db:
            rows = db.execute("SELECT id FROM jobs " + ("WHERE project_id=? " if project_id else "") + "ORDER BY created DESC LIMIT 100",
                              (project_id,) if project_id else ()).fetchall()
        return [self.get(row[0]) for row in rows]

    def update(self, identifier: str, **values: object) -> None:
        if set(values) - {"state", "remote", "output", "error", "reservation"}:
            raise ValueError("Unknown job field")
        values["updated"] = time.time()
        for key in ["remote", "output"]:
            if key in values and values[key] is not None:
                values[key] = canonical(values[key])
        with self.db() as db:
            db.execute("UPDATE jobs SET " + ",".join(f"{key}=?" for key in values) + " WHERE id=?", [*values.values(), identifier])

    def submit(self, project_id: str, request: JobSubmit) -> dict:
        # Idempotent retries return the original job, even after its result changed the asset revision.
        with self.db() as db:
            existing = db.execute("SELECT id,plan_hash FROM jobs WHERE project_id=? AND idempotency_key=?",
                                  (project_id, request.idempotency_key)).fetchone()
            if existing:
                if existing["plan_hash"] != request.plan_hash:
                    raise Conflict("An idempotency key cannot be reused for a different plan.")
                return self.get(existing["id"])
        resolved = self.plan(project_id, request.plan)
        if resolved["plan_hash"] != request.plan_hash:
            raise Conflict("The provider settings changed. Review a fresh generation plan.")
        # Only server-resolved bytes covered by the approved hash may be stored
        # or executed. Caller-supplied derived fields are never authoritative.
        plan = GenerationPlan.model_validate(resolved["plan"])
        config = self.config()
        if plan.kind == "motion":
            executable(config["ffmpeg"])
            executable(config["ffprobe"])
        if plan.provider != "comfyui":
            if not config["cloud_enabled"] or not plan.acknowledge_external_processing:
                raise AppError("Enable cloud generation and acknowledge external processing before submission.", "authorization_required", 403)
            if plan.reservation_cents <= 0:
                raise AppError("Set a positive cost allocation for this paid request.")
            self.secrets.get(plan.provider)
        identifier = new_id("job")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            # Recheck after acquiring the writer lock to prevent simultaneous duplicate requests.
            existing = db.execute("SELECT id,plan_hash FROM jobs WHERE project_id=? AND idempotency_key=?",
                                  (project_id, request.idempotency_key)).fetchone()
            if existing:
                if existing["plan_hash"] != request.plan_hash:
                    raise Conflict("Idempotency key collision.")
                return self.get(existing["id"])
            allocated = db.execute("SELECT COALESCE(SUM(reservation),0) FROM jobs").fetchone()[0]
            amount = plan.reservation_cents if plan.provider != "comfyui" else 0
            if amount + allocated > config["session_budget_cents"]:
                raise AppError("This request exceeds your local cumulative allocation limit. Review Settings.", "budget_exceeded", 403)
            db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                       (identifier, project_id, request.idempotency_key, request.plan_hash, canonical(plan.model_dump()),
                        "queued", amount, None, None, None, time.time(), time.time()))
        self._launch(identifier)
        return self.get(identifier)

    def _launch(self, identifier: str, resume_only: bool = False) -> None:
        with self.lock:
            if identifier in self.cancels:
                raise Conflict("This job is already running locally.")
            cancel = threading.Event()
            self.cancels[identifier] = cancel
            # A resumption is not an unsubmitted job. Keep that distinction
            # durable even while waiting for an executor thread.
            state = ("running" if self.get(identifier)["remote"] else "processing") if resume_only else "queued"
            self.update(identifier, state=state, error=None)
        self.executor.submit(self._run, identifier, cancel, resume_only)

    def cancel(self, identifier: str) -> dict:
        job = self.get(identifier)
        with self.lock:
            if identifier in self.cancels:
                self.cancels[identifier].set()
                self.update(identifier, state="cancel_requested")
            elif job["state"] in {"resume_required", "outcome_unknown"}:
                # Preserve uncertainty and cost reservations; do not fabricate remote cancellation.
                self.update(identifier, error="Local waiting is stopped. Remote outcome remains unresolved.")
        return self.get(identifier)

    def resume(self, identifier: str) -> dict:
        job = self.get(identifier)
        if job["state"] not in {"resume_required", "failed", "cancelled"} or not (job["remote"] or self._cached_output(identifier)):
            raise AppError("Only a job with a known remote request can resume without resubmission.", "resume_unavailable", 409)
        self._launch(identifier, resume_only=True)
        return self.get(identifier)

    def _run(self, identifier: str, cancel: threading.Event, resume_only: bool = False) -> None:
        job = self.get(identifier)
        remote = job["remote"]
        cached = None
        submission_started = resume_only or bool(remote)
        try:
            cached = self._cached_output(identifier)
            submission_started = submission_started or cached is not None
            if resume_only and not remote and cached is None:
                raise AppError("Saved result is missing or damaged. Recovery cannot submit a new provider request.",
                               "recovery_evidence_missing", 409)
            if digest(canonical(job["plan"]).encode()) != job["plan_hash"]:
                raise AppError("Stored generation plan failed its approval integrity check.", "plan_integrity", 409)
            plan = GenerationPlan.model_validate(job["plan"])
            store = self.workspace.get(job["project_id"])
            config = self.config()
            asset = store.asset(plan.asset_id)
            if cancel.is_set():
                self.update(identifier, state="cancelled", reservation=0 if not submission_started else job["reservation"])
                return
            if not remote and not cached and asset["revision"] != plan.expected_revision:
                raise Conflict("The asset changed while this request was queued. Review a fresh plan.")
            reference = store.media(store.anchor(plan.reference_id)["media_hash"])[0] if plan.reference_id else None
            prompt = plan.resolved_prompt
            if cached:
                output = cached
            if not remote and not cached:
                if plan.provider != "comfyui" and not config["cloud_enabled"]:
                    raise AppError("Cloud generation was disabled before submission.", "authorization_required", 403)
                self.update(identifier, state="submitting")
                submission_started = True
                if plan.provider == "openai":
                    output = self.provider.openai(plan, prompt, reference)
                elif plan.provider == "fal":
                    remote = self.provider.fal_submit(plan, prompt, reference or b"")
                    self.update(identifier, remote=remote)
                else:
                    profile = self.workflow(plan.kind)
                    if not profile or digest(canonical(profile).encode()) != plan.workflow_hash:
                        submission_started = False
                        raise Conflict("The ComfyUI workflow changed before submission.")
                    remote = self.provider.comfy_submit(profile, config["comfy_url"], prompt, reference, plan.settings.seed, identifier)
                    self.update(identifier, remote=remote)
            if remote and not cached:
                self.update(identifier, state="running")
                output = (self.provider.fal_wait(remote, cancel) if plan.provider == "fal"
                          else self.provider.comfy_wait(remote, cancel))
            if not cached:
                self._save_output(identifier, output)
                cached = output
            if cancel.is_set():
                raise LocalCancellation()
            self.update(identifier, state="processing")
            if (plan.kind == "anchor") != output.media_type.startswith("image/"):
                raise AppError("Provider output does not match the requested image/motion operation.", "provider_response")
            provenance = {**output.metadata, "plan": plan.model_dump(), "plan_hash": job["plan_hash"],
                          "job_id": identifier, "source_anchor": plan.reference_id, "source_revision": plan.expected_revision}
            # Reconciliation can download twice, but must not create duplicate candidates.
            prior = next((item for item in store.state()["anchors" if plan.kind == "anchor" else "clips"]
                          if item["provenance"].get("job_id") == identifier), None)
            if prior:
                result = {"kind": plan.kind, "id": prior["id"]}
            elif output.media_type.startswith("image/"):
                anchor = store.add_anchor(plan.asset_id, normalize_image(output.data), provenance)
                result = {"kind": "anchor", "id": anchor["id"]}
            else:
                images, ticks, metadata = decode_video(output.data, plan.settings.fps, plan.settings.cadence,
                                                       config["ffmpeg"], config["ffprobe"])
                if plan.editable_region and reference:
                    images = protect_outside(images, reference, plan.editable_region)
                if cancel.is_set():
                    raise LocalCancellation()
                quality = diagnostics(images)
                clip = store.add_clip(plan.asset_id, images, ticks, plan.settings.fps, plan.direction[:100],
                                      {**provenance, "normalization": metadata},
                                      {"diagnostics": quality, "loop_requested": plan.loop_requested})
                result = {"kind": "motion", "id": clip["id"]}
            self.update(identifier, state="awaiting_review", output=result, error=None)
        except UnknownOutcome as error:
            self.update(identifier, state="outcome_unknown", error=str(error))
        except LocalCancellation as error:
            self.update(identifier, state="cancelled", error=str(error))
        except AppError as error:
            self.update(identifier, state="resume_required" if (remote or cached) else ("outcome_unknown" if resume_only else "failed"), error=str(error),
                        reservation=job["reservation"] if submission_started else 0)
        except Exception:
            self.update(identifier, state="resume_required" if (remote or cached) else ("outcome_unknown" if submission_started else "failed"),
                        error="The operation did not complete. Original media is preserved. No request was resubmitted.",
                        reservation=job["reservation"] if submission_started else 0)
        finally:
            with self.lock:
                self.cancels.pop(identifier, None)

    def _save_output(self, identifier: str, output: ProviderOutput) -> None:
        from .media import deterministic_zip
        data = deterministic_zip({"media.bin": output.data, "metadata.json": canonical({
            "media_type": output.media_type, "metadata": output.metadata, "sha256": digest(output.data)
        }).encode()})
        staged = self.result_dir / (identifier + ".tmp")
        staged.write_bytes(data)
        os.replace(staged, self.result_dir / (identifier + ".zip"))

    def _cached_output(self, identifier: str) -> ProviderOutput | None:
        import zipfile
        path = self.result_dir / (identifier + ".zip")
        if not path.exists():
            return None
        try:
            with zipfile.ZipFile(path) as archive:
                meta = json.loads(archive.read("metadata.json"))
                blob = archive.read("media.bin")
                if digest(blob) != meta["sha256"]:
                    return None
                return ProviderOutput(blob, meta["media_type"], meta["metadata"])
        except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile):
            return None

    def shutdown(self) -> None:
        with self.lock:
            for cancel in self.cancels.values():
                cancel.set()
        self.executor.shutdown(wait=False, cancel_futures=True)

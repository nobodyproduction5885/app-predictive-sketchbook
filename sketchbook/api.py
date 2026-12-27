from __future__ import annotations

import asyncio
import errno
import io
import json
import secrets
import tempfile
import threading
from time import monotonic
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from .errors import AppError, Conflict
from .jobs import Jobs
from .media import contact_sheet, decode_video, diagnostics, encode_clip, frames_zip, normalize_image
from .models import (AnchorPoint, AssetCreate, AssetPatch, ClipEdit, GenerationPlan, JobSubmit,
                     ProjectCreate, PublishRequest, ReviewRequest, SettingsPatch, StrictModel, safe_name)
from .packages import assess_package, import_package, publish_asset, validate_package
from .sample import create_sample
from .store import Workspace, canonical
from .workorders import AssetRequest, resolve_asset_request

MAX_UPLOAD = 512 * 1024 * 1024


def _storage_full(error: OSError) -> bool:
    full_errnos = {errno.ENOSPC}
    quota = getattr(errno, "EDQUOT", None)
    if quota is not None:
        full_errnos.add(quota)
    return error.errno in full_errnos or getattr(error, "winerror", None) in {39, 112}


class CredentialRequest(StrictModel):
    provider: Literal["openai", "fal"]
    key: str = Field(min_length=1, max_length=2048)


class PointsRequest(StrictModel):
    expected_revision: int = Field(ge=0)
    anchors: list[AnchorPoint] = Field(max_length=24)


class RevisionRequest(StrictModel):
    expected_revision: int = Field(ge=0)


async def bounded_body(request: Request, limit: int = MAX_UPLOAD) -> bytes:
    result = bytearray()
    async for chunk in request.stream():
        result.extend(chunk)
        if len(result) > limit:
            raise AppError("Upload exceeds the allowed size.", "upload_limit", 413)
    return bytes(result)


def download(data: bytes, name: str, mime: str = "application/octet-stream", headers: dict | None = None) -> Response:
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"',
                    "Cache-Control": "no-store", **(headers or {})})


def create_app(root: Path, web_root: Path | None = None, port: int = 3178, testing: bool = False) -> FastAPI:
    workspace = Workspace(root)
    jobs = Jobs(workspace)
    csrf = secrets.token_urlsafe(32)
    candidate_plans: dict[str, dict] = {}
    ticket_lock = threading.Lock()
    ticket_ttl_seconds = 900
    ticket_limit = 128

    def get_candidate_ticket(ticket: str) -> dict:
        with ticket_lock:
            now = monotonic()
            for key, binding in list(candidate_plans.items()):
                if binding["expires_at"] <= now:
                    candidate_plans.pop(key, None)
            binding = candidate_plans.get(ticket)
            if binding is None:
                raise AppError("Candidate ticket is unknown, expired or already used. Replan the request.",
                               "candidate_ticket_invalid", 409)
            return binding.copy()

    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    if testing:
        allowed_hosts.add("testserver")
        allowed_origins.add("http://testserver")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        jobs.shutdown()

    app = FastAPI(title="Predictive Sketchbook", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.workspace = workspace
    app.state.jobs = jobs
    app.state.candidate_plans = candidate_plans

    @app.middleware("http")
    async def trust_boundary(request: Request, call_next):
        if request.headers.get("host") not in allowed_hosts:
            return JSONResponse({"message": "Invalid local host.", "code": "host_denied"}, 403)
        if request.headers.get("origin") and request.headers["origin"] not in allowed_origins:
            return JSONResponse({"message": "Cross-origin access denied.", "code": "origin_denied"}, 403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"message": "Cross-site access denied.", "code": "origin_denied"}, 403)
        if request.url.path.startswith("/api/") and request.url.path != "/api/bootstrap":
            if not secrets.compare_digest(request.cookies.get("pskb_session", ""), csrf):
                return JSONResponse({"message": "Refresh the app to establish a local session.", "code": "session_required"}, 401)
            if request.method not in {"GET", "HEAD"} and not secrets.compare_digest(request.headers.get("x-sketchbook-token", ""), csrf):
                return JSONResponse({"message": "Missing local request token.", "code": "token_required"}, 403)
        content_length = request.headers.get("content-length")
        try:
            if content_length and (int(content_length) < 0 or int(content_length) > MAX_UPLOAD):
                return JSONResponse({"message": "Upload is too large.", "code": "upload_limit"}, 413)
        except ValueError:
            return JSONResponse({"message": "Invalid content length.", "code": "invalid_request"}, 400)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AppError)
    async def domain_error(_request: Request, error: AppError):
        return JSONResponse({"message": str(error), "code": error.code}, status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, error: RequestValidationError):
        # Pydantic input payloads can contain credentials: never echo them.
        messages = [".".join(str(part) for part in item["loc"]) + ": " + item["msg"] for item in error.errors()]
        return JSONResponse({"message": "; ".join(messages), "code": "validation_error"}, 422)

    @app.get("/api/bootstrap")
    def bootstrap():
        response = JSONResponse({"token": csrf, "projects": workspace.list_projects(), "settings": jobs.settings(),
                                 "version": "0.1.0", "native_shell": False,
                                 "workspace_id": workspace.authority_id})
        response.set_cookie("pskb_session", csrf, httponly=True, samesite="strict", path="/")
        return response

    @app.get("/api/projects")
    def projects():
        return workspace.list_projects()

    @app.post("/api/projects")
    def project_create(specification: ProjectCreate):
        identifier, store = workspace.create(specification)
        return {"id": identifier, **store.state()}

    @app.post("/api/sample")
    def sample():
        return {"id": create_sample(workspace)}

    @app.post("/api/projects/import")
    async def project_import(request: Request):
        data = await bounded_body(request)
        try:
            identifier = await asyncio.to_thread(workspace.import_project, data)
        except OSError as error:
            if _storage_full(error):
                raise AppError(
                    "The local workspace is out of storage space. Free some space and try again.",
                    "storage_full",
                    507,
                ) from None
            raise
        return {"id": identifier}

    @app.get("/api/projects/{project_id}")
    def state(project_id: str):
        return {"id": project_id, **workspace.get(project_id).state(), "jobs": jobs.list(project_id)}

    @app.get("/api/projects/{project_id}/backup")
    def backup(project_id: str):
        store = workspace.get(project_id)
        with tempfile.TemporaryDirectory(prefix="pskb-snapshot-") as temporary:
            path = Path(temporary) / "snapshot.pskb"
            store.backup(path)
            return download(path.read_bytes(), safe_name(store.metadata()["title"]) + ".pskb")

    @app.get("/api/projects/{project_id}/schema")
    def schema_export(project_id: str):
        store = workspace.get(project_id)
        return download(canonical({"schema": "sketchbook-authoring/v1", **store.state()}).encode(), "authoring.json", "application/json")

    @app.post("/api/projects/{project_id}/assets")
    def create_asset(project_id: str, specification: AssetCreate):
        return workspace.get(project_id).add_asset(specification)

    @app.patch("/api/projects/{project_id}/assets/{asset_id}")
    def update_asset(project_id: str, asset_id: str, specification: AssetPatch):
        return workspace.get(project_id).patch_asset(asset_id, specification)

    @app.post("/api/projects/{project_id}/assets/{asset_id}/undo")
    def undo_asset(project_id: str, asset_id: str, specification: RevisionRequest):
        workspace.get(project_id).undo_metadata(asset_id, specification.expected_revision)
        return {"ok": True}

    @app.post("/api/projects/{project_id}/assets/{asset_id}/anchors/points")
    def anchor_points(project_id: str, asset_id: str, specification: PointsRequest):
        if len({point.name for point in specification.anchors}) != len(specification.anchors):
            raise AppError("Anchor names must be unique.")
        workspace.get(project_id).set_anchors(asset_id, [point.model_dump() for point in specification.anchors], specification.expected_revision)
        return {"ok": True}

    @app.post("/api/projects/{project_id}/assets/{asset_id}/anchors/import")
    async def import_anchor(project_id: str, asset_id: str, request: Request):
        data = await bounded_body(request, 32 * 1024 * 1024)
        normalized = await asyncio.to_thread(normalize_image, data)
        return workspace.get(project_id).add_anchor(asset_id, normalized, {"origin": "user-import", "rights": "pending"})

    @app.post("/api/projects/{project_id}/assets/{asset_id}/candidates/anchor")
    async def import_request_anchor_candidate(
        project_id: str,
        asset_id: str,
        request: Request,
        candidate_ticket: Annotated[str, Header(alias="X-Sketchbook-Candidate-Ticket", min_length=16, max_length=128)],
        candidate_source: Annotated[
            Literal["user-import", "assistant-generated", "external-generated", "local-generated"],
            Header(alias="X-Sketchbook-Candidate-Source"),
        ],
    ):
        binding = get_candidate_ticket(candidate_ticket)
        if binding["project_id"] != project_id or binding["asset_id"] != asset_id:
            raise AppError("Candidate ticket does not match the selected project and asset.",
                           "candidate_plan_mismatch", 409)
        if binding["representation"] != "static.rgba":
            raise AppError("This ticket is not for a static image candidate.",
                           "candidate_representation_mismatch", 409)
        data = await bounded_body(request, 32 * 1024 * 1024)
        normalized = await asyncio.to_thread(normalize_image, data)
        # The final ticket read, revision check, commit and consumption share one lock.
        # A concurrent use of this ticket cannot insert a second candidate.
        with ticket_lock:
            current = candidate_plans.get(candidate_ticket)
            if current is None or current["expires_at"] <= monotonic():
                candidate_plans.pop(candidate_ticket, None)
                raise AppError("Candidate ticket expired or was already used. Replan the request.",
                               "candidate_ticket_invalid", 409)
            provenance = {
                "origin": "asset-request-candidate",
                "source_origin": candidate_source,
                "request_schema": "asset-request/v1",
                "request_hash": current["request_hash"],
                "request_expected_revision": current["expected_revision"],
                "rights": "pending",
            }
            candidate = workspace.get(project_id).add_anchor(
                asset_id, normalized, provenance, expected_revision=current["expected_revision"]
            )
            candidate_plans.pop(candidate_ticket, None)
        return candidate

    @app.post("/api/projects/{project_id}/anchors/{anchor_id}/review")
    def review_anchor(project_id: str, anchor_id: str, specification: ReviewRequest):
        workspace.get(project_id).review_anchor(anchor_id, specification.status, specification.expected_revision, specification.notes)
        return {"ok": True}

    @app.get("/api/projects/{project_id}/media/{key}")
    def media(project_id: str, key: str):
        data, mime = workspace.get(project_id).media(key)
        return Response(data, media_type=mime)

    @app.post("/api/projects/{project_id}/assets/{asset_id}/clips/import")
    async def import_clip(project_id: str, asset_id: str, request: Request, fps: int = 24, cadence: int = 12):
        data = await bounded_body(request, 256 * 1024 * 1024)
        config = jobs.config()
        images, ticks, metadata = await asyncio.to_thread(decode_video, data, fps, cadence, config["ffmpeg"], config["ffprobe"])
        return workspace.get(project_id).add_clip(asset_id, images, ticks, fps, "Imported clip",
                                                   {"origin": "user-import", "normalization": metadata},
                                                   {"diagnostics": diagnostics(images)})

    @app.post("/api/projects/{project_id}/clips/{clip_id}/review")
    def review_clip(project_id: str, clip_id: str, specification: ReviewRequest):
        workspace.get(project_id).review_clip(clip_id, specification.status, specification.expected_revision, specification.notes)
        return {"ok": True}

    @app.post("/api/projects/{project_id}/clips/{clip_id}/derive")
    def derive_clip(project_id: str, clip_id: str, specification: ClipEdit):
        store = workspace.get(project_id)
        original = store.clip(clip_id)
        if store.asset(original["asset_id"])["revision"] != specification.expected_revision:
            raise Conflict()
        if not 0 <= specification.start < specification.end <= len(original["frames"]):
            raise AppError("Trim range must be inside the clip.")
        frames = original["frames"][specification.start:specification.end]
        if specification.reverse:
            frames = list(reversed(frames))
        if specification.ping_pong and len(frames) > 2:
            frames += list(reversed(frames[1:-1]))
        if len(frames) > 600 or sum(f["ticks"] * specification.hold for f in frames) > 3600:
            raise AppError("The derived clip exceeds supported duration limits.")
        images = [store.media(frame["hash"])[0] for frame in frames]
        return store.add_clip(original["asset_id"], images, [frame["ticks"] * specification.hold for frame in frames],
                              original["fps"], specification.name,
                              {"origin": "derived", "source_origin": original["provenance"].get("source_origin", original["provenance"].get("origin")),
                               "parent_clip": clip_id, "edit": specification.model_dump()},
                              {"entry_state": specification.entry_state, "exit_state": specification.exit_state,
                               "diagnostics": diagnostics(images), "loop_requested": specification.ping_pong})

    @app.post("/api/projects/{project_id}/clips/{clip_id}/frame-anchor/{index}")
    def frame_anchor(project_id: str, clip_id: str, index: int):
        store = workspace.get(project_id)
        clip = store.clip(clip_id)
        if not 0 <= index < len(clip["frames"]):
            raise AppError("Frame is outside the clip.")
        return store.add_anchor(clip["asset_id"], store.media(clip["frames"][index]["hash"])[0],
                                {"origin": "derived-frame", "source_origin": clip["provenance"].get("source_origin", clip["provenance"].get("origin")),
                                 "parent_clip": clip_id, "frame_index": index})

    @app.get("/api/projects/{project_id}/clips/{clip_id}/export/{kind}")
    def export_clip(project_id: str, clip_id: str, kind: str):
        store = workspace.get(project_id)
        clip = store.clip(clip_id)
        name = safe_name(clip["name"])
        if kind == "frames":
            return download(frames_zip(store, clip), name + "-frames.zip", "application/zip")
        if kind == "contact":
            return download(contact_sheet(store, clip), name + "-contact.png", "image/png")
        config = jobs.config()
        data, verification = encode_clip(store, clip, kind, config["ffmpeg"], config["ffprobe"])
        return download(data, name + "." + kind, {"mp4": "video/mp4", "webm": "video/webm", "gif": "image/gif"}[kind],
                        {"X-Export-Verification": canonical(verification)})

    @app.post("/api/projects/{project_id}/asset-requests/plan")
    def asset_request_plan(project_id: str, specification: AssetRequest):
        if specification.project_id != project_id:
            raise AppError("Asset request project does not match the target project.", "request_project_mismatch", 409)
        return {"plan": resolve_asset_request(specification, workspace.get(project_id).state())}

    @app.post("/api/projects/{project_id}/asset-requests/candidate-plan")
    def asset_candidate_plan(project_id: str, specification: AssetRequest):
        if specification.project_id != project_id:
            raise AppError("Asset request project does not match the target project.", "request_project_mismatch", 409)
        plan = resolve_asset_request(specification, workspace.get(project_id).state())
        if plan["representation"] != "static.rgba" or plan["execution"]["status"] != "candidate-required":
            raise AppError("This request cannot accept a static image candidate.", "candidate_not_ready", 409)
        with ticket_lock:
            now = monotonic()
            for key, binding in list(candidate_plans.items()):
                if binding["expires_at"] <= now:
                    candidate_plans.pop(key, None)
            if len(candidate_plans) >= ticket_limit:
                raise AppError("Too many pending candidate plans; retry after existing tickets expire.",
                               "candidate_plan_limit", 429)
            ticket = secrets.token_urlsafe(24)
            candidate_plans[ticket] = {
                "project_id": project_id,
                "asset_id": plan["asset"]["id"],
                "representation": plan["representation"],
                "request_hash": plan["request_hash"],
                "expected_revision": plan["asset"]["expected_revision"],
                "expires_at": now + ticket_ttl_seconds,
            }
        return {"plan": plan, "candidate_ticket": ticket}

    @app.post("/api/projects/{project_id}/plan")
    def generation_plan(project_id: str, specification: GenerationPlan):
        return jobs.plan(project_id, specification)

    @app.post("/api/projects/{project_id}/jobs")
    def submit(project_id: str, specification: JobSubmit):
        return jobs.submit(project_id, specification)

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str):
        return jobs.cancel(job_id)

    @app.post("/api/jobs/{job_id}/resume")
    def resume(job_id: str):
        return jobs.resume(job_id)

    @app.post("/api/projects/{project_id}/assets/{asset_id}/publish")
    def publish(project_id: str, asset_id: str, specification: PublishRequest):
        return publish_asset(workspace.get(project_id), asset_id, specification)

    @app.get("/api/projects/{project_id}/publications/{publication_id}")
    def publication_download(project_id: str, publication_id: str):
        store = workspace.get(project_id)
        with store.connection() as db:
            row = db.execute("SELECT archive,version FROM publications WHERE id=?", (publication_id,)).fetchone()
        if not row:
            raise AppError("Publication not found.", "not_found", 404)
        return download(row["archive"], publication_id + "-" + row["version"] + ".sketchasset", "application/zip")

    @app.post("/api/projects/{project_id}/packages/import")
    async def package_import(project_id: str, request: Request):
        data = await bounded_body(request)
        identifier = await asyncio.to_thread(import_package, workspace.get(project_id), data)
        return {"id": identifier}

    @app.post("/api/packages/validate")
    async def package_validate(request: Request):
        manifest, readiness = await asyncio.to_thread(assess_package, await bounded_body(request))
        return {"valid": True, "manifest": manifest, "readiness": readiness}

    @app.get("/api/settings")
    def settings():
        return jobs.settings()

    @app.put("/api/settings")
    def settings_update(specification: SettingsPatch):
        return jobs.update_settings(specification)

    @app.post("/api/credentials")
    def credentials(specification: CredentialRequest):
        jobs.secrets.set(specification.provider, specification.key)
        return {"stored": True, "storage": jobs.settings()["credential_storage"]}

    @app.delete("/api/credentials/{provider}")
    def credentials_delete(provider: str):
        jobs.secrets.delete(provider)
        return {"deleted": True}

    @app.post("/api/workflows")
    async def workflow_upload(request: Request):
        try:
            profile = json.loads(await bounded_body(request, 128_000))
        except (ValueError, UnicodeDecodeError) as error:
            raise AppError("Import a JSON workflow profile.") from error
        return jobs.save_workflow(profile)

    @app.get("/api/health")
    def health():
        import shutil
        config = jobs.config()
        return {"status": "ok", "ffmpeg_available": bool(shutil.which(config["ffmpeg"])),
                "ffprobe_available": bool(shutil.which(config["ffprobe"])), "generation_requires_configuration": True}

    if web_root and web_root.is_dir():
        app.mount("/", StaticFiles(directory=web_root, html=True), name="frontend")
    return app

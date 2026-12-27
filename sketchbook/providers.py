from __future__ import annotations

import base64
import copy
import json
import threading
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

import httpx

from .errors import AppError, UnknownOutcome
from .models import GenerationPlan
from .secrets import SecretStore
from .store import canonical, digest

FAL_MODEL = "fal-ai/wan/v2.2-5b/image-to-video"
FAL_ORIGIN = "https://queue.fal.run"
OPENAI_ORIGIN = "https://api.openai.com"


@dataclass
class ProviderOutput:
    data: bytes
    media_type: str
    metadata: dict


class LocalCancellation(AppError):
    def __init__(self):
        super().__init__("Local waiting stopped. An already running provider request may still incur costs.", "cancelled", 409)


def comfy_origin(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.username or parsed.password:
        raise AppError("ComfyUI must use http://127.0.0.1:<port> on this computer.")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment or not parsed.port:
        raise AppError("Use a bare loopback ComfyUI origin with an explicit port.")
    if not 1024 <= parsed.port <= 65535:
        raise AppError("ComfyUI port must be between 1024 and 65535.")
    return value.rstrip("/")


def queue_url(value: str) -> str:
    parsed = urlparse(value)
    if (parsed.scheme != "https" or parsed.netloc != "queue.fal.run" or parsed.username
            or not parsed.path.startswith("/fal-ai/wan/") or parsed.fragment):
        raise AppError("The provider returned an unexpected queue URL.", "provider_response")
    return value


def media_url(value: str) -> str:
    parsed = urlparse(value)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in {None, 443}
            or not (host == "fal.media" or host.endswith(".fal.media") or host == "storage.googleapis.com")):
        raise AppError("The provider returned a download outside its allowed media hosts.", "provider_response")
    return value


def checked_json(response: httpx.Response) -> dict:
    if not response.is_success:
        # Do not expose echoed prompts, request headers, keys, or arbitrary provider bodies.
        raise AppError(f"Provider returned HTTP {response.status_code}. Check account access, quota, and request support.",
                       "provider_http", 502)
    if len(response.content) > 64 * 1024 * 1024:
        raise AppError("Provider response exceeded the allowed size.", "provider_response")
    try:
        value = response.json()
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except ValueError as error:
        raise AppError("Provider returned malformed JSON.", "provider_response") from error


class ProviderService:
    def __init__(self, secrets: SecretStore, client_factory: Callable[[], httpx.Client] | None = None,
                 poll_seconds: float = 2):
        self.secrets = secrets
        self.client_factory = client_factory or (
            lambda: httpx.Client(timeout=httpx.Timeout(300, connect=20), follow_redirects=False, trust_env=False)
        )
        self.poll_seconds = poll_seconds

    def openai(self, plan: GenerationPlan, prompt: str, reference: bytes | None) -> ProviderOutput:
        headers = {"Authorization": f"Bearer {self.secrets.get('openai')}"}
        params = {"model": plan.model, "prompt": prompt, "n": 1, "size": "1024x1024",
                  "quality": plan.quality, "background": plan.background, "output_format": "png"}
        with self.client_factory() as client:
            try:
                if reference:
                    response = client.post(OPENAI_ORIGIN + "/v1/images/edits", headers=headers,
                                           data={k: str(v) for k, v in params.items()},
                                           files={"image": ("anchor.png", reference, "image/png")})
                else:
                    response = client.post(OPENAI_ORIGIN + "/v1/images/generations", headers=headers, json=params)
            except httpx.TransportError as error:
                raise UnknownOutcome() from error
            if response.status_code >= 500:
                raise UnknownOutcome()
            result = checked_json(response)
            try:
                data = base64.b64decode(result["data"][0]["b64_json"], validate=True)
            except (KeyError, IndexError, TypeError, ValueError) as error:
                raise AppError("The image provider returned no valid PNG payload.", "provider_response") from error
            return ProviderOutput(data, "image/png", {"provider": "openai", "model": plan.model,
                                  "request_id": response.headers.get("x-request-id"),
                                  "usage": result.get("usage"), "origin": "ai-generated"})

    def fal_submit(self, plan: GenerationPlan, prompt: str, reference: bytes) -> dict:
        payload = {
            "image_url": "data:image/png;base64," + base64.b64encode(reference).decode(),
            "prompt": prompt, "num_frames": plan.settings.frames, "frames_per_second": plan.settings.fps,
            "resolution": "720p", "aspect_ratio": "auto", "seed": plan.settings.seed,
            "enable_safety_checker": True, "enable_output_safety_checker": True,
            "enable_prompt_expansion": False, "interpolator_model": "none", "num_interpolated_frames": 0,
        }
        with self.client_factory() as client:
            try:
                response = client.post(FAL_ORIGIN + "/" + FAL_MODEL,
                                       headers={"Authorization": f"Key {self.secrets.get('fal')}"}, json=payload)
            except httpx.TransportError as error:
                raise UnknownOutcome() from error
            if response.status_code >= 500:
                raise UnknownOutcome()
            result = checked_json(response)
        for key in ["status_url", "response_url", "cancel_url"]:
            if key not in result:
                raise UnknownOutcome()
            queue_url(result[key])
        if not isinstance(result.get("request_id"), str):
            raise UnknownOutcome()
        return {key: result[key] for key in ["request_id", "status_url", "response_url", "cancel_url"]}

    def fal_wait(self, remote: dict, cancel: threading.Event) -> ProviderOutput:
        headers = {"Authorization": f"Key {self.secrets.get('fal')}"}
        with self.client_factory() as client:
            for _ in range(900):
                if cancel.is_set():
                    # Cancels only this request; provider determines whether running work can stop.
                    try:
                        client.put(queue_url(remote["cancel_url"]), headers=headers, timeout=20)
                    except httpx.HTTPError:
                        pass
                    raise LocalCancellation()
                status = checked_json(client.get(queue_url(remote["status_url"]), headers=headers))
                if status.get("status") == "COMPLETED":
                    result = checked_json(client.get(queue_url(remote["response_url"]), headers=headers))
                    try:
                        url = media_url(result["video"]["url"])
                    except (KeyError, TypeError) as error:
                        raise AppError("The provider returned no video.", "provider_response") from error
                    data = self.download(client, url)
                    return ProviderOutput(data, "video/mp4", {"provider": "fal", "model": FAL_MODEL,
                                          "request_id": remote["request_id"], "seed": result.get("seed"),
                                          "origin": "ai-generated"})
                if status.get("status") not in {"IN_QUEUE", "IN_PROGRESS"}:
                    raise AppError("Unexpected provider queue state. Reconcile before retrying.", "provider_response")
                cancel.wait(self.poll_seconds)
        raise AppError("Provider is still processing. Resume this job later; do not submit a duplicate.", "resume_required", 409)

    @staticmethod
    def download(client: httpx.Client, url: str, params: dict | None = None) -> bytes:
        # Never forward provider credentials to media hosts.
        result = bytearray()
        with client.stream("GET", url, params=params) as response:
            if not response.is_success:
                raise AppError("Media download failed. Resume to retry the download only.", "download_failed")
            for chunk in response.iter_bytes(1024 * 128):
                result.extend(chunk)
                if len(result) > 256 * 1024 * 1024:
                    raise AppError("The media download exceeded 256 MiB.", "download_limit")
        return bytes(result)

    def comfy_submit(self, profile: dict, origin: str, prompt: str, reference: bytes | None,
                     seed: int, job_id: str) -> dict:
        profile = validate_workflow(profile)
        origin = comfy_origin(origin)
        workflow = copy.deepcopy(profile["workflow"])
        with self.client_factory() as client:
            image_name = None
            if reference:
                upload = checked_json(client.post(origin + "/upload/image",
                                      files={"image": (f"{job_id}.png", reference, "image/png")},
                                      data={"overwrite": "false", "type": "input", "subfolder": "sketchbook"}))
                name = upload.get("name", "")
                subfolder = upload.get("subfolder", "")
                if not name or ".." in name or "/" in name or "\\" in name or subfolder != "sketchbook":
                    raise AppError("ComfyUI returned an invalid upload name.")
                image_name = f"sketchbook/{name}"
            values = {"prompt": prompt, "image": image_name, "seed": seed}
            for key, binding in profile["bindings"].items():
                if key in values and values[key] is not None:
                    workflow[binding["node"]]["inputs"][binding["input"]] = values[key]
            for node in workflow.values():
                if node["class_type"] in {"SaveImage", "SaveVideo"}:
                    node["inputs"]["filename_prefix"] = f"sketchbook/{job_id}"
            try:
                response = client.post(origin + "/prompt", json={"prompt": workflow, "client_id": job_id})
            except httpx.TransportError as error:
                raise UnknownOutcome() from error
            result = checked_json(response)
            if not result.get("prompt_id"):
                raise AppError("ComfyUI rejected the workflow. Check models and node compatibility.", "workflow_failed")
            return {"request_id": result["prompt_id"], "origin": origin, "output_node": profile["output_node"],
                    "kind": profile["kind"]}

    def comfy_wait(self, remote: dict, cancel: threading.Event) -> ProviderOutput:
        origin = comfy_origin(remote["origin"])
        request_id = remote["request_id"]
        if not isinstance(request_id, str) or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in request_id):
            raise AppError("Invalid local request identifier.")
        with self.client_factory() as client:
            for _ in range(1800):
                if cancel.is_set():
                    # Queue deletion is request-specific. NEVER call /interrupt on a shared instance.
                    try:
                        client.post(origin + "/queue", json={"delete": [request_id]}, timeout=10)
                    except httpx.HTTPError:
                        pass
                    raise LocalCancellation()
                result = checked_json(client.get(origin + "/history/" + request_id))
                history = result.get(request_id)
                if history:
                    if history.get("status", {}).get("status_str") == "error":
                        raise AppError("ComfyUI workflow failed. Inspect its local history for model or node errors.", "workflow_failed")
                    output = history.get("outputs", {}).get(remote["output_node"], {})
                    fields = ["images"] if remote["kind"] == "anchor" else ["videos", "gifs"]
                    files = next((output[field] for field in fields if output.get(field)), [])
                    if files:
                        item = files[0]
                        name, subfolder = item.get("filename", ""), item.get("subfolder", "")
                        if not name or "/" in name or "\\" in name or ".." in name or ".." in subfolder or subfolder.startswith(("/", "\\")):
                            raise AppError("Unsafe ComfyUI output reference.")
                        if item.get("type") not in {"output", "temp"}:
                            raise AppError("Unexpected ComfyUI output type.")
                        data = self.download(client, origin + "/view", {
                            "filename": name, "subfolder": subfolder, "type": item["type"]})
                        return ProviderOutput(data, "image/png" if remote["kind"] == "anchor" else "video/mp4",
                                              {"provider": "comfyui", "request_id": request_id, "origin": "ai-generated"})
                    if history.get("status", {}).get("completed"):
                        raise AppError("Workflow completed without the configured image/video output.", "workflow_failed")
                cancel.wait(self.poll_seconds)
        raise AppError("ComfyUI is still processing. Resume this job later.", "resume_required", 409)


ALLOWED_NODES = {
    "CheckpointLoaderSimple", "UNETLoader", "CLIPLoader", "DualCLIPLoader", "VAELoader", "LoadImage",
    "CLIPTextEncode", "CLIPVisionLoader", "CLIPVisionEncode", "WanImageToVideo", "Wan22ImageToVideoLatent",
    "EmptyLatentImage", "EmptyHunyuanLatentVideo", "KSampler", "KSamplerAdvanced", "VAEDecode", "VAEEncode",
    "ModelSamplingSD3", "ModelSamplingAuraFlow", "SaveImage", "SaveVideo", "CreateVideo",
    "LoraLoader", "LoraLoaderModelOnly", "ImageScale", "ImageScaleBy", "ConditioningZeroOut",
}


def validate_workflow(value: dict) -> dict:
    if not isinstance(value, dict) or set(value) != {"kind", "workflow", "bindings", "output_node"}:
        raise AppError("Workflow profile requires kind, workflow, bindings, and output_node.")
    if value["kind"] not in {"anchor", "motion"} or not isinstance(value["workflow"], dict):
        raise AppError("Invalid workflow type.")
    workflow = value["workflow"]
    if not 1 <= len(workflow) <= 80:
        raise AppError("Workflow must have 1–80 reviewed native nodes.")
    for key, node in workflow.items():
        if not isinstance(key, str) or not key.isdigit() or not isinstance(node, dict):
            raise AppError("Use ComfyUI API-format node objects with numeric IDs.")
        if node.get("class_type") not in ALLOWED_NODES or not isinstance(node.get("inputs"), dict):
            raise AppError("Workflow uses a node not in the reviewed native allowlist. Custom nodes are not auto-installed.")
    if value["output_node"] not in workflow:
        raise AppError("Output node does not exist.")
    required_output = "SaveImage" if value["kind"] == "anchor" else "SaveVideo"
    if workflow[value["output_node"]]["class_type"] != required_output:
        raise AppError(f"Configure a {required_output} output node.")
    bindings = value["bindings"]
    if not isinstance(bindings, dict) or set(bindings) - {"prompt", "image", "seed"} or "prompt" not in bindings:
        raise AppError("Bindings must identify prompt and optional image/seed inputs.")
    if value["kind"] == "motion" and "image" not in bindings:
        raise AppError("Motion workflows must bind the input image.")
    for binding in bindings.values():
        if (not isinstance(binding, dict) or set(binding) != {"node", "input"}
                or binding["node"] not in workflow or binding["input"] not in workflow[binding["node"]]["inputs"]):
            raise AppError("Workflow binding points to a missing input.")
    for key, node in workflow.items():
        if node["class_type"] == "LoadImage" and bindings.get("image") != {"node": key, "input": "image"}:
            raise AppError("Every LoadImage must use the uploaded reference binding.")
    if len(canonical(value)) > 128_000:
        raise AppError("Workflow profile is too large.")
    return value

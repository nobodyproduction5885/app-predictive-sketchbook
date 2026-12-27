from __future__ import annotations

import re
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,119}$")]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Provider = Literal["openai", "fal", "comfyui"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Defaults(StrictModel):
    fps: int = Field(default=24, ge=4, le=60)
    cadence: int = Field(default=12, ge=1, le=60)
    frames: int = Field(default=73, ge=17, le=161)
    seed: int = Field(default=48217, ge=0, le=2147483647)

    @model_validator(mode="after")
    def valid_cadence(self) -> Defaults:
        if self.cadence > self.fps or self.fps % self.cadence:
            raise ValueError("Drawing cadence must divide the playback frame rate.")
        return self


class DefaultOverrides(StrictModel):
    fps: int | None = Field(default=None, ge=4, le=60)
    cadence: int | None = Field(default=None, ge=1, le=60)
    frames: int | None = Field(default=None, ge=17, le=161)
    seed: int | None = Field(default=None, ge=0, le=2147483647)


class ProjectCreate(StrictModel):
    title: str = Field(min_length=1, max_length=120)
    style: str = Field(default="Graphite pencil, clean silhouettes, warm white paper.", max_length=2000)
    defaults: Defaults = Field(default_factory=Defaults)
    class_defaults: dict[Literal["character.2d", "prop.2d", "background.2d", "diagram.2d"], DefaultOverrides] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def trim_title(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A title is required.")
        return value.strip()


class AssetCreate(StrictModel):
    defaults: DefaultOverrides = Field(default_factory=DefaultOverrides)
    name: str = Field(min_length=1, max_length=120)
    asset_class: Literal["character.2d", "prop.2d", "background.2d", "diagram.2d"] = "character.2d"
    description: str = Field(default="", max_length=8000)
    identity: str = Field(default="", max_length=3000)
    depiction: Literal["fictional", "decorative", "schematic", "technical"] = "fictional"


class AssetPatch(AssetCreate):
    expected_revision: int = Field(ge=0)
    source_notes: str = Field(default="", max_length=8000)
    rights: Literal["pending", "user_reviewed", "restricted"] = "pending"
    anchor_id: str | None = None


class Rectangle(StrictModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def within_canvas(self) -> Rectangle:
        if self.x + self.width > 1.00001 or self.y + self.height > 1.00001:
            raise ValueError("The region must fit inside the image.")
        return self


class GenerationPlan(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["anchor", "motion"]
    provider: Provider
    asset_id: Identifier
    expected_revision: int = Field(ge=0)
    direction: str = Field(min_length=3, max_length=8000)
    reference_id: str | None = None
    settings: Defaults = Field(default_factory=Defaults)
    quality: Literal["low", "medium", "high", "auto"] = "medium"
    background: Literal["opaque", "transparent", "auto"] = "opaque"
    loop_requested: bool = False
    editable_region: Rectangle | None = None
    reservation_cents: int = Field(default=0, ge=0, le=100000)
    acknowledge_external_processing: bool = False
    # Resolved at plan time and checked again at submission to avoid stale plans.
    model: str = Field(default="", max_length=200)
    workflow_hash: str | None = None
    resolved_prompt: str = Field(default="", max_length=25000)

    @model_validator(mode="after")
    def operation_supported(self) -> GenerationPlan:
        if self.kind == "motion" and self.provider == "openai":
            raise ValueError("The OpenAI adapter generates/edits anchor images, not motion.")
        if self.kind == "anchor" and self.provider == "fal":
            raise ValueError("The fal adapter generates motion from an approved anchor.")
        if self.kind == "motion" and not self.reference_id:
            raise ValueError("Motion generation requires an anchor or approved frame.")
        if self.editable_region and self.kind != "motion":
            raise ValueError("Exact region protection is available for motion post-processing.")
        return self


class JobSubmit(StrictModel):
    plan: GenerationPlan
    idempotency_key: Identifier
    plan_hash: Hash


class ReviewRequest(StrictModel):
    status: Literal["approved", "rejected", "candidate"]
    expected_revision: int = Field(ge=0)
    notes: str = Field(default="", max_length=4000)


class ClipEdit(StrictModel):
    expected_revision: int = Field(ge=0)
    name: str = Field(min_length=1, max_length=120)
    start: int = Field(default=0, ge=0)
    end: int = Field(ge=1)
    reverse: bool = False
    ping_pong: bool = False
    hold: int = Field(default=1, ge=1, le=24)
    entry_state: str = Field(default="unspecified", max_length=80)
    exit_state: str = Field(default="unspecified", max_length=80)


class PublishRequest(StrictModel):
    expected_revision: int = Field(ge=0)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$", max_length=80)
    clip_ids: list[Identifier] = Field(max_length=64)
    rights_acknowledged: bool
    include_private_provenance: bool = False


class SettingsPatch(StrictModel):
    cloud_enabled: bool = False
    session_budget_cents: int = Field(default=0, ge=0, le=100000)
    openai_model: str = Field(default="gpt-image-2.5-sunburst", pattern=r"^[a-zA-Z0-9_.-]{1,120}$")
    comfy_url: str = "http://127.0.0.1:8188"
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"


class AnchorPoint(StrictModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


def safe_name(value: str) -> str:
    result = re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip(".-")[:90]
    return result or "asset"

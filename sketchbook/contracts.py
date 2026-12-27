"""Declarative consumer contract. No embedded executable behavior is permitted."""
from typing import Literal
from pydantic import Field
from .models import StrictModel, Identifier, Hash, AnchorPoint


class PackageAsset(StrictModel):
    id: Identifier
    name: str = Field(min_length=1, max_length=120)
    version: str = Field(pattern=r'^\d+\.\d+\.\d+$', max_length=80)
    asset_class: Literal['character.2d','prop.2d','background.2d','diagram.2d'] = Field(alias='class')
    representation: Literal['static.rgba','flipbook.rgba']
    source_revision: int = Field(ge=0)


class Coordinates(StrictModel):
    origin: Literal['top-left']
    x_direction: Literal['right']
    y_direction: Literal['down']
    units: Literal['normalized']


class Exposure(StrictModel):
    hash: Hash
    ticks: int = Field(ge=1, le=600)


class PackageClip(StrictModel):
    id: Identifier
    name: str = Field(min_length=1,max_length=120)
    fps: int = Field(ge=4,le=60)
    frames: list[Exposure] = Field(min_length=1,max_length=600)
    entry_state: str = Field(max_length=80)
    exit_state: str = Field(max_length=80)
    loop_requested: bool


class Semantics(StrictModel):
    depiction: Literal['fictional','decorative','schematic','technical']
    technical_review: Literal['not_verified']
    source_notes: str = Field(max_length=8000)


class Rights(StrictModel):
    status: Literal['pending','user_reviewed']
    publication_acknowledged: Literal[True]


class AssetManifest(StrictModel):
    schema_name: Literal['asset-package/v1'] = Field(alias='schema')
    contract_status: Literal['proposed; consumer conformance required']
    asset: PackageAsset
    capabilities: list[Literal['transform.2d','clip.play']] = Field(min_length=1,max_length=2)
    coordinates: Coordinates
    anchor_hash: Hash
    anchors: list[AnchorPoint] = Field(max_length=24)
    clips: list[PackageClip] = Field(max_length=64)
    semantics: Semantics
    rights: Rights
    integrity: Literal['files.json']
    provenance: Literal['provenance.json']

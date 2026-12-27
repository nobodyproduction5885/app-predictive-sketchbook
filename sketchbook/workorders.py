"""Provider-neutral asset requests and explicit provider work orders through the running host."""
from __future__ import annotations
from pathlib import Path
from typing import Literal

import httpx
from pydantic import Field, model_validator

from .errors import AppError
from .models import Defaults, GenerationPlan, StrictModel, Identifier, Provider, Rectangle
from .store import canonical, digest


class SettingOverrides(StrictModel):
    fps: int | None = Field(default=None, ge=4, le=60)
    cadence: int | None = Field(default=None, ge=1, le=60)
    frames: int | None = Field(default=None, ge=17, le=161)
    seed: int | None = Field(default=None, ge=0, le=2147483647)


class AssetRequestConstraints(StrictModel):
    preserve_identity: bool = True
    loop_requested: bool = False
    background: Literal['opaque', 'transparent', 'auto'] = 'auto'


class AssetRequest(StrictModel):
    """Creative intent. Deliberately contains no provider/model/execution authorization."""

    schema_version: Literal['asset-request/v1'] = 'asset-request/v1'
    project_id: Identifier
    asset_id: Identifier | None = None
    asset_name: str | None = Field(default=None, max_length=120)
    asset_class: Literal['character.2d', 'prop.2d', 'background.2d', 'diagram.2d'] | None = None
    representation: Literal['static.rgba', 'flipbook.rgba']
    request: str = Field(min_length=3, max_length=8000)
    reference_id: str | None = None
    constraints: AssetRequestConstraints = Field(default_factory=AssetRequestConstraints)
    settings: SettingOverrides = Field(default_factory=SettingOverrides)

    @model_validator(mode='after')
    def representation_constraints(self) -> AssetRequest:
        if self.representation == 'static.rgba' and self.constraints.loop_requested:
            raise ValueError('Looping applies to flipbook requests, not static assets.')
        return self


class WorkOrder(StrictModel):
    # Lower-level execution contract; provider selection is explicit here, not in AssetRequest.
    schema_version: Literal['work-order/v1'] = 'work-order/v1'
    project_id: Identifier
    asset_id: Identifier | None = None
    asset_name: str | None = Field(default=None, max_length=120)
    asset_class: Literal['character.2d','prop.2d','background.2d','diagram.2d'] | None = None
    kind: Literal['anchor','motion']
    provider: Provider
    direction: str = Field(min_length=3, max_length=8000)
    reference_id: str | None = None
    settings: SettingOverrides = Field(default_factory=SettingOverrides)
    loop_requested: bool = False
    editable_region: Rectangle | None = None
    quality: Literal['low','medium','high','auto'] = 'medium'
    background: Literal['opaque','transparent','auto'] = 'opaque'
    reservation_cents: int = Field(default=0, ge=0, le=100000)
    idempotency_key: Identifier | None = None


def _select_asset(specification: AssetRequest | WorkOrder, project: dict) -> dict:
    if not any([specification.asset_id, specification.asset_name, specification.asset_class]):
        raise AppError('Specify an asset ID, exact name, or uniquely matching class.')
    assets = [
        asset for asset in project['assets']
        if (specification.asset_id is None or asset['id'] == specification.asset_id)
        and (specification.asset_name is None or asset['name'] == specification.asset_name)
        and (specification.asset_class is None or asset['asset_class'] == specification.asset_class)
    ]
    if len(assets) != 1:
        raise AppError('The asset selector must match exactly one asset. Use its stable ID to remove ambiguity.')
    return assets[0]


def _settings(specification: AssetRequest | WorkOrder, project: dict, asset: dict) -> Defaults:
    values = {
        **Defaults().model_dump(),
        **project['project'].get('defaults', {}),
        **project['project'].get('class_defaults', {}).get(asset['asset_class'], {}),
        **asset.get('defaults', {}),
        **specification.settings.model_dump(exclude_none=True),
    }
    return Defaults.model_validate(values)


def _approved_reference(project: dict, asset: dict, identifier: str | None) -> str | None:
    if not identifier:
        return None
    matches = [
        anchor for anchor in project.get('anchors', [])
        if anchor['id'] == identifier and anchor['asset_id'] == asset['id'] and anchor['status'] == 'approved'
    ]
    if len(matches) != 1:
        raise AppError('Use an approved reference belonging to the selected asset.')
    return identifier


def resolve_asset_request(specification: AssetRequest, project: dict) -> dict:
    """Resolve creative intent without selecting, calling, or authorizing a provider."""

    asset = _select_asset(specification, project)
    settings = _settings(specification, project, asset)
    kind = 'anchor' if specification.representation == 'static.rgba' else 'motion'
    wants_reference = specification.reference_id
    if not wants_reference and (specification.constraints.preserve_identity or kind == 'motion'):
        wants_reference = asset.get('anchor_id')
    reference_id = _approved_reference(project, asset, wants_reference)

    warnings: list[str] = []
    if specification.constraints.preserve_identity and not reference_id:
        warnings.append('Identity preservation was requested, but no approved reference is currently available.')
    if kind == 'motion' and not reference_id:
        warnings.append('A flipbook request needs an approved reference before generation execution.')
    if specification.constraints.loop_requested:
        warnings.append('Loop return is an intent requirement; candidate motion still requires human boundary review.')
    warnings.append('Candidate source is not selected by asset-request/v1; imported and generated media use the same review boundary.')

    compatible = ['openai', 'comfyui'] if kind == 'anchor' else ['fal', 'comfyui']
    execution_status = 'candidate-required' if kind == 'anchor' or reference_id else 'blocked-reference-required'
    reviews = ['visual_quality']
    if specification.constraints.preserve_identity:
        reviews.append('visual_identity')
    if kind == 'motion':
        reviews.extend(['motion_intent', 'boundary_quality'])

    return {
        'schema_version': 'asset-request-plan/v1',
        'request_hash': digest(canonical(specification.model_dump()).encode()),
        'project_id': specification.project_id,
        'asset': {
            'id': asset['id'],
            'name': asset['name'],
            'class': asset['asset_class'],
            'expected_revision': asset['revision'],
        },
        'representation': specification.representation,
        'kind': kind,
        'direction': specification.request,
        'reference_id': reference_id,
        'settings': settings.model_dump(),
        'constraints': specification.constraints.model_dump(),
        'review_requirements': reviews,
        'execution': {
            'status': execution_status,
            'provider_selected': None,
            'compatible_provider_profiles': compatible,
            'candidate_sources': ['imported-media', 'generated-media'],
        },
        'warnings': warnings,
    }


def resolve_order(order: WorkOrder, project: dict) -> GenerationPlan:
    asset = _select_asset(order, project)
    return GenerationPlan(
        kind=order.kind,
        provider=order.provider,
        asset_id=asset['id'],
        expected_revision=asset['revision'],
        direction=order.direction,
        reference_id=order.reference_id or (asset['anchor_id'] if order.kind == 'motion' else None),
        settings=_settings(order, project, asset),
        loop_requested=order.loop_requested,
        editable_region=order.editable_region,
        quality=order.quality,
        background=order.background,
        reservation_cents=order.reservation_cents,
    )


def _client(port: int) -> httpx.Client:
    if not 1024 <= port <= 65535:
        raise AppError('Specify the running host port.')
    return httpx.Client(base_url=f'http://127.0.0.1:{port}', timeout=30, trust_env=False, follow_redirects=False)


def _result(response: httpx.Response) -> dict:
    if not response.is_success:
        try:
            message = response.json().get('message', 'Local host request failed.')
        except ValueError:
            message = 'Local host request failed.'
        raise AppError(message)
    return response.json()


def _host_unreachable(port: int) -> AppError:
    return AppError(
        f'Sketchbook local host is not reachable on 127.0.0.1:{port}. '
        'Start or reopen the intended workspace and retry.',
        'host_unreachable',
        503,
    )


def _bootstrap(client: httpx.Client, expected_workspace_id: str | None) -> None:
    bootstrap = _result(client.get('/api/bootstrap'))
    if expected_workspace_id is not None and bootstrap.get('workspace_id') != expected_workspace_id:
        raise AppError('The running Sketchbook host belongs to a different workspace. No changes were made.',
                       'workspace_mismatch', 409)
    client.headers['X-Sketchbook-Token'] = bootstrap['token']


def _load(path: Path, model):
    if path.stat().st_size > 128_000:
        raise AppError('Request file is too large.')
    return model.model_validate_json(path.read_bytes())


def execute_asset_request(path: Path, port: int, expected_workspace_id: str | None = None) -> dict:
    specification = _load(path, AssetRequest)
    try:
        with _client(port) as client:
            _bootstrap(client, expected_workspace_id)
            result = _result(client.post(
                f'/api/projects/{specification.project_id}/asset-requests/plan',
                json=specification.model_dump(),
            ))
            return result['plan']
    except httpx.ConnectError:
        raise _host_unreachable(port) from None


def execute_asset_candidate(
    request_path: Path, media_path: Path, port: int, candidate_source: str = 'user-import',
    expected_workspace_id: str | None = None
) -> dict:
    specification = _load(request_path, AssetRequest)
    if specification.representation != 'static.rgba':
        raise AppError('Request-bound candidate ingestion currently accepts static image requests only.')
    if media_path.stat().st_size > 32 * 1024 * 1024:
        raise AppError('Candidate image exceeds the 32 MiB import limit.')
    try:
        with _client(port) as client:
            _bootstrap(client, expected_workspace_id)
            result = _result(client.post(
                f'/api/projects/{specification.project_id}/asset-requests/candidate-plan',
                json=specification.model_dump(),
            ))
            plan = result['plan']
            if plan['execution']['status'] != 'candidate-required':
                raise AppError('This request is not ready to accept a candidate.')
            candidate = _result(client.post(
                f"/api/projects/{specification.project_id}/assets/{plan['asset']['id']}/candidates/anchor",
                content=media_path.read_bytes(),
                headers={
                    'Content-Type': 'application/octet-stream',
                    'X-Sketchbook-Candidate-Ticket': result['candidate_ticket'],
                    'X-Sketchbook-Candidate-Source': candidate_source,
                },
            ))
            return {'request_plan': plan, 'candidate': candidate}
    except httpx.ConnectError:
        raise _host_unreachable(port) from None


def execute_workorder(
    path: Path, port: int, submit: bool, acknowledge_external: bool,
    expected_workspace_id: str | None = None
) -> dict:
    order = _load(path, WorkOrder)
    try:
        with _client(port) as client:
            _bootstrap(client, expected_workspace_id)
            project = _result(client.get(f'/api/projects/{order.project_id}'))
            plan = resolve_order(order, project)
            plan.acknowledge_external_processing = acknowledge_external
            preview = _result(client.post(f'/api/projects/{order.project_id}/plan', json=plan.model_dump()))
            if not submit:
                return {'submitted': False, **preview}
            if order.provider != 'comfyui' and not acknowledge_external:
                raise AppError('Cloud submission requires --acknowledge-external-processing. A preview costs nothing.')
            if not order.idempotency_key:
                raise AppError('Submitting requires an explicit idempotency_key in the work order.')
            job = _result(client.post(f'/api/projects/{order.project_id}/jobs', json={
                'plan': preview['plan'], 'plan_hash': preview['plan_hash'], 'idempotency_key': order.idempotency_key}))
            return {'submitted': True, 'job': job}
    except httpx.ConnectError:
        raise _host_unreachable(port) from None

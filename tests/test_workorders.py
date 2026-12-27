import pytest
from sketchbook.models import AssetCreate, AssetPatch, ProjectCreate, DefaultOverrides, Defaults
from sketchbook.workorders import AssetRequest, WorkOrder, resolve_asset_request, resolve_order
from sketchbook.errors import AppError


def test_id_name_class_resolve_exact_asset(book):
    _,pid,store,aid,_=book
    data=store.state()
    for selector in [{'asset_id':aid},{'asset_name':'Test Owl'},{'asset_class':'character.2d'}]:
        plan=resolve_order(WorkOrder(project_id=pid,kind='motion',provider='fal',direction='Blink and return',**selector),data)
        assert plan.asset_id==aid
        assert plan.reference_id==store.asset(aid)['anchor_id']


def test_ambiguous_class_never_fans_out_billing(book):
    _,pid,store,aid,_=book
    store.add_asset(AssetCreate(name='Another owl'))
    with pytest.raises(AppError):resolve_order(WorkOrder(project_id=pid,asset_class='character.2d',kind='anchor',provider='openai',direction='Draw'),store.state())


def test_defaults_precedence(book):
    workspace,_,_,_,_=book
    pid,store=workspace.create(ProjectCreate(title='Overrides',defaults=Defaults(seed=7),class_defaults={'character.2d':DefaultOverrides(seed=11,cadence=8)}))
    asset=store.add_asset(AssetCreate(name='Specific',defaults=DefaultOverrides(seed=19)))
    order=WorkOrder(project_id=pid,asset_id=asset['id'],kind='anchor',provider='openai',direction='Draw',settings={'frames':49})
    plan=resolve_order(order,store.state())
    assert plan.settings.seed==19 and plan.settings.cadence==8 and plan.settings.frames==49
    order.settings.seed=21
    assert resolve_order(order,store.state()).settings.seed==21
    store.patch_asset(asset['id'],AssetPatch(name='Edited',expected_revision=0))
    assert store.asset(asset['id'])['defaults']['seed']==19


def test_asset_request_is_provider_neutral_and_resolves_active_identity(book):
    _,pid,store,aid,_=book
    request=AssetRequest(project_id=pid,asset_id=aid,representation='flipbook.rgba',
                         request='Blink once, tilt slightly, then return to neutral.')
    plan=resolve_asset_request(request,store.state())
    assert 'provider' not in request.model_dump()
    assert plan['schema_version']=='asset-request-plan/v1'
    assert plan['reference_id']==store.asset(aid)['anchor_id']
    assert plan['execution']['provider_selected'] is None
    assert plan['execution']['compatible_provider_profiles']==['fal','comfyui']


def test_asset_request_can_plan_before_provider_or_reference_exists(book):
    _,pid,store,_,_=book
    asset=store.add_asset(AssetCreate(name='Fresh prop',asset_class='prop.2d'))
    request=AssetRequest(project_id=pid,asset_id=asset['id'],representation='static.rgba',
                         request='A clean graphite compass rose.')
    plan=resolve_asset_request(request,store.state())
    assert plan['reference_id'] is None
    assert plan['execution']['status']=='candidate-required'
    assert any('no approved reference' in warning.lower() for warning in plan['warnings'])


def test_asset_request_motion_without_reference_blocks_execution_not_intent(book):
    _,pid,store,_,_=book
    asset=store.add_asset(AssetCreate(name='Unanchored',asset_class='prop.2d'))
    request=AssetRequest(project_id=pid,asset_id=asset['id'],representation='flipbook.rgba',
                         request='Rotate slightly and return to neutral.')
    plan=resolve_asset_request(request,store.state())
    assert plan['execution']['status']=='blocked-reference-required'
    assert any('needs an approved reference' in warning.lower() for warning in plan['warnings'])


def test_asset_request_rejects_static_loop():
    with pytest.raises(ValueError):
        AssetRequest(project_id='project-1',asset_name='Owl',representation='static.rgba',
                     request='Hold still',constraints={'loop_requested':True})

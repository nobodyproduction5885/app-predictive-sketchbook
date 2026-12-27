import io
import json
import sqlite3
import zipfile
from concurrent.futures import ThreadPoolExecutor
import pytest
from pydantic import ValidationError
from PIL import Image
from sketchbook.errors import AppError, Conflict
from sketchbook.models import Defaults, Rectangle, GenerationPlan, AssetPatch, ProjectCreate, PublishRequest
from sketchbook.store import ProjectStore, digest, canonical
from sketchbook.media import deterministic_zip, diagnostics, protect_outside, normalize_image
from sketchbook.packages import assess_package, publish_asset, validate_package, import_package
from conftest import png


@pytest.mark.parametrize('value',[{'fps':24,'cadence':5},{'fps':0},{'frames':162},{'seed':-1},{'extra':True}])
def test_invalid_defaults(value):
    with pytest.raises(ValidationError): Defaults.model_validate(value)


@pytest.mark.parametrize('value',[{'x':.8,'y':.1,'width':.3,'height':.2},{'x':0.,'y':0.,'width':0.,'height':1.}])
def test_invalid_region(value):
    with pytest.raises(ValidationError): Rectangle.model_validate(value)


@pytest.mark.parametrize('kind,provider,reference',[('motion','openai','anchor'),('anchor','fal',None),('motion','fal',None)])
def test_invalid_generation_operation(kind,provider,reference):
    with pytest.raises(ValidationError):
        GenerationPlan(kind=kind,provider=provider,asset_id='owl',expected_revision=1,direction='Blink once',reference_id=reference)


def test_persistence_and_backup(book,tmp_path):
    _,_,store,asset_id,anchor_id=book
    path=tmp_path/'snapshot.pskb';store.backup(path)
    ProjectStore.validate_import(path)
    reopened=ProjectStore(path)
    assert reopened.asset(asset_id)['anchor_id']==anchor_id
    assert reopened.media(reopened.anchor(anchor_id)['media_hash'])[0]==png()


def test_exclusive_creation(tmp_path):
    p=tmp_path/'book.pskb';ProjectStore.create(p,ProjectCreate(title='Original'))
    with pytest.raises(FileExistsError): ProjectStore.create(p,ProjectCreate(title='Replacement'))
    assert ProjectStore(p).metadata()['title']=='Original'


def test_asset_edit_conflict_and_undo(book):
    _,_,store,aid,_=book
    original=store.asset(aid)
    patch=AssetPatch(name='Renamed',expected_revision=original['revision'],anchor_id=original['anchor_id'])
    edited=store.patch_asset(aid,patch)
    assert edited['name']=='Renamed'
    with pytest.raises(Conflict): store.patch_asset(aid,patch)
    store.undo_metadata(aid,edited['revision'])
    assert store.asset(aid)['name']==original['name']
    with pytest.raises(AppError): store.undo_metadata(aid,store.asset(aid)['revision'])


def test_parallel_revision_guard(book):
    _,_,store,aid,_=book
    revision=store.asset(aid)['revision']
    def change(i):
        try:store.patch_asset(aid,AssetPatch(name=f'Change {i}',expected_revision=revision));return True
        except Conflict:return False
    with ThreadPoolExecutor(max_workers=4) as pool: assert sum(pool.map(change,range(4)))==1


def test_reject_active_anchor(book):
    _,_,store,aid,anchor=book
    store.review_anchor(anchor,'rejected',store.asset(aid)['revision'],'not approved')
    assert store.asset(aid)['anchor_id'] is None


def test_hash_dedup_and_corruption(book):
    _,_,store,_,anchor=book
    key=store.anchor(anchor)['media_hash'];assert store.add_media(png())==key
    with store.connection(True) as db:db.execute('UPDATE media SET data=? WHERE hash=?',(b'bad',key))
    with pytest.raises(AppError):store.media(key)
    with pytest.raises(AppError):ProjectStore.validate_import(store.path)


def test_reject_untrusted_database_schema(book,tmp_path):
    _,_,store,_,_=book
    destination=tmp_path/'bad.pskb';store.backup(destination)
    with sqlite3.connect(destination) as db:db.execute('CREATE TABLE evil(data TEXT)')
    with pytest.raises(AppError):ProjectStore.validate_import(destination)


def test_import_preserves_original(book):
    workspace,identifier,store,aid,_=book
    imported=workspace.import_project(store.path.read_bytes())
    assert imported!=identifier
    assert workspace.get(imported).asset(aid)['name']=='Test Owl'
    assert store.asset(aid)['name']=='Test Owl'


def test_exact_region_protection():
    a=png((10,20,30,255));b=png((200,180,160,255))
    out=protect_outside([b],a,Rectangle(x=.25,y=.25,width=.5,height=.5))[0]
    image=Image.open(io.BytesIO(out));assert image.getpixel((0,0))==(10,20,30,255)
    assert image.getpixel((32,32))==(200,180,160,255)


def test_normalize_and_diagnostics():
    result=normalize_image(png(size=(4096,1024)))
    assert Image.open(io.BytesIO(result)).size==(2048,512)
    findings=diagnostics([png(),png()])
    assert findings['loop_difference']==0
    assert findings['warnings']
    with pytest.raises(AppError):normalize_image(b'<svg onload="alert(1)"></svg>')


def published(book):
    _,_,store,aid,_=book
    clip=store.add_clip(aid,[png(),png((200,200,200,255))],[2,2],24,'Blink',{'prompt':'private prompt','origin':'synthetic-test-fixture'})
    store.review_clip(clip['id'],'approved',store.asset(aid)['revision'],'')
    pub=publish_asset(store,aid,PublishRequest(expected_revision=store.asset(aid)['revision'],version='1.0.0',clip_ids=[clip['id']],rights_acknowledged=True))
    with store.connection() as db: data=db.execute('SELECT archive FROM publications WHERE id=?',(pub['id'],)).fetchone()[0]
    return pub,data


def test_publish_import_immutable_and_private_filter(book):
    workspace,_,store,aid,_=book
    pub,data=published(book)
    manifest,files=validate_package(data)
    assert manifest['capabilities']==['transform.2d','clip.play']
    assert b'private prompt' not in files['provenance.json']
    _,second=workspace.create(ProjectCreate(title='Consumer'))
    imported=import_package(second,data)
    assert second.asset(imported)['rights']=='pending'
    assert second.state()['clips'][0]['status']=='approved'
    patch=AssetPatch(name='Changed later',expected_revision=store.asset(aid)['revision'])
    store.patch_asset(aid,patch)
    with store.connection() as db: assert db.execute('SELECT archive FROM publications WHERE id=?',(pub['id'],)).fetchone()[0]==data


def test_publication_readiness_is_media_derived_and_portable(book):
    pub,data=published(book)
    _,files=validate_package(data)
    _,readiness=assess_package(data)
    assert readiness["schema"]=="asset-readiness/v1"
    assert readiness["package_hash"]==digest(data)
    assert readiness["representation"]=="flipbook.rgba"
    assert readiness["anchor"]["width"]==64 and readiness["anchor"]["height"]==64
    assert readiness["clips"][0]["drawing_count"]==2
    assert readiness["clips"][0]["total_ticks"]==4
    # Reports round seconds to six decimals; keep the error within half that unit.
    assert readiness["clips"][0]["duration_seconds"]==pytest.approx(4/24,abs=0.5e-6)
    assert "visual_identity" in readiness["human_review_required"]
    provenance=json.loads(files["provenance.json"])
    embedded=next(item for item in provenance["records"] if item.get("origin")=="sketchbook-readiness")
    assert embedded["report"]["schema"]=="asset-readiness/v1"
    assert pub["readiness"]["package_hash"]==digest(data)


def test_publication_version_matches_consumer_bound():
    with pytest.raises(ValidationError):
        PublishRequest(expected_revision=0,version=("1"*80)+".0.0",clip_ids=[],rights_acknowledged=True)


def test_asset_readiness_distinguishes_transparent_translucent_and_nonopaque():
    image=Image.new("RGBA",(2,2),(10,20,30,255))
    image.putpixel((0,0),(10,20,30,0))
    image.putpixel((1,0),(10,20,30,128))
    out=io.BytesIO();image.save(out,format="PNG")
    from sketchbook.packages import _image_readiness
    readiness=_image_readiness(out.getvalue())
    assert readiness["alpha_mode"]=="contains_transparency"
    assert readiness["transparent_fraction"]==pytest.approx(.25)
    assert readiness["translucent_fraction"]==pytest.approx(.25)
    assert readiness["nonopaque_fraction"]==pytest.approx(.5)
    assert readiness["visible_fraction"]==pytest.approx(.75)


def test_publication_requires_explicit_rights(book):
    _,_,store,aid,_=book
    with pytest.raises(AppError):publish_asset(store,aid,PublishRequest(expected_revision=store.asset(aid)['revision'],version='1.0.0',clip_ids=[],rights_acknowledged=False))


def test_duplicate_publication_version(book):
    _,_,store,aid,_=book
    published(book)
    with pytest.raises(Conflict):publish_asset(store,aid,PublishRequest(expected_revision=store.asset(aid)['revision'],version='1.0.0',clip_ids=[],rights_acknowledged=True))


@pytest.mark.parametrize('name',['../escaped.png','/absolute.png','C:/bad.png','media\\bad.png','plugin.py','./manifest.json'])
def test_malicious_package_paths(name):
    with pytest.raises(AppError):validate_package(deterministic_zip({name:b'fake'}))


def repack(files):
    files={k:v for k,v in files.items() if k!='files.json'}
    files['files.json']=canonical({k:{'sha256':digest(v),'size':len(v)} for k,v in sorted(files.items())}).encode()
    return deterministic_zip(files)


@pytest.mark.parametrize('mutation',['hash','manifest_list','capability','zero_ticks','fps','depiction','dimension'])
def test_package_semantic_and_hash_validation(book,mutation):
    _,data=published(book)
    manifest,files=validate_package(data)
    if mutation=='hash':
        files[next(k for k in files if k.startswith('media/'))]=png((0,0,0,255))
    elif mutation=='manifest_list':manifest=[]
    elif mutation=='capability':manifest['capabilities']+=['execute.shell']
    elif mutation=='zero_ticks':manifest['clips'][0]['frames'][0]['ticks']=0
    elif mutation=='fps':manifest['clips'][0]['fps']=24.5
    elif mutation=='depiction':manifest['semantics']['depiction']='verified-truth'
    elif mutation=='dimension':
        blob=png(size=(32,64));key=digest(blob);files[f'media/{key}.png']=blob
        manifest['clips'][0]['frames'][0]['hash']=key
    files['manifest.json']=canonical(manifest).encode()
    with pytest.raises(AppError):validate_package(repack(files))


def test_archive_is_deterministic():
    assert deterministic_zip({'b':b'2','a':b'1'})==deterministic_zip({'a':b'1','b':b'2'})


@pytest.mark.parametrize('ticks,fps',[([0],24),([601],24),([2],0),([2],24.5)])
def test_clip_timing_validation(book,ticks,fps):
    _,_,store,aid,_=book
    with pytest.raises(AppError):store.add_clip(aid,[png()],ticks,fps,'Invalid',{})


def test_clip_extra_fields_cannot_retarget_an_existing_asset(book):
    _,data=published(book)
    manifest,files=validate_package(data)
    manifest['clips'][0]['asset_id']='another-existing-asset'
    files['manifest.json']=canonical(manifest).encode()
    with pytest.raises(AppError):validate_package(repack(files))


def test_project_clip_extra_fields_rejected(book,tmp_path):
    _,_,store,aid,_=book
    clip=store.add_clip(aid,[png()],[2],24,'Original',{})
    copy=tmp_path/'malformed.pskb';store.backup(copy)
    with sqlite3.connect(copy) as db:
        record=json.loads(db.execute('SELECT data FROM clips WHERE id=?',(clip['id'],)).fetchone()[0])
        record['asset_id']='some-other-asset'
        db.execute('UPDATE clips SET data=? WHERE id=?',(canonical(record),clip['id']))
    with pytest.raises(AppError):ProjectStore.validate_import(copy)


def test_project_hash_valid_but_active_media_rejected(book,tmp_path):
    _,_,store,_,_=book
    copy=tmp_path/'script.pskb';store.backup(copy)
    with sqlite3.connect(copy) as db:
        data=b'<script>alert(1)</script>'
        db.execute('INSERT INTO media VALUES (?,?,?)',(digest(data),'text/html',data))
    with pytest.raises(AppError):ProjectStore.validate_import(copy)


def test_published_manifest_validates_against_distributed_json_schema(book):
    from pathlib import Path
    from jsonschema import Draft202012Validator
    _,data=published(book);manifest,_=validate_package(data)
    schema=json.loads((Path(__file__).parents[1]/'schemas/asset-package.schema.json').read_text())
    Draft202012Validator(schema).validate(manifest)



def test_workspace_identity_persists_across_reopen_and_distinguishes_roots(tmp_path):
    from sketchbook.store import Workspace
    a=tmp_path/'profile-a'
    b=tmp_path/'profile-b'
    first=Workspace(a).authority_id
    assert len(first)==32
    assert Workspace(a).authority_id==first
    other=Workspace(b).authority_id
    assert other!=first
    assert first not in str(a)
    identity=a/'workspace.identity'
    identity.write_text('not-a-valid-identity\n')
    with pytest.raises(Exception, match='Workspace identity is invalid'):
        Workspace(a)

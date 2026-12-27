import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from sketchbook.errors import AppError, Conflict, UnknownOutcome
from sketchbook.jobs import Jobs
from sketchbook.models import GenerationPlan, JobSubmit, SettingsPatch, AssetPatch
from sketchbook.providers import ProviderOutput
from sketchbook.store import canonical
from conftest import png


class SyntheticProvider:
    """Provider test double, never connected to a real endpoint."""
    def __init__(self):self.calls=0;self.error=None;self.prompts=[]
    def openai(self,plan,prompt,reference):
        self.calls+=1;self.prompts.append(prompt)
        if self.error:raise self.error
        return ProviderOutput(png(), 'image/png', {'origin':'synthetic-test-fixture','provider':'test'})


def setup(book):
    workspace,pid,store,aid,_=book
    provider=SyntheticProvider();jobs=Jobs(workspace,provider)
    jobs.secrets.set('openai','synthetic-key')
    jobs.update_settings(SettingsPatch(cloud_enabled=True,session_budget_cents=200))
    return jobs,provider,pid,store,aid


def request(jobs,pid,store,aid,key='request-one',allocation=50):
    plan=GenerationPlan(kind='anchor',provider='openai',asset_id=aid,expected_revision=store.asset(aid)['revision'],direction='Draw the same owl',reservation_cents=allocation,acknowledge_external_processing=True)
    resolved=jobs.plan(pid,plan)
    return JobSubmit(plan=GenerationPlan.model_validate(resolved['plan']),plan_hash=resolved['plan_hash'],idempotency_key=key)


def wait(jobs,identifier):
    for _ in range(300):
        job=jobs.get(identifier)
        if job['state'] not in {'queued','submitting','running','processing','cancel_requested'}:return job
        time.sleep(.01)
    raise AssertionError('Synthetic job did not finish')


def test_real_job_pipeline_with_provider_double(book):
    jobs,provider,pid,store,aid=setup(book)
    try:
        req=request(jobs,pid,store,aid)
        result=wait(jobs,jobs.submit(pid,req)['id'])
        assert result['state']=='awaiting_review',result
        assert result['output']['kind']=='anchor'
        assert store.anchor(result['output']['id'])['status']=='candidate'
        assert provider.calls==1
        assert jobs.submit(pid,req)['id']==result['id']
        assert provider.calls==1
        assert jobs._cached_output(result['id']).data==png()
        assert 'Round spectacles' in provider.prompts[0]
    finally:jobs.shutdown()


def test_unknown_result_not_retried_or_charged_twice(book):
    jobs,provider,pid,store,aid=setup(book);provider.error=UnknownOutcome()
    try:
        req=request(jobs,pid,store,aid)
        result=wait(jobs,jobs.submit(pid,req)['id'])
        assert result['state']=='outcome_unknown'
        with pytest.raises(AppError):jobs.resume(result['id'])
        assert jobs.submit(pid,req)['id']==result['id']
        assert provider.calls==1 and jobs.settings()['allocated_cents']==50
    finally:jobs.shutdown()


def test_cloud_disabled_and_budget_guard(book):
    jobs,_,pid,store,aid=setup(book)
    try:
        with pytest.raises(AppError):jobs.submit(pid,request(jobs,pid,store,aid,allocation=201))
        jobs.update_settings(SettingsPatch(cloud_enabled=False,session_budget_cents=200))
        with pytest.raises(AppError):jobs.submit(pid,request(jobs,pid,store,aid))
        assert not jobs.list()
    finally:jobs.shutdown()


def test_queued_settings_change_does_not_submit(book,monkeypatch):
    jobs,provider,pid,store,aid=setup(book)
    monkeypatch.setattr(jobs,'_launch',lambda identifier:None)
    try:
        result=jobs.submit(pid,request(jobs,pid,store,aid))
        jobs.update_settings(SettingsPatch(cloud_enabled=False,session_budget_cents=200))
        jobs._run(result['id'],threading.Event())
        assert provider.calls==0 and jobs.get(result['id'])['state']=='failed'
        assert jobs.settings()['allocated_cents']==0
    finally:jobs.shutdown()


def test_plan_freezes_prompt_and_stale_revision_fails(book):
    jobs,_,pid,store,aid=setup(book)
    try:
        req=request(jobs,pid,store,aid)
        assert 'Round spectacles' in req.plan.resolved_prompt
        store.patch_asset(aid,AssetPatch(name='Another character',identity='Different',expected_revision=store.asset(aid)['revision']))
        with pytest.raises(Conflict):jobs.submit(pid,req)
    finally:jobs.shutdown()


def test_concurrent_duplicate_request_is_single_job(book,monkeypatch):
    jobs,_,pid,store,aid=setup(book);monkeypatch.setattr(jobs,'_launch',lambda identifier:None)
    try:
        req=request(jobs,pid,store,aid)
        with ThreadPoolExecutor(max_workers=4) as executor:results=list(executor.map(lambda _:jobs.submit(pid,req),range(4)))
        assert len({r['id'] for r in results})==1
        assert jobs.settings()['allocated_cents']==50
    finally:jobs.shutdown()


def test_crash_reconciliation_never_resubmits(book,monkeypatch):
    jobs,provider,pid,store,aid=setup(book);monkeypatch.setattr(jobs,'_launch',lambda identifier:None)
    req=request(jobs,pid,store,aid);result=jobs.submit(pid,req)
    jobs.update(result['id'],state='submitting');jobs.shutdown()
    recovered=Jobs(book[0],provider)
    try:
        assert recovered.get(result['id'])['state']=='outcome_unknown'
        assert provider.calls==0
    finally:recovered.shutdown()


def test_downloaded_result_recovers_without_new_request(book,monkeypatch):
    jobs,provider,pid,store,aid=setup(book);monkeypatch.setattr(jobs,'_launch',lambda identifier:None)
    result=jobs.submit(pid,request(jobs,pid,store,aid))
    jobs.update(result['id'],state='processing')
    jobs._save_output(result['id'],ProviderOutput(png(),'image/png',{'origin':'synthetic-test-fixture'}))
    jobs.shutdown();recovered=Jobs(book[0],provider)
    try:
        assert recovered.get(result['id'])['state']=='resume_required'
        recovered.resume(result['id']);final=wait(recovered,result['id'])
        assert final['state']=='awaiting_review',final
        assert provider.calls==0
    finally:recovered.shutdown()

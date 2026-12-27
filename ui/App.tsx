import React, {useState, useEffect, useRef, ChangeEvent} from './react.js';
import {api, chooseFile, mediaUrl, saveDownload, setToken, upload, requestId} from './api.js';
import {Anchor, Asset, Config, Job, PlanPreview, Project, ProjectState, Rectangle, View} from './types.js';
import {Icon} from './components/Icon.js';
import {Modal} from './components/Modal.js';
import {Player} from './components/Player.js';
import {SettingsModal} from './components/Settings.js';
import {AssetEditor} from './components/AssetEditor.js';
import {GenerationPanel} from './components/GenerationPanel.js';
import {ReviewPanel} from './components/ReviewPanel.js';
import {PublishPanel} from './components/PublishPanel.js';

function NewProject({onClose, onCreate}: {onClose: () => void; onCreate: (title: string, style: string) => Promise<void>}) {
  const [title, setTitle] = useState('');
  const [style, setStyle] = useState('Graphite pencil, delicate cross-hatching, consistent silhouettes, warm white paper.');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function create() {
    setBusy(true);
    try {await onCreate(title, style); onClose();} catch (caught) {setError(caught instanceof Error ? caught.message : String(caught));} finally {setBusy(false);}
  }
  return <Modal title="Create a sketchbook" onClose={onClose}><label>Sketchbook title<input value={title} maxLength={120} onChange={(event: ChangeEvent<HTMLInputElement>) => setTitle(event.target.value)} placeholder="Science characters"/></label><label>Shared visual style<textarea rows={4} value={style} onChange={(event: ChangeEvent<HTMLTextAreaElement>) => setStyle(event.target.value)}/></label><p className="help">This local project groups reusable characters, props, and motion clips. It is not a video production timeline.</p>{error && <p className="error" role="alert">{error}</p>}<div className="modal-actions"><button className="button secondary" onClick={onClose}>Cancel</button><button className="button primary" disabled={busy || !title.trim()} onClick={create}>{busy ? 'Creating…' : 'Create sketchbook'}</button></div></Modal>;
}

function JobTray({jobs, run, onOpen}: {jobs: Job[]; run: (task: () => Promise<unknown>, message?: string) => Promise<void>; onOpen: (job: Job) => void}) {
  return <div className="job-list">{jobs.length ? jobs.map(job => <article className="job" key={job.id}>
    <div className="job-symbol"><Icon name={job.state === 'awaiting_review' ? 'check' : 'clock'}/></div>
    <div className="job-content"><strong>{job.plan.kind === 'anchor' ? 'Anchor image' : 'Motion prediction'} <span>· {job.plan.provider}</span></strong><p>{job.plan.direction}</p><div className="job-meta"><span className={'status ' + (job.state === 'awaiting_review' ? 'approved' : 'candidate')}>{job.state.replaceAll('_', ' ')}</span><span>${(job.reservation / 100).toFixed(2)} allocated</span></div>{job.error && <p className="error">{job.error}</p>}</div>
    <div className="job-actions">{job.output && <button className="button secondary small" onClick={() => onOpen(job)}>Review result</button>}{['queued', 'submitting', 'running', 'processing'].includes(job.state) && <button className="button secondary small" onClick={() => run(() => api(`/jobs/${job.id}/cancel`, 'POST', {}), 'Stop requested. Remote work may still incur costs.')}>Stop waiting</button>}{job.can_resume && <button className="button secondary small" onClick={() => run(() => api(`/jobs/${job.id}/resume`, 'POST', {}), 'Resuming the known request; not submitting another generation.')}>Resume result</button>}</div>
  </article>) : <div className="empty-state"><Icon name="clock" size={32}/><h3>No generation requests yet</h3><p>Provider jobs, their outcomes, and local allocations appear here. Sample media is never submitted as a fake generation job.</p></div>}</div>;
}

export default function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState('');
  const projectRef = useRef('');
  const workspaceRef = useRef('');
  const [state, setState] = useState<ProjectState | null>(null);
  const [config, setConfig] = useState<Config | null>(null);
  const [assetId, setAssetId] = useState('');
  const [anchorId, setAnchorId] = useState('');
  const [clipId, setClipId] = useState('');
  const [view, setView] = useState<View>('anchor');
  const [frame, setFrame] = useState(0);
  const [region, setRegion] = useState<Rectangle | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [newProject, setNewProject] = useState(false);
  const [assetEditor, setAssetEditor] = useState<Asset | 'new' | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [showJobs, setShowJobs] = useState(false);
  const [showSchema, setShowSchema] = useState(false);
  const [showRequestCandidate, setShowRequestCandidate] = useState(false);
  const [requestFile, setRequestFile] = useState<File | null>(null);
  const [requestImage, setRequestImage] = useState<File | null>(null);
  const [candidateSource, setCandidateSource] = useState('user-import');
  const [plan, setPlan] = useState<PlanPreview | null>(null);
  const [authorized, setAuthorized] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const idempotency = useRef('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [toast, setToast] = useState('');
  const [query, setQuery] = useState('');

  async function loadProject(id: string) {
    projectRef.current = id; setProjectId(id); setState(null);
    const next = await api<ProjectState>(`/projects/${id}`);
    if (projectRef.current !== id) return;
    setState(next); setAssetId(next.assets[0]?.id || ''); setAnchorId(''); setClipId(''); setRegion(null);
    if (workspaceRef.current) localStorage.setItem('pskb.activeProject.' + workspaceRef.current, id);
  }
  async function refresh() {
    const id = projectRef.current;
    const [list, configuration] = await Promise.all([api<Project[]>('/projects'), api<Config>('/settings')]);
    setProjects(list); setConfig(configuration);
    if (id) {const next = await api<ProjectState>(`/projects/${id}`); if (projectRef.current === id) setState(next);}
  }
  async function bootstrap() {
    try {
      const initial = await api<{token: string; projects: Project[]; settings: Config; workspace_id: string}>('/bootstrap');
      if (!/^[0-9a-f]{32}$/.test(initial.workspace_id)) throw new Error('The local host has no valid workspace identity. Check the workspace before continuing.');
      workspaceRef.current = initial.workspace_id;
      setToken(initial.token); setConfig(initial.settings); setProjects(initial.projects);
      const saved = localStorage.getItem('pskb.activeProject.' + initial.workspace_id);
      const project = initial.projects.find(item => item.id === saved) || initial.projects[0];
      if (project && !project.error) await loadProject(project.id);
      setError('');
    } catch (caught) {setError(caught instanceof Error ? caught.message : String(caught));}
  }
  useEffect(() => {void bootstrap();}, []);
  useEffect(() => {
    const interval = setInterval(() => {
      if (!projectRef.current || document.hidden) return;
      const id = projectRef.current;
      void api<ProjectState>(`/projects/${id}`).then(value => {if (id === projectRef.current) setState(value);}).catch(() => {});
    }, 2500);
    return () => clearInterval(interval);
  }, []);
  useEffect(() => {if (!toast) return; const timeout = setTimeout(() => setToast(''), 6500); return () => clearTimeout(timeout);}, [toast]);
  useEffect(() => {setSelecting(false); setRegion(null);}, [assetId, view]);

  async function run(task: () => Promise<unknown>, message?: string) {
    setBusy(true); setError('');
    try {await task(); await refresh(); if (message) setToast(message);}
    catch (caught) {setError(caught instanceof Error ? caught.message : String(caught));}
    finally {setBusy(false);}
  }
  const asset = state?.assets.find(item => item.id === assetId) || state?.assets[0];
  const anchors = state?.anchors.filter(item => item.asset_id === asset?.id) || [];
  const anchor = anchors.find(item => item.id === anchorId) || anchors.find(item => item.id === asset?.anchor_id) || anchors[anchors.length - 1];
  const clips = state?.clips.filter(item => item.asset_id === asset?.id) || [];
  const clip = clips.find(item => item.id === clipId) || clips[clips.length - 1];
  const visibleClip = view !== 'anchor' ? clip : undefined;
  const publications = state?.publications.filter(item => item.asset_id === asset?.id) || [];
  const activeJobs = state?.jobs.filter(job => ['queued', 'submitting', 'running', 'processing'].includes(job.state)).length || 0;
  const sampleVisible = [visibleClip?.provenance.origin, visibleClip?.provenance.source_origin, anchor?.provenance.origin, anchor?.provenance.source_origin].includes('synthetic-test-fixture');

  function chooseAsset(id: string) {setAssetId(id); setAnchorId(''); setClipId(''); setRegion(null);}
  async function startFromImage() {
    if (busy) return;
    const originalProject = projectRef.current;
    const originalWorkspace = workspaceRef.current;
    const file = await chooseFile('.png,.jpg,.jpeg,.webp');
    if (!file) return;
    await run(async () => {
      if (projectRef.current !== originalProject || workspaceRef.current !== originalWorkspace) {
        throw new Error('Sketchbook changed while choosing an image. Reopen the picker before importing.');
      }
      if (!/\.(png|jpe?g|webp)$/i.test(file.name)) throw new Error('Choose a PNG, JPEG or WebP image.');
      if (!file.size || file.size > 32 * 1024 * 1024) throw new Error('Choose an image no larger than 32 MiB.');
      let decoded: ImageBitmap;
      try {decoded = await createImageBitmap(file);}
      catch {throw new Error('The selected image could not be decoded. Nothing was created.');}
      const tooLarge = decoded.width * decoded.height > 16_000_000 || Math.max(decoded.width, decoded.height) > 8192;
      decoded.close();
      if (tooLarge) throw new Error('The image dimensions exceed the supported limit. Nothing was created.');
      let target = state?.id || '';
      if (!target) {
        const created = await api<{id: string}>('/projects', 'POST', {title: 'My first flipbook'});
        target = created.id;
      }
      let createdAssetId = '';
      try {
        const name = file.name.replace(/\.(png|jpe?g|webp)$/i, '').trim().slice(0, 120) || 'My drawing';
        const created = await api<Asset>(`/projects/${target}/assets`, 'POST', {name});
        createdAssetId = created.id;
        const candidate = await upload<Anchor>(`/projects/${target}/assets/${created.id}/anchors/import`, file);
        await loadProject(target);
        setAssetId(created.id); setAnchorId(candidate.id); setView('anchor');
      } catch (caught) {
        try {await loadProject(target); await refresh();}
        catch {}
        if (createdAssetId) {setAssetId(createdAssetId); setView('anchor');}
        const reason = caught instanceof Error ? caught.message : String(caught);
        throw new Error('Image setup stopped: ' + reason + ' If a sketchbook was created, select it to retry the image import. No image was approved.');
      }
    }, 'Image added for review. Choose Use as starting image to continue.');
  }
  async function importProject() {const file = await chooseFile('.pskb'); if (file) await run(async () => {const result = await upload<{id: string}>('/projects/import', file); await loadProject(result.id);}, 'Project imported as a separate copy.');}
  async function importAssetPackage() {const file = await chooseFile('.sketchasset'); if (file) await run(async () => {const result = await upload<{id: string}>(`/projects/${projectId}/packages/import`, file); chooseAsset(result.id);}, 'Verified asset package imported.');}
  async function importImage() {if (!asset) return; const file = await chooseFile('.png,.jpg,.jpeg,.webp'); if (file) await run(async () => {const result = await upload<Anchor>(`/projects/${projectId}/assets/${asset.id}/anchors/import`, file); setAnchorId(result.id); setView('anchor');}, 'Candidate image added. Review it before approval.');}
  async function addRequestCandidate() {
    if (!asset || !requestFile || !requestImage || busy) return;
    const targetProject = projectId, targetAsset = asset.id;
    const jsonFile = requestFile, imageFile = requestImage, origin = candidateSource;
    await run(async () => {
      if (projectRef.current !== targetProject) throw new Error('Sketchbook changed. Reopen this import dialog.');
      if (jsonFile.size > 128_000) throw new Error('Asset request JSON exceeds the 128 KB limit.');
      if (imageFile.size > 32 * 1024 * 1024) throw new Error('Candidate image exceeds the 32 MiB limit.');
      let parsed: unknown;
      try {parsed = JSON.parse((await jsonFile.text()).trim());}
      catch {throw new Error('Choose a valid asset-request/v1 JSON file, not a project or asset package.');}
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('Asset request must be a JSON object.');
      const specification = parsed as Record<string, unknown>;
      if (specification.schema_version !== 'asset-request/v1' || specification.project_id !== targetProject) {
        throw new Error('This asset request does not belong to the open sketchbook.');
      }
      const prepared = await api<{plan: {asset: {id: string}; representation: string}; candidate_ticket: string}>(
        `/projects/${targetProject}/asset-requests/candidate-plan`, 'POST', specification
      );
      if (prepared.plan.asset.id !== targetAsset || prepared.plan.representation !== 'static.rgba') {
        throw new Error('This request targets a different asset or representation; no candidate was imported.');
      }
      if (projectRef.current !== targetProject) throw new Error('Sketchbook changed. No candidate was imported.');
      const candidate = await upload<Anchor>(
        `/projects/${targetProject}/assets/${targetAsset}/candidates/anchor`, imageFile,
        {'X-Sketchbook-Candidate-Ticket': prepared.candidate_ticket, 'X-Sketchbook-Candidate-Source': origin}
      );
      setAnchorId(candidate.id); setView('anchor');
      setShowRequestCandidate(false); setRequestFile(null); setRequestImage(null);
    }, 'Request-bound candidate imported. Review it before deciding whether to approve it.');
  }
  async function importVideo() {if (!asset) return; const file = await chooseFile('.mp4,.webm,.mov'); if (file) await run(() => upload(`/projects/${projectId}/assets/${asset.id}/clips/import`, file), 'Video normalized into an editable candidate clip.');}
  async function sample() {await run(async () => {const result = await api<{id: string}>('/sample', 'POST', {}); await loadProject(result.id); setView('motion');}, 'Sample opened. It is a synthetic fixture, not an AI prediction.');}
  async function submitPlan() {
    if (!plan || !authorized) return;
    setSubmitting(true); setError('');
    try {
      await api(`/projects/${projectId}/jobs`, 'POST', {plan: plan.plan, plan_hash: plan.plan_hash, idempotency_key: idempotency.current});
      setPlan(null); setShowJobs(true); await refresh();
    } catch (caught) {setError(caught instanceof Error ? caught.message : String(caught));}
    finally {setSubmitting(false);}
  }

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark"><Icon name="book" size={25}/></div><div><strong>Predictive</strong><span>SKETCHBOOK</span></div></div>
      <div className="sidebar-section"><div className="sidebar-label">YOUR SKETCHBOOKS<button className="icon-button" aria-label="Create sketchbook" onClick={() => setNewProject(true)}><Icon name="plus" size={16}/></button></div>
        <select aria-label="Choose sketchbook" className="project-select" value={projectId} onChange={(event: ChangeEvent<HTMLSelectElement>) => void run(() => loadProject(event.target.value))}><option value="" disabled>Select a sketchbook</option>{projects.map(project => <option key={project.id} value={project.id}>{project.title}</option>)}</select>
        <button className="sidebar-link" onClick={importProject}><Icon name="folder" size={16}/>Open project (.pskb)</button>
      </div>
      <div className="sidebar-section asset-section"><div className="sidebar-label">ASSET LIBRARY<button className="icon-button" aria-label="Create asset" disabled={!state} onClick={() => setAssetEditor('new')}><Icon name="plus" size={16}/></button></div>
        <input className="asset-search" aria-label="Search assets" value={query} onChange={(event: ChangeEvent<HTMLInputElement>) => setQuery(event.target.value)} placeholder="Find an asset…"/>
        <div className="asset-list">{state?.assets.filter(item => item.name.toLowerCase().includes(query.toLowerCase())).map(item => {
          const thumbnail = state.anchors.find(a => a.id === item.anchor_id) || state.anchors.find(a => a.asset_id === item.id);
          return <button className={item.id === asset?.id ? 'asset-row active' : 'asset-row'} key={item.id} onClick={() => chooseAsset(item.id)}>{thumbnail ? <img src={mediaUrl(projectId, thumbnail.media_hash)} alt=""/> : <div className="asset-placeholder"><Icon name="layers"/></div>}<span><strong>{item.name}</strong><small>{item.asset_class.replace('.2d', '')} · r{item.revision}</small></span></button>;
        })}{state && !state.assets.length && <p className="help">Create the first character, prop, or background in this sketchbook.</p>}</div>
        {state && <button className="sidebar-link" onClick={importAssetPackage}><Icon name="upload" size={16}/>Import asset package</button>}
      </div>
      <div className="sidebar-bottom"><button className="sidebar-link" onClick={() => setShowJobs(true)}><Icon name="clock"/>Generation jobs{activeJobs > 0 && <span className="count">{activeJobs}</span>}</button><button className="sidebar-link" onClick={() => setShowSettings(true)}><Icon name="settings"/>Connections & settings</button><div className="local-state"><span className="status-dot"/><span>Local workspace</span><code>0.1.0</code></div></div>
    </aside>
    <main className="main-shell">
      <header className="topbar"><div className="breadcrumb"><Icon name="book" size={16}/><span>{state?.project.title || 'Your creative workspace'}</span>{asset && <><span>/</span><strong>{asset.name}</strong></>}</div><div className="top-actions">{busy && <span className="working">Working…</span>}{state && <button className="button secondary small" disabled={busy} onClick={() => run(() => saveDownload(`/projects/${projectId}/backup`, `${state.project.title}.pskb`), 'Portable project snapshot saved.')}><Icon name="download" size={15}/>Save project copy</button>}</div></header>
      {error && <div className="error-banner" role="alert"><Icon name="info"/><span>{error}</span><button className="icon-button" aria-label="Dismiss error" onClick={() => setError('')}><Icon name="x"/></button></div>}
      {!config ? <div className="empty-state"><h2>Connecting to the local workspace…</h2>{error && <button className="button secondary" onClick={() => void bootstrap()}>Reconnect</button>}</div> : !state ? <div className="welcome">
        <div className="welcome-art"><div className="welcome-page"><Icon name="book" size={58}/><span>01 → 02 → 03</span></div><div className="welcome-line"/></div>
        <h1>Start with a drawing.<br/><em>Make it move.</em></h1><p>Choose a still image, describe a small movement, and review the flipbook. Motion generation needs a compatible, approved method.</p>
        <div className="welcome-actions"><button className="button primary" disabled={busy} onClick={() => void startFromImage()}><Icon name="upload"/>Start with an image</button><button className="button secondary" onClick={() => setNewProject(true)}>Create empty sketchbook</button><button className="button secondary" disabled={busy} onClick={sample}>Try sample flipbook</button></div><p className="help">The sample is hand-scripted, not AI-predicted. Your picture remains a candidate until you explicitly approve it.</p>
      </div> : !asset ? <div className="empty-state"><Icon name="layers" size={40}/><h1>Start with one picture.</h1><p>Choose a PNG, JPEG or WebP image. Review it before making your first flipbook.</p><div className="welcome-actions"><button className="button primary" disabled={busy} onClick={() => void startFromImage()}><Icon name="upload"/>Start with an image</button><button className="button secondary" onClick={() => setAssetEditor('new')}>Create an empty asset</button></div></div> : <>
        <div className="asset-heading"><div><div className="asset-type">{asset.asset_class.replace('.2d', '').toUpperCase()} / REVISION {asset.revision}</div><div className="asset-title"><h1>{asset.name}</h1><button className="text-button edit-asset" onClick={() => setAssetEditor(asset)}>Edit identity</button></div><p>{asset.description || 'Describe this subject to begin generating.'}</p></div><div className="asset-heading-actions"><button className="button secondary small" onClick={() => setShowSchema(true)}>View schema</button><button className="button primary small" onClick={() => setView('publish')}><Icon name="layers" size={15}/>Publish asset</button></div></div>
        <nav className="workflow-tabs" aria-label="Authoring stages">{(['anchor', 'motion', 'review', 'publish'] as View[]).map((item, index) => <button className={item === view ? 'workflow-tab active' : 'workflow-tab'} key={item} aria-current={item === view ? 'step' : undefined} onClick={() => setView(item)}><span>{String(index + 1).padStart(2, '0')}</span>{item === 'anchor' ? 'Starting image' : item === 'motion' ? 'Describe movement' : item === 'review' ? 'Review frames' : 'Save & reuse'}</button>)}</nav>
        {sampleVisible && <div className="sample-note"><Icon name="info" size={14}/><span>Sample artwork · synthetic fixture, not AI-generated. Use it to test review, persistence, and exports.</span></div>}
        <div className="workbench">
          <div className="visual-workspace"><Player projectId={projectId} anchor={anchor} clip={visibleClip} onFrame={setFrame} region={region} onRegion={setRegion} selectRegion={selecting}/>
            <section className="candidates"><div className="section-heading"><h2>{view === 'anchor' ? 'Anchor candidates' : 'Motion takes'} <span>{view === 'anchor' ? anchors.length : clips.length}</span></h2><div className="candidate-import-actions">{view === 'anchor' && <button className="text-button" onClick={() => {setRequestFile(null); setRequestImage(null); setCandidateSource('user-import'); setError(''); setShowRequestCandidate(true);}}><Icon name="book" size={14}/>Add from asset request</button>}<button className="text-button" onClick={view === 'anchor' ? importImage : importVideo}><Icon name="upload" size={14}/>{view === 'anchor' ? 'Add candidate image' : 'Add candidate video'}</button></div></div>
              <div className="candidate-row">{view === 'anchor' ? anchors.map((item, index) => <div className={'anchor-candidate ' + (anchor?.id === item.id ? 'selected' : '')} key={item.id}><button onClick={() => setAnchorId(item.id)} aria-label={'Select anchor candidate ' + (index + 1)}><img src={mediaUrl(projectId, item.media_hash)} alt={'Anchor candidate ' + (index + 1)}/></button><div><strong>Anchor {index + 1}</strong><span className={'status ' + item.status}>{item.status}</span></div></div>) : clips.map((item, index) => <button className={'clip-candidate ' + (clip?.id === item.id ? 'selected' : '')} key={item.id} onClick={() => setClipId(item.id)}><img src={mediaUrl(projectId, item.frames[0].hash)} alt=""/><span><small>TAKE {String(index + 1).padStart(2, '0')}</small><strong>{item.name}</strong><span className={'status ' + item.status}>{item.status}</span></span></button>)}
                {(view === 'anchor' ? !anchors.length : !clips.length) && <p className="help">No candidates yet. Add candidate media or generate a result.</p>}
              </div>
              {view === 'anchor' && anchor && <div className="anchor-review"><span>Selected anchor: <code>{anchor.media_hash.slice(0, 10)}…</code></span><div><button className="button secondary small" onClick={() => run(() => api(`/projects/${projectId}/anchors/${anchor.id}/review`, 'POST', {status: 'rejected', expected_revision: asset.revision, notes: ''}), 'Anchor candidate rejected without deleting it.')}>Reject</button><button className="button primary small" onClick={() => anchor.id === asset.anchor_id ? setView('motion') : void run(async () => {await api(`/projects/${projectId}/anchors/${anchor.id}/review`, 'POST', {status: 'approved', expected_revision: asset.revision, notes: ''}); setView('motion');}, 'Starting image approved. Describe a small movement next.')}><Icon name="check" size={15}/>{anchor.id === asset.anchor_id ? 'Describe movement' : 'Use as starting image'}</button></div></div>}
            </section>
          </div>
          {(view === 'anchor' || view === 'motion') && <GenerationPanel key={asset.id + view} projectId={projectId} asset={asset} anchors={anchors} kind={view} defaults={{...state.project.defaults, ...(state.project.class_defaults?.[asset.asset_class] || {}), ...(asset.defaults || {})}} config={config} region={region} onRegion={setRegion} onSelecting={setSelecting} onPlan={preview => {setPlan(preview); setAuthorized(false); idempotency.current = requestId();}} onError={setError}/>}
          {view === 'review' && <ReviewPanel key={clip?.id || 'no-clip'} projectId={projectId} asset={asset} clip={clip} frame={frame} run={run} onDerived={setClipId}/>}
          {view === 'publish' && <PublishPanel key={asset.id} projectId={projectId} asset={asset} clips={clips} publications={publications} run={run}/>}
        </div>
        <footer className="workspace-footer"><span><Icon name="lock" size={12}/>Changes stored locally · source frames preserved</span><span>{state.assets.length} assets · {state.clips.length} clips · {state.publications.length} publications</span></footer>
      </>}
    </main>
    {toast && <div className="toast" role="status"><Icon name="check" size={17}/>{toast}</div>}
    {newProject && <NewProject onClose={() => setNewProject(false)} onCreate={async (title, style) => {const created = await api<{id: string}>('/projects', 'POST', {title, style}); await loadProject(created.id); await refresh(); setView('anchor');}}/>}
    {assetEditor && state && <AssetEditor projectId={projectId} asset={assetEditor === 'new' ? undefined : assetEditor} onClose={() => setAssetEditor(null)} onSaved={id => {if (id) chooseAsset(id); void refresh();}}/>}
    {showSettings && config && <SettingsModal config={config} onClose={() => setShowSettings(false)} onSaved={() => void refresh()} notify={setToast}/>}
    {showJobs && <Modal title="Generation jobs" wide onClose={() => setShowJobs(false)}><p className="help">Requests persist across restarts. Known requests can resume retrieval; uncertain paid submissions are never automatically repeated.</p><JobTray jobs={state?.jobs || []} run={run} onOpen={job => {chooseAsset(job.plan.asset_id); if (job.output?.kind === 'anchor') {setAnchorId(job.output.id); setView('anchor');} else {setClipId(job.output?.id || ''); setView('review');} setShowJobs(false);}}/></Modal>}
    {showRequestCandidate && asset && <Modal title="Add a candidate from an asset request" onClose={() => {if (!busy) setShowRequestCandidate(false);}}>
      <p className="help">Choose an asset-request/v1 JSON for <strong>{asset.name}</strong> in this sketchbook and a matching image. The candidate will be saved for review, never approved or generated automatically.</p>
      <label>Asset request JSON<input type="file" accept=".json,application/json" onChange={(event: ChangeEvent<HTMLInputElement>) => setRequestFile(event.target.files?.[0] || null)}/></label>
      <label>Candidate image (PNG, JPEG or WebP)<input type="file" accept=".png,.jpg,.jpeg,.webp" onChange={(event: ChangeEvent<HTMLInputElement>) => setRequestImage(event.target.files?.[0] || null)}/></label>
      <label>Candidate source<select value={candidateSource} onChange={(event: ChangeEvent<HTMLSelectElement>) => setCandidateSource(event.target.value)}>
        <option value="user-import">My file / unspecified source</option>
        <option value="assistant-generated">Assistant-generated image</option>
        <option value="external-generated">Other external generator</option>
        <option value="local-generated">Local generator</option>
      </select></label>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="modal-actions"><button className="button secondary" disabled={busy} onClick={() => setShowRequestCandidate(false)}>Cancel</button><button className="button primary" disabled={busy || !requestFile || !requestImage} onClick={() => void addRequestCandidate()}>{busy ? 'Importing…' : 'Add candidate for review'}</button></div>
    </Modal>}
    {showSchema && state && <Modal title="Resolved asset state" wide onClose={() => setShowSchema(false)}><p className="help">Read-only project data. Generation settings and approved media remain separately recorded. Exporting this authoring state includes private project provenance.</p><pre className="schema-view">{JSON.stringify({schema: 'sketchbook-authoring/v1', project: state.project, asset, clips: clips.map(item => ({id: item.id, name: item.name, status: item.status, fps: item.fps, frames: item.frames, entry_state: item.entry_state, exit_state: item.exit_state}))}, null, 2)}</pre><div className="modal-actions"><button className="button secondary" onClick={() => run(() => saveDownload(`/projects/${projectId}/schema`, 'authoring.json'), 'Authoring state exported.')}><Icon name="download"/>Export private authoring JSON</button></div></Modal>}
    {plan && <Modal title="Review generation request" wide onClose={() => {if (!submitting) setPlan(null);}}><div className="plan-summary"><div><span>Provider</span><strong>{plan.plan.provider}</strong></div><div><span>Operation</span><strong>{plan.plan.kind === 'motion' ? `${plan.duration_seconds.toFixed(2)}s requested` : 'Anchor image'}</strong></div><div><span>Local allocation</span><strong>${(plan.plan.reservation_cents / 100).toFixed(2)}</strong></div></div><blockquote>{plan.plan.direction}</blockquote><p className="help">Model/profile: <code>{plan.plan.model}</code></p>{plan.warnings.map((warning, index) => <div className="notice" key={index}><Icon name="info" size={16}/><span>{warning}</span></div>)}<label className="checkline authorization"><input type="checkbox" checked={authorized} onChange={(event: ChangeEvent<HTMLInputElement>) => setAuthorized(event.target.checked)}/><span>{plan.plan.provider === 'comfyui' ? 'Run this reviewed workflow on my local ComfyUI instance.' : 'I authorize this provider request, external processing of these inputs, and its potential provider charges.'}</span></label>{error && <p className="error" role="alert">{error}</p>}<div className="modal-actions"><button className="button secondary" disabled={submitting} onClick={() => setPlan(null)}>Cancel</button><button className="button primary" disabled={!authorized || submitting} onClick={submitPlan}><Icon name="spark"/>{submitting ? 'Submitting once…' : 'Submit generation request'}</button></div></Modal>}
  </div>;
}

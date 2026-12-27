import React, { useState, useEffect, useRef } from './react.js';
import { api, chooseFile, mediaUrl, saveDownload, setToken, upload, requestId } from './api.js';
import { Icon } from './components/Icon.js';
import { Modal } from './components/Modal.js';
import { Player } from './components/Player.js';
import { SettingsModal } from './components/Settings.js';
import { AssetEditor } from './components/AssetEditor.js';
import { GenerationPanel } from './components/GenerationPanel.js';
import { ReviewPanel } from './components/ReviewPanel.js';
import { PublishPanel } from './components/PublishPanel.js';
function NewProject({ onClose, onCreate }) {
    const [title, setTitle] = useState('');
    const [style, setStyle] = useState('Graphite pencil, delicate cross-hatching, consistent silhouettes, warm white paper.');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    async function create() {
        setBusy(true);
        try {
            await onCreate(title, style);
            onClose();
        }
        catch (caught) {
            setError(caught instanceof Error ? caught.message : String(caught));
        }
        finally {
            setBusy(false);
        }
    }
    return React.createElement(Modal, { title: "Create a sketchbook", onClose: onClose },
        React.createElement("label", null,
            "Sketchbook title",
            React.createElement("input", { value: title, maxLength: 120, onChange: (event) => setTitle(event.target.value), placeholder: "Science characters" })),
        React.createElement("label", null,
            "Shared visual style",
            React.createElement("textarea", { rows: 4, value: style, onChange: (event) => setStyle(event.target.value) })),
        React.createElement("p", { className: "help" }, "This local project groups reusable characters, props, and motion clips. It is not a video production timeline."),
        error && React.createElement("p", { className: "error", role: "alert" }, error),
        React.createElement("div", { className: "modal-actions" },
            React.createElement("button", { className: "button secondary", onClick: onClose }, "Cancel"),
            React.createElement("button", { className: "button primary", disabled: busy || !title.trim(), onClick: create }, busy ? 'Creating…' : 'Create sketchbook')));
}
function JobTray({ jobs, run, onOpen }) {
    return React.createElement("div", { className: "job-list" }, jobs.length ? jobs.map(job => React.createElement("article", { className: "job", key: job.id },
        React.createElement("div", { className: "job-symbol" },
            React.createElement(Icon, { name: job.state === 'awaiting_review' ? 'check' : 'clock' })),
        React.createElement("div", { className: "job-content" },
            React.createElement("strong", null,
                job.plan.kind === 'anchor' ? 'Anchor image' : 'Motion prediction',
                " ",
                React.createElement("span", null,
                    "\u00B7 ",
                    job.plan.provider)),
            React.createElement("p", null, job.plan.direction),
            React.createElement("div", { className: "job-meta" },
                React.createElement("span", { className: 'status ' + (job.state === 'awaiting_review' ? 'approved' : 'candidate') }, job.state.replaceAll('_', ' ')),
                React.createElement("span", null,
                    "$",
                    (job.reservation / 100).toFixed(2),
                    " allocated")),
            job.error && React.createElement("p", { className: "error" }, job.error)),
        React.createElement("div", { className: "job-actions" },
            job.output && React.createElement("button", { className: "button secondary small", onClick: () => onOpen(job) }, "Review result"),
            ['queued', 'submitting', 'running', 'processing'].includes(job.state) && React.createElement("button", { className: "button secondary small", onClick: () => run(() => api(`/jobs/${job.id}/cancel`, 'POST', {}), 'Stop requested. Remote work may still incur costs.') }, "Stop waiting"),
            job.can_resume && React.createElement("button", { className: "button secondary small", onClick: () => run(() => api(`/jobs/${job.id}/resume`, 'POST', {}), 'Resuming the known request; not submitting another generation.') }, "Resume result")))) : React.createElement("div", { className: "empty-state" },
        React.createElement(Icon, { name: "clock", size: 32 }),
        React.createElement("h3", null, "No generation requests yet"),
        React.createElement("p", null, "Provider jobs, their outcomes, and local allocations appear here. Sample media is never submitted as a fake generation job.")));
}
export default function App() {
    const [projects, setProjects] = useState([]);
    const [projectId, setProjectId] = useState('');
    const projectRef = useRef('');
    const workspaceRef = useRef('');
    const [state, setState] = useState(null);
    const [config, setConfig] = useState(null);
    const [assetId, setAssetId] = useState('');
    const [anchorId, setAnchorId] = useState('');
    const [clipId, setClipId] = useState('');
    const [view, setView] = useState('anchor');
    const [frame, setFrame] = useState(0);
    const [region, setRegion] = useState(null);
    const [selecting, setSelecting] = useState(false);
    const [newProject, setNewProject] = useState(false);
    const [assetEditor, setAssetEditor] = useState(null);
    const [showSettings, setShowSettings] = useState(false);
    const [showJobs, setShowJobs] = useState(false);
    const [showSchema, setShowSchema] = useState(false);
    const [showRequestCandidate, setShowRequestCandidate] = useState(false);
    const [requestFile, setRequestFile] = useState(null);
    const [requestImage, setRequestImage] = useState(null);
    const [candidateSource, setCandidateSource] = useState('user-import');
    const [plan, setPlan] = useState(null);
    const [authorized, setAuthorized] = useState(false);
    const [submitting, setSubmitting] = useState(false);
    const idempotency = useRef('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [toast, setToast] = useState('');
    const [query, setQuery] = useState('');
    async function loadProject(id) {
        projectRef.current = id;
        setProjectId(id);
        setState(null);
        const next = await api(`/projects/${id}`);
        if (projectRef.current !== id)
            return;
        setState(next);
        setAssetId(next.assets[0]?.id || '');
        setAnchorId('');
        setClipId('');
        setRegion(null);
        if (workspaceRef.current)
            localStorage.setItem('pskb.activeProject.' + workspaceRef.current, id);
    }
    async function refresh() {
        const id = projectRef.current;
        const [list, configuration] = await Promise.all([api('/projects'), api('/settings')]);
        setProjects(list);
        setConfig(configuration);
        if (id) {
            const next = await api(`/projects/${id}`);
            if (projectRef.current === id)
                setState(next);
        }
    }
    async function bootstrap() {
        try {
            const initial = await api('/bootstrap');
            if (!/^[0-9a-f]{32}$/.test(initial.workspace_id))
                throw new Error('The local host has no valid workspace identity. Check the workspace before continuing.');
            workspaceRef.current = initial.workspace_id;
            setToken(initial.token);
            setConfig(initial.settings);
            setProjects(initial.projects);
            const saved = localStorage.getItem('pskb.activeProject.' + initial.workspace_id);
            const project = initial.projects.find(item => item.id === saved) || initial.projects[0];
            if (project && !project.error)
                await loadProject(project.id);
            setError('');
        }
        catch (caught) {
            setError(caught instanceof Error ? caught.message : String(caught));
        }
    }
    useEffect(() => { void bootstrap(); }, []);
    useEffect(() => {
        const interval = setInterval(() => {
            if (!projectRef.current || document.hidden)
                return;
            const id = projectRef.current;
            void api(`/projects/${id}`).then(value => { if (id === projectRef.current)
                setState(value); }).catch(() => { });
        }, 2500);
        return () => clearInterval(interval);
    }, []);
    useEffect(() => { if (!toast)
        return; const timeout = setTimeout(() => setToast(''), 6500); return () => clearTimeout(timeout); }, [toast]);
    useEffect(() => { setSelecting(false); setRegion(null); }, [assetId, view]);
    async function run(task, message) {
        setBusy(true);
        setError('');
        try {
            await task();
            await refresh();
            if (message)
                setToast(message);
        }
        catch (caught) {
            setError(caught instanceof Error ? caught.message : String(caught));
        }
        finally {
            setBusy(false);
        }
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
    function chooseAsset(id) { setAssetId(id); setAnchorId(''); setClipId(''); setRegion(null); }
    async function startFromImage() {
        if (busy)
            return;
        const originalProject = projectRef.current;
        const originalWorkspace = workspaceRef.current;
        const file = await chooseFile('.png,.jpg,.jpeg,.webp');
        if (!file)
            return;
        await run(async () => {
            if (projectRef.current !== originalProject || workspaceRef.current !== originalWorkspace) {
                throw new Error('Sketchbook changed while choosing an image. Reopen the picker before importing.');
            }
            if (!/\.(png|jpe?g|webp)$/i.test(file.name))
                throw new Error('Choose a PNG, JPEG or WebP image.');
            if (!file.size || file.size > 32 * 1024 * 1024)
                throw new Error('Choose an image no larger than 32 MiB.');
            let decoded;
            try {
                decoded = await createImageBitmap(file);
            }
            catch {
                throw new Error('The selected image could not be decoded. Nothing was created.');
            }
            const tooLarge = decoded.width * decoded.height > 16_000_000 || Math.max(decoded.width, decoded.height) > 8192;
            decoded.close();
            if (tooLarge)
                throw new Error('The image dimensions exceed the supported limit. Nothing was created.');
            let target = state?.id || '';
            if (!target) {
                const created = await api('/projects', 'POST', { title: 'My first flipbook' });
                target = created.id;
            }
            let createdAssetId = '';
            try {
                const name = file.name.replace(/\.(png|jpe?g|webp)$/i, '').trim().slice(0, 120) || 'My drawing';
                const created = await api(`/projects/${target}/assets`, 'POST', { name });
                createdAssetId = created.id;
                const candidate = await upload(`/projects/${target}/assets/${created.id}/anchors/import`, file);
                await loadProject(target);
                setAssetId(created.id);
                setAnchorId(candidate.id);
                setView('anchor');
            }
            catch (caught) {
                try {
                    await loadProject(target);
                    await refresh();
                }
                catch { }
                if (createdAssetId) {
                    setAssetId(createdAssetId);
                    setView('anchor');
                }
                const reason = caught instanceof Error ? caught.message : String(caught);
                throw new Error('Image setup stopped: ' + reason + ' If a sketchbook was created, select it to retry the image import. No image was approved.');
            }
        }, 'Image added for review. Choose Use as starting image to continue.');
    }
    async function importProject() { const file = await chooseFile('.pskb'); if (file)
        await run(async () => { const result = await upload('/projects/import', file); await loadProject(result.id); }, 'Project imported as a separate copy.'); }
    async function importAssetPackage() { const file = await chooseFile('.sketchasset'); if (file)
        await run(async () => { const result = await upload(`/projects/${projectId}/packages/import`, file); chooseAsset(result.id); }, 'Verified asset package imported.'); }
    async function importImage() { if (!asset)
        return; const file = await chooseFile('.png,.jpg,.jpeg,.webp'); if (file)
        await run(async () => { const result = await upload(`/projects/${projectId}/assets/${asset.id}/anchors/import`, file); setAnchorId(result.id); setView('anchor'); }, 'Candidate image added. Review it before approval.'); }
    async function addRequestCandidate() {
        if (!asset || !requestFile || !requestImage || busy)
            return;
        const targetProject = projectId, targetAsset = asset.id;
        const jsonFile = requestFile, imageFile = requestImage, origin = candidateSource;
        await run(async () => {
            if (projectRef.current !== targetProject)
                throw new Error('Sketchbook changed. Reopen this import dialog.');
            if (jsonFile.size > 128_000)
                throw new Error('Asset request JSON exceeds the 128 KB limit.');
            if (imageFile.size > 32 * 1024 * 1024)
                throw new Error('Candidate image exceeds the 32 MiB limit.');
            let parsed;
            try {
                parsed = JSON.parse((await jsonFile.text()).trim());
            }
            catch {
                throw new Error('Choose a valid asset-request/v1 JSON file, not a project or asset package.');
            }
            if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed))
                throw new Error('Asset request must be a JSON object.');
            const specification = parsed;
            if (specification.schema_version !== 'asset-request/v1' || specification.project_id !== targetProject) {
                throw new Error('This asset request does not belong to the open sketchbook.');
            }
            const prepared = await api(`/projects/${targetProject}/asset-requests/candidate-plan`, 'POST', specification);
            if (prepared.plan.asset.id !== targetAsset || prepared.plan.representation !== 'static.rgba') {
                throw new Error('This request targets a different asset or representation; no candidate was imported.');
            }
            if (projectRef.current !== targetProject)
                throw new Error('Sketchbook changed. No candidate was imported.');
            const candidate = await upload(`/projects/${targetProject}/assets/${targetAsset}/candidates/anchor`, imageFile, { 'X-Sketchbook-Candidate-Ticket': prepared.candidate_ticket, 'X-Sketchbook-Candidate-Source': origin });
            setAnchorId(candidate.id);
            setView('anchor');
            setShowRequestCandidate(false);
            setRequestFile(null);
            setRequestImage(null);
        }, 'Request-bound candidate imported. Review it before deciding whether to approve it.');
    }
    async function importVideo() { if (!asset)
        return; const file = await chooseFile('.mp4,.webm,.mov'); if (file)
        await run(() => upload(`/projects/${projectId}/assets/${asset.id}/clips/import`, file), 'Video normalized into an editable candidate clip.'); }
    async function sample() { await run(async () => { const result = await api('/sample', 'POST', {}); await loadProject(result.id); setView('motion'); }, 'Sample opened. It is a synthetic fixture, not an AI prediction.'); }
    async function submitPlan() {
        if (!plan || !authorized)
            return;
        setSubmitting(true);
        setError('');
        try {
            await api(`/projects/${projectId}/jobs`, 'POST', { plan: plan.plan, plan_hash: plan.plan_hash, idempotency_key: idempotency.current });
            setPlan(null);
            setShowJobs(true);
            await refresh();
        }
        catch (caught) {
            setError(caught instanceof Error ? caught.message : String(caught));
        }
        finally {
            setSubmitting(false);
        }
    }
    return React.createElement("div", { className: "app-shell" },
        React.createElement("aside", { className: "sidebar" },
            React.createElement("div", { className: "brand" },
                React.createElement("div", { className: "brand-mark" },
                    React.createElement(Icon, { name: "book", size: 25 })),
                React.createElement("div", null,
                    React.createElement("strong", null, "Predictive"),
                    React.createElement("span", null, "SKETCHBOOK"))),
            React.createElement("div", { className: "sidebar-section" },
                React.createElement("div", { className: "sidebar-label" },
                    "YOUR SKETCHBOOKS",
                    React.createElement("button", { className: "icon-button", "aria-label": "Create sketchbook", onClick: () => setNewProject(true) },
                        React.createElement(Icon, { name: "plus", size: 16 }))),
                React.createElement("select", { "aria-label": "Choose sketchbook", className: "project-select", value: projectId, onChange: (event) => void run(() => loadProject(event.target.value)) },
                    React.createElement("option", { value: "", disabled: true }, "Select a sketchbook"),
                    projects.map(project => React.createElement("option", { key: project.id, value: project.id }, project.title))),
                React.createElement("button", { className: "sidebar-link", onClick: importProject },
                    React.createElement(Icon, { name: "folder", size: 16 }),
                    "Open project (.pskb)")),
            React.createElement("div", { className: "sidebar-section asset-section" },
                React.createElement("div", { className: "sidebar-label" },
                    "ASSET LIBRARY",
                    React.createElement("button", { className: "icon-button", "aria-label": "Create asset", disabled: !state, onClick: () => setAssetEditor('new') },
                        React.createElement(Icon, { name: "plus", size: 16 }))),
                React.createElement("input", { className: "asset-search", "aria-label": "Search assets", value: query, onChange: (event) => setQuery(event.target.value), placeholder: "Find an asset\u2026" }),
                React.createElement("div", { className: "asset-list" },
                    state?.assets.filter(item => item.name.toLowerCase().includes(query.toLowerCase())).map(item => {
                        const thumbnail = state.anchors.find(a => a.id === item.anchor_id) || state.anchors.find(a => a.asset_id === item.id);
                        return React.createElement("button", { className: item.id === asset?.id ? 'asset-row active' : 'asset-row', key: item.id, onClick: () => chooseAsset(item.id) },
                            thumbnail ? React.createElement("img", { src: mediaUrl(projectId, thumbnail.media_hash), alt: "" }) : React.createElement("div", { className: "asset-placeholder" },
                                React.createElement(Icon, { name: "layers" })),
                            React.createElement("span", null,
                                React.createElement("strong", null, item.name),
                                React.createElement("small", null,
                                    item.asset_class.replace('.2d', ''),
                                    " \u00B7 r",
                                    item.revision)));
                    }),
                    state && !state.assets.length && React.createElement("p", { className: "help" }, "Create the first character, prop, or background in this sketchbook.")),
                state && React.createElement("button", { className: "sidebar-link", onClick: importAssetPackage },
                    React.createElement(Icon, { name: "upload", size: 16 }),
                    "Import asset package")),
            React.createElement("div", { className: "sidebar-bottom" },
                React.createElement("button", { className: "sidebar-link", onClick: () => setShowJobs(true) },
                    React.createElement(Icon, { name: "clock" }),
                    "Generation jobs",
                    activeJobs > 0 && React.createElement("span", { className: "count" }, activeJobs)),
                React.createElement("button", { className: "sidebar-link", onClick: () => setShowSettings(true) },
                    React.createElement(Icon, { name: "settings" }),
                    "Connections & settings"),
                React.createElement("div", { className: "local-state" },
                    React.createElement("span", { className: "status-dot" }),
                    React.createElement("span", null, "Local workspace"),
                    React.createElement("code", null, "0.1.0")))),
        React.createElement("main", { className: "main-shell" },
            React.createElement("header", { className: "topbar" },
                React.createElement("div", { className: "breadcrumb" },
                    React.createElement(Icon, { name: "book", size: 16 }),
                    React.createElement("span", null, state?.project.title || 'Your creative workspace'),
                    asset && React.createElement(React.Fragment, null,
                        React.createElement("span", null, "/"),
                        React.createElement("strong", null, asset.name))),
                React.createElement("div", { className: "top-actions" },
                    busy && React.createElement("span", { className: "working" }, "Working\u2026"),
                    state && React.createElement("button", { className: "button secondary small", disabled: busy, onClick: () => run(() => saveDownload(`/projects/${projectId}/backup`, `${state.project.title}.pskb`), 'Portable project snapshot saved.') },
                        React.createElement(Icon, { name: "download", size: 15 }),
                        "Save project copy"))),
            error && React.createElement("div", { className: "error-banner", role: "alert" },
                React.createElement(Icon, { name: "info" }),
                React.createElement("span", null, error),
                React.createElement("button", { className: "icon-button", "aria-label": "Dismiss error", onClick: () => setError('') },
                    React.createElement(Icon, { name: "x" }))),
            !config ? React.createElement("div", { className: "empty-state" },
                React.createElement("h2", null, "Connecting to the local workspace\u2026"),
                error && React.createElement("button", { className: "button secondary", onClick: () => void bootstrap() }, "Reconnect")) : !state ? React.createElement("div", { className: "welcome" },
                React.createElement("div", { className: "welcome-art" },
                    React.createElement("div", { className: "welcome-page" },
                        React.createElement(Icon, { name: "book", size: 58 }),
                        React.createElement("span", null, "01 \u2192 02 \u2192 03")),
                    React.createElement("div", { className: "welcome-line" })),
                React.createElement("h1", null,
                    "Start with a drawing.",
                    React.createElement("br", null),
                    React.createElement("em", null, "Make it move.")),
                React.createElement("p", null, "Choose a still image, describe a small movement, and review the flipbook. Motion generation needs a compatible, approved method."),
                React.createElement("div", { className: "welcome-actions" },
                    React.createElement("button", { className: "button primary", disabled: busy, onClick: () => void startFromImage() },
                        React.createElement(Icon, { name: "upload" }),
                        "Start with an image"),
                    React.createElement("button", { className: "button secondary", onClick: () => setNewProject(true) }, "Create empty sketchbook"),
                    React.createElement("button", { className: "button secondary", disabled: busy, onClick: sample }, "Try sample flipbook")),
                React.createElement("p", { className: "help" }, "The sample is hand-scripted, not AI-predicted. Your picture remains a candidate until you explicitly approve it.")) : !asset ? React.createElement("div", { className: "empty-state" },
                React.createElement(Icon, { name: "layers", size: 40 }),
                React.createElement("h1", null, "Start with one picture."),
                React.createElement("p", null, "Choose a PNG, JPEG or WebP image. Review it before making your first flipbook."),
                React.createElement("div", { className: "welcome-actions" },
                    React.createElement("button", { className: "button primary", disabled: busy, onClick: () => void startFromImage() },
                        React.createElement(Icon, { name: "upload" }),
                        "Start with an image"),
                    React.createElement("button", { className: "button secondary", onClick: () => setAssetEditor('new') }, "Create an empty asset"))) : React.createElement(React.Fragment, null,
                React.createElement("div", { className: "asset-heading" },
                    React.createElement("div", null,
                        React.createElement("div", { className: "asset-type" },
                            asset.asset_class.replace('.2d', '').toUpperCase(),
                            " / REVISION ",
                            asset.revision),
                        React.createElement("div", { className: "asset-title" },
                            React.createElement("h1", null, asset.name),
                            React.createElement("button", { className: "text-button edit-asset", onClick: () => setAssetEditor(asset) }, "Edit identity")),
                        React.createElement("p", null, asset.description || 'Describe this subject to begin generating.')),
                    React.createElement("div", { className: "asset-heading-actions" },
                        React.createElement("button", { className: "button secondary small", onClick: () => setShowSchema(true) }, "View schema"),
                        React.createElement("button", { className: "button primary small", onClick: () => setView('publish') },
                            React.createElement(Icon, { name: "layers", size: 15 }),
                            "Publish asset"))),
                React.createElement("nav", { className: "workflow-tabs", "aria-label": "Authoring stages" }, ['anchor', 'motion', 'review', 'publish'].map((item, index) => React.createElement("button", { className: item === view ? 'workflow-tab active' : 'workflow-tab', key: item, "aria-current": item === view ? 'step' : undefined, onClick: () => setView(item) },
                    React.createElement("span", null, String(index + 1).padStart(2, '0')),
                    item === 'anchor' ? 'Starting image' : item === 'motion' ? 'Describe movement' : item === 'review' ? 'Review frames' : 'Save & reuse'))),
                sampleVisible && React.createElement("div", { className: "sample-note" },
                    React.createElement(Icon, { name: "info", size: 14 }),
                    React.createElement("span", null, "Sample artwork \u00B7 synthetic fixture, not AI-generated. Use it to test review, persistence, and exports.")),
                React.createElement("div", { className: "workbench" },
                    React.createElement("div", { className: "visual-workspace" },
                        React.createElement(Player, { projectId: projectId, anchor: anchor, clip: visibleClip, onFrame: setFrame, region: region, onRegion: setRegion, selectRegion: selecting }),
                        React.createElement("section", { className: "candidates" },
                            React.createElement("div", { className: "section-heading" },
                                React.createElement("h2", null,
                                    view === 'anchor' ? 'Anchor candidates' : 'Motion takes',
                                    " ",
                                    React.createElement("span", null, view === 'anchor' ? anchors.length : clips.length)),
                                React.createElement("div", { className: "candidate-import-actions" },
                                    view === 'anchor' && React.createElement("button", { className: "text-button", onClick: () => { setRequestFile(null); setRequestImage(null); setCandidateSource('user-import'); setError(''); setShowRequestCandidate(true); } },
                                        React.createElement(Icon, { name: "book", size: 14 }),
                                        "Add from asset request"),
                                    React.createElement("button", { className: "text-button", onClick: view === 'anchor' ? importImage : importVideo },
                                        React.createElement(Icon, { name: "upload", size: 14 }),
                                        view === 'anchor' ? 'Add candidate image' : 'Add candidate video'))),
                            React.createElement("div", { className: "candidate-row" },
                                view === 'anchor' ? anchors.map((item, index) => React.createElement("div", { className: 'anchor-candidate ' + (anchor?.id === item.id ? 'selected' : ''), key: item.id },
                                    React.createElement("button", { onClick: () => setAnchorId(item.id), "aria-label": 'Select anchor candidate ' + (index + 1) },
                                        React.createElement("img", { src: mediaUrl(projectId, item.media_hash), alt: 'Anchor candidate ' + (index + 1) })),
                                    React.createElement("div", null,
                                        React.createElement("strong", null,
                                            "Anchor ",
                                            index + 1),
                                        React.createElement("span", { className: 'status ' + item.status }, item.status)))) : clips.map((item, index) => React.createElement("button", { className: 'clip-candidate ' + (clip?.id === item.id ? 'selected' : ''), key: item.id, onClick: () => setClipId(item.id) },
                                    React.createElement("img", { src: mediaUrl(projectId, item.frames[0].hash), alt: "" }),
                                    React.createElement("span", null,
                                        React.createElement("small", null,
                                            "TAKE ",
                                            String(index + 1).padStart(2, '0')),
                                        React.createElement("strong", null, item.name),
                                        React.createElement("span", { className: 'status ' + item.status }, item.status)))),
                                (view === 'anchor' ? !anchors.length : !clips.length) && React.createElement("p", { className: "help" }, "No candidates yet. Add candidate media or generate a result.")),
                            view === 'anchor' && anchor && React.createElement("div", { className: "anchor-review" },
                                React.createElement("span", null,
                                    "Selected anchor: ",
                                    React.createElement("code", null,
                                        anchor.media_hash.slice(0, 10),
                                        "\u2026")),
                                React.createElement("div", null,
                                    React.createElement("button", { className: "button secondary small", onClick: () => run(() => api(`/projects/${projectId}/anchors/${anchor.id}/review`, 'POST', { status: 'rejected', expected_revision: asset.revision, notes: '' }), 'Anchor candidate rejected without deleting it.') }, "Reject"),
                                    React.createElement("button", { className: "button primary small", onClick: () => anchor.id === asset.anchor_id ? setView('motion') : void run(async () => { await api(`/projects/${projectId}/anchors/${anchor.id}/review`, 'POST', { status: 'approved', expected_revision: asset.revision, notes: '' }); setView('motion'); }, 'Starting image approved. Describe a small movement next.') },
                                        React.createElement(Icon, { name: "check", size: 15 }),
                                        anchor.id === asset.anchor_id ? 'Describe movement' : 'Use as starting image'))))),
                    (view === 'anchor' || view === 'motion') && React.createElement(GenerationPanel, { key: asset.id + view, projectId: projectId, asset: asset, anchors: anchors, kind: view, defaults: { ...state.project.defaults, ...(state.project.class_defaults?.[asset.asset_class] || {}), ...(asset.defaults || {}) }, config: config, region: region, onRegion: setRegion, onSelecting: setSelecting, onPlan: preview => { setPlan(preview); setAuthorized(false); idempotency.current = requestId(); }, onError: setError }),
                    view === 'review' && React.createElement(ReviewPanel, { key: clip?.id || 'no-clip', projectId: projectId, asset: asset, clip: clip, frame: frame, run: run, onDerived: setClipId }),
                    view === 'publish' && React.createElement(PublishPanel, { key: asset.id, projectId: projectId, asset: asset, clips: clips, publications: publications, run: run })),
                React.createElement("footer", { className: "workspace-footer" },
                    React.createElement("span", null,
                        React.createElement(Icon, { name: "lock", size: 12 }),
                        "Changes stored locally \u00B7 source frames preserved"),
                    React.createElement("span", null,
                        state.assets.length,
                        " assets \u00B7 ",
                        state.clips.length,
                        " clips \u00B7 ",
                        state.publications.length,
                        " publications")))),
        toast && React.createElement("div", { className: "toast", role: "status" },
            React.createElement(Icon, { name: "check", size: 17 }),
            toast),
        newProject && React.createElement(NewProject, { onClose: () => setNewProject(false), onCreate: async (title, style) => { const created = await api('/projects', 'POST', { title, style }); await loadProject(created.id); await refresh(); setView('anchor'); } }),
        assetEditor && state && React.createElement(AssetEditor, { projectId: projectId, asset: assetEditor === 'new' ? undefined : assetEditor, onClose: () => setAssetEditor(null), onSaved: id => { if (id)
                chooseAsset(id); void refresh(); } }),
        showSettings && config && React.createElement(SettingsModal, { config: config, onClose: () => setShowSettings(false), onSaved: () => void refresh(), notify: setToast }),
        showJobs && React.createElement(Modal, { title: "Generation jobs", wide: true, onClose: () => setShowJobs(false) },
            React.createElement("p", { className: "help" }, "Requests persist across restarts. Known requests can resume retrieval; uncertain paid submissions are never automatically repeated."),
            React.createElement(JobTray, { jobs: state?.jobs || [], run: run, onOpen: job => { chooseAsset(job.plan.asset_id); if (job.output?.kind === 'anchor') {
                    setAnchorId(job.output.id);
                    setView('anchor');
                }
                else {
                    setClipId(job.output?.id || '');
                    setView('review');
                } setShowJobs(false); } })),
        showRequestCandidate && asset && React.createElement(Modal, { title: "Add a candidate from an asset request", onClose: () => { if (!busy)
                setShowRequestCandidate(false); } },
            React.createElement("p", { className: "help" },
                "Choose an asset-request/v1 JSON for ",
                React.createElement("strong", null, asset.name),
                " in this sketchbook and a matching image. The candidate will be saved for review, never approved or generated automatically."),
            React.createElement("label", null,
                "Asset request JSON",
                React.createElement("input", { type: "file", accept: ".json,application/json", onChange: (event) => setRequestFile(event.target.files?.[0] || null) })),
            React.createElement("label", null,
                "Candidate image (PNG, JPEG or WebP)",
                React.createElement("input", { type: "file", accept: ".png,.jpg,.jpeg,.webp", onChange: (event) => setRequestImage(event.target.files?.[0] || null) })),
            React.createElement("label", null,
                "Candidate source",
                React.createElement("select", { value: candidateSource, onChange: (event) => setCandidateSource(event.target.value) },
                    React.createElement("option", { value: "user-import" }, "My file / unspecified source"),
                    React.createElement("option", { value: "assistant-generated" }, "Assistant-generated image"),
                    React.createElement("option", { value: "external-generated" }, "Other external generator"),
                    React.createElement("option", { value: "local-generated" }, "Local generator"))),
            error && React.createElement("p", { className: "error", role: "alert" }, error),
            React.createElement("div", { className: "modal-actions" },
                React.createElement("button", { className: "button secondary", disabled: busy, onClick: () => setShowRequestCandidate(false) }, "Cancel"),
                React.createElement("button", { className: "button primary", disabled: busy || !requestFile || !requestImage, onClick: () => void addRequestCandidate() }, busy ? 'Importing…' : 'Add candidate for review'))),
        showSchema && state && React.createElement(Modal, { title: "Resolved asset state", wide: true, onClose: () => setShowSchema(false) },
            React.createElement("p", { className: "help" }, "Read-only project data. Generation settings and approved media remain separately recorded. Exporting this authoring state includes private project provenance."),
            React.createElement("pre", { className: "schema-view" }, JSON.stringify({ schema: 'sketchbook-authoring/v1', project: state.project, asset, clips: clips.map(item => ({ id: item.id, name: item.name, status: item.status, fps: item.fps, frames: item.frames, entry_state: item.entry_state, exit_state: item.exit_state })) }, null, 2)),
            React.createElement("div", { className: "modal-actions" },
                React.createElement("button", { className: "button secondary", onClick: () => run(() => saveDownload(`/projects/${projectId}/schema`, 'authoring.json'), 'Authoring state exported.') },
                    React.createElement(Icon, { name: "download" }),
                    "Export private authoring JSON"))),
        plan && React.createElement(Modal, { title: "Review generation request", wide: true, onClose: () => { if (!submitting)
                setPlan(null); } },
            React.createElement("div", { className: "plan-summary" },
                React.createElement("div", null,
                    React.createElement("span", null, "Provider"),
                    React.createElement("strong", null, plan.plan.provider)),
                React.createElement("div", null,
                    React.createElement("span", null, "Operation"),
                    React.createElement("strong", null, plan.plan.kind === 'motion' ? `${plan.duration_seconds.toFixed(2)}s requested` : 'Anchor image')),
                React.createElement("div", null,
                    React.createElement("span", null, "Local allocation"),
                    React.createElement("strong", null,
                        "$",
                        (plan.plan.reservation_cents / 100).toFixed(2)))),
            React.createElement("blockquote", null, plan.plan.direction),
            React.createElement("p", { className: "help" },
                "Model/profile: ",
                React.createElement("code", null, plan.plan.model)),
            plan.warnings.map((warning, index) => React.createElement("div", { className: "notice", key: index },
                React.createElement(Icon, { name: "info", size: 16 }),
                React.createElement("span", null, warning))),
            React.createElement("label", { className: "checkline authorization" },
                React.createElement("input", { type: "checkbox", checked: authorized, onChange: (event) => setAuthorized(event.target.checked) }),
                React.createElement("span", null, plan.plan.provider === 'comfyui' ? 'Run this reviewed workflow on my local ComfyUI instance.' : 'I authorize this provider request, external processing of these inputs, and its potential provider charges.')),
            error && React.createElement("p", { className: "error", role: "alert" }, error),
            React.createElement("div", { className: "modal-actions" },
                React.createElement("button", { className: "button secondary", disabled: submitting, onClick: () => setPlan(null) }, "Cancel"),
                React.createElement("button", { className: "button primary", disabled: !authorized || submitting, onClick: submitPlan },
                    React.createElement(Icon, { name: "spark" }),
                    submitting ? 'Submitting once…' : 'Submit generation request'))));
}

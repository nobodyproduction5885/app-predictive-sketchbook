import React, {useState, ChangeEvent} from '../react.js';
import {Asset, Clip, Point, Publication} from '../types.js';
import {api, saveDownload} from '../api.js';
import {Icon} from './Icon.js';

export function PublishPanel({projectId, asset, clips, publications, run}: {
  projectId: string; asset: Asset; clips: Clip[]; publications: Publication[];
  run: (task: () => Promise<unknown>, message?: string) => Promise<void>;
}) {
  const [version, setVersion] = useState('1.0.0');
  const [selected, setSelected] = useState(clips.filter(clip => clip.status === 'approved').map(clip => clip.id));
  const [rights, setRights] = useState(false);
  const [privateInfo, setPrivateInfo] = useState(false);
  const [points, setPoints] = useState(JSON.stringify(asset.anchors, null, 2));
  const approved = clips.filter(clip => clip.status === 'approved');
  return <aside className="inspector"><div className="inspector-heading"><div className="step-number">04</div><div><h2>Make it reusable</h2><p>Publish a frozen asset revision.</p></div></div>
    <div className="package-summary"><Icon name="layers" size={26}/><div><strong>{asset.name}</strong><span>{asset.asset_class} · {approved.length ? 'flipbook' : 'static image'}</span></div></div>
    <label>Published version<input value={version} onChange={(e: ChangeEvent<HTMLInputElement>) => setVersion(e.target.value)} placeholder="1.0.0"/></label>
    <div className="field-label">Approved clips</div>{approved.length ? <div className="clip-checks">{approved.map(clip => <label className="checkline" key={clip.id}><input type="checkbox" checked={selected.includes(clip.id)} onChange={(e: ChangeEvent<HTMLInputElement>) => setSelected(e.target.checked ? [...selected, clip.id] : selected.filter(id => id !== clip.id))}/><span>{clip.name}</span></label>)}</div> : <p className="help">No approved clips. A static asset can still be published after its anchor is approved.</p>}
    <div className="capability-box"><div>Declared capabilities</div><code>transform.2d</code>{selected.length > 0 && <code>clip.play</code>}<p>Baked motion is not a rig. No arbitrary look-at, speech, or pointing capability is implied.</p></div>
    <details><summary>Attachment anchors</summary><label>Normalized anchor coordinates<textarea className="code-input" rows={7} value={points} onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setPoints(e.target.value)}/></label><button className="button secondary small" onClick={() => run(() => api(`/projects/${projectId}/assets/${asset.id}/anchors/points`, 'POST', {expected_revision: asset.revision, anchors: JSON.parse(points) as Point[]}), 'Attachment anchors saved.')}>Validate & save anchors</button><p className="help">Top-left origin. x increases right, y down. Each value is between 0 and 1.</p></details>
    <label className="checkline"><input type="checkbox" checked={rights} onChange={(e: ChangeEvent<HTMLInputElement>) => setRights(e.target.checked)}/><span>I reviewed usage rights for this export.</span></label>
    <label className="checkline"><input type="checkbox" checked={privateInfo} onChange={(e: ChangeEvent<HTMLInputElement>) => setPrivateInfo(e.target.checked)}/><span>Include private prompts and provenance</span></label>
    <p className="help">Private generation details are excluded by default. Technical illustrations still need independent review.</p>
    <button className="button primary full" disabled={!rights || !asset.anchor_id} onClick={() => run(() => api(`/projects/${projectId}/assets/${asset.id}/publish`, 'POST', {expected_revision: asset.revision, version, clip_ids: selected, rights_acknowledged: rights, include_private_provenance: privateInfo}), 'Immutable asset package published locally.')}><Icon name="lock"/>Publish asset revision</button>
    <div className="publication-list"><h3>Published revisions</h3>{publications.length ? publications.map(publication => <div className="publication" key={publication.id}><div><strong>Version {publication.version}</strong><code>{publication.hash.slice(0, 12)}…</code></div><button className="icon-button" aria-label={'Download version ' + publication.version} onClick={() => run(() => saveDownload(`/projects/${projectId}/publications/${publication.id}`, `${asset.name}-${publication.version}.sketchasset`), 'Asset package downloaded.')}><Icon name="download"/></button></div>) : <p className="help">Nothing published yet. Published versions are never overwritten.</p>}</div>
    <div className="notice"><Icon name="info" size={16}/><span>asset-package/v1 is consumer-neutral. Publish once, then validate and pin the exact package bytes in any compatible production tool.</span></div>
  </aside>;
}

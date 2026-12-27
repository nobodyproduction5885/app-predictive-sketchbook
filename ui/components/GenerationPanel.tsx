import React, {useState, ChangeEvent} from '../react.js';
import {Asset, Anchor, Config, GenerationPlan, PlanPreview, Rectangle, Settings} from '../types.js';
import {api} from '../api.js';
import {Icon} from './Icon.js';

export function GenerationPanel({projectId, asset, anchors, kind, defaults, config, region, onRegion, onSelecting, onPlan, onError}: {
  projectId: string; asset: Asset; anchors: Anchor[]; kind: 'anchor' | 'motion'; defaults: Settings;
  config: Config; region: Rectangle | null; onRegion: (region: Rectangle | null) => void;
  onSelecting: (value: boolean) => void; onPlan: (preview: PlanPreview) => void; onError: (message: string) => void;
}) {
  const [direction, setDirection] = useState(kind === 'anchor' ? asset.description : 'Blink once, tilt the head slightly, then return to neutral.');
  const [provider, setProvider] = useState<'openai' | 'fal' | 'comfyui'>(kind === 'anchor' ? 'openai' : 'fal');
  const [settings, setSettings] = useState(defaults);
  const [reference, setReference] = useState(kind === 'anchor' ? '' : asset.anchor_id || '');
  const [allocation, setAllocation] = useState('0.50');
  const [background, setBackground] = useState('opaque');
  const [quality, setQuality] = useState('medium');
  const [loop, setLoop] = useState(kind === 'motion');
  const [selection, setSelection] = useState(false);
  const [busy, setBusy] = useState(false);
  const approved = anchors.filter(anchor => anchor.status === 'approved');
  async function plan() {
    setBusy(true);
    try {
      const value: GenerationPlan = {schema_version: '1.0', kind, provider, asset_id: asset.id,
        expected_revision: asset.revision, direction, reference_id: reference || (kind === 'motion' ? asset.anchor_id : null),
        settings, quality, background, loop_requested: loop, editable_region: region,
        reservation_cents: provider === 'comfyui' ? 0 : Math.round(Number(allocation) * 100),
        acknowledge_external_processing: provider !== 'comfyui', model: '', workflow_hash: null};
      onPlan(await api<PlanPreview>(`/projects/${projectId}/plan`, 'POST', value));
    } catch (error) {onError(error instanceof Error ? error.message : String(error));} finally {setBusy(false);}
  }
  const presets = kind === 'anchor' ? [
    ['Clean silhouette', 'Create a full-body pencil sketch with a clear silhouette, consistent proportions, and a simple background.'],
    ['Expression variant', 'Preserve this character exactly, changing only the expression to gently skeptical.'],
  ] : [
    ['Blink & pause', 'Hold still, blink once, then pause with a curious expression. Keep the camera fixed.'],
    ['Subtle breathing', 'A very subtle breathing motion. Keep the identity, background, and camera unchanged.'],
    ['Double take', 'Glance slightly to the side, pause, then return with a surprised expression. Minimal movement.'],
  ];
  return <aside className="inspector">
    <div className="inspector-heading"><div className="step-number">{kind === 'anchor' ? '01' : '02'}</div><div><h2>{kind === 'anchor' ? 'Establish the identity' : 'Direct the next movement'}</h2><p>{kind === 'anchor' ? 'Give the application a visual brief.' : 'A little motion. The same character.'}</p></div></div>
    <label className="primary-label">{kind === 'anchor' ? 'What should it draw?' : 'What happens next?'}<textarea rows={5} value={direction} onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setDirection(e.target.value)} placeholder="Describe the visual result…"/></label>
    <div className="presets">{presets.map(([label, text]) => <button key={label} onClick={() => setDirection(text)}>{label}</button>)}</div>
    <label>Generation provider<select value={provider} onChange={(e: ChangeEvent<HTMLSelectElement>) => setProvider(e.target.value as typeof provider)}>{kind === 'anchor' ? <option value="openai">OpenAI · anchor image</option> : <option value="fal">fal · Wan 2.2 motion</option>}<option value="comfyui">ComfyUI · local workflow</option></select></label>
    <label>Reference identity<select value={reference || (kind === 'motion' ? asset.anchor_id || '' : '')} onChange={(e: ChangeEvent<HTMLSelectElement>) => setReference(e.target.value)}><option value="">{kind === 'anchor' ? 'New subject · no reference' : 'Select an approved anchor'}</option>{approved.map((anchor, i) => <option key={anchor.id} value={anchor.id}>Anchor {i + 1}{anchor.id === asset.anchor_id ? ' · active identity' : ''}</option>)}</select></label>
    {kind === 'motion' ? <>
      <div className="two-col"><label>Frames<input type="number" min={17} max={161} value={settings.frames} onChange={(e: ChangeEvent<HTMLInputElement>) => setSettings({...settings, frames: Number(e.target.value)})}/></label><label>Playback rate<select value={settings.fps} onChange={(e: ChangeEvent<HTMLSelectElement>) => setSettings({...settings, fps: Number(e.target.value), cadence: Number(e.target.value) / 2})}><option value="12">12 fps</option><option value="24">24 fps</option><option value="30">30 fps</option><option value="60">60 fps</option></select></label></div>
      <label>Drawing cadence<select value={settings.cadence} onChange={(e: ChangeEvent<HTMLSelectElement>) => setSettings({...settings, cadence: Number(e.target.value)})}>{[1, 2, 3, 4, 5, 6, 10, 12, 15, 24, 30, 60].filter(n => settings.fps % n === 0).map(n => <option key={n} value={n}>{n} drawings / second</option>)}</select></label>
      <label className="checkline"><input type="checkbox" checked={loop} onChange={(e: ChangeEvent<HTMLInputElement>) => setLoop(e.target.checked)}/><span>Request a return to the starting pose</span></label>
      <div className="region-setting"><button className={selection ? 'button secondary selected' : 'button secondary'} onClick={() => {setSelection(!selection); onSelecting(!selection);}}><Icon name="lock" size={15}/>{selection ? 'Finish region selection' : 'Protect outside a region'}</button>{region && <button className="text-button" onClick={() => {onRegion(null); setSelection(false); onSelecting(false);}}>Clear region</button>}</div>
      {region && <p className="help">Editable: {(region.width * 100).toFixed(0)}% × {(region.height * 100).toFixed(0)}%. Outside pixels will be restored from the resized anchor.</p>}
    </> : <div className="two-col"><label>Quality<select value={quality} onChange={(e: ChangeEvent<HTMLSelectElement>) => setQuality(e.target.value)}><option value="low">Draft</option><option value="medium">Standard</option><option value="high">High</option><option value="auto">Auto</option></select></label><label>Background<select value={background} onChange={(e: ChangeEvent<HTMLSelectElement>) => setBackground(e.target.value)}><option value="opaque">Paper</option><option value="transparent">Transparent</option><option value="auto">Auto</option></select></label></div>}
    <details><summary>Generation details</summary><label>Seed<input type="number" min={0} max={2147483647} value={settings.seed} onChange={(e: ChangeEvent<HTMLInputElement>) => setSettings({...settings, seed: Number(e.target.value)})}/></label><p className="help">Seeds are recorded where supported. They do not guarantee identical regeneration.</p></details>
    {provider !== 'comfyui' && <label>Request allocation (USD)<input type="number" min="0.01" step="0.01" value={allocation} onChange={(e: ChangeEvent<HTMLInputElement>) => setAllocation(e.target.value)}/><span className="help">Your reservation, not a provider price quote.</span></label>}
    <div className="inspector-bottom">
      <button className="button primary full" disabled={busy || direction.trim().length < 3} onClick={plan}><Icon name="spark"/>{busy ? 'Resolving plan…' : kind === 'anchor' ? 'Review anchor request' : 'Review prediction request'}<Icon name="arrow" size={16}/></button>
      <p className="help centered">{provider !== 'comfyui' && !config.cloud_enabled ? 'Cloud generation is disabled in Settings.' : 'Nothing is submitted until you approve the plan.'}</p>
    </div>
  </aside>;
}

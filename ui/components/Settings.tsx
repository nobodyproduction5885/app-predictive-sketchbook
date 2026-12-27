import React, {useState, ChangeEvent} from '../react.js';
import {Config} from '../types.js';
import {api, chooseFile, upload} from '../api.js';
import {Modal} from './Modal.js';
import {Icon} from './Icon.js';

export function SettingsModal({config, onClose, onSaved, notify}: {config: Config; onClose: () => void; onSaved: () => void; notify: (message: string) => void}) {
  const [value, setValue] = useState(config);
  const [openai, setOpenai] = useState('');
  const [fal, setFal] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function save() {
    setBusy(true); setError('');
    try {
      if (openai) {await api('/credentials', 'POST', {provider: 'openai', key: openai}); setOpenai('');}
      if (fal) {await api('/credentials', 'POST', {provider: 'fal', key: fal}); setFal('');}
      await api('/settings', 'PUT', {cloud_enabled: value.cloud_enabled,
        session_budget_cents: value.session_budget_cents, openai_model: value.openai_model,
        comfy_url: value.comfy_url, ffmpeg: value.ffmpeg, ffprobe: value.ffprobe});
      notify('Settings saved. No generation request has been sent.'); onSaved(); onClose();
    } catch (caught) {setError(String(caught instanceof Error ? caught.message : caught));} finally {setBusy(false);}
  }
  async function workflow() {
    const file = await chooseFile('.json'); if (!file) return;
    try {const result = await upload<{kind: string}>('/workflows', file); notify(`Reviewed ${result.kind} workflow stored.`); onSaved();}
    catch (caught) {setError(caught instanceof Error ? caught.message : String(caught));}
  }
  return <Modal title="Connections & local settings" onClose={onClose} wide>
    <div className="settings-grid">
      <section><h3>Generation providers</h3><p className="help">Credentials stay in the local host. Storage: {config.credential_storage}.</p>
        <label>OpenAI image credential <span className="muted">{config.credentials.openai ? 'Configured' : 'Not configured'}</span><input type="password" autoComplete="off" placeholder="Enter a credential to store locally" value={openai} onChange={(e: ChangeEvent<HTMLInputElement>) => setOpenai(e.target.value)}/></label>
        <label>Image model<input value={value.openai_model} onChange={(e: ChangeEvent<HTMLInputElement>) => setValue({...value, openai_model: e.target.value})}/></label>
        <label>fal motion credential <span className="muted">{config.credentials.fal ? 'Configured' : 'Not configured'}</span><input type="password" autoComplete="off" placeholder="Enter a credential to store locally" value={fal} onChange={(e: ChangeEvent<HTMLInputElement>) => setFal(e.target.value)}/></label>
        <div className="notice"><Icon name="info"/><span>Saving credentials does not enable spending or send any artwork.</span></div>
      </section>
      <section><h3>Authorization & allocations</h3>
        <label className="checkline"><input type="checkbox" checked={value.cloud_enabled} onChange={(e: ChangeEvent<HTMLInputElement>) => setValue({...value, cloud_enabled: e.target.checked})}/><span>Allow explicitly approved cloud requests</span></label>
        <label>Cumulative local allocation limit (USD)<input type="number" min="0" max="1000" step="0.01" value={value.session_budget_cents / 100} onChange={(e: ChangeEvent<HTMLInputElement>) => setValue({...value, session_budget_cents: Math.round(Number(e.target.value) * 100)})}/></label>
        <p className="help">${(config.allocated_cents / 100).toFixed(2)} allocated across submitted jobs. This is a local planning guard, not provider pricing or a billing guarantee. Reservations are conservatively retained after submission.</p>
        <h3>Local ComfyUI</h3><label>Loopback address<input value={value.comfy_url} onChange={(e: ChangeEvent<HTMLInputElement>) => setValue({...value, comfy_url: e.target.value})}/></label>
        <button className="button secondary" onClick={workflow}><Icon name="upload"/>Import reviewed workflow</button>
        <p className="help">Anchor: {config.workflows.anchor ? 'configured' : 'not configured'} · Motion: {config.workflows.motion ? 'configured' : 'not configured'}. Native node allowlist only. See docs/PROVIDERS.md.</p>
      </section>
    </div>
    <details className="settings-advanced"><summary>Media tools</summary><div className="two-col"><label>FFmpeg executable<input value={value.ffmpeg} onChange={(e: ChangeEvent<HTMLInputElement>) => setValue({...value, ffmpeg: e.target.value})}/></label><label>FFprobe executable<input value={value.ffprobe} onChange={(e: ChangeEvent<HTMLInputElement>) => setValue({...value, ffprobe: e.target.value})}/></label></div><p className="help">Use installed tools or explicit executable paths. The app does not install or download codecs automatically.</p></details>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="modal-actions"><button className="button secondary" onClick={onClose}>Cancel</button><button className="button primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save settings'}</button></div>
  </Modal>;
}

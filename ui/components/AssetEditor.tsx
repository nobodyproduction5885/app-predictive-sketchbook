import React, {useState, ChangeEvent} from '../react.js';
import {Asset} from '../types.js';
import {Modal} from './Modal.js';
import {api} from '../api.js';

export function AssetEditor({projectId, asset, onClose, onSaved}: {projectId: string; asset?: Asset; onClose: () => void; onSaved: (id?: string) => void}) {
  const [name, setName] = useState(asset?.name || '');
  const [description, setDescription] = useState(asset?.description || '');
  const [identity, setIdentity] = useState(asset?.identity || '');
  const [kind, setKind] = useState(asset?.asset_class || 'character.2d');
  const [depiction, setDepiction] = useState(asset?.depiction || 'fictional');
  const [rights, setRights] = useState(asset?.rights || 'pending');
  const [sources, setSources] = useState(asset?.source_notes || '');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit() {
    setBusy(true); setError('');
    try {
      const value = {name, description, identity, asset_class: kind, depiction};
      const result = asset ? await api<Asset>(`/projects/${projectId}/assets/${asset.id}`, 'PATCH', {...value, source_notes: sources, rights, anchor_id: asset.anchor_id, expected_revision: asset.revision})
        : await api<Asset>(`/projects/${projectId}/assets`, 'POST', value);
      onSaved(result.id); onClose();
    } catch (caught) {setError(caught instanceof Error ? caught.message : String(caught));} finally {setBusy(false);}
  }
  return <Modal title={asset ? 'Asset identity & provenance' : 'Create a reusable asset'} onClose={onClose}>
    <label>Name<input autoFocus value={name} maxLength={120} onChange={(e: ChangeEvent<HTMLInputElement>) => setName(e.target.value)} placeholder="Professor Owl"/></label>
    <div className="two-col"><label>Asset class<select value={kind} onChange={(e: ChangeEvent<HTMLSelectElement>) => setKind(e.target.value)}><option value="character.2d">Character</option><option value="prop.2d">Prop</option><option value="background.2d">Background</option><option value="diagram.2d">Diagram</option></select></label>
      <label>Depiction<select value={depiction} onChange={(e: ChangeEvent<HTMLSelectElement>) => setDepiction(e.target.value)}><option value="fictional">Fictional</option><option value="decorative">Decorative</option><option value="schematic">Schematic</option><option value="technical">Technical — needs review</option></select></label></div>
    <label>Subject description<textarea rows={3} value={description} onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setDescription(e.target.value)} placeholder="Describe the subject the application should draw."/></label>
    <label>Identity requirements<textarea rows={2} value={identity} onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setIdentity(e.target.value)} placeholder="Round glasses, short beak, two wings. Keep these details consistent."/></label>
    {asset && <><label>Source and review notes<textarea rows={2} value={sources} onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setSources(e.target.value)}/></label><label>Rights review<select value={rights} onChange={(e: ChangeEvent<HTMLSelectElement>) => setRights(e.target.value)}><option value="pending">Pending</option><option value="user_reviewed">Reviewed by user</option><option value="restricted">Restricted — block publishing</option></select></label></>}
    <p className="help">No drawing is required. Technical accuracy and usage rights are not inferred from generated appearance.</p>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="modal-actions"><button className="button secondary" onClick={onClose}>Cancel</button><button className="button primary" disabled={busy || !name.trim()} onClick={submit}>{busy ? 'Saving…' : asset ? 'Save changes' : 'Create asset'}</button></div>
  </Modal>;
}

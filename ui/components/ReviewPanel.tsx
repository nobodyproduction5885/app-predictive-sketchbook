import React, {useState, ChangeEvent} from '../react.js';
import {Asset, Clip} from '../types.js';
import {api, saveDownload} from '../api.js';
import {Icon} from './Icon.js';

export function ReviewPanel({projectId, asset, clip, frame, run, onDerived}: {
  projectId: string; asset: Asset; clip?: Clip; frame: number;
  run: (task: () => Promise<unknown>, message?: string) => Promise<void>; onDerived: (id: string) => void;
}) {
  const [name, setName] = useState(clip?.name || '');
  const [start, setStart] = useState(1);
  const [end, setEnd] = useState(clip?.frames.length || 1);
  const [reverse, setReverse] = useState(false);
  const [pingPong, setPingPong] = useState(false);
  const [hold, setHold] = useState(1);
  const [notes, setNotes] = useState('');
  const [entry, setEntry] = useState(clip?.entry_state || 'unspecified');
  const [exit, setExit] = useState(clip?.exit_state || 'unspecified');
  async function derive() {
    if (!clip) return;
    const result = await api<Clip>(`/projects/${projectId}/clips/${clip.id}/derive`, 'POST', {
      expected_revision: asset.revision, name: name || 'Derived clip', start: start - 1, end, reverse,
      ping_pong: pingPong, hold, entry_state: entry, exit_state: exit});
    onDerived(result.id);
  }
  return <aside className="inspector"><div className="inspector-heading"><div className="step-number">03</div><div><h2>Review the sequence</h2><p>Approve what you actually see.</p></div></div>
    {clip ? <>
      <div className="review-status"><span className={'status ' + clip.status}>{clip.status}</span><span>{clip.frames.length} drawings · {clip.fps} fps</span></div>
      <div className="quality-row"><span>Loop boundary difference</span><strong>{((clip.diagnostics?.loop_difference || 0) * 100).toFixed(1)}%</strong></div>
      <p className="help">Pixel difference is a diagnostic, not an identity or accuracy score.</p>
      {clip.diagnostics?.warnings.map((warning, i) => <div className="notice warn" key={i}><Icon name="info" size={16}/><span>{warning}</span></div>)}
      <label>Review notes<textarea rows={2} value={notes} onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setNotes(e.target.value)} placeholder="Identity, motion, line stability, and seams…"/></label>
      <div className="two-col"><button className="button primary" onClick={() => run(() => api(`/projects/${projectId}/clips/${clip.id}/review`, 'POST', {status: 'approved', expected_revision: asset.revision, notes}), 'Clip approved. Original frames are preserved.')}><Icon name="check"/>Approve</button><button className="button secondary" onClick={() => run(() => api(`/projects/${projectId}/clips/${clip.id}/review`, 'POST', {status: 'rejected', expected_revision: asset.revision, notes}), 'Candidate rejected without deleting it.')}><Icon name="x"/>Reject</button></div>
      <details open><summary>Create a non-destructive edit</summary><label>Clip name<input value={name} onChange={(e: ChangeEvent<HTMLInputElement>) => setName(e.target.value)}/></label>
        <div className="two-col"><label>First drawing<input type="number" min={1} max={clip.frames.length} value={start} onChange={(e: ChangeEvent<HTMLInputElement>) => setStart(Number(e.target.value))}/></label><label>Last drawing<input type="number" min={start} max={clip.frames.length} value={end} onChange={(e: ChangeEvent<HTMLInputElement>) => setEnd(Number(e.target.value))}/></label></div>
        <div className="two-col"><label>Entry state<input value={entry} onChange={(e: ChangeEvent<HTMLInputElement>) => setEntry(e.target.value)}/></label><label>Exit state<input value={exit} onChange={(e: ChangeEvent<HTMLInputElement>) => setExit(e.target.value)}/></label></div>
        <label className="checkline"><input type="checkbox" checked={reverse} onChange={(e: ChangeEvent<HTMLInputElement>) => setReverse(e.target.checked)}/><span>Reverse the selected range</span></label>
        <label className="checkline"><input type="checkbox" checked={pingPong} onChange={(e: ChangeEvent<HTMLInputElement>) => setPingPong(e.target.checked)}/><span>Ping-pong playback (not AI inbetweening)</span></label>
        <label>Hold multiplier<input type="number" min={1} max={24} value={hold} onChange={(e: ChangeEvent<HTMLInputElement>) => setHold(Number(e.target.value))}/></label>
        <button className="button secondary full" onClick={() => run(derive, 'Derived clip created. Review it before publishing.')}><Icon name="layers"/>Create edited candidate</button>
      </details>
      <button className="text-button" onClick={() => run(() => api(`/projects/${projectId}/clips/${clip.id}/frame-anchor/${frame}`, 'POST', {}), 'Frame saved as an anchor candidate. Approve it to use as a continuation reference.')}><Icon name="plus" size={15}/>Use this frame as an anchor candidate</button>
      <details><summary>Standalone exports</summary><p className="help">Video formats use white paper. Asset packages and PNG sequences retain available alpha.</p><div className="export-buttons">{['mp4', 'webm', 'gif', 'frames', 'contact'].map(kind => <button key={kind} className="button secondary small" onClick={() => run(() => saveDownload(`/projects/${projectId}/clips/${clip.id}/export/${kind}`, `${clip.name}.${kind === 'frames' ? 'zip' : kind === 'contact' ? 'png' : kind}`), 'Export ready.')}><Icon name="download" size={14}/>{kind === 'frames' ? 'PNG sequence' : kind === 'contact' ? 'Contact sheet' : kind.toUpperCase()}</button>)}</div></details>
    </> : <div className="empty-inspector"><Icon name="film" size={28}/><p>Generate or import a motion clip to review it.</p></div>}
  </aside>;
}

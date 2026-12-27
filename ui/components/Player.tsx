import React, {useState, useEffect, useMemo, useRef, PointerEvent} from '../react.js';
import {Anchor, Clip, Rectangle} from '../types.js';
import {mediaUrl} from '../api.js';
import {Icon} from './Icon.js';

export function Player({projectId, anchor, clip, onFrame, region, onRegion, selectRegion = false}: {
  projectId: string; anchor?: Anchor; clip?: Clip; onFrame: (index: number) => void;
  region: Rectangle | null; onRegion: (region: Rectangle | null) => void; selectRegion?: boolean;
}) {
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [contact, setContact] = useState(false);
  const [onion, setOnion] = useState(false);
  const [scale, setScale] = useState(100);
  const start = useRef<{x: number; y: number} | null>(null);
  const offsets = useMemo(() => {
    let total = 0; return (clip?.frames || []).map(frame => {const value = total; total += frame.ticks; return value;});
  }, [clip?.id]);
  const total = clip?.frames.reduce((sum, frame) => sum + frame.ticks, 0) || 1;
  const actual = Math.min(index, (clip?.frames.length || 1) - 1);
  const hash = clip?.frames[actual]?.hash || anchor?.media_hash;
  useEffect(() => {setIndex(0); setPlaying(false); setContact(false);}, [clip?.id, anchor?.id]);
  useEffect(() => {onFrame(actual);}, [actual]);
  useEffect(() => {
    if (!playing || !clip) return;
    let request = 0;
    const epoch = performance.now() - (offsets[actual] || 0) * 1000 / clip.fps;
    function tick(now: number) {
      const position = Math.floor((now - epoch) * clip!.fps / 1000) % total;
      let next = 0;
      for (let i = 0; i < offsets.length; i++) {if (offsets[i] <= position) next = i; else break;}
      setIndex(next); request = requestAnimationFrame(tick);
    }
    request = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(request);
  }, [playing, clip?.id]);
  useEffect(() => {
    function key(event: KeyboardEvent) {
      const target = event.target as HTMLElement;
      if (target.closest('input,textarea,select,button,[role="dialog"]') || !clip) return;
      if (event.code === 'Space') {event.preventDefault(); setPlaying(value => !value);}
      if (event.key === 'ArrowRight') {setPlaying(false); setIndex(value => Math.min(clip.frames.length - 1, value + 1));}
      if (event.key === 'ArrowLeft') {setPlaying(false); setIndex(value => Math.max(0, value - 1));}
    }
    document.addEventListener('keydown', key); return () => document.removeEventListener('keydown', key);
  }, [clip?.id]);
  function location(event: PointerEvent<HTMLDivElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    return {x: Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)),
      y: Math.max(0, Math.min(1, (event.clientY - bounds.top) / bounds.height))};
  }
  function regionStart(event: PointerEvent<HTMLDivElement>) {
    if (!selectRegion) return;
    event.preventDefault(); start.current = location(event); event.currentTarget.setPointerCapture(event.pointerId);
  }
  function regionMove(event: PointerEvent<HTMLDivElement>) {
    if (!start.current || !selectRegion) return;
    const current = location(event), first = start.current;
    const width = Math.abs(first.x - current.x), height = Math.abs(first.y - current.y);
    if (width > .005 && height > .005) onRegion({x: Math.min(first.x, current.x), y: Math.min(first.y, current.y), width, height});
  }
  return <section className="player" aria-label="Asset preview">
    <div className="canvas-tools"><div className="canvas-caption"><Icon name="film" size={15}/><span>{clip ? 'Motion preview' : 'Anchor drawing'}</span></div>
      <div className="toolbar-right">
        {clip && <><button className={onion ? 'tool active' : 'tool'} onClick={() => setOnion(!onion)} aria-pressed={onion}>Onion skin</button>
          <button className={contact ? 'tool active' : 'tool'} onClick={() => setContact(!contact)} aria-label="Toggle contact sheet"><Icon name="grid" size={15}/></button></>}
        <select aria-label="Preview scale" value={scale} onChange={(event: {target: HTMLSelectElement}) => setScale(Number(event.target.value))}><option value="80">80%</option><option value="100">Fit</option><option value="115">115%</option></select>
      </div>
    </div>
    <div className={'stage ' + (selectRegion ? 'selecting' : '')}>
      {hash ? contact && clip ? <div className="contact-grid">{clip.frames.map((frame, i) => <button key={i} onClick={() => {setIndex(i); setContact(false); setPlaying(false);}} aria-label={'Select frame ' + (i + 1)}><img src={mediaUrl(projectId, frame.hash)} alt={'Drawing ' + (i + 1)}/><span>{String(i + 1).padStart(2, '0')}</span></button>)}</div> :
        <div className="paper-wrap" style={{transform: `scale(${scale / 100})`}}>
          <div className="paper" onPointerDown={regionStart} onPointerMove={regionMove} onPointerUp={() => {start.current = null;}} onPointerCancel={() => {start.current = null;}}>
            <img className="drawing" src={mediaUrl(projectId, hash)} alt={clip ? `Animation drawing ${actual + 1}` : 'Selected anchor drawing'} draggable={false}/>
            {onion && clip && actual > 0 && <img className="onion" src={mediaUrl(projectId, clip.frames[actual - 1].hash)} alt="Previous drawing overlay" draggable={false}/>}
            {selectRegion && region && <div className="region" style={{left: region.x * 100 + '%', top: region.y * 100 + '%', width: region.width * 100 + '%', height: region.height * 100 + '%'}}><span>Editable</span></div>}
          </div>
          <div className="paper-foot"><span>{clip ? String(actual + 1).padStart(3, '0') : 'ANCHOR'}</span><span>{clip ? `${clip.fps} fps · ${clip.frames[actual].ticks} ticks` : 'Identity reference'}</span></div>
        </div> : <div className="canvas-empty"><div className="empty-icon"><Icon name="spark" size={34}/></div><h2>Every motion begins<br/>with a drawing.</h2><p>Describe your subject or add a candidate image.<br/>The application draws. You direct.</p></div>}
      <span className="stage-label">{selectRegion ? 'Drag a rectangle. Pixels outside it will be restored.' : 'PREDICTIVE SKETCHBOOK'}</span>
    </div>
    {clip ? <div className="timeline">
      <div className="transport"><div className="transport-buttons">
        <button className="icon-button" aria-label="Previous frame" onClick={() => {setPlaying(false); setIndex(Math.max(0, actual - 1));}}><Icon name="back" size={15}/></button>
        <button className="play-button" aria-label={playing ? 'Pause' : 'Play'} onClick={() => setPlaying(!playing)}><Icon name={playing ? 'pause' : 'play'} size={16}/></button>
        <button className="icon-button" aria-label="Next frame" onClick={() => {setPlaying(false); setIndex(Math.min(clip.frames.length - 1, actual + 1));}}><Icon name="next" size={15}/></button>
        <span className="timecode">{String(actual + 1).padStart(2, '0')} <span>/ {String(clip.frames.length).padStart(2, '0')}</span></span>
      </div><span className="timeline-summary">{(total / clip.fps).toFixed(2)}s <span>·</span> {clip.frames.length} drawings <span>·</span> looping preview</span></div>
      <input type="range" className="scrubber" aria-label="Frame position" min={0} max={clip.frames.length - 1} value={actual} onChange={(event: {target: HTMLInputElement}) => {setPlaying(false); setIndex(Number(event.target.value));}}/>
      <div className="filmstrip">{clip.frames.map((frame, i) => <button key={i} className={i === actual ? 'frame selected' : 'frame'} onClick={() => {setPlaying(false); setIndex(i);}} aria-label={'Go to drawing ' + (i + 1)} aria-pressed={i === actual}><img src={mediaUrl(projectId, frame.hash)} alt="" loading="lazy"/><span>{String(i + 1).padStart(2, '0')}</span></button>)}</div>
    </div> : <div className="anchor-footer"><Icon name="lock" size={14}/><span>Approve an anchor to establish a reusable visual identity.</span></div>}
  </section>;
}

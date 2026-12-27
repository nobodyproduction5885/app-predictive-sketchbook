import React, { useState, useEffect, useMemo, useRef } from '../react.js';
import { mediaUrl } from '../api.js';
import { Icon } from './Icon.js';
export function Player({ projectId, anchor, clip, onFrame, region, onRegion, selectRegion = false }) {
    const [index, setIndex] = useState(0);
    const [playing, setPlaying] = useState(false);
    const [contact, setContact] = useState(false);
    const [onion, setOnion] = useState(false);
    const [scale, setScale] = useState(100);
    const start = useRef(null);
    const offsets = useMemo(() => {
        let total = 0;
        return (clip?.frames || []).map(frame => { const value = total; total += frame.ticks; return value; });
    }, [clip?.id]);
    const total = clip?.frames.reduce((sum, frame) => sum + frame.ticks, 0) || 1;
    const actual = Math.min(index, (clip?.frames.length || 1) - 1);
    const hash = clip?.frames[actual]?.hash || anchor?.media_hash;
    useEffect(() => { setIndex(0); setPlaying(false); setContact(false); }, [clip?.id, anchor?.id]);
    useEffect(() => { onFrame(actual); }, [actual]);
    useEffect(() => {
        if (!playing || !clip)
            return;
        let request = 0;
        const epoch = performance.now() - (offsets[actual] || 0) * 1000 / clip.fps;
        function tick(now) {
            const position = Math.floor((now - epoch) * clip.fps / 1000) % total;
            let next = 0;
            for (let i = 0; i < offsets.length; i++) {
                if (offsets[i] <= position)
                    next = i;
                else
                    break;
            }
            setIndex(next);
            request = requestAnimationFrame(tick);
        }
        request = requestAnimationFrame(tick);
        return () => cancelAnimationFrame(request);
    }, [playing, clip?.id]);
    useEffect(() => {
        function key(event) {
            const target = event.target;
            if (target.closest('input,textarea,select,button,[role="dialog"]') || !clip)
                return;
            if (event.code === 'Space') {
                event.preventDefault();
                setPlaying(value => !value);
            }
            if (event.key === 'ArrowRight') {
                setPlaying(false);
                setIndex(value => Math.min(clip.frames.length - 1, value + 1));
            }
            if (event.key === 'ArrowLeft') {
                setPlaying(false);
                setIndex(value => Math.max(0, value - 1));
            }
        }
        document.addEventListener('keydown', key);
        return () => document.removeEventListener('keydown', key);
    }, [clip?.id]);
    function location(event) {
        const bounds = event.currentTarget.getBoundingClientRect();
        return { x: Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)),
            y: Math.max(0, Math.min(1, (event.clientY - bounds.top) / bounds.height)) };
    }
    function regionStart(event) {
        if (!selectRegion)
            return;
        event.preventDefault();
        start.current = location(event);
        event.currentTarget.setPointerCapture(event.pointerId);
    }
    function regionMove(event) {
        if (!start.current || !selectRegion)
            return;
        const current = location(event), first = start.current;
        const width = Math.abs(first.x - current.x), height = Math.abs(first.y - current.y);
        if (width > .005 && height > .005)
            onRegion({ x: Math.min(first.x, current.x), y: Math.min(first.y, current.y), width, height });
    }
    return React.createElement("section", { className: "player", "aria-label": "Asset preview" },
        React.createElement("div", { className: "canvas-tools" },
            React.createElement("div", { className: "canvas-caption" },
                React.createElement(Icon, { name: "film", size: 15 }),
                React.createElement("span", null, clip ? 'Motion preview' : 'Anchor drawing')),
            React.createElement("div", { className: "toolbar-right" },
                clip && React.createElement(React.Fragment, null,
                    React.createElement("button", { className: onion ? 'tool active' : 'tool', onClick: () => setOnion(!onion), "aria-pressed": onion }, "Onion skin"),
                    React.createElement("button", { className: contact ? 'tool active' : 'tool', onClick: () => setContact(!contact), "aria-label": "Toggle contact sheet" },
                        React.createElement(Icon, { name: "grid", size: 15 }))),
                React.createElement("select", { "aria-label": "Preview scale", value: scale, onChange: (event) => setScale(Number(event.target.value)) },
                    React.createElement("option", { value: "80" }, "80%"),
                    React.createElement("option", { value: "100" }, "Fit"),
                    React.createElement("option", { value: "115" }, "115%")))),
        React.createElement("div", { className: 'stage ' + (selectRegion ? 'selecting' : '') },
            hash ? contact && clip ? React.createElement("div", { className: "contact-grid" }, clip.frames.map((frame, i) => React.createElement("button", { key: i, onClick: () => { setIndex(i); setContact(false); setPlaying(false); }, "aria-label": 'Select frame ' + (i + 1) },
                React.createElement("img", { src: mediaUrl(projectId, frame.hash), alt: 'Drawing ' + (i + 1) }),
                React.createElement("span", null, String(i + 1).padStart(2, '0'))))) :
                React.createElement("div", { className: "paper-wrap", style: { transform: `scale(${scale / 100})` } },
                    React.createElement("div", { className: "paper", onPointerDown: regionStart, onPointerMove: regionMove, onPointerUp: () => { start.current = null; }, onPointerCancel: () => { start.current = null; } },
                        React.createElement("img", { className: "drawing", src: mediaUrl(projectId, hash), alt: clip ? `Animation drawing ${actual + 1}` : 'Selected anchor drawing', draggable: false }),
                        onion && clip && actual > 0 && React.createElement("img", { className: "onion", src: mediaUrl(projectId, clip.frames[actual - 1].hash), alt: "Previous drawing overlay", draggable: false }),
                        selectRegion && region && React.createElement("div", { className: "region", style: { left: region.x * 100 + '%', top: region.y * 100 + '%', width: region.width * 100 + '%', height: region.height * 100 + '%' } },
                            React.createElement("span", null, "Editable"))),
                    React.createElement("div", { className: "paper-foot" },
                        React.createElement("span", null, clip ? String(actual + 1).padStart(3, '0') : 'ANCHOR'),
                        React.createElement("span", null, clip ? `${clip.fps} fps · ${clip.frames[actual].ticks} ticks` : 'Identity reference'))) : React.createElement("div", { className: "canvas-empty" },
                React.createElement("div", { className: "empty-icon" },
                    React.createElement(Icon, { name: "spark", size: 34 })),
                React.createElement("h2", null,
                    "Every motion begins",
                    React.createElement("br", null),
                    "with a drawing."),
                React.createElement("p", null,
                    "Describe your subject or add a candidate image.",
                    React.createElement("br", null),
                    "The application draws. You direct.")),
            React.createElement("span", { className: "stage-label" }, selectRegion ? 'Drag a rectangle. Pixels outside it will be restored.' : 'PREDICTIVE SKETCHBOOK')),
        clip ? React.createElement("div", { className: "timeline" },
            React.createElement("div", { className: "transport" },
                React.createElement("div", { className: "transport-buttons" },
                    React.createElement("button", { className: "icon-button", "aria-label": "Previous frame", onClick: () => { setPlaying(false); setIndex(Math.max(0, actual - 1)); } },
                        React.createElement(Icon, { name: "back", size: 15 })),
                    React.createElement("button", { className: "play-button", "aria-label": playing ? 'Pause' : 'Play', onClick: () => setPlaying(!playing) },
                        React.createElement(Icon, { name: playing ? 'pause' : 'play', size: 16 })),
                    React.createElement("button", { className: "icon-button", "aria-label": "Next frame", onClick: () => { setPlaying(false); setIndex(Math.min(clip.frames.length - 1, actual + 1)); } },
                        React.createElement(Icon, { name: "next", size: 15 })),
                    React.createElement("span", { className: "timecode" },
                        String(actual + 1).padStart(2, '0'),
                        " ",
                        React.createElement("span", null,
                            "/ ",
                            String(clip.frames.length).padStart(2, '0')))),
                React.createElement("span", { className: "timeline-summary" },
                    (total / clip.fps).toFixed(2),
                    "s ",
                    React.createElement("span", null, "\u00B7"),
                    " ",
                    clip.frames.length,
                    " drawings ",
                    React.createElement("span", null, "\u00B7"),
                    " looping preview")),
            React.createElement("input", { type: "range", className: "scrubber", "aria-label": "Frame position", min: 0, max: clip.frames.length - 1, value: actual, onChange: (event) => { setPlaying(false); setIndex(Number(event.target.value)); } }),
            React.createElement("div", { className: "filmstrip" }, clip.frames.map((frame, i) => React.createElement("button", { key: i, className: i === actual ? 'frame selected' : 'frame', onClick: () => { setPlaying(false); setIndex(i); }, "aria-label": 'Go to drawing ' + (i + 1), "aria-pressed": i === actual },
                React.createElement("img", { src: mediaUrl(projectId, frame.hash), alt: "", loading: "lazy" }),
                React.createElement("span", null, String(i + 1).padStart(2, '0')))))) : React.createElement("div", { className: "anchor-footer" },
            React.createElement(Icon, { name: "lock", size: 14 }),
            React.createElement("span", null, "Approve an anchor to establish a reusable visual identity.")));
}

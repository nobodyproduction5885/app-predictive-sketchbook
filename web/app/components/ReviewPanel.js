import React, { useState } from '../react.js';
import { api, saveDownload } from '../api.js';
import { Icon } from './Icon.js';
export function ReviewPanel({ projectId, asset, clip, frame, run, onDerived }) {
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
        if (!clip)
            return;
        const result = await api(`/projects/${projectId}/clips/${clip.id}/derive`, 'POST', {
            expected_revision: asset.revision, name: name || 'Derived clip', start: start - 1, end, reverse,
            ping_pong: pingPong, hold, entry_state: entry, exit_state: exit
        });
        onDerived(result.id);
    }
    return React.createElement("aside", { className: "inspector" },
        React.createElement("div", { className: "inspector-heading" },
            React.createElement("div", { className: "step-number" }, "03"),
            React.createElement("div", null,
                React.createElement("h2", null, "Review the sequence"),
                React.createElement("p", null, "Approve what you actually see."))),
        clip ? React.createElement(React.Fragment, null,
            React.createElement("div", { className: "review-status" },
                React.createElement("span", { className: 'status ' + clip.status }, clip.status),
                React.createElement("span", null,
                    clip.frames.length,
                    " drawings \u00B7 ",
                    clip.fps,
                    " fps")),
            React.createElement("div", { className: "quality-row" },
                React.createElement("span", null, "Loop boundary difference"),
                React.createElement("strong", null,
                    ((clip.diagnostics?.loop_difference || 0) * 100).toFixed(1),
                    "%")),
            React.createElement("p", { className: "help" }, "Pixel difference is a diagnostic, not an identity or accuracy score."),
            clip.diagnostics?.warnings.map((warning, i) => React.createElement("div", { className: "notice warn", key: i },
                React.createElement(Icon, { name: "info", size: 16 }),
                React.createElement("span", null, warning))),
            React.createElement("label", null,
                "Review notes",
                React.createElement("textarea", { rows: 2, value: notes, onChange: (e) => setNotes(e.target.value), placeholder: "Identity, motion, line stability, and seams\u2026" })),
            React.createElement("div", { className: "two-col" },
                React.createElement("button", { className: "button primary", onClick: () => run(() => api(`/projects/${projectId}/clips/${clip.id}/review`, 'POST', { status: 'approved', expected_revision: asset.revision, notes }), 'Clip approved. Original frames are preserved.') },
                    React.createElement(Icon, { name: "check" }),
                    "Approve"),
                React.createElement("button", { className: "button secondary", onClick: () => run(() => api(`/projects/${projectId}/clips/${clip.id}/review`, 'POST', { status: 'rejected', expected_revision: asset.revision, notes }), 'Candidate rejected without deleting it.') },
                    React.createElement(Icon, { name: "x" }),
                    "Reject")),
            React.createElement("details", { open: true },
                React.createElement("summary", null, "Create a non-destructive edit"),
                React.createElement("label", null,
                    "Clip name",
                    React.createElement("input", { value: name, onChange: (e) => setName(e.target.value) })),
                React.createElement("div", { className: "two-col" },
                    React.createElement("label", null,
                        "First drawing",
                        React.createElement("input", { type: "number", min: 1, max: clip.frames.length, value: start, onChange: (e) => setStart(Number(e.target.value)) })),
                    React.createElement("label", null,
                        "Last drawing",
                        React.createElement("input", { type: "number", min: start, max: clip.frames.length, value: end, onChange: (e) => setEnd(Number(e.target.value)) }))),
                React.createElement("div", { className: "two-col" },
                    React.createElement("label", null,
                        "Entry state",
                        React.createElement("input", { value: entry, onChange: (e) => setEntry(e.target.value) })),
                    React.createElement("label", null,
                        "Exit state",
                        React.createElement("input", { value: exit, onChange: (e) => setExit(e.target.value) }))),
                React.createElement("label", { className: "checkline" },
                    React.createElement("input", { type: "checkbox", checked: reverse, onChange: (e) => setReverse(e.target.checked) }),
                    React.createElement("span", null, "Reverse the selected range")),
                React.createElement("label", { className: "checkline" },
                    React.createElement("input", { type: "checkbox", checked: pingPong, onChange: (e) => setPingPong(e.target.checked) }),
                    React.createElement("span", null, "Ping-pong playback (not AI inbetweening)")),
                React.createElement("label", null,
                    "Hold multiplier",
                    React.createElement("input", { type: "number", min: 1, max: 24, value: hold, onChange: (e) => setHold(Number(e.target.value)) })),
                React.createElement("button", { className: "button secondary full", onClick: () => run(derive, 'Derived clip created. Review it before publishing.') },
                    React.createElement(Icon, { name: "layers" }),
                    "Create edited candidate")),
            React.createElement("button", { className: "text-button", onClick: () => run(() => api(`/projects/${projectId}/clips/${clip.id}/frame-anchor/${frame}`, 'POST', {}), 'Frame saved as an anchor candidate. Approve it to use as a continuation reference.') },
                React.createElement(Icon, { name: "plus", size: 15 }),
                "Use this frame as an anchor candidate"),
            React.createElement("details", null,
                React.createElement("summary", null, "Standalone exports"),
                React.createElement("p", { className: "help" }, "Video formats use white paper. Asset packages and PNG sequences retain available alpha."),
                React.createElement("div", { className: "export-buttons" }, ['mp4', 'webm', 'gif', 'frames', 'contact'].map(kind => React.createElement("button", { key: kind, className: "button secondary small", onClick: () => run(() => saveDownload(`/projects/${projectId}/clips/${clip.id}/export/${kind}`, `${clip.name}.${kind === 'frames' ? 'zip' : kind === 'contact' ? 'png' : kind}`), 'Export ready.') },
                    React.createElement(Icon, { name: "download", size: 14 }),
                    kind === 'frames' ? 'PNG sequence' : kind === 'contact' ? 'Contact sheet' : kind.toUpperCase()))))) : React.createElement("div", { className: "empty-inspector" },
            React.createElement(Icon, { name: "film", size: 28 }),
            React.createElement("p", null, "Generate or import a motion clip to review it.")));
}

import React, { useState } from '../react.js';
import { api } from '../api.js';
import { Icon } from './Icon.js';
export function GenerationPanel({ projectId, asset, anchors, kind, defaults, config, region, onRegion, onSelecting, onPlan, onError }) {
    const [direction, setDirection] = useState(kind === 'anchor' ? asset.description : 'Blink once, tilt the head slightly, then return to neutral.');
    const [provider, setProvider] = useState(kind === 'anchor' ? 'openai' : 'fal');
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
            const value = { schema_version: '1.0', kind, provider, asset_id: asset.id,
                expected_revision: asset.revision, direction, reference_id: reference || (kind === 'motion' ? asset.anchor_id : null),
                settings, quality, background, loop_requested: loop, editable_region: region,
                reservation_cents: provider === 'comfyui' ? 0 : Math.round(Number(allocation) * 100),
                acknowledge_external_processing: provider !== 'comfyui', model: '', workflow_hash: null };
            onPlan(await api(`/projects/${projectId}/plan`, 'POST', value));
        }
        catch (error) {
            onError(error instanceof Error ? error.message : String(error));
        }
        finally {
            setBusy(false);
        }
    }
    const presets = kind === 'anchor' ? [
        ['Clean silhouette', 'Create a full-body pencil sketch with a clear silhouette, consistent proportions, and a simple background.'],
        ['Expression variant', 'Preserve this character exactly, changing only the expression to gently skeptical.'],
    ] : [
        ['Blink & pause', 'Hold still, blink once, then pause with a curious expression. Keep the camera fixed.'],
        ['Subtle breathing', 'A very subtle breathing motion. Keep the identity, background, and camera unchanged.'],
        ['Double take', 'Glance slightly to the side, pause, then return with a surprised expression. Minimal movement.'],
    ];
    return React.createElement("aside", { className: "inspector" },
        React.createElement("div", { className: "inspector-heading" },
            React.createElement("div", { className: "step-number" }, kind === 'anchor' ? '01' : '02'),
            React.createElement("div", null,
                React.createElement("h2", null, kind === 'anchor' ? 'Establish the identity' : 'Direct the next movement'),
                React.createElement("p", null, kind === 'anchor' ? 'Give the application a visual brief.' : 'A little motion. The same character.'))),
        React.createElement("label", { className: "primary-label" },
            kind === 'anchor' ? 'What should it draw?' : 'What happens next?',
            React.createElement("textarea", { rows: 5, value: direction, onChange: (e) => setDirection(e.target.value), placeholder: "Describe the visual result\u2026" })),
        React.createElement("div", { className: "presets" }, presets.map(([label, text]) => React.createElement("button", { key: label, onClick: () => setDirection(text) }, label))),
        React.createElement("label", null,
            "Generation provider",
            React.createElement("select", { value: provider, onChange: (e) => setProvider(e.target.value) },
                kind === 'anchor' ? React.createElement("option", { value: "openai" }, "OpenAI \u00B7 anchor image") : React.createElement("option", { value: "fal" }, "fal \u00B7 Wan 2.2 motion"),
                React.createElement("option", { value: "comfyui" }, "ComfyUI \u00B7 local workflow"))),
        React.createElement("label", null,
            "Reference identity",
            React.createElement("select", { value: reference || (kind === 'motion' ? asset.anchor_id || '' : ''), onChange: (e) => setReference(e.target.value) },
                React.createElement("option", { value: "" }, kind === 'anchor' ? 'New subject · no reference' : 'Select an approved anchor'),
                approved.map((anchor, i) => React.createElement("option", { key: anchor.id, value: anchor.id },
                    "Anchor ",
                    i + 1,
                    anchor.id === asset.anchor_id ? ' · active identity' : '')))),
        kind === 'motion' ? React.createElement(React.Fragment, null,
            React.createElement("div", { className: "two-col" },
                React.createElement("label", null,
                    "Frames",
                    React.createElement("input", { type: "number", min: 17, max: 161, value: settings.frames, onChange: (e) => setSettings({ ...settings, frames: Number(e.target.value) }) })),
                React.createElement("label", null,
                    "Playback rate",
                    React.createElement("select", { value: settings.fps, onChange: (e) => setSettings({ ...settings, fps: Number(e.target.value), cadence: Number(e.target.value) / 2 }) },
                        React.createElement("option", { value: "12" }, "12 fps"),
                        React.createElement("option", { value: "24" }, "24 fps"),
                        React.createElement("option", { value: "30" }, "30 fps"),
                        React.createElement("option", { value: "60" }, "60 fps")))),
            React.createElement("label", null,
                "Drawing cadence",
                React.createElement("select", { value: settings.cadence, onChange: (e) => setSettings({ ...settings, cadence: Number(e.target.value) }) }, [1, 2, 3, 4, 5, 6, 10, 12, 15, 24, 30, 60].filter(n => settings.fps % n === 0).map(n => React.createElement("option", { key: n, value: n },
                    n,
                    " drawings / second")))),
            React.createElement("label", { className: "checkline" },
                React.createElement("input", { type: "checkbox", checked: loop, onChange: (e) => setLoop(e.target.checked) }),
                React.createElement("span", null, "Request a return to the starting pose")),
            React.createElement("div", { className: "region-setting" },
                React.createElement("button", { className: selection ? 'button secondary selected' : 'button secondary', onClick: () => { setSelection(!selection); onSelecting(!selection); } },
                    React.createElement(Icon, { name: "lock", size: 15 }),
                    selection ? 'Finish region selection' : 'Protect outside a region'),
                region && React.createElement("button", { className: "text-button", onClick: () => { onRegion(null); setSelection(false); onSelecting(false); } }, "Clear region")),
            region && React.createElement("p", { className: "help" },
                "Editable: ",
                (region.width * 100).toFixed(0),
                "% \u00D7 ",
                (region.height * 100).toFixed(0),
                "%. Outside pixels will be restored from the resized anchor.")) : React.createElement("div", { className: "two-col" },
            React.createElement("label", null,
                "Quality",
                React.createElement("select", { value: quality, onChange: (e) => setQuality(e.target.value) },
                    React.createElement("option", { value: "low" }, "Draft"),
                    React.createElement("option", { value: "medium" }, "Standard"),
                    React.createElement("option", { value: "high" }, "High"),
                    React.createElement("option", { value: "auto" }, "Auto"))),
            React.createElement("label", null,
                "Background",
                React.createElement("select", { value: background, onChange: (e) => setBackground(e.target.value) },
                    React.createElement("option", { value: "opaque" }, "Paper"),
                    React.createElement("option", { value: "transparent" }, "Transparent"),
                    React.createElement("option", { value: "auto" }, "Auto")))),
        React.createElement("details", null,
            React.createElement("summary", null, "Generation details"),
            React.createElement("label", null,
                "Seed",
                React.createElement("input", { type: "number", min: 0, max: 2147483647, value: settings.seed, onChange: (e) => setSettings({ ...settings, seed: Number(e.target.value) }) })),
            React.createElement("p", { className: "help" }, "Seeds are recorded where supported. They do not guarantee identical regeneration.")),
        provider !== 'comfyui' && React.createElement("label", null,
            "Request allocation (USD)",
            React.createElement("input", { type: "number", min: "0.01", step: "0.01", value: allocation, onChange: (e) => setAllocation(e.target.value) }),
            React.createElement("span", { className: "help" }, "Your reservation, not a provider price quote.")),
        React.createElement("div", { className: "inspector-bottom" },
            React.createElement("button", { className: "button primary full", disabled: busy || direction.trim().length < 3, onClick: plan },
                React.createElement(Icon, { name: "spark" }),
                busy ? 'Resolving plan…' : kind === 'anchor' ? 'Review anchor request' : 'Review prediction request',
                React.createElement(Icon, { name: "arrow", size: 16 })),
            React.createElement("p", { className: "help centered" }, provider !== 'comfyui' && !config.cloud_enabled ? 'Cloud generation is disabled in Settings.' : 'Nothing is submitted until you approve the plan.')));
}

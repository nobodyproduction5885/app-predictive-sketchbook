import React, { useState } from '../react.js';
import { api, chooseFile, upload } from '../api.js';
import { Modal } from './Modal.js';
import { Icon } from './Icon.js';
export function SettingsModal({ config, onClose, onSaved, notify }) {
    const [value, setValue] = useState(config);
    const [openai, setOpenai] = useState('');
    const [fal, setFal] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    async function save() {
        setBusy(true);
        setError('');
        try {
            if (openai) {
                await api('/credentials', 'POST', { provider: 'openai', key: openai });
                setOpenai('');
            }
            if (fal) {
                await api('/credentials', 'POST', { provider: 'fal', key: fal });
                setFal('');
            }
            await api('/settings', 'PUT', { cloud_enabled: value.cloud_enabled,
                session_budget_cents: value.session_budget_cents, openai_model: value.openai_model,
                comfy_url: value.comfy_url, ffmpeg: value.ffmpeg, ffprobe: value.ffprobe });
            notify('Settings saved. No generation request has been sent.');
            onSaved();
            onClose();
        }
        catch (caught) {
            setError(String(caught instanceof Error ? caught.message : caught));
        }
        finally {
            setBusy(false);
        }
    }
    async function workflow() {
        const file = await chooseFile('.json');
        if (!file)
            return;
        try {
            const result = await upload('/workflows', file);
            notify(`Reviewed ${result.kind} workflow stored.`);
            onSaved();
        }
        catch (caught) {
            setError(caught instanceof Error ? caught.message : String(caught));
        }
    }
    return React.createElement(Modal, { title: "Connections & local settings", onClose: onClose, wide: true },
        React.createElement("div", { className: "settings-grid" },
            React.createElement("section", null,
                React.createElement("h3", null, "Generation providers"),
                React.createElement("p", { className: "help" },
                    "Credentials stay in the local host. Storage: ",
                    config.credential_storage,
                    "."),
                React.createElement("label", null,
                    "OpenAI image credential ",
                    React.createElement("span", { className: "muted" }, config.credentials.openai ? 'Configured' : 'Not configured'),
                    React.createElement("input", { type: "password", autoComplete: "off", placeholder: "Enter a credential to store locally", value: openai, onChange: (e) => setOpenai(e.target.value) })),
                React.createElement("label", null,
                    "Image model",
                    React.createElement("input", { value: value.openai_model, onChange: (e) => setValue({ ...value, openai_model: e.target.value }) })),
                React.createElement("label", null,
                    "fal motion credential ",
                    React.createElement("span", { className: "muted" }, config.credentials.fal ? 'Configured' : 'Not configured'),
                    React.createElement("input", { type: "password", autoComplete: "off", placeholder: "Enter a credential to store locally", value: fal, onChange: (e) => setFal(e.target.value) })),
                React.createElement("div", { className: "notice" },
                    React.createElement(Icon, { name: "info" }),
                    React.createElement("span", null, "Saving credentials does not enable spending or send any artwork."))),
            React.createElement("section", null,
                React.createElement("h3", null, "Authorization & allocations"),
                React.createElement("label", { className: "checkline" },
                    React.createElement("input", { type: "checkbox", checked: value.cloud_enabled, onChange: (e) => setValue({ ...value, cloud_enabled: e.target.checked }) }),
                    React.createElement("span", null, "Allow explicitly approved cloud requests")),
                React.createElement("label", null,
                    "Cumulative local allocation limit (USD)",
                    React.createElement("input", { type: "number", min: "0", max: "1000", step: "0.01", value: value.session_budget_cents / 100, onChange: (e) => setValue({ ...value, session_budget_cents: Math.round(Number(e.target.value) * 100) }) })),
                React.createElement("p", { className: "help" },
                    "$",
                    (config.allocated_cents / 100).toFixed(2),
                    " allocated across submitted jobs. This is a local planning guard, not provider pricing or a billing guarantee. Reservations are conservatively retained after submission."),
                React.createElement("h3", null, "Local ComfyUI"),
                React.createElement("label", null,
                    "Loopback address",
                    React.createElement("input", { value: value.comfy_url, onChange: (e) => setValue({ ...value, comfy_url: e.target.value }) })),
                React.createElement("button", { className: "button secondary", onClick: workflow },
                    React.createElement(Icon, { name: "upload" }),
                    "Import reviewed workflow"),
                React.createElement("p", { className: "help" },
                    "Anchor: ",
                    config.workflows.anchor ? 'configured' : 'not configured',
                    " \u00B7 Motion: ",
                    config.workflows.motion ? 'configured' : 'not configured',
                    ". Native node allowlist only. See docs/PROVIDERS.md."))),
        React.createElement("details", { className: "settings-advanced" },
            React.createElement("summary", null, "Media tools"),
            React.createElement("div", { className: "two-col" },
                React.createElement("label", null,
                    "FFmpeg executable",
                    React.createElement("input", { value: value.ffmpeg, onChange: (e) => setValue({ ...value, ffmpeg: e.target.value }) })),
                React.createElement("label", null,
                    "FFprobe executable",
                    React.createElement("input", { value: value.ffprobe, onChange: (e) => setValue({ ...value, ffprobe: e.target.value }) }))),
            React.createElement("p", { className: "help" }, "Use installed tools or explicit executable paths. The app does not install or download codecs automatically.")),
        error && React.createElement("p", { className: "error", role: "alert" }, error),
        React.createElement("div", { className: "modal-actions" },
            React.createElement("button", { className: "button secondary", onClick: onClose }, "Cancel"),
            React.createElement("button", { className: "button primary", disabled: busy, onClick: save }, busy ? 'Saving…' : 'Save settings')));
}

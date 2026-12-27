import React, { useState } from '../react.js';
import { Modal } from './Modal.js';
import { api } from '../api.js';
export function AssetEditor({ projectId, asset, onClose, onSaved }) {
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
        setBusy(true);
        setError('');
        try {
            const value = { name, description, identity, asset_class: kind, depiction };
            const result = asset ? await api(`/projects/${projectId}/assets/${asset.id}`, 'PATCH', { ...value, source_notes: sources, rights, anchor_id: asset.anchor_id, expected_revision: asset.revision })
                : await api(`/projects/${projectId}/assets`, 'POST', value);
            onSaved(result.id);
            onClose();
        }
        catch (caught) {
            setError(caught instanceof Error ? caught.message : String(caught));
        }
        finally {
            setBusy(false);
        }
    }
    return React.createElement(Modal, { title: asset ? 'Asset identity & provenance' : 'Create a reusable asset', onClose: onClose },
        React.createElement("label", null,
            "Name",
            React.createElement("input", { autoFocus: true, value: name, maxLength: 120, onChange: (e) => setName(e.target.value), placeholder: "Professor Owl" })),
        React.createElement("div", { className: "two-col" },
            React.createElement("label", null,
                "Asset class",
                React.createElement("select", { value: kind, onChange: (e) => setKind(e.target.value) },
                    React.createElement("option", { value: "character.2d" }, "Character"),
                    React.createElement("option", { value: "prop.2d" }, "Prop"),
                    React.createElement("option", { value: "background.2d" }, "Background"),
                    React.createElement("option", { value: "diagram.2d" }, "Diagram"))),
            React.createElement("label", null,
                "Depiction",
                React.createElement("select", { value: depiction, onChange: (e) => setDepiction(e.target.value) },
                    React.createElement("option", { value: "fictional" }, "Fictional"),
                    React.createElement("option", { value: "decorative" }, "Decorative"),
                    React.createElement("option", { value: "schematic" }, "Schematic"),
                    React.createElement("option", { value: "technical" }, "Technical \u2014 needs review")))),
        React.createElement("label", null,
            "Subject description",
            React.createElement("textarea", { rows: 3, value: description, onChange: (e) => setDescription(e.target.value), placeholder: "Describe the subject the application should draw." })),
        React.createElement("label", null,
            "Identity requirements",
            React.createElement("textarea", { rows: 2, value: identity, onChange: (e) => setIdentity(e.target.value), placeholder: "Round glasses, short beak, two wings. Keep these details consistent." })),
        asset && React.createElement(React.Fragment, null,
            React.createElement("label", null,
                "Source and review notes",
                React.createElement("textarea", { rows: 2, value: sources, onChange: (e) => setSources(e.target.value) })),
            React.createElement("label", null,
                "Rights review",
                React.createElement("select", { value: rights, onChange: (e) => setRights(e.target.value) },
                    React.createElement("option", { value: "pending" }, "Pending"),
                    React.createElement("option", { value: "user_reviewed" }, "Reviewed by user"),
                    React.createElement("option", { value: "restricted" }, "Restricted \u2014 block publishing")))),
        React.createElement("p", { className: "help" }, "No drawing is required. Technical accuracy and usage rights are not inferred from generated appearance."),
        error && React.createElement("p", { className: "error", role: "alert" }, error),
        React.createElement("div", { className: "modal-actions" },
            React.createElement("button", { className: "button secondary", onClick: onClose }, "Cancel"),
            React.createElement("button", { className: "button primary", disabled: busy || !name.trim(), onClick: submit }, busy ? 'Saving…' : asset ? 'Save changes' : 'Create asset')));
}

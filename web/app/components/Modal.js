import React, { useEffect, useRef } from '../react.js';
import { Icon } from './Icon.js';
export function Modal({ title, children, onClose, wide = false }) {
    const ref = useRef(null);
    const closeRef = useRef(onClose);
    closeRef.current = onClose;
    useEffect(() => {
        const previous = document.activeElement;
        const dialog = ref.current;
        dialog?.querySelector('input,button,textarea,select')?.focus();
        function key(event) {
            if (event.key === 'Escape')
                closeRef.current();
            if (event.key !== 'Tab' || !dialog)
                return;
            const controls = Array.from(dialog.querySelectorAll('button:not([disabled]),input,textarea,select,[tabindex="0"]'));
            const first = controls[0], last = controls[controls.length - 1];
            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last?.focus();
            }
            else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first?.focus();
            }
        }
        document.addEventListener('keydown', key);
        return () => { document.removeEventListener('keydown', key); previous?.focus(); };
    }, []);
    return React.createElement("div", { className: "modal-backdrop" },
        React.createElement("div", { className: 'modal ' + (wide ? 'wide' : ''), role: "dialog", "aria-modal": "true", "aria-label": title, ref: ref },
            React.createElement("header", null,
                React.createElement("h2", null, title),
                React.createElement("button", { className: "icon-button", "aria-label": "Close dialog", onClick: onClose },
                    React.createElement(Icon, { name: "x" }))),
            children));
}

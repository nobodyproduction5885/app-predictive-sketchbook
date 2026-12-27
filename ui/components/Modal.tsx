import React, {useEffect, useRef, Node} from '../react.js';
import {Icon} from './Icon.js';
export function Modal({title, children, onClose, wide = false}: {title: string; children: Node; onClose: () => void; wide?: boolean}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const dialog = ref.current;
    dialog?.querySelector<HTMLElement>('input,button,textarea,select')?.focus();
    function key(event: KeyboardEvent) {
      if (event.key === 'Escape') closeRef.current();
      if (event.key !== 'Tab' || !dialog) return;
      const controls = Array.from(dialog.querySelectorAll<HTMLElement>('button:not([disabled]),input,textarea,select,[tabindex="0"]'));
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) {event.preventDefault(); last?.focus();}
      else if (!event.shiftKey && document.activeElement === last) {event.preventDefault(); first?.focus();}
    }
    document.addEventListener('keydown', key);
    return () => {document.removeEventListener('keydown', key); previous?.focus();};
  }, []);
  return <div className="modal-backdrop"><div className={'modal ' + (wide ? 'wide' : '')} role="dialog" aria-modal="true" aria-label={title} ref={ref}>
    <header><h2>{title}</h2><button className="icon-button" aria-label="Close dialog" onClick={onClose}><Icon name="x"/></button></header>
    {children}
  </div></div>;
}

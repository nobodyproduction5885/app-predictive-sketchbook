import React from '../react.js';
const paths = {
    book: 'M4 4h7v16H4z M11 4h9v16h-9 M7 7h1 M14 8h3 M14 11h3',
    plus: 'M12 5v14 M5 12h14', arrow: 'M5 12h14 M14 7l5 5-5 5',
    play: 'M8 5l11 7-11 7z', pause: 'M8 5v14 M16 5v14',
    back: 'M15 5l-7 7 7 7', next: 'M9 5l7 7-7 7',
    spark: 'M12 3l2.7 6.3L21 12l-6.3 2.7L12 21l-2.7-6.3L3 12l6.3-2.7z',
    check: 'M5 12l4 4L19 6', x: 'M6 6l12 12 M18 6L6 18',
    download: 'M12 3v12 M7 10l5 5 5-5 M5 16v5h14v-5',
    upload: 'M12 17V5 M7 10l5-5 5 5 M5 18v3h14v-3',
    grid: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
    settings: 'M4 7h16 M4 17h16 M8 4v6 M16 14v6',
    lock: 'M7 11V7a5 5 0 0110 0v4 M5 11h14v10H5z',
    layers: 'M12 3L2 8l10 5 10-5z M2 13l10 5 10-5 M2 18l10 5 10-5',
    clock: 'M12 8v5l3 2 M21 12a9 9 0 11-18 0 9 9 0 0118 0',
    folder: 'M3 6h7l2 3h9v11H3z', film: 'M4 3h16v18H4z M4 7h16 M4 17h16 M8 3v4 M16 3v4',
    info: 'M12 11v6 M12 7v1 M21 12a9 9 0 11-18 0 9 9 0 0118 0',
    reset: 'M4 11a8 8 0 111 6 M4 4v7h7',
};
export function Icon({ name, size = 18 }) {
    return React.createElement("svg", { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: "1.65", strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": "true" },
        React.createElement("path", { d: paths[name] || paths.info }));
}

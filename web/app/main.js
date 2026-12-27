import React from './react.js';
import App from './App.js';
const root = document.getElementById('root');
if (!root)
    throw new Error('Application root is missing.');
window.ReactDOM.createRoot(root).render(React.createElement(App, null));

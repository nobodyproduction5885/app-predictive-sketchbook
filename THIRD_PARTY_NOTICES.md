# Third-party notices

## Offline React runtime

`web/vendor/react-runtime.js` contains React, ReactDOM, and Scheduler production modules extracted from the installed JupyterLab static distribution. It does not contain the JupyterLab UI. React reports 18.2.0; ReactDOM's internal version string is `18.2.0-next-9e3b772b8-20220608`. Original source-bundle hashes and the final vendored-runtime hash are recorded in `web/vendor/vendor-lock.json`.

These modules are included deliberately so the workbench can launch without a CDN or Node installation. They are older pinned dependencies, not a claim of the latest React release. A future upgrade must replace and test the complete matching React/ReactDOM pair. Do not upgrade only one half.

React, ReactDOM, and Scheduler:

Copyright (c) Facebook, Inc. and its affiliates.

MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Other dependencies

A separately prepared Windows installer must distribute `host/THIRD_PARTY_NOTICES.html` beside the bundled host executable. This self-contained document contains the actual host file/module inventory, compiled Windows Cargo inputs, component identities, full upstream license/notice texts and an embedded machine-readable inventory. It is generated and verified by `scripts/native_notices.py` during `scripts/Build-Windows.ps1`; see `notices/README.md` for its inputs, checks and provenance limits.

The native inventory includes CPython and its libraries, the actually collected Python distributions and setuptools-vendored modules, Pillow's compiled libraries (including AVIF codecs), Pydantic-core's native Rust inputs, PyInstaller's bootloader exception and runtime-hook terms, the compiled Tauri/Rust graph and standard library, redistributed Microsoft runtimes, the WebView2 SDK loader, and NSIS installer components. The React notice above is included unchanged. The application-owned integration identity record/module is not a third-party dependency.

FFmpeg/FFprobe and the Evergreen WebView2 Runtime are external prerequisites, not bundled payload. The installer can download the WebView2 bootstrapper when needed; its statically linked SDK loader is separately inventoried as bundled. Node/npm/TypeScript and native compiler/build tools are prerequisites rather than application dependencies, except for their explicitly inventoried runtime/installer contributions. Model weights are not distributed.

Source archives exclude installed dependency directories and generated native output. This root document alone is not the complete native notice artifact. Dependency upgrades or changes to binary inputs require a new inventory review; no SPDX declaration alone is treated as a redistribution conclusion. Some upstream precompiled components omit exact transitive build versions; the generated notice and acceptance evidence state those limits explicitly.

The [root license](LICENSE) sets the terms for the original application source. This notice describes third-party materials. Any installer needs its own inventory and redistribution review.

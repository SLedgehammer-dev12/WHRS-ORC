# Air-Gap Offline Vendor Assets

`whrs_orc.ui.viewer3d.html_renderer` automatically switches between **inline offline mode** and **CDN fallback mode**:

- If both `three.min.js` and `OrbitControls.js` exist in this directory (`src/whrs_orc/ui/viewer3d/assets/vendor/`), their contents are embedded directly into `<script>` tags inside the generated standalone HTML with strict `default-src 'none'; script-src 'unsafe-inline'` CSP and **zero external network requests**.
- If either file is missing, `html_renderer.py` embeds the pinned jsDelivr CDN URLs (`three@0.128.0`) with Subresource Integrity (`integrity="sha256-..."`) and a matching strict `script-src` allowlist, falling back cleanly to the offline 2D telemetry view if the browser has no internet access.

## Required Files for Full 100% Offline 3D Rendering

Download exact matching versions of Three.js `r128` into this folder:

1. `three.min.js` (from `https://cdn.jsdelivr.net/npm/three@0.128.0/build/three.min.js`)
2. `OrbitControls.js` (from `https://cdn.jsdelivr.net/npm/three@0.128.0/examples/js/controls/OrbitControls.js`)

Verify integrity before deploying into air-gapped environments.

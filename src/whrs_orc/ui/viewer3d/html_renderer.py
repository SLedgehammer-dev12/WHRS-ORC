from __future__ import annotations

import html
from pathlib import Path

from whrs_orc.ui.viewer3d.layout_engine import validate_layout
from whrs_orc.ui.viewer3d.scene_contract import PlantSceneSpec, serialize_scene_spec_json


ASSETS_DIR = Path(__file__).resolve().parent / "assets"
VENDOR_DIR = ASSETS_DIR / "vendor"

_CDN_THREE_URL = "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"
_CDN_ORBIT_URL = "https://cdn.jsdelivr.net/npm/three@0.128.0/examples/js/controls/OrbitControls.js"


def render_plant_3d_html(spec: PlantSceneSpec, *, validate: bool = True) -> str:
    """Render a PlantSceneSpec into a CSP-guarded self-contained HTML document."""
    if validate:
        errors = validate_layout(spec)
        if errors:
            raise ValueError(f"Invalid 3D plant layout: {'; '.join(errors)}")

    css_text = (ASSETS_DIR / "viewer.css").read_text(encoding="utf-8")
    js_text = (ASSETS_DIR / "viewer.js").read_text(encoding="utf-8")
    spec_json = serialize_scene_spec_json(spec)
    safe_title = html.escape(f"WHRS-ORC 3D — {spec.case_name}", quote=True)

    local_three = VENDOR_DIR / "three.min.js"
    local_orbit = VENDOR_DIR / "OrbitControls.js"
    if local_three.exists() and local_orbit.exists():
        three_tag = f"<script>{local_three.read_text(encoding='utf-8').replace('</', '<\\/')}</script>"
        orbit_tag = f"<script>{local_orbit.read_text(encoding='utf-8').replace('</', '<\\/')}</script>"
        csp_script_src = "'unsafe-inline'"
    else:
        three_tag = (
            f'<script defer crossorigin="anonymous" referrerpolicy="no-referrer" '
            f'src="{_CDN_THREE_URL}"></script>'
        )
        orbit_tag = (
            f'<script defer crossorigin="anonymous" referrerpolicy="no-referrer" '
            f'src="{_CDN_ORBIT_URL}"></script>'
        )
        csp_script_src = "'unsafe-inline' https://cdnjs.cloudflare.com https://cdn.jsdelivr.net"

    csp_policy = (
        f"default-src 'none'; "
        f"script-src {csp_script_src}; "
        f"style-src 'unsafe-inline'; "
        f"img-src 'self' data: blob:; "
        f"connect-src 'none'; "
        f"base-uri 'none'; "
        f"form-action 'none';"
    )

    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta http-equiv="Content-Security-Policy" content="{csp_policy}">
  <title>{safe_title}</title>
  <style>
{css_text}
  </style>
  {three_tag}
  {orbit_tag}
</head>
<body data-theme="dark">
  <div id="viewer-root">
    <header id="toolbar">
      <div class="toolbar-group">
        <span class="brand-title">WHRS-ORC 3D</span>
        <span id="headline-pill" class="headline-pill"></span>
      </div>
      <div id="camera-presets" class="toolbar-group"></div>
      <div class="toolbar-group">
        <label for="equipment-select">Ekipman:</label>
        <select id="equipment-select" class="ctrl-select" aria-label="Ekipman sec"></select>
        <button id="btn-flow" type="button" class="ctrl-btn active" aria-pressed="true">Akisi Durdur</button>
        <button id="btn-xray" type="button" class="ctrl-btn" aria-pressed="false">X-Ray / Kesit</button>
        <button id="btn-zoom-lock" type="button" class="ctrl-btn" aria-pressed="false">Zoom Kilidi (Ctrl+Tekerlek)</button>
        <button id="btn-theme" type="button" class="ctrl-btn">Acik Tema</button>
      </div>
    </header>
    <main id="stage-wrap">
      <canvas id="viewer3d-canvas" role="img" aria-label="WHRS ORC 3D Plant View"></canvas>
      <div id="status-banner" role="status" aria-live="polite"></div>
      <aside id="hud-card" aria-live="polite">
        <div class="hud-header">
          <span id="hud-title" class="hud-title">-</span>
          <button id="btn-hud-toggle" type="button" class="ctrl-btn" aria-label="Telemetri panelini daralt veya ac">Panel</button>
        </div>
        <div id="hud-body">
          <div class="hud-meta">
            <span id="hud-status-dot" class="status-dot"></span>
            <span id="hud-status-text">IDLE</span>
          </div>
          <table class="telemetry-table">
            <tbody id="hud-telemetry-body"></tbody>
          </table>
          <div id="hud-messages"></div>
          <div id="hud-extra"></div>
          <div class="hint-foot">Secmek icin ekipmana tiklayin; yakinlastirmak icin Ctrl+Tekerlek kullanin.</div>
        </div>
      </aside>
      <section id="fallback-view" aria-live="polite"></section>
    </main>
  </div>
  <script type="application/json" id="whrs-scene-spec">{spec_json}</script>
  <script>
{js_text}
  </script>
</body>
</html>
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.properties.catalog import backend_status
from whrs_orc.solvers.screening_case import run_screening_case
from whrs_orc.ui.benchmark_cases import get_benchmark_case
from whrs_orc.ui.detailed_orc_presenter import DetailedOrcFormInputs, run_detailed_orc_from_screening_result
from whrs_orc.ui.viewer3d import html_renderer
from whrs_orc.ui.viewer3d import (
    AABB,
    SupportNode3D,
    Vec3,
    Viewer3DSessionLauncher,
    build_plant_scene_spec,
    render_plant_3d_html,
)


ASSETS_DIR = SRC_DIR / "whrs_orc" / "ui" / "viewer3d" / "assets"


class Viewer3DRendererAndLauncherTests(unittest.TestCase):
    def test_render_plant_3d_html_embeds_csp_and_safe_json(self) -> None:
        base_inputs = get_benchmark_case("balanced_performance").inputs
        result = run_screening_case(base_inputs)
        spec = build_plant_scene_spec(base_inputs, result)
        html_doc = render_plant_3d_html(spec)

        self.assertIn('http-equiv="Content-Security-Policy"', html_doc)
        self.assertIn('<script type="application/json" id="whrs-scene-spec">', html_doc)
        js_source = (ASSETS_DIR / "viewer.js").read_text(encoding="utf-8")
        css_source = (ASSETS_DIR / "viewer.css").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js_source)
        self.assertNotIn("backdrop-filter", css_source)

    def test_xss_payload_cannot_break_out_of_json_script(self) -> None:
        payload_name = 'Evil </script><img src=x onerror="alert(1)"><!-- & test'
        bad_inputs = replace(get_benchmark_case("balanced_performance").inputs, case_name=payload_name)
        result = run_screening_case(bad_inputs)
        spec = build_plant_scene_spec(bad_inputs, result)
        html_doc = render_plant_3d_html(spec)

        match = re.search(
            r'<script type="application/json" id="whrs-scene-spec">(.*?)</script>',
            html_doc,
            re.S,
        )
        self.assertIsNotNone(match)
        json_block = match.group(1)
        self.assertNotIn("</script>", json_block.lower())
        self.assertNotIn("<img", json_block.lower())
        parsed = json.loads(json_block)
        self.assertEqual(parsed["case_name"], payload_name)

    def test_renderer_rejects_invalid_layout(self) -> None:
        base_inputs = get_benchmark_case("balanced_performance").inputs
        result = run_screening_case(base_inputs)
        spec = build_plant_scene_spec(base_inputs, result)
        bad_support = SupportNode3D(
            support_id="underground",
            kind="plinth",
            bounds=AABB(Vec3(0.0, -1.0, 0.0), Vec3(1.0, 0.5, 1.0)),
        )
        bad_spec = replace(spec, supports=spec.supports + (bad_support,))
        with self.assertRaises(ValueError):
            render_plant_3d_html(bad_spec)

    def test_launcher_0700_permissions_uri_and_cleanup(self) -> None:
        launcher = Viewer3DSessionLauncher()
        try:
            html_doc = "<!DOCTYPE html><html><body>ok</body></html>"
            uri = launcher.open_html(html_doc, prefix="test_3d_", launch_browser=False)
            self.assertTrue(uri.startswith("file:///"))
            session_dir = launcher._temp_dir
            self.assertIsNotNone(session_dir)
            assert session_dir is not None
            self.assertTrue(session_dir.exists())
            files = list(session_dir.glob("test_3d_*.html"))
            self.assertEqual(len(files), 1)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(session_dir.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(files[0].stat().st_mode), 0o600)
        finally:
            old_dir = launcher._temp_dir
            launcher.cleanup()
        if old_dir is not None:
            self.assertFalse(old_dir.exists())
        self.assertIsNone(launcher._temp_dir)

    @unittest.skipUnless(shutil.which("node") is not None, "node is required for JS syntax and vm runtime tests")
    def test_viewer_js_syntax_and_node_vm_runtime(self) -> None:
        js_path = ASSETS_DIR / "viewer.js"
        syntax_proc = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
        self.assertEqual(syntax_proc.returncode, 0, msg=syntax_proc.stderr)

        base_inputs = get_benchmark_case("balanced_performance").inputs
        result = run_screening_case(base_inputs)
        spec = build_plant_scene_spec(base_inputs, result)
        html_doc = render_plant_3d_html(spec)
        match = re.search(
            r'<script type="application/json" id="whrs-scene-spec">(.*?)</script>',
            html_doc,
            re.S,
        )
        assert match is not None
        spec_json = match.group(1)
        js_code = js_path.read_text(encoding="utf-8")

        harness = r"""
const vm = require('vm');
const specJson = process.argv[1];
const jsCode = process.argv[2];

function makeElement(id) {
  const listeners = {};
  const attrs = {};
  const classes = new Set();
  const el = {
    id: id || '',
    textContent: '',
    value: '',
    style: {},
    children: [],
    clientWidth: 960,
    clientHeight: 600,
    classList: {
      add(c) { classes.add(c); },
      remove(c) { classes.delete(c); },
      toggle(c, force) {
        if (typeof force === 'boolean') { force ? classes.add(c) : classes.delete(c); }
        else if (classes.has(c)) classes.delete(c);
        else classes.add(c);
      },
      contains(c) { return classes.has(c); }
    },
    get firstChild() { return this.children[0] || null; },
    appendChild(child) { this.children.push(child); return child; },
    removeChild(child) {
      const idx = this.children.indexOf(child);
      if (idx >= 0) this.children.splice(idx, 1);
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] || null; },
    addEventListener(evt, fn) { (listeners[evt] = listeners[evt] || []).push(fn); },
    removeEventListener(evt, fn) {
      if (!listeners[evt]) return;
      listeners[evt] = listeners[evt].filter(f => f !== fn);
    },
    dispatch(evt, payload) {
      (listeners[evt] || []).forEach(fn => fn(payload || { preventDefault() {} }));
    },
    getBoundingClientRect() { return { left: 0, top: 0, width: 960, height: 600 }; }
  };
  return el;
}

function runScenario(withThree) {
  const elements = {};
  const ids = [
    'whrs-scene-spec', 'status-banner', 'hud-title', 'hud-status-dot',
    'hud-status-text', 'hud-telemetry-body', 'hud-messages', 'hud-extra', 'equipment-select',
    'hud-card', 'btn-theme', 'btn-flow', 'btn-xray', 'btn-zoom-lock', 'btn-hud-toggle',
    'headline-pill', 'camera-presets', 'fallback-view', 'viewer3d-canvas', 'stage-wrap'
  ];
  ids.forEach(id => { elements[id] = makeElement(id); });
  elements['whrs-scene-spec'].textContent = specJson;

  let disposedCount = 0;
  let rafCount = 0;
  const docEl = makeElement('document');
  const bodyEl = makeElement('body');

  function makeVec() { return { x: 0, y: 0, z: 0, set(x, y, z) { this.x = x; this.y = y; this.z = z; } }; }
  function makeMat() {
    return {
      transparent: false,
      opacity: 1.0,
      depthWrite: true,
      needsUpdate: false,
      emissive: { setHex() {} },
      emissiveIntensity: 0,
      dispose() { disposedCount++; }
    };
  }
  function makeGeo() {
    return {
      attributes: { position: { needsUpdate: false } },
      rotateX() {},
      rotateZ() {},
      setAttribute() {},
      dispose() { disposedCount++; }
    };
  }
  function makeObj(geo, mat) {
    return {
      geometry: geo || null,
      material: mat || null,
      position: makeVec(),
      rotation: makeVec(),
      scale: makeVec(),
      userData: {},
      children: [],
      add(c) { this.children.push(c); },
      traverse(fn) { fn(this); this.children.forEach(c => c.traverse && c.traverse(fn)); }
    };
  }

  const sandbox = {
    console,
    Math,
    JSON,
    Object,
    Array,
    Float32Array,
    Boolean,
    String,
    parseInt,
    isFinite,
    requestAnimationFrame(cb) {
      rafCount++;
      if (rafCount <= 2) cb(rafCount * 16);
      return rafCount;
    },
    cancelAnimationFrame() {},
    ResizeObserver: class {
      observe() {}
      disconnect() {}
    },
    document: {
      readyState: 'complete',
      hidden: false,
      body: bodyEl,
      getElementById(id) { return elements[id] || null; },
      createElement(tag) { return makeElement(tag); },
      querySelectorAll() { return []; },
      addEventListener(e, fn) { docEl.addEventListener(e, fn); },
      removeEventListener(e, fn) { docEl.removeEventListener(e, fn); }
    },
    window: {
      innerWidth: 960,
      innerHeight: 700,
      devicePixelRatio: 2,
      matchMedia() { return { matches: false }; },
      addEventListener() {},
      removeEventListener() {}
    }
  };
  sandbox.window.document = sandbox.document;
  if (withThree) {
    sandbox.THREE = {
      WebGLRenderer: class {
        constructor() { this.shadowMap = { enabled: false, autoUpdate: true, needsUpdate: false }; }
        setPixelRatio() {}
        setSize() {}
        render() {}
        dispose() { disposedCount++; }
        forceContextLoss() {}
      },
      Scene: class {
        constructor() { this.children = []; this.background = null; }
        add(c) { this.children.push(c); }
        traverse(fn) { this.children.forEach(c => c.traverse ? c.traverse(fn) : fn(c)); }
      },
      Color: class { constructor(v) { this.v = v; } setHex(v) { this.v = v; } },
      PerspectiveCamera: class { constructor() { this.position = makeVec(); } lookAt() {} updateProjectionMatrix() {} },
      HemisphereLight: class { constructor() { this.position = makeVec(); } },
      DirectionalLight: class { constructor() { this.position = makeVec(); this.shadow = { mapSize: {}, camera: {} }; } },
      PlaneGeometry: class { constructor() { return makeGeo(); } },
      BoxGeometry: class { constructor() { return makeGeo(); } },
      CylinderGeometry: class { constructor() { return makeGeo(); } },
      SphereGeometry: class { constructor() { return makeGeo(); } },
      BufferGeometry: class { constructor() { return makeGeo(); } },
      BufferAttribute: class { constructor() {} },
      MeshStandardMaterial: class { constructor() { return makeMat(); } },
      MeshBasicMaterial: class { constructor() { return makeMat(); } },
      PointsMaterial: class { constructor() { return makeMat(); } },
      Mesh: class { constructor(g, m) { return makeObj(g, m); } },
      Points: class { constructor(g, m) { return makeObj(g, m); } },
      Group: class { constructor() { return makeObj(null, null); } },
      GridHelper: class { constructor() { return makeObj(makeGeo(), makeMat()); } },
      Raycaster: class { setFromCamera() {} intersectObjects() { return []; } },
      OrbitControls: class {
        constructor() { this.target = makeVec(); }
        addEventListener() {}
        update() {}
        dispose() { disposedCount++; }
        listenToKeyEvents() {}
      }
    };
  }

  vm.runInNewContext(jsCode, sandbox);
  const api = sandbox.window.WHRSViewer3D;
  if (!api) throw new Error('WHRSViewer3D API missing');
  api.selectEquipment('generator');
  api.setTheme('light');
  api.setTheme('dark');
  api.toggleFlow();
  api.toggleWheelZoom(true);
  if (withThree) {
    api.selectEquipment('whrb');
    if (elements['hud-extra'].children.length < 2) {
      throw new Error('Expected #hud-extra Q-T summary for whrb');
    }
    const xrayOn = api.toggleXray(true);
    if (!xrayOn || !elements['btn-xray'].classList.contains('active')) {
      throw new Error('X-Ray did not activate cleanly');
    }
    const xrayOff = api.toggleXray(false);
    if (xrayOff || elements['btn-xray'].classList.contains('active')) {
      throw new Error('X-Ray did not deactivate cleanly');
    }
    api.setCameraPreset('orc');
    elements['viewer3d-canvas'].dispatch('webglcontextlost', { preventDefault() {} });
    api.dispose3D();
    if (disposedCount < 10) throw new Error('Expected resources disposed, got ' + disposedCount);
  } else {
    if (!elements['fallback-view'].classList.contains('visible')) {
      throw new Error('Fallback view did not become visible when THREE is undefined');
    }
  }
}

runScenario(true);
runScenario(false);
console.log('NODE_VM_OK');
"""
        proc = subprocess.run(
            ["node", "-e", harness, spec_json, js_code],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("NODE_VM_OK", proc.stdout)

    def test_offline_vendor_dir_inlines_scripts_with_no_cdn_urls(self) -> None:
        inputs = get_benchmark_case("balanced_performance").inputs
        result = run_screening_case(inputs)
        spec = build_plant_scene_spec(inputs, result)
        with tempfile.TemporaryDirectory() as tmpdir:
            vendor_dir = Path(tmpdir)
            (vendor_dir / "three.min.js").write_text("window.THREE = window.THREE || {}; /* offline-three-stub */", encoding="utf-8")
            (vendor_dir / "OrbitControls.js").write_text("/* offline-orbit-stub */", encoding="utf-8")
            with patch.object(html_renderer, "VENDOR_DIR", vendor_dir):
                html = render_plant_3d_html(spec)
        self.assertNotIn("cdn.jsdelivr.net", html)
        self.assertNotIn("https://", html)
        self.assertIn("offline-three-stub", html)
        self.assertIn("offline-orbit-stub", html)
        self.assertIn("script-src 'unsafe-inline';", html)

    @unittest.skipUnless(backend_status()["coolprop"], "CoolProp required for Track B detailed ORC test")
    def test_track_b_spec_carries_qt_profile_and_state_points(self) -> None:
        inputs = get_benchmark_case("balanced_performance").inputs
        screening_res = run_screening_case(inputs)
        form = DetailedOrcFormInputs(
            fluid_id="cyclopentane",
            evaporator_pressure_bar=14.0,
            condenser_pressure_bar=1.5,
            superheat_delta_t_k=15.0,
            recuperator_effectiveness=0.50,
            min_heater_pinch_k=5.0,
        )
        _, detailed_res = run_detailed_orc_from_screening_result(inputs, screening_res, form)
        spec = build_plant_scene_spec(inputs, screening_res, detailed_orc_result=detailed_res)
        self.assertEqual(spec.mode, "track_b")
        self.assertGreater(len(spec.qt_profile), 0)
        self.assertGreater(len(spec.state_points), 0)
        self.assertTrue(any(eq.kind == "recuperator" for eq in spec.equipment))
        payload = spec.to_dict()
        serialized = json.dumps(payload, allow_nan=False)
        self.assertIn("1_pump_inlet", serialized)
        self.assertIn("delta_t_k", serialized)


if __name__ == "__main__":
    unittest.main()

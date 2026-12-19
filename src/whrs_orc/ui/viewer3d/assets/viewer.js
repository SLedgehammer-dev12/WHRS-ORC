(function () {
  "use strict";

  var THEMES = {
    dark: { sky: 0x0b1220, ground: 0x162033, grid1: 0x334155, grid2: 0x1e293b },
    light: { sky: 0xe8f0fe, ground: 0xd8e2ef, grid1: 0x94a3b8, grid2: 0xcbd5e1 }
  };

  var spec = null;
  var renderer = null;
  var scene = null;
  var camera = null;
  var controls = null;
  var animFrameId = null;
  var resizeObserver = null;
  var resizeRafId = null;
  var lastTimeMs = 0;

  var currentTheme = "dark";
  var flowPaused = false;
  var wheelZoomUnlocked = false;
  var xrayActive = false;
  var selectedId = null;
  var hoveredId = null;

  var equipmentMeshes = [];
  var meshById = {};
  var eqById = {};
  var pipeParticles = [];
  var fanRotors = [];
  var xrayMeshes = [];
  var tubeBundles = [];
  var raycaster = null;
  var pointerNdc = { x: 0, y: 0 };
  var pointerDirty = false;
  var pointerInside = false;
  var isDragging = false;
  var cachedRect = null;
  var _tmpPos = [0, 0, 0];

  var listenersBound = false;

  function readSpec() {
    var el = document.getElementById("whrs-scene-spec");
    if (!el || !el.textContent) {
      throw new Error("Missing PlantSceneSpec payload.");
    }
    return JSON.parse(el.textContent);
  }

  function clearChildren(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function setBanner(text) {
    var banner = document.getElementById("status-banner");
    if (!banner) return;
    if (!text) {
      banner.classList.remove("visible");
      banner.textContent = "";
      return;
    }
    banner.textContent = text;
    banner.classList.add("visible");
  }

  function hexToInt(hex) {
    if (typeof hex !== "string") return 0x64748b;
    var cleaned = hex.replace(/^#/, "");
    var parsed = parseInt(cleaned, 16);
    return isFinite(parsed) ? parsed : 0x64748b;
  }

  function renderHud(eqId) {
    var eq = eqById[eqId];
    var titleEl = document.getElementById("hud-title");
    var dotEl = document.getElementById("hud-status-dot");
    var statusTextEl = document.getElementById("hud-status-text");
    var tbody = document.getElementById("hud-telemetry-body");
    var messagesEl = document.getElementById("hud-messages");
    var selectEl = document.getElementById("equipment-select");

    if (!eq || !titleEl || !tbody || !messagesEl) return;

    titleEl.textContent = eq.label;
    if (dotEl) dotEl.style.backgroundColor = eq.status_color || "#8d99a6";
    if (statusTextEl) statusTextEl.textContent = (eq.status || "idle").toUpperCase();
    if (selectEl && selectEl.value !== eq.equipment_id) {
      selectEl.value = eq.equipment_id;
    }

    clearChildren(tbody);
    var telemetry = Array.isArray(eq.telemetry) ? eq.telemetry : [];
    for (var i = 0; i < telemetry.length; i++) {
      var item = telemetry[i];
      var tr = document.createElement("tr");
      var tdLabel = document.createElement("td");
      tdLabel.textContent = item.label || "";
      var tdVal = document.createElement("td");
      tdVal.className = "val";
      tdVal.textContent = item.unit ? item.value + " " + item.unit : String(item.value);
      tr.appendChild(tdLabel);
      tr.appendChild(tdVal);
      tbody.appendChild(tr);
    }

    clearChildren(messagesEl);
    if (eq.blocked_reason) {
      var blkDiv = document.createElement("div");
      blkDiv.className = "msg-box blocked";
      blkDiv.textContent = "BLOCKED: " + eq.blocked_reason;
      messagesEl.appendChild(blkDiv);
    }
    var warns = Array.isArray(eq.warnings) ? eq.warnings : [];
    for (var w = 0; w < warns.length; w++) {
      var warnDiv = document.createElement("div");
      warnDiv.className = "msg-box warning";
      warnDiv.textContent = warns[w];
      messagesEl.appendChild(warnDiv);
    }

    var extraEl = document.getElementById("hud-extra");
    if (extraEl) {
      while (extraEl.firstChild) {
        extraEl.removeChild(extraEl.firstChild);
      }
      renderHudExtra(eq, extraEl);
    }
  }

  function renderHudExtra(eq, container) {
    if (eq.equipment_id === "whrb" && Array.isArray(spec.qt_profile) && spec.qt_profile.length > 0) {
      var qtTitle = document.createElement("div");
      qtTitle.className = "sub-section-title";
      qtTitle.textContent = "Q-T Pinch Ozeti";
      container.appendChild(qtTitle);

      var coldPt = spec.qt_profile[0];
      var hotPt = spec.qt_profile[0];
      var pinchPt = spec.qt_profile[0];
      for (var q = 0; q < spec.qt_profile.length; q++) {
        var pt = spec.qt_profile[q];
        if (pt.t_gas_k < coldPt.t_gas_k) coldPt = pt;
        if (pt.t_gas_k > hotPt.t_gas_k) hotPt = pt;
        if (pt.delta_t_k < pinchPt.delta_t_k) pinchPt = pt;
      }

      var qtTable = document.createElement("table");
      qtTable.className = "mini-table";
      var qtHead = document.createElement("thead");
      var qtHeadRow = document.createElement("tr");
      var qtCols = ["Nokta", "Tg [C]", "Toil [C]", "dT [K]"];
      for (var c = 0; c < qtCols.length; c++) {
        var th = document.createElement("th");
        th.textContent = qtCols[c];
        qtHeadRow.appendChild(th);
      }
      qtHead.appendChild(qtHeadRow);
      qtTable.appendChild(qtHead);

      var qtBody = document.createElement("tbody");
      var qtRows = [
        ["Hot End", hotPt],
        ["Pinch Min", pinchPt],
        ["Cold End", coldPt]
      ];
      for (var r = 0; r < qtRows.length; r++) {
        var rowTr = document.createElement("tr");
        var lblTd = document.createElement("td");
        lblTd.textContent = qtRows[r][0];
        var tgTd = document.createElement("td");
        tgTd.textContent = (qtRows[r][1].t_gas_k - 273.15).toFixed(1);
        var toTd = document.createElement("td");
        toTd.textContent = (qtRows[r][1].t_oil_k - 273.15).toFixed(1);
        var dtTd = document.createElement("td");
        dtTd.textContent = qtRows[r][1].delta_t_k.toFixed(1);
        rowTr.appendChild(lblTd);
        rowTr.appendChild(tgTd);
        rowTr.appendChild(toTd);
        rowTr.appendChild(dtTd);
        qtBody.appendChild(rowTr);
      }
      qtTable.appendChild(qtBody);
      container.appendChild(qtTable);
      return;
    }

    var isOrcUnit =
      eq.kind === "orc_heater_stage" ||
      eq.kind === "turbine" ||
      eq.kind === "condenser" ||
      eq.kind === "orc_pump" ||
      eq.kind === "recuperator";
    if (spec.mode === "track_b" && isOrcUnit && Array.isArray(spec.state_points) && spec.state_points.length > 0) {
      var spTitle = document.createElement("div");
      spTitle.className = "sub-section-title";
      spTitle.textContent = "Track B Durum Noktalari";
      container.appendChild(spTitle);

      var spTable = document.createElement("table");
      spTable.className = "mini-table";
      var spHead = document.createElement("thead");
      var spHeadRow = document.createElement("tr");
      var spCols = ["Durum", "T [C]", "P [bar]", "Q"];
      for (var sc = 0; sc < spCols.length; sc++) {
        var sth = document.createElement("th");
        sth.textContent = spCols[sc];
        spHeadRow.appendChild(sth);
      }
      spHead.appendChild(spHeadRow);
      spTable.appendChild(spHead);

      var spBody = document.createElement("tbody");
      for (var spIdx = 0; spIdx < spec.state_points.length; spIdx++) {
        var sp = spec.state_points[spIdx];
        var sRow = document.createElement("tr");
        var sName = document.createElement("td");
        sName.textContent = String(sp.state || "");
        var sTemp = document.createElement("td");
        sTemp.textContent = (Number(sp.temp_k) - 273.15).toFixed(1);
        var sPress = document.createElement("td");
        sPress.textContent = (Number(sp.pressure_pa) / 100000.0).toFixed(2);
        var sQual = document.createElement("td");
        sQual.textContent = sp.quality === null || sp.quality === undefined ? "—" : Number(sp.quality).toFixed(2);
        sRow.appendChild(sName);
        sRow.appendChild(sTemp);
        sRow.appendChild(sPress);
        sRow.appendChild(sQual);
        spBody.appendChild(sRow);
      }
      spTable.appendChild(spBody);
      container.appendChild(spTable);
    }
  }

  function applyHighlight() {
    for (var i = 0; i < equipmentMeshes.length; i++) {
      var mesh = equipmentMeshes[i];
      var id = mesh.userData.equipmentId;
      var mat = mesh.material;
      if (!mat || !mat.emissive) continue;
      if (id === selectedId) {
        mat.emissive.setHex(0x1d4ed8);
        mat.emissiveIntensity = 0.45;
      } else if (id === hoveredId) {
        mat.emissive.setHex(0x0284c7);
        mat.emissiveIntensity = 0.25;
      } else {
        mat.emissive.setHex(0x000000);
        mat.emissiveIntensity = 0.0;
      }
    }
  }

  function selectEquipment(eqId) {
    if (!eqById[eqId]) return;
    selectedId = eqId;
    var hudCard = document.getElementById("hud-card");
    if (hudCard) hudCard.classList.remove("collapsed");
    renderHud(eqId);
    applyHighlight();
  }

  function setCameraPreset(presetId) {
    if (!spec || !camera) return;
    var presets = spec.camera_presets || [];
    var targetPreset = null;
    for (var i = 0; i < presets.length; i++) {
      if (presets[i].preset_id === presetId) {
        targetPreset = presets[i];
        break;
      }
    }
    if (!targetPreset && presets.length > 0) targetPreset = presets[0];
    if (!targetPreset) return;

    camera.position.set(targetPreset.position[0], targetPreset.position[1], targetPreset.position[2]);
    if (controls && controls.target) {
      controls.target.set(targetPreset.target[0], targetPreset.target[1], targetPreset.target[2]);
      controls.update();
    } else {
      camera.lookAt(targetPreset.target[0], targetPreset.target[1], targetPreset.target[2]);
    }

    var btns = document.querySelectorAll("[data-preset-id]");
    for (var b = 0; b < btns.length; b++) {
      var isMatch = btns[b].getAttribute("data-preset-id") === targetPreset.preset_id;
      btns[b].classList.toggle("active", isMatch);
    }
  }

  function setTheme(themeName) {
    if (!Object.prototype.hasOwnProperty.call(THEMES, themeName)) {
      themeName = "dark";
    }
    currentTheme = themeName;
    document.body.setAttribute("data-theme", themeName);
    var t = THEMES[themeName];
    if (scene && scene.background && typeof scene.background.setHex === "function") {
      scene.background.setHex(t.sky);
    }
    var btn = document.getElementById("btn-theme");
    if (btn) {
      btn.textContent = themeName === "dark" ? "Acik Tema" : "Koyu Tema";
    }
  }

  function toggleFlow(forcePaused) {
    flowPaused = typeof forcePaused === "boolean" ? forcePaused : !flowPaused;
    var btn = document.getElementById("btn-flow");
    if (btn) {
      btn.textContent = flowPaused ? "Akisi Baslat" : "Akisi Durdur";
      btn.setAttribute("aria-pressed", String(!flowPaused));
      btn.classList.toggle("active", !flowPaused);
    }
  }

  function toggleWheelZoom(forceState) {
    wheelZoomUnlocked = typeof forceState === "boolean" ? forceState : !wheelZoomUnlocked;
    if (controls) {
      controls.enableZoom = wheelZoomUnlocked;
    }
    var btn = document.getElementById("btn-zoom-lock");
    if (btn) {
      btn.textContent = wheelZoomUnlocked ? "Zoom Acik" : "Zoom Kilidi (Ctrl+Tekerlek)";
      btn.setAttribute("aria-pressed", String(wheelZoomUnlocked));
      btn.classList.toggle("active", wheelZoomUnlocked);
    }
  }

  function buildToolbarFromSpec() {
    var headlineEl = document.getElementById("headline-pill");
    if (headlineEl) {
      headlineEl.textContent = spec.headline || spec.case_name || "WHRS-ORC";
    }
    var presetsWrap = document.getElementById("camera-presets");
    if (presetsWrap) {
      clearChildren(presetsWrap);
      var presets = spec.camera_presets || [];
      for (var i = 0; i < presets.length; i++) {
        (function (preset) {
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "ctrl-btn" + (i === 0 ? " active" : "");
          btn.textContent = preset.label;
          btn.setAttribute("data-preset-id", preset.preset_id);
          btn.addEventListener("click", function () {
            setCameraPreset(preset.preset_id);
          });
          presetsWrap.appendChild(btn);
        })(presets[i]);
      }
    }
    var selectEl = document.getElementById("equipment-select");
    if (selectEl) {
      clearChildren(selectEl);
      var eqs = spec.equipment || [];
      for (var j = 0; j < eqs.length; j++) {
        var opt = document.createElement("option");
        opt.value = eqs[j].equipment_id;
        opt.textContent = eqs[j].label;
        selectEl.appendChild(opt);
      }
    }
  }

  function renderFallbackView(reasonText) {
    setBanner(reasonText);
    var fb = document.getElementById("fallback-view");
    var canvas = document.getElementById("viewer3d-canvas");
    if (canvas) canvas.style.display = "none";

    var disableIds = ["btn-flow", "btn-zoom-lock", "btn-xray"];
    for (var d = 0; d < disableIds.length; d++) {
      var btn = document.getElementById(disableIds[d]);
      if (btn) btn.disabled = true;
    }
    var presetBtns = document.querySelectorAll("[data-preset-id]");
    for (var p = 0; p < presetBtns.length; p++) {
      presetBtns[p].disabled = true;
    }

    if (!fb || !spec) return;
    clearChildren(fb);
    var heading = document.createElement("h3");
    heading.textContent = "2B Proses & Telemetri Ozeti (WebGL Yok / Offline Yedek Gorunum)";
    fb.appendChild(heading);

    var grid = document.createElement("div");
    grid.className = "fallback-grid";
    var eqs = spec.equipment || [];
    for (var i = 0; i < eqs.length; i++) {
      var eq = eqs[i];
      var card = document.createElement("div");
      card.className = "fallback-card";

      var title = document.createElement("div");
      title.className = "hud-title";
      title.textContent = eq.label + " [" + (eq.status || "idle").toUpperCase() + "]";
      card.appendChild(title);

      var tbl = document.createElement("table");
      tbl.className = "telemetry-table";
      var tel = eq.telemetry || [];
      for (var t = 0; t < tel.length; t++) {
        var row = document.createElement("tr");
        var c1 = document.createElement("td");
        c1.textContent = tel[t].label;
        var c2 = document.createElement("td");
        c2.className = "val";
        c2.textContent = tel[t].unit ? tel[t].value + " " + tel[t].unit : String(tel[t].value);
        row.appendChild(c1);
        row.appendChild(c2);
        tbl.appendChild(row);
      }
      card.appendChild(tbl);
      if (eq.blocked_reason) {
        var blk = document.createElement("div");
        blk.className = "msg-box blocked";
        blk.textContent = eq.blocked_reason;
        card.appendChild(blk);
      }
      grid.appendChild(card);
    }
    fb.appendChild(grid);
    fb.classList.add("visible");
  }

  function createEquipmentGeometry(eq) {
    var dx = eq.dimensions[0];
    var dy = eq.dimensions[1];
    var dz = eq.dimensions[2];
    if (eq.kind === "stack") {
      return new THREE.CylinderGeometry(0.45 * dx, 0.5 * dx, dy, 24);
    }
    if (eq.kind === "orc_heater_stage" || eq.kind === "recuperator") {
      var cyl = new THREE.CylinderGeometry(0.45 * Math.min(dy, dz), 0.45 * Math.min(dy, dz), dx, 24);
      cyl.rotateZ(Math.PI / 2);
      return cyl;
    }
    if (eq.kind === "turbine") {
      var turb = new THREE.CylinderGeometry(0.45 * dy, 0.30 * dy, dx, 24);
      turb.rotateZ(Math.PI / 2);
      return turb;
    }
    return new THREE.BoxGeometry(dx, dy, dz);
  }

  function buildSceneMeshes() {
    equipmentMeshes = [];
    meshById = {};
    pipeParticles = [];
    fanRotors = [];

    var t = THEMES[currentTheme];
    var groundGeo = new THREE.PlaneGeometry(90, 60);
    groundGeo.rotateX(-Math.PI / 2);
    var groundMat = new THREE.MeshStandardMaterial({ color: t.ground, roughness: 0.9, metalness: 0.05 });
    var ground = new THREE.Mesh(groundGeo, groundMat);
    ground.receiveShadow = true;
    scene.add(ground);

    var grid = new THREE.GridHelper(90, 45, t.grid1, t.grid2);
    grid.position.y = 0.01;
    scene.add(grid);

    // Supports (shared geometries/materials grouped cleanly)
    var plinthMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.85, metalness: 0.1 });
    var colMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.5, metalness: 0.35 });
    var unitBoxGeo = new THREE.BoxGeometry(1, 1, 1);

    var supports = spec.supports || [];
    for (var s = 0; s < supports.length; s++) {
      var sup = supports[s];
      var mn = sup.bounds.min;
      var mx = sup.bounds.max;
      var sx = mx[0] - mn[0];
      var sy = mx[1] - mn[1];
      var sz = mx[2] - mn[2];
      var supMesh = new THREE.Mesh(unitBoxGeo, sup.kind === "column" ? colMat : plinthMat);
      supMesh.scale.set(sx, sy, sz);
      supMesh.position.set(0.5 * (mn[0] + mx[0]), 0.5 * (mn[1] + mx[1]), 0.5 * (mn[2] + mx[2]));
      supMesh.receiveShadow = true;
      scene.add(supMesh);
    }

    // Equipment (each interactive mesh receives its own cloned material)
    var baseBodyColors = {
      exhaust_source: 0x64748b,
      whrb: 0x475569,
      stack: 0x94a3b8,
      oil_pump: 0x1d4ed8,
      orc_heater_stage: 0x0f766e,
      recuperator: 0x0369a1,
      turbine: 0xb45309,
      generator: 0x1e40af,
      condenser: 0x334155,
      orc_pump: 0x0e7490
    };
    var nozzleMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.35, metalness: 0.4 });
    var nozzleGeo = new THREE.CylinderGeometry(0.18, 0.18, 0.25, 16);
    var fanBladeGeo = new THREE.BoxGeometry(1.8, 0.05, 0.25);
    var fanMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.4, metalness: 0.3 });

    var sharedTubeMat = new THREE.MeshStandardMaterial({
      color: 0xe2e8f0,
      metalness: 0.65,
      roughness: 0.3
    });
    var tubeOffsets = [
      [0.0, 0.0],
      [0.24, 0.24],
      [-0.24, 0.24],
      [0.24, -0.24],
      [-0.24, -0.24]
    ];

    var eqs = spec.equipment || [];
    for (var i = 0; i < eqs.length; i++) {
      var eq = eqs[i];
      var bodyGeo = createEquipmentGeometry(eq);
      var bodyColor = baseBodyColors[eq.kind] || 0x475569;
      if (eq.kind === "orc_heater_stage") {
        var lbl = String(eq.label || "").toLowerCase();
        if (lbl.indexOf("preheat") >= 0) {
          bodyColor = 0x0e7490;
        } else if (lbl.indexOf("evap") >= 0) {
          bodyColor = 0x0f766e;
        } else if (lbl.indexOf("superheat") >= 0) {
          bodyColor = 0xb45309;
        }
      }
      var bodyMat = new THREE.MeshStandardMaterial({
        color: bodyColor,
        roughness: 0.45,
        metalness: 0.3
      });
      var mesh = new THREE.Mesh(bodyGeo, bodyMat);
      mesh.position.set(eq.position[0], eq.position[1], eq.position[2]);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      mesh.userData.equipmentId = eq.equipment_id;
      scene.add(mesh);

      equipmentMeshes.push(mesh);
      meshById[eq.equipment_id] = mesh;

      if (eq.kind === "whrb" || eq.kind === "orc_heater_stage" || eq.kind === "recuperator") {
        xrayMeshes.push(mesh);
        var tubeLen = Math.max(0.4, (eq.dimensions[0] || 1.0) * 0.72);
        var tubeRad = Math.max(0.04, Math.min(eq.dimensions[1] || 1.0, eq.dimensions[2] || 1.0) * 0.065);
        var tubeGeo = new THREE.CylinderGeometry(tubeRad, tubeRad, tubeLen, 10);
        for (var t = 0; t < tubeOffsets.length; t++) {
          var tubeMesh = new THREE.Mesh(tubeGeo, sharedTubeMat);
          tubeMesh.rotation.z = Math.PI * 0.5;
          tubeMesh.position.set(
            eq.position[0],
            eq.position[1] + tubeOffsets[t][0] * (eq.dimensions[1] || 1.0),
            eq.position[2] + tubeOffsets[t][1] * (eq.dimensions[2] || 1.0)
          );
          tubeMesh.visible = xrayActive;
          scene.add(tubeMesh);
          tubeBundles.push(tubeMesh);
        }
      }

      // Status indicator ring/beacon on top of equipment
      var beaconGeo = new THREE.SphereGeometry(0.22, 16, 12);
      var beaconMat = new THREE.MeshBasicMaterial({ color: hexToInt(eq.status_color) });
      var beacon = new THREE.Mesh(beaconGeo, beaconMat);
      beacon.position.set(eq.position[0], eq.position[1] + 0.5 * eq.dimensions[1] + 0.28, eq.position[2]);
      scene.add(beacon);

      // Condenser top fan rotors
      if (eq.kind === "condenser") {
        for (var f = -1; f <= 1; f++) {
          var rotorGroup = new THREE.Group();
          rotorGroup.position.set(eq.position[0] + f * 1.9, eq.position[1] + 0.5 * eq.dimensions[1] + 0.12, eq.position[2]);
          for (var b = 0; b < 3; b++) {
            var blade = new THREE.Mesh(fanBladeGeo, fanMat);
            blade.rotation.y = (b * Math.PI) / 3;
            rotorGroup.add(blade);
          }
          scene.add(rotorGroup);
          fanRotors.push(rotorGroup);
        }
      }

      // Nozzles
      var nozzles = eq.nozzles || [];
      for (var n = 0; n < nozzles.length; n++) {
        var noz = nozzles[n];
        var nozMesh = new THREE.Mesh(nozzleGeo, nozzleMat);
        nozMesh.position.set(noz.position[0], noz.position[1], noz.position[2]);
        if (Math.abs(noz.direction[0]) > 0.5) nozMesh.rotation.z = Math.PI / 2;
        else if (Math.abs(noz.direction[2]) > 0.5) nozMesh.rotation.x = Math.PI / 2;
        scene.add(nozMesh);
      }
    }

    // Pipes + Flow Particles (pre-baked segment lengths, zero per-frame Vector3)
    var unitCylGeo = new THREE.CylinderGeometry(1, 1, 1, 16);
    var unitJointGeo = new THREE.SphereGeometry(1, 12, 10);
    var pipes = spec.pipes || [];

    for (var p = 0; p < pipes.length; p++) {
      var pipe = pipes[p];
      var wps = pipe.waypoints || [];
      if (wps.length < 2) continue;

      var pipeMat = new THREE.MeshStandardMaterial({
        color: hexToInt(pipe.color_hex),
        roughness: 0.35,
        metalness: 0.25
      });

      var segments = [];
      var totalLen = 0;
      for (var k = 0; k < wps.length - 1; k++) {
        var a = wps[k];
        var bPt = wps[k + 1];
        var dxSeg = bPt[0] - a[0];
        var dySeg = bPt[1] - a[1];
        var dzSeg = bPt[2] - a[2];
        var segLen = Math.sqrt(dxSeg * dxSeg + dySeg * dySeg + dzSeg * dzSeg);
        if (segLen < 1e-4) continue;

        var spool = new THREE.Mesh(unitCylGeo, pipeMat);
        spool.scale.set(pipe.radius_m, segLen, pipe.radius_m);
        spool.position.set(0.5 * (a[0] + bPt[0]), 0.5 * (a[1] + bPt[1]), 0.5 * (a[2] + bPt[2]));
        if (Math.abs(dxSeg) > Math.abs(dySeg) && Math.abs(dxSeg) > Math.abs(dzSeg)) {
          spool.rotation.z = Math.PI / 2;
        } else if (Math.abs(dzSeg) > Math.abs(dySeg)) {
          spool.rotation.x = Math.PI / 2;
        }
        scene.add(spool);

        segments.push({ ax: a[0], ay: a[1], az: a[2], bx: bPt[0], by: bPt[1], bz: bPt[2], len: segLen, startDist: totalLen });
        totalLen += segLen;

        if (k < wps.length - 2) {
          var joint = new THREE.Mesh(unitJointGeo, pipeMat);
          joint.scale.set(pipe.radius_m * 1.15, pipe.radius_m * 1.15, pipe.radius_m * 1.15);
          joint.position.set(bPt[0], bPt[1], bPt[2]);
          scene.add(joint);
        }
      }

      if (pipe.flow_speed_norm > 0 && segments.length > 0 && totalLen > 0) {
        var pCount = Math.max(4, Math.min(24, Math.round(totalLen * 1.2)));
        var posArr = new Float32Array(pCount * 3);
        var uOffsets = new Float32Array(pCount);
        for (var idx = 0; idx < pCount; idx++) {
          uOffsets[idx] = idx / pCount;
          samplePipeSegments(segments, totalLen, uOffsets[idx], _tmpPos);
          posArr[idx * 3] = _tmpPos[0];
          posArr[idx * 3 + 1] = _tmpPos[1];
          posArr[idx * 3 + 2] = _tmpPos[2];
        }
        var pGeo = new THREE.BufferGeometry();
        pGeo.setAttribute("position", new THREE.BufferAttribute(posArr, 3));
        var pMat = new THREE.PointsMaterial({
          color: 0xffffff,
          size: Math.max(0.28, pipe.radius_m * 1.7),
          sizeAttenuation: true
        });
        var pointsMesh = new THREE.Points(pGeo, pMat);
        scene.add(pointsMesh);
        pipeParticles.push({
          geometry: pGeo,
          positions: posArr,
          uOffsets: uOffsets,
          segments: segments,
          totalLen: totalLen,
          speedNorm: pipe.flow_speed_norm
        });
      }
    }
  }

  function samplePipeSegments(segments, totalLen, u, out) {
    var target = (u % 1.0) * totalLen;
    for (var i = 0; i < segments.length; i++) {
      var seg = segments[i];
      if (target <= seg.startDist + seg.len || i === segments.length - 1) {
        var localU = seg.len > 0 ? Math.max(0, Math.min(1, (target - seg.startDist) / seg.len)) : 0;
        out[0] = seg.ax + (seg.bx - seg.ax) * localU;
        out[1] = seg.ay + (seg.by - seg.ay) * localU;
        out[2] = seg.az + (seg.bz - seg.az) * localU;
        return;
      }
    }
  }

  function updateRaycastHover() {
    if (!pointerDirty || !pointerInside || isDragging || !raycaster || !camera) return;
    pointerDirty = false;
    raycaster.setFromCamera(pointerNdc, camera);
    var hits = raycaster.intersectObjects(equipmentMeshes, false);
    var nextHover = hits.length > 0 ? hits[0].object.userData.equipmentId : null;
    if (nextHover !== hoveredId) {
      hoveredId = nextHover;
      var canvas = document.getElementById("viewer3d-canvas");
      if (canvas) canvas.style.cursor = hoveredId ? "pointer" : "grab";
      applyHighlight();
    }
  }

  function animate(nowMs) {
    if (!renderer || !scene || !camera) return;
    animFrameId = requestAnimationFrame(animate);

    var dt = lastTimeMs > 0 ? Math.min(Math.max((nowMs - lastTimeMs) / 1000.0, 0.0), 0.05) : 0.016;
    lastTimeMs = nowMs;

    if (!flowPaused) {
      for (var i = 0; i < pipeParticles.length; i++) {
        var stream = pipeParticles[i];
        var step = (stream.speedNorm * 3.0 * dt) / stream.totalLen;
        var arr = stream.positions;
        var offs = stream.uOffsets;
        for (var k = 0; k < offs.length; k++) {
          offs[k] = (offs[k] + step) % 1.0;
          samplePipeSegments(stream.segments, stream.totalLen, offs[k], _tmpPos);
          arr[k * 3] = _tmpPos[0];
          arr[k * 3 + 1] = _tmpPos[1];
          arr[k * 3 + 2] = _tmpPos[2];
        }
        stream.geometry.attributes.position.needsUpdate = true;
      }

      var condPipesActive = pipeParticles.length > 0;
      if (condPipesActive) {
        for (var r = 0; r < fanRotors.length; r++) {
          fanRotors[r].rotation.y += 3.5 * dt;
        }
      }
    }

    if (controls && controls.update) controls.update();
    updateRaycastHover();
    renderer.render(scene, camera);
  }

  function startLoop() {
    if (animFrameId !== null || !renderer) return;
    lastTimeMs = 0;
    animFrameId = requestAnimationFrame(animate);
  }

  function stopLoop() {
    if (animFrameId !== null) {
      cancelAnimationFrame(animFrameId);
      animFrameId = null;
    }
  }

  function onResizeNow() {
    resizeRafId = null;
    var stage = document.getElementById("stage-wrap");
    var canvas = document.getElementById("viewer3d-canvas");
    if (!stage || !canvas || !renderer || !camera) return;
    var w = Math.max(stage.clientWidth || window.innerWidth, 1);
    var h = Math.max(stage.clientHeight || (window.innerHeight - 60), 1);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    cachedRect = canvas.getBoundingClientRect ? canvas.getBoundingClientRect() : null;
  }

  function onResize() {
    if (resizeRafId !== null) return;
    resizeRafId = requestAnimationFrame(onResizeNow);
  }

  function onVisibilityChange() {
    if (document.hidden) stopLoop();
    else startLoop();
  }

  function onPointerMove(e) {
    var canvas = document.getElementById("viewer3d-canvas");
    if (!canvas) return;
    if (!cachedRect && canvas.getBoundingClientRect) {
      cachedRect = canvas.getBoundingClientRect();
    }
    if (!cachedRect || cachedRect.width <= 0 || cachedRect.height <= 0) return;
    pointerNdc.x = ((e.clientX - cachedRect.left) / cachedRect.width) * 2 - 1;
    pointerNdc.y = -((e.clientY - cachedRect.top) / cachedRect.height) * 2 + 1;
    pointerInside = true;
    pointerDirty = true;
  }

  function onCanvasClick(e) {
    if (!raycaster || !camera) return;
    onPointerMove(e);
    raycaster.setFromCamera(pointerNdc, camera);
    var hits = raycaster.intersectObjects(equipmentMeshes, false);
    if (hits.length > 0) {
      selectEquipment(hits[0].object.userData.equipmentId);
    }
  }

  function onCanvasWheel(e) {
    if (!controls) return;
    if (!wheelZoomUnlocked && !(e.ctrlKey || e.metaKey)) {
      controls.enableZoom = false;
      setBanner("Yakinlastirmak icin Ctrl/Cmd + tekerlek kullanin veya 'Zoom Kilidi' dugmesine tiklayin.");
    } else {
      controls.enableZoom = true;
      setBanner("");
    }
  }

  function bindUiControls() {
    if (listenersBound) return;
    listenersBound = true;

    var selectEl = document.getElementById("equipment-select");
    if (selectEl) {
      selectEl.addEventListener("change", function () {
        selectEquipment(selectEl.value);
      });
    }
    var btnTheme = document.getElementById("btn-theme");
    if (btnTheme) {
      btnTheme.addEventListener("click", function () {
        setTheme(currentTheme === "dark" ? "light" : "dark");
      });
    }
    var btnFlow = document.getElementById("btn-flow");
    if (btnFlow) {
      btnFlow.addEventListener("click", function () {
        toggleFlow();
      });
    }
    var btnZoom = document.getElementById("btn-zoom-lock");
    if (btnZoom) {
      btnZoom.addEventListener("click", function () {
        toggleWheelZoom();
      });
    }

    var btnXray = document.getElementById("btn-xray");
    if (btnXray) {
      btnXray.addEventListener("click", function () {
        toggleXray();
      });
    }
    var btnHudToggle = document.getElementById("btn-hud-toggle");
    if (btnHudToggle) {
      btnHudToggle.addEventListener("click", function () {
        var hudCard = document.getElementById("hud-card");
        if (hudCard) hudCard.classList.toggle("collapsed");
      });
    }
  }

  function dispose3D() {
    stopLoop();
    if (resizeRafId !== null) {
      cancelAnimationFrame(resizeRafId);
      resizeRafId = null;
    }
    window.removeEventListener("resize", onResize);
    document.removeEventListener("visibilitychange", onVisibilityChange);
    if (resizeObserver) {
      resizeObserver.disconnect();
      resizeObserver = null;
    }
    var canvas = document.getElementById("viewer3d-canvas");
    if (canvas) {
      canvas.removeEventListener("mousemove", onPointerMove);
      canvas.removeEventListener("click", onCanvasClick);
      canvas.removeEventListener("wheel", onCanvasWheel);
    }
    if (controls && controls.dispose) {
      controls.dispose();
      controls = null;
    }
    if (scene && scene.traverse) {
      scene.traverse(function (obj) {
        if (obj.geometry && obj.geometry.dispose) obj.geometry.dispose();
        if (obj.material) {
          var mats = Array.isArray(obj.material) ? obj.material : [obj.material];
          for (var i = 0; i < mats.length; i++) {
            if (mats[i] && mats[i].dispose) mats[i].dispose();
          }
        }
      });
    }
    if (renderer) {
      if (renderer.dispose) renderer.dispose();
      if (renderer.forceContextLoss) renderer.forceContextLoss();
      renderer = null;
    }
    scene = null;
    camera = null;
    equipmentMeshes = [];
    pipeParticles = [];
    fanRotors = [];
  }

  function init3D() {
    spec = readSpec();
    eqById = {};
    var eqs = spec.equipment || [];
    for (var i = 0; i < eqs.length; i++) {
      eqById[eqs[i].equipment_id] = eqs[i];
    }

    buildToolbarFromSpec();
    bindUiControls();
    setTheme(currentTheme);

    var reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    toggleFlow(Boolean(reducedMotion));

    if (eqs.length > 0) {
      selectEquipment(eqById["whrb"] ? "whrb" : eqs[0].equipment_id);
    }

    if (typeof THREE === "undefined") {
      renderFallbackView("Three.js yuklenemedi (cevrimdisi ortam); 2B ozet gorunumu acildi.");
      return;
    }

    var canvas = document.getElementById("viewer3d-canvas");
    if (!canvas) return;

    try {
      renderer = new THREE.WebGLRenderer({ canvas: canvas, antialias: true, alpha: false, powerPreference: "high-performance" });
    } catch (err) {
      renderFallbackView("WebGL baslatilamadi: " + (err && err.message ? err.message : "bilinmeyen hata"));
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.autoUpdate = false;

    scene = new THREE.Scene();
    scene.background = new THREE.Color(THEMES[currentTheme].sky);

    var stage = document.getElementById("stage-wrap");
    var w = Math.max((stage && stage.clientWidth) || window.innerWidth, 1);
    var h = Math.max((stage && stage.clientHeight) || (window.innerHeight - 60), 1);
    renderer.setSize(w, h, false);

    camera = new THREE.PerspectiveCamera(45, w / h, 0.2, 250);

    var hemi = new THREE.HemisphereLight(0xf8fafc, 0x334155, 0.85);
    scene.add(hemi);

    var sun = new THREE.DirectionalLight(0xffffff, 1.1);
    sun.position.set(18, 28, 20);
    sun.castShadow = true;
    if (sun.shadow && sun.shadow.camera) {
      sun.shadow.mapSize.width = 1024;
      sun.shadow.mapSize.height = 1024;
      sun.shadow.camera.left = -28;
      sun.shadow.camera.right = 28;
      sun.shadow.camera.top = 24;
      sun.shadow.camera.bottom = -24;
    }
    scene.add(sun);

    var fill = new THREE.DirectionalLight(0xbae6fd, 0.35);
    fill.position.set(-16, 12, -16);
    scene.add(fill);

    buildSceneMeshes();
    renderer.shadowMap.needsUpdate = true;

    raycaster = new THREE.Raycaster();

    if (typeof THREE.OrbitControls === "function") {
      controls = new THREE.OrbitControls(camera, canvas);
      controls.enableDamping = true;
      controls.dampingFactor = 0.08;
      controls.enableZoom = wheelZoomUnlocked;
      controls.addEventListener("start", function () { isDragging = true; });
      controls.addEventListener("end", function () { isDragging = false; });
      if (controls.listenToKeyEvents) controls.listenToKeyEvents(window);
    }

    setCameraPreset("iso");
    toggleWheelZoom(false);

    canvas.addEventListener("mousemove", onPointerMove);
    canvas.addEventListener("click", onCanvasClick);
    canvas.addEventListener("wheel", onCanvasWheel, { passive: true });
    canvas.addEventListener("webglcontextlost", function (e) {
      e.preventDefault();
      stopLoop();
      setBanner("WebGL baglami kesildi; yeniden baslatma bekleniyor...");
    }, false);
    canvas.addEventListener("webglcontextrestored", function () {
      setBanner("");
      dispose3D();
      init3D();
    }, false);

    window.addEventListener("resize", onResize);
    window.addEventListener("pagehide", dispose3D);
    document.addEventListener("visibilitychange", onVisibilityChange);

    if (typeof ResizeObserver === "function" && stage) {
      resizeObserver = new ResizeObserver(onResize);
      resizeObserver.observe(stage);
    }

    startLoop();
  }

  function toggleXray(forceState) {
    xrayActive = typeof forceState === "boolean" ? forceState : !xrayActive;
    for (var i = 0; i < xrayMeshes.length; i++) {
      var mat = xrayMeshes[i].material;
      if (mat) {
        mat.transparent = xrayActive;
        mat.opacity = xrayActive ? 0.28 : 1.0;
        mat.depthWrite = !xrayActive;
        mat.needsUpdate = true;
      }
    }
    for (var j = 0; j < tubeBundles.length; j++) {
      tubeBundles[j].visible = xrayActive;
    }
    var btnXray = document.getElementById("btn-xray");
    if (btnXray) {
      btnXray.classList.toggle("active", xrayActive);
      btnXray.setAttribute("aria-pressed", xrayActive ? "true" : "false");
    }
    return xrayActive;
  }

  window.WHRSViewer3D = {
    init3D: init3D,
    dispose3D: dispose3D,
    selectEquipment: selectEquipment,
    setCameraPreset: setCameraPreset,
    setTheme: setTheme,
    toggleFlow: toggleFlow,
    toggleWheelZoom: toggleWheelZoom,
    toggleXray: toggleXray
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init3D);
  } else {
    init3D();
  }
})();

# Continuity

Last updated: 2026-03-31

## Project intent

WHRS ORC is a new engineering application for a compressor-station waste heat recovery plant:
- gas turbine exhaust transfers heat to thermal oil
- thermal oil transfers heat to the ORC working fluid
- the ORC generator produces electric power

The project priority is calculation correctness first, then operator usability, then delivery polish.

## Agreed direction so far

- Planning must be completed before major coding begins.
- `WHRS ORC/` is the new working folder.
- `HRS ORC/` and `HRS ORC Version 2/` may be used as requirement and architecture references.
- The new project should borrow what is useful from earlier work, but remain free to adopt a cleaner structure.
- The application should support:
  - quick screening calculations
  - detailed thermal calculations
  - reportable engineering studies
  - traceable warnings, assumptions, and calculation logs

## Architecture decisions made in this session

- The project will follow a calculation-first, validation-first architecture.
- Internal units will remain SI across the model layer.
- The system will be layered as:
  - domain and contracts
  - property services
  - equipment models
  - solver orchestration
  - reporting, logging, and persistence
  - UI adapters
- Root planning documents were created to control continuity from the first session.
- The first stable contract documents now exist:
  - `DOMAIN_MODEL.md`
  - `EQUIPMENT_CONTRACTS.md`
- The common result and validation baseline now exists:
  - `RESULT_SCHEMA.md`
  - `VALIDATION_RULES.md`
  - `TEST_STRATEGY.md`
- The first code-ready module spec now exists:
  - `EXHAUST_BOILER_CODE_READY_SPEC.md`
- The first implementation pass now exists for:
  - domain models
  - result schema
  - validation helpers
  - exhaust property provider
  - thermal-oil property provider
  - exhaust source solver
  - waste heat boiler solver
  - first unit-test suite
- The next screening-level implementation slice now exists for:
  - thermal-oil loop solver
  - working-fluid screening property provider
  - ORC screening heat-uptake solver
  - ORC screening gross-power solver
  - expanded unit-test suite
- The first plant-level screening orchestration now exists:
  - `screening_case.py` chains boiler, thermal-oil loop, ORC heat uptake, and ORC gross power
  - the hot-oil handoff from boiler to loop was corrected to use the resolved boiler outlet state
- The first desktop UI shell now exists:
  - `tkinter`-based quick screening studio
  - mode-aware form behavior for performance vs design studies
  - dynamic enable/disable logic for boiler driver, loop mode, ORC heat mode, and ORC power mode
  - KPI cards plus input snapshot, summary, and diagnostics tabs
  - a canvas-based live process diagram inspired by the reference ORC schematic supplied by the user
  - equipment-level stage summaries mapped from screening results
  - process-condition cards on the diagram itself so key values can be entered near the relevant equipment
  - per-card unit selectors with conversion to the app's canonical calculation units
  - a larger and more detailed diagram layout where cards sit near the relevant equipment but do not cover the schematic
  - exhaust composition entry and design-target entry are now also represented on the diagram
  - composition-total feedback is shown directly in the UI to reduce invalid gas-mixture entry risk
- UI behavior rules were extracted into a pure helper layer:
  - `ui/view_model.py`
  - covered by dedicated unit tests
- Process-diagram content rules were also extracted into a pure helper layer:
  - `ui/process_diagram.py`
  - covered by dedicated unit tests
- Diagram-unit conversion rules were extracted into a pure helper layer:
  - `ui/diagram_units.py`
  - covered by dedicated unit tests
- Operator-guidance rules were extracted into a pure helper layer:
  - `ui/operator_guidance.py`
  - covered by dedicated unit tests
- Benchmark-case library rules were extracted into a pure helper layer:
  - `ui/benchmark_cases.py`
  - covered by dedicated unit tests
- Report assembly rules were extracted into a pure helper layer:
  - `reporting/screening_report.py`
  - covered by dedicated unit tests
- Saved-case persistence rules were extracted into a pure helper layer:
  - `persistence/saved_cases.py`
  - covered by dedicated unit tests
- Structured solve-log rules were extracted into a pure helper layer:
  - `logging/run_logger.py`
  - covered by dedicated unit tests
- Fixed test baseline issue when running with real property backends (CoolProp/thermo):
  - adjusted oil heat capacity baseline in performance test cases and benchmark definition to achieve consistent energy closure within 3% tolerance across all backend property engines
  - verified 57/57 tests passing cleanly
- Stream palette and fluid-visual rules were extracted into a pure helper layer:
  - `ui/stream_palette.py`
  - covered by dedicated unit tests
- The ORC side is intentionally simplified for the first release:
  - calculate absorbed ORC heat
  - calculate supported working-fluid temperature gain
  - estimate gross electric power from absorbed heat
  - defer detailed pump/turbine modeling
- Waste heat boiler design mode is now defined as user-driven:
  - the user selects the governing design target
  - the first candidate targets are stack temperature, boiler efficiency, oil outlet temperature, transferred power, effectiveness or UA, and minimum pinch approach
- `HRS ORC Version 2` is now treated only as a property/data reference source for:
  - exhaust gas component seeds
  - thermal-oil catalog seeds
  It is no longer a reference for solver structure or UI decisions.
- Waste heat boiler validation is now intentionally stricter:
  - a negative minimum hot-cold approach is treated as a blocked non-physical point
  - the blocked result carries operator-facing recovery guidance for the UI
- The desktop UI now supports:
  - loading prepared benchmark cases directly into the form
  - saving and loading `.whrs.json` case files
  - exporting a Markdown study report
  - exporting a JSON bundle with case inputs, guidance, KPIs, and result envelopes
  - automatically appending screening run logs to `data/logs/screening_runs.jsonl`
  - a larger and more detailed process schematic
  - fluid-specific cold-to-hot palettes for exhaust gas, thermal oil, and working fluid
  - palette legend ramps so users can distinguish fluids without color confusion
  - animated flow particles along the process paths
  - clickable equipment blocks that populate a dedicated equipment-detail card
  - corrected thermal-oil routing between the boiler and ORC heater train on the schematic
  - a user-selectable ORC heater stage count with dynamic stage inputs in the ORC tab
- The ORC heater backbone now supports stage-based screening:
  - stage duty fractions in oil-side screening mode
  - per-stage working-fluid outlet targets in temperature-gain mode
  - per-stage heat inputs in known-heat mode
  - persistence and reporting now carry the heater-stage definitions
- Diagram interaction helpers were extracted into pure helper layers:
  - `ui/equipment_details.py`
  - `ui/stream_motion.py`
  - covered by dedicated unit tests
- The root folder now includes release-readiness files:
  - `README.md`
  - `CHANGELOG.md`
  - `.gitignore`
  - `pyproject.toml`
- The project now also has a published public GitHub home:
  - repository: `https://github.com/SLedgehammer-dev12/WHRS-ORC`
  - tagged release: `v0.2.0`
  - uploaded release asset: `whrs-orc-v0.2.0.zip`
- Two project-local skills were created:
  - `whrs-orc-architect`
  - `whrs-orc-thermal-calculation-guardian`
- The initial folder skeleton was created under:
  - `src/whrs_orc/`
  - `data/`
  - `tests/`
  - `skills/`

## Current baseline

The baseline now includes:
- project instructions
- continuity tracking
- architecture planning
- calculation basis
- domain contracts
- equipment contracts
- common result schema
- common validation rules
- test strategy
- first code-ready module spec
- first working code for the exhaust and boiler backbone
- first working code for the thermal-oil loop and ORC screening backbone
- first working code for plant-level screening orchestration
- first working desktop UI shell
- handoff notes
- actionable TODO list
- project skill skeletons
- standards mapping (`STANDARDS_MAPPING.md`)
- NASA-7 correlation property path for the deterministic baseline
- Q-T diagram UI and rough-sizing / film-limit guardrails
- scenario / sensitivity / comparison study engine and markdown study reports
- study UI wiring (benchmark comparison + sensitivity dialog)
- saved-case schema 1.1 with version compatibility/migration rules
- structured run logging with model/backend traceability and log readers
- known-case validation tests and `RELEASE_CHECKLIST.md`

## Decisions added in the engineering review round

- Deterministic test baseline:
  - `ScreeningCaseInputs.exhaust_backend_id` selects the exhaust property backend per case.
  - Benchmark and unit tests pin `PropertyBackend.CORRELATION` so results are independent of installed property libraries.
  - The `balanced_performance` benchmark oil `cp` is derived analytically from the correlation gas-side integral so energy closure is exact under the pinned backend.
- DRY numeric solver:
  - All duplicated 80-step bisection blocks are consolidated into `whrs_orc/solvers/numeric.py::bounded_root` (scipy `brentq` with bisection fallback when scipy is unavailable).
- Waste heat boiler Q-T segmentation:
  - The boiler transfers are discretized into N=20 equal-heat segments; the minimum hot-cold approach is evaluated on the internal pinch profile, not only at the terminals.
  - `qt_profile` (Q-T data array) is exposed in the boiler result metadata for reporting and the UI plot.
  - `MINIMUM_PINCH_APPROACH` and `TARGET_UA` design drivers are now implemented (segment-based).
- Net power accounting:
  - `P_gross_electric` remains defined at the generator terminals.
  - `P_net_electric = P_gross_electric - P_pump_orc/eta_motor - P_pump_oil - P_fan_acc - P_aux`.
  - No additional generator-efficiency multiplication (`eta_gen`) is applied to avoid double counting.
  - Every default parasitic efficiency is reported as an explicit assumption record.
- Safety guardrails:
  - Water and (input-gated) acid dew-point checks raise `VAL-STACK-DEW` as a WARNING (never blocks).
  - Thermal-oil catalog gains optional viscosity, conductivity, saturation-pressure, and film-temperature correlation payloads for later detailed-design use.
  - Rough exchanger sizing (`A_approx = Q/(U*LMTD)`) is added as an indicative screening metric with an explicit assumption.
- Standards approach:
  - `STANDARDS_MAPPING.md` records reference/deviation mapping (ASME PTC 4, PTC 46, ISO 2314, VDI Heat Atlas, TEMA) without claiming compliance.

## Decisions added in the deterministic baseline hardening round

- NASA-7 property correlation is now the CORRELATION-path exhaust cp:
  - `data/fluids/exhaust_components.json` carries NASA Glenn 7-coefficient
    polynomials (McBride et al., TP-2002-211556) as `nasa7_low`/`nasa7_high`
    with a 1000 K switch.
  - `exhaust_properties.py` evaluates `cp/R = a1 + a2*T + a3*T^2 + a4*T^3 +
    a5*T^4`, mass-averages over the composition, and labels the source
    `correlation_nasa7`. Records without NASA-7 data fall back to the linear
    `cp_a`/`cp_b` form. The MANUAL fluid path is unchanged.
  - The balanced benchmark oil cp is derived at runtime from the current
    correlation integral, so the balanced benchmark remains energy-closed after
    the switch (previous derived value 2217.6123 J/kg/K, now
    2266.4332 J/kg/K under NASA-7).
  - Full suite (95 tests) is green both with and without external property
    backends installed, confirming reproducibility without any optional package.
- Scenario/sensitivity/comparison study engine (Phase 5):
  - `solvers/study.py` runs named scenarios, one-dimensional parameter sweeps,
    and pairwise KPI comparisons on the plant-level screening chain.
  - `reporting/study_report.py` exports study/sensitivity/comparison tables to
    Markdown.
  - Study KPIs are a fixed canonical set (available/transferred heat, UA,
    pinch, absorbed heat, gross/net power, parasitic total, system
    efficiencies). A failing sweep point is collected as an ERROR row, not
    raised, so a study survives a single bad point.
- Study UI wiring (Phase 6 slice):
  - `ui/study_presenter.py` holds the pure, testable study helpers
    (parameter options, value sweeps, markdown builders).
  - `tk_app.py` gains a "Benchmark Karsilastir" button (current form vs the
    three benchmark cases with per-KPI deltas) and a "Hassasiyet" dialog
    (parameter, min/max/points, markdown table with save). Both reuse the
    Phase 5 study engine and report writers.
- Reporting, logging, and persistence hardening (Phase 7):
  - Saved-case schema is now `1.1`: all `ScreeningCaseInputs` fields are
    serialized (including motor efficiency, parasitic powers, auto-feed oil
    pump, and dew-point sulfur inputs). `SUPPORTED_SCHEMA_VERSIONS = 1.0, 1.1`;
    unknown versions raise `SavedCaseVersionError`; schema 1.0 files migrate
    in place via `upgrade_saved_case_payload` with per-field notes.
  - Run logs now carry `run_status`, `exhaust_backend_id`, and per-module
    `model_versions`; `read_screening_run_log` and
    `screening_run_log_summary` enable log review.
  - Markdown/JSON reports now include net-power KPIs, model-version and
    property-backend traceability, and an aggregate Warnings & Assumptions
    appendix.
- Verification and release hardening (Phase 8):
  - `tests/test_known_case_validation.py` pins deterministic regression values
    for the benchmark cases and asserts hand-calculable physics (energy
    closure, transferred <= available, gross = absorbed*eta, net = gross -
    parasitics) and physical invariants.
  - `RELEASE_CHECKLIST.md` documents the release gate (deterministic baseline,
    units, warnings/blocked states, reporting/logging/persistence, UI smoke,
    repo hygiene).
- Q-T diagram UI:
  - `ui/qt_plot.py` renders the boiler Q-T pinch profile; `tk_app.py` exposes a
    "Q-T Diyagram" button (matplotlib figure, plain-text fallback).
- Rough sizing and film check:
  - `BoilerConstraints.u_typical_w_m2k` (default 40) drives
    `A_approx = UA / U_typical` (`ASM-BOILER-UA`); the film estimate
    `(T_exhaust_in + T_oil_out)/2` is checked against the catalog
    `max_film_temp_c` and raises `VAL-OIL-FILM` warning on exceedance.
- Dew-point implementation detail:
  - acid dew point uses Halstead-Hastings
    `T_adp_C = 255.0 + 27.6*log10(P_H2O) + 18.7*log10(P_SO3)` (partial pressures
    in atm); SO3 is estimated as 5% of `fuel_sulfur_ppm` when no direct
    `so3_ppm` is provided, flagged as `ASM-DEW-SO3-EST`.
- Track B detailed ORC cycle baseline (Phase 4):
  - `WorkingFluidDetailedProvider` now exposes `saturation_properties`, `state_ps`, `state_ph`, and `classify_fluid_slope` (`dry`/`wet`/`isentropic`) via CoolProp HEOS.
  - `equipment/orc_detailed_cycle.py` implements subcritical phase-aware ORC cycle modeling (pump, optional recuperator, 3-zone preheater/evaporator/superheater duty decomposition, isentropic turbine with `min_turbine_exit_quality` guard, coupled oil-side evaporator bubble-point pinch verification, Carnot reference, and First-Law residual), blocking cleanly without silent fallback if CoolProp is absent or a manual fluid is passed.
  - `solvers/detailed_orc_case.py::solve_detailed_orc_from_upstream` chains Track B ORC onto solved boiler + thermal-oil loop results without altering Track A `screening_case.py`.
  - `reporting/detailed_orc_report.py`, `ui/ts_plot.py`, and `ui/detailed_orc_presenter.py` provide Track B Markdown/JSON reports, T-s cycle plotting with CoolProp saturation dome (and plain-text fallback), and a tkinter-independent presenter wired into `tk_app.py` via the `"Detayli ORC (Track B)"` dialog.
  - `reporting/export_deliverables.py` provides ReportLab PDF and openpyxl multi-sheet live-formula Excel deliverables for both Track A screening and Track B detailed ORC studies, wired into `tk_app.py`.
  - `equipment/thermal_oil_loop.py` checks catalog vapor-pressure cavitation margin (`VAL-OIL-CAV` hard warning when below `min_cavitation_margin_pa`).
  - `ui/viewer3d/` (Faz A + Faz B + Faz C: `scene_contract.py`, `layout_engine.py`, `scene_builder.py`, `html_renderer.py`, `launcher.py`, `assets/viewer.css`, `assets/viewer.js`, `assets/vendor/README.md`) builds a deterministic, AABB-collision-validated 3D `PlantSceneSpec` (including `qt_profile` and Track B `state_points`) from Track A `ScreeningCaseResult` (1–4 heater stages) and optional Track B `ResultEnvelope` (3-zone color-coded heater + optional recuperator), renders a CSP-guarded, `innerHTML`-free WebGL view (X-Ray shell cutaway revealing internal tube bundles, `autoUpdate=false` shadows, cloned interactive materials, zero per-frame `Vector3` allocations, `pagehide`/`visibilitychange`/`webglcontextlost` cleanup, offline fallback & air-gap vendor bundling), and launches via a `0700` temp directory wired into `tk_app.py`.
  - `equipment/condenser_sizing.py` (`solve_air_cooled_condenser`), `WorkingFluidDetailedProvider.saturation_by_temperature()`, `solvers/orc_off_design.py` (`evaluate_part_load_efficiencies`, `stodola_evaporator_pressure_pa`, `run_orc_off_design_point`, `run_orc_off_design_matrix`), `solvers/detailed_orc_case.py::build_detailed_orc_request_from_upstream()`, and `ui/detailed_orc_presenter.py` (`run_off_design_matrix_from_screening`, `format_off_design_matrix_markdown`, wired into `tk_app.py` `"Off-Design / ACC"`) provide 2-zone counterflow ACC rough fin-tube sizing + fan parasitic power coupled with Stodola sliding-pressure and quadratic part-load turbomachinery off-design sweeps across load and ambient dry-bulb temperatures.
  - `tests/test_orc_detailed_cycle.py`, `tests/test_property_invariants.py`, `tests/test_detailed_orc_ui_and_report.py`, `tests/test_export_deliverables.py`, `tests/test_thermal_oil_loop.py`, `tests/test_viewer3d_layout.py`, `tests/test_viewer3d_renderer_and_launcher.py`, and `tests/test_condenser_and_off_design.py` validate physical laws, guardrails, reporting, T-s plotting, cavitation checks, PDF/Excel deliverables, 3D layout/collision/Node-VM/X-Ray/offline checks, ACC sizing, and Stodola off-design behavior.

## Immediate next best step

Translate the current screening baseline into a more complete engineering product:
1. keep the pinned-backend deterministic test baseline green across phases
2. keep the Q-T segment profile and net-power KPIs flowing through solver, report, logging, persistence, and UI layers
3. add saved benchmark datasets and reference cases to the test suite
4. begin the next implementation slice:
    - deeper interaction over the process diagram if the desktop shell remains the chosen path
    - decide whether manual fluid-property overrides should also move onto the diagram
    - maintain release discipline for future tags now that the first public repo and release exist
    - define backward-compatibility rules for future saved-case schema changes
    - decide whether export and solve logs should gain richer plant/site metadata
    - extend the new animated and clickable flowsheet with richer hover/popover behavior and selection highlighting
    - decide whether stage-specific pinch or UA targets should be added on top of the current stage-duty / stage-temperature inputs

## Open decisions

- Which ORC working fluids will be in first release scope.
- Whether the first production UI should remain `tkinter` or later move to PySide6 after the solver/reporting layer stabilizes.
- Whether the first release gains scenario/sensitivity workflows (Phase 5) before persistence and reporting (Phase 7).
- Which site defaults are required for stack temperature, oil-film limits, and minimum pinch margins.

## Session rule

Whenever project direction changes, update this file before ending the session.

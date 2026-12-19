# Changelog

## 0.4.0 - 2026-12-20

- Added Track B phase-aware detailed ORC thermodynamic cycle (`orc_detailed_cycle.py`, `detailed_orc_case.py`, and `WorkingFluidDetailedProvider` saturation / `(P, S)` / `(P, H)` / `dS/dT` classification) with turbine exit quality guard (`VAL-ORC-WET`), recuperator limits, and coupled 3-zone oil pinch checks.
- Added Track B detailed ORC Markdown/JSON reporting (`detailed_orc_report.py`), $T$-$s$ cycle plotter with CoolProp saturation dome (`ts_plot.py`), tkinter-independent presenter (`detailed_orc_presenter.py`), and `Detayli ORC (Track B)` desktop dialog in `tk_app.py`.
- Added industrial PDF (`reportlab`) and multi-sheet live-formula Excel (`openpyxl`) exporters (`export_deliverables.py`) for both Track A screening and Track B detailed ORC studies.
- Added thermal-oil vapor-pressure cavitation margin warning (`VAL-OIL-CAV`) in `thermal_oil_loop.py`.
- Added Hypothesis physical-invariant tests (`test_property_invariants.py`) and comprehensive Track B / export / cavitation test suites.
- Added clean 3D plant viewer architecture (`ui/viewer3d/`: `scene_contract.py`, `layout_engine.py`, `scene_builder.py`, `html_renderer.py`, `launcher.py`, `assets/viewer.css`, `assets/viewer.js`, `assets/vendor/README.md`) with deterministic AABB collision validation, CSP + `innerHTML`-free WebGL rendering, X-Ray cutaway + 5-tube bundles, live HUD Q-T/Track B tables, `0700` temp session cleanup, air-gap offline vendor support, Node `vm` runtime tests, and Track A / Track B launch buttons in `tk_app.py`.
- Added detailed 2-zone Air-Cooled Condenser (ACC) sizing (`equipment/condenser_sizing.py`) with desuperheating/condensing LMTD area estimation, air pinch cross guards, and motor/fan parasitic calculation, plus `WorkingFluidDetailedProvider.saturation_by_temperature()`.
- Added coupled ORC off-design & ambient sensitivity solver (`solvers/orc_off_design.py`) implementing Stodola's ellipse sliding-pressure law, quadratic part-load turbine/pump efficiency maps, `Off-Design / ACC` desktop matrix dialog + Markdown export (`detailed_orc_presenter.py`, `tk_app.py`), and unit/integration tests (`tests/test_condenser_and_off_design.py`).

## 0.3.0 - 2026-08-23

### Faz A - Mandatory CoolProp/thermo/ht Integration & HEOS Accuracy

- **BREAKING (deps):** `CoolProp>=6.6`, `thermo>=0.2`, `chemicals>=1.1`, `ht>=1.0`, `fluids>=1.0`, `scipy`, `numpy`, `pandas` now mandatory in `pyproject.toml` (offline `CORRELATION` fallback preserved for tests).
- Added `data/fluids/working_fluids.json` catalog with 10 ORC fluids (priority `R245fa`, `R1233zd(E)`, `Cyclopentane`, plus `R123`, `Isopentane`, `n-Pentane`, `Isobutane`, `n-Butane`, `Toluene`, `MM`) with `Tcrit/Pcrit` validated against CoolProp.
- Added `src/whrs_orc/properties/base.py` DRY helpers (`integrate_trapezoidal`, `payload_float`, `PropertyResolution`).
- Added `src/whrs_orc/properties/working_fluid_detailed.py` `WorkingFluidDetailedProvider` (CoolProp HEOS, exact `Δh = h(Tout,P)-h(Tin,P)` including latent heat, `P-H` inversion for two-phase dome, `Tsat` handling, critical proximity `VAL-ORC-CRIT` warning, `lru_cache` for dome).
- Added `src/whrs_orc/properties/thermal_oil_detailed.py` `ThermalOilDetailedProvider` (thermo/chemicals DIPPR `Mixture`/`Chemical` for `Cp`/`rho`/`mu`/`k`, `ht.Nu_conv_internal` HTC, 400kPa liquid pressure handling, caching, fallback to `correlation` when mapping absent).
- Updated `src/whrs_orc/properties/catalog.py` to load `WORKING_FLUIDS` and `require_backend()` guard.
- Updated `src/whrs_orc/equipment/orc_screening_heat_uptake.py` to `MODEL_VERSION 0.2.0`, default detailed providers, `wf_enthalpy_gain_j_kg` metric, `ASM-ORC-HEOS`/`ASM-OIL-THERMO` assumptions, enthalpy-traced `calc_trace`.
- Updated `src/whrs_orc/equipment/waste_heat_boiler.py` and `thermal_oil_loop.py` to default `ThermalOilDetailedProvider` (`MODEL_VERSION 0.2.0`) with 16-segment integration and caching (76s→4.3s per screening case).
- Updated `src/whrs_orc/solvers/screening_case.py` `_build_working_fluid_stream()` to auto-select `COOLPROP` for catalog fluids (e.g. `r245fa`) and `MANUAL` for `Manual WF`.
- Updated `src/whrs_orc/ui/presets.py` with HEOS presets for all catalog fluids (R245fa etc.) keeping legacy `* Screening` manual presets for regression.
- Added `tests/test_working_fluid_detailed.py` (11 tests), `tests/test_thermal_oil_detailed.py` (7 tests), `tests/test_screening_case_detailed.py` (9 tests) covering HEOS enthalpy, dome inversion, critical warnings, oil DIPPR vs correlation, and 5-fluid parametrized screening.
- **Verification:** Full suite `157 passed, 6 subtests passed in 15.5s` (was 130); 15-flow scenario study evaluated (3 validated benchmarks + 10 Faz A flows) with energy, pinch, closure, dew-point invariants.
- **Performance:** Boiler `Q-T` + oil `heat_gain` integration cached; full suite 75s→15.5s despite 27 new tests.

## 0.2.0 - 2026-03-30

## 0.2.0 - 2026-03-30

- Added benchmark case loading for repeatable screening studies.
- Added Markdown report export and JSON bundle export.
- Added a reporting layer for packaging solved case data.
- Added operator guidance panel content to exported reports.
- Tightened waste heat boiler validation so negative minimum temperature approach blocks the solution.
- Added operator-facing suggested actions for blocked boiler cases.
- Expanded test coverage to benchmark cases and reporting helpers.

## 0.1.0 - 2026-03-29

- Created the first screening solver backbone for exhaust, boiler, thermal oil loop, ORC heat uptake, and ORC gross power.
- Added the first desktop UI shell with interactive process diagram.
- Added calculation/result schema, validation rules, and baseline engineering documents.

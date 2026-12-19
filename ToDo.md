# ToDo

## Priority 1 - lock the engineering basis

- [x] Create `DOMAIN_MODEL.md`.
- [x] Create `EQUIPMENT_CONTRACTS.md`.
- [x] Define `RESULT_SCHEMA.md`.
- [x] Define `VALIDATION_RULES.md`.
- [x] Define `TEST_STRATEGY.md`.
- [x] Freeze KPI definitions and naming for gross vs net power.
- [x] Define minimum validation rules for pinch, stack temperature, closure error, and oil limits.
- [x] Decide first-release property backend matrix.

## Priority 2 - prepare data and references

- [x] Build a fluid-data inventory from `HRS ORC/` and `HRS ORC Version 2/`.
- [x] Define thermal-oil catalog format and source traceability fields.
- [x] Define exhaust-gas composition presets and manual-entry rules.
- [x] Collect at least 3 benchmark study cases for regression testing.

## Priority 3 - prepare implementation contracts

- [x] Define result schema with values, warnings, assumptions, calc_trace, and blocked state.
- [x] Create `EXHAUST_BOILER_CODE_READY_SPEC.md`.
- [x] Define the first equipment modules:
  - [x] exhaust source
  - [x] waste heat boiler
  - [x] thermal-oil loop
  - [x] ORC screening heat/power block
- [x] Add plant-level screening orchestration.
- [x] Define logging schema and report metadata fields.
- [x] Decide persistence model for saved cases.

## Priority 4 - prepare product experience

- [x] Sketch quick screening UX.
- [x] Sketch detailed flowsheet UX.
- [x] Decide whether the live process diagram should evolve into an interactive detailed flowsheet.
- [ ] Decide which remaining non-visual inputs should also move onto the process diagram:
  - [ ] fluid property override fields
  - [ ] ORC heater stage inputs
- [x] Define report sections and export priorities.
- [x] Decide the first application shell.
- [x] Add blocked-state surfacing and operator guidance in the UI shell.
- [x] Add benchmark/preset case loading in the UI shell.
- [x] Add report/export actions in the UI shell.
- [x] Add animated flow direction and click-to-inspect equipment details to the process diagram.
- [x] Add a user-selectable multi-stage ORC heater train skeleton.

## Priority 5 - Track B and release hardening

- [x] Implement phase-aware subcritical detailed ORC thermodynamic cycle (`orc_detailed_cycle.py`).
- [x] Add $T$-$s$ cycle diagram with saturation dome (`ts_plot.py`) and desktop dialog (`tk_app.py`).
- [x] Add industrial ReportLab PDF and live-formula openpyxl Excel exporters (`export_deliverables.py`).
- [x] Add Hypothesis physical-invariant tests (`test_property_invariants.py`).
- [x] Add off-design turbomachinery maps and detailed condenser sizing.
- [ ] Evaluate PySide6 / web UI migration after Track B stabilization.
- [ ] Cut next tagged release after final review.

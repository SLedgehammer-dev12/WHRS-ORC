# WHRS ORC

WHRS ORC is a calculation-first engineering application for screening a gas-turbine waste-heat recovery system:

- gas turbine exhaust
- waste heat boiler / thermal-oil heater
- thermal-oil transport loop
- ORC screening heat uptake
- ORC screening gross electric power

The current release focuses on trustworthy thermal balances, blocked-state handling for non-physical cases, and an operator-friendly desktop UI.

## Current scope

- **Track A screening:**
  - Exhaust-gas composition entry with NASA-7 / real-fluid mixture support and water/acid dew-point warning (`VAL-STACK-DEW`)
  - Waste heat boiler performance and 5 user-driven design modes (`MINIMUM_STACK_TEMPERATURE`, `TARGET_BOILER_EFFICIENCY`, `TARGET_OIL_OUTLET_TEMPERATURE`, `MINIMUM_PINCH_APPROACH`, `TARGET_UA`)
  - N=20 segmented Q-T profile with PCHIP pinch detection, rough U/A sizing, and oil film limit checks (`VAL-OIL-FILM`)
  - Thermal-oil transport loop with vapor-pressure cavitation margin check (`VAL-OIL-CAV`)
  - Multi-stage ORC heater train and gross/net electric power with explicit parasitic accounting
- **Track B detailed ORC cycle:**
  - Subcritical phase-aware CoolProp HEOS solver (`orc_detailed_cycle.py`, `detailed_orc_case.py`)
  - Pump and turbine isentropic modeling, optional recuperator, 3-zone heater pinch verification, `dS/dT` fluid classification (`dry` / `isentropic` / `wet`), and turbine exit quality guard (`VAL-ORC-WET`)
  - Interactive `Detayli ORC (Track B)` desktop dialog with T-s cycle diagram and CoolProp saturation dome
- **Deliverables, analysis, and persistence:**
  - Scenario, sensitivity, and benchmark comparison studies (`solvers/study.py`)
  - Interactive process diagram with unit-aware cards, cold-to-hot palettes, animated flows, and click-to-inspect equipment details
  - Clean 3D plant viewer (`ui/viewer3d/`) for both Track A screening and Track B detailed ORC (nozzle-anchored orthogonal piping, AABB collision validation, CSP + `innerHTML`-free WebGL renderer, `0700` session launcher)
  - Q-T and T-s diagrams (`matplotlib` with plain-text fallbacks)
  - Markdown, JSON, ReportLab PDF, and live-formula openpyxl Excel exports
  - Saved-case load/save with `.whrs.json` schema 1.1 (with 1.0 migration) and JSONL run logging

## Run the app

```bash
python3 app.py
```

## Run the tests

```bash
PYTHONPATH=src python3 -m pytest -q
```

Pure standard-library core tests can also be run via `unittest` without optional property or reporting packages.

## Project structure

```text
WHRS ORC/
  app.py
  src/whrs_orc/
  tests/
  data/
  skills/
  README.md
  CHANGELOG.md
```

## Engineering direction

- Calculation correctness first
- Explicit warnings, assumptions, and blocked states
- Quick screening before detailed ORC turbomachinery
- `HRS ORC Version 2` is used only as a property/data reference source where needed

## Current version

- `0.3.0`

# Release Checklist

Checklist to run before tagging a release of the WHRS ORC screening application. It is a verification gate, not a substitute for engineering review.

## 1. Deterministic baseline

- [ ] Full suite passes: `PYTHONPATH=src python3 -m pytest -q`
- [ ] Determinism check passes: the full suite also passes with all external
      property backends disabled (`cantera`, `coolprop`, `thermo`, `chemicals`).
- [ ] Benchmark regression pins are green (`tests/test_known_case_validation.py`).

## 2. Units and physical validation

- [ ] Internal SI units throughout (K, Pa, W, kg/s, J/kg/K, W/K, m2).
- [ ] Known-case physics invariants pass (energy closure, transferred <= available,
      positive approach, net <= gross with parasitics).
- [ ] No silent property fallback: every fallback surfaces as an assumption/warning.

## 3. Warnings, assumptions, and blocked states

- [ ] Every important calculation exposes values + warnings + assumptions + calc_trace.
- [ ] Blocked states carry a code, reason, source, and suggested action.
- [ ] Dew-point check raises `VAL-STACK-DEW` as WARNING (never blocks).
- [ ] Oil film temperature `VAL-OIL-FILM` and closure warnings surface in UI and report.

## 4. Reporting and logging

- [ ] Markdown screening report exports (Study Definition, Model Versions, KPIs,
      Operator Guidance, Module Results, Warnings & Assumptions Appendix).
- [ ] JSON bundle export is JSON-serializable and includes net-power KPIs.
- [ ] Screening run log writes a JSONL record with run status, backend, and model versions.
- [ ] Study/sensitivity/comparison markdown exports work.

## 5. Persistence

- [ ] Save/load `.whrs.json` round-trips all `ScreeningCaseInputs` fields
      (including net-power and dew-point inputs).
- [ ] Schema-version guard: unknown versions raise `SavedCaseVersionError`.
- [ ] Schema 1.0 files migrate to 1.1 without data loss.

## 6. UI smoke

- [ ] `PYTHONPATH=src python3 -c "import whrs_orc.ui.tk_app"` imports cleanly.
- [ ] Quick screening solve populates the diagram, KPI cards, and guidance.
- [ ] Q-T diagram, benchmark comparison, and sensitivity dialog open.

## 7. Release metadata

- [ ] `__version__` bumped.
- [ ] `CHANGELOG.md` updated with the release's user-visible changes.
- [ ] `SESSION_HANDOFF.md` records the session's tests run and next steps.
- [ ] `STANDARDS_MAPPING.md` reflects any new calculation path.

## 8. Repo hygiene

- [ ] Only intended files staged; no secrets or local paths committed.
- [ ] Tag created and (if releasing) pushed with a source bundle asset.

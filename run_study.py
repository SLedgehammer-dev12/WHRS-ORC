from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.reporting.study_report import study_to_markdown
from whrs_orc.solvers.study import STUDY_KPI_KEYS, run_scenarios
from whrs_orc.ui.study_presenter import build_demo_study_definitions

STUDIES_DIR = PROJECT_ROOT / "data" / "studies"


def main() -> int:
    definitions = build_demo_study_definitions()
    study = run_scenarios(definitions)

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    STUDIES_DIR.mkdir(parents=True, exist_ok=True)
    md_path = STUDIES_DIR / f"study_{timestamp}.md"
    json_path = STUDIES_DIR / f"study_{timestamp}.json"

    markdown = study_to_markdown(study)
    md_path.write_text(markdown, encoding="utf-8")

    payload = _study_payload(study)
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Scenarios run: {len(study.runs)}")
    print(f"Status summary: {study.status_summary()}")
    print(f"Markdown report: {md_path}")
    print(f"JSON report: {json_path}")
    print()
    _print_summary_table(study)
    return 0


def _study_payload(study) -> dict[str, object]:
    return {
        "scenario_count": len(study.runs),
        "status_summary": study.status_summary(),
        "runs": [
            {
                "name": run.name,
                "status": run.status,
                "error": run.error,
                "kpis": {key: run.kpi(key) for key in (kpi.key for kpi in STUDY_KPI_KEYS)},
            }
            for run in study.runs
        ],
    }


def _print_summary_table(study) -> None:
    header = ["Scenario", "Status", "q_avail[kW]", "q_trf[kW]", "gross[kW]", "net[kW]", "eta_net[%]"]
    print("| " + " | ".join(header) + " |")
    print("| " + " | ".join(["---"] * len(header)) + " |")
    for run in study.runs:
        row = [
            run.name,
            run.status,
            _fmt_kw(run.kpi("q_exhaust_available_w")),
            _fmt_kw(run.kpi("q_boiler_transferred_w")),
            _fmt_kw(run.kpi("gross_electric_power_w")),
            _fmt_kw(run.kpi("net_electric_power_w")),
            _fmt_pct(run.kpi("eta_system_net")),
        ]
        print("| " + " | ".join(row) + " |")


def _fmt_kw(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value / 1000.0:,.1f}"


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{100.0 * value:.2f}"


if __name__ == "__main__":
    raise SystemExit(main())
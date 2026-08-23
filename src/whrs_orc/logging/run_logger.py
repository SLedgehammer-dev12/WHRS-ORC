from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path

from whrs_orc import __version__
from whrs_orc.reporting.screening_report import build_screening_report_payload
from whrs_orc.solvers.screening_case import ScreeningCaseInputs, ScreeningCaseResult


def build_screening_run_log_record(
    case: ScreeningCaseInputs,
    result: ScreeningCaseResult,
    *,
    event_type: str = "screening_case_solved",
    logged_at_utc: datetime | None = None,
) -> dict[str, object]:
    timestamp = logged_at_utc or datetime.now(UTC)
    payload = build_screening_report_payload(case, result, generated_at_utc=timestamp)
    envelopes = {
        "boiler": result.boiler_result,
        "oil_loop": result.loop_result,
        "orc_heat": result.orc_heat_result,
        "orc_power": result.orc_power_result,
    }
    statuses = {
        label: str(envelope.status) if envelope is not None else None for label, envelope in envelopes.items()
    }
    model_versions = {
        label: {"model_name": envelope.model_name, "model_version": envelope.model_version}
        for label, envelope in envelopes.items()
        if envelope is not None
    }
    blocked = any(envelope is not None and envelope.blocked_state.blocked for envelope in envelopes.values())
    warning_count = sum(len(envelope.warnings) for envelope in envelopes.values() if envelope is not None)
    run_status = "blocked" if blocked else ("warning" if warning_count > 0 else "success")
    return {
        "schema_version": "1.0",
        "event_type": event_type,
        "logged_at_utc": timestamp.isoformat(),
        "app_version": __version__,
        "case_name": case.case_name,
        "run_status": run_status,
        "blocked": blocked,
        "warning_count": warning_count,
        "exhaust_backend_id": str(case.exhaust_backend_id.value),
        "statuses": statuses,
        "model_versions": model_versions,
        "kpis": payload["kpis"],
        "operator_guidance": payload["operator_guidance"],
    }


def read_screening_run_log(path: str | Path) -> list[dict[str, object]]:
    target_path = Path(path)
    if not target_path.exists():
        return []
    records: list[dict[str, object]] = []
    for line in target_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        records.append(json.loads(line))
    return records


def screening_run_log_summary(path: str | Path) -> dict[str, int]:
    records = read_screening_run_log(path)
    summary: dict[str, int] = {"total": len(records), "success": 0, "warning": 0, "blocked": 0}
    for record in records:
        status = str(record.get("run_status", "success"))
        summary[status] = summary.get(status, 0) + 1
    return summary


def append_jsonl_record(path: str | Path, record: dict[str, object]) -> Path:
    target_path = Path(path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with target_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return target_path


def log_screening_case_run(
    path: str | Path,
    case: ScreeningCaseInputs,
    result: ScreeningCaseResult,
    *,
    event_type: str = "screening_case_solved",
    logged_at_utc: datetime | None = None,
) -> Path:
    record = build_screening_run_log_record(case, result, event_type=event_type, logged_at_utc=logged_at_utc)
    return append_jsonl_record(path, record)

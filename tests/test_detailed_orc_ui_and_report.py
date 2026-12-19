from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.result_schema import ResultEnvelope, ResultStatus
from whrs_orc.equipment.contracts import OrcDetailedCycleMode, OrcDetailedCycleRequest
from whrs_orc.equipment.orc_detailed_cycle import solve_orc_detailed_cycle
from whrs_orc.properties.catalog import backend_status
from whrs_orc.reporting.detailed_orc_report import (
    build_detailed_orc_markdown_report,
    build_detailed_orc_report_payload,
)
from whrs_orc.solvers.screening_case import run_screening_case
from whrs_orc.ui.benchmark_cases import get_benchmark_case
from whrs_orc.ui.detailed_orc_presenter import (
    DetailedOrcFormInputs,
    build_detailed_orc_fluid_spec,
    detailed_orc_fluid_options,
    run_detailed_orc_from_screening_result,
)
from whrs_orc.ui.qt_plot import matplotlib_available
from whrs_orc.ui.ts_plot import build_ts_plot, state_points_table_text


class TestDetailedOrcReportAndTableFallback:
    def test_blocked_report_renders_blocked_section_and_json_serializable(self) -> None:
        blocked = ResultEnvelope.blocked_result(
            result_id="b-1",
            model_name="orc_detailed_cycle",
            model_version="0.1.0",
            code="VAL-ORC-WET",
            reason="Turbine exit quality below threshold.",
            source="turbine",
            suggested_action="Increase superheat.",
        )
        payload = build_detailed_orc_report_payload(blocked, case_name="Blocked Test")
        serialized = json.dumps(payload)
        assert "VAL-ORC-WET" in serialized
        assert payload["blocked"] is True

        md = build_detailed_orc_markdown_report(blocked, case_name="Blocked Test")
        assert "## Blocked State" in md
        assert "VAL-ORC-WET" in md
        assert "Increase superheat." in md

    def test_state_points_table_missing_returns_message(self) -> None:
        empty = ResultEnvelope(
            result_id="empty",
            model_name="orc_detailed_cycle",
            model_version="0.1.0",
            status=ResultStatus.SUCCESS,
        )
        assert "No ORC state points" in state_points_table_text(empty)
        if matplotlib_available():
            with pytest.raises(RuntimeError):
                build_ts_plot(empty)

    def test_presenter_fluid_options_and_blocked_upstream(self) -> None:
        options = detailed_orc_fluid_options()
        ids = [opt.fluid_id for opt in options]
        assert "cyclopentane" in ids
        assert "r245fa" in ids
        assert "r1233zde" in ids

        benchmark = get_benchmark_case("balanced_performance").inputs
        bad_inputs = replace(benchmark, oil_inlet_temp_c=290.0, oil_outlet_temp_c=320.0)
        bad_screening = run_screening_case(bad_inputs)
        assert bad_screening.boiler_result.blocked_state.blocked is True

        _, orc_res = run_detailed_orc_from_screening_result(
            bad_inputs,
            bad_screening,
            DetailedOrcFormInputs(),
        )
        assert orc_res.blocked_state.blocked is True


@pytest.mark.skipif(not backend_status()["coolprop"], reason="CoolProp is required for Track B UI/report tests")
class TestDetailedOrcWithCoolProp:
    def test_report_ts_plot_and_presenter_with_balanced_benchmark(self) -> None:
        benchmark = get_benchmark_case("balanced_performance").inputs
        screening_res = run_screening_case(benchmark)
        assert screening_res.boiler_result.blocked_state.blocked is False

        for fid, p_evap, p_cond in [("cyclopentane", 14.0, 1.5), ("r245fa", 18.0, 3.0)]:
            form = DetailedOrcFormInputs(
                fluid_id=fid,
                evaporator_pressure_bar=p_evap,
                condenser_pressure_bar=p_cond,
                superheat_delta_t_k=15.0,
                recuperator_effectiveness=0.50,
                min_heater_pinch_k=5.0,
            )
            fluid_spec, detailed_res = run_detailed_orc_from_screening_result(benchmark, screening_res, form)
            assert detailed_res.blocked_state.blocked is False, f"{fid} blocked: {detailed_res.blocked_state}"
            assert detailed_res.values["net_electric_power_w"].value_si > 0.0

            if fid == "cyclopentane":
                payload = build_detailed_orc_report_payload(detailed_res, case_name=benchmark.case_name)
                assert json.loads(json.dumps(payload))["report_meta"]["fluid_classification"] == "dry"

                md = build_detailed_orc_markdown_report(detailed_res, case_name=benchmark.case_name)
                assert "## Power & Efficiency Summary" in md
                assert "## Three-Zone Heater Duty Breakdown" in md
                assert "## Thermal-Oil Heater Pinch Profile" in md
                assert "## Thermodynamic State Points" in md

                table_txt = state_points_table_text(detailed_res)
                assert "1_pump_inlet" in table_txt
                assert "3_turbine_inlet" in table_txt

                if matplotlib_available():
                    import matplotlib
                    matplotlib.use("Agg", force=True)
                    import matplotlib.pyplot as plt

                    fig = build_ts_plot(detailed_res, fluid=fluid_spec)
                    try:
                        assert len(fig.axes) == 1
                        # 1 cycle curve + 1 saturation dome curve
                        assert len(fig.axes[0].get_lines()) == 2
                    finally:
                        plt.close(fig)

    def test_direct_detailed_report_without_oil_stream(self) -> None:
        fluid = build_detailed_orc_fluid_spec("r1233zde")
        res = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_det",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=fluid,
                evaporator_pressure_pa=1_800_000.0,
                condenser_pressure_pa=250_000.0,
                q_orc_heat_input_w=2_000_000.0,
            )
        )
        assert res.blocked_state.blocked is False
        md = build_detailed_orc_markdown_report(res, case_name="R1233zd(E) Direct")
        assert "## Thermal-Oil Heater Pinch Profile" not in md
        assert "## Thermodynamic State Points" in md

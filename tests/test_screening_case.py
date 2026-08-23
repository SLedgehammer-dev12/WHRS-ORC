from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.models import PropertyBackend
from whrs_orc.equipment.contracts import BoilerMode, OrcScreeningHeatMode, OrcScreeningPowerMode, ThermalOilLoopMode
from whrs_orc.solvers.screening_case import OrcHeaterStageInput, ScreeningCaseInputs, c_to_k, run_screening_case
from whrs_orc.ui.presets import DEFAULT_EXHAUST_COMPOSITION


class ScreeningCaseTests(unittest.TestCase):
    def test_full_performance_chain_returns_gross_power(self) -> None:
        result = run_screening_case(
            ScreeningCaseInputs(
                case_name="performance-case",
                boiler_mode=BoilerMode.PERFORMANCE,
                exhaust_components=DEFAULT_EXHAUST_COMPOSITION,
                exhaust_backend_id=PropertyBackend.CORRELATION,
                exhaust_mass_flow_kg_s=10.0,
                exhaust_inlet_temp_c=500.0,
                exhaust_outlet_temp_c=200.0,
                oil_name="Manual Oil",
                oil_mass_flow_kg_s=20.0,
                oil_inlet_temp_c=175.0,
                oil_outlet_temp_c=250.0,
                loop_mode=ThermalOilLoopMode.ADIABATIC_LINK,
                wf_name="Cyclopentane Screening",
                orc_heat_mode=OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE,
                orc_power_mode=OrcScreeningPowerMode.GROSS_POWER_FROM_EFFICIENCY,
                eta_orc_gross_target=0.18,
            )
        )

        self.assertFalse(result.boiler_result.blocked_state.blocked)
        self.assertFalse(result.loop_result.blocked_state.blocked)
        self.assertFalse(result.orc_heat_result.blocked_state.blocked)
        self.assertFalse(result.orc_power_result.blocked_state.blocked)
        self.assertAlmostEqual(result.orc_power_result.values["gross_electric_power_w"].value_si, 252_000.0, delta=2.0)

    def test_loop_target_delivery_temperature_feeds_loop_solver(self) -> None:
        result = run_screening_case(
            ScreeningCaseInputs(
                case_name="loop-delivery-case",
                boiler_mode=BoilerMode.PERFORMANCE,
                exhaust_components=DEFAULT_EXHAUST_COMPOSITION,
                exhaust_backend_id=PropertyBackend.CORRELATION,
                exhaust_mass_flow_kg_s=10.0,
                exhaust_inlet_temp_c=500.0,
                exhaust_outlet_temp_c=200.0,
                oil_name="Manual Oil",
                oil_mass_flow_kg_s=20.0,
                oil_inlet_temp_c=175.0,
                oil_outlet_temp_c=250.0,
                loop_mode=ThermalOilLoopMode.TARGET_DELIVERY_TEMPERATURE,
                loop_target_delivery_temp_c=230.0,
                wf_name="Cyclopentane Screening",
                orc_heat_mode=OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE,
                orc_power_mode=OrcScreeningPowerMode.GROSS_POWER_FROM_EFFICIENCY,
            )
        )

        delivered_stream = result.loop_result.solved_streams["oil_delivered_stream"]
        self.assertAlmostEqual(delivered_stream.outlet.temp_k, c_to_k(230.0), places=4)

    def test_multistage_orc_temperature_gain_builds_two_heater_stages(self) -> None:
        result = run_screening_case(
            ScreeningCaseInputs(
                case_name="multistage-orc-case",
                boiler_mode=BoilerMode.PERFORMANCE,
                exhaust_components=DEFAULT_EXHAUST_COMPOSITION,
                exhaust_backend_id=PropertyBackend.CORRELATION,
                exhaust_mass_flow_kg_s=10.0,
                exhaust_inlet_temp_c=500.0,
                exhaust_outlet_temp_c=200.0,
                oil_name="Manual Oil",
                oil_mass_flow_kg_s=20.0,
                oil_inlet_temp_c=175.0,
                oil_outlet_temp_c=250.0,
                loop_mode=ThermalOilLoopMode.TARGET_DELIVERY_TEMPERATURE,
                loop_target_delivery_temp_c=245.0,
                wf_name="Cyclopentane Screening",
                orc_heat_mode=OrcScreeningHeatMode.SINGLE_PHASE_TEMPERATURE_GAIN,
                orc_heater_stage_count=2,
                orc_heater_stages=[
                    OrcHeaterStageInput(stage_name="Preheater", target_wf_outlet_temp_c=130.0),
                    OrcHeaterStageInput(stage_name="Vaporizer", target_wf_outlet_temp_c=150.0),
                ],
                orc_power_mode=OrcScreeningPowerMode.GROSS_POWER_FROM_EFFICIENCY,
                eta_orc_gross_target=0.18,
            )
        )

        self.assertFalse(result.orc_heat_result.blocked_state.blocked)
        self.assertEqual(result.orc_heat_result.metadata["heater_stage_count"], 2)
        self.assertEqual(len(result.orc_heat_result.metadata["stage_breakdown"]), 2)

    def test_oil_pump_power_auto_fed_into_net_power(self) -> None:
        result = run_screening_case(
            ScreeningCaseInputs(
                case_name="net-power-case",
                boiler_mode=BoilerMode.PERFORMANCE,
                exhaust_components=DEFAULT_EXHAUST_COMPOSITION,
                exhaust_backend_id=PropertyBackend.CORRELATION,
                exhaust_mass_flow_kg_s=10.0,
                exhaust_inlet_temp_c=500.0,
                exhaust_outlet_temp_c=200.0,
                oil_name="Manual Oil",
                oil_mass_flow_kg_s=20.0,
                oil_inlet_temp_c=175.0,
                oil_outlet_temp_c=250.0,
                loop_mode=ThermalOilLoopMode.ADIABATIC_LINK,
                loop_pressure_drop_pa=200_000.0,
                wf_name="Cyclopentane Screening",
                orc_heat_mode=OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE,
                orc_power_mode=OrcScreeningPowerMode.GROSS_POWER_FROM_EFFICIENCY,
                eta_orc_gross_target=0.18,
            )
        )

        self.assertFalse(result.orc_power_result.blocked_state.blocked)
        loop_pump_w = result.loop_result.values["estimated_pump_power_w"].value_si
        self.assertGreater(loop_pump_w, 0.0)
        gross_w = result.orc_power_result.values["gross_electric_power_w"].value_si
        net_w = result.orc_power_result.values["net_electric_power_w"].value_si
        self.assertAlmostEqual(net_w, gross_w - loop_pump_w, delta=1.0)

    def test_auto_feed_oil_pump_disabled_uses_input_value(self) -> None:
        result = run_screening_case(
            ScreeningCaseInputs(
                case_name="manual-pump-case",
                boiler_mode=BoilerMode.PERFORMANCE,
                exhaust_components=DEFAULT_EXHAUST_COMPOSITION,
                exhaust_backend_id=PropertyBackend.CORRELATION,
                exhaust_mass_flow_kg_s=10.0,
                exhaust_inlet_temp_c=500.0,
                exhaust_outlet_temp_c=200.0,
                oil_name="Manual Oil",
                oil_mass_flow_kg_s=20.0,
                oil_inlet_temp_c=175.0,
                oil_outlet_temp_c=250.0,
                loop_mode=ThermalOilLoopMode.ADIABATIC_LINK,
                loop_pressure_drop_pa=200_000.0,
                wf_name="Cyclopentane Screening",
                orc_heat_mode=OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE,
                orc_power_mode=OrcScreeningPowerMode.GROSS_POWER_FROM_EFFICIENCY,
                eta_orc_gross_target=0.18,
                auto_feed_oil_pump=False,
                pump_oil_power_w=12_000.0,
            )
        )

        gross_w = result.orc_power_result.values["gross_electric_power_w"].value_si
        net_w = result.orc_power_result.values["net_electric_power_w"].value_si
        self.assertAlmostEqual(net_w, gross_w - 12_000.0, delta=1.0)


if __name__ == "__main__":
    unittest.main()

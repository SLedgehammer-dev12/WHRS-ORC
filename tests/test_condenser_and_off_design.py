from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.result_schema import ResultStatus
from whrs_orc.equipment.condenser_sizing import solve_air_cooled_condenser
from whrs_orc.equipment.contracts import (
    AirCooledCondenserConstraints,
    AirCooledCondenserRequest,
    OffDesignMapParameters,
    OrcDetailedCycleMode,
    OrcDetailedCycleRequest,
)
from whrs_orc.equipment.orc_detailed_cycle import solve_orc_detailed_cycle
from whrs_orc.properties.catalog import backend_status
from whrs_orc.solvers.orc_off_design import (
    evaluate_part_load_efficiencies,
    run_orc_off_design_matrix,
    run_orc_off_design_point,
    stodola_evaporator_pressure_pa,
)
from whrs_orc.solvers.screening_case import run_screening_case
from whrs_orc.ui.benchmark_cases import get_benchmark_case
from whrs_orc.ui.detailed_orc_presenter import (
    DetailedOrcFormInputs,
    build_detailed_orc_fluid_spec,
    format_off_design_matrix_markdown,
    run_detailed_orc_from_screening_result,
    run_off_design_matrix_from_screening,
)


class AirCooledCondenserAndMapUnitTests(unittest.TestCase):
    def test_two_zone_acc_sizing_nominal_and_fan_power(self) -> None:
        req = AirCooledCondenserRequest(
            equipment_id="acc_1",
            q_condenser_w=2_400_000.0,
            t_cond_sat_k=320.15,
            t_vapor_in_k=345.15,
            q_desuperheat_w=400_000.0,
            ambient_temp_k=298.15,
            air_temp_rise_k=12.0,
            air_pressure_drop_pa=150.0,
            fan_efficiency=0.65,
            motor_efficiency=0.92,
        )
        res = solve_air_cooled_condenser(req)
        self.assertEqual(res.status, ResultStatus.SUCCESS)
        self.assertFalse(res.blocked_state.blocked)
        self.assertTrue(res.metadata["two_zone"])

        expected_m_air = 2_400_000.0 / (1005.0 * 12.0)
        self.assertAlmostEqual(res.values["air_mass_flow_kg_s"].value_si, expected_m_air, places=6)

        rho_air = res.values["air_density_kg_m3"].value_si
        expected_v_air = expected_m_air / rho_air
        expected_fan_el = (expected_v_air * 150.0 / 0.65) / 0.92
        self.assertAlmostEqual(res.values["fan_electric_power_w"].value_si, expected_fan_el, places=4)

        area_cond = res.values["area_cond_m2"].value_si
        area_desup = res.values["area_desup_m2"].value_si
        self.assertGreater(area_cond, 0.0)
        self.assertGreater(area_desup, 0.0)
        self.assertAlmostEqual(res.values["area_total_m2"].value_si, area_cond + area_desup, places=6)
        self.assertTrue(any(a.code == "ASM-ACC-U" for a in res.assumptions))
        self.assertGreaterEqual(len(res.calc_trace), 1)

    def test_single_zone_isothermal_condensing_zero_desuperheat(self) -> None:
        req = AirCooledCondenserRequest(
            equipment_id="acc_iso",
            q_condenser_w=1_800_000.0,
            t_cond_sat_k=318.15,
            t_vapor_in_k=318.15,
            q_desuperheat_w=0.0,
            ambient_temp_k=295.15,
            air_temp_rise_k=10.0,
        )
        res = solve_air_cooled_condenser(req)
        self.assertEqual(res.status, ResultStatus.SUCCESS)
        self.assertFalse(res.metadata["two_zone"])
        self.assertEqual(res.values["q_desuperheat_w"].value_si, 0.0)
        self.assertEqual(res.values["area_desup_m2"].value_si, 0.0)
        self.assertGreater(res.values["area_cond_m2"].value_si, 0.0)

    def test_acc_blocks_temperature_cross(self) -> None:
        req = AirCooledCondenserRequest(
            equipment_id="acc_cross",
            q_condenser_w=2_000_000.0,
            t_cond_sat_k=308.15,
            t_vapor_in_k=330.15,
            q_desuperheat_w=200_000.0,
            ambient_temp_k=303.15,
            air_temp_rise_k=12.0,
        )
        res = solve_air_cooled_condenser(req)
        self.assertTrue(res.blocked_state.blocked)
        self.assertEqual(res.status, ResultStatus.BLOCKED)
        self.assertEqual(res.blocked_state.code, "VAL-ACC-CROSS")

    def test_acc_warns_low_pinch_and_excessive_fan_ratio(self) -> None:
        req = AirCooledCondenserRequest(
            equipment_id="acc_warn",
            q_condenser_w=2_000_000.0,
            t_cond_sat_k=312.15,
            t_vapor_in_k=328.15,
            q_desuperheat_w=100_000.0,
            ambient_temp_k=298.15,
            air_temp_rise_k=12.0,
            air_pressure_drop_pa=1800.0,
            constraints=AirCooledCondenserConstraints(min_pinch_k=5.0, max_fan_power_ratio=0.05),
        )
        res = solve_air_cooled_condenser(req)
        self.assertFalse(res.blocked_state.blocked)
        self.assertEqual(res.status, ResultStatus.WARNING)
        codes = {w.code for w in res.warnings}
        self.assertIn("VAL-ACC-PINCH", codes)
        self.assertIn("VAL-ACC-FAN", codes)

    def test_part_load_efficiency_map_and_stodola_law(self) -> None:
        params = OffDesignMapParameters()
        eta_t_1, eta_p_1 = evaluate_part_load_efficiencies(1.0, 0.82, 0.72, params)
        self.assertAlmostEqual(eta_t_1, 0.82, places=9)
        self.assertAlmostEqual(eta_p_1, 0.72, places=9)

        eta_t_low, eta_p_low = evaluate_part_load_efficiencies(0.5, 0.82, 0.72, params)
        self.assertLess(eta_t_low, 0.82)
        self.assertLess(eta_p_low, 0.72)
        self.assertGreaterEqual(eta_t_low, 0.25 * 0.82)
        self.assertGreaterEqual(eta_p_low, 0.20 * 0.72)

        p_evap_1 = stodola_evaporator_pressure_pa(1.0, 1_400_000.0, 150_000.0, 150_000.0)
        self.assertTrue(math.isclose(p_evap_1, 1_400_000.0, rel_tol=1e-9))

        p_evap_70 = stodola_evaporator_pressure_pa(0.70, 1_400_000.0, 150_000.0, 180_000.0)
        self.assertLess(p_evap_70, 1_400_000.0)
        self.assertGreaterEqual(p_evap_70, 1.05 * 180_000.0)

    def test_format_off_design_matrix_markdown_handles_solved_and_blocked_rows(self) -> None:
        md = format_off_design_matrix_markdown(
            [
                {
                    "load_fraction": 1.0,
                    "ambient_temp_k": 298.15,
                    "p_evap_od_pa": 1_400_000.0,
                    "p_cond_od_pa": 150_000.0,
                    "t_sat_cond_od_k": 320.15,
                    "acc_fan_electric_power_w": 35_000.0,
                    "acc_area_total_m2": 2400.0,
                    "gross_electric_power_w": 480_000.0,
                    "net_electric_power_w": 420_000.0,
                    "eta_orc_net": 0.165,
                    "status": "success",
                    "blocked": False,
                },
                {
                    "load_fraction": 0.4,
                    "ambient_temp_k": 318.15,
                    "blocked": True,
                    "blocked_code": "VAL-ORC-WET",
                },
            ],
            case_name="Matrix Smoke",
            fluid_name="Cyclopentane",
        )
        self.assertIn("Matrix Smoke", md)
        self.assertIn("100 | 25.0 | 14.00 | 1.50 | 47.0 | 35.0 | 2,400 | 480.0 | 420.0 | 16.50 | success", md)
        self.assertIn("BLOCKED (VAL-ORC-WET)", md)


@unittest.skipUnless(backend_status()["coolprop"], "CoolProp required for coupled Track B off-design tests")
class CoupledTrackBOffDesignTests(unittest.TestCase):
    def _build_design_case(self):
        fluid = build_detailed_orc_fluid_spec("cyclopentane")
        req = OrcDetailedCycleRequest(
            equipment_id="orc_det_des",
            mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
            working_fluid=fluid,
            evaporator_pressure_pa=1_400_000.0,
            condenser_pressure_pa=150_000.0,
            q_orc_heat_input_w=2_500_000.0,
            superheat_delta_t_k=15.0,
            recuperator_effectiveness=0.50,
            pump_oil_power_w=12_000.0,
            aux_power_w=8_000.0,
        )
        des_res = solve_orc_detailed_cycle(req)
        self.assertFalse(des_res.blocked_state.blocked, msg=str(des_res.blocked_state))
        return req, des_res

    def test_off_design_part_load_and_hot_ambient_derate(self) -> None:
        req, des_res = self._build_design_case()
        od_nom = run_orc_off_design_point(req, des_res, load_fraction=1.0, ambient_temp_k=298.15)
        od_hot_part = run_orc_off_design_point(req, des_res, load_fraction=0.70, ambient_temp_k=308.15)

        self.assertFalse(od_nom.blocked_state.blocked, msg=str(od_nom.blocked_state))
        self.assertFalse(od_hot_part.blocked_state.blocked, msg=str(od_hot_part.blocked_state))

        self.assertLess(
            od_hot_part.values["p_evap_od_pa"].value_si,
            od_nom.values["p_evap_od_pa"].value_si,
        )
        self.assertGreater(
            od_hot_part.values["p_cond_od_pa"].value_si,
            od_nom.values["p_cond_od_pa"].value_si,
        )
        self.assertGreater(od_nom.values["acc_fan_electric_power_w"].value_si, 0.0)
        self.assertGreater(od_hot_part.values["acc_fan_electric_power_w"].value_si, 0.0)
        self.assertLess(
            od_hot_part.values["net_electric_power_w"].value_si,
            od_nom.values["net_electric_power_w"].value_si,
        )

    def test_off_design_matrix_sweep_monotonic_trends(self) -> None:
        req, des_res = self._build_design_case()
        rows = run_orc_off_design_matrix(
            req,
            des_res,
            load_fractions=(0.60, 1.00),
            ambient_temps_k=(288.15, 308.15),
        )
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(not r["blocked"] for r in rows))

        by_key = {(r["load_fraction"], r["ambient_temp_k"]): r for r in rows}
        self.assertGreater(
            by_key[(1.00, 288.15)]["net_electric_power_w"],
            by_key[(0.60, 288.15)]["net_electric_power_w"],
        )
        self.assertGreater(
            by_key[(1.00, 288.15)]["net_electric_power_w"],
            by_key[(1.00, 308.15)]["net_electric_power_w"],
        )

    def test_presenter_off_design_matrix_from_screening(self) -> None:
        inputs = get_benchmark_case("balanced_performance").inputs
        screening_res = run_screening_case(inputs)
        form = DetailedOrcFormInputs(
            fluid_id="cyclopentane",
            evaporator_pressure_bar=14.0,
            condenser_pressure_bar=1.5,
            superheat_delta_t_k=15.0,
            recuperator_effectiveness=0.50,
            min_heater_pinch_k=5.0,
        )
        fluid_spec, detailed_res = run_detailed_orc_from_screening_result(inputs, screening_res, form)
        self.assertFalse(detailed_res.blocked_state.blocked, msg=str(detailed_res.blocked_state))
        rows = run_off_design_matrix_from_screening(
            inputs,
            screening_res,
            form,
            detailed_res,
            load_fractions=(0.70, 1.00),
            ambient_temps_c=(15.0, 35.0),
        )
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(not r["blocked"] for r in rows))
        md = format_off_design_matrix_markdown(rows, case_name=inputs.case_name, fluid_name=fluid_spec.display_name)
        self.assertIn("70 | 15.0", md)
        self.assertIn("100 | 35.0", md)


if __name__ == "__main__":
    unittest.main()

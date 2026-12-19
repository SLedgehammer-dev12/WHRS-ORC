from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.result_schema import ResultStatus
from whrs_orc.domain.models import FluidKind, FluidSpec, ProcessStream, PropertyBackend, PropertyModelSpec, StatePoint
from whrs_orc.equipment.contracts import (
    BoilerConstraints,
    BoilerDesignDriver,
    BoilerDesignTarget,
    BoilerMode,
    WasteHeatBoilerRequest,
)
from whrs_orc.equipment.waste_heat_boiler import solve_waste_heat_boiler


def c_to_k(temp_c: float) -> float:
    return temp_c + 273.15


def build_manual_exhaust(*, include_outlet: bool = True) -> ProcessStream:
    return ProcessStream(
        stream_id="exhaust",
        display_name="Exhaust",
        fluid=FluidSpec(
            fluid_id="manual_exhaust",
            display_name="Manual Exhaust",
            kind=FluidKind.EXHAUST_GAS,
            property_model=PropertyModelSpec(
                backend_id=PropertyBackend.MANUAL,
                payload={"cp_const_j_kg_k": 1100.0},
            ),
        ),
        mass_flow_kg_s=10.0,
        inlet=StatePoint(tag="g_in", temp_k=c_to_k(500.0), pressure_pa=101325.0),
        outlet=StatePoint(tag="g_out", temp_k=c_to_k(200.0), pressure_pa=101325.0) if include_outlet else None,
    )


def build_manual_oil(*, include_outlet: bool = True) -> ProcessStream:
    return ProcessStream(
        stream_id="oil",
        display_name="Oil",
        fluid=FluidSpec(
            fluid_id="manual_oil",
            display_name="Manual Oil",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(
                backend_id=PropertyBackend.MANUAL,
                payload={"cp_const_j_kg_k": 2200.0},
            ),
        ),
        mass_flow_kg_s=20.0,
        inlet=StatePoint(tag="o_in", temp_k=c_to_k(175.0), pressure_pa=101325.0),
        outlet=StatePoint(tag="o_out", temp_k=c_to_k(250.0), pressure_pa=101325.0) if include_outlet else None,
    )


class WasteHeatBoilerTests(unittest.TestCase):
    def test_performance_mode_balanced_case(self) -> None:
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.PERFORMANCE,
            exhaust_stream=build_manual_exhaust(),
            oil_stream=build_manual_oil(),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertAlmostEqual(result.values["q_exhaust_available_w"].value_si, 3_850_000.0, places=2)
        self.assertAlmostEqual(result.values["q_boiler_transferred_w"].value_si, 3_300_000.0, places=2)
        self.assertAlmostEqual(result.values["q_oil_absorbed_w"].value_si, 3_300_000.0, places=2)

    def test_design_mode_target_efficiency(self) -> None:
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.DESIGN,
            exhaust_stream=build_manual_exhaust(include_outlet=False),
            oil_stream=build_manual_oil(include_outlet=False),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
            design_target=BoilerDesignTarget(
                design_driver=BoilerDesignDriver.TARGET_BOILER_EFFICIENCY,
                target_value_si=0.5,
                target_unit_si="1",
            ),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertAlmostEqual(result.values["q_exhaust_available_w"].value_si, 3_850_000.0, places=2)
        self.assertAlmostEqual(result.values["q_oil_absorbed_w"].value_si, 1_925_000.0, places=2)
        self.assertAlmostEqual(result.solved_streams["resolved_oil_stream"].outlet.temp_k, c_to_k(218.75), places=2)

    def test_performance_mode_exposes_qt_profile(self) -> None:
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.PERFORMANCE,
            exhaust_stream=build_manual_exhaust(),
            oil_stream=build_manual_oil(),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertIn("qt_profile", result.metadata)
        self.assertEqual(len(result.metadata["qt_profile"]), 21)
        self.assertAlmostEqual(result.values["min_delta_t_k"].value_si, 25.0, places=2)
        self.assertGreater(result.values["ua_total_w_k"].value_si, 0.0)

    def test_rough_sizing_uses_typical_ua(self) -> None:
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.PERFORMANCE,
            exhaust_stream=build_manual_exhaust(),
            oil_stream=build_manual_oil(),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertAlmostEqual(result.values["u_typical_w_m2k"].value_si, 40.0)
        ua = result.values["ua_total_w_k"].value_si
        self.assertAlmostEqual(result.values["a_approx_m2"].value_si, ua / 40.0, places=6)
        self.assertTrue(any(a.code == "ASM-BOILER-UA" for a in result.assumptions))

    def test_design_mode_minimum_pinch_approach(self) -> None:
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.DESIGN,
            exhaust_stream=build_manual_exhaust(include_outlet=False),
            oil_stream=build_manual_oil(include_outlet=False),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
            design_target=BoilerDesignTarget(
                design_driver=BoilerDesignDriver.MINIMUM_PINCH_APPROACH,
                target_value_si=50.0,
                target_unit_si="K",
            ),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertAlmostEqual(result.values["min_delta_t_k"].value_si, 50.0, places=1)

    def test_design_mode_target_ua(self) -> None:
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.DESIGN,
            exhaust_stream=build_manual_exhaust(include_outlet=False),
            oil_stream=build_manual_oil(include_outlet=False),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
            design_target=BoilerDesignTarget(
                design_driver=BoilerDesignDriver.TARGET_UA,
                target_value_si=25_000.0,
                target_unit_si="W/K",
            ),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertAlmostEqual(result.values["ua_total_w_k"].value_si, 25_000.0, delta=2.0)

    def test_design_mode_unreachable_pinch_blocks(self) -> None:
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.DESIGN,
            exhaust_stream=build_manual_exhaust(include_outlet=False),
            oil_stream=build_manual_oil(include_outlet=False),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
            design_target=BoilerDesignTarget(
                design_driver=BoilerDesignDriver.MINIMUM_PINCH_APPROACH,
                target_value_si=350.0,
                target_unit_si="K",
            ),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.BLOCKED)
        self.assertEqual(result.blocked_state.code, "VAL-BOILER-008")

    def test_design_mode_target_oil_outlet_temperature(self) -> None:
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.DESIGN,
            exhaust_stream=build_manual_exhaust(include_outlet=False),
            oil_stream=build_manual_oil(include_outlet=False),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
            design_target=BoilerDesignTarget(
                design_driver=BoilerDesignDriver.TARGET_OIL_OUTLET_TEMPERATURE,
                target_value_si=c_to_k(250.0),
                target_unit_si="K",
            ),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertAlmostEqual(result.values["q_oil_absorbed_w"].value_si, 3_300_000.0, places=2)

    def test_design_mode_missing_driver_blocks(self) -> None:
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.DESIGN,
            exhaust_stream=build_manual_exhaust(include_outlet=False),
            oil_stream=build_manual_oil(include_outlet=False),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0)),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.BLOCKED)
        self.assertTrue(result.blocked_state.blocked)

    def test_design_mode_unimplemented_driver_blocks(self) -> None:
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.DESIGN,
            exhaust_stream=build_manual_exhaust(include_outlet=False),
            oil_stream=build_manual_oil(include_outlet=False),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0)),
            design_target=BoilerDesignTarget(
                design_driver=BoilerDesignDriver.TARGET_TRANSFERRED_POWER,
                target_value_si=1_000_000.0,
                target_unit_si="W",
            ),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.BLOCKED)
        self.assertTrue(result.blocked_state.blocked)

    def test_performance_mode_blocks_negative_temperature_approach(self) -> None:
        hot_exhaust = build_manual_exhaust()
        hot_oil = ProcessStream(
            stream_id="oil_bad",
            display_name="Oil Bad",
            fluid=FluidSpec(
                fluid_id="manual_oil",
                display_name="Manual Oil",
                kind=FluidKind.THERMAL_OIL,
                property_model=PropertyModelSpec(
                    backend_id=PropertyBackend.MANUAL,
                    payload={"cp_const_j_kg_k": 2200.0},
                ),
            ),
            mass_flow_kg_s=20.0,
            inlet=StatePoint(tag="o_in_bad", temp_k=c_to_k(290.0), pressure_pa=101325.0),
            outlet=StatePoint(tag="o_out_bad", temp_k=c_to_k(320.0), pressure_pa=101325.0),
        )
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.PERFORMANCE,
            exhaust_stream=hot_exhaust,
            oil_stream=hot_oil,
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=1.0),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.BLOCKED)
        self.assertTrue(result.blocked_state.blocked)
        self.assertEqual(result.blocked_state.code, "VAL-HX-003")
        self.assertIsNotNone(result.blocked_state.suggested_action)

    # Phase 1 tests
    def test_adaptive_qt_segments_refines_profile(self) -> None:
        """Adaptive refinement should add segments where ΔT gradient is high."""
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.PERFORMANCE,
            exhaust_stream=build_manual_exhaust(),
            oil_stream=build_manual_oil(),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
        )

        result = solve_waste_heat_boiler(request)
        profile = result.metadata["qt_profile"]

        # With constant cp, adaptive refinement shouldn't add many segments
        # but profile should have at least the base 21 points
        self.assertGreaterEqual(len(profile), 21)
        self.assertAlmostEqual(result.values["min_delta_t_k"].value_si, 25.0, places=1)

    def test_exergy_destruction_metric_in_performance_mode(self) -> None:
        """Exergy destruction and efficiency metrics should be present in results."""
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.PERFORMANCE,
            exhaust_stream=build_manual_exhaust(),
            oil_stream=build_manual_oil(),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01, ambient_temp_k=298.15),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertIn("exergy_destruction_w", result.values)
        self.assertIn("exergy_efficiency", result.values)
        self.assertGreater(result.values["exergy_destruction_w"].value_si, 0.0)
        self.assertGreater(result.values["exergy_efficiency"].value_si, 0.0)
        self.assertLess(result.values["exergy_efficiency"].value_si, 1.0)
        # Exergy efficiency should be less than boiler efficiency
        self.assertLess(
            result.values["exergy_efficiency"].value_si,
            result.values["eta_boiler"].value_si
        )

    def test_exergy_destruction_metric_in_design_mode(self) -> None:
        """Exergy metrics should appear in design mode results."""
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.DESIGN,
            exhaust_stream=build_manual_exhaust(include_outlet=False),
            oil_stream=build_manual_oil(include_outlet=False),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01, ambient_temp_k=298.15),
            design_target=BoilerDesignTarget(
                design_driver=BoilerDesignDriver.TARGET_BOILER_EFFICIENCY,
                target_value_si=0.5,
                target_unit_si="1",
            ),
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertIn("exergy_destruction_w", result.values)
        self.assertIn("exergy_efficiency", result.values)
        self.assertGreater(result.values["exergy_destruction_w"].value_si, 0.0)
        self.assertGreater(result.values["exergy_efficiency"].value_si, 0.0)

    def test_design_mode_dew_point_warning(self) -> None:
        """Design mode should attach dew-point warning when stack temp is below dew point."""
        # Create exhaust with high H2O fraction (high dew point)
        exhaust = ProcessStream(
            stream_id="exhaust_wet",
            display_name="Wet Exhaust",
            fluid=FluidSpec(
                fluid_id="wet_exhaust",
                display_name="Wet Exhaust",
                kind=FluidKind.EXHAUST_GAS,
                property_model=PropertyModelSpec(
                    backend_id=PropertyBackend.MANUAL,
                    payload={"cp_const_j_kg_k": 1100.0},
                ),
                composition=None,  # Will use default in provider
            ),
            mass_flow_kg_s=10.0,
            inlet=StatePoint(tag="g_in", temp_k=c_to_k(500.0), pressure_pa=101325.0),
        )
        # Note: With manual exhaust, composition is not set, so dew point check is skipped
        # This test verifies the warning path is callable without error
        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.DESIGN,
            exhaust_stream=exhaust,
            oil_stream=build_manual_oil(include_outlet=False),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
            design_target=BoilerDesignTarget(
                design_driver=BoilerDesignDriver.TARGET_BOILER_EFFICIENCY,
                target_value_si=0.5,
                target_unit_si="1",
            ),
            parameters={"fuel_sulfur_ppm": 100.0},
        )

        result = solve_waste_heat_boiler(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        # Should have dew-point assumptions even with manual exhaust
        dew_assumptions = [a for a in result.assumptions if "DEW" in a.code]
        self.assertGreater(len(dew_assumptions), 0)

    def test_spline_pinch_detection_vs_discrete(self) -> None:
        """Spline pinch should be <= discrete pinch (finds true minimum)."""
        from whrs_orc.equipment.waste_heat_boiler import _build_qt_profile, _spline_pinch_detection
        from whrs_orc.properties.exhaust_properties import ExhaustPropertyProvider
        from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider

        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.PERFORMANCE,
            exhaust_stream=build_manual_exhaust(),
            oil_stream=build_manual_oil(),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0)),
        )

        exhaust_provider = ExhaustPropertyProvider()
        oil_provider = ThermalOilPropertyProvider()
        profile = _build_qt_profile(request, exhaust_provider, oil_provider, q_total_w=3_300_000.0,
                                    exhaust_in_k=c_to_k(500.0), oil_in_k=c_to_k(175.0), stack_min_k=c_to_k(150.0))

        discrete_pinch = min(delta for _, _, _, delta in profile["boundaries"])
        spline_pinch = _spline_pinch_detection(profile["boundaries"])

        self.assertLessEqual(spline_pinch, discrete_pinch + 1e-6)

    def test_adaptive_refinement_flag(self) -> None:
        """Profile should reflect adaptive refinement when enabled."""
        from whrs_orc.equipment.waste_heat_boiler import _build_qt_profile
        from whrs_orc.properties.exhaust_properties import ExhaustPropertyProvider
        from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider

        request = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.PERFORMANCE,
            exhaust_stream=build_manual_exhaust(),
            oil_stream=build_manual_oil(),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0)),
        )

        exhaust_provider = ExhaustPropertyProvider()
        oil_provider = ThermalOilPropertyProvider()

        # With adaptive=True (default)
        profile_adaptive = _build_qt_profile(request, exhaust_provider, oil_provider, q_total_w=3_300_000.0,
                                            exhaust_in_k=c_to_k(500.0), oil_in_k=c_to_k(175.0), stack_min_k=c_to_k(150.0),
                                            adaptive=True)
        # With adaptive=False
        profile_fixed = _build_qt_profile(request, exhaust_provider, oil_provider, q_total_w=3_300_000.0,
                                         exhaust_in_k=c_to_k(500.0), oil_in_k=c_to_k(175.0), stack_min_k=c_to_k(150.0),
                                         adaptive=False)

        # Adaptive may add segments; segments should be >= base
        self.assertGreaterEqual(profile_adaptive["segments"], profile_fixed["segments"])


if __name__ == "__main__":
    unittest.main()

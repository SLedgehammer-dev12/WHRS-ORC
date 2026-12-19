from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.models import FluidKind, FluidSpec, ProcessStream, PropertyBackend, PropertyModelSpec, StatePoint
from whrs_orc.domain.result_schema import ResultStatus
from whrs_orc.equipment.contracts import ThermalOilLoopMode, ThermalOilLoopRequest
from whrs_orc.equipment.thermal_oil_loop import solve_thermal_oil_loop
from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider


def c_to_k(temp_c: float) -> float:
    return temp_c + 273.15


class ThermalOilCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = ThermalOilPropertyProvider()

    def test_catalog_record_exposes_transport_payloads(self) -> None:
        record = self.provider.metadata(FluidSpec(fluid_id="therminol_66", display_name="Therminol 66", kind=FluidKind.THERMAL_OIL))
        self.assertIsNotNone(record)
        self.assertIsNotNone(record.get("viscosity_cst_40c"))
        self.assertIsNotNone(record.get("thermal_conductivity_w_mk"))
        self.assertIsNotNone(record.get("p_sat_pa_at_max_bulk_temp"))
        self.assertIsNotNone(record.get("max_film_temp_c"))

    def test_dynamic_viscosity_decreases_with_temperature(self) -> None:
        fluid = FluidSpec(
            fluid_id="therminol_66",
            display_name="Therminol 66",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        cold = self.provider.dynamic_viscosity_pa_s(fluid, c_to_k(120.0))
        hot = self.provider.dynamic_viscosity_pa_s(fluid, c_to_k(300.0))
        self.assertIsNotNone(cold)
        self.assertIsNotNone(hot)
        self.assertGreater(cold, hot)

    def test_conductivity_and_film_limit_returned(self) -> None:
        fluid = FluidSpec(
            fluid_id="therminol_66",
            display_name="Therminol 66",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        self.assertGreater(self.provider.thermal_conductivity_w_mk(fluid), 0.0)
        self.assertGreater(self.provider.max_film_temp_k(fluid), c_to_k(345.0))

    def test_unknown_oil_returns_none(self) -> None:
        fluid = FluidSpec(
            fluid_id="nope_oil",
            display_name="Nope Oil",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.MANUAL, payload={"cp_const_j_kg_k": 2200.0}),
        )
        self.assertIsNone(self.provider.dynamic_viscosity_pa_s(fluid, c_to_k(200.0)))
        self.assertIsNone(self.provider.thermal_conductivity_w_mk(fluid))


def build_oil_stream(temp_c: float, *, name: str) -> ProcessStream:
    return ProcessStream(
        stream_id=name,
        display_name=name,
        fluid=FluidSpec(
            fluid_id="manual_oil",
            display_name="Manual Oil",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(
                backend_id=PropertyBackend.MANUAL,
                payload={"cp_const_j_kg_k": 2200.0, "density_kg_m3": 880.0},
            ),
        ),
        mass_flow_kg_s=20.0,
        inlet=StatePoint(tag=f"{name}_in", temp_k=c_to_k(temp_c), pressure_pa=101325.0),
    )


class ThermalOilLoopTests(unittest.TestCase):
    def test_adiabatic_link_has_no_heat_loss(self) -> None:
        request = ThermalOilLoopRequest(
            equipment_id="loop",
            mode=ThermalOilLoopMode.ADIABATIC_LINK,
            oil_supply_stream=build_oil_stream(250.0, name="supply"),
            oil_return_stream=build_oil_stream(180.0, name="return"),
        )

        result = solve_thermal_oil_loop(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertAlmostEqual(result.values["q_loop_loss_w"].value_si, 0.0, places=6)
        self.assertAlmostEqual(result.solved_streams["oil_delivered_stream"].outlet.temp_k, c_to_k(250.0), places=6)

    def test_rated_heat_loss_reduces_delivery_temperature(self) -> None:
        request = ThermalOilLoopRequest(
            equipment_id="loop",
            mode=ThermalOilLoopMode.RATED_HEAT_LOSS,
            oil_supply_stream=build_oil_stream(250.0, name="supply"),
            oil_return_stream=build_oil_stream(180.0, name="return"),
            parameters={"line_heat_loss_w": 440_000.0},
        )

        result = solve_thermal_oil_loop(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertAlmostEqual(result.values["q_loop_loss_w"].value_si, 440_000.0, delta=10.0)
        self.assertAlmostEqual(result.values["delta_t_loop_k"].value_si, 10.0, places=2)

    def test_catalog_oil_low_pressure_triggers_cavitation_warning(self) -> None:
        fluid = FluidSpec(
            fluid_id="therminol_66",
            display_name="Therminol 66",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        request = ThermalOilLoopRequest(
            equipment_id="loop_cav",
            mode=ThermalOilLoopMode.ADIABATIC_LINK,
            oil_supply_stream=ProcessStream(
                stream_id="supply",
                display_name="supply",
                fluid=fluid,
                mass_flow_kg_s=20.0,
                inlet=StatePoint(tag="supply_in", temp_k=c_to_k(260.0), pressure_pa=101_325.0),
            ),
            oil_return_stream=ProcessStream(
                stream_id="return",
                display_name="return",
                fluid=fluid,
                mass_flow_kg_s=20.0,
                inlet=StatePoint(tag="return_in", temp_k=c_to_k(180.0), pressure_pa=101_325.0),
            ),
        )

        result = solve_thermal_oil_loop(request)

        self.assertEqual(result.status, ResultStatus.WARNING)
        self.assertIn("oil_vapor_pressure_margin_pa", result.values)
        self.assertTrue(any(w.code == "VAL-OIL-CAV" for w in result.warnings))

    def test_catalog_oil_pressurized_blanket_clears_cavitation_warning(self) -> None:
        fluid = FluidSpec(
            fluid_id="therminol_66",
            display_name="Therminol 66",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        request = ThermalOilLoopRequest(
            equipment_id="loop_ok",
            mode=ThermalOilLoopMode.ADIABATIC_LINK,
            oil_supply_stream=ProcessStream(
                stream_id="supply",
                display_name="supply",
                fluid=fluid,
                mass_flow_kg_s=20.0,
                inlet=StatePoint(tag="supply_in", temp_k=c_to_k(260.0), pressure_pa=300_000.0),
            ),
            oil_return_stream=ProcessStream(
                stream_id="return",
                display_name="return",
                fluid=fluid,
                mass_flow_kg_s=20.0,
                inlet=StatePoint(tag="return_in", temp_k=c_to_k(180.0), pressure_pa=300_000.0),
            ),
        )

        result = solve_thermal_oil_loop(request)

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertGreater(result.values["oil_vapor_pressure_margin_pa"].value_si, 50_000.0)
        self.assertFalse(any(w.code == "VAL-OIL-CAV" for w in result.warnings))


if __name__ == "__main__":
    unittest.main()
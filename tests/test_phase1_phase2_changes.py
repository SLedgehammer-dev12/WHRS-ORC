"""Değişiklik kapsama testleri: Phase 1 + Phase 2.

Kapsar:
- base.evaluate_dippr107_cp / _mass + provider entegrasyonu (WF + yağ)
- exhaust/oil entropy metotları
- design_drivers registry + 5 sürücü + hata yolları
- stage_solver sequential + simultaneous
- THERMO_PSEUDO_MAP genişlemesi + SDS oto-algılama
- basınç yayılımı (pressure_pa kwarg)
- film sıcaklığı korelasyonu
- ekserji metrikleri
- adaptif Q-T + spline pinch + tolerans
- domain/case_inputs geriye uyumluluk
- CALCULATION_BASIS denklem tablosu
"""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.models import (
    CompositionSpec,
    ComponentFraction,
    CompositionBasis,
    FluidKind,
    FluidSpec,
    ProcessStream,
    PropertyBackend,
    PropertyModelSpec,
    StatePoint,
)
from whrs_orc.domain.result_schema import ResultStatus
from whrs_orc.equipment.contracts import (
    BoilerConstraints,
    BoilerDesignDriver,
    BoilerDesignTarget,
    BoilerMode,
    OrcHeaterStageTarget,
    OrcScreeningHeatConstraints,
    OrcScreeningHeatMode,
    OrcScreeningHeatRequest,
    WasteHeatBoilerRequest,
)


def c_to_k(t_c: float) -> float:
    return t_c + 273.15


def _manual_exhaust(*, outlet_c: float | None = 200.0):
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
        outlet=StatePoint(tag="g_out", temp_k=c_to_k(outlet_c), pressure_pa=101325.0) if outlet_c is not None else None,
    )


def _manual_oil(*, outlet_c: float | None = 250.0, inlet_c: float = 175.0):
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
        inlet=StatePoint(tag="o_in", temp_k=c_to_k(inlet_c), pressure_pa=101325.0),
        outlet=StatePoint(tag="o_out", temp_k=c_to_k(outlet_c), pressure_pa=101325.0) if outlet_c is not None else None,
    )


def _manual_wf(*, inlet_c: float = 80.0, pressure_pa: float = 400_000.0):
    return ProcessStream(
        stream_id="wf",
        display_name="WF",
        fluid=FluidSpec(
            fluid_id="manual_wf",
            display_name="Manual WF",
            kind=FluidKind.WORKING_FLUID,
            property_model=PropertyModelSpec(
                backend_id=PropertyBackend.MANUAL,
                payload={"cp_const_j_kg_k": 2000.0},
            ),
        ),
        mass_flow_kg_s=7.5,
        inlet=StatePoint(tag="wf_in", temp_k=c_to_k(inlet_c), pressure_pa=pressure_pa),
    )


class Dippr107Tests(unittest.TestCase):
    def test_base_polynomial_values(self) -> None:
        from whrs_orc.properties.base import evaluate_dippr107_cp, evaluate_dippr107_cp_mass

        # Cp = 100 + 0.1*T (C=D=0)
        self.assertAlmostEqual(evaluate_dippr107_cp(100.0, 0.1, 0.0, 0.0, 300.0), 130.0)
        # Kübik terim katkısı
        self.assertAlmostEqual(
            evaluate_dippr107_cp(0.0, 0.0, 0.0, 1e-6, 100.0), 1.0
        )
        # Kütle bazına çevrim
        self.assertAlmostEqual(
            evaluate_dippr107_cp_mass(100.0, 0.1, 0.0, 0.0, 300.0, 0.13),
            130.0 / 0.13,
        )

    def test_working_fluid_dippr_source_and_heat(self) -> None:
        from whrs_orc.properties.working_fluid_detailed import WorkingFluidDetailedProvider

        fluid = FluidSpec(
            fluid_id="dippr_wf",
            display_name="DIPPR WF",
            kind=FluidKind.WORKING_FLUID,
            property_model=PropertyModelSpec(
                backend_id=PropertyBackend.MANUAL,
                payload={
                    "cp_dippr_a": 100.0,
                    "cp_dippr_b": 0.1,
                    "cp_dippr_c": 0.0,
                    "cp_dippr_d": 0.0,
                    "mol_weight_kg_mol": 0.134,
                },
            ),
        )
        prov = WorkingFluidDetailedProvider()
        res = prov.cp_j_kg_k(fluid, 300.0, 400_000.0)
        self.assertEqual(res.source, "manual_dippr107")
        self.assertAlmostEqual(res.value, 130.0 / 0.134, places=3)
        hg = prov.heat_gain_j_kg(fluid, 300.0, 400.0, 400_000.0)
        self.assertEqual(hg.source, "manual_dippr107")
        self.assertGreater(hg.value, 0.0)
        # solve_outlet tersine çevrilebilir
        t_out, q = prov.solve_outlet_temp_k(fluid, 300.0, hg.value, pressure_pa=400_000.0)
        self.assertAlmostEqual(t_out, 400.0, delta=2.0)

    def test_thermal_oil_dippr_source(self) -> None:
        from whrs_orc.properties.thermal_oil_detailed import ThermalOilDetailedProvider

        fluid = FluidSpec(
            fluid_id="dippr_oil",
            display_name="DIPPR Oil",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(
                backend_id=PropertyBackend.MANUAL,
                payload={
                    "cp_dippr_a": 200.0,
                    "cp_dippr_b": 0.2,
                    "cp_dippr_c": 0.0,
                    "cp_dippr_d": 0.0,
                    "mol_weight_kg_mol": 0.2,
                },
            ),
        )
        prov = ThermalOilDetailedProvider()
        res = prov.cp_j_kg_k(fluid, 400.0)
        self.assertEqual(res.source, "manual_dippr107")
        self.assertAlmostEqual(res.value, (200.0 + 0.2 * 400.0) / 0.2, places=3)
        # Basınç kwarg'ı kabul edilmeli (2.6)
        res_p = prov.cp_j_kg_k(fluid, 400.0, 400_000.0)
        self.assertAlmostEqual(res_p.value, res.value)


class EntropyTests(unittest.TestCase):
    def test_exhaust_entropy_manual_const_increases_with_t(self) -> None:
        from whrs_orc.properties.exhaust_properties import ExhaustPropertyProvider

        prov = ExhaustPropertyProvider()
        fluid = _manual_exhaust().fluid
        s_cold = prov.entropy_j_kg_k(fluid, 400.0, 101325.0).value
        s_hot = prov.entropy_j_kg_k(fluid, 700.0, 101325.0).value
        self.assertGreater(s_hot, s_cold)
        # Basınç artışı entropiyi düşürür
        s_hp = prov.entropy_j_kg_k(fluid, 700.0, 400_000.0).value
        self.assertLess(s_hp, s_hot)

    def test_exhaust_entropy_linear_and_nasa7(self) -> None:
        from whrs_orc.properties.exhaust_properties import ExhaustPropertyProvider

        prov = ExhaustPropertyProvider()
        lin = FluidSpec(
            fluid_id="lin_exh",
            display_name="Lin",
            kind=FluidKind.EXHAUST_GAS,
            property_model=PropertyModelSpec(
                backend_id=PropertyBackend.MANUAL,
                payload={"cp_a": 1000.0, "cp_b": 0.5},
            ),
        )
        r = prov.entropy_j_kg_k(lin, 500.0, 101325.0)
        self.assertEqual(r.source, "manual_correlation")
        self.assertTrue(math.isfinite(r.value))

        # NASA7 karışımı (N2 mevcutsa)
        from whrs_orc.properties.catalog import EXHAUST_COMPONENT_LIBRARY

        if "N2" not in EXHAUST_COMPONENT_LIBRARY:
            self.skipTest("N2 bileşeni katalogda yok")
        comp = CompositionSpec(
            basis=CompositionBasis.MOLE_FRACTION,
            components=[ComponentFraction(component_id="N2", fraction=1.0)],
        )
        n2 = FluidSpec(
            fluid_id="n2_exh",
            display_name="N2",
            kind=FluidKind.EXHAUST_GAS,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
            composition=comp,
        )
        r2 = prov.entropy_j_kg_k(n2, 800.0, 101325.0)
        self.assertTrue(math.isfinite(r2.value))
        r3 = prov.entropy_j_kg_k(n2, 900.0, 101325.0)
        self.assertGreater(r3.value, r2.value)

    def test_oil_entropy_increases_with_t(self) -> None:
        from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider

        prov = ThermalOilPropertyProvider()
        fluid = _manual_oil().fluid
        s1 = prov.entropy_j_kg_k(fluid, 400.0).value
        s2 = prov.entropy_j_kg_k(fluid, 500.0).value
        self.assertGreater(s2, s1)
        # Sabit cp için analitik değer: cp*ln(T2/T1)... mutlak değil fark kontrolü
        hg = prov.heat_gain_j_kg(fluid, 400.0, 500.0).value
        self.assertAlmostEqual(hg, 2200.0 * 100.0, places=3)


class DesignDriverTests(unittest.TestCase):
    def _ctx(self, driver_type, target_si, stack_c: float = 150.0):
        from whrs_orc.properties.exhaust_properties import ExhaustPropertyProvider
        from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
        from whrs_orc.solvers.design_drivers import DesignDriverContext

        req = WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.DESIGN,
            exhaust_stream=_manual_exhaust(outlet_c=None),
            oil_stream=_manual_oil(outlet_c=None),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(stack_c)),
            design_target=BoilerDesignTarget(
                design_driver=driver_type,
                target_value_si=target_si,
                target_unit_si="K",
            ),
        )
        exh = ExhaustPropertyProvider()
        oil = ThermalOilPropertyProvider()
        q_av = 10.0 * 1100.0 * (c_to_k(500.0) - c_to_k(stack_c))
        return req, exh, oil, DesignDriverContext(
            request=req,
            exhaust_provider=exh,
            oil_provider=oil,
            q_available=q_av,
            exhaust_in_k=c_to_k(500.0),
            oil_in_k=c_to_k(175.0),
            max_oil_k=None,
            stack_basis_k=c_to_k(stack_c),
            design_target=req.design_target,
        )

    def test_registry_covers_five_drivers(self) -> None:
        from whrs_orc.solvers.design_drivers import get_design_driver

        for d in (
            BoilerDesignDriver.MINIMUM_PINCH_APPROACH,
            BoilerDesignDriver.TARGET_UA,
            BoilerDesignDriver.MINIMUM_STACK_TEMPERATURE,
            BoilerDesignDriver.TARGET_BOILER_EFFICIENCY,
            BoilerDesignDriver.TARGET_OIL_OUTLET_TEMPERATURE,
        ):
            self.assertIsNotNone(get_design_driver(d), d)
        self.assertIsNone(get_design_driver(BoilerDesignDriver.TARGET_TRANSFERRED_POWER))

    def test_validate_targets(self) -> None:
        from whrs_orc.solvers.design_drivers import get_design_driver

        _, _, _, ctx = self._ctx(BoilerDesignDriver.TARGET_BOILER_EFFICIENCY, 0.5)
        eff = get_design_driver(BoilerDesignDriver.TARGET_BOILER_EFFICIENCY)
        assert eff is not None
        self.assertIsNone(eff.validate_target(0.5, ctx))
        self.assertIsNotNone(eff.validate_target(1.5, ctx))
        pinch = get_design_driver(BoilerDesignDriver.MINIMUM_PINCH_APPROACH)
        assert pinch is not None
        self.assertIsNotNone(pinch.validate_target(-1.0, ctx))
        ua = get_design_driver(BoilerDesignDriver.TARGET_UA)
        assert ua is not None
        self.assertIsNotNone(ua.validate_target(0.0, ctx))

    def test_each_driver_solves_manual_case(self) -> None:
        from whrs_orc.solvers.design_drivers import get_design_driver

        cases = [
            (BoilerDesignDriver.MINIMUM_STACK_TEMPERATURE, c_to_k(150.0)),
            (BoilerDesignDriver.TARGET_BOILER_EFFICIENCY, 0.5),
            (BoilerDesignDriver.TARGET_OIL_OUTLET_TEMPERATURE, c_to_k(220.0)),
        ]
        for dtype, target in cases:
            with self.subTest(driver=dtype):
                _, _, _, ctx = self._ctx(dtype, target)
                drv = get_design_driver(dtype)
                assert drv is not None
                res = drv.solve(ctx)
                self.assertGreater(res.q_target, 0.0)
                self.assertGreater(res.profile["ua_total_w_k"], 0.0)
                self.assertTrue(len(res.design_basis) > 0)
        # QT sürücüleri ayrı (kök çözümü içerir)
        _, _, _, ctx_p = self._ctx(BoilerDesignDriver.MINIMUM_PINCH_APPROACH, 25.0)
        res_p = get_design_driver(BoilerDesignDriver.MINIMUM_PINCH_APPROACH).solve(ctx_p)  # type: ignore
        self.assertAlmostEqual(res_p.profile["pinch_k"], 25.0, delta=1.0)

    def test_solve_design_driver_error_paths(self) -> None:
        from whrs_orc.properties.exhaust_properties import ExhaustPropertyProvider
        from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
        from whrs_orc.solvers.design_drivers import register_design_driver, solve_design_driver, BoilerDesignDriverBase

        exh, oil = ExhaustPropertyProvider(), ThermalOilPropertyProvider()
        # Hedef yok
        req = WasteHeatBoilerRequest(
            equipment_id="b", mode=BoilerMode.DESIGN,
            exhaust_stream=_manual_exhaust(outlet_c=None),
            oil_stream=_manual_oil(outlet_c=None),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0)),
        )
        with self.assertRaises(ValueError) as cm:
            solve_design_driver(req, exh, oil)
        self.assertIn("VAL-BOILER-003", str(cm.exception))
        # Kayıtsız sürücü
        req2 = WasteHeatBoilerRequest(
            equipment_id="b", mode=BoilerMode.DESIGN,
            exhaust_stream=_manual_exhaust(outlet_c=None),
            oil_stream=_manual_oil(outlet_c=None),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0)),
            design_target=BoilerDesignTarget(
                design_driver=BoilerDesignDriver.TARGET_TRANSFERRED_POWER,
                target_value_si=1e6, target_unit_si="W",
            ),
        )
        with self.assertRaises(ValueError) as cm2:
            solve_design_driver(req2, exh, oil)
        self.assertIn("VAL-BOILER-005", str(cm2.exception))

        # Özel sürücü kaydı çalışır
        class Dummy(BoilerDesignDriverBase):
            driver_type = BoilerDesignDriver.TARGET_TRANSFERRED_POWER

            def validate_target(self, target, ctx):
                return None

            def solve(self, ctx):
                from whrs_orc.solvers.design_drivers import DesignDriverResult

                prof = self._build_profile(ctx, 1000.0, ctx.exhaust_in_k, ctx.oil_in_k)
                return DesignDriverResult(
                    exhaust_out_k=ctx.exhaust_in_k - 1.0, oil_out_k=ctx.oil_in_k + 1.0,
                    q_target=1000.0, q_gas_actual=1000.0, profile=prof,
                    design_basis="dummy", warnings=[], assumptions=[],
                )

        register_design_driver(Dummy())
        try:
            out = solve_design_driver(req2, exh, oil)
            self.assertAlmostEqual(out.q_target, 1000.0)
        finally:
            # Kirliliği temizle: kayıtsız sürücüye geri döndür (yok sayılır)
            from whrs_orc.solvers import design_drivers as dd

            dd._DRIVER_REGISTRY.pop(BoilerDesignDriver.TARGET_TRANSFERRED_POWER, None)


class StageSolverTests(unittest.TestCase):
    def _request(self, n: int = 2, mode=OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE):
        # Fizibl kurgu: yağ 260->240C (20K düşüş), WF başına ~29K artış; ikinci kademede çaprazlık olmaz.
        oil = _manual_oil(outlet_c=240.0, inlet_c=260.0)
        wf = _manual_wf()
        stages = [OrcHeaterStageTarget(stage_name=f"S{i+1}", duty_fraction=1.0 / n) for i in range(n)]
        return OrcScreeningHeatRequest(
            equipment_id="orc",
            mode=mode,
            oil_hot_stream=oil,
            wf_cold_stream=wf,
            heater_stages=stages,
            constraints=OrcScreeningHeatConstraints(min_approach_delta_t_k=1.0, max_wf_outlet_temp_k=c_to_k(300.0)),
        )

    def test_sequential_two_stage_energy_split(self) -> None:
        from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
        from whrs_orc.properties.working_fluid_screening import WorkingFluidScreeningProvider
        from whrs_orc.solvers.stage_solver import solve_orc_heat_stages_sequential

        req = self._request(2)
        oil_p, wf_p = ThermalOilPropertyProvider(), WorkingFluidScreeningProvider()
        results, total, oil_out, wf_out = solve_orc_heat_stages_sequential(req, oil_provider=oil_p, wf_provider=wf_p)
        self.assertEqual(len(results), 2)
        self.assertAlmostEqual(sum(r.q_stage_w for r in results), total, places=3)
        # Süreklilik: kademe çıkışları bir sonraki girişe eşit
        self.assertAlmostEqual(results[1].oil_in_k, results[0].oil_out_k, places=6)
        self.assertAlmostEqual(results[1].wf_in_k, results[0].wf_out_k, places=6)
        self.assertLess(oil_out, c_to_k(260.0))

    def test_sequential_error_paths(self) -> None:
        from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
        from whrs_orc.properties.working_fluid_screening import WorkingFluidScreeningProvider
        from whrs_orc.solvers.stage_solver import solve_orc_heat_stages_sequential

        oil_p, wf_p = ThermalOilPropertyProvider(), WorkingFluidScreeningProvider()
        # Kademe yok
        req = self._request(2)
        req.heater_stages = []
        with self.assertRaises(ValueError) as cm:
            solve_orc_heat_stages_sequential(req, oil_provider=oil_p, wf_provider=wf_p)
        self.assertIn("VAL-ORC-011", str(cm.exception))
        # Kesir toplamı bozuk
        req = self._request(2)
        req.heater_stages[0].duty_fraction = 0.9
        with self.assertRaises(ValueError) as cm2:
            solve_orc_heat_stages_sequential(req, oil_provider=oil_p, wf_provider=wf_p)
        self.assertIn("VAL-ORC-009", str(cm2.exception))

    def test_simultaneous_fallback_and_manual_convergence(self) -> None:
        from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
        from whrs_orc.properties.working_fluid_screening import WorkingFluidScreeningProvider
        from whrs_orc.solvers.stage_solver import solve_orc_heat_stages_simultaneous

        oil_p, wf_p = ThermalOilPropertyProvider(), WorkingFluidScreeningProvider()
        # Diğer modda sequential'e devreder
        req = self._request(1, mode=OrcScreeningHeatMode.KNOWN_ORC_HEAT_INPUT)
        req.heater_stages = [OrcHeaterStageTarget(stage_name="H", heat_input_w=100_000.0)]
        res, total, _, _ = solve_orc_heat_stages_simultaneous(req, oil_provider=oil_p, wf_provider=wf_p)
        self.assertEqual(len(res), 1)
        self.assertGreater(total, 0.0)
        # Manuel 2 kademe simultaneous yakınsar ve toplam ısı hedefe uyar
        req2 = self._request(2)
        res2, total2, oil_out2, _ = solve_orc_heat_stages_simultaneous(req2, oil_provider=oil_p, wf_provider=wf_p)
        self.assertEqual(len(res2), 2)
        expected = 20.0 * 2200.0 * (c_to_k(260.0) - c_to_k(240.0))
        self.assertAlmostEqual(total2, expected, delta=expected * 0.05)


class ThermoMapTests(unittest.TestCase):
    def test_expanded_map_entries_and_fractions(self) -> None:
        from whrs_orc.properties.thermal_oil_detailed import THERMO_PSEUDO_MAP

        for key in ("therminol_66", "marlotherm_n", "dowtherm_a", "syltherm_800", "paratherm_nf"):
            self.assertIn(key, THERMO_PSEUDO_MAP)
            fracs = [f for _, f in THERMO_PSEUDO_MAP[key]]
            self.assertAlmostEqual(sum(fracs), 1.0, places=6)

    def test_sds_auto_detect_payload_and_metadata(self) -> None:
        from whrs_orc.properties.thermal_oil_detailed import (
            ThermalOilDetailedProvider,
            _auto_detect_thermal_oil_composition,
        )

        fluid = FluidSpec(
            fluid_id="custom_oil", display_name="Custom Oil", kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(
                backend_id=PropertyBackend.CORRELATION,
                payload={"sds_composition": [
                    {"name": "biphenyl", "fraction": 0.3},
                    {"name": "diphenyl oxide", "fraction": 0.9},
                ]},
            ),
        )
        comp = _auto_detect_thermal_oil_composition(fluid)
        assert comp is not None
        self.assertAlmostEqual(sum(f for _, f in comp), 1.0, places=9)
        # Normalizasyon: 0.3+0.9=1.2 -> 0.25/0.75
        self.assertAlmostEqual(comp[0][1], 0.25, places=6)

        fluid2 = FluidSpec(
            fluid_id="x", display_name="X", kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
            metadata={"sds_composition": [{"name": "biphenyl", "fraction": 0.5}, {"name": "diphenyl oxide", "fraction": 0.5}]},
        )
        comp2 = _auto_detect_thermal_oil_composition(fluid2)
        assert comp2 is not None
        self.assertEqual(len(comp2), 2)

        fluid3 = FluidSpec(
            fluid_id="y", display_name="Y", kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        self.assertIsNone(_auto_detect_thermal_oil_composition(fluid3))
        # _thermo_components önceliği: payload thermo_name > map > sds
        prov = ThermalOilDetailedProvider()
        self.assertEqual(prov._thermo_components(fluid)[0][0], "biphenyl")


class PressurePropagationTests(unittest.TestCase):
    def test_oil_cp_accepts_pressure_kwarg(self) -> None:
        from whrs_orc.properties.thermal_oil_detailed import ThermalOilDetailedProvider
        from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider

        fluid = _manual_oil().fluid
        for prov in (ThermalOilPropertyProvider(), ThermalOilDetailedProvider()):
            with self.subTest(prov=type(prov).__name__):
                a = prov.cp_j_kg_k(fluid, 450.0).value
                b = prov.cp_j_kg_k(fluid, 450.0, 400_000.0).value
                self.assertAlmostEqual(a, b)

    def test_loop_rated_loss_with_pressure(self) -> None:
        from whrs_orc.equipment.thermal_oil_loop import solve_thermal_oil_loop
        from whrs_orc.equipment.contracts import ThermalOilLoopMode, ThermalOilLoopRequest

        supply = _manual_oil(outlet_c=None, inlet_c=260.0)
        ret = _manual_oil(outlet_c=None, inlet_c=180.0)
        req = ThermalOilLoopRequest(
            equipment_id="loop", mode=ThermalOilLoopMode.RATED_HEAT_LOSS,
            oil_supply_stream=supply, oil_return_stream=ret,
            parameters={"line_heat_loss_fraction": 0.01},
        )
        res = solve_thermal_oil_loop(req)
        self.assertFalse(res.blocked_state.blocked)


class FilmCorrelationTests(unittest.TestCase):
    def test_film_uses_new_correlation_message(self) -> None:
        from whrs_orc.equipment.waste_heat_boiler import solve_waste_heat_boiler
        from whrs_orc.domain.models import FluidLimitSpec

        oil = _manual_oil()
        oil.fluid.limits = FluidLimitSpec(max_bulk_temp_k=c_to_k(400.0), max_film_temp_k=c_to_k(350.0))
        req = WasteHeatBoilerRequest(
            equipment_id="b", mode=BoilerMode.PERFORMANCE,
            exhaust_stream=_manual_exhaust(), oil_stream=oil,
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0)),
        )
        res = solve_waste_heat_boiler(req)
        asm = [a for a in res.assumptions if a.code == "ASM-OIL-FILM"]
        self.assertEqual(len(asm), 1)
        self.assertIn("T_film = T_oil_bulk", asm[0].message)
        # Beklenen değer: oil_bulk=(175+250)/2=212.5C, gas=500C -> 212.5+0.3*(287.5)=298.75C
        self.assertIn("T_gas_hot=500.0C", asm[0].message)
        self.assertIn("T_oil_bulk=212.5C", asm[0].message)

    def test_film_warning_when_limit_low(self) -> None:
        from whrs_orc.equipment.waste_heat_boiler import solve_waste_heat_boiler
        from whrs_orc.domain.models import FluidLimitSpec

        oil = _manual_oil()
        oil.fluid.limits = FluidLimitSpec(max_bulk_temp_k=c_to_k(400.0), max_film_temp_k=c_to_k(200.0))
        req = WasteHeatBoilerRequest(
            equipment_id="b", mode=BoilerMode.PERFORMANCE,
            exhaust_stream=_manual_exhaust(), oil_stream=oil,
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0)),
        )
        res = solve_waste_heat_boiler(req)
        self.assertEqual(res.status, ResultStatus.WARNING)
        self.assertTrue(any(w.code == "VAL-OIL-FILM" for w in res.warnings))


class ExergyMetricTests(unittest.TestCase):
    def test_exergy_bounds_and_ambient_sensitivity(self) -> None:
        from whrs_orc.equipment.waste_heat_boiler import solve_waste_heat_boiler

        def run(ambient: float):
            req = WasteHeatBoilerRequest(
                equipment_id="b", mode=BoilerMode.PERFORMANCE,
                exhaust_stream=_manual_exhaust(), oil_stream=_manual_oil(),
                constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), ambient_temp_k=ambient),
            )
            return solve_waste_heat_boiler(req)

        r0 = run(298.15)
        self.assertIn("exergy_destruction_w", r0.values)
        self.assertIn("exergy_efficiency", r0.values)
        self.assertGreaterEqual(r0.values["exergy_destruction_w"].value_si, 0.0)
        self.assertGreater(r0.values["exergy_efficiency"].value_si, 0.0)
        self.assertLessEqual(r0.values["exergy_efficiency"].value_si, 1.0)
        r1 = run(320.0)
        self.assertNotAlmostEqual(
            r0.values["exergy_destruction_w"].value_si,
            r1.values["exergy_destruction_w"].value_si,
        )


class AdaptiveQTTests(unittest.TestCase):
    def test_adaptive_ge_fixed_and_spline_le_discrete(self) -> None:
        from whrs_orc.equipment.waste_heat_boiler import (
            _build_qt_profile,
            _spline_pinch_detection,
            _pchip_minimum,
        )
        from whrs_orc.properties.exhaust_properties import ExhaustPropertyProvider
        from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider

        req = WasteHeatBoilerRequest(
            equipment_id="b", mode=BoilerMode.PERFORMANCE,
            exhaust_stream=_manual_exhaust(), oil_stream=_manual_oil(),
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0)),
        )
        exh, oil = ExhaustPropertyProvider(), ThermalOilPropertyProvider()
        kw = dict(q_total_w=3_300_000.0, exhaust_in_k=c_to_k(500.0), oil_in_k=c_to_k(175.0), stack_min_k=c_to_k(150.0))
        pa = _build_qt_profile(req, exh, oil, **kw, adaptive=True)
        pf = _build_qt_profile(req, exh, oil, **kw, adaptive=False)
        self.assertGreaterEqual(pa["segments"], pf["segments"])
        disc = min(d for _, _, _, d in pa["boundaries"])
        self.assertLessEqual(_spline_pinch_detection(pa["boundaries"]), disc + 1e-6)
        # Düz çizgide PCHIP minimum uç değerdir
        self.assertAlmostEqual(_pchip_minimum([0.0, 1.0, 2.0], [10.0, 5.0, 0.0]), 0.0, places=6)


class ToleranceTests(unittest.TestCase):
    def test_combined_abs_rel_tolerance(self) -> None:
        from whrs_orc.solvers.numeric import bounded_root

        # Büyük hedefte göreli tolerans baskın
        x, v = bounded_root(lambda t: 1e6 * t, 0.0, 2.0, 1e6, tolerance=1.0, rel_tolerance=1e-3)
        self.assertAlmostEqual(v, 1e6, delta=1001.0)
        # Küçük hedefte mutlak tolerans baskın
        x2, v2 = bounded_root(lambda t: 2.0 * t, 0.0, 1.0, 1e-3, tolerance=1e-6, rel_tolerance=1e-6)
        self.assertAlmostEqual(v2, 1e-3, delta=2e-6)


class CaseInputsWrapperTests(unittest.TestCase):
    def test_kwargs_init_and_property_proxy(self) -> None:
        from whrs_orc.domain.case_inputs import ScreeningCaseInputs

        inp = ScreeningCaseInputs(exhaust_mass_flow_kg_s=12.5, case_name="T1")
        self.assertAlmostEqual(inp.exhaust_mass_flow_kg_s, 12.5)
        self.assertAlmostEqual(inp.physics.exhaust_mass_flow_kg_s, 12.5)
        self.assertEqual(inp.case_name, "T1")
        inp.oil_inlet_temp_c = 190.0
        self.assertAlmostEqual(inp.physics.oil_inlet_temp_c, 190.0)

    def test_from_legacy_and_to_dict(self) -> None:
        from whrs_orc.domain.case_inputs import ScreeningCaseInputs
        from whrs_orc.solvers.screening_case import ScreeningCaseInputs as Legacy

        legacy = Legacy()
        legacy.exhaust_mass_flow_kg_s = 9.0
        legacy.case_name = "L"
        wrapped = ScreeningCaseInputs.from_legacy(legacy)
        self.assertAlmostEqual(wrapped.exhaust_mass_flow_kg_s, 9.0)
        self.assertEqual(wrapped.case_name, "L")
        d = wrapped.to_legacy_dict()
        self.assertAlmostEqual(d["exhaust_mass_flow_kg_s"], 9.0)
        self.assertEqual(d["case_name"], "L")


class CalculationBasisTableTests(unittest.TestCase):
    def test_equation_table_present(self) -> None:
        text = (PROJECT_ROOT / "CALCULATION_BASIS.md").read_text(encoding="utf-8")
        self.assertIn("Equation reference table", text)
        self.assertIn("exergy", text.lower())
        self.assertIn("DIPPR", text)
        self.assertIn("PCHIP", text)
        self.assertIn("thermo_dippr", text)
        self.assertIn("manual_dippr107", text)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.models import (
    FluidKind,
    FluidSpec,
    ProcessStream,
    PropertyBackend,
    PropertyModelSpec,
    StatePoint,
)
from whrs_orc.domain.result_schema import ResultStatus
from whrs_orc.equipment.contracts import (
    BoilerMode,
    OrcDetailedCycleConstraints,
    OrcDetailedCycleMode,
    OrcDetailedCycleRequest,
    ThermalOilLoopMode,
    WasteHeatBoilerRequest,
    BoilerConstraints,
    ThermalOilLoopRequest,
)
from whrs_orc.equipment.orc_detailed_cycle import solve_orc_detailed_cycle
from whrs_orc.equipment.thermal_oil_loop import solve_thermal_oil_loop
from whrs_orc.equipment.waste_heat_boiler import solve_waste_heat_boiler
from whrs_orc.properties.catalog import backend_status
from whrs_orc.properties.working_fluid_detailed import WorkingFluidDetailedProvider
from whrs_orc.solvers.detailed_orc_case import solve_detailed_orc_from_upstream
from whrs_orc.ui.presets import DEFAULT_EXHAUST_COMPOSITION
from whrs_orc.domain.models import ComponentFraction, CompositionSpec


def _coolprop_fluid(fluid_id: str, coolprop_name: str | None = None) -> FluidSpec:
    metadata = {"coolprop_name": coolprop_name} if coolprop_name else {}
    return FluidSpec(
        fluid_id=fluid_id,
        display_name=coolprop_name or fluid_id,
        kind=FluidKind.WORKING_FLUID,
        property_model=PropertyModelSpec(backend_id=PropertyBackend.COOLPROP),
        metadata=metadata,
    )


def _manual_oil_stream(*, temp_c: float, mass_flow_kg_s: float = 20.0) -> ProcessStream:
    return ProcessStream(
        stream_id="oil_hot",
        display_name="Manual Oil",
        fluid=FluidSpec(
            fluid_id="Manual Oil",
            display_name="Manual Oil",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(
                backend_id=PropertyBackend.MANUAL,
                payload={"cp_const_j_kg_k": 2200.0, "density_kg_m3": 880.0},
            ),
        ),
        mass_flow_kg_s=mass_flow_kg_s,
        inlet=StatePoint(tag="oil_in", temp_k=temp_c + 273.15, pressure_pa=300_000.0),
    )


class TestOrcDetailedCycleGuardrails:
    def test_manual_fluid_blocked_without_silent_fallback(self) -> None:
        manual_wf = FluidSpec(
            fluid_id="manual_wf",
            display_name="Manual WF",
            kind=FluidKind.WORKING_FLUID,
            property_model=PropertyModelSpec(
                backend_id=PropertyBackend.MANUAL,
                payload={"cp_const_j_kg_k": 2000.0},
            ),
        )
        result = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_det",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=manual_wf,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                q_orc_heat_input_w=2_000_000.0,
            )
        )
        assert result.blocked_state.blocked is True
        assert result.blocked_state.code == "VAL-PROP-001"

    def test_missing_coolprop_returns_structured_blocked_result(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "whrs_orc.equipment.orc_detailed_cycle.backend_status",
            lambda: {"cantera": False, "coolprop": False, "thermo": False, "chemicals": False, "ht": False, "fluids": False},
        )
        result = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_det",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=_coolprop_fluid("cyclopentane", "Cyclopentane"),
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                q_orc_heat_input_w=2_000_000.0,
            )
        )
        assert result.status is ResultStatus.BLOCKED
        assert result.blocked_state.blocked is True
        assert result.blocked_state.code == "VAL-PROP-001"
        assert result.blocked_state.suggested_action is not None

    def test_invalid_pressures_and_bounds_blocked(self) -> None:
        fluid = _coolprop_fluid("cyclopentane", "Cyclopentane")
        res_pres = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_det",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=fluid,
                evaporator_pressure_pa=150_000.0,
                condenser_pressure_pa=200_000.0,
                q_orc_heat_input_w=1_000_000.0,
            )
        )
        assert res_pres.blocked_state.blocked is True
        assert res_pres.blocked_state.code == "VAL-ORC-PRES"

        res_eff = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_det",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=fluid,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                turbine_isentropic_efficiency=1.2,
                q_orc_heat_input_w=1_000_000.0,
            )
        )
        assert res_eff.blocked_state.blocked is True
        assert res_eff.blocked_state.code == "VAL-ORC-EFF"

        res_heat = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_det",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=fluid,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                q_orc_heat_input_w=-100.0,
            )
        )
        assert res_heat.blocked_state.blocked is True
        assert res_heat.blocked_state.code == "VAL-ORC-004"


@pytest.mark.skipif(not backend_status()["coolprop"], reason="CoolProp is required for phase-aware ORC tests")
class TestPhaseAwareOrcCycle:
    def test_saturation_ps_ph_and_fluid_classification(self) -> None:
        from CoolProp.CoolProp import PropsSI

        provider = WorkingFluidDetailedProvider()
        cyclo = _coolprop_fluid("cyclopentane", "Cyclopentane")
        r245fa = _coolprop_fluid("r245fa", "R245fa")
        water = _coolprop_fluid("water", "Water")

        sat = provider.saturation_properties(cyclo, 1_400_000.0)
        assert sat.t_sat_k == pytest.approx(PropsSI("T", "P", 1_400_000.0, "Q", 0, "Cyclopentane"), rel=1e-6)
        assert sat.h_fg_j_kg == pytest.approx(
            PropsSI("H", "P", 1_400_000.0, "Q", 1, "Cyclopentane") - PropsSI("H", "P", 1_400_000.0, "Q", 0, "Cyclopentane"),
            rel=1e-6,
        )

        cls_cyclo, ds_cyclo = provider.classify_fluid_slope(cyclo, 1_400_000.0)
        cls_r245, _ = provider.classify_fluid_slope(r245fa, 1_400_000.0)
        cls_water, ds_water = provider.classify_fluid_slope(water, 1_400_000.0)
        assert cls_cyclo == "dry" and ds_cyclo > 0.5
        assert cls_r245 == "isentropic"
        assert cls_water == "wet" and ds_water < -0.5

        st_ref = provider.state(cyclo, sat.t_sat_k + 15.0, 1_400_000.0)
        st_ps = provider.state_ps(cyclo, 1_400_000.0, st_ref.entropy_j_kg_k)
        st_ph = provider.state_ph(cyclo, 1_400_000.0, st_ref.enthalpy_j_kg)
        assert st_ps.temp_k == pytest.approx(st_ref.temp_k, abs=1e-3)
        assert st_ph.temp_k == pytest.approx(st_ref.temp_k, abs=1e-3)

    def test_simple_cyclopentane_roundtrip_and_first_law(self) -> None:
        fluid = _coolprop_fluid("cyclopentane", "Cyclopentane")
        res_heat = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_det",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=fluid,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                superheat_delta_t_k=15.0,
                subcooling_delta_t_k=2.0,
                q_orc_heat_input_w=3_000_000.0,
                fan_acc_power_w=50_000.0,
                aux_power_w=10_000.0,
                q_exhaust_available_w=5_000_000.0,
            )
        )
        assert res_heat.blocked_state.blocked is False
        assert res_heat.status is ResultStatus.SUCCESS
        assert res_heat.metadata["fluid_classification"] == "dry"

        m_wf = res_heat.values["wf_mass_flow_kg_s"].value_si
        res_flow = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_det",
                mode=OrcDetailedCycleMode.SOLVE_FROM_MASS_FLOW,
                working_fluid=fluid,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                superheat_delta_t_k=15.0,
                subcooling_delta_t_k=2.0,
                wf_mass_flow_kg_s=m_wf,
                fan_acc_power_w=50_000.0,
                aux_power_w=10_000.0,
                q_exhaust_available_w=5_000_000.0,
            )
        )
        assert res_flow.values["q_orc_absorbed_w"].value_si == pytest.approx(3_000_000.0, rel=1e-6)
        assert res_flow.values["gross_electric_power_w"].value_si == pytest.approx(
            res_heat.values["gross_electric_power_w"].value_si, rel=1e-6
        )

        q_sum = (
            res_heat.values["q_preheater_w"].value_si
            + res_heat.values["q_evaporator_w"].value_si
            + res_heat.values["q_superheater_w"].value_si
        )
        assert q_sum == pytest.approx(3_000_000.0, rel=1e-6)
        assert abs(res_heat.values["cycle_energy_residual_w"].value_si) < 1.0
        eta_th = res_heat.values["eta_orc_thermal"].value_si
        eta_carnot = res_heat.values["eta_carnot_ref"].value_si
        assert 0.0 < eta_th < eta_carnot
        assert res_heat.values["net_electric_power_w"].value_si < res_heat.values["gross_electric_power_w"].value_si
        assert len(res_heat.tables["state_points"]) == 6

    def test_recuperator_improves_efficiency_and_blocks_pinch_violation(self) -> None:
        fluid = _coolprop_fluid("cyclopentane", "Cyclopentane")
        simple = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_simple",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=fluid,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                superheat_delta_t_k=15.0,
                recuperator_effectiveness=0.0,
                q_orc_heat_input_w=3_000_000.0,
            )
        )
        recup = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_recup",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=fluid,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                superheat_delta_t_k=15.0,
                recuperator_effectiveness=0.75,
                q_orc_heat_input_w=3_000_000.0,
            )
        )
        assert recup.blocked_state.blocked is False
        assert recup.metadata["recuperated"] is True
        assert recup.values["q_recuperator_w"].value_si > 0.0
        assert recup.values["eta_orc_thermal"].value_si > simple.values["eta_orc_thermal"].value_si
        assert len(recup.tables["state_points"]) == 8

        blocked_recup = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_recup_bad",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=fluid,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                superheat_delta_t_k=15.0,
                recuperator_effectiveness=0.98,
                constraints=OrcDetailedCycleConstraints(min_recuperator_pinch_k=10.0),
                q_orc_heat_input_w=3_000_000.0,
            )
        )
        assert blocked_recup.blocked_state.blocked is True
        assert blocked_recup.blocked_state.code == "VAL-HX-003"

    def test_wet_fluid_turbine_exit_blocked(self) -> None:
        water = _coolprop_fluid("water", "Water")
        res = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="steam_wet",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=water,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                superheat_delta_t_k=15.0,
                q_orc_heat_input_w=2_000_000.0,
                constraints=OrcDetailedCycleConstraints(min_turbine_exit_quality=0.95),
            )
        )
        assert res.blocked_state.blocked is True
        assert res.blocked_state.code == "VAL-ORC-WET"

    def test_supercritical_pressure_blocked(self) -> None:
        r245fa = _coolprop_fluid("r245fa", "R245fa")
        res = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="r245fa_supercrit",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=r245fa,
                evaporator_pressure_pa=4_000_000.0,
                condenser_pressure_pa=200_000.0,
                q_orc_heat_input_w=1_500_000.0,
            )
        )
        assert res.blocked_state.blocked is True
        assert res.blocked_state.code == "VAL-ORC-SUBCRIT"

    def test_coupled_oil_pinch_check_pass_and_block(self) -> None:
        cyclo = _coolprop_fluid("cyclopentane", "Cyclopentane")
        feasible = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_coupled_ok",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=cyclo,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                superheat_delta_t_k=15.0,
                q_orc_heat_input_w=2_500_000.0,
                oil_hot_stream=_manual_oil_stream(temp_c=250.0, mass_flow_kg_s=20.0),
                constraints=OrcDetailedCycleConstraints(min_heater_pinch_k=5.0),
            )
        )
        assert feasible.blocked_state.blocked is False
        assert feasible.values["pinch_evaporator_k"].value_si > 5.0
        assert feasible.values["min_heater_pinch_k"].value_si > 5.0

        too_cold_oil = solve_orc_detailed_cycle(
            OrcDetailedCycleRequest(
                equipment_id="orc_coupled_pinch",
                mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
                working_fluid=cyclo,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                superheat_delta_t_k=15.0,
                q_orc_heat_input_w=2_500_000.0,
                oil_hot_stream=_manual_oil_stream(temp_c=185.0, mass_flow_kg_s=20.0),
                constraints=OrcDetailedCycleConstraints(min_heater_pinch_k=5.0),
            )
        )
        assert too_cold_oil.blocked_state.blocked is True
        assert too_cold_oil.blocked_state.code == "VAL-HX-003"

    def test_upstream_chaining_from_boiler_and_loop(self) -> None:
        exhaust_stream = ProcessStream(
            stream_id="exhaust",
            display_name="Exhaust",
            fluid=FluidSpec(
                fluid_id="exhaust",
                display_name="Exhaust",
                kind=FluidKind.EXHAUST_GAS,
                property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
                composition=CompositionSpec(
                    components=[ComponentFraction(cid, frac) for cid, frac in DEFAULT_EXHAUST_COMPOSITION]
                ),
            ),
            mass_flow_kg_s=10.0,
            inlet=StatePoint(tag="exh_in", temp_k=500.0 + 273.15, pressure_pa=101_325.0),
            outlet=StatePoint(tag="exh_out", temp_k=200.0 + 273.15, pressure_pa=101_325.0),
        )
        oil_stream = ProcessStream(
            stream_id="oil",
            display_name="Manual Oil",
            fluid=FluidSpec(
                fluid_id="Manual Oil",
                display_name="Manual Oil",
                kind=FluidKind.THERMAL_OIL,
                property_model=PropertyModelSpec(
                    backend_id=PropertyBackend.MANUAL,
                    payload={"cp_const_j_kg_k": 2266.0, "density_kg_m3": 880.0},
                ),
            ),
            mass_flow_kg_s=20.0,
            inlet=StatePoint(tag="oil_in", temp_k=175.0 + 273.15, pressure_pa=300_000.0),
            outlet=StatePoint(tag="oil_out", temp_k=250.0 + 273.15, pressure_pa=300_000.0),
        )
        boiler_res = solve_waste_heat_boiler(
            WasteHeatBoilerRequest(
                equipment_id="boiler",
                mode=BoilerMode.PERFORMANCE,
                exhaust_stream=exhaust_stream,
                oil_stream=oil_stream,
                constraints=BoilerConstraints(stack_min_temp_k=150.0 + 273.15),
            )
        )
        assert not boiler_res.blocked_state.blocked

        resolved_oil = boiler_res.solved_streams["resolved_oil_stream"]
        loop_res = solve_thermal_oil_loop(
            ThermalOilLoopRequest(
                equipment_id="loop",
                mode=ThermalOilLoopMode.ADIABATIC_LINK,
                oil_supply_stream=ProcessStream(
                    stream_id="oil_sup",
                    display_name="Oil Supply",
                    fluid=resolved_oil.fluid,
                    mass_flow_kg_s=resolved_oil.mass_flow_kg_s,
                    inlet=resolved_oil.outlet,
                ),
                oil_return_stream=ProcessStream(
                    stream_id="oil_ret",
                    display_name="Oil Return",
                    fluid=resolved_oil.fluid,
                    mass_flow_kg_s=resolved_oil.mass_flow_kg_s,
                    inlet=StatePoint(tag="oil_ret_in", temp_k=175.0 + 273.15, pressure_pa=300_000.0),
                ),
                parameters={"line_pressure_drop_pa": 50_000.0, "pump_efficiency": 0.75},
            )
        )
        assert not loop_res.blocked_state.blocked

        detailed_res = solve_detailed_orc_from_upstream(
            boiler_res,
            loop_res,
            working_fluid=_coolprop_fluid("cyclopentane", "Cyclopentane"),
            evaporator_pressure_pa=1_400_000.0,
            condenser_pressure_pa=150_000.0,
            superheat_delta_t_k=15.0,
            recuperator_effectiveness=0.5,
            oil_return_temp_k=175.0 + 273.15,
        )
        assert not detailed_res.blocked_state.blocked
        assert detailed_res.values["eta_system_gross"].value_si > 0.0
        assert detailed_res.values["eta_system_net"].value_si < detailed_res.values["eta_system_gross"].value_si
        assert detailed_res.values["min_heater_pinch_k"].value_si > 0.0

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.models import (
    ComponentFraction,
    CompositionSpec,
    FluidKind,
    FluidLimitSpec,
    FluidSpec,
    ProcessStream,
    PropertyBackend,
    PropertyModelSpec,
    StatePoint,
)
from whrs_orc.equipment.contracts import (
    BoilerConstraints,
    BoilerDesignDriver,
    BoilerDesignTarget,
    BoilerMode,
    OrcDetailedCycleMode,
    OrcDetailedCycleRequest,
    WasteHeatBoilerRequest,
)
from whrs_orc.equipment.orc_detailed_cycle import solve_orc_detailed_cycle
from whrs_orc.equipment.waste_heat_boiler import solve_waste_heat_boiler
from whrs_orc.properties.catalog import backend_status
from whrs_orc.ui.presets import DEFAULT_EXHAUST_COMPOSITION


@settings(max_examples=25, deadline=None)
@given(
    t_exh_in_c=st.floats(min_value=360.0, max_value=620.0),
    t_oil_in_c=st.floats(min_value=110.0, max_value=210.0),
    eta_target=st.floats(min_value=0.15, max_value=0.85),
    m_exh=st.floats(min_value=5.0, max_value=30.0),
    m_oil=st.floats(min_value=10.0, max_value=60.0),
)
def test_boiler_design_physical_invariants(
    t_exh_in_c: float,
    t_oil_in_c: float,
    eta_target: float,
    m_exh: float,
    m_oil: float,
) -> None:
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
        mass_flow_kg_s=m_exh,
        inlet=StatePoint(tag="exh_in", temp_k=t_exh_in_c + 273.15, pressure_pa=101_325.0),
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
                payload={"cp_const_j_kg_k": 2200.0, "density_kg_m3": 880.0},
            ),
            limits=FluidLimitSpec(max_bulk_temp_k=330.0 + 273.15),
        ),
        mass_flow_kg_s=m_oil,
        inlet=StatePoint(tag="oil_in", temp_k=t_oil_in_c + 273.15, pressure_pa=300_000.0),
    )
    result = solve_waste_heat_boiler(
        WasteHeatBoilerRequest(
            equipment_id="boiler_inv",
            mode=BoilerMode.DESIGN,
            exhaust_stream=exhaust_stream,
            oil_stream=oil_stream,
            constraints=BoilerConstraints(stack_min_temp_k=150.0 + 273.15, max_oil_bulk_temp_k=330.0 + 273.15),
            design_target=BoilerDesignTarget(
                design_driver=BoilerDesignDriver.TARGET_BOILER_EFFICIENCY,
                target_value_si=eta_target,
                target_unit_si="1",
            ),
        )
    )
    if result.blocked_state.blocked:
        return

    q_avail = result.values["q_exhaust_available_w"].value_si
    q_trans = result.values["q_boiler_transferred_w"].value_si
    eta_boiler = result.values["eta_boiler"].value_si
    min_dt = result.values["min_delta_t_k"].value_si
    closure_ratio = result.values["closure_ratio"].value_si

    assert q_trans <= q_avail + 1.0
    assert min_dt > 0.0
    assert abs(closure_ratio) < 1e-3
    assert 0.0 <= eta_boiler <= 1.0


@pytest.mark.skipif(not backend_status()["coolprop"], reason="CoolProp is required for detailed ORC invariant tests")
@settings(max_examples=25, deadline=None)
@given(
    fluid_pair=st.sampled_from([("cyclopentane", "Cyclopentane"), ("r245fa", "R245fa")]),
    p_evap_bar=st.floats(min_value=6.0, max_value=22.0),
    p_cond_bar=st.floats(min_value=1.2, max_value=3.0),
    superheat_k=st.floats(min_value=2.0, max_value=25.0),
    eta_turb=st.floats(min_value=0.65, max_value=0.90),
    eta_pump=st.floats(min_value=0.60, max_value=0.88),
)
def test_detailed_orc_physical_invariants(
    fluid_pair: tuple[str, str],
    p_evap_bar: float,
    p_cond_bar: float,
    superheat_k: float,
    eta_turb: float,
    eta_pump: float,
) -> None:
    fid, cp_name = fluid_pair
    fluid = FluidSpec(
        fluid_id=fid,
        display_name=cp_name,
        kind=FluidKind.WORKING_FLUID,
        property_model=PropertyModelSpec(backend_id=PropertyBackend.COOLPROP),
        metadata={"coolprop_name": cp_name},
    )
    result = solve_orc_detailed_cycle(
        OrcDetailedCycleRequest(
            equipment_id="orc_inv",
            mode=OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT,
            working_fluid=fluid,
            evaporator_pressure_pa=p_evap_bar * 1e5,
            condenser_pressure_pa=p_cond_bar * 1e5,
            superheat_delta_t_k=superheat_k,
            subcooling_delta_t_k=1.0,
            turbine_isentropic_efficiency=eta_turb,
            pump_isentropic_efficiency=eta_pump,
            q_orc_heat_input_w=2_000_000.0,
        )
    )
    if result.blocked_state.blocked:
        return

    q_abs = result.values["q_orc_absorbed_w"].value_si
    q_zones = (
        result.values["q_preheater_w"].value_si
        + result.values["q_evaporator_w"].value_si
        + result.values["q_superheater_w"].value_si
    )
    residual = abs(result.values["cycle_energy_residual_w"].value_si)
    eta_th = result.values["eta_orc_thermal"].value_si
    eta_carnot = result.values["eta_carnot_ref"].value_si
    w_turb = result.values["w_turbine_shaft_w"].value_si
    p_gross = result.values["gross_electric_power_w"].value_si
    p_net = result.values["net_electric_power_w"].value_si
    bwr = result.values["back_work_ratio"].value_si

    assert residual < 1e-3 * q_abs
    assert q_zones == pytest.approx(q_abs, rel=1e-6)
    assert 0.0 < eta_th < eta_carnot
    assert p_net <= p_gross <= w_turb
    assert 0.0 < bwr < 1.0

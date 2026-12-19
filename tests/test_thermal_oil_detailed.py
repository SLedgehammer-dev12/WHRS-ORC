import pytest

from whrs_orc.properties.catalog import backend_status

from whrs_orc.domain.models import FluidKind, FluidSpec, PropertyBackend, PropertyModelSpec
from whrs_orc.properties.thermal_oil_detailed import ThermalOilDetailedProvider
from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider


class TestThermalOilDetailedProvider:
    @pytest.mark.skipif(not backend_status()["thermo"], reason="thermo is not installed")
    def test_cp_dowtherm_a_thermo_vs_catalog(self):
        base = ThermalOilPropertyProvider()
        detailed = ThermalOilDetailedProvider()
        fluid = FluidSpec(
            fluid_id="dowtherm_a",
            display_name="Dowtherm A",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        # Moderate T where DIPPR is reliable (127C = 400K)
        T = 127.0 + 273.15
        cp_base = base.cp_j_kg_k(fluid, T).value
        cp_det = detailed.cp_j_kg_k(fluid, T).value
        assert 1000 < cp_det < 4000
        res = detailed.cp_j_kg_k(fluid, T)
        assert res.source == "thermo_dippr"
        assert base.cp_j_kg_k(fluid, T).source == "correlation"
        # High T (350C) may fallback to correlation due to vapor extrapolation; ensure fallback still reasonable
        T_high = 350.0 + 273.15
        res_high = detailed.cp_j_kg_k(fluid, T_high)
        assert res_high.source in {"thermo_dippr", "correlation"}
        assert 1000 < res_high.value < 4000

    def test_cp_fallback_for_unknown_oil(self):
        detailed = ThermalOilDetailedProvider()
        fluid = FluidSpec(
            fluid_id="kunlun_l_qb300",
            display_name="Kunlun L-QB300",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        T = 250 + 273.15
        res = detailed.cp_j_kg_k(fluid, T)
        # No thermo mapping, fallback to correlation
        assert res.source == "correlation"
        assert 1000 < res.value < 4000

    def test_density_viscosity_conductivity_detailed(self):
        detailed = ThermalOilDetailedProvider()
        fluid = FluidSpec(
            fluid_id="dowtherm_a",
            display_name="Dowtherm A",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        T = 300 + 273.15
        rho = detailed.density_kg_m3_detailed(fluid, T)
        mu = detailed.dynamic_viscosity_pa_s_detailed(fluid, T)
        k = detailed.thermal_conductivity_w_mk_detailed(fluid, T)
        # Should return values via thermo for dowtherm_a
        assert rho is not None and 500 < rho < 1500
        assert mu is not None and 1e-5 < mu < 0.01
        assert k is not None and 0.05 < k < 0.3

    def test_prandtl_and_htc(self):
        detailed = ThermalOilDetailedProvider()
        fluid = FluidSpec(
            fluid_id="dowtherm_a",
            display_name="Dowtherm A",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        T = 300 + 273.15
        pr = detailed.prandtl_number(fluid, T)
        assert pr is not None
        assert 1 < pr < 100
        htc = detailed.heat_transfer_coefficient_w_m2k(fluid, T, velocity_m_s=1.0, hydraulic_diameter_m=0.02)
        assert htc is not None
        assert 100 < htc < 10000

    def test_heat_gain_integration_consistency(self):
        base = ThermalOilPropertyProvider()
        detailed = ThermalOilDetailedProvider()
        fluid = FluidSpec(
            fluid_id="dowtherm_a",
            display_name="Dowtherm A",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        inlet = 200 + 273.15
        outlet = 250 + 273.15
        hg_base = base.heat_gain_j_kg(fluid, inlet, outlet).value
        hg_det = detailed.heat_gain_j_kg(fluid, inlet, outlet).value
        # Both should be positive and similar order but detailed may differ due to thermo cp
        assert hg_base > 0
        assert hg_det > 0
        assert abs(hg_det - hg_base) / hg_base < 0.3  # within 30% for screening

    def test_solve_outlet(self):
        detailed = ThermalOilDetailedProvider()
        fluid = FluidSpec(
            fluid_id="dowtherm_a",
            display_name="Dowtherm A",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        inlet = 200 + 273.15
        target = 50000.0  # 50kJ/kg
        T_out, achieved = detailed.solve_outlet_temp_k(fluid, inlet, target)
        assert achieved == pytest.approx(target, rel=0.01)
        assert T_out > inlet

    def test_state(self):
        detailed = ThermalOilDetailedProvider()
        fluid = FluidSpec(
            fluid_id="dowtherm_a",
            display_name="Dowtherm A",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        )
        state = detailed.state(fluid, 300 + 273.15)
        assert state.cp_j_kg_k > 1000
        assert state.rho_kg_m3 is not None

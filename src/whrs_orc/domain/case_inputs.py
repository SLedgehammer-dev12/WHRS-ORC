from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from whrs_orc.domain.models import (
    ComponentFraction,
    CompositionSpec,
    FluidKind,
    FluidLimitSpec,
    FluidSpec,
    PropertyBackend,
    PropertyModelSpec,
    StatePoint,
)
from whrs_orc.equipment.contracts import (
    BoilerConstraints,
    BoilerDesignDriver,
    BoilerDesignTarget,
    BoilerMode,
    OrcHeaterStageTarget,
    OrcScreeningHeatConstraints,
    OrcScreeningHeatMode,
    OrcScreeningPowerMode,
    ThermalOilLoopMode,
)


def c_to_k(temp_c: float) -> float:
    return temp_c + 273.15


def k_to_c(temp_k: float) -> float:
    return temp_k - 273.15


@dataclass(slots=True)
class ScreeningCasePhysicsInputs:
    """Physics-only inputs for screening case. No UI defaults, all required for calculation."""

    # Exhaust
    exhaust_components: list[tuple[str, float]] = field(default_factory=list)
    exhaust_backend_id: PropertyBackend = PropertyBackend.AUTO
    exhaust_mass_flow_kg_s: float = 10.0
    exhaust_inlet_temp_c: float = 500.0
    exhaust_outlet_temp_c: float | None = None  # None for design mode
    exhaust_pressure_pa: float = 101_325.0
    fuel_sulfur_ppm: float | None = None
    so3_ppm: float | None = None

    # Thermal oil
    oil_name: str = "Manual Oil"
    oil_cp_const_j_kg_k: float = 2200.0
    oil_density_kg_m3: float = 880.0
    oil_max_bulk_temp_c: float = 320.0
    oil_mass_flow_kg_s: float = 20.0
    oil_inlet_temp_c: float = 175.0
    oil_outlet_temp_c: float | None = None  # None for design mode

    # Thermal oil loop
    loop_mode: ThermalOilLoopMode = ThermalOilLoopMode.ADIABATIC_LINK
    loop_heat_loss_w: float = 0.0
    loop_target_delivery_temp_c: float = 245.0
    loop_pressure_drop_pa: float = 0.0
    loop_pump_efficiency: float = 0.75

    # Working fluid
    wf_name: str = "Cyclopentane Screening"
    wf_cp_const_j_kg_k: float = 2000.0
    wf_inlet_temp_c: float = 100.0
    wf_pressure_pa: float = 200_000.0
    wf_max_outlet_temp_c: float = 170.0

    # ORC heat uptake
    orc_heat_mode: OrcScreeningHeatMode = OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE
    orc_heater_stage_count: int = 1
    orc_heater_stages: list["OrcHeaterStageInput"] = field(default_factory=list)
    orc_target_wf_outlet_temp_c: float = 150.0
    orc_known_heat_input_w: float = 1_000_000.0
    min_orc_approach_k: float = 5.0

    # ORC power
    orc_power_mode: OrcScreeningPowerMode = OrcScreeningPowerMode.GROSS_POWER_FROM_EFFICIENCY
    eta_orc_gross_target: float = 0.18
    gross_electric_power_target_w: float = 400_000.0

    # Parasitic loads
    motor_efficiency: float | None = None
    pump_orc_power_w: float = 0.0
    pump_oil_power_w: float = 0.0
    auto_feed_oil_pump: bool = True
    fan_acc_power_w: float = 0.0
    aux_power_w: float = 0.0

    # Boiler constraints
    stack_min_temp_c: float = 150.0
    closure_tolerance_fraction: float = 0.03
    min_pinch_delta_t_k: float | None = None
    max_oil_bulk_temp_c: float | None = None
    u_typical_w_m2k: float = 40.0
    ambient_temp_k: float = 298.15

    # Boiler design
    boiler_mode: BoilerMode = BoilerMode.PERFORMANCE
    boiler_design_driver: BoilerDesignDriver | None = None
    boiler_design_target_si: float | None = None


@dataclass(slots=True)
class ScreeningCaseUIDefaults:
    """UI-only defaults for screening case. Used for form initialization, not calculation."""

    case_name: str = "Untitled Screening Case"
    # UI-specific defaults (colors, visibility, etc.)


@dataclass(slots=True)
class ScreeningCaseInputs:
    """Combined inputs for backward compatibility. Delegates to physics + UI."""

    physics: ScreeningCasePhysicsInputs = field(default_factory=ScreeningCasePhysicsInputs)
    ui: ScreeningCaseUIDefaults = field(default_factory=ScreeningCaseUIDefaults)

    # Properties for backward compatibility with existing code
    @property
    def case_name(self) -> str:
        return self.ui.case_name

    @case_name.setter
    def case_name(self, value: str) -> None:
        self.ui.case_name = value

    # Exhaust
    @property
    def exhaust_components(self) -> list[tuple[str, float]]:
        return self.physics.exhaust_components

    @exhaust_components.setter
    def exhaust_components(self, value: list[tuple[str, float]]) -> None:
        self.physics.exhaust_components = value

    @property
    def exhaust_backend_id(self) -> PropertyBackend:
        return self.physics.exhaust_backend_id

    @exhaust_backend_id.setter
    def exhaust_backend_id(self, value: PropertyBackend) -> None:
        self.physics.exhaust_backend_id = value

    @property
    def exhaust_mass_flow_kg_s(self) -> float:
        return self.physics.exhaust_mass_flow_kg_s

    @exhaust_mass_flow_kg_s.setter
    def exhaust_mass_flow_kg_s(self, value: float) -> None:
        self.physics.exhaust_mass_flow_kg_s = value

    @property
    def exhaust_inlet_temp_c(self) -> float:
        return self.physics.exhaust_inlet_temp_c

    @exhaust_inlet_temp_c.setter
    def exhaust_inlet_temp_c(self, value: float) -> None:
        self.physics.exhaust_inlet_temp_c = value

    @property
    def exhaust_outlet_temp_c(self) -> float | None:
        return self.physics.exhaust_outlet_temp_c

    @exhaust_outlet_temp_c.setter
    def exhaust_outlet_temp_c(self, value: float | None) -> None:
        self.physics.exhaust_outlet_temp_c = value

    @property
    def exhaust_pressure_pa(self) -> float:
        return self.physics.exhaust_pressure_pa

    @exhaust_pressure_pa.setter
    def exhaust_pressure_pa(self, value: float) -> None:
        self.physics.exhaust_pressure_pa = value

    @property
    def fuel_sulfur_ppm(self) -> float | None:
        return self.physics.fuel_sulfur_ppm

    @fuel_sulfur_ppm.setter
    def fuel_sulfur_ppm(self, value: float | None) -> None:
        self.physics.fuel_sulfur_ppm = value

    @property
    def so3_ppm(self) -> float | None:
        return self.physics.so3_ppm

    @so3_ppm.setter
    def so3_ppm(self, value: float | None) -> None:
        self.physics.so3_ppm = value

    # Thermal oil
    @property
    def oil_name(self) -> str:
        return self.physics.oil_name

    @oil_name.setter
    def oil_name(self, value: str) -> None:
        self.physics.oil_name = value

    @property
    def oil_cp_const_j_kg_k(self) -> float:
        return self.physics.oil_cp_const_j_kg_k

    @oil_cp_const_j_kg_k.setter
    def oil_cp_const_j_kg_k(self, value: float) -> None:
        self.physics.oil_cp_const_j_kg_k = value

    @property
    def oil_density_kg_m3(self) -> float:
        return self.physics.oil_density_kg_m3

    @oil_density_kg_m3.setter
    def oil_density_kg_m3(self, value: float) -> None:
        self.physics.oil_density_kg_m3 = value

    @property
    def oil_max_bulk_temp_c(self) -> float:
        return self.physics.oil_max_bulk_temp_c

    @oil_max_bulk_temp_c.setter
    def oil_max_bulk_temp_c(self, value: float) -> None:
        self.physics.oil_max_bulk_temp_c = value

    @property
    def oil_mass_flow_kg_s(self) -> float:
        return self.physics.oil_mass_flow_kg_s

    @oil_mass_flow_kg_s.setter
    def oil_mass_flow_kg_s(self, value: float) -> None:
        self.physics.oil_mass_flow_kg_s = value

    @property
    def oil_inlet_temp_c(self) -> float:
        return self.physics.oil_inlet_temp_c

    @oil_inlet_temp_c.setter
    def oil_inlet_temp_c(self, value: float) -> None:
        self.physics.oil_inlet_temp_c = value

    @property
    def oil_outlet_temp_c(self) -> float | None:
        return self.physics.oil_outlet_temp_c

    @oil_outlet_temp_c.setter
    def oil_outlet_temp_c(self, value: float | None) -> None:
        self.physics.oil_outlet_temp_c = value

    # Thermal oil loop
    @property
    def loop_mode(self) -> ThermalOilLoopMode:
        return self.physics.loop_mode

    @loop_mode.setter
    def loop_mode(self, value: ThermalOilLoopMode) -> None:
        self.physics.loop_mode = value

    @property
    def loop_heat_loss_w(self) -> float:
        return self.physics.loop_heat_loss_w

    @loop_heat_loss_w.setter
    def loop_heat_loss_w(self, value: float) -> None:
        self.physics.loop_heat_loss_w = value

    @property
    def loop_target_delivery_temp_c(self) -> float:
        return self.physics.loop_target_delivery_temp_c

    @loop_target_delivery_temp_c.setter
    def loop_target_delivery_temp_c(self, value: float) -> None:
        self.physics.loop_target_delivery_temp_c = value

    @property
    def loop_pressure_drop_pa(self) -> float:
        return self.physics.loop_pressure_drop_pa

    @loop_pressure_drop_pa.setter
    def loop_pressure_drop_pa(self, value: float) -> None:
        self.physics.loop_pressure_drop_pa = value

    @property
    def loop_pump_efficiency(self) -> float:
        return self.physics.loop_pump_efficiency

    @loop_pump_efficiency.setter
    def loop_pump_efficiency(self, value: float) -> None:
        self.physics.loop_pump_efficiency = value

    # Working fluid
    @property
    def wf_name(self) -> str:
        return self.physics.wf_name

    @wf_name.setter
    def wf_name(self, value: str) -> None:
        self.physics.wf_name = value

    @property
    def wf_cp_const_j_kg_k(self) -> float:
        return self.physics.wf_cp_const_j_kg_k

    @wf_cp_const_j_kg_k.setter
    def wf_cp_const_j_kg_k(self, value: float) -> None:
        self.physics.wf_cp_const_j_kg_k = value

    @property
    def wf_inlet_temp_c(self) -> float:
        return self.physics.wf_inlet_temp_c

    @wf_inlet_temp_c.setter
    def wf_inlet_temp_c(self, value: float) -> None:
        self.physics.wf_inlet_temp_c = value

    @property
    def wf_pressure_pa(self) -> float:
        return self.physics.wf_pressure_pa

    @wf_pressure_pa.setter
    def wf_pressure_pa(self, value: float) -> None:
        self.physics.wf_pressure_pa = value

    @property
    def wf_max_outlet_temp_c(self) -> float:
        return self.physics.wf_max_outlet_temp_c

    @wf_max_outlet_temp_c.setter
    def wf_max_outlet_temp_c(self, value: float) -> None:
        self.physics.wf_max_outlet_temp_c = value

    # ORC heat uptake
    @property
    def orc_heat_mode(self) -> OrcScreeningHeatMode:
        return self.physics.orc_heat_mode

    @orc_heat_mode.setter
    def orc_heat_mode(self, value: OrcScreeningHeatMode) -> None:
        self.physics.orc_heat_mode = value

    @property
    def orc_heater_stage_count(self) -> int:
        return self.physics.orc_heater_stage_count

    @orc_heater_stage_count.setter
    def orc_heater_stage_count(self, value: int) -> None:
        self.physics.orc_heater_stage_count = value

    @property
    def orc_heater_stages(self) -> list["OrcHeaterStageInput"]:
        return self.physics.orc_heater_stages

    @orc_heater_stages.setter
    def orc_heater_stages(self, value: list["OrcHeaterStageInput"]) -> None:
        self.physics.orc_heater_stages = value

    @property
    def orc_target_wf_outlet_temp_c(self) -> float:
        return self.physics.orc_target_wf_outlet_temp_c

    @orc_target_wf_outlet_temp_c.setter
    def orc_target_wf_outlet_temp_c(self, value: float) -> None:
        self.physics.orc_target_wf_outlet_temp_c = value

    @property
    def orc_known_heat_input_w(self) -> float:
        return self.physics.orc_known_heat_input_w

    @orc_known_heat_input_w.setter
    def orc_known_heat_input_w(self, value: float) -> None:
        self.physics.orc_known_heat_input_w = value

    @property
    def min_orc_approach_k(self) -> float:
        return self.physics.min_orc_approach_k

    @min_orc_approach_k.setter
    def min_orc_approach_k(self, value: float) -> None:
        self.physics.min_orc_approach_k = value

    # ORC power
    @property
    def orc_power_mode(self) -> OrcScreeningPowerMode:
        return self.physics.orc_power_mode

    @orc_power_mode.setter
    def orc_power_mode(self, value: OrcScreeningPowerMode) -> None:
        self.physics.orc_power_mode = value

    @property
    def eta_orc_gross_target(self) -> float:
        return self.physics.eta_orc_gross_target

    @eta_orc_gross_target.setter
    def eta_orc_gross_target(self, value: float) -> None:
        self.physics.eta_orc_gross_target = value

    @property
    def gross_electric_power_target_w(self) -> float:
        return self.physics.gross_electric_power_target_w

    @gross_electric_power_target_w.setter
    def gross_electric_power_target_w(self, value: float) -> None:
        self.physics.gross_electric_power_target_w = value

    # Parasitic loads
    @property
    def motor_efficiency(self) -> float | None:
        return self.physics.motor_efficiency

    @motor_efficiency.setter
    def motor_efficiency(self, value: float | None) -> None:
        self.physics.motor_efficiency = value

    @property
    def pump_orc_power_w(self) -> float:
        return self.physics.pump_orc_power_w

    @pump_orc_power_w.setter
    def pump_orc_power_w(self, value: float) -> None:
        self.physics.pump_orc_power_w = value

    @property
    def pump_oil_power_w(self) -> float:
        return self.physics.pump_oil_power_w

    @pump_oil_power_w.setter
    def pump_oil_power_w(self, value: float) -> None:
        self.physics.pump_oil_power_w = value

    @property
    def auto_feed_oil_pump(self) -> bool:
        return self.physics.auto_feed_oil_pump

    @auto_feed_oil_pump.setter
    def auto_feed_oil_pump(self, value: bool) -> None:
        self.physics.auto_feed_oil_pump = value

    @property
    def fan_acc_power_w(self) -> float:
        return self.physics.fan_acc_power_w

    @fan_acc_power_w.setter
    def fan_acc_power_w(self, value: float) -> None:
        self.physics.fan_acc_power_w = value

    @property
    def aux_power_w(self) -> float:
        return self.physics.aux_power_w

    @aux_power_w.setter
    def aux_power_w(self, value: float) -> None:
        self.physics.aux_power_w = value

    # Boiler constraints
    @property
    def stack_min_temp_c(self) -> float:
        return self.physics.stack_min_temp_c

    @stack_min_temp_c.setter
    def stack_min_temp_c(self, value: float) -> None:
        self.physics.stack_min_temp_c = value

    @property
    def closure_tolerance_fraction(self) -> float:
        return self.physics.closure_tolerance_fraction

    @closure_tolerance_fraction.setter
    def closure_tolerance_fraction(self, value: float) -> None:
        self.physics.closure_tolerance_fraction = value

    @property
    def min_pinch_delta_t_k(self) -> float | None:
        return self.physics.min_pinch_delta_t_k

    @min_pinch_delta_t_k.setter
    def min_pinch_delta_t_k(self, value: float | None) -> None:
        self.physics.min_pinch_delta_t_k = value

    @property
    def max_oil_bulk_temp_c(self) -> float | None:
        return self.physics.max_oil_bulk_temp_c

    @max_oil_bulk_temp_c.setter
    def max_oil_bulk_temp_c(self, value: float | None) -> None:
        self.physics.max_oil_bulk_temp_c = value

    @property
    def u_typical_w_m2k(self) -> float:
        return self.physics.u_typical_w_m2k

    @u_typical_w_m2k.setter
    def u_typical_w_m2k(self, value: float) -> None:
        self.physics.u_typical_w_m2k = value

    @property
    def ambient_temp_k(self) -> float:
        return self.physics.ambient_temp_k

    @ambient_temp_k.setter
    def ambient_temp_k(self, value: float) -> None:
        self.physics.ambient_temp_k = value

    # Boiler design
    @property
    def boiler_mode(self) -> BoilerMode:
        return self.physics.boiler_mode

    @boiler_mode.setter
    def boiler_mode(self, value: BoilerMode) -> None:
        self.physics.boiler_mode = value

    @property
    def boiler_design_driver(self) -> BoilerDesignDriver | None:
        return self.physics.boiler_design_driver

    @boiler_design_driver.setter
    def boiler_design_driver(self, value: BoilerDesignDriver | None) -> None:
        self.physics.boiler_design_driver = value

    @property
    def boiler_design_target_si(self) -> float | None:
        return self.physics.boiler_design_target_si

    @boiler_design_target_si.setter
    def boiler_design_target_si(self, value: float | None) -> None:
        self.physics.boiler_design_target_si = value

    def __init__(
        self,
        *,
        physics: ScreeningCasePhysicsInputs | None = None,
        ui: ScreeningCaseUIDefaults | None = None,
        **kwargs,
    ) -> None:
        # Handle backward compatibility: if kwargs provided, use them to populate physics
        if physics is None:
            physics = ScreeningCasePhysicsInputs()
        if ui is None:
            ui = ScreeningCaseUIDefaults()

        object.__setattr__(self, "physics", physics)
        object.__setattr__(self, "ui", ui)

        # Apply any kwargs to physics (backward compatibility)
        for key, value in kwargs.items():
            if hasattr(physics, key):
                setattr(physics, key, value)
            elif hasattr(ui, key):
                setattr(ui, key, value)

    @classmethod
    def from_legacy(cls, legacy_inputs: Any) -> "ScreeningCaseInputs":
        """Create from legacy ScreeningCaseInputs object."""
        physics = ScreeningCasePhysicsInputs()
        ui = ScreeningCaseUIDefaults()
        # Copy all attributes from legacy to physics/ui
        for attr in dir(legacy_inputs):
            if not attr.startswith("_"):
                value = getattr(legacy_inputs, attr)
                if hasattr(physics, attr):
                    setattr(physics, attr, value)
                elif hasattr(ui, attr):
                    setattr(ui, attr, value)
        return cls(physics=physics, ui=ui)

    def to_legacy_dict(self) -> dict:
        """Export as flat dict for backward compatibility."""
        result = {}
        for attr in dir(self.physics):
            if not attr.startswith("_"):
                result[attr] = getattr(self.physics, attr)
        for attr in dir(self.ui):
            if not attr.startswith("_"):
                result[attr] = getattr(self.ui, attr)
        return result
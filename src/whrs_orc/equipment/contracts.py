from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from whrs_orc.domain.models import ProcessStream


class ExhaustSourceMode(StrEnum):
    AVAILABLE_HEAT_FROM_STACK_LIMIT = "available_heat_from_stack_limit"
    RELEASED_HEAT_FROM_OUTLET_TEMPERATURE = "released_heat_from_outlet_temperature"


class BoilerMode(StrEnum):
    PERFORMANCE = "performance"
    DESIGN = "design"


class BoilerDesignDriver(StrEnum):
    MINIMUM_STACK_TEMPERATURE = "minimum_stack_temperature"
    TARGET_BOILER_EFFICIENCY = "target_boiler_efficiency"
    TARGET_OIL_OUTLET_TEMPERATURE = "target_oil_outlet_temperature"
    TARGET_TRANSFERRED_POWER = "target_transferred_power"
    TARGET_EFFECTIVENESS = "target_effectiveness"
    TARGET_UA = "target_ua"
    MINIMUM_PINCH_APPROACH = "minimum_pinch_approach"


class ThermalOilLoopMode(StrEnum):
    ADIABATIC_LINK = "adiabatic_link"
    RATED_HEAT_LOSS = "rated_heat_loss"
    TARGET_DELIVERY_TEMPERATURE = "target_delivery_temperature"


class OrcScreeningHeatMode(StrEnum):
    SCREENING_FROM_OIL_SIDE = "screening_from_oil_side"
    SINGLE_PHASE_TEMPERATURE_GAIN = "single_phase_temperature_gain"
    KNOWN_ORC_HEAT_INPUT = "known_orc_heat_input"


class OrcScreeningPowerMode(StrEnum):
    GROSS_POWER_FROM_EFFICIENCY = "gross_power_from_efficiency"
    GROSS_EFFICIENCY_FROM_POWER = "gross_efficiency_from_power"


@dataclass(slots=True)
class ExhaustSourceConstraints:
    stack_min_temp_k: float | None = None


@dataclass(slots=True)
class ExhaustSourceRequest:
    equipment_id: str
    mode: ExhaustSourceMode
    exhaust_stream: ProcessStream
    constraints: ExhaustSourceConstraints = field(default_factory=ExhaustSourceConstraints)
    case_context: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class BoilerConstraints:
    stack_min_temp_k: float | None = None
    min_pinch_delta_t_k: float | None = None
    max_closure_fraction: float = 0.03
    max_oil_bulk_temp_k: float | None = None
    u_typical_w_m2k: float = 40.0
    ambient_temp_k: float = 298.15


@dataclass(slots=True)
class BoilerDesignTarget:
    design_driver: BoilerDesignDriver
    target_value_si: float
    target_unit_si: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class WasteHeatBoilerRequest:
    equipment_id: str
    mode: BoilerMode
    exhaust_stream: ProcessStream
    oil_stream: ProcessStream
    constraints: BoilerConstraints = field(default_factory=BoilerConstraints)
    design_target: BoilerDesignTarget | None = None
    parameters: dict[str, Any] = field(default_factory=dict)
    case_context: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ThermalOilLoopConstraints:
    max_oil_bulk_temp_k: float | None = None


@dataclass(slots=True)
class ThermalOilLoopRequest:
    equipment_id: str
    mode: ThermalOilLoopMode
    oil_supply_stream: ProcessStream
    oil_return_stream: ProcessStream
    constraints: ThermalOilLoopConstraints = field(default_factory=ThermalOilLoopConstraints)
    parameters: dict[str, Any] = field(default_factory=dict)
    case_context: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class OrcScreeningHeatConstraints:
    min_approach_delta_t_k: float | None = None
    max_wf_outlet_temp_k: float | None = None


@dataclass(slots=True)
class OrcHeaterStageTarget:
    stage_name: str
    duty_fraction: float | None = None
    target_wf_outlet_temp_k: float | None = None
    heat_input_w: float | None = None


@dataclass(slots=True)
class OrcScreeningHeatRequest:
    equipment_id: str
    mode: OrcScreeningHeatMode
    oil_hot_stream: ProcessStream
    wf_cold_stream: ProcessStream
    heater_stages: list[OrcHeaterStageTarget] = field(default_factory=list)
    constraints: OrcScreeningHeatConstraints = field(default_factory=OrcScreeningHeatConstraints)
    parameters: dict[str, Any] = field(default_factory=dict)
    case_context: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class OrcScreeningPowerRequest:
    equipment_id: str
    mode: OrcScreeningPowerMode
    q_orc_absorbed_w: float
    eta_orc_gross_target: float | None = None
    gross_electric_power_target_w: float | None = None
    q_exhaust_available_w: float | None = None
    motor_efficiency: float | None = None
    pump_orc_power_w: float = 0.0
    pump_oil_power_w: float = 0.0
    fan_acc_power_w: float = 0.0
    aux_power_w: float = 0.0
    parameters: dict[str, Any] = field(default_factory=dict)
    case_context: dict[str, Any] = field(default_factory=dict)


class OrcDetailedCycleMode(StrEnum):
    SOLVE_FLOW_FROM_HEAT_INPUT = "solve_flow_from_heat_input"
    SOLVE_FROM_MASS_FLOW = "solve_from_mass_flow"


@dataclass(slots=True)
class OrcDetailedCycleConstraints:
    min_turbine_exit_quality: float = 0.95
    min_recuperator_pinch_k: float = 5.0
    min_heater_pinch_k: float | None = None


@dataclass(slots=True)
class OrcDetailedCycleRequest:
    equipment_id: str
    mode: OrcDetailedCycleMode
    working_fluid: FluidSpec
    evaporator_pressure_pa: float
    condenser_pressure_pa: float
    superheat_delta_t_k: float = 10.0
    subcooling_delta_t_k: float = 2.0
    turbine_isentropic_efficiency: float = 0.82
    pump_isentropic_efficiency: float = 0.75
    mech_gen_efficiency: float = 0.96
    motor_efficiency: float = 0.92
    recuperator_effectiveness: float = 0.0
    q_orc_heat_input_w: float | None = None
    wf_mass_flow_kg_s: float | None = None
    oil_hot_stream: ProcessStream | None = None
    q_exhaust_available_w: float | None = None
    pump_oil_power_w: float = 0.0
    fan_acc_power_w: float = 0.0
    aux_power_w: float = 0.0
    ambient_temp_k: float = 298.15
    constraints: OrcDetailedCycleConstraints = field(default_factory=OrcDetailedCycleConstraints)
    parameters: dict[str, Any] = field(default_factory=dict)
    case_context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AirCooledCondenserConstraints:
    min_pinch_k: float = 5.0
    max_fan_power_ratio: float = 0.08


@dataclass(frozen=True, slots=True)
class AirCooledCondenserRequest:
    equipment_id: str
    q_condenser_w: float
    t_cond_sat_k: float
    t_vapor_in_k: float
    q_desuperheat_w: float = 0.0
    ambient_temp_k: float = 298.15
    air_temp_rise_k: float = 12.0
    air_cp_j_kg_k: float = 1005.0
    air_density_kg_m3: float | None = None
    air_pressure_drop_pa: float = 160.0
    fan_efficiency: float = 0.65
    motor_efficiency: float = 0.92
    u_overall_condensing_w_m2_k: float = 35.0
    u_overall_desuperheat_w_m2_k: float = 22.0
    constraints: AirCooledCondenserConstraints = field(default_factory=AirCooledCondenserConstraints)
    case_context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class OffDesignMapParameters:
    turbine_part_load_coeff: float = 0.35
    pump_part_load_coeff: float = 0.45
    min_load_fraction: float = 0.30
    max_load_fraction: float = 1.15
    stodola_enabled: bool = True
    min_condensing_temp_k: float = 298.15

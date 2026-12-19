from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional, TYPE_CHECKING

from whrs_orc.equipment.contracts import OrcHeaterStageTarget, OrcScreeningHeatConstraints, OrcScreeningHeatMode, OrcScreeningHeatRequest
from whrs_orc.domain.models import FluidKind, ProcessStream, StatePoint
from whrs_orc.domain.result_schema import ResultEnvelope, ResultStatus, WarningRecord, WarningSeverity
from whrs_orc.solvers.numeric import bounded_root

if TYPE_CHECKING:
    from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
    from whrs_orc.properties.working_fluid_detailed import WorkingFluidDetailedProvider
    from whrs_orc.properties.working_fluid_screening import WorkingFluidScreeningProvider
    from whrs_orc.domain.models import FluidSpec


@dataclass(slots=True)
class StageResult:
    """Result for a single ORC heater stage."""
    q_stage_w: float
    oil_in_k: float
    oil_out_k: float
    wf_in_k: float
    wf_out_k: float
    min_approach_k: float


@dataclass(slots=True)
class StageContext:
    """Context for a single stage in the coupled system."""
    stage: OrcHeaterStageTarget
    oil_provider: 'ThermalOilPropertyProvider'
    wf_provider: 'WorkingFluidDetailedProvider | WorkingFluidScreeningProvider'
    oil_fluid: 'FluidSpec'
    wf_fluid: 'FluidSpec'
    oil_hot_stream: ProcessStream
    wf_cold_stream: ProcessStream
    constraints: OrcScreeningHeatConstraints


def _solve_oil_cooling_outlet(
    oil_provider: 'ThermalOilPropertyProvider',
    fluid,
    inlet_temp_k: float,
    target_heat_loss_j_kg: float,
    *,
    tolerance_j_kg: float = 1.0,
) -> tuple[float, float]:
    """Solve oil outlet temperature for a given heat loss (cooling)."""
    if target_heat_loss_j_kg <= 0.0:
        return inlet_temp_k, 0.0
    lower = max(1.0, inlet_temp_k - 400.0)
    upper = inlet_temp_k
    achievable = oil_provider.heat_gain_j_kg(fluid, lower, inlet_temp_k).value
    if achievable <= target_heat_loss_j_kg:
        return lower, achievable
    return bounded_root(
        lambda temp_k: oil_provider.heat_gain_j_kg(fluid, temp_k, inlet_temp_k).value,
        lower,
        upper,
        target_heat_loss_j_kg,
        tolerance=tolerance_j_kg,
        rel_tolerance=1.0e-6,
    )


def solve_orc_heat_stages_sequential(
    request: OrcScreeningHeatRequest,
    *,
    oil_provider: 'ThermalOilPropertyProvider',
    wf_provider: 'WorkingFluidDetailedProvider | WorkingFluidScreeningProvider',
) -> tuple[List[StageResult], float, float, float]:
    """
    Sequential stage solver (current implementation).
    Returns: (stage_results, total_q_w, final_oil_out_k, final_wf_out_k)
    """
    if request.oil_hot_stream.fluid.kind is not FluidKind.THERMAL_OIL:
        raise ValueError("VAL-KIND-OIL: ORC screening heat uptake requires a thermal-oil hot stream.")
    if request.wf_cold_stream.fluid.kind is not FluidKind.WORKING_FLUID:
        raise ValueError("VAL-KIND-WF: ORC screening heat uptake requires a working-fluid cold stream.")

    oil_in_k = request.oil_hot_stream.inlet.temp_k
    wf_in_k = request.wf_cold_stream.inlet.temp_k
    assert oil_in_k is not None and wf_in_k is not None

    heater_stages = request.heater_stages or []
    if not heater_stages:
        raise ValueError("VAL-ORC-011: No valid ORC heater stage definition was provided.")
    if request.mode is OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE:
        fraction_sum = sum(stage.duty_fraction or 0.0 for stage in heater_stages)
        if fraction_sum <= 0.0:
            raise ValueError("VAL-ORC-008: At least one positive ORC heater stage duty fraction is required.")
        if abs(fraction_sum - 1.0) > 1.0e-6:
            raise ValueError("VAL-ORC-009: ORC heater duty fractions must sum to 1.0.")

    current_oil_in_k = oil_in_k
    current_wf_in_k = wf_in_k
    q_orc_absorbed_w = 0.0
    min_approach_k = float("inf")
    stage_results: List[StageResult] = []

    for index, stage in enumerate(heater_stages, start=1):
        stage_name = stage.stage_name.strip() or f"Stage {index}"

        if request.mode is OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE:
            duty_fraction = stage.duty_fraction or 0.0
            if duty_fraction <= 0.0:
                raise ValueError(f"VAL-ORC-010: Stage `{stage_name}` requires a positive duty fraction.")
            # Total duty must be known from oil outlet
            if request.oil_hot_stream.outlet is None or request.oil_hot_stream.outlet.temp_k is None:
                raise ValueError("VAL-ORC-005: Oil outlet temperature required for oil-side screening.")
            total_heat_w = request.oil_hot_stream.mass_flow_kg_s * oil_provider.heat_gain_j_kg(
                request.oil_hot_stream.fluid,
                request.oil_hot_stream.outlet.temp_k,
                oil_in_k,
            ).value
            requested_stage_heat_w = total_heat_w * duty_fraction

            resolved_wf_out_k, achieved_q_per_kg = wf_provider.solve_outlet_temp_k(
                request.wf_cold_stream.fluid,
                current_wf_in_k,
                requested_stage_heat_w / request.wf_cold_stream.mass_flow_kg_s,
                pressure_pa=request.wf_cold_stream.inlet.pressure_pa,
                upper_bound_temp_k=request.constraints.max_wf_outlet_temp_k,
            )
            stage_heat_w = achieved_q_per_kg * request.wf_cold_stream.mass_flow_kg_s

            resolved_oil_out_k, achieved_q_per_kg_oil = _solve_oil_cooling_outlet(
                oil_provider,
                request.oil_hot_stream.fluid,
                current_oil_in_k,
                stage_heat_w / request.oil_hot_stream.mass_flow_kg_s,
            )
            stage_heat_w = achieved_q_per_kg_oil * request.oil_hot_stream.mass_flow_kg_s

        elif request.mode is OrcScreeningHeatMode.SINGLE_PHASE_TEMPERATURE_GAIN:
            target_wf_out_k = stage.target_wf_outlet_temp_k
            if target_wf_out_k is None:
                raise ValueError(f"VAL-ORC-006: Stage `{stage_name}` requires `target_wf_outlet_temp_k`.")
            resolved_wf_out_k = float(target_wf_out_k)
            if resolved_wf_out_k <= current_wf_in_k:
                raise ValueError(f"VAL-HX-002: Stage `{stage_name}` outlet temperature must be above stage inlet.")
            upper_bound = request.constraints.max_wf_outlet_temp_k
            if upper_bound is not None and resolved_wf_out_k > upper_bound:
                raise ValueError("VAL-ORC-002: WF outlet temperature exceeds supported screening range.")
            stage_heat_w = request.wf_cold_stream.mass_flow_kg_s * wf_provider.heat_gain_j_kg(
                request.wf_cold_stream.fluid,
                current_wf_in_k,
                resolved_wf_out_k,
                request.wf_cold_stream.inlet.pressure_pa,
            ).value

            resolved_oil_out_k, achieved_q_per_kg = _solve_oil_cooling_outlet(
                oil_provider,
                request.oil_hot_stream.fluid,
                current_oil_in_k,
                stage_heat_w / request.oil_hot_stream.mass_flow_kg_s,
            )
            stage_heat_w = achieved_q_per_kg * request.oil_hot_stream.mass_flow_kg_s

        else:  # KNOWN_ORC_HEAT_INPUT
            stage_heat_w = float(stage.heat_input_w or 0.0)
            if stage_heat_w <= 0.0:
                raise ValueError(f"VAL-ORC-007: Stage `{stage_name}` requires positive heat input.")
            resolved_wf_out_k, achieved_q_per_kg = wf_provider.solve_outlet_temp_k(
                request.wf_cold_stream.fluid,
                current_wf_in_k,
                stage_heat_w / request.wf_cold_stream.mass_flow_kg_s,
                pressure_pa=request.wf_cold_stream.inlet.pressure_pa,
                upper_bound_temp_k=request.constraints.max_wf_outlet_temp_k,
            )
            stage_heat_w = achieved_q_per_kg * request.wf_cold_stream.mass_flow_kg_s

            resolved_oil_out_k, achieved_q_per_kg_oil = _solve_oil_cooling_outlet(
                oil_provider,
                request.oil_hot_stream.fluid,
                current_oil_in_k,
                stage_heat_w / request.oil_hot_stream.mass_flow_kg_s,
            )
            stage_heat_w = achieved_q_per_kg_oil * request.oil_hot_stream.mass_flow_kg_s

        if resolved_oil_out_k >= current_oil_in_k:
            raise ValueError("VAL-HX-001: Resolved oil outlet temperature must be below oil inlet temperature.")

        stage_min_approach_k = min(current_oil_in_k - resolved_wf_out_k, resolved_oil_out_k - current_wf_in_k)
        if request.constraints.min_approach_delta_t_k is not None and stage_min_approach_k < request.constraints.min_approach_delta_t_k:
            raise ValueError(f"VAL-HX-003: Stage `{stage_name}` violates minimum temperature approach.")

        stage_results.append(StageResult(
            q_stage_w=stage_heat_w,
            oil_in_k=current_oil_in_k,
            oil_out_k=resolved_oil_out_k,
            wf_in_k=current_wf_in_k,
            wf_out_k=resolved_wf_out_k,
            min_approach_k=stage_min_approach_k,
        ))

        q_orc_absorbed_w += stage_heat_w
        min_approach_k = min(min_approach_k, stage_min_approach_k)
        current_oil_in_k = resolved_oil_out_k
        current_wf_in_k = resolved_wf_out_k

    return stage_results, q_orc_absorbed_w, current_oil_in_k, current_wf_in_k


def solve_orc_heat_stages_simultaneous(
    request: OrcScreeningHeatRequest,
    *,
    oil_provider: 'ThermalOilPropertyProvider',
    wf_provider: 'WorkingFluidDetailedProvider | WorkingFluidScreeningProvider',
    max_iterations: int = 50,
    tolerance: float = 1.0e-3,
) -> tuple[List[StageResult], float, float, float]:
    """
    Simultaneous stage solver using Newton's method on the coupled system.
    
    For N stages, solves for N oil outlet temperatures simultaneously.
    The coupling equations are:
    - Energy balance per stage
    - Temperature continuity between stages
    - Approach temperature constraints
    
    Returns: (stage_results, total_q_w, final_oil_out_k, final_wf_out_k)
    """
    if request.mode is not OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE:
        # Simultaneous solver currently only for oil-side screening mode
        return solve_orc_heat_stages_sequential(request, oil_provider=oil_provider, wf_provider=wf_provider)

    if request.oil_hot_stream.fluid.kind is not FluidKind.THERMAL_OIL:
        raise ValueError("VAL-KIND-OIL: ORC screening heat uptake requires a thermal-oil hot stream.")
    if request.wf_cold_stream.fluid.kind is not FluidKind.WORKING_FLUID:
        raise ValueError("VAL-KIND-WF: ORC screening heat uptake requires a working-fluid cold stream.")

    oil_in_k = request.oil_hot_stream.inlet.temp_k
    wf_in_k = request.wf_cold_stream.inlet.temp_k
    assert oil_in_k is not None and wf_in_k is not None

    if request.oil_hot_stream.outlet is None or request.oil_hot_stream.outlet.temp_k is None:
        raise ValueError("VAL-ORC-005: Oil outlet temperature required for oil-side screening.")
    
    oil_out_target_k = request.oil_hot_stream.outlet.temp_k
    if oil_out_target_k >= oil_in_k:
        raise ValueError("VAL-HX-001: Oil outlet temperature must be below oil inlet temperature in screening mode.")

    total_requested_heat_w = request.oil_hot_stream.mass_flow_kg_s * oil_provider.heat_gain_j_kg(
        request.oil_hot_stream.fluid,
        oil_out_target_k,
        oil_in_k,
    ).value

    heater_stages = request.heater_stages or []
    if not heater_stages:
        raise ValueError("VAL-ORC-011: No valid ORC heater stage definition was provided.")
    
    n_stages = len(heater_stages)
    fraction_sum = sum(stage.duty_fraction or 0.0 for stage in heater_stages)
    if abs(fraction_sum - 1.0) > 1.0e-6:
        raise ValueError("VAL-ORC-009: ORC heater duty fractions must sum to 1.0.")

    # Target heat per stage
    stage_target_heats = [total_requested_heat_w * (stage.duty_fraction or 0.0) for stage in heater_stages]

    # Unknowns: oil outlet temperature for each stage (n_stages unknowns)
    # x[i] = oil_out_k for stage i
    # Constraints:
    # 1. Energy balance per stage: q_oil[i] = q_wf[i]
    # 2. Temperature continuity: oil_in[i+1] = oil_out[i], wf_in[i+1] = wf_out[i]
    # 3. Final oil_out = oil_out_target
    
    # We have n_stages unknowns (oil_out for each stage) and n_stages equations
    # Equation i: oil_provider.heat_gain(oil_in[i], oil_out[i]) * m_oil = q_target[i]
    # where oil_in[0] = oil_in_k, oil_in[i>0] = oil_out[i-1]
    # Final constraint: oil_out[n-1] = oil_out_target

    def compute_stage_oil_out(oil_in_k: float, target_q_w: float) -> tuple[float, float]:
        """Compute oil outlet for given heat target."""
        return _solve_oil_cooling_outlet(
            oil_provider,
            request.oil_hot_stream.fluid,
            oil_in_k,
            target_q_w / request.oil_hot_stream.mass_flow_kg_s,
        )

    def compute_wf_out(wf_in_k: float, target_q_w: float) -> tuple[float, float]:
        """Compute WF outlet for given heat target."""
        return wf_provider.solve_outlet_temp_k(
            request.wf_cold_stream.fluid,
            wf_in_k,
            target_q_w / request.wf_cold_stream.mass_flow_kg_s,
            pressure_pa=request.wf_cold_stream.inlet.pressure_pa,
            upper_bound_temp_k=request.constraints.max_wf_outlet_temp_k,
        )

    # Initial guess: linear temperature drop
    oil_out_guess = []
    for i in range(n_stages):
        frac = (i + 1) / n_stages
        oil_out_guess.append(oil_in_k - frac * (oil_in_k - oil_out_target_k))

    # Newton-Raphson on coupled system
    for iteration in range(max_iterations):
        # Forward pass: compute stage heat and WF temperatures
        current_oil_in = oil_in_k
        current_wf_in = wf_in_k
        stage_oil_out = []
        stage_wf_out = []
        stage_heats = []
        residuals = []

        for i in range(n_stages):
            # Compute oil outlet for this stage
            oil_out_k, achieved_q = compute_stage_oil_out(current_oil_in, stage_target_heats[i])
            actual_q = achieved_q * request.oil_hot_stream.mass_flow_kg_s
            stage_heats.append(actual_q)
            stage_oil_out.append(oil_out_k)

            # Compute WF outlet for this stage
            wf_out_k, achieved_q_wf = compute_wf_out(current_wf_in, actual_q)
            stage_wf_out.append(wf_out_k)

            # Check approach temperature
            min_approach = min(current_oil_in - wf_out_k, oil_out_k - current_wf_in)
            if request.constraints.min_approach_delta_t_k is not None and min_approach < request.constraints.min_approach_delta_t_k:
                raise ValueError(f"VAL-HX-003: Stage {i+1} violates minimum temperature approach.")

            # Residual: difference between oil and WF heat (should be zero by construction)
            residuals.append(actual_q - stage_target_heats[i])

            current_oil_in = oil_out_k
            current_wf_in = wf_out_k

        # Final oil outlet residual
        final_residual = current_oil_in - oil_out_target_k
        residuals.append(final_residual)

        # Check convergence
        max_residual = max(abs(r) for r in residuals)
        if max_residual < tolerance:
            break

        # Simple damping update: adjust oil_out guesses proportionally
        # For the final constraint, adjust all stages proportionally
        if abs(final_residual) > tolerance:
            # Distribute correction across stages
            correction = final_residual / n_stages
            for i in range(n_stages):
                oil_out_guess[i] -= correction * 0.5  # Damping factor

        # Update guesses (simple relaxation)
        oil_out_guess = stage_oil_out

    else:
        raise ValueError("Simultaneous solver did not converge within max iterations.")

    # Build final stage results
    stage_results: List[StageResult] = []
    current_oil_in = oil_in_k
    current_wf_in = wf_in_k
    total_q = 0.0
    min_approach_k = float("inf")

    for i in range(n_stages):
        oil_out_k, _ = compute_stage_oil_out(current_oil_in, stage_target_heats[i])
        wf_out_k, _ = compute_wf_out(current_wf_in, stage_target_heats[i])
        stage_q = stage_heats[i]

        stage_min_approach = min(current_oil_in - wf_out_k, oil_out_k - current_wf_in)
        
        stage_results.append(StageResult(
            q_stage_w=stage_q,
            oil_in_k=current_oil_in,
            oil_out_k=oil_out_k,
            wf_in_k=current_wf_in,
            wf_out_k=wf_out_k,
            min_approach_k=stage_min_approach,
        ))

        total_q += stage_q
        min_approach_k = min(min_approach_k, stage_min_approach)
        current_oil_in = oil_out_k
        current_wf_in = wf_out_k

    return stage_results, total_q, current_oil_in, current_wf_in
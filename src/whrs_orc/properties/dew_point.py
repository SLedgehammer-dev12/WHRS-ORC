from __future__ import annotations

import math

from whrs_orc.domain.result_schema import AssumptionRecord, WarningRecord, WarningSeverity


def water_dew_point_k(p_h2o_pa: float) -> float:
    """Dew-point temperature of pure water at partial pressure ``p_h2o_pa``.

    Inverts the Antoine equation for water over 0-100 C:
    ``log10(P_mmHg) = 8.07131 - 1730.63 / (T_C + 233.426)``.
    """
    if p_h2o_pa <= 0.0:
        return 0.0
    p_mmhg = p_h2o_pa * 0.00750061683
    log_p = math.log10(p_mmhg)
    temp_c = 1730.63 / (8.07131 - log_p) - 233.426
    return temp_c + 273.15


def acid_dew_point_k(p_h2o_pa: float, p_so3_pa: float) -> float:
    """Sulfuric-acid dew-point temperature via the Halstead-Hastings correlation.

    ``T_adp_C = 255.0 + 27.6*log10(P_H2O) + 18.7*log10(P_SO3)`` with partial
    pressures in atmospheres. Returns 0.0 when either partial pressure is absent.
    """
    if p_h2o_pa <= 0.0 or p_so3_pa <= 0.0:
        return 0.0
    p_h2o_atm = p_h2o_pa / 101325.0
    p_so3_atm = p_so3_pa / 101325.0
    temp_c = 255.0 + 27.6 * math.log10(p_h2o_atm) + 18.7 * math.log10(p_so3_atm)
    return temp_c + 273.15


def estimate_so3_volume_ppm(fuel_sulfur_ppm: float, so3_conversion_fraction: float = 0.05) -> float:
    """Screening estimate of exhaust SO3 volume fraction from fuel-sulfur mass ppm.

    Assumes ``so3_conversion_fraction`` (default 0.05) of the fuel sulfur reaches the
    flue gas as SO3. This is a screening surrogate for the missing combustion
    stoichiometry and must be surfaced as an explicit assumption.
    """
    if fuel_sulfur_ppm <= 0.0:
        return 0.0
    return fuel_sulfur_ppm * so3_conversion_fraction


def check_stack_dew_risk(
    stack_temp_k: float,
    p_exhaust_pa: float,
    *,
    y_h2o: float | None = None,
    fuel_sulfur_ppm: float | None = None,
    so3_ppm: float | None = None,
) -> tuple[list[WarningRecord], list[AssumptionRecord]]:
    """Evaluate stack dew-point risk without ever blocking the calculation.

    Returns ``(warnings, assumptions)``. Water dew point is checked whenever an
    H2O mole fraction is available; the acid dew point is checked only when an
    explicit fuel-sulfur or SO3 input gates it.
    """
    warnings: list[WarningRecord] = []
    assumptions: list[AssumptionRecord] = []

    if y_h2o is None or y_h2o <= 0.0:
        assumptions.append(
            AssumptionRecord(
                code="ASM-DEW-NO-H2O",
                message="Water dew-point check skipped because no H2O mole fraction is available in the exhaust composition.",
                source="dew_point",
            )
        )
        return warnings, assumptions

    p_h2o_pa = y_h2o * p_exhaust_pa
    water_dew_k = water_dew_point_k(p_h2o_pa)
    assumptions.append(
        AssumptionRecord(
            code="ASM-DEW-H2O",
            message=f"Water dew point computed from y_H2O={y_h2o:.4f} at P={p_exhaust_pa:.0f} Pa giving {water_dew_k - 273.15:.1f} C.",
            source="dew_point",
        )
    )
    if stack_temp_k < water_dew_k:
        warnings.append(
            WarningRecord(
                code="VAL-STACK-DEW",
                message=(
                    f"Resolved stack temperature {stack_temp_k - 273.15:.1f} C falls below the water dew point "
                    f"{water_dew_k - 273.15:.1f} C; condensation and corrosion risk in the stack and ducting."
                ),
                severity=WarningSeverity.HARD_WARNING,
                source="dew_point",
                recommended_action=(
                    "Raise the stack outlet temperature, install corrosion-resistant materials, or add condensate management."
                ),
            )
        )

    effective_so3_ppm = so3_ppm
    if effective_so3_ppm is None and fuel_sulfur_ppm is not None and fuel_sulfur_ppm > 0.0:
        effective_so3_ppm = estimate_so3_volume_ppm(fuel_sulfur_ppm)
        assumptions.append(
            AssumptionRecord(
                code="ASM-DEW-SO3-EST",
                message=(
                    f"Acid dew point uses a screening SO3 estimate of {effective_so3_ppm:.2f} ppm "
                    f"derived from fuel sulfur {fuel_sulfur_ppm:.1f} ppm with 5% sulfur-to-SO3 conversion."
                ),
                source="dew_point",
            )
        )
    if effective_so3_ppm is not None and effective_so3_ppm > 0.0:
        p_so3_pa = effective_so3_ppm * 1.0e-6 * p_exhaust_pa
        acid_dew_k = acid_dew_point_k(p_h2o_pa, p_so3_pa)
        assumptions.append(
            AssumptionRecord(
                code="ASM-DEW-SO3",
                message=(
                    f"Acid dew point computed with Halstead-Hastings from P_H2O={p_h2o_pa:.0f} Pa and "
                    f"P_SO3={p_so3_pa:.4f} Pa giving {acid_dew_k - 273.15:.1f} C."
                ),
                source="dew_point",
            )
        )
        if stack_temp_k < acid_dew_k:
            warnings.append(
                WarningRecord(
                    code="VAL-STACK-DEW",
                    message=(
                        f"Resolved stack temperature {stack_temp_k - 273.15:.1f} C falls below the acid dew point "
                        f"{acid_dew_k - 273.15:.1f} C; sulfuric-acid condensation and corrosion risk are high."
                    ),
                    severity=WarningSeverity.HARD_WARNING,
                    source="dew_point",
                    recommended_action=(
                        "Keep stack temperature above the acid dew point, raise the boiler stack floor, or add acid-resistant linings."
                    ),
                )
            )
    else:
        assumptions.append(
            AssumptionRecord(
                code="ASM-DEW-NO-SO3",
                message="Acid dew-point check skipped because no fuel-sulfur or SO3 input was provided.",
                source="dew_point",
            )
        )

    return warnings, assumptions
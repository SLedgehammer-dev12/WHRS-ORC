# Standards Mapping

This document maps the WHRS-ORC screening models to relevant engineering
standards. It is a **reference and deviation table only**; it makes no
compliance claim for a real plant. Every row states how the code relates to
the standard and where the screening model deviates.

## Purpose and scope

- The tool performs screening-level thermodynamic and heat-transfer estimates.
- Equipment detailed mechanical design (ASME Boiler and Pressure Vessel Code
  Part VIII, TEMA shell-and-tube design, API 616/619 machinery design) is out
  of scope and must be handed to a certified engineer.
- Where a standard defines a calculation method, the code follows it only when
  the screening basis permits; otherwise the deviation is explicit.

## Mapping table

| Area | Reference | Status in tool | Deviation / note |
| --- | --- | --- | --- |
| Thermodynamic property data | NASA Glenn coefficients (McBride et al., TP-2002-211556) | Implemented for exhaust components (`data/fluids/exhaust_components.json`, `correlation_nasa7` source). | 7-coefficient heat-capacity set (a1..a5 used for cp). Curve fits are valid over the standard temperature ranges; extrapolation is guarded. |
| Steam / water saturation | Antoine equation for water (0-100 C) | Implemented in `dew_point.water_dew_point_k`. | Screening dew-point estimate; not IAPWS-IF97. |
| Acid dew point | Halstead-Hastings empirical correlation | Implemented in `dew_point.acid_dew_point_k`, gated behind explicit sulfur/SO3 input. | Correlation is empirical and orientation dependent; never blocks, only warns. |
| Viscosity interpolation | ASTM D341 Walther / MacCoull | Implemented in `thermal_oil_properties` (two-point kinematic viscosity). | Screening two-point fit from vendor data; interpolated, not measured. |
| ORC power block | No single standard; vendor screening curves | Gross-from-efficiency and efficiency-from-gross modes in `orc_screening_power`. | `P_gross` is at generator terminals; net power subtracts pump/motor, oil pump, fan, aux loads without a second generator loss term. |
| Detailed ORC cycle (Track B) | Subcritical Rankine thermodynamics + CoolProp Helmholtz EOS | Implemented in `orc_detailed_cycle` and `working_fluid_detailed` (`(P,S)`/`(P,H)`, VLE, recuperator, 3-zone heater pinch, `dS/dT` classification, `x_4` guard). | Assumes steady-state zero pressure drop in heater/recuperator/condenser; off-design turbine/pump maps and detailed condenser sizing remain future scope. |
| Boiler energy balance | First-law balance | Performance and design modes in `waste_heat_boiler`. | Closure tolerance is user-configurable; warnings on exceedance. |
| Boiler duty segmentation | TEMA / HEDH segmental Q-T method | 20 equal-heat Q-T segments; pinch and UA from the counterflow profile. | Screening resolution; a real design uses tube-by-tube segmentation. |
| Boiler UA / area estimate | `Q = U * A * LMTD` | `a_approx_m2 = ua_total / U_typical` with default `U_typical = 40 W/m2/K`. | Rough screening only; no fouling factors, material conduction detail, or geometry. |
| Film temperature limit | Vendor oil data sheets | Checked against `max_film_temp_c` in the catalog as a hard warning. | Film estimate `(T_exhaust_in + T_oil_out)/2` is a screening approximation. |
| Stack minimum temperature | Operator/regulatory operating floor | Enforced as a hard block in boiler and exhaust-source solvers. | Acid-dew compliance depends on the sulfur input gate. |
| Pressure relief / cavitation | Vendor pump curves, API 610 | `vapor_pressure_pa` in catalog; `thermal_oil_loop` checks `operating_pressure - p_sat` against `min_cavitation_margin_pa` (default 50 kPa) and raises `VAL-OIL-CAV` hard warning. | Conservative screening bound at catalog max rated bulk temp; full NPSH_a vs NPSH_r curve remains future scope. |

## Deviations that require a qualified engineer

1. **Mechanical design** of the WHRB/thermal-oil heater (ASME VIII) is not
   performed; area values are screening estimates.
2. **Heat-exchanger layout** (TEMA) is not modeled; U is an assumed global
   value, not computed from film coefficients.
3. **Turbine/generator** are screening power blocks; isentropic efficiency,
   polytropic path, and machine sizing are future detailed models.
4. **Fouling and material selection** are absent; corrosion guidance is limited
   to dew-point warnings.

## Change log

- v0.1.0 initial mapping.
- v0.2.0 added Q-T segmentation, net-power accounting, dew-point checks,
  rough sizing, and NASA-7 property correlation rows.
- v0.3.0 added Track B detailed ORC cycle mapping (`orc_detailed_cycle`).
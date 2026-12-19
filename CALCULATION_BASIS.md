# Calculation Basis

## Purpose

This document defines the engineering calculation philosophy for WHRS ORC before solver code is written.

The first priority is to produce physically correct, explainable, and testable calculations for:
- waste heat availability in gas turbine exhaust
- heat transfer into thermal oil
- heat transfer from thermal oil into the ORC working fluid
- gross and later net electric power production

## Core engineering principles

- Use explicit control volumes.
- Keep all internal units in SI.
- Separate property lookup from balance equations.
- Prefer transparent energy balances over opaque fitted shortcuts.
- Block non-physical solutions instead of hiding them.
- Return:
  - values
  - warnings
  - assumptions
  - calc_trace
  - blocked state, when required

## Plant calculation boundary

The long-term plant boundary is:
- exhaust gas from the turbine outlet
- waste heat recovery boiler / thermal-oil heater
- thermal-oil circulation path
- ORC preheater / evaporator / superheater
- ORC turbine-generator
- pump and optional recuperator
- condenser and later parasitic consumers

## Release strategy

### Release track A - quick screening

Use this track first to support rapid engineering checks.

Target outputs:
- available exhaust heat
- recovered heat to thermal oil
- heat delivered to ORC
- supported ORC working-fluid temperature gain
- gross electric power, either:
  - user-entered for back-calculated efficiency, or
  - estimated from screening gross-efficiency basis
- boiler efficiency
- ORC gross efficiency
- overall gross system efficiency

### Release track B - detailed thermodynamic model

Use this track after the thermal backbone is trusted.

Target outputs:
- state-point table
- stage-wise ORC heat-transfer duties
- turbine and pump thermodynamic states
- gross and net power breakdown
- full warning and assumption trace

## Two user workflows

The product should support two distinct workflows:

### 1. Existing plant performance workflow

Use when the user has measured or known operating data.

Typical waste heat boiler inputs:
- exhaust composition
- exhaust inlet temperature
- exhaust outlet temperature
- exhaust mass flow
- selected thermal oil
- oil inlet temperature
- oil outlet temperature
- oil mass flow

Primary outputs:
- transferred heat
- available heat
- boiler efficiency
- closure check

### 2. Design workflow

Use when the user wants the program to estimate missing performance values from a chosen design focus.

Typical waste heat boiler inputs:
- exhaust composition
- exhaust inlet temperature
- exhaust mass flow
- selected thermal oil
- oil inlet temperature
- oil mass flow
- one chosen design driver

The design workflow should not solve from underdefined inputs.
At least one governing target or constraint must be selected by the user.

For the first release, the selectable waste heat boiler design drivers should be:
- minimum stack temperature
- target boiler efficiency
- target oil outlet temperature
- target transferred power
- exchanger effectiveness or UA
- minimum pinch approach

The selected design driver becomes part of the calculation basis and result metadata.

## First-release ORC simplification

For the first release, do not force a detailed turbine, pump, and phase-resolved cycle model.

Instead:
- calculate heat taken from thermal oil
- calculate ORC absorbed heat
- calculate working-fluid temperature gain only in supported screening mode
- estimate gross electric power from absorbed ORC heat
- report explicit screening efficiency basis

If a requested working-fluid path cannot be supported safely in temperature-based screening mode, block that path and require duty-based screening or later detailed modeling.

## First KPI definitions

Use these names consistently:

- `Q_exhaust_available`
  - heat available in the exhaust above the chosen minimum stack temperature
- `Q_boiler_transferred`
  - heat released by exhaust and transferred through the waste heat boiler
- `Q_oil_absorbed`
  - heat gained by thermal oil
- `Q_orc_absorbed`
  - heat absorbed by the ORC working fluid across its heater train
- `P_gross_electric`
  - gross electric output at generator terminals
- `P_net_electric`
  - gross electric output minus pumps, fans, and other internal loads

Efficiency definitions:
- `eta_boiler = Q_oil_absorbed / Q_exhaust_available`
- `eta_orc_gross = P_gross_electric / Q_orc_absorbed`
- `eta_system_gross = P_gross_electric / Q_exhaust_available`
- `eta_system_net = P_net_electric / Q_exhaust_available`

Do not reuse a single label like `efficiency` without naming its basis.

## First-principles energy balances

### 1. Exhaust available heat

`Q_exhaust_available = m_dot_exh * integral(cp_exh_mix(T) dT, T_stack_min to T_exh_in)`

First-pass approximation when a validated average heat capacity is acceptable:

`Q_exhaust_available ~= m_dot_exh * cp_exh_avg * (T_exh_in - T_stack_min)`

### 2. Heat released by exhaust across the boiler

`Q_boiler_transferred = m_dot_exh * integral(cp_exh_mix(T) dT, T_exh_out to T_exh_in)`

### 3. Heat absorbed by thermal oil

`Q_oil_absorbed = m_dot_oil * integral(cp_oil(T) dT, T_oil_out to T_oil_in)`

Use signed implementation carefully; user-facing reporting should display positive absorbed heat.

Equivalent magnitude form:

`Q_oil_absorbed = m_dot_oil * integral(cp_oil(T) dT, T_oil_in to T_oil_out)`

### 3A. Design-driver examples for the waste heat boiler

If minimum stack temperature is selected:

`Q_exhaust_available = m_dot_exh * integral(cp_exh_mix(T) dT, T_stack_min to T_exh_in)`

If target boiler efficiency is selected:

`Q_target = eta_boiler_target * Q_exhaust_available`

If target oil outlet temperature is selected:

`Q_target = m_dot_oil * integral(cp_oil(T) dT, T_oil_in to T_oil_out_target)`

If target transferred power is selected:

`Q_target = Q_transferred_target`

If exchanger effectiveness is selected:

`Q_target = effectiveness * Q_max`

If a UA-based method is selected later:

`Q_target = UA * LMTD`

If minimum pinch approach is selected:
- solve the exchanger with the pinch condition enforced at the limiting end
- block the result if the requested duty violates the selected minimum pinch

### 4. Heat absorbed by ORC working fluid

`Q_orc_absorbed = sum(Q_stage_i)`

For a single heater:

`Q_orc_absorbed = m_dot_wf * (h_wf_out - h_wf_in)`

For staged heating:
- preheater duty
- evaporator duty
- superheater duty
- optional recuperator contribution reported separately

### 5. Screening ORC temperature gain

For supported single-phase screening cases:

`delta_t_wf = T_wf_out - T_wf_in`

If a validated average heat capacity is available and the path is single phase:

`Q_orc_absorbed ~= m_dot_wf * cp_wf_avg * delta_t_wf`

If the path is not safely supported by a screening property method, do not fake a temperature-only result.

### 6. Screening gross electric power basis

For the first release:

`P_gross_electric = eta_orc_gross_screening * Q_orc_absorbed`

Or, when gross power is known from plant data:

`eta_orc_gross_screening = P_gross_electric / Q_orc_absorbed`

### 7. Future detailed turbine and pump power basis

Detailed cycle formulas will be frozen later, but the reporting basis should remain:

- `W_turbine = m_dot_wf * (h_turb_in - h_turb_out_actual)`
- `W_pump = m_dot_wf * (h_pump_out_actual - h_pump_in)`
- `P_gross_electric = eta_mech_gen * W_turbine`
- `P_net_electric = P_gross_electric - P_pump - P_aux`

### 7A. Screening net-power accounting

`P_gross_electric` is defined at the generator terminals. Therefore:

`P_net_electric = P_gross_electric - P_pump_orc/eta_motor - P_pump_oil - P_fan_acc - P_aux`

No additional generator-efficiency multiplication is applied; multiplying the generator-terminal power again by `eta_gen` would double count the generator loss. Every default parasitic efficiency or power value is reported as an explicit assumption record, never silently assumed.

`eta_system_net = P_net_electric / Q_exhaust_available`

### 8. Waste heat boiler Q-T segmentation

The boiler transfers are discretized into `N` equal-heat segments (N = 20 in the first implementation). For each segment boundary:

- hot-side temperature is solved from the gas heat-release integral
- cold-side temperature is solved from the oil heat-gain integral

The minimum hot-cold approach is evaluated on the internal pinch profile:

`Delta_T_pinch,min = min_i (T_gas(Q_i) - T_oil(Q_i))`

The terminal-approach check alone is not sufficient when heat capacities vary nonlinearly with temperature. The discretized `Q-T` profile is exposed in the boiler result metadata for reporting and UI plotting.

Design drivers based on the segment profile:

- `MINIMUM_PINCH_APPROACH`: solve the oil outlet (or transferred heat) so that `Delta_T_pinch,min` equals the requested target.
- `TARGET_UA`: `UA = sum_i Q_i / LMTD_i`; solve so the segment-based `UA` equals the requested target.

### 9. Exhaust dew-point guardrails

- Water dew point: `P_H2O = y_H2O * P_exhaust`; `T_dew` is computed from the Antoine equation for water (0-100 C) inverted on partial pressure.
- Acid dew point: gated behind an explicit fuel-sulfur or SO3 input; implemented with the Halstead-Hastings empirical correlation `T_adp_C = 255.0 + 27.6*log10(P_H2O) + 18.7*log10(P_SO3)` with partial pressures in atmospheres. When only `fuel_sulfur_ppm` is given, a screening SO3 volume fraction is estimated as `so3_ppm = fuel_sulfur_ppm * 0.05` (5% sulfur-to-SO3 conversion) and reported as an explicit assumption.
- If the resolved stack temperature falls below either dew point, the result raises `VAL-STACK-DEW` as a WARNING (never a blocked state), with operator guidance.
- When no H2O mole fraction is available in the exhaust composition, the water dew-point check is skipped with an explicit assumption; the acid check is skipped when neither sulfur input is provided.

### 10. Rough exchanger sizing and oil film temperature

`A_approx = Q_transferred / (U_typical * LMTD)` is an indicative screening estimate based on a typical overall heat-transfer coefficient (`U_default ~= 40 W/m2/K`). It is reported with an explicit assumption (`ASM-BOILER-UA`) and is not a substitute for a detailed design.

When the thermal-oil catalog carries a maximum film temperature, a screening film-temperature estimate `T_film = T_oil_bulk + 0.3*(T_gas_hot - T_oil_bulk)` with `T_oil_bulk = (T_oil_in + T_oil_out)/2` and conservative `T_gas_hot = T_exhaust_in` is checked and a WARNING (`VAL-OIL-FILM`) is raised on exceedance.

## Required validation rules

Always validate at least:
- mass flows are positive
- fraction sums close to one
- hot-side inlet temperature is greater than hot-side outlet temperature
- cold-side outlet temperature is greater than cold-side inlet temperature when heating is expected
- minimum pinch or approach temperature remains positive
- stack temperature is not driven below the selected limit
- oil maximum bulk temperature is not exceeded
- phase/state requests are compatible with the chosen property backend
- unsupported ORC two-phase paths are blocked in simplified temperature mode
- solved heat duty does not exceed the physically available upstream heat
- energy closure error remains within the configured tolerance

## Property strategy

Preferred direction:
- exhaust gas mixture: `Cantera` or another validated mixture-capable path
- working fluid and many pure-fluid states: `CoolProp`
- supporting engineering correlations and constants: `thermo`, `chemicals`, `ht`

The deterministic `CORRELATION` fallback for exhaust mixtures uses NASA Glenn
7-coefficient polynomials (McBride et al., TP-2002-211556): `cp/R = a1 + a2*T + a3*T^2 + a4*T^3 + a5*T^4`, per component, with a low/high temperature switch at 1000 K, then molar-weight averaging over the composition. The source label is `correlation_nasa7`. Benchmarks and pinned regression tests run on this path so results are reproducible without any external property package.

Do not lock the whole application to a single property tool if that tool is weak for one part of the plant.

## Calculation trace contract

Every important solve result should expose enough detail to answer:
- what inputs were used
- what assumptions were applied
- which backend supplied the properties
- which equations or mode were used
- why a warning or blocked state was triggered

## Benchmark expectation

Before the product is trusted, compare key solver outputs against at least one of:
- known plant data
- vendor thermal-oil data
- hand calculations
- literature examples
- prior validated internal cases

## Equation reference table

| Eq. # | Module / Calculation | Equation | Variables | Source / Notes |
|-------|---------------------|----------|-----------|----------------|
| **1** | Exhaust available heat (screening) | `Q_exh_avail = m_exh ∫ cp_exh(T) dT | T_stack_min → T_exh_in` | `m_exh` [kg/s], `cp_exh` [J/kg/K] | Energy balance; NASA-7 polynomials per component, mole-fraction weighted |
| **2** | Boiler transferred heat | `Q_boiler = m_exh ∫ cp_exh(T) dT | T_exh_out → T_exh_in` | `T_exh_out` [K] resolved or input | Discretized into N=20 equal-heat segments |
| **3** | Oil absorbed heat | `Q_oil = m_oil ∫ cp_oil(T) dT | T_oil_in → T_oil_out` | `m_oil` [kg/s], `cp_oil` [J/kg/K] | Linear Cp or DIPPR via thermo/chemicals; 16-segment trapezoidal integration |
| **4** | Boiler efficiency (first law) | `η_boiler = Q_oil / Q_exh_avail` | — | Reported with closure error |
| **5** | Energy closure error | `closure = (Q_boiler - Q_oil) / max(|Q_boiler|, |Q_oil|, 1)` | — | Must be ≤ `max_closure_fraction` (default 3%) |
| **6** | Q-T profile boundaries | `T_gas(Q_i) = T_exh_in - ∫ cp_exh⁻¹ dQ`<br>`T_oil(Q_i) = T_oil_in + ∫ cp_oil⁻¹ dQ` | `Q_i = i·Q_total/N` | Solved via `solve_outlet_temp_k` per segment |
| **7** | Segment pinch (discrete) | `ΔT_pinch,discrete = min_i (T_gas(Q_i) - T_oil(Q_i))` | — | Used for validation & design drivers |
| **8** | Spline-based pinch (PCHIP) | `ΔT_pinch,true = min_{t∈[0,1]} PCHIP(Q_i, ΔT_i)` | Piecewise cubic Hermite interpolation | Fritsch-Carlson monotone-preserving; avoids overshoot |
| **9** | Segment LMTD | `LMTD_i = (ΔT_{i-1} - ΔT_i) / ln(ΔT_{i-1}/ΔT_i)` | `ΔT_{i-1}, ΔT_i > 0` | If `ΔT` equal, `LMTD = ΔT` |
| **10** | Total UA (segmented) | `UA_total = Σ (Q_i / LMTD_i)` | `Q_i` = heat per segment | Used for `TARGET_UA` design driver |
| **11** | Rough exchanger area | `A_approx = UA_total / U_typical` | `U_typical` [W/m²/K] user input | Screening estimate only (`ASM-BOILER-UA`) |
| **12** | Oil film temperature (screening) | `T_film = T_oil_bulk + 0.3·(T_gas_hot − T_oil_bulk)`, `T_oil_bulk = (T_oil_in + T_oil_out)/2` | `T_gas_hot` = exhaust inlet [K] (conservative) | Checked vs `max_film_temp`; raises `VAL-OIL-FILM` (`ASM-OIL-FILM`) |
| **13** | ORC absorbed heat (staged) | `Q_orc = Σ Q_stage,i` | Per-stage duty fractions sum to 1 | Stages: preheater, evaporator, superheater |
| **14** | ORC specific enthalpy gain | `Δh_wf = h(T_wf_out, P) - h(T_wf_in, P)` | `h` via CoolProp HEOS (exact, incl. latent) | `wf_enthalpy_gain_j_kg` metric |
| **15** | Screening gross electric power | `P_gross = η_orc_screening · Q_orc` | `η_orc_screening` user input or back-calculated | Phase 1 screening only |
| **16** | Net electric power | `P_net = P_gross - P_pump_orc/η_motor - P_pump_oil - P_fan_acc - P_aux` | Parasitic loads explicit | No double-counted `η_gen` |
| **17** | Exergy destruction (boiler) | `Ex_dest = T₀ [m_exh Δs_exh + m_oil Δs_oil]` | `T₀` ambient [K], `Δs` [J/kg/K] | `exergy_destruction_w` metric |
| **18** | Exergy efficiency (boiler) | `η_ex = Ex_oil_gain / Ex_exh_loss`<br>`Ex_exh_loss = T₀ m_exh (-Δs_exh)` | `Δs_exh = s(T_out) - s(T_in)` | `exergy_efficiency` metric; `η_ex ≤ η_boiler` always |
| **19** | Exhaust entropy (ideal gas mix) | `s_mix = Σ y_i [s_i°(T) - R_i ln(y_i P/P°)]` | NASA-7 `s°(T)` or CoolProp/Cantera | `entropy_j_kg_k` method |
| **20** | Oil entropy (incompressible) | `s(T) = ∫ cp(T)/T dT | 298.15 → T` | Linear or DIPPR `cp(T)` | `entropy_j_kg_k` method |
| **21** | Water dew point (Antoine) | `log10(P_H2O/mmHg) = 8.07131 - 1730.63/(T_C+233.426)` | `P_H2O = y_H2O P_exhaust` | `water_dew_point_k()`; raises `VAL-STACK-DEW` |
| **22** | Acid dew point (Halstead-Hastings) | `T_adp_C = 255.0 + 27.6·log10(P_H2O) + 18.7·log10(P_SO3)` | `P` in atm; `SO3` from `fuel_sulfur·0.05` | `acid_dew_point_k()`; raises `VAL-STACK-DEW` |
| **23** | Bounded root tolerance | `|f(x)-target| ≤ max(tol_abs, tol_rel·|target|)` | Default `1.0 J/kg`, `1e-6 rel` | `bounded_root()` in `numeric.py` |
| **24** | Adaptive Q-T refinement | Refine where `|d(ΔT)/dQ| > 0.05 K/segment` | Midpoint insertion | Phase 1.1 enhancement |
| **25** | Design driver: Min pinch | Solve `oil_out` s.t. `ΔT_pinch,true = target` | Brent/bisection on `oil_out` | Uses spline pinch detection |
| **26** | Design driver: Target UA | Solve `oil_out` s.t. `UA_total = target` | Brent/bisection on `oil_out` | Uses segmented UA sum |
| **27** | Detailed ORC pump state | `w_pump_is = h(P_evap, s_1) - h_1`, `h_2 = h_1 + w_pump_is / η_pump` | `1` = condenser exit (`T_sat,cond − ΔT_sub`) | CoolProp HEOS `(P, S)` and `(P, H)` |
| **28** | Detailed ORC turbine state | `w_turb_is = h_3 - h(P_cond, s_3)`, `h_4 = h_3 - η_turb · w_turb_is` | `3` = turbine inlet (`T_sat,evap + ΔT_sup`) | Blocks if `x_4 < min_turbine_exit_quality` (`VAL-ORC-WET`) |
| **29** | Detailed ORC recuperator | `q_recup = ε_recup · min(h_4 − h_hot_lim, h_cold_lim − h_2)` | `h_2r = h_2 + q_recup`, `h_4r = h_4 − q_recup` | Non-condensing/non-boiling limits; blocks on `VAL-HX-003` |
| **30** | Detailed ORC heater zones | `Q_pre = ṁ_wf (h_f,evap − h_2r)`, `Q_evap = ṁ_wf h_fg`, `Q_sup = ṁ_wf (h_3 − h_g,evap)` | `Q_orc = Q_pre + Q_evap + Q_sup` | Evaporator pinch checked at `T_oil,evap_out − T_sat,evap` |
| **31** | Detailed ORC condenser | `Q_cond = ṁ_wf (h_4r − h_1)` | Heat rejected to cooling sink | Isobaric condensation + subcooling |
| **32** | Detailed ORC power & efficiency | `P_gross = η_mech_gen · ṁ_wf · w_turb`, `P_net = P_gross − W_pump/η_motor − P_oil − P_fan − P_aux` | `η_th = (w_turb − w_pump) / Δh_heater` | `η_carnot = 1 − T_sat,cond / T_3` |
| **33** | Detailed ORC first-law residual | `res = (Q_orc + W_pump_fluid) − (W_turb_shaft + Q_cond)` | Steady-state cycle closure | Should satisfy `|res| ≈ 0` |
| **34** | Fluid dS/dT classification | `(ds/dT)_sat_vap = [s_g(T_sat + ΔT) − s_g(T_sat − ΔT)] / (2ΔT)` | `> 0.5` dry, `< −0.5` wet, else isentropic | Computed via `classify_fluid_slope()` |
| **35** | Air-cooled condenser (ACC) 2-zone balance | `m_air = Q_cond / (cp_air ΔT_air)`, `T_air,mid = T_air,in + ΔT_air (Q_c / Q_cond)` | `Q_c = Q_cond − Q_desup`, dry air `ρ = P / (R·T_amb)` | Counterflow desuperheat + condensing zones; raises `VAL-ACC-CROSS` / `VAL-ACC-PINCH` |
| **36** | ACC LMTD area & fan power | `A_total = Q_c/(U_c·LMTD_c) + Q_desup/(U_d·LMTD_d)`, `P_fan = (V_air ΔP_air)/(η_fan η_motor)` | Default `U_c=35`, `U_d=22 W/m²/K`, `ΔP=160 Pa` | Rough fin-tube sizing (`ASM-ACC-U`); warns on `VAL-ACC-FAN` |
| **37** | Off-design Stodola & part-load maps | `P_evap = √(P_cond² + f_load² (P_evap,des² − P_cond,des²))`, `η = η_des [1 − c (1 − f_load)²]` | `f_load` thermal load fraction, `η_t >= 0.25 η_des` | Sliding-pressure turbine swallowing + coupled ACC ambient sensitivity (`orc_off_design`) |

## Property backend source labels

| Source label | Provider | Description |
|--------------|----------|-------------|
| `coolprop_heos` | CoolProp | Helmholtz EOS; exact enthalpy/entropy incl. two-phase |
| `cantera` | Cantera | Gas mixture Cp/entropy; gri30.yaml mechanism |
| `thermo` / `chemicals` | thermo/chemicals | DIPPR correlations for pure/mixture Cp, ρ, μ, k |
| `correlation_nasa7` | Internal | NASA-7 7-coeff polynomials (exhaust components) |
| `correlation` | Internal | Linear `cp = a + b·T_C` (thermal oil catalog) |
| `manual` | User input | Constant `cp_const` provided in payload |
| `manual_correlation` | User input | Linear `cp = a + b·T_C` in payload |
| `manual_dippr107` | User input | DIPPR Eq 107 `cp = A + B·T + C·T² + D·T³` (molar) + `mol_weight_kg_mol` in payload |
| `thermo_dippr` | thermo/chemicals | Mixture DIPPR for thermal oil (Faz A detailed) |
| `hybrid` | Mixed | Multiple backends used for different components |

## Model versions

| Module | Model version | Key changes |
|--------|---------------|-------------|
| `waste_heat_boiler` | 0.2.0 | N=20 equal-heat Q-T segmentation, pinch/UA, design drivers |
| `orc_screening_heat_uptake` | 0.2.0 | Multi-stage heater, detailed providers, per-stage sources |
| `orc_screening_power` | 0.2.0 | Net power accounting, parasitic loads, no η_gen double-count |
| `thermal_oil_loop` | 0.2.0 | Adiabatic/loss modes, pump power, delivery temp target |
| `screening_case` | 0.3.0 | Full chain solver, dew-point attachment, exergy metrics |
| `orc_detailed_cycle` | 0.1.0 | Track B phase-aware subcritical ORC cycle (VLE, pump, turbine, recuperator, 3-zone pinch) |
| `air_cooled_condenser` | 0.1.0 | Two-zone desuperheating/condensing ACC air balance, rough LMTD area, and fan parasitic power |
| `orc_off_design` | 0.1.0 | Stodola sliding evaporator pressure, quadratic part-load turbomachinery maps, and ambient ACC sweep |

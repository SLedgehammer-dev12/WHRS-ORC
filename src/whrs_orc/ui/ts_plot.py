from __future__ import annotations

from whrs_orc.domain.models import FluidSpec
from whrs_orc.domain.result_schema import ResultEnvelope
from whrs_orc.properties.catalog import backend_status
from whrs_orc.properties.working_fluid_detailed import WorkingFluidDetailedProvider
from whrs_orc.ui.qt_plot import matplotlib_available


def state_points_table_text(orc_result: ResultEnvelope) -> str:
    """Render Track B ORC state points as plain text without any plotting dependency."""
    rows = orc_result.tables.get("state_points") if orc_result.tables else None
    if not rows:
        return "No ORC state points available for this result."
    lines = ["State               | T (C)   | P (bar) | h (kJ/kg) | s (kJ/kg/K) | Q      | Phase"]
    lines.append("-" * 82)
    for row in rows:
        q_val = row.get("quality")
        q_str = f"{q_val:6.3f}" if isinstance(q_val, (int, float)) else "     -"
        lines.append(
            f"{str(row['state']):19s} | {row['temp_k'] - 273.15:7.2f} | {row['pressure_pa'] / 1e5:7.3f} | "
            f"{row['enthalpy_j_kg'] / 1000.0:9.2f} | {row['entropy_j_kg_k'] / 1000.0:11.4f} | "
            f"{q_str} | {row.get('phase') or '-'}"
        )
    return "\n".join(lines)


def build_ts_plot(orc_result: ResultEnvelope, *, fluid: FluidSpec | None = None):
    """Build a matplotlib T-s cycle figure with optional CoolProp saturation dome."""
    if not matplotlib_available():
        raise RuntimeError("matplotlib is not installed; the T-s plot is unavailable.")
    rows = orc_result.tables.get("state_points") if orc_result.tables else None
    if not rows:
        raise RuntimeError("No ORC state points available for this result.")

    import matplotlib.pyplot as plt

    s_kj = [float(row["entropy_j_kg_k"]) / 1000.0 for row in rows]
    t_c = [float(row["temp_k"]) - 273.15 for row in rows]
    s_loop = s_kj + [s_kj[0]]
    t_loop = t_c + [t_c[0]]

    figure, axis = plt.subplots(figsize=(8, 5.5))

    if fluid is not None and backend_status().get("coolprop", False):
        _overlay_saturation_dome(axis, fluid, orc_result)

    axis.plot(s_loop, t_loop, marker="o", linewidth=2.0, markersize=5, label="ORC Cycle")
    for row, s_val, t_val in zip(rows, s_kj, t_c):
        short_label = str(row["state"]).split("_", 1)[0]
        axis.annotate(
            short_label,
            (s_val, t_val),
            textcoords="offset points",
            xytext=(5, 4),
            fontsize=8,
        )

    meta = orc_result.metadata or {}
    fluid_label = fluid.display_name if fluid is not None else "ORC Working Fluid"
    cls_label = meta.get("fluid_classification") or "-"
    eta_th = orc_result.values["eta_orc_thermal"].value_si * 100.0 if "eta_orc_thermal" in orc_result.values else 0.0
    p_net_kw = orc_result.values["net_electric_power_w"].value_si / 1000.0 if "net_electric_power_w" in orc_result.values else 0.0

    axis.set_xlabel("Specific Entropy s (kJ/kg/K)")
    axis.set_ylabel("Temperature T (C)")
    axis.set_title(f"{fluid_label} ({cls_label}) T-s Diagram | eta_th={eta_th:.2f}% | P_net={p_net_kw:.1f} kW")
    axis.legend()
    axis.grid(True, alpha=0.3)
    figure.tight_layout()
    return figure


def _overlay_saturation_dome(axis, fluid: FluidSpec, orc_result: ResultEnvelope) -> None:
    try:
        provider = WorkingFluidDetailedProvider()
        name = provider.coolprop_name(fluid)
        props = provider._coolprop_props()
        t_crit = float(props("Tcrit", name))
        t_triple = float(props("Ttriple", name))
        t_cond_k = (
            orc_result.values["t_sat_cond_k"].value_si
            if "t_sat_cond_k" in orc_result.values
            else t_triple + 20.0
        )
        t_low = max(t_triple + 5.0, t_cond_k - 25.0)
        t_high = t_crit - 0.5
        if t_high <= t_low:
            return
        n_pts = 25
        temps_k = [t_low + (t_high - t_low) * idx / (n_pts - 1) for idx in range(n_pts)]
        s_liq = [float(props("S", "T", tk, "Q", 0, name)) / 1000.0 for tk in temps_k]
        s_vap = [float(props("S", "T", tk, "Q", 1, name)) / 1000.0 for tk in temps_k]
        t_dome_c = [tk - 273.15 for tk in temps_k]

        s_dome = s_liq + list(reversed(s_vap))
        t_dome = t_dome_c + list(reversed(t_dome_c))
        axis.plot(s_dome, t_dome, linestyle="--", linewidth=1.4, color="#6b7280", label="Saturation Dome")
    except Exception:
        return

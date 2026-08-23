from __future__ import annotations

from whrs_orc.domain.result_schema import ResultEnvelope


def matplotlib_available() -> bool:
    try:
        import matplotlib  # noqa: F401

        return True
    except Exception:
        return False


def qt_profile_table_text(boiler_result: ResultEnvelope) -> str:
    """Render the Q-T profile as plain text without any plotting dependency."""
    profile = boiler_result.metadata.get("qt_profile") if boiler_result.metadata else None
    if not profile:
        return "No Q-T profile available for this boiler result."
    lines = ["Heat Position (kW) | T exhaust (C) | T oil (C) | dT (K)"]
    lines.append("-" * 60)
    for point in profile:
        lines.append(
            f"{point['q_w'] / 1000.0:14.1f} | {point['t_gas_k'] - 273.15:11.1f} | "
            f"{point['t_oil_k'] - 273.15:9.1f} | {point['delta_t_k']:6.1f}"
        )
    return "\n".join(lines)


def build_qt_plot(boiler_result: ResultEnvelope):
    """Build a matplotlib figure of the boiler Q-T profile.

    Raises ``RuntimeError`` when matplotlib is unavailable or no Q-T profile
    exists in the boiler result metadata.
    """
    if not matplotlib_available():
        raise RuntimeError("matplotlib is not installed; the Q-T plot is unavailable.")
    import matplotlib.pyplot as plt

    profile = boiler_result.metadata.get("qt_profile") if boiler_result.metadata else None
    if not profile:
        raise RuntimeError("No Q-T profile available for this boiler result.")

    q_kw = [point["q_w"] / 1000.0 for point in profile]
    t_gas_c = [point["t_gas_k"] - 273.15 for point in profile]
    t_oil_c = [point["t_oil_k"] - 273.15 for point in profile]
    delta_k = [point["delta_t_k"] for point in profile]

    figure, axis = plt.subplots(figsize=(8, 5))
    axis.plot(q_kw, t_gas_c, marker="o", markersize=3, label="Exhaust (hot)")
    axis.plot(q_kw, t_oil_c, marker="o", markersize=3, label="Thermal oil (cold)")
    axis.plot(q_kw, delta_k, marker=".", markersize=3, linestyle="--", label="dT approach")
    axis.set_xlabel("Heat transferred (kW)")
    axis.set_ylabel("Temperature (C) / approach (K)")
    axis.set_title("Boiler Q-T Profile")
    axis.legend()
    axis.grid(True, alpha=0.3)
    figure.tight_layout()
    return figure
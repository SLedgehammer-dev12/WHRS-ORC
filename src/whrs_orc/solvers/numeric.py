from __future__ import annotations

import importlib.util


def scipy_available() -> bool:
    return importlib.util.find_spec("scipy") is not None


def bounded_root(
    func,
    lower: float,
    upper: float,
    target: float,
    *,
    tolerance: float = 1.0,
    rel_tolerance: float = 1.0e-6,
    max_iterations: int = 80,
) -> tuple[float, float]:
    """Solve ``func(x) == target`` for a monotonic ``func`` on ``[lower, upper]``.

    Returns ``(x, func(x))``. When the residual has no sign change inside the
    bracket, the endpoint closest to the target is returned as a bounded guard.
    Uses ``scipy.optimize.brentq`` when scipy is installed and falls back to a
    deterministic bisection loop otherwise.

    Convergence uses combined absolute/relative tolerance:
        |f(x) - target| <= max(tolerance, rel_tolerance * |target|)
    """
    if lower > upper:
        lower, upper = upper, lower

    def residual(x: float) -> float:
        return func(x) - target

    g_lo = residual(lower)
    g_hi = residual(upper)
    if g_lo == 0.0:
        return lower, func(lower)
    if g_hi == 0.0:
        return upper, func(upper)
    if g_lo * g_hi > 0.0:
        if abs(g_lo) <= abs(g_hi):
            return lower, func(lower)
        return upper, func(upper)

    effective_tol = max(tolerance, rel_tolerance * abs(target))

    if scipy_available():
        try:
            from scipy.optimize import brentq  # type: ignore

            root = float(brentq(residual, lower, upper, xtol=1.0e-12, rtol=1.0e-14, maxiter=max_iterations))
            if abs(residual(root)) <= effective_tol:
                return root, func(root)
        except Exception:
            pass

    increasing = g_lo < 0.0 < g_hi
    for _ in range(max_iterations):
        mid = 0.5 * (lower + upper)
        mid_value = func(mid)
        g_mid = mid_value - target
        if g_mid == 0.0 or abs(upper - lower) <= 1.0e-12 + 1.0e-14 * abs(mid):
            return mid, mid_value
        if increasing:
            if g_mid > 0.0:
                upper = mid
            else:
                lower = mid
        else:
            if g_mid > 0.0:
                lower = mid
            else:
                upper = mid

    mid = 0.5 * (lower + upper)
    return mid, func(mid)
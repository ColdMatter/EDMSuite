"""Varian MiniVac (9290290) ion pump controller: analog current output.

Here it runs a Varian noble-diode ion pump (DN63CF). The controller's
analog output is the pump current, 1 V = 1 mA.

Only the current is logged. The pump manual's current-vs-pressure chart
was not reliable in practice (the output can read negative at low
current), so no pressure is derived from it.
"""

from __future__ import annotations

import math

MA_PER_V = 1.0


def ma_from_volts(u):
    """Pump current in mA (negative readings kept as read)."""
    if u is None or not math.isfinite(u):
        return float("nan")
    return u * MA_PER_V


def state(u):
    """'ok', 'negative' (reads below zero) or 'error' (no signal)."""
    if u is None or not math.isfinite(u):
        return "error"
    return "negative" if u < 0 else "ok"

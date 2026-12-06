"""Leybold ITR90 (Ionivac, Pirani + hot-cathode BA) analog output.

The gauge's 0-10 V signal output is logarithmic in pressure:

    p [mbar] = 10 ** ((U - 7.75) / 0.75)        (manual: U = 0.75 log p + 7.75)

so 0.774 V = 5e-10 mbar ... 10 V = 1000 mbar. Below ~0.5 V the gauge is
off or reporting an error, so no pressure is given there.
"""

from __future__ import annotations

import math

U_MIN_V = 0.774         # 5e-10 mbar, bottom of the measuring range
U_MAX_V = 10.0          # 1000 mbar
U_ERROR_V = 0.5         # below: gauge off / error signal
SLOPE_V_PER_DECADE = 0.75
OFFSET_V = 7.75


def mbar_from_volts(u):
    """Pressure in mbar, or NaN where the signal is an error/off level."""
    if u is None or not math.isfinite(u) or u < U_ERROR_V:
        return float("nan")
    return 10.0 ** ((u - OFFSET_V) / SLOPE_V_PER_DECADE)


def volts_from_mbar(p):
    return SLOPE_V_PER_DECADE * math.log10(p) + OFFSET_V


def state(u):
    """'ok', 'under' (below 5e-10 mbar), 'over' (above 1000 mbar) or
    'error' (gauge off / fault)."""
    if u is None or not math.isfinite(u) or u < U_ERROR_V:
        return "error"
    if u < U_MIN_V:
        return "under"
    if u > U_MAX_V + 0.05:
        return "over"
    return "ok"

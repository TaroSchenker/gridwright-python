"""Inverter sizing and DC input current calculations.

Preliminary planning estimates only; does not replace NEC/IEC code verification,
licensed electrical engineering sign-off, or local AHJ inspection.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Tuple

from .wire import fuse_for_current

PURE_SINE_EFFICIENCY = 0.90
MODIFIED_SINE_EFFICIENCY = 0.85

# Run the inverter at no more than 80% of its continuous rating (1 / 0.8 = 1.25).
INVERTER_HEADROOM = 1.25

# Typical inverters deliver ~2x continuous rating momentarily for motor start-up surges.
INVERTER_SURGE_MULTIPLE = 2.0

STANDARD_INVERTER_SIZES: Tuple[int, ...] = (
    300, 500, 1000, 1500, 2000, 3000, 4000, 5000, 6000, 8000, 10000, 12000,
)


@dataclass(frozen=True)
class InverterSizeResult:
    """Inverter sizing recommendation, DC input current, and NEC 125% fuse size."""

    peak_w: float
    min_continuous_w: int
    suggested_w: int
    voltage: float
    dc_amps: float
    fuse_a: Optional[float]


def inverter_dc_amps(
    inverter_w: float,
    voltage: float,
    efficiency: float = PURE_SINE_EFFICIENCY,
) -> float:
    """DC amps an inverter draws from the battery at full continuous output."""
    if voltage <= 0 or efficiency <= 0:
        return 0.0
    return inverter_w / (voltage * efficiency)


def size_inverter(
    running_w: float,
    surge_factor: float = 1.0,
    voltage: float = 12.0,
    efficiency: float = PURE_SINE_EFFICIENCY,
) -> InverterSizeResult:
    """Size an inverter for continuous load headroom (1.25x) and surge capability (2.0x)."""
    if running_w < 0 or voltage <= 0 or efficiency <= 0:
        raise ValueError("running_w must be non-negative and voltage/efficiency must be positive")

    peak_w = running_w * max(1.0, surge_factor)
    needed = max(running_w * INVERTER_HEADROOM, peak_w / INVERTER_SURGE_MULTIPLE)
    min_continuous_w = int(math.ceil(needed / 100.0) * 100)
    suggested_w = next(
        (size for size in STANDARD_INVERTER_SIZES if size >= min_continuous_w),
        int(math.ceil(min_continuous_w / 1000.0) * 1000),
    )
    dc_amps = inverter_dc_amps(suggested_w, voltage, efficiency)
    fuse_a = fuse_for_current(dc_amps)
    return InverterSizeResult(
        peak_w=peak_w,
        min_continuous_w=min_continuous_w,
        suggested_w=suggested_w,
        voltage=voltage,
        dc_amps=dc_amps,
        fuse_a=fuse_a,
    )

"""Solar panel daily output, stored energy, array sizing, charge time, and cold-weather MPPT Voc.

Preliminary planning estimates only; does not replace NEC/IEC code verification,
licensed electrical engineering sign-off, or local AHJ inspection.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .battery import (
    CHARGE_EFFICIENCY,
    BatteryType,
    get_battery_nominal_voltage,
)

# Panel output lost to soiling, wiring, mismatch, ageing, and nameplate tolerance
# (NREL PVWatts default system losses: 14%).
PANEL_DERATE = 0.86
MPPT_EFFICIENCY = 0.95
PWM_EFFICIENCY = 0.75
DEFAULT_SYSTEM_EFFICIENCY = 0.80
DEFAULT_VOC_TEMP_COEFF_PCT_PER_C = -0.30
STC_TEMP_C = 25.0


@dataclass(frozen=True)
class SolarOutputResult:
    """Expected solar array energy production summary."""

    total_watts: float
    daily_wh: float
    monthly_kwh: float
    peak_amps: float
    system_voltage: float


def solar_daily_output(
    panel_watts: float,
    panel_count: int = 1,
    sun_hours: float = 5.0,
    system_efficiency: float = DEFAULT_SYSTEM_EFFICIENCY,
    system_voltage: float = 12.0,
) -> SolarOutputResult:
    """Estimate daily Wh, monthly kWh, and peak charging amps from a solar array."""
    total_watts = float(panel_watts * panel_count)
    daily_wh = total_watts * sun_hours * system_efficiency
    monthly_kwh = (daily_wh * 30.0) / 1000.0
    peak_amps = (total_watts * system_efficiency) / system_voltage if system_voltage > 0 else 0.0
    return SolarOutputResult(
        total_watts=total_watts,
        daily_wh=daily_wh,
        monthly_kwh=monthly_kwh,
        peak_amps=peak_amps,
        system_voltage=system_voltage,
    )


def solar_daily_stored_wh(
    solar_watts: float,
    battery_type: BatteryType = "lifepo4",
    controller_efficiency: float = MPPT_EFFICIENCY,
    sun_hours: float = 5.0,
) -> float:
    """Wh a solar array stores in the battery per day after NREL 0.86 derate, controller, and battery losses."""
    btype = battery_type.lower().strip()
    if btype not in CHARGE_EFFICIENCY:
        raise ValueError(
            f"Unsupported battery_type {battery_type!r}; expected one of {sorted(CHARGE_EFFICIENCY)}"
        )
    return solar_watts * PANEL_DERATE * controller_efficiency * sun_hours * CHARGE_EFFICIENCY[btype]


def calculate_required_solar_watts(
    daily_wh: float,
    sun_hours: float,
    system_efficiency: float = DEFAULT_SYSTEM_EFFICIENCY,
) -> float:
    """Calculate required solar panel wattage for a daily Wh load."""
    if sun_hours <= 0 or system_efficiency <= 0:
        return math.inf
    return daily_wh / (sun_hours * system_efficiency)


def calculate_solar_charge_time(
    battery_ah: float,
    solar_watts: float,
    battery_type: BatteryType = "lifepo4",
    controller_efficiency: float = MPPT_EFFICIENCY,
    sun_hours: float = 5.0,
    system_voltage: float = 12.0,
    start_pct: float = 0.0,
) -> float:
    """Days of sun (at ``sun_hours`` peak sun hours/day) to recharge from ``start_pct`` to 100%."""
    voltage = get_battery_nominal_voltage(battery_type, system_voltage)
    clamped_start = min(100.0, max(0.0, start_pct))
    missing_wh = battery_ah * voltage * (1.0 - clamped_start / 100.0)
    daily_stored = solar_daily_stored_wh(
        solar_watts=solar_watts,
        battery_type=battery_type,
        controller_efficiency=controller_efficiency,
        sun_hours=sun_hours,
    )
    if daily_stored <= 0:
        return math.inf
    return missing_wh / daily_stored


def calculate_mppt_cold_voc(
    voc_stc: float,
    series_count: int = 1,
    min_temp_c: float = -10.0,
    voc_temp_coeff_pct_per_c: float = DEFAULT_VOC_TEMP_COEFF_PCT_PER_C,
    stc_temp_c: float = STC_TEMP_C,
) -> float:
    """Calculate temperature-corrected cold-weather string open-circuit voltage (Voc) for MPPT sizing.

    Formula: ``voc_stc * series_count * (1 + (voc_temp_coeff_pct_per_c / 100) * (min_temp_c - stc_temp_c))``
    """
    if voc_stc < 0 or series_count <= 0:
        raise ValueError("voc_stc must be non-negative and series_count must be positive")
    delta_t = min_temp_c - stc_temp_c
    factor = 1.0 + (voc_temp_coeff_pct_per_c / 100.0) * delta_t
    return round(voc_stc * series_count * factor, 6)

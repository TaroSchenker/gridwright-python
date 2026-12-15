"""Battery bank sizing, Peukert runtime, LiFePO4 resting voltage SoC, and Ah/Wh conversions.

Preliminary planning estimates only; does not replace NEC/IEC code verification,
licensed electrical engineering sign-off, or local AHJ inspection.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Literal, Optional, Tuple

BatteryType = Literal["lifepo4", "lead_acid", "agm"]
LoadType = Literal["ac", "dc"]

LIFEPO4_NOMINAL_12V = 12.8
LEAD_ACID_NOMINAL_12V = 12.0

PEUKERT_EXPONENT: Dict[str, float] = {
    "lifepo4": 1.0,
    "lead_acid": 1.15,
    "agm": 1.15,
}
RATED_HOURS = 20.0

DEFAULT_DOD: Dict[str, float] = {
    "lifepo4": 0.80,
    "lead_acid": 0.50,
    "agm": 0.50,
}

CHARGE_EFFICIENCY: Dict[str, float] = {
    "lifepo4": 0.95,
    "lead_acid": 0.85,
    "agm": 0.85,
}

PURE_SINE_INVERTER_EFFICIENCY = 0.90
COMMON_BATTERY_SIZES_AH: Tuple[int, ...] = (50, 100, 150, 200, 280, 300, 400)

# Resting voltage of a 12V (4-cell) LiFePO4 pack. Published charts vary by 10-20%
# across the flat 13.1-13.3V plateau; a shunt monitor or manufacturer chart is more accurate.
VOLTAGE_SOC_TABLE: Tuple[Tuple[float, int], ...] = (
    (14.6, 100),
    (13.6, 100),
    (13.4, 99),
    (13.3, 90),
    (13.2, 70),
    (13.1, 40),
    (13.0, 30),
    (12.9, 20),
    (12.8, 17),
    (12.0, 9),
    (10.0, 0),
)


@dataclass(frozen=True)
class BatteryBankResult:
    """Battery bank sizing output matching GridWright's battery bank calculator."""

    nominal_voltage: float
    dod: float
    efficiency: float
    temp_derating_factor: float
    required_ah: float
    min_ah: int
    suggested_ah: int
    total_wh: float
    usable_wh: float


def _validate_battery_type(battery_type: str) -> str:
    normalized = battery_type.lower().strip()
    if normalized not in PEUKERT_EXPONENT:
        raise ValueError(
            f"Unsupported battery_type {battery_type!r}; expected one of {sorted(PEUKERT_EXPONENT)}"
        )
    return normalized


def _js_round(value: float) -> int:
    """Match JavaScript Math.round() half-up semantics for non-negative values."""
    return int(math.floor(value + 0.5))


def get_battery_nominal_voltage(
    battery_type: BatteryType = "lifepo4",
    system_voltage: float = 12.0,
) -> float:
    """Nominal voltage of a 12, 24, or 48V bank (12.8V per 12V for LiFePO4, 12.0V for lead-acid/AGM)."""
    btype = _validate_battery_type(battery_type)
    per_12v = LIFEPO4_NOMINAL_12V if btype == "lifepo4" else LEAD_ACID_NOMINAL_12V
    return per_12v * (system_voltage / 12.0)


def get_default_dod(battery_type: BatteryType = "lifepo4") -> float:
    """Recommended depth of discharge (0.80 for LiFePO4, 0.50 for AGM/lead-acid)."""
    btype = _validate_battery_type(battery_type)
    return DEFAULT_DOD[btype]


def capacity_at_current(
    battery_ah: float,
    amps: float,
    battery_type: BatteryType = "lifepo4",
) -> float:
    """Fraction of rated 20-hour Ah capacity available at ``amps`` via Peukert's law (capped at 1.0)."""
    btype = _validate_battery_type(battery_type)
    if amps <= 0 or battery_ah <= 0:
        return 1.0
    k = PEUKERT_EXPONENT[btype]
    return min(1.0, (battery_ah / (amps * RATED_HOURS)) ** (k - 1.0))


def size_battery_bank(
    daily_wh: float,
    autonomy_days: float,
    battery_type: BatteryType = "lifepo4",
    system_voltage: float = 12.0,
    load_type: LoadType = "ac",
    temp_derating_factor: float = 1.0,
    inverter_efficiency: float = PURE_SINE_INVERTER_EFFICIENCY,
    depth_of_discharge: Optional[float] = None,
) -> BatteryBankResult:
    """Size an off-grid battery bank for daily Wh, autonomy days, chemistry, and load type.

    ``temp_derating_factor`` defaults to ``1.0`` (no cold derating). Values in ``(0, 1]``
    scale usable capacity at cold temperatures (e.g., ``0.80`` for cold-weather derating).
    """
    if daily_wh < 0 or autonomy_days < 0:
        raise ValueError("daily_wh and autonomy_days must be non-negative")
    if system_voltage <= 0:
        raise ValueError("system_voltage must be positive")
    if not (0 < temp_derating_factor <= 1.0):
        raise ValueError("temp_derating_factor must be in (0, 1]")
    if load_type not in ("ac", "dc"):
        raise ValueError("load_type must be 'ac' or 'dc'")

    btype = _validate_battery_type(battery_type)
    dod = get_default_dod(btype) if depth_of_discharge is None else depth_of_discharge
    if not (0 < dod <= 1.0):
        raise ValueError("depth_of_discharge must be in (0, 1]")

    voltage = get_battery_nominal_voltage(btype, system_voltage)
    efficiency = 1.0 if load_type == "dc" else inverter_efficiency
    if efficiency <= 0:
        raise ValueError("inverter_efficiency must be positive")

    total_wh_needed = (daily_wh * autonomy_days) / efficiency
    required_wh_capacity = total_wh_needed / (dod * temp_derating_factor)
    required_ah = required_wh_capacity / voltage
    min_ah = int(math.ceil(required_ah))

    suggested_ah = next(
        (size for size in COMMON_BATTERY_SIZES_AH if size >= required_ah),
        int(math.ceil(required_ah / 100.0) * 100) if required_ah > 0 else 0,
    )
    total_wh = round(suggested_ah * voltage, 6)
    usable_wh = round(suggested_ah * voltage * dod * temp_derating_factor, 6)

    return BatteryBankResult(
        nominal_voltage=voltage,
        dod=dod,
        efficiency=efficiency,
        temp_derating_factor=temp_derating_factor,
        required_ah=required_ah,
        min_ah=min_ah,
        suggested_ah=suggested_ah,
        total_wh=total_wh,
        usable_wh=usable_wh,
    )


def calculate_battery_runtime(
    battery_ah: float,
    load_watts: float,
    battery_type: BatteryType = "lifepo4",
    system_voltage: float = 12.0,
    inverter_efficiency: float = PURE_SINE_INVERTER_EFFICIENCY,
    depth_of_discharge: Optional[float] = None,
) -> float:
    """Calculate usable battery runtime in hours, incorporating Peukert derating."""
    btype = _validate_battery_type(battery_type)
    if battery_ah <= 0 or load_watts <= 0 or system_voltage <= 0 or inverter_efficiency <= 0:
        return 0.0
    voltage = get_battery_nominal_voltage(btype, system_voltage)
    dod = get_default_dod(btype) if depth_of_discharge is None else depth_of_discharge
    amps = load_watts / inverter_efficiency / voltage
    if amps <= 0:
        return 0.0
    return (battery_ah * capacity_at_current(battery_ah, amps, btype) * dod) / amps


def voltage_to_soc(voltage: float) -> int:
    """Estimate state of charge (%) from resting 12V (4S) LiFePO4 voltage."""
    if voltage >= 14.6:
        return 100
    if voltage <= 10.0:
        return 0

    for idx in range(len(VOLTAGE_SOC_TABLE) - 1):
        upper_v, upper_soc = VOLTAGE_SOC_TABLE[idx]
        lower_v, lower_soc = VOLTAGE_SOC_TABLE[idx + 1]
        if lower_v < voltage <= upper_v:
            ratio = (voltage - lower_v) / (upper_v - lower_v)
            return _js_round(lower_soc + ratio * (upper_soc - lower_soc))
    return 0


def ah_to_wh(ah: float, voltage: float) -> float:
    """Convert amp-hours to watt-hours."""
    return ah * voltage


def wh_to_ah(wh: float, voltage: float) -> float:
    """Convert watt-hours to amp-hours (returns 0.0 if voltage <= 0)."""
    if voltage <= 0:
        return 0.0
    return wh / voltage


def watts_to_amps(watts: float, voltage: float) -> float:
    """Convert watts to amps (returns 0.0 if voltage <= 0)."""
    if voltage <= 0:
        return 0.0
    return watts / voltage

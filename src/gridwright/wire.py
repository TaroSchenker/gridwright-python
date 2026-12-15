"""DC/AC voltage drop, NEC/ABYC copper wire gauge selection, ASTM B258/IEC 60228 metric conversions, and fuse sizing.

Preliminary planning estimates only; does not replace NEC/IEC code verification,
licensed electrical engineering sign-off, or local AHJ inspection.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Dict, Literal, Optional, Tuple

WireMaterial = Literal["copper", "aluminum"]
CircuitType = Literal["dc", "ac_single", "ac_three"]
CableRun = Literal["bundled", "open_air"]
LengthUnit = Literal["feet", "metres", "meters", "ft", "m"]

# Continuous-load factor: fuse and wire ampacity at 125% of current (NEC 210.19, 215.3).
CONTINUOUS_FACTOR = 1.25
METRES_PER_FOOT = 0.3048

AWG_GAUGES: Tuple[str, ...] = (
    "18", "16", "14", "12", "10", "8", "6", "4", "3", "2", "1",
    "1/0", "2/0", "3/0", "4/0",
)

# Ohms per 1000 feet at 75 C (NEC Chapter 9 Table 8).
WIRE_RESISTANCE: Dict[str, Dict[str, float]] = {
    "18": {"copper": 7.77, "aluminum": 12.8},
    "16": {"copper": 4.89, "aluminum": 8.05},
    "14": {"copper": 3.07, "aluminum": 5.06},
    "12": {"copper": 1.93, "aluminum": 3.18},
    "10": {"copper": 1.21, "aluminum": 2.00},
    "8": {"copper": 0.764, "aluminum": 1.26},
    "6": {"copper": 0.491, "aluminum": 0.808},
    "4": {"copper": 0.308, "aluminum": 0.508},
    "3": {"copper": 0.245, "aluminum": 0.403},
    "2": {"copper": 0.194, "aluminum": 0.319},
    "1": {"copper": 0.154, "aluminum": 0.253},
    "1/0": {"copper": 0.122, "aluminum": 0.201},
    "2/0": {"copper": 0.0967, "aluminum": 0.159},
    "3/0": {"copper": 0.0766, "aluminum": 0.126},
    "4/0": {"copper": 0.0608, "aluminum": 0.100},
}

# Copper ampacity in amps, 75 C column (NEC Tables 310.16/310.17, ABYC E-11, NEC 240.4(D), Table 402.5).
COPPER_AMPACITY: Dict[str, Dict[str, int]] = {
    "bundled": {
        "18": 6, "16": 8, "14": 15, "12": 20, "10": 30, "8": 50, "6": 65,
        "4": 85, "3": 100, "2": 115, "1": 130, "1/0": 150, "2/0": 175,
        "3/0": 200, "4/0": 230,
    },
    "open_air": {
        "18": 6, "16": 8, "14": 15, "12": 20, "10": 30, "8": 65, "6": 95,
        "4": 125, "3": 145, "2": 170, "1": 195, "1/0": 230, "2/0": 265,
        "3/0": 310, "4/0": 360,
    },
}

# Standard fuse and breaker ratings (NEC 240.6(A) plus common blade fuse sizes).
STANDARD_FUSE_SIZES: Tuple[float, ...] = (
    1, 2, 3, 4, 5, 6, 7.5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80,
    90, 100, 110, 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500, 600,
)

# IEC 60228 nominal conductor cross-sections in mm^2.
IEC_SIZES_MM2: Tuple[float, ...] = (
    0.5, 0.75, 1, 1.5, 2.5, 4, 6, 10, 16, 25, 35, 50, 70, 95, 120, 150, 185, 240, 300,
)


@dataclass(frozen=True)
class VoltageDropResult:
    """Voltage drop, percentage drop, load voltage, and conductor power loss."""

    voltage_drop: float
    voltage_drop_percent: float
    voltage_at_load: float
    power_loss: float


@dataclass(frozen=True)
class WireSizeResult:
    """Recommended copper AWG conductor, limiting factor, metric equivalent, and fuse rating."""

    gauge: str
    limited_by: Literal["voltage drop", "ampacity"]
    drop_volts: float
    drop_percent: float
    ampacity: int
    iec_mm2: Optional[float]
    fuse_a: Optional[float]


def _js_round_decimals(value: float, decimals: int) -> float:
    scale = 10 ** decimals
    return math.floor(value * scale + 0.5) / scale


def length_multiplier(circuit_type: CircuitType = "dc") -> float:
    """Round-trip factor: 2 for DC / single-phase AC, sqrt(3) for balanced three-phase AC."""
    return math.sqrt(3.0) if circuit_type == "ac_three" else 2.0


def get_wire_resistance(wire_gauge: str, wire_material: WireMaterial = "copper") -> float:
    """Return ohms per 1000 feet at 75 C for ``wire_gauge`` and ``wire_material`` (0.0 if unknown)."""
    entry = WIRE_RESISTANCE.get(wire_gauge)
    if not entry:
        return 0.0
    return entry[wire_material]


def calculate_voltage_drop(
    wire_length: float,
    wire_gauge: str,
    current: float,
    voltage: float,
    wire_material: WireMaterial = "copper",
    circuit_type: CircuitType = "dc",
) -> VoltageDropResult:
    """Calculate voltage drop, percent drop, load-end voltage, and conductor I^2R power loss."""
    wire_resistance = WIRE_RESISTANCE.get(wire_gauge)
    if not wire_resistance or voltage <= 0:
        return VoltageDropResult(
            voltage_drop=0.0,
            voltage_drop_percent=0.0,
            voltage_at_load=voltage,
            power_loss=0.0,
        )

    resistance_per_foot = wire_resistance[wire_material] / 1000.0
    vd = length_multiplier(circuit_type) * wire_length * current * resistance_per_foot
    vd_pct = (vd / voltage) * 100.0
    v_load = max(0.0, voltage - vd)
    power_loss = (math.sqrt(3.0) if circuit_type == "ac_three" else 1.0) * vd * current

    return VoltageDropResult(
        voltage_drop=_js_round_decimals(vd, 3),
        voltage_drop_percent=_js_round_decimals(vd_pct, 2),
        voltage_at_load=_js_round_decimals(v_load, 3),
        power_loss=_js_round_decimals(power_loss, 2),
    )


def calculate_max_wire_length(
    wire_gauge: str,
    current: float,
    voltage: float,
    max_voltage_drop_percent: float,
    wire_material: WireMaterial = "copper",
    circuit_type: CircuitType = "dc",
) -> float:
    """Calculate maximum one-way wire length in feet for a given voltage drop percentage."""
    wire_resistance = WIRE_RESISTANCE.get(wire_gauge)
    if not wire_resistance or current <= 0 or voltage <= 0:
        return 0.0

    resistance_per_foot = wire_resistance[wire_material] / 1000.0
    max_vd = voltage * (max_voltage_drop_percent / 100.0)
    max_len = max_vd / (length_multiplier(circuit_type) * current * resistance_per_foot)
    return _js_round_decimals(max_len, 1)


def fuse_for_current(amps: float) -> Optional[float]:
    """Return smallest standard fuse/breaker >= 125% of continuous current, or None above 600 A."""
    needed = amps * CONTINUOUS_FACTOR
    for size in STANDARD_FUSE_SIZES:
        if size >= needed:
            return size
    return None


def voltage_drop_volts(gauge: str, amps: float, one_way_feet: float) -> float:
    """Volts lost in a two-wire copper DC run (out and back)."""
    ohms_per_foot = WIRE_RESISTANCE[gauge]["copper"] / 1000.0
    return 2.0 * one_way_feet * amps * ohms_per_foot


def select_wire_gauge(
    amps: float,
    one_way_feet: float,
    voltage: float,
    max_drop_fraction: float = 0.03,
    cable_run: CableRun = "bundled",
) -> Optional[WireSizeResult]:
    """Select smallest copper AWG passing both voltage drop and 125% ampacity, or None if > 4/0."""
    if cable_run not in COPPER_AMPACITY:
        raise ValueError(f"Unsupported cable_run {cable_run!r}; expected 'bundled' or 'open_air'")
    if amps < 0 or one_way_feet < 0 or voltage <= 0 or max_drop_fraction <= 0:
        raise ValueError("amps/one_way_feet must be non-negative and voltage/max_drop_fraction positive")

    ampacity_table = COPPER_AMPACITY[cable_run]
    allowed_drop = voltage * max_drop_fraction
    needed_ampacity = amps * CONTINUOUS_FACTOR

    def passes_drop(g: str) -> bool:
        return voltage_drop_volts(g, amps, one_way_feet) <= allowed_drop

    def passes_ampacity(g: str) -> bool:
        return ampacity_table[g] >= needed_ampacity

    gauge = next((g for g in AWG_GAUGES if passes_drop(g) and passes_ampacity(g)), None)
    if gauge is None:
        return None

    drop_v = round(voltage_drop_volts(gauge, amps, one_way_feet), 6)
    drop_gauge = next((g for g in AWG_GAUGES if passes_drop(g)), None)
    limited_by: Literal["voltage drop", "ampacity"] = (
        "voltage drop" if drop_gauge == gauge else "ampacity"
    )
    return WireSizeResult(
        gauge=gauge,
        limited_by=limited_by,
        drop_volts=drop_v,
        drop_percent=(drop_v / voltage) * 100.0,
        ampacity=ampacity_table[gauge],
        iec_mm2=iec_size_at_least(gauge),
        fuse_a=fuse_for_current(amps),
    )


def max_amps_for_run(
    gauge: str,
    one_way_feet: float,
    voltage: float,
    max_drop_fraction: float = 0.03,
    cable_run: CableRun = "bundled",
) -> float:
    """Maximum continuous amps a copper AWG gauge can carry on a two-wire DC run."""
    if gauge not in WIRE_RESISTANCE:
        raise ValueError(f"Unknown AWG gauge {gauge!r}")
    if cable_run not in COPPER_AMPACITY:
        raise ValueError(f"Unsupported cable_run {cable_run!r}")
    if one_way_feet <= 0:
        return COPPER_AMPACITY[cable_run][gauge] / CONTINUOUS_FACTOR

    ohms_per_foot = WIRE_RESISTANCE[gauge]["copper"] / 1000.0
    drop_limit = (voltage * max_drop_fraction) / (2.0 * one_way_feet * ohms_per_foot)
    ampacity_limit = COPPER_AMPACITY[cable_run][gauge] / CONTINUOUS_FACTOR
    return min(drop_limit, ampacity_limit)


def _gauge_number(gauge: str) -> int:
    match = re.match(r"^(\d)/0$", gauge.strip())
    if match:
        return 1 - int(match.group(1))
    return int(gauge.strip())


def awg_area_mm2(gauge: str) -> float:
    """Cross-sectional area of a solid AWG conductor in mm^2 (ASTM B258)."""
    diameter_mm = 0.005 * (92.0 ** ((36 - _gauge_number(gauge)) / 39.0)) * 25.4
    return (math.pi / 4.0) * (diameter_mm ** 2)


def format_mm2(area: float) -> str:
    """Format conductor area the way electrical tables print it."""
    if area >= 100.0:
        return f"{area:.0f}"
    if area >= 10.0:
        return f"{area:.1f}"
    return f"{area:.3g}"


def iec_size_at_least(gauge: str) -> Optional[float]:
    """Smallest IEC 60228 nominal size (mm^2) at least as large as the given AWG conductor."""
    area = awg_area_mm2(gauge)
    for size in IEC_SIZES_MM2:
        if size >= area:
            return size
    return None


def to_feet(length: float, unit: LengthUnit = "feet") -> float:
    """Convert length from feet or metres/meters to feet."""
    if unit in ("metres", "meters", "m"):
        return length / METRES_PER_FOOT
    if unit in ("feet", "ft"):
        return length
    raise ValueError(f"Unsupported length unit {unit!r}")


def from_feet(feet: float, unit: LengthUnit = "feet") -> float:
    """Convert length in feet to feet or metres/meters."""
    if unit in ("metres", "meters", "m"):
        return feet * METRES_PER_FOOT
    if unit in ("feet", "ft"):
        return feet
    raise ValueError(f"Unsupported length unit {unit!r}")

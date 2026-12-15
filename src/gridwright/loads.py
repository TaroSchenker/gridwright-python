"""Daily load audit and generator sizing calculations.

Preliminary planning estimates only; does not replace NEC/IEC code verification,
licensed electrical engineering sign-off, or local AHJ inspection.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence, Tuple, Union


@dataclass(frozen=True)
class SelectedLoad:
    """Single appliance or motor load for generator sizing."""

    name: str
    qty: int
    running_w: float
    starting_w: float
    volts_240: bool = False


@dataclass(frozen=True)
class LoadItem:
    """Appliance load with daily operating hours for a Wh load audit."""

    name: str
    running_w: float
    hours_per_day: float
    qty: int = 1
    starting_w: Optional[float] = None
    volts_240: bool = False

    @property
    def effective_starting_w(self) -> float:
        if self.starting_w is None:
            return self.running_w
        return max(self.starting_w, self.running_w)

    @property
    def daily_wh(self) -> float:
        if self.qty <= 0 or self.running_w <= 0 or self.hours_per_day <= 0:
            return 0.0
        return self.running_w * self.qty * self.hours_per_day


@dataclass(frozen=True)
class GeneratorSize:
    """Generator sizing breakdown matching GridWright's generator calculator."""

    running_w: float
    starting_w: float
    biggest_starter: Optional[str]
    biggest_start_extra_w: float
    recommended_running_w: int
    recommended_starting_w: int
    needs_240v: bool
    load_count: int


@dataclass(frozen=True)
class LoadAudit:
    """Daily Wh energy audit and concurrent running/starting power summary."""

    daily_wh: float
    running_w: float
    starting_w: float
    biggest_starter: Optional[str]
    biggest_start_extra_w: float
    needs_240v: bool
    load_count: int
    items: Tuple[LoadItem, ...]


def ceil_to(value: float, step: int) -> int:
    """Round a numeric value up to the next multiple of ``step``."""
    if step <= 0:
        raise ValueError("step must be positive")
    return int(math.ceil(value / step) * step)


def size_generator(
    loads: Sequence[Union[SelectedLoad, LoadItem]],
    headroom_pct: float = 20.0,
) -> GeneratorSize:
    """Size a backup generator from concurrent running loads and largest single start-up surge.

    Method: sum running watts across all active loads, then add only the single largest
    start-up surge delta (motors start one at a time, so start-up surges do not stack).
    """
    active = [load for load in loads if load.qty > 0 and load.running_w > 0]
    running_w = float(sum(load.running_w * load.qty for load in active))

    biggest_starter: Optional[str] = None
    biggest_start_extra_w = 0.0
    for load in active:
        start_w = (
            load.effective_starting_w
            if isinstance(load, LoadItem)
            else load.starting_w
        )
        extra = max(0.0, start_w - load.running_w)
        if extra > biggest_start_extra_w:
            biggest_start_extra_w = extra
            biggest_starter = load.name

    starting_w = running_w + biggest_start_extra_w
    recommended_running_w = ceil_to(running_w * (1.0 + max(0.0, headroom_pct) / 100.0), 100)
    recommended_starting_w = max(ceil_to(starting_w, 100), recommended_running_w)

    return GeneratorSize(
        running_w=running_w,
        starting_w=starting_w,
        biggest_starter=biggest_starter,
        biggest_start_extra_w=biggest_start_extra_w,
        recommended_running_w=recommended_running_w,
        recommended_starting_w=recommended_starting_w,
        needs_240v=any(load.volts_240 for load in active),
        load_count=sum(load.qty for load in active),
    )


def audit_loads(items: Iterable[LoadItem]) -> LoadAudit:
    """Compute daily Wh consumption, concurrent running watts, and largest start-up surge."""
    normalized = tuple(items)
    active = [item for item in normalized if item.qty > 0 and item.running_w > 0]
    daily_wh = float(sum(item.daily_wh for item in active))
    gen = size_generator(active, headroom_pct=0.0)
    return LoadAudit(
        daily_wh=daily_wh,
        running_w=gen.running_w,
        starting_w=gen.starting_w,
        biggest_starter=gen.biggest_starter,
        biggest_start_extra_w=gen.biggest_start_extra_w,
        needs_240v=gen.needs_240v,
        load_count=gen.load_count,
        items=normalized,
    )

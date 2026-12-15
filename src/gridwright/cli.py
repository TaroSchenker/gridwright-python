"""Command-line interface for GridWright off-grid power calculations."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .battery import (
    calculate_battery_runtime,
    size_battery_bank,
    voltage_to_soc,
)
from .inverter import size_inverter
from .loads import LoadItem, audit_loads, size_generator
from .solar import (
    DEFAULT_SYSTEM_EFFICIENCY,
    DEFAULT_VOC_TEMP_COEFF_PCT_PER_C,
    MPPT_EFFICIENCY,
    calculate_mppt_cold_voc,
    calculate_required_solar_watts,
    calculate_solar_charge_time,
    solar_daily_output,
    solar_daily_stored_wh,
)
from .wire import (
    AWG_GAUGES,
    calculate_max_wire_length,
    calculate_voltage_drop,
    select_wire_gauge,
    to_feet,
)

DISCLAIMER = (
    "Preliminary planning estimates only; does not replace NEC/IEC code verification, "
    "licensed electrical engineering sign-off, or local AHJ inspection."
)


def _parse_load_spec(spec: str) -> LoadItem:
    """Parse 'Name:running_w:hours[:starting_w[:qty]]' into a LoadItem."""
    parts = [p.strip() for p in spec.split(":")]
    if len(parts) < 3 or len(parts) > 5:
        raise argparse.ArgumentTypeError(
            f"Invalid --item {spec!r}; expected 'Name:watts:hours[:starting_w[:qty]]'"
        )
    name = parts[0] or "Load"
    try:
        running_w = float(parts[1])
        hours = float(parts[2])
        starting_w = float(parts[3]) if len(parts) >= 4 and parts[3] != "" else None
        qty = int(parts[4]) if len(parts) == 5 and parts[4] != "" else 1
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid numeric value in --item {spec!r}: {exc}") from exc
    return LoadItem(
        name=name,
        running_w=running_w,
        hours_per_day=hours,
        qty=qty,
        starting_w=starting_w,
    )


def _emit(payload: Dict[str, Any], as_json: bool, title: str) -> int:
    if as_json:
        out = dict(payload)
        out["disclaimer"] = DISCLAIMER
        print(json.dumps(out, indent=2, sort_keys=False))
        return 0

    print(f"GridWright — {title}")
    print("-" * (len(title) + 13))
    for key, value in payload.items():
        if isinstance(value, (dict, list)):
            print(f"{key}: {json.dumps(value)}")
        elif isinstance(value, float):
            print(f"{key}: {value:.4g}")
        else:
            print(f"{key}: {value}")
    print(f"\nNote: {DISCLAIMER}")
    return 0


def _cmd_load(args: argparse.Namespace) -> int:
    items: List[LoadItem] = list(args.item)
    audit = audit_loads(items)
    gen = size_generator(items, headroom_pct=args.headroom_pct)
    payload: Dict[str, Any] = {
        "daily_wh": round(audit.daily_wh, 2),
        "running_w": audit.running_w,
        "starting_w": audit.starting_w,
        "biggest_starter": audit.biggest_starter,
        "biggest_start_extra_w": audit.biggest_start_extra_w,
        "recommended_generator_running_w": gen.recommended_running_w,
        "recommended_generator_starting_w": gen.recommended_starting_w,
        "load_count": audit.load_count,
        "needs_240v": audit.needs_240v,
    }
    return _emit(payload, args.json, "Load Audit & Generator Sizing")


def _cmd_solar(args: argparse.Namespace) -> int:
    payload: Dict[str, Any] = {}
    if args.daily_wh is not None:
        req_w = calculate_required_solar_watts(
            daily_wh=args.daily_wh,
            sun_hours=args.sun_hours,
            system_efficiency=args.efficiency,
        )
        payload["required_solar_watts"] = round(req_w, 3)

    if args.panel_watts is not None:
        output = solar_daily_output(
            panel_watts=args.panel_watts,
            panel_count=args.panel_count,
            sun_hours=args.sun_hours,
            system_efficiency=args.efficiency,
            system_voltage=args.voltage,
        )
        payload["array_watts"] = output.total_watts
        payload["daily_output_wh"] = round(output.daily_wh, 2)
        payload["monthly_output_kwh"] = round(output.monthly_kwh, 3)
        payload["peak_amps"] = round(output.peak_amps, 2)
        stored = solar_daily_stored_wh(
            solar_watts=output.total_watts,
            battery_type=args.battery_type,
            controller_efficiency=args.controller_efficiency,
            sun_hours=args.sun_hours,
        )
        payload["daily_stored_wh"] = round(stored, 2)
        if args.battery_ah is not None:
            days = calculate_solar_charge_time(
                battery_ah=args.battery_ah,
                solar_watts=output.total_watts,
                battery_type=args.battery_type,
                controller_efficiency=args.controller_efficiency,
                sun_hours=args.sun_hours,
                system_voltage=args.voltage,
                start_pct=args.start_pct,
            )
            payload["charge_days"] = round(days, 3)

    if args.voc_stc is not None:
        cold_voc = calculate_mppt_cold_voc(
            voc_stc=args.voc_stc,
            series_count=args.series,
            min_temp_c=args.min_temp_c,
            voc_temp_coeff_pct_per_c=args.voc_temp_coeff,
        )
        payload["cold_voc"] = cold_voc

    if not payload:
        raise SystemExit("Provide at least one of --daily-wh, --panel-watts, or --voc-stc.")
    return _emit(payload, args.json, "Solar Array & MPPT Sizing")


def _cmd_battery(args: argparse.Namespace) -> int:
    payload: Dict[str, Any] = {}
    if args.daily_wh is not None:
        bank = size_battery_bank(
            daily_wh=args.daily_wh,
            autonomy_days=args.autonomy_days,
            battery_type=args.battery_type,
            system_voltage=args.voltage,
            load_type=args.load_type,
            temp_derating_factor=args.temp_derating,
        )
        payload.update(dataclasses.asdict(bank))
        payload["required_ah"] = round(bank.required_ah, 3)

    if args.battery_ah is not None and args.load_watts is not None:
        hours = calculate_battery_runtime(
            battery_ah=args.battery_ah,
            load_watts=args.load_watts,
            battery_type=args.battery_type,
            system_voltage=args.voltage,
            inverter_efficiency=args.inverter_efficiency,
        )
        payload["runtime_hours"] = round(hours, 4)

    if args.resting_voltage is not None:
        payload["lifepo4_soc_pct"] = voltage_to_soc(args.resting_voltage)

    if not payload:
        raise SystemExit(
            "Provide --daily-wh (bank sizing), --battery-ah & --load-watts (runtime), or --resting-voltage (SoC)."
        )
    return _emit(payload, args.json, "Battery Bank & Runtime")


def _cmd_inverter(args: argparse.Namespace) -> int:
    result = size_inverter(
        running_w=args.running_w,
        surge_factor=args.surge_factor,
        voltage=args.voltage,
        efficiency=args.efficiency,
    )
    payload = dataclasses.asdict(result)
    payload["dc_amps"] = round(result.dc_amps, 2)
    return _emit(payload, args.json, "Inverter Sizing")


def _cmd_wire(args: argparse.Namespace) -> int:
    if args.amps is None and args.watts is None:
        raise SystemExit("Provide either --amps or --watts.")
    amps = args.amps if args.amps is not None else args.watts / args.voltage
    one_way_feet = to_feet(args.length, args.unit)
    result = select_wire_gauge(
        amps=amps,
        one_way_feet=one_way_feet,
        voltage=args.voltage,
        max_drop_fraction=args.max_drop,
        cable_run=args.cable_run,
    )
    if result is None:
        payload: Dict[str, Any] = {
            "amps": round(amps, 3),
            "one_way_feet": round(one_way_feet, 3),
            "gauge": None,
            "note": "Exceeds 4/0 AWG single-conductor capacity; consider higher system voltage or parallel runs.",
        }
    else:
        payload = dataclasses.asdict(result)
        payload["amps"] = round(amps, 3)
        payload["one_way_feet"] = round(one_way_feet, 3)
        payload["drop_percent"] = round(result.drop_percent, 3)
    return _emit(payload, args.json, "Copper DC Wire Gauge Selection")


def _cmd_vdrop(args: argparse.Namespace) -> int:
    one_way_feet = to_feet(args.length, args.unit)
    result = calculate_voltage_drop(
        wire_length=one_way_feet,
        wire_gauge=args.gauge,
        current=args.current,
        voltage=args.voltage,
        wire_material=args.material,
        circuit_type=args.circuit,
    )
    payload = dataclasses.asdict(result)
    payload["max_length_3pct_ft"] = calculate_max_wire_length(
        wire_gauge=args.gauge,
        current=args.current,
        voltage=args.voltage,
        max_voltage_drop_percent=3.0,
        wire_material=args.material,
        circuit_type=args.circuit,
    )
    return _emit(payload, args.json, "Voltage Drop Calculation")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gridwright",
        description=f"GridWright off-grid electrical planning CLI v{__version__}. {DISCLAIMER}",
    )
    parser.add_argument("--version", action="version", version=f"gridwright {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # load
    p_load = sub.add_parser("load", help="Daily Wh load audit and generator sizing")
    p_load.add_argument(
        "--item",
        type=_parse_load_spec,
        action="append",
        required=True,
        help="Appliance load as 'Name:watts:hours[:starting_w[:qty]]' (repeatable)",
    )
    p_load.add_argument("--headroom-pct", type=float, default=20.0, help="Generator headroom %% (default: 20)")
    p_load.add_argument("--json", action="store_true", help="Emit JSON output")
    p_load.set_defaults(func=_cmd_load)

    # solar
    p_solar = sub.add_parser("solar", help="Solar array sizing, output, charge time, and cold-weather MPPT Voc")
    p_solar.add_argument("--daily-wh", type=float, default=None, help="Daily energy need (Wh)")
    p_solar.add_argument("--panel-watts", type=float, default=None, help="Single panel rated wattage (W)")
    p_solar.add_argument("--panel-count", type=int, default=1, help="Number of panels (default: 1)")
    p_solar.add_argument("--sun-hours", type=float, default=5.0, help="Peak sun hours/day (default: 5)")
    p_solar.add_argument("--efficiency", type=float, default=DEFAULT_SYSTEM_EFFICIENCY, help="System efficiency (default: 0.80)")
    p_solar.add_argument("--controller-efficiency", type=float, default=MPPT_EFFICIENCY, help="Charge controller efficiency (default: 0.95)")
    p_solar.add_argument("--battery-type", choices=("lifepo4", "agm", "lead_acid"), default="lifepo4")
    p_solar.add_argument("--battery-ah", type=float, default=None, help="Battery Ah for charge-time estimate")
    p_solar.add_argument("--start-pct", type=float, default=0.0, help="Starting SoC %% for charge-time estimate")
    p_solar.add_argument("--voltage", type=float, default=12.0, help="System nominal voltage (default: 12)")
    p_solar.add_argument("--voc-stc", type=float, default=None, help="Panel Voc at STC 25 C (V)")
    p_solar.add_argument("--series", type=int, default=1, help="Panels wired in series (default: 1)")
    p_solar.add_argument("--min-temp-c", type=float, default=-10.0, help="Record low ambient temp C (default: -10)")
    p_solar.add_argument("--voc-temp-coeff", type=float, default=DEFAULT_VOC_TEMP_COEFF_PCT_PER_C, help="Voc temp coeff %%/C (default: -0.30)")
    p_solar.add_argument("--json", action="store_true", help="Emit JSON output")
    p_solar.set_defaults(func=_cmd_solar)

    # battery
    p_bat = sub.add_parser("battery", help="Battery bank sizing, Peukert runtime, and LiFePO4 voltage-to-SoC")
    p_bat.add_argument("--daily-wh", type=float, default=None, help="Daily load energy (Wh)")
    p_bat.add_argument("--autonomy-days", type=float, default=2.0, help="Days of autonomy (default: 2)")
    p_bat.add_argument("--type", dest="battery_type", choices=("lifepo4", "agm", "lead_acid"), default="lifepo4")
    p_bat.add_argument("--voltage", type=float, default=12.0, help="System nominal voltage (12, 24, 48)")
    p_bat.add_argument("--load-type", choices=("ac", "dc"), default="ac")
    p_bat.add_argument("--temp-derating", type=float, default=1.0, help="Cold temperature derating factor (0, 1]")
    p_bat.add_argument("--battery-ah", type=float, default=None, help="Battery bank Ah for runtime calculation")
    p_bat.add_argument("--load-watts", type=float, default=None, help="Continuous load watts for runtime calculation")
    p_bat.add_argument("--inverter-efficiency", type=float, default=0.90, help="Inverter efficiency (default: 0.90)")
    p_bat.add_argument("--resting-voltage", type=float, default=None, help="Resting 12V LiFePO4 voltage for SoC lookup")
    p_bat.add_argument("--json", action="store_true", help="Emit JSON output")
    p_bat.set_defaults(func=_cmd_battery)

    # inverter
    p_inv = sub.add_parser("inverter", help="Inverter continuous/surge sizing and DC input fuse")
    p_inv.add_argument("--running-w", type=float, required=True, help="Total continuous AC load (W)")
    p_inv.add_argument("--surge-factor", type=float, default=1.0, help="Start-up surge multiple (default: 1.0)")
    p_inv.add_argument("--voltage", type=float, default=12.0, help="DC battery voltage (default: 12)")
    p_inv.add_argument("--efficiency", type=float, default=0.90, help="Inverter efficiency (default: 0.90)")
    p_inv.add_argument("--json", action="store_true", help="Emit JSON output")
    p_inv.set_defaults(func=_cmd_inverter)

    # wire
    p_wire = sub.add_parser("wire", help="Select copper DC AWG wire gauge, IEC mm^2, and fuse")
    p_wire.add_argument("--amps", type=float, default=None, help="DC current (A)")
    p_wire.add_argument("--watts", type=float, default=None, help="DC power (W), converted using --voltage")
    p_wire.add_argument("--voltage", type=float, default=12.0, help="System voltage (default: 12)")
    p_wire.add_argument("--length", type=float, required=True, help="One-way run length")
    p_wire.add_argument("--unit", choices=("feet", "metres", "meters", "ft", "m"), default="feet")
    p_wire.add_argument("--max-drop", type=float, default=0.03, help="Max allowed voltage drop fraction (default: 0.03)")
    p_wire.add_argument("--cable-run", choices=("bundled", "open_air"), default="bundled")
    p_wire.add_argument("--json", action="store_true", help="Emit JSON output")
    p_wire.set_defaults(func=_cmd_wire)

    # vdrop
    p_vd = sub.add_parser("vdrop", help="Voltage drop and power loss for a specified AWG conductor")
    p_vd.add_argument("--length", type=float, required=True, help="One-way run length")
    p_vd.add_argument("--unit", choices=("feet", "metres", "meters", "ft", "m"), default="feet")
    p_vd.add_argument("--gauge", choices=AWG_GAUGES, required=True, help="AWG wire gauge")
    p_vd.add_argument("--current", type=float, required=True, help="Circuit current (A)")
    p_vd.add_argument("--voltage", type=float, required=True, help="Source voltage (V)")
    p_vd.add_argument("--material", choices=("copper", "aluminum"), default="copper")
    p_vd.add_argument("--circuit", choices=("dc", "ac_single", "ac_three"), default="dc")
    p_vd.add_argument("--json", action="store_true", help="Emit JSON output")
    p_vd.set_defaults(func=_cmd_vdrop)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

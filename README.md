# gridwright

Zero-dependency pure-Python library and CLI for off-grid solar, battery bank, inverter, generator, wire gauge, and voltage drop planning — matching the deterministic electrical physics used by [GridWright](https://gridwright.com/).

> **Engineering Notice:** All outputs are preliminary planning estimates based on published electrical reference tables (NEC Chapter 9 Table 8, NEC Tables 310.16/310.17, NEC 240.6(A), ABYC E-11, ASTM B258, IEC 60228, and NREL PVWatts 14% system-loss defaults). They do **not** replace NEC/IEC code verification, licensed electrical engineering sign-off, or local Authority Having Jurisdiction (AHJ) inspection.

## Features

- **Zero runtime dependencies** — Python standard library only (`Python >= 3.9`), offline-capable, fully type-annotated.
- **Daily load audit & generator sizing (`gridwright.loads`)** — Daily Wh energy audit, concurrent running wattage, largest single motor start-up surge (`size_generator`, `audit_loads`).
- **Solar array & MPPT cold-weather Voc (`gridwright.solar`)** — Daily output, NREL PVWatts `0.86` derated stored Wh, required solar wattage, days-to-charge, and cold-temperature open-circuit voltage (`calculate_mppt_cold_voc`).
- **Battery bank sizing, Peukert runtime & LiFePO4 SoC (`gridwright.battery`)** — LiFePO4 (`12.8 V`, `80%` DoD, `k=1.0`), AGM & flooded lead-acid (`12.0 V`, `50%` DoD, `k=1.15`), optional temperature derating, resting 12V LiFePO4 voltage-to-SoC interpolation, and Ah/Wh conversions.
- **Inverter sizing & DC input current (`gridwright.inverter`)** — Continuous `1.25x` headroom, `2.0x` surge capability check, standard inverter steps, DC input current, and NEC `125%` fuse sizing.
- **Copper/aluminum voltage drop, AWG/IEC wire gauge & fuses (`gridwright.wire`)** — NEC 75 °C resistance tables (`18 AWG`–`4/0`), bundled vs open-air copper ampacity, DC / single-phase AC / three-phase AC voltage drop, ASTM B258 cross-sectional area, IEC 60228 metric equivalents, and standard fuse sizes (`1 A`–`600 A`).
- **Command-line interface (`gridwright`)** — Subcommands `load`, `solar`, `battery`, `inverter`, `wire`, and `vdrop`, each supporting `--json` output.

## Installation

```bash
pip install git+https://github.com/TaroSchenker/gridwright-python
```

Or run directly from source with zero dependencies:

```bash
PYTHONPATH=src python3 -m gridwright --help
```

## Quick Start (Python)

```python
from gridwright import (
    audit_loads,
    calculate_battery_runtime,
    calculate_mppt_cold_voc,
    calculate_required_solar_watts,
    calculate_voltage_drop,
    select_wire_gauge,
    size_battery_bank,
    size_inverter,
)

# 1. Size a 12V LiFePO4 battery bank for 1,000 Wh/day AC load, 2 days autonomy
bank = size_battery_bank(
    daily_wh=1000,
    autonomy_days=2,
    battery_type="lifepo4",
    system_voltage=12,
    load_type="ac",
)
print(bank.min_ah, bank.suggested_ah, bank.usable_wh)
# 218 280 2867.2

# 2. Estimate battery runtime with Peukert derating
hours = calculate_battery_runtime(
    battery_ah=100,
    load_watts=100,
    battery_type="lifepo4",
    system_voltage=12,
    inverter_efficiency=0.90,
)
print(f"{hours:.3f} h")  # 9.216 h

# 3. Required solar wattage and MPPT cold-weather Voc (2 panels in series at -10 C)
watts = calculate_required_solar_watts(daily_wh=1000, sun_hours=5, system_efficiency=0.80)
cold_voc = calculate_mppt_cold_voc(voc_stc=45.0, series_count=2, min_temp_c=-10)
print(watts, cold_voc)  # 250.0 99.45

# 4. Size an inverter and DC fuse
inv = size_inverter(running_w=500, surge_factor=1.5, voltage=12)
print(inv.peak_w, inv.min_continuous_w, inv.suggested_w, inv.fuse_a)
# 750.0 700 1000 125

# 5. Select copper DC wire gauge (600 W at 12V, 10 ft one-way, 3% max drop, bundled)
wire = select_wire_gauge(amps=600 / 12, one_way_feet=10, voltage=12, max_drop_fraction=0.03, cable_run="bundled")
print(wire.gauge, wire.limited_by, wire.drop_volts, wire.iec_mm2, wire.fuse_a)
# 4 voltage drop 0.308 25 70

# 6. Check voltage drop on 25 ft of 10 AWG copper at 20 A, 12V DC
vd = calculate_voltage_drop(wire_length=25, wire_gauge="10", current=20, voltage=12, wire_material="copper", circuit_type="dc")
print(vd.voltage_drop, vd.voltage_drop_percent, vd.voltage_at_load, vd.power_loss)
# 1.21 10.08 10.79 24.2
```

## Quick Start (CLI)

```bash
gridwright load --item "Fridge:150:8:450" --item "LED Lights:20:5" --json
gridwright solar --daily-wh 1000 --sun-hours 5 --voc-stc 45 --series 2 --min-temp-c -10 --json
gridwright battery --daily-wh 1000 --autonomy-days 2 --type lifepo4 --voltage 12 --load-type ac --json
gridwright inverter --running-w 500 --surge-factor 1.5 --voltage 12 --json
gridwright wire --watts 600 --voltage 12 --length 10 --max-drop 0.03 --cable-run bundled --json
gridwright vdrop --length 25 --gauge 10 --current 20 --voltage 12 --material copper --circuit dc --json
```

## Interactive Web Calculators & Guides

- [12V DC wire gauge chart, formula and printable PDF](https://taroschenker.github.io/gridwright-python/)
- [GridWright Calculators](https://gridwright.com/calculators)
- [Complete Off-Grid Solar Guide](https://gridwright.com/guides/complete-off-grid-solar-guide)
- [Battery Bank Sizing Calculator](https://gridwright.com/calculators/solar/battery-bank-sizing) & [Battery Bank Sizing Guide](https://gridwright.com/guides/battery-bank-sizing-guide)
- [Battery Runtime Calculator](https://gridwright.com/calculators/solar/battery-runtime)
- [Solar Panel Output Calculator](https://gridwright.com/calculators/solar/panel-output) & [Charge Time Calculator](https://gridwright.com/calculators/solar/charge-time)
- [LiFePO4 Voltage Chart](https://gridwright.com/calculators/solar/lifepo4-voltage-chart)
- [Wire Gauge Calculator](https://gridwright.com/calculators/power/wire-gauge) & [Wire Gauge Sizing Guide](https://gridwright.com/guides/wire-gauge-sizing-guide)
- [Voltage Drop Calculator](https://gridwright.com/calculators/power/voltage-drop)
- [Inverter Size Calculator](https://gridwright.com/calculators/power/inverter-size) & [Fuse Size Calculator](https://gridwright.com/calculators/power/fuse-size)
- [Generator Size Calculator](https://gridwright.com/calculators/power/generator-size)

## License

MIT License — see [LICENSE](LICENSE). Maintained by GridWright (Known by One, LLC), `contact@gridwright.com`.

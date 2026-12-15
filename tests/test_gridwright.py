"""Comprehensive unit tests and golden parity vector verification for gridwright."""

from __future__ import annotations

import contextlib
import io
import json
import math
import unittest

import gridwright
from gridwright.battery import (
    ah_to_wh,
    calculate_battery_runtime,
    capacity_at_current,
    get_battery_nominal_voltage,
    size_battery_bank,
    voltage_to_soc,
    watts_to_amps,
    wh_to_ah,
)
from gridwright.cli import main as cli_main
from gridwright.inverter import inverter_dc_amps, size_inverter
from gridwright.loads import LoadItem, SelectedLoad, audit_loads, size_generator
from gridwright.solar import (
    PANEL_DERATE,
    calculate_mppt_cold_voc,
    calculate_required_solar_watts,
    calculate_solar_charge_time,
    solar_daily_output,
    solar_daily_stored_wh,
)
from gridwright.wire import (
    AWG_GAUGES,
    COPPER_AMPACITY,
    IEC_SIZES_MM2,
    STANDARD_FUSE_SIZES,
    WIRE_RESISTANCE,
    awg_area_mm2,
    calculate_max_wire_length,
    calculate_voltage_drop,
    format_mm2,
    from_feet,
    fuse_for_current,
    get_wire_resistance,
    iec_size_at_least,
    max_amps_for_run,
    select_wire_gauge,
    to_feet,
)


class TestGoldenParityVectors(unittest.TestCase):
    """Verify exact numerical parity with GridWright TypeScript calculators."""

    def test_battery_bank_golden_vector(self) -> None:
        res = size_battery_bank(
            daily_wh=1000,
            autonomy_days=2,
            battery_type="lifepo4",
            system_voltage=12,
            load_type="ac",
            temp_derating_factor=1.0,
        )
        self.assertEqual(res.nominal_voltage, 12.8)
        self.assertEqual(res.min_ah, 218)
        self.assertEqual(res.suggested_ah, 280)
        self.assertEqual(res.total_wh, 3584.0)
        self.assertEqual(res.usable_wh, 2867.2)

    def test_battery_runtime_golden_vector(self) -> None:
        hours = calculate_battery_runtime(
            battery_ah=100,
            load_watts=100,
            battery_type="lifepo4",
            system_voltage=12,
            inverter_efficiency=0.90,
        )
        self.assertAlmostEqual(hours, 9.216, places=9)

    def test_solar_array_and_mppt_voc_golden_vector(self) -> None:
        req_w = calculate_required_solar_watts(daily_wh=1000, sun_hours=5, system_efficiency=0.80)
        cold_voc = calculate_mppt_cold_voc(
            voc_stc=45.0,
            series_count=2,
            min_temp_c=-10,
            voc_temp_coeff_pct_per_c=-0.30,
        )
        self.assertEqual(req_w, 250.0)
        self.assertEqual(cold_voc, 99.45)

    def test_inverter_size_golden_vector(self) -> None:
        res = size_inverter(running_w=500, surge_factor=1.5, voltage=12)
        self.assertEqual(res.peak_w, 750.0)
        self.assertEqual(res.min_continuous_w, 700)
        self.assertEqual(res.suggested_w, 1000)
        self.assertEqual(res.fuse_a, 125)

    def test_wire_gauge_golden_vector(self) -> None:
        res = select_wire_gauge(
            amps=600 / 12,
            one_way_feet=10,
            voltage=12,
            max_drop_fraction=0.03,
            cable_run="bundled",
        )
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.gauge, "4")
        self.assertEqual(res.limited_by, "voltage drop")
        self.assertEqual(res.drop_volts, 0.308)
        self.assertEqual(res.iec_mm2, 25)
        self.assertEqual(res.fuse_a, 70)

    def test_voltage_drop_golden_vector(self) -> None:
        res = calculate_voltage_drop(
            wire_length=25,
            wire_gauge="10",
            current=20,
            voltage=12,
            wire_material="copper",
            circuit_type="dc",
        )
        self.assertEqual(res.voltage_drop, 1.21)
        self.assertEqual(res.voltage_drop_percent, 10.08)
        self.assertEqual(res.voltage_at_load, 10.79)
        self.assertEqual(res.power_loss, 24.2)


class TestDomainBoundaries(unittest.TestCase):
    """Test chemistry differences, Peukert derating, cold derating, metric conversion, and edge cases."""

    def test_loads_and_generator_sizing(self) -> None:
        loads = [
            SelectedLoad(name="Refrigerator", qty=1, running_w=200, starting_w=800),
            SelectedLoad(name="Well Pump", qty=1, running_w=750, starting_w=2100, volts_240=True),
            SelectedLoad(name="LED Lights", qty=4, running_w=15, starting_w=15),
            SelectedLoad(name="Inactive", qty=0, running_w=500, starting_w=1500),
        ]
        gen = size_generator(loads, headroom_pct=20)
        self.assertEqual(gen.running_w, 1010.0)
        self.assertEqual(gen.biggest_starter, "Well Pump")
        self.assertEqual(gen.biggest_start_extra_w, 1350.0)
        self.assertEqual(gen.starting_w, 2360.0)
        self.assertEqual(gen.recommended_running_w, 1300)
        self.assertEqual(gen.recommended_starting_w, 2400)
        self.assertTrue(gen.needs_240v)
        self.assertEqual(gen.load_count, 6)

        audit = audit_loads(
            [
                LoadItem(name="Fridge", running_w=150, hours_per_day=8, starting_w=450),
                LoadItem(name="Router", running_w=12, hours_per_day=24),
            ]
        )
        self.assertEqual(audit.daily_wh, 1488.0)
        self.assertEqual(audit.running_w, 162.0)
        self.assertEqual(audit.starting_w, 462.0)
        self.assertEqual(audit.biggest_starter, "Fridge")

    def test_battery_chemistries_and_peukert(self) -> None:
        self.assertEqual(get_battery_nominal_voltage("lifepo4", 24), 25.6)
        self.assertEqual(get_battery_nominal_voltage("lifepo4", 48), 51.2)
        self.assertEqual(get_battery_nominal_voltage("agm", 24), 24.0)
        self.assertEqual(get_battery_nominal_voltage("lead_acid", 48), 48.0)

        # Peukert effect: AGM at high discharge (20 A on 100 Ah = 5h rate) loses capacity vs 20h rate
        agm_factor = capacity_at_current(100, 20, "agm")
        self.assertLess(agm_factor, 0.85)
        self.assertGreater(agm_factor, 0.78)
        self.assertEqual(capacity_at_current(100, 20, "lifepo4"), 1.0)
        # Slow discharge never exceeds 100% rated capacity
        self.assertEqual(capacity_at_current(100, 1, "agm"), 1.0)

        # AGM runtime is shorter than LiFePO4 for the same Ah rating
        rt_lfp = calculate_battery_runtime(100, 300, "lifepo4", 12)
        rt_agm = calculate_battery_runtime(100, 300, "agm", 12)
        self.assertGreater(rt_lfp, rt_agm * 1.5)

        # Cold temp derating increases required Ah
        warm = size_battery_bank(1000, 2, "lifepo4", 12, "ac", temp_derating_factor=1.0)
        cold = size_battery_bank(1000, 2, "lifepo4", 12, "ac", temp_derating_factor=0.8)
        self.assertGreater(cold.min_ah, warm.min_ah)

        # Zero load returns 0 runtime
        self.assertEqual(calculate_battery_runtime(100, 0, "lifepo4"), 0.0)

        # Unit conversions
        self.assertEqual(ah_to_wh(100, 12.8), 1280.0)
        self.assertEqual(wh_to_ah(1280.0, 12.8), 100.0)
        self.assertEqual(wh_to_ah(1280.0, 0), 0.0)
        self.assertEqual(watts_to_amps(600, 12), 50.0)
        self.assertEqual(watts_to_amps(600, 0), 0.0)

    def test_lifepo4_voltage_to_soc(self) -> None:
        self.assertEqual(voltage_to_soc(14.6), 100)
        self.assertEqual(voltage_to_soc(15.0), 100)
        self.assertEqual(voltage_to_soc(13.3), 90)
        self.assertEqual(voltage_to_soc(13.2), 70)
        self.assertEqual(voltage_to_soc(13.15), 55)
        self.assertEqual(voltage_to_soc(13.1), 40)
        self.assertEqual(voltage_to_soc(12.8), 17)
        self.assertEqual(voltage_to_soc(10.0), 0)
        self.assertEqual(voltage_to_soc(9.5), 0)

    def test_solar_output_and_charge_time(self) -> None:
        out = solar_daily_output(panel_watts=200, panel_count=2, sun_hours=5, system_efficiency=0.80)
        self.assertEqual(out.total_watts, 400.0)
        self.assertEqual(out.daily_wh, 1600.0)
        self.assertEqual(out.monthly_kwh, 48.0)

        stored = solar_daily_stored_wh(400, "lifepo4", 0.95, 5)
        self.assertAlmostEqual(stored, 400 * PANEL_DERATE * 0.95 * 5 * 0.95, places=9)

        days = calculate_solar_charge_time(
            battery_ah=100,
            solar_watts=400,
            battery_type="lifepo4",
            controller_efficiency=0.95,
            sun_hours=5,
            system_voltage=12,
            start_pct=20,
        )
        expected_missing = 100 * 12.8 * 0.80
        self.assertAlmostEqual(days, expected_missing / stored, places=9)
        self.assertTrue(math.isinf(calculate_required_solar_watts(1000, 0)))
        self.assertTrue(math.isinf(calculate_solar_charge_time(100, 0)))

    def test_wire_tables_metric_and_three_phase(self) -> None:
        self.assertEqual(len(AWG_GAUGES), 15)
        self.assertEqual(len(WIRE_RESISTANCE), 15)
        self.assertEqual(len(COPPER_AMPACITY["bundled"]), 15)
        self.assertEqual(len(COPPER_AMPACITY["open_air"]), 15)
        self.assertEqual(STANDARD_FUSE_SIZES[-1], 600)
        self.assertEqual(IEC_SIZES_MM2[0], 0.5)

        # ASTM B258 cross-sectional areas match NEC Chapter 9 Table 8
        self.assertAlmostEqual(awg_area_mm2("4"), 21.15, places=2)
        self.assertAlmostEqual(awg_area_mm2("2/0"), 67.43, places=2)
        self.assertEqual(format_mm2(awg_area_mm2("4")), "21.2")
        self.assertEqual(iec_size_at_least("4"), 25)
        self.assertEqual(iec_size_at_least("10"), 6)

        # Length conversions
        self.assertAlmostEqual(to_feet(3.048, "metres"), 10.0, places=9)
        self.assertAlmostEqual(from_feet(10.0, "metres"), 3.048, places=9)

        # Ampacity-limited short run
        short_run = select_wire_gauge(amps=40, one_way_feet=1, voltage=48, max_drop_fraction=0.03, cable_run="bundled")
        self.assertIsNotNone(short_run)
        assert short_run is not None
        self.assertEqual(short_run.limited_by, "ampacity")
        self.assertEqual(short_run.gauge, "8")

        # Exceeds 4/0 returns None
        self.assertIsNone(select_wire_gauge(amps=500, one_way_feet=50, voltage=12, max_drop_fraction=0.03))
        self.assertIsNone(fuse_for_current(500))  # 500 * 1.25 = 625 > 600

        # Max wire length & max amps
        self.assertEqual(calculate_max_wire_length("10", 20, 12, 3.0, "copper", "dc"), 7.4)
        self.assertAlmostEqual(max_amps_for_run("4", 10, 12, 0.03, "bundled"), 58.441558, places=4)
        self.assertEqual(get_wire_resistance("10", "aluminum"), 2.00)
        self.assertEqual(get_wire_resistance("invalid", "copper"), 0.0)

        # Three-phase AC uses sqrt(3)
        vd3 = calculate_voltage_drop(100, "8", 30, 240, "copper", "ac_three")
        expected_vd3 = math.sqrt(3) * 100 * 30 * (0.764 / 1000)
        self.assertAlmostEqual(vd3.voltage_drop, expected_vd3, places=2)

    def test_inverter_dc_amps(self) -> None:
        self.assertAlmostEqual(inverter_dc_amps(1000, 12, 0.90), 92.59259259, places=5)
        self.assertEqual(inverter_dc_amps(1000, 0, 0.90), 0.0)
        big = size_inverter(running_w=12000, surge_factor=1.2, voltage=48)
        self.assertEqual(big.suggested_w, 15000)


class TestCLI(unittest.TestCase):
    """Smoke tests for all CLI subcommands and JSON output."""

    def _run_cli(self, argv: list[str]) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli_main(argv)
        self.assertEqual(code, 0)
        return buf.getvalue()

    def test_cli_load_json(self) -> None:
        raw = self._run_cli(["load", "--item", "Fridge:150:8:450", "--item", "Lights:20:5", "--json"])
        data = json.loads(raw)
        self.assertEqual(data["daily_wh"], 1300.0)
        self.assertEqual(data["running_w"], 170.0)
        self.assertEqual(data["starting_w"], 470.0)
        self.assertIn("NEC/IEC", data["disclaimer"])

    def test_cli_solar_json(self) -> None:
        raw = self._run_cli(
            [
                "solar",
                "--daily-wh", "1000",
                "--sun-hours", "5",
                "--efficiency", "0.80",
                "--voc-stc", "45",
                "--series", "2",
                "--min-temp-c", "-10",
                "--json",
            ]
        )
        data = json.loads(raw)
        self.assertEqual(data["required_solar_watts"], 250.0)
        self.assertEqual(data["cold_voc"], 99.45)

    def test_cli_battery_json(self) -> None:
        raw = self._run_cli(
            [
                "battery",
                "--daily-wh", "1000",
                "--autonomy-days", "2",
                "--type", "lifepo4",
                "--voltage", "12",
                "--load-type", "ac",
                "--battery-ah", "100",
                "--load-watts", "100",
                "--resting-voltage", "13.2",
                "--json",
            ]
        )
        data = json.loads(raw)
        self.assertEqual(data["min_ah"], 218)
        self.assertEqual(data["suggested_ah"], 280)
        self.assertAlmostEqual(data["runtime_hours"], 9.216, places=4)
        self.assertEqual(data["lifepo4_soc_pct"], 70)

    def test_cli_inverter_json(self) -> None:
        raw = self._run_cli(["inverter", "--running-w", "500", "--surge-factor", "1.5", "--voltage", "12", "--json"])
        data = json.loads(raw)
        self.assertEqual(data["peak_w"], 750.0)
        self.assertEqual(data["min_continuous_w"], 700)
        self.assertEqual(data["suggested_w"], 1000)
        self.assertEqual(data["fuse_a"], 125)

    def test_cli_wire_json(self) -> None:
        raw = self._run_cli(
            ["wire", "--watts", "600", "--voltage", "12", "--length", "10", "--max-drop", "0.03", "--json"]
        )
        data = json.loads(raw)
        self.assertEqual(data["gauge"], "4")
        self.assertEqual(data["limited_by"], "voltage drop")
        self.assertEqual(data["drop_volts"], 0.308)
        self.assertEqual(data["iec_mm2"], 25)
        self.assertEqual(data["fuse_a"], 70)

    def test_cli_vdrop_json(self) -> None:
        raw = self._run_cli(
            [
                "vdrop",
                "--length", "25",
                "--gauge", "10",
                "--current", "20",
                "--voltage", "12",
                "--material", "copper",
                "--circuit", "dc",
                "--json",
            ]
        )
        data = json.loads(raw)
        self.assertEqual(data["voltage_drop"], 1.21)
        self.assertEqual(data["voltage_drop_percent"], 10.08)
        self.assertEqual(data["voltage_at_load"], 10.79)
        self.assertEqual(data["power_loss"], 24.2)

    def test_version_export(self) -> None:
        self.assertEqual(gridwright.__version__, "1.0.0")


if __name__ == "__main__":
    unittest.main()

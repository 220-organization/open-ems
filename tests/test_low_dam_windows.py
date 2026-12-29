"""Kyiv low-DAM charge window vs day discharge window."""

from __future__ import annotations

import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.deye_low_dam_charge_service import (
    dam_cycle_spread_covers_lcoe,
    dam_cycle_spread_uah_per_kwh,
    dam_hour_covers_cycle_lcoe,
    hours_after_charge_window,
    kyiv_low_dam_charge_deadline,
    kyiv_low_dam_charge_window_active,
    kyiv_low_dam_discharge_hour_active,
    low_dam_charge_plan_from_hourly,
    low_hour_index_from_hourly_uah_mwh,
)

KYIV = ZoneInfo("Europe/Kyiv")


def _kyiv(y: int, m: int, d: int, h: int, minute: int = 0) -> datetime:
    return datetime(y, m, d, h, minute, tzinfo=KYIV)


class TestLowDamWindows(unittest.TestCase):
    def test_low_hour_index_picks_minimum(self) -> None:
        hourly = [5000.0 if h != 12 else 0.0 for h in range(24)]
        self.assertEqual(low_hour_index_from_hourly_uah_mwh(hourly), 12)

    def test_charge_plan_picks_cheapest_3h_block_around_low(self) -> None:
        # Minimum at hour 16; cheapest 3h block is 14–16 (sum 700).
        hourly = [5000.0] * 24
        hourly[13] = 670.0
        hourly[14] = 400.0
        hourly[15] = 200.0
        hourly[16] = 100.0
        hourly[17] = 700.0
        hourly[18] = 2000.0
        low_hour, charge_start = low_dam_charge_plan_from_hourly(hourly)
        self.assertEqual(low_hour, 16)
        self.assertEqual(charge_start, 14)

    def test_charge_plan_tie_prefers_earlier_start(self) -> None:
        hourly = [100.0] * 24
        for h in (10, 11, 12, 13, 14, 15):
            hourly[h] = 1.0
        hourly[12] = 0.0
        _, charge_start = low_dam_charge_plan_from_hourly(hourly)
        self.assertEqual(charge_start, 10)

    def test_charge_plan_fallback_to_low_hour_when_no_block(self) -> None:
        hourly = [None] * 24
        hourly[8] = 10.0
        low_hour, charge_start = low_dam_charge_plan_from_hourly(hourly)
        self.assertEqual(low_hour, 8)
        self.assertEqual(charge_start, 8)

    def test_charge_window_active_for_three_hours(self) -> None:
        start = 14
        self.assertFalse(kyiv_low_dam_charge_window_active(_kyiv(2026, 6, 7, 13, 59), start))
        self.assertTrue(kyiv_low_dam_charge_window_active(_kyiv(2026, 6, 7, 14, 0), start))
        self.assertTrue(kyiv_low_dam_charge_window_active(_kyiv(2026, 6, 7, 16, 59), start))
        self.assertFalse(kyiv_low_dam_charge_window_active(_kyiv(2026, 6, 7, 17, 0), start))

    def test_discharge_active_outside_charge_window(self) -> None:
        charge_start = 14
        self.assertTrue(kyiv_low_dam_discharge_hour_active(_kyiv(2026, 6, 7, 8, 0), charge_start))
        self.assertTrue(kyiv_low_dam_discharge_hour_active(_kyiv(2026, 6, 7, 18, 0), charge_start))
        self.assertFalse(kyiv_low_dam_discharge_hour_active(_kyiv(2026, 6, 7, 15, 0), charge_start))

    def test_discharge_inactive_when_no_charge_start(self) -> None:
        self.assertFalse(kyiv_low_dam_discharge_hour_active(_kyiv(2026, 6, 7, 10, 0), None))

    def test_charge_deadline_same_day(self) -> None:
        dl = kyiv_low_dam_charge_deadline(date(2026, 6, 7), 14)
        self.assertEqual(dl, _kyiv(2026, 6, 7, 17, 0))

    def test_charge_deadline_wraps_next_day(self) -> None:
        dl = kyiv_low_dam_charge_deadline(date(2026, 6, 7), 22)
        self.assertEqual(dl, _kyiv(2026, 6, 8, 1, 0))


# 28.12.2026 OREE DAM, UAH/MWh. Charge window 02:00–05:00; later max 6.75 at 18:00.
_DEC28_UAH_MWH = [
    6985.0, 5175.0, 5170.0, 5165.0, 5170.0, 5170.0, 5170.0, 5175.0,
    6459.0, 6630.0, 6300.0, 5903.0, 5466.0, 6190.0, 6195.0, 5518.0,
    6195.0, 6500.0, 6750.0, 6195.0, 6195.0, 6190.0, 6185.0, 6185.0,
]


class TestLowDamLcoeSpread(unittest.TestCase):
    def test_hours_after_charge_window_same_day(self) -> None:
        self.assertEqual(hours_after_charge_window(2), list(range(5, 24)))

    def test_hours_after_charge_window_wraps_midnight(self) -> None:
        self.assertEqual(hours_after_charge_window(22), list(range(1, 22)))

    def test_dec28_spread_below_bess_lcoe_skips_cycle(self) -> None:
        _, charge_start = low_dam_charge_plan_from_hourly(_DEC28_UAH_MWH)
        self.assertEqual(charge_start, 2)
        spread = dam_cycle_spread_uah_per_kwh(_DEC28_UAH_MWH, charge_start)
        self.assertIsNotNone(spread)
        self.assertAlmostEqual(spread, 6.75 - (5.170 + 5.165 + 5.170) / 3, places=4)
        self.assertLess(spread, 1.60)
        self.assertFalse(dam_cycle_spread_covers_lcoe(_DEC28_UAH_MWH, charge_start, 1.60))
        self.assertFalse(dam_hour_covers_cycle_lcoe(_DEC28_UAH_MWH, 10, charge_start, 1.60))

    def test_spread_equal_to_lcoe_does_not_cycle(self) -> None:
        hourly = [5000.0] * 24
        hourly[2] = hourly[3] = hourly[4] = 5170.0
        hourly[10] = 6770.0  # 6.77 - 5.17 = 1.60
        self.assertFalse(dam_cycle_spread_covers_lcoe(hourly, 2, 1.60))

    def test_wide_spread_cycles_and_holds_until_expensive_hour(self) -> None:
        hourly = [5000.0] * 24
        hourly[2] = hourly[3] = hourly[4] = 4000.0
        hourly[5] = 4100.0
        hourly[10] = 7000.0
        self.assertTrue(dam_cycle_spread_covers_lcoe(hourly, 2, 1.60))
        self.assertFalse(dam_hour_covers_cycle_lcoe(hourly, 5, 2, 1.60))
        self.assertTrue(dam_hour_covers_cycle_lcoe(hourly, 10, 2, 1.60))
        self.assertFalse(dam_hour_covers_cycle_lcoe(hourly, 1, 2, 1.60))

    def test_missing_lcoe_skips_cycle(self) -> None:
        hourly = [4000.0] * 24
        hourly[18] = 9000.0
        self.assertFalse(dam_cycle_spread_covers_lcoe(hourly, 2, None))


if __name__ == "__main__":
    unittest.main()

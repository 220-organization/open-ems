"""Chart SoC storage for Deye packs whose only reliable input is battery voltage."""

from datetime import datetime, timezone

from app.deye_soc_service import nearest_battery_voltage_v
from app.deye_voltage_soc import soc_percent_from_voltage, stored_soc_percent_for_snapshot


def test_snapshot_stores_voltage_soc_when_bms_reports_zero():
    sn = "2605200547"
    assert stored_soc_percent_for_snapshot(sn, 0.0, 745.7) == soc_percent_from_voltage(sn, 745.7)
    assert stored_soc_percent_for_snapshot(sn, 0.0, None) is None
    assert stored_soc_percent_for_snapshot("2410102121", 0.0, 745.7) == 0.0


def test_nearest_battery_voltage_picks_close_frame():
    frames = [
        (datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc), [{"key": "BatteryVoltage", "value": "752.3"}]),
        (datetime(2026, 12, 30, 10, 5, tzinfo=timezone.utc), [{"key": "BatteryVoltage", "value": "745.7"}]),
    ]
    at = datetime(2026, 12, 30, 10, 4, tzinfo=timezone.utc)
    assert nearest_battery_voltage_v(frames, at) == 745.7
    far = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
    assert nearest_battery_voltage_v(frames, far) is None

"""Plant aggregation helpers (weighted SoC + optional sum)."""

import asyncio
from types import SimpleNamespace

from app.deye_api import _battery_voltage_v_from_data_list
from app.deye_voltage_soc import soc_percent_from_voltage
from app.plant_service import (
    _fetch_member_power,
    _sum_optional,
    cabinet_hourly_load_kwh,
    get_plant_power_flow,
    plant_kirchhoff_balance,
    weighted_soc,
)


def test_weighted_soc_uses_capacity():
    soc = weighted_soc([(50.0, 100.0), (100.0, 100.0)])
    assert soc == 75.0


def test_weighted_soc_falls_back_to_average():
    soc = weighted_soc([(40.0, None), (60.0, None)])
    assert soc == 50.0


def test_weighted_soc_ignores_missing_soc():
    soc = weighted_soc([(None, 100.0), (80.0, 100.0)])
    assert soc == 80.0


def test_sum_optional_skips_none():
    assert _sum_optional([1.0, None, 2.5]) == 3.5
    assert _sum_optional([None, None]) is None


def test_plant_load_equals_sum_of_sources():
    """Plant hub load is Kirchhoff of PV + grid + battery, not sum of load meters."""
    pv_w = 2770.0
    grid_w = 4490.0
    battery_w = 5670.0
    member_loads = [4000.0, 4620.0]  # disagree with sources on purpose
    load_w, grid_balanced = plant_kirchhoff_balance(
        solar_w=pv_w,
        battery_w=battery_w,
        grid_measured_w=grid_w,
        ev_w=0.0,
    )
    assert load_w == 12930.0
    assert grid_balanced == grid_w
    assert abs(load_w - sum(member_loads)) > 1.0


def test_plant_kirchhoff_closes_when_ev_is_outside_meters():
    """EV ports outside ESS meters raise grid so solar + grid + battery = load + EV."""
    load_w, grid_w = plant_kirchhoff_balance(
        solar_w=0.0,
        battery_w=582.0,
        grid_measured_w=0.0,
        ev_w=33238.2,
    )
    assert load_w == 582.0
    assert abs(grid_w - 33238.2) < 1e-6
    assert abs((0.0 + grid_w + 582.0) - (load_w + 33238.2)) < 1e-6


def test_plant_kirchhoff_splits_ev_out_of_hub_load():
    load_w, grid_w = plant_kirchhoff_balance(
        solar_w=1000.0,
        battery_w=500.0,
        grid_measured_w=2000.0,
        ev_w=800.0,
    )
    assert load_w == 2700.0
    assert grid_w == 2000.0
    assert 1000.0 + grid_w + 500.0 == load_w + 800.0


def _plant_power_flow(monkeypatch, readings):
    """Run get_plant_power_flow with fixed member readings keyed by provider."""
    members = [
        SimpleNamespace(id=i, provider=p, source_id=p, label=p, capacity_kwh=None)
        for i, p in enumerate(readings)
    ]

    async def fake_get_plant(db, plant_id, *, include_members=True):
        return SimpleNamespace(id=plant_id, name="VHU", enabled=True, members=members)

    async def fake_fetch(provider, source_id):
        return readings[provider]

    monkeypatch.setattr("app.plant_service.get_plant", fake_get_plant)
    monkeypatch.setattr("app.plant_service._fetch_member_power", fake_fetch)
    return asyncio.run(get_plant_power_flow(None, 2))


_CABINET = {
    "ok": True,
    "pvPowerW": 0.0,
    "gridPowerW": 24410.0,
    "loadPowerW": 23790.0,
    "batteryPowerW": 0.0,
    "socPercent": 86.0,
}
_HUAWEI_SOLAR = {"ok": True, "pvPowerW": 5600.0, "gridPowerW": -10976.0, "loadPowerW": 0.0}


def test_cabinet_is_the_only_grid_meter_next_to_huawei(monkeypatch):
    body = _plant_power_flow(
        monkeypatch,
        {
            "ubetter": _CABINET,
            "huawei": _HUAWEI_SOLAR,
            "ev": {"ok": True, "loadPowerW": 4000.0, "evPowerW": 4000.0},
        },
    )
    assert body["gridPowerW"] == 24410.0
    assert body["pvPowerW"] == 5600.0
    assert body["evPowerW"] == 4000.0
    assert body["loadPowerW"] == 24410.0 + 5600.0 - 4000.0
    assert body["gridMeterMissing"] is False


def test_missing_cabinet_reading_leaves_grid_and_load_unknown(monkeypatch):
    body = _plant_power_flow(
        monkeypatch,
        {"ubetter": {"ok": False, "reason": "rate_limit"}, "huawei": _HUAWEI_SOLAR},
    )
    assert body["gridMeterMissing"] is True
    assert body["gridPowerW"] is None
    assert body["loadPowerW"] is None
    assert body["pvPowerW"] == 5600.0


def test_huawei_meter_is_used_when_there_is_no_cabinet(monkeypatch):
    body = _plant_power_flow(
        monkeypatch, {"huawei": {**_HUAWEI_SOLAR, "gridPowerW": 2000.0}}
    )
    assert body["gridPowerW"] == 2000.0
    assert body["loadPowerW"] == 7600.0
    assert body["gridMeterMissing"] is False


def test_cabinet_hourly_load_adds_solar_and_removes_ev():
    load = [10.0, 10.0, 10.0, None] + [None] * 20
    pv = [2.0, None, 2.0, 5.0] + [None] * 20
    ev = [3.0, None, 30.0, 1.0] + [None] * 20
    out = cabinet_hourly_load_kwh(load, pv, ev)
    assert out[:4] == [9.0, 10.0, 12.0, None]


def test_voltage_soc_is_linear_and_clamped():
    sn = "2605200547"
    assert soc_percent_from_voltage(sn, 680.0) == 0.0
    assert soc_percent_from_voltage(sn, 735.0) == 50.0
    assert soc_percent_from_voltage(sn, 790.0) == 100.0
    assert soc_percent_from_voltage(sn, 650.0) == 0.0
    assert soc_percent_from_voltage(sn, 800.0) == 100.0
    # No reading or a disconnected pack is unknown, not empty.
    assert soc_percent_from_voltage(sn, None) is None
    assert soc_percent_from_voltage(sn, 0.0) is None
    assert soc_percent_from_voltage("2410102121", 735.0) is None


def test_battery_voltage_ignores_the_second_input():
    rows = [
        {"key": "BatteryVoltage2", "value": "0.00"},
        {"key": "BatteryVoltage", "value": "769.60"},
    ]
    assert _battery_voltage_v_from_data_list(rows) == 769.6
    assert _battery_voltage_v_from_data_list(rows[:1]) is None


def test_deye_member_soc_source(monkeypatch):
    async def fake_live(sn):
        return 130.0, 1100.0, 2570.0, 4500.0, 50.0, None, False

    async def fake_voltage(sn):
        return 769.6

    async def fake_reported_soc(sn):
        return 0.0

    monkeypatch.setattr("app.deye_api.deye_configured", lambda: True)
    monkeypatch.setattr("app.deye_api.get_live_metrics_with_source_cached", fake_live)
    monkeypatch.setattr("app.deye_api.get_device_battery_voltage_v", fake_voltage)
    monkeypatch.setattr("app.deye_api.get_display_soc_percent_cached", fake_reported_soc)
    mds = asyncio.run(_fetch_member_power("deye", "2605200547"))
    other = asyncio.run(_fetch_member_power("deye", "2410102121"))
    assert round(mds["socPercent"], 1) == 81.5
    assert other["socPercent"] == 0.0


def test_huawei_member_maps_ess_soc_percent(monkeypatch):
    async def fake_get_power_flow(station_code: str, *, for_storage: bool = False):
        assert station_code == "NE=123"
        return {
            "ok": True,
            "pvPowerW": 1500.0,
            "gridPowerW": -200.0,
            "loadPowerW": 800.0,
            "essSocPercent": 67.5,
            "hasBatteryKpi": True,
        }

    monkeypatch.setattr("app.huawei_api.huawei_configured", lambda: True)
    monkeypatch.setattr("app.huawei_api.get_power_flow", fake_get_power_flow)

    metrics = asyncio.run(_fetch_member_power("huawei", "NE=123"))
    assert metrics["ok"] is True
    assert metrics["pvPowerW"] == 1500.0
    assert metrics["gridPowerW"] == -200.0
    assert metrics["loadPowerW"] == 800.0
    assert metrics["socPercent"] == 67.5
    assert metrics["batteryPowerW"] is None


def test_huawei_member_falls_back_to_soc_percent(monkeypatch):
    async def fake_get_power_flow(station_code: str, *, for_storage: bool = False):
        return {
            "ok": True,
            "pvPowerW": 100.0,
            "gridPowerW": 0.0,
            "loadPowerW": 50.0,
            "socPercent": 41.0,
        }

    monkeypatch.setattr("app.huawei_api.huawei_configured", lambda: True)
    monkeypatch.setattr("app.huawei_api.get_power_flow", fake_get_power_flow)

    metrics = asyncio.run(_fetch_member_power("huawei", "NE=456"))
    assert metrics["socPercent"] == 41.0


def test_ev_member_maps_charging_power(monkeypatch):
    async def fake_get_ev_port_live(source_id: str):
        assert source_id == "634"
        return {"number": "634", "powerWt": 49000.0, "maxPowerWt": 160000}

    monkeypatch.setattr("app.ev_port_catalog.get_ev_port_live", fake_get_ev_port_live)

    metrics = asyncio.run(_fetch_member_power("ev", "634"))
    assert metrics["ok"] is True
    assert metrics["loadPowerW"] == 49000.0
    assert metrics["evPowerW"] == 49000.0
    assert metrics["pvPowerW"] is None
    assert metrics["socPercent"] is None

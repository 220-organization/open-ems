"""Plant aggregation helpers (weighted SoC + optional sum)."""

import asyncio

from app.plant_service import (
    _fetch_member_power,
    _sum_optional,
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

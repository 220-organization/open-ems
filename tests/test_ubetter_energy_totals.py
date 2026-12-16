"""Ubetter energy day/month/year cloud row pick + landing-totals ubetterSn scope."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ubetter_api import energy_row_name_for_period, pick_energy_cloud_totals


def test_energy_row_name_for_period():
    d = date(2026, 12, 3)
    assert energy_row_name_for_period("day", d) == "3"
    assert energy_row_name_for_period("month", d) == "12"
    assert energy_row_name_for_period("year", d) == "2026"


def test_pick_energy_cloud_totals_day_month_year():
    day_items = [
        {"name": "1", "totalChargeKwh": 10.0, "totalDischargeKwh": 9.0},
        {"name": "3", "totalChargeKwh": 238.0298, "totalDischargeKwh": 318.24},
    ]
    month_items = [
        {"name": "11", "totalChargeKwh": 2570.59, "totalDischargeKwh": 2255.94},
        {"name": "12", "totalChargeKwh": 1442.3599, "totalDischargeKwh": 1488.8301},
    ]
    year_items = [
        {"name": "2026", "totalChargeKwh": 4012.95, "totalDischargeKwh": 3744.77},
    ]
    d = date(2026, 12, 3)
    day = pick_energy_cloud_totals(day_items, period="day", anchor_day=d)
    assert day == {"chargeKwh": 238.0298, "dischargeKwh": 318.24}
    month = pick_energy_cloud_totals(month_items, period="month", anchor_day=d)
    assert month == {"chargeKwh": 1442.3599, "dischargeKwh": 1488.8301}
    year = pick_energy_cloud_totals(year_items, period="year", anchor_day=d)
    assert year == {"chargeKwh": 4012.95, "dischargeKwh": 3744.77}


def test_pick_energy_cloud_totals_accepts_zero_padded_name():
    items = [{"name": "03", "totalChargeKwh": 1.5, "totalDischargeKwh": 2.5}]
    got = pick_energy_cloud_totals(items, period="day", anchor_day=date(2026, 12, 3))
    assert got == {"chargeKwh": 1.5, "dischargeKwh": 2.5}


def test_pick_energy_cloud_totals_missing_row():
    assert pick_energy_cloud_totals([], period="day", anchor_day=date(2026, 12, 3)) is None
    assert (
        pick_energy_cloud_totals(
            [{"name": "2", "totalChargeKwh": 1.0, "totalDischargeKwh": 1.0}],
            period="day",
            anchor_day=date(2026, 12, 3),
        )
        is None
    )


@pytest.fixture()
def client():
    return TestClient(app)


def test_landing_totals_ubetter_and_deye_mutually_exclusive(client):
    r = client.get(
        "/api/power-flow/landing-totals",
        params={"ubetterSn": "UBT0420215200730007", "deviceSn": "2503291033"},
    )
    assert r.status_code == 400
    body = r.json()
    assert body.get("ok") is False
    assert body.get("error") == "landing_totals_scope_mutually_exclusive"


def test_monthly_retail_bars_ubetter_and_deye_mutually_exclusive(client):
    r = client.get(
        "/api/power-flow/monthly-retail-tariff-bars",
        params={"ubetterSn": "UBT0420215200730007", "deviceSn": "2503291033", "months": 3},
    )
    assert r.status_code == 400
    body = r.json()
    assert body.get("ok") is False
    assert body.get("error") == "scope_mutually_exclusive"


def test_landing_totals_plant_and_deye_mutually_exclusive(client):
    r = client.get(
        "/api/power-flow/landing-totals",
        params={"plantId": "1", "deviceSn": "2503291033"},
    )
    assert r.status_code == 400
    body = r.json()
    assert body.get("ok") is False
    assert body.get("error") == "landing_totals_scope_mutually_exclusive"


def test_monthly_retail_bars_plant_and_deye_mutually_exclusive(client):
    r = client.get(
        "/api/power-flow/monthly-retail-tariff-bars",
        params={"plantId": "1", "deviceSn": "2503291033", "months": 3},
    )
    assert r.status_code == 400
    body = r.json()
    assert body.get("ok") is False
    assert body.get("error") == "scope_mutually_exclusive"


def test_combine_import_weighted_dam():
    from app.routers.power_flow_totals import _combine_import_weighted_dam

    total, wavg = _combine_import_weighted_dam([(100.0, 4.0), (300.0, 8.0)])
    assert abs(total - 400.0) < 1e-9
    assert abs(wavg - 7.0) < 1e-9
    total2, wavg2 = _combine_import_weighted_dam([(0.0, 5.0), (10.0, None)])
    assert abs(total2 - 10.0) < 1e-9
    assert wavg2 is None


def test_monthly_export_bars_ubetter_and_deye_mutually_exclusive(client):
    r = client.get(
        "/api/power-flow/monthly-export-bars",
        params={"ubetterSn": "UBT0420215200730007", "deviceSn": "2503291033", "months": 3},
    )
    assert r.status_code == 400
    body = r.json()
    assert body.get("ok") is False
    assert body.get("error") == "scope_mutually_exclusive"

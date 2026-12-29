"""220-km.com EV port catalog helpers."""

from app.ev_port_catalog import catalog_from_station_rows, catalog_item_from_station_row


def test_catalog_item_uses_address_and_job_power():
    item = catalog_item_from_station_row(
        {
            "number": "634",
            "address": "Сирецька вулиця, 31-4, Київ",
            "maxPowerWt": 160000,
            "online": True,
            "job": {"state": "IN_PROGRESS", "powerWt": 49000},
        }
    )
    assert item is not None
    assert item["provider"] == "ev"
    assert item["sourceId"] == "634"
    assert item["location"] == "Сирецька вулиця, 31-4, Київ"
    assert item["powerWt"] == 49000.0
    assert item["maxPowerWt"] == 160000.0


def test_catalog_idle_port_has_zero_power():
    item = catalog_item_from_station_row(
        {"number": 11, "address": "Пилипець", "maxPowerWt": 4000, "job": None}
    )
    assert item is not None
    assert item["number"] == "11"
    assert item["powerWt"] == 0.0


def test_catalog_groups_and_sorts_by_location_then_number():
    items = catalog_from_station_rows(
        [
            {"number": "12", "address": "Kyiv"},
            {"number": "3", "address": "Lviv"},
            {"number": "11", "address": "Kyiv"},
        ]
    )
    assert [it["number"] for it in items] == ["11", "12", "3"]
    assert [it["location"] for it in items] == ["Kyiv", "Kyiv", "Lviv"]

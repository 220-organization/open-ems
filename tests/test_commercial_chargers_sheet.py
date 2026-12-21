"""Unit tests for EDS retail sheet → commercial charger catalog parser."""

from __future__ import annotations

from pathlib import Path

from app.routers.commercial_chargers import (
    _build_facets,
    _merge_catalog,
    eport_lead_time,
    eport_prices_to_usd,
    catalog_layout,
    parse_eds_price_csv,
    parse_eltis_csv,
    parse_eport_dc_csv,
    parse_grasen_csv,
    parse_infi_csv,
    parse_octa_csv,
    parse_teltonika_csv,
    parse_ugv_csv,
    teltonika_payload_from_home_products,
)

SAMPLE = """\
"EDS CHARGERS — роздрібні ціни","Модель (SKU)","Серія","кВт","Конфігурація","Артикул для завантаження в CRM","Ціна з ПДВ, €"
"1","EDS CHARGERS S80 UA (CCS+GBT)","S","80","2DC","EDS-S80-2DC","24 700"
"2","EDS CHARGERS S80 UA (CCS+GBT+AC+AC)","S","80","2DC+2AC","EDS-S80-2DC+2AC","27 800"
"3","EDS CHARGERS S80 UA (CCS+GBT+AC)","S","80","2DC+AC","EDS-S80-2DC+AC","26 100"
"18","EDS CHARGERS QS240 UA (CCS2+GB/T+CCS2)","QS","240","3DC","EDS-QS240-3DC","52 700"
"35","EDS CHARGERS Q240 UA (CCS2+GB/T+CCS2+GB/T)","Q","240","4DC","EDS-Q240-4DC","63 400"
"41","EDS CHARGERS SPLIT360 UA POWER UNIT на 12 кабелів (6 диспенсерів) до 500А","SPLIT","360","до 500А","EDS-SPLIT360-до 500А","60 000"
"47","EDS CHARGERS SPLIT UA DISPENSER STANDART (до 500А - peak) на 2 DC","DISPENSER","","2 DC (повітр.)","EDS-DISPENSER-2 DC (повітр.)","18 000"
"54","EDS CHARGERS SPLIT UA DISPENSER PRO (600А - regular, 700A - peak) на 2 DC","DISPENSER","","2 DC (рідин.)","EDS-DISPENSER-2 DC (рідин.)","26 000"
"*POWER UNIT limited to 2 dispensers can be cheaper"
"""


def test_parse_eds_price_csv_skus_and_facets():
    payload = parse_eds_price_csv(SAMPLE)
    assert payload["count"] == 8
    by_id = {p["id"]: p for p in payload["products"]}

    s80 = by_id["EDS-S80-2DC"]
    assert s80["series"] == "S"
    assert s80["family"] == "S80"
    assert s80["power_kw"] == 80.0
    assert s80["power_bucket"] == "40plus"
    assert s80["form"] == "single"
    assert s80["connectors"] == ["CCS2", "GB/T"]
    assert s80["ports"] == "2dc"
    assert s80["warranty_years"] == 3
    assert s80["warranty_downtime"] == "48h"
    assert s80["dedicated_manager"] is True
    assert s80["price"] == 24700.0
    assert s80["currency"] == "EUR"
    assert s80["image"]

    ac = by_id["EDS-S80-2DC+2AC"]
    assert "Type 2" in ac["connectors"]
    assert ac["ports"] == "2dc_2ac"
    assert ac["price"] == 27800.0

    ac1 = by_id["EDS-S80-2DC+AC"]
    assert ac1["ports"] == "2dc_ac"

    qs = by_id["EDS-QS240-3DC"]
    assert qs["series"] == "QS"
    assert qs["family"] == "QS240"
    assert qs["power_bucket"] == "240plus"
    assert qs["connectors"] == ["CCS2", "GB/T"]
    assert qs["ports"] == "3dc"

    q = by_id["EDS-Q240-4DC"]
    assert q["form"] == "dual"
    assert q["power_bucket"] == "240plus"
    assert q["ports"] == "4dc"

    split = by_id["EDS-SPLIT360-до 500А"]
    assert split["form"] == "split"
    assert split["cooling"] == "air"
    assert split["power_bucket"] == "240plus"
    assert split["ports"] is None
    assert split["image"] == "/static/commercial-chargers/split-hub.jpg"

    air = by_id["EDS-DISPENSER-2 DC (повітр.)"]
    assert air["series"] == "DISPENSER"
    assert air["power_kw"] is None
    assert air["power_bucket"] == "240plus"
    assert air["ports"] == "2dc"
    assert air["cooling"] == "air"
    assert air["price"] == 18000.0

    liquid = by_id["EDS-DISPENSER-2 DC (рідин.)"]
    assert liquid["cooling"] == "liquid"

    assert "S" in payload["facets"]["series"]
    assert payload["facets"]["ports"] == ["2dc", "2dc_ac", "2dc_2ac", "3dc", "4dc"]
    assert payload["facets"]["warranty_years"] == [1, 2, 3]
    assert payload["facets"]["warranty_downtime"] == ["48h", "5d", "10d"]
    assert payload["facets"]["dedicated_manager"] == [True, False]
    assert "CCS2" in payload["facets"]["connectors"]
    assert "air" in payload["facets"]["cooling"]
    assert payload["notes"]
    assert payload["facets"]["price_min"] == 18000.0
    assert payload["facets"]["price_max"] == 63400.0


def test_bundled_snapshot_parses_full_catalog():
    path = Path(__file__).resolve().parents[1] / "app" / "data" / "eds_commercial_chargers.csv"
    payload = parse_eds_price_csv(path.read_text(encoding="utf-8-sig"))
    assert payload["count"] == 54
    skus = {p["sku"] for p in payload["products"]}
    assert "EDS-QS240-2DC" in skus
    assert "EDS-Q480-4DC" in skus
    qs240_2dc = next(p for p in payload["products"] if p["sku"] == "EDS-QS240-2DC")
    assert qs240_2dc["price"] == 48800.0
    assert qs240_2dc["connectors"] == ["CCS2"]
    assert qs240_2dc["ports"] == "2dc"
    assert qs240_2dc["warranty_years"] == 3
    assert qs240_2dc["warranty_downtime"] == "48h"
    assert qs240_2dc["dedicated_manager"] is True
    assert payload["facets"]["ports"] == ["2dc", "2dc_ac", "2dc_2ac", "3dc", "4dc"]
    type2 = next(p for p in payload["products"] if p["sku"] == "EDS-S120-3DC+TYPE2")
    assert type2["ports"] == "3dc"
    split_hub = next(p for p in payload["products"] if p["sku"] == "EDS-SPLIT360-до 500А")
    assert split_hub["ports"] is None
    assert "EDS Chargers" in payload["facets"]["brands"]


def test_parse_ugv_csv_snapshot():
    path = Path(__file__).resolve().parents[1] / "app" / "data" / "ugv_commercial_chargers.csv"
    payload = parse_ugv_csv(path.read_text(encoding="utf-8-sig"))
    assert payload["count"] == 27
    by_sku = {p["sku"]: p for p in payload["products"]}

    dual_ccs = by_sku["UGV-A320DG-С320C320-D-RMH"]
    assert dual_ccs["brand"] == "UGV Chargers"
    assert dual_ccs["power_kw"] == 320.0
    assert dual_ccs["ports"] == "2dc"
    assert dual_ccs["connectors"] == ["CCS2"]
    assert dual_ccs["price"] == 66300.0
    assert dual_ccs["warranty_years"] == 2
    assert dual_ccs["warranty_downtime"] == "48h"
    assert dual_ccs["dedicated_manager"] is True
    assert dual_ccs["lead_time"] == "2to3m"
    assert dual_ccs["image"] == "/static/commercial-chargers/ugv-front.png"
    assert dual_ccs["link"] == "https://ugv.ua"

    four = by_sku["UGV-A240DG-H50С240C240G240-D-RMH"]
    assert four["ports"] == "4dc"
    assert four["connectors"] == ["CHAdeMO", "CCS2", "GB/T"]
    assert four["price"] == 68800.0

    assert payload["facets"]["brands"] == ["UGV Chargers"]
    assert payload["facets"]["warranty_years"] == [1, 2, 3]


def test_build_facets_mixed_brands():
    eds = parse_eds_price_csv(SAMPLE)
    ugv_path = Path(__file__).resolve().parents[1] / "app" / "data" / "ugv_commercial_chargers.csv"
    ugv = parse_ugv_csv(ugv_path.read_text(encoding="utf-8-sig"))
    eport_path = Path(__file__).resolve().parents[1] / "app" / "data" / "eport_commercial_chargers.csv"
    eport = parse_eport_dc_csv(eport_path.read_text(encoding="utf-8-sig"))
    infi_path = Path(__file__).resolve().parents[1] / "app" / "data" / "infi_commercial_chargers.csv"
    infi = parse_infi_csv(infi_path.read_text(encoding="utf-8-sig"))
    eltis_path = Path(__file__).resolve().parents[1] / "app" / "data" / "eltis_commercial_chargers.csv"
    eltis = parse_eltis_csv(eltis_path.read_text(encoding="utf-8-sig"))
    grasen_path = Path(__file__).resolve().parents[1] / "app" / "data" / "grasen_commercial_chargers.csv"
    grasen = parse_grasen_csv(grasen_path.read_text(encoding="utf-8-sig"))
    octa_path = Path(__file__).resolve().parents[1] / "app" / "data" / "octa_commercial_chargers.csv"
    octa = parse_octa_csv(octa_path.read_text(encoding="utf-8-sig"))
    teltonika_path = Path(__file__).resolve().parents[1] / "app" / "data" / "teltonika_commercial_chargers.csv"
    teltonika = parse_teltonika_csv(teltonika_path.read_text(encoding="utf-8-sig"))
    merged = _merge_catalog(eds, ugv, eport, infi, eltis, grasen, octa, teltonika)
    facets = _build_facets(merged["products"])
    assert facets["brands"] == [
        "Eltis",
        "EDS Chargers",
        "UGV Chargers",
        "E-port",
        "Infi Power",
        "Grasen",
        "Octa",
        "TELTONIKA",
    ]
    assert facets["layouts"] == ["station", "station_dcdc", "split", "split_dcdc"]
    assert facets["warranty_years"] == [1, 2, 3]
    assert "2dc" in facets["ports"]
    assert (
        merged["count"]
        == eds["count"]
        + ugv["count"]
        + eport["count"]
        + infi["count"]
        + eltis["count"]
        + grasen["count"]
        + octa["count"]
        + teltonika["count"]
    )
    assert any(p["brand"] == "UGV Chargers" for p in merged["products"])
    assert any(p["brand"] == "EDS Chargers" for p in merged["products"])
    assert any(p["brand"] == "E-port" for p in merged["products"])
    assert any(p["brand"] == "Infi Power" for p in merged["products"])
    assert any(p["brand"] == "Eltis" for p in merged["products"])
    assert any(p["brand"] == "Grasen" for p in merged["products"])
    assert any(p["brand"] == "Octa" for p in merged["products"])
    assert any(p["brand"] == "TELTONIKA" for p in merged["products"])
    by_sku = {p["sku"]: p for p in merged["products"]}
    assert by_sku["GSCS240RY2-EG"]["link"] == "https://220-km.com/startMany?ports=629%2C636"
    assert by_sku["GSCS240RY2-EG"]["layout"] == "station"
    assert by_sku["GSCS240RY2-EG"]["power_kw"] == 240.0
    assert by_sku["GSCS240RY2-EG"]["ports"] == "2dc"
    assert by_sku["GSCS240RY2-EG"]["connectors"] == ["CCS2", "GB/T"]
    assert by_sku["GSCS240RY2-EG"]["price"] == 21000.0
    assert by_sku["GSCS240RY2-EG"]["price_cash"] == 21000.0
    assert by_sku["GSCS240RY2-EG"]["price_vat"] == 23000.0
    assert by_sku["GSCS240RY2-EG"]["currency"] == "USD"
    assert by_sku["GSCS120-3041"]["link"] == "https://220-km.com/startMany?ports=3041%2C3042"
    assert by_sku["GSCS120-3041"]["layout"] == "station"
    assert by_sku["GSCS120-3041"]["power_kw"] == 120.0
    assert by_sku["GSCS120-3041"]["ports"] == "2dc"
    assert by_sku["GSCS120-3041"]["connectors"] == ["CCS2", "GB/T"]
    assert by_sku["GSCS120-3041"]["price"] == 13500.0
    assert by_sku["GSCS120-3041"]["price_cash"] == 13500.0
    assert by_sku["GSCS120-3041"]["price_vat"] == 15400.0
    assert by_sku["GSCS120-3041"]["currency"] == "USD"
    assert by_sku["GRiD03205"]["layout"] == "station_dcdc"
    assert by_sku["ELT-DS-720-CG"]["layout"] == "split_dcdc"
    assert by_sku["ELT-SS-960-CG"]["layout"] == "station"
    assert by_sku["ELT-EL-240-CG"]["layout"] == "station"
    assert by_sku["EDS-SPLIT360-до 500А"]["layout"] == "split"
    assert by_sku["EDS-DISPENSER-2 DC (повітр.)"]["layout"] == "split"
    assert by_sku["EDS-S80-2DC"]["layout"] == "station"
    assert by_sku["EPG-EVE-SC360D-GN3-Street"]["layout"] == "split"
    assert by_sku["EPG-EVE300kwCCS2+GBT-Street-CCS2-GBT"]["layout"] == "split"


def test_catalog_layout_rules():
    assert catalog_layout({"brand": "Infi Power", "series": "IDS", "form": "single"}) == "station_dcdc"
    assert catalog_layout({"brand": "Eltis", "series": "DC/DC", "form": "split"}) == "split_dcdc"
    assert catalog_layout({"brand": "Eltis", "series": "SPLIT", "form": "split"}) == "station"
    assert catalog_layout({"brand": "UGV Chargers", "series": "UGV", "form": "single"}) == "station"
    assert catalog_layout({"brand": "E-port", "series": "EPG", "form": "single"}) == "station"


def test_eport_commercial_lead_time_rule():
    assert eport_lead_time(119) == "now"
    assert eport_lead_time(120) == "2m"
    assert eport_lead_time(None) == "now"


def test_parse_eport_dc_csv_snapshot():
    path = Path(__file__).resolve().parents[1] / "app" / "data" / "eport_commercial_chargers.csv"
    payload = parse_eport_dc_csv(path.read_text(encoding="utf-8-sig"))
    assert payload["count"] == 18
    by_sku = {p["sku"]: p for p in payload["products"]}
    # <40 kW without OCPP belong on the home catalog
    assert "EPG-EVE020C1-S10-Portable-GBT" not in by_sku
    assert "EPG-EVE020C1-S10-Wall-CCS2" not in by_sku

    dual = by_sku["EPG-EVE080C2-S2-Wall-CCS2-GBT"]
    assert dual["ports"] == "2dc"
    assert dual["connectors"] == ["CCS2", "GB/T"]
    assert dual["lead_time"] == "now"
    assert dual["currency"] == "UAH"
    assert dual["price"] == 380000.0

    wall40 = by_sku["EPG-EVE040C2-S2-Wall-CCS2-GBT"]
    assert wall40["power_kw"] == 40.0
    assert wall40["lead_time"] == "now"

    street120 = by_sku["EPG-EVE0120C2-D12-Street-CCS2-GBT"]
    assert street120["power_kw"] == 120.0
    assert street120["lead_time"] == "2m"

    split = by_sku["EPG-EVE-SC360D-GN3-Street"]
    assert split["form"] == "split"
    assert split["ports"] is None
    assert split["lead_time"] == "2m"

    disp = by_sku["EPG-EVE300kwCCS2+GBT-Street-CCS2-GBT"]
    assert disp["form"] == "dispenser"
    assert disp["ports"] == "2dc"
    assert disp["lead_time"] == "2m"

    evego = by_sku["EVEGO-T1-7-T2-22-STAND"]
    assert evego["brand"] == "E-port"
    assert evego["series"] == "EVEGO"
    assert evego["currency"] == "USD"
    assert evego["price"] == 1680.0
    assert evego["power_kw"] == 22.0
    assert evego["power_bucket"] is None
    assert evego["ports"] is None
    assert evego["config"] == "2 AC"
    assert evego["connectors"] == ["Type 1", "Type 2"]
    assert evego["form"] == "single"
    assert evego["lead_time"] == "2w"
    assert evego["price_vat"] == 1680.0
    assert evego["image"] == "/static/commercial-chargers/evego-t1-t2-stand.jpg"
    assert catalog_layout(evego) == "station"


def test_parse_infi_csv_snapshot():
    path = Path(__file__).resolve().parents[1] / "app" / "data" / "infi_commercial_chargers.csv"
    payload = parse_infi_csv(path.read_text(encoding="utf-8-sig"))
    assert payload["count"] == 5
    assert payload["source"] == "gridenergy.in.ua"
    by_sku = {p["sku"]: p for p in payload["products"]}

    ids90 = by_sku["GRiD03201"]
    assert ids90["brand"] == "Infi Power"
    assert ids90["series"] == "IDS"
    assert ids90["power_kw"] == 90.0
    assert ids90["power_bucket"] == "40plus"
    assert ids90["ports"] == "2dc"
    assert ids90["connectors"] == ["CCS2", "GB/T", "NACS", "CHAdeMO"]
    assert ids90["price"] == 18800.0
    assert ids90["currency"] == "USD"
    assert ids90["warranty_years"] == 3
    assert ids90["warranty_downtime"] is None
    assert ids90["dedicated_manager"] is None
    assert ids90["lead_time"] == "35d"
    assert ids90["image"] == "/static/commercial-chargers/infi-power.jpg"
    assert ids90["link"].endswith("/zaryadna-stancziya-infi-power-ids-90-kvt/")

    ids240 = by_sku["GRiD03205"]
    assert ids240["power_kw"] == 240.0
    assert ids240["power_bucket"] == "240plus"
    assert ids240["price"] == 28100.0
    assert payload["facets"]["brands"] == ["Infi Power"]


def test_parse_eltis_csv_snapshot():
    path = Path(__file__).resolve().parents[1] / "app" / "data" / "eltis_commercial_chargers.csv"
    payload = parse_eltis_csv(path.read_text(encoding="utf-8-sig"))
    assert payload["count"] == 16
    assert payload["source"] == "eltis-master.com.ua"
    by_sku = {p["sku"]: p for p in payload["products"]}

    dcdc = by_sku["ELT-DS-160-CG"]
    assert dcdc["brand"] == "Eltis"
    assert dcdc["series"] == "DC/DC"
    assert dcdc["form"] == "split"
    assert dcdc["power_kw"] == 160.0
    assert dcdc["power_bucket"] == "160plus"
    assert dcdc["ports"] == "4dc"
    assert dcdc["connectors"] == ["CCS2", "GB/T", "NACS"]
    assert dcdc["price"] == 72360.0
    assert dcdc["currency"] == "USD"
    assert dcdc["warranty_years"] == 2
    assert dcdc["lead_time"] is None
    assert dcdc["image"] == "/static/commercial-chargers/eltis-dcdc.jpg"

    quoted = by_sku["ELT-DS-720-CG"]
    assert quoted["price"] is None
    assert quoted["power_kw"] == 720.0
    assert quoted["power_bucket"] == "240plus"
    assert quoted["ports"] is None
    assert quoted["config"] == "10 DC"

    station = by_sku["ELT-EL-120-CG"]
    assert station["series"] == "Station"
    assert station["form"] == "single"
    assert station["power_bucket"] == "120plus"
    assert station["price"] == 19300.0
    assert station["config"] == "2-3 DC"
    assert station["ports"] is None

    split = by_sku["ELT-SS-960-CG"]
    assert split["series"] == "SPLIT"
    assert split["form"] == "split"
    assert split["power_kw"] == 960.0
    assert split["price"] == 131760.0
    assert split["config"] == "12+ DC"
    assert payload["facets"]["brands"] == ["Eltis"]


def test_eport_prices_to_usd_uses_nbu_rate():
    path = Path(__file__).resolve().parents[1] / "app" / "data" / "eport_commercial_chargers.csv"
    raw = parse_eport_dc_csv(path.read_text(encoding="utf-8-sig"))
    converted = eport_prices_to_usd(raw, 45.0)
    by_sku = {p["sku"]: p for p in converted["products"]}
    wall40 = by_sku["EPG-EVE040C2-S2-Wall-CCS2-GBT"]
    assert wall40["currency"] == "USD"
    assert wall40["price_uah"] == 255000.0
    assert wall40["price"] == round(255000.0 / 45.0, 2)
    assert wall40["fx_usd_uah"] == 45.0
    assert converted["fx_usd_uah"] == 45.0
    evego = by_sku["EVEGO-T1-7-T2-22-STAND"]
    assert evego["currency"] == "USD"
    assert evego["price"] == 1680.0
    assert "price_uah" not in evego
    # Without a rate, leave UAH rows in UAH.
    same = eport_prices_to_usd(raw, None)
    same_by_sku = {p["sku"]: p for p in same["products"]}
    assert same_by_sku["EPG-EVE040C2-S2-Wall-CCS2-GBT"]["currency"] == "UAH"
    assert same_by_sku["EVEGO-T1-7-T2-22-STAND"]["price"] == 1680.0


def test_parse_octa_csv_snapshot():
    path = Path(__file__).resolve().parents[1] / "app" / "data" / "octa_commercial_chargers.csv"
    payload = parse_octa_csv(path.read_text(encoding="utf-8-sig"))
    assert payload["count"] == 7
    assert payload["source"] == "octa.energy"
    by_sku = {p["sku"]: p for p in payload["products"]}
    assert set(by_sku) == {
        "OCTA-1736",
        "OCTA-1737",
        "OCTA-1739",
        "OCTA-1741",
        "OCTA-1742",
        "OCTA-1745",
        "OCTA-1748",
    }

    one = by_sku["OCTA-1739"]
    assert one["brand"] == "Octa"
    assert one["series"] == "Smart Wall"
    assert one["form"] == "single"
    assert one["power_kw"] == 7.0
    assert one["power_bucket"] is None
    assert one["config"] == "1 AC"
    assert one["connectors"] == ["Type 1"]
    assert one["price"] == 1015.0
    assert one["currency"] == "USD"
    assert one["warranty_years"] == 1
    assert one["lead_time"] == "2w"
    assert one["image"] == "/static/commercial-chargers/octa-smart-wall-cable-1.webp"
    assert one["link"] == "https://www.octa.energy/en/product/octa-smart-wall-9/"
    assert "socket" not in one["title"]
    assert catalog_layout(one) == "station"

    dual = by_sku["OCTA-1742"]
    assert dual["power_kw"] == 22.0
    assert dual["power_bucket"] is None
    assert dual["config"] == "2 AC"
    assert dual["connectors"] == ["Type 2", "Type 1"]
    assert dual["price"] == 1605.0
    assert "socket" not in dual["title"]

    gbt = by_sku["OCTA-1737"]
    assert gbt["connectors"] == ["GB/T"]
    assert gbt["config"] == "1 AC"
    assert gbt["price"] == 1015.0

    triple = by_sku["OCTA-1748"]
    assert triple["connectors"] == ["Type 2", "Type 1"]
    assert triple["config"] == "3 AC"
    assert triple["power_kw"] == 22.0
    assert triple["price"] == 1950.0
    assert triple["title"] == (
        "Octa Smart Wall · Type 2 cable 22 kW + Type 1 cable 7 kW + Type 1 cable 7 kW"
    )
    assert payload["facets"]["brands"] == ["Octa"]


def test_parse_teltonika_csv_snapshot():
    path = Path(__file__).resolve().parents[1] / "app" / "data" / "teltonika_commercial_chargers.csv"
    payload = parse_teltonika_csv(path.read_text(encoding="utf-8-sig"))
    assert payload["count"] == 2
    assert payload["source"] == "teltonika-energy.com"
    by_sku = {p["sku"]: p for p in payload["products"]}
    socket = by_sku["TELTONIKA-EVC2-22-SOCKET"]
    assert socket["brand"] == "TELTONIKA"
    assert socket["power_kw"] == 22.0
    assert socket["power_bucket"] is None
    assert socket["connectors"] == ["Type 2"]
    assert socket["price"] == 41900.0
    assert socket["currency"] == "UAH"
    cable = by_sku["TELTONIKA-EVC2-22-CABLE"]
    assert cable["price"] == 45900.0
    assert catalog_layout(socket) == "station"


def test_teltonika_payload_from_home_products_maps_socket_and_cable():
    payload = teltonika_payload_from_home_products(
        [
            {
                "brand": "TELTONIKA",
                "kind": "charger",
                "title": "Зарядна станція стаціонарна TELTONIKA 22 кВт розетка Type 2",
                "price": 41900.0,
                "currency": "UAH",
                "power_kw": 22.0,
                "connectors": ["Type 2"],
                "cable_cm": None,
                "image": "https://example.com/socket.jpg",
                "link": "https://example.com/socket",
            },
            {
                "brand": "TELTONIKA",
                "kind": "charger",
                "title": "Зарядна станція стаціонарна TELTONIKA 22 кВт з кабелем Type 2",
                "price": 45900.0,
                "currency": "UAH",
                "power_kw": 22.0,
                "connectors": ["Type 2"],
                "cable_cm": "500 см",
                "image": "https://example.com/cable.jpg",
                "link": "https://example.com/cable",
            },
            {"brand": "SPARKS CHARGERS", "kind": "charger", "title": "other"},
        ]
    )
    assert payload["count"] == 2
    by_sku = {p["sku"]: p for p in payload["products"]}
    assert by_sku["TELTONIKA-EVC2-22-SOCKET"]["price"] == 41900.0
    assert by_sku["TELTONIKA-EVC2-22-CABLE"]["link"] == "https://example.com/cable"

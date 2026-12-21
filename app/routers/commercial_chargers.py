"""Commercial EV chargers catalog — EDS, UGV, E-port, Infi Power, Eltis, Grasen, Octa, and TELTONIKA."""

from __future__ import annotations

import csv
import io
import logging
import re
import time
from datetime import date
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from fastapi import APIRouter, HTTPException

from app import settings
from app.nbu_fx_service import fetch_usd_uah_rate_for_date
from app.routers.home_chargers import parse_prom_csv

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/commercial-chargers", tags=["commercial-chargers"])

_CACHE: dict[str, Any] = {"ts": 0.0, "payload": None}

_SHEET_ID_RE = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]+)")
_SKU_RE = re.compile(r"^EDS-", re.I)
_FAMILY_RE = re.compile(r"^EDS-(QS|SPLIT|S|Q)(\d+)", re.I)
_FALLBACK_CSV = Path(__file__).resolve().parents[1] / "data" / "eds_commercial_chargers.csv"
_UGV_CSV = Path(__file__).resolve().parents[1] / "data" / "ugv_commercial_chargers.csv"
_EPORT_CSV = Path(__file__).resolve().parents[1] / "data" / "eport_commercial_chargers.csv"
_INFI_CSV = Path(__file__).resolve().parents[1] / "data" / "infi_commercial_chargers.csv"
_ELTIS_CSV = Path(__file__).resolve().parents[1] / "data" / "eltis_commercial_chargers.csv"
_GRASEN_CSV = Path(__file__).resolve().parents[1] / "data" / "grasen_commercial_chargers.csv"
_OCTA_CSV = Path(__file__).resolve().parents[1] / "data" / "octa_commercial_chargers.csv"
_TELTONIKA_CSV = Path(__file__).resolve().parents[1] / "data" / "teltonika_commercial_chargers.csv"
_OCTA_CATALOG_URL = "https://www.octa.energy/en/commercial-stations/"
_TELTONIKA_CATALOG_URL = "https://www.teltonika-energy.com"
_GRASEN_STATION_URL = "https://220-km.com/startMany?ports=629%2C636"
_CATALOG_URL = "https://eds-chargers.com/en/products/"
_UGV_CATALOG_URL = "https://ugv.ua"
_UGV_IMAGE = "/static/commercial-chargers/ugv-front.png"
_EPORT_CATALOG_URL = "https://e-port.energy"
_INFI_CATALOG_URL = "https://gridenergy.in.ua/catalog/"
_INFI_IMAGE = "/static/commercial-chargers/infi-power.jpg"

# Official product photos from eds-chargers.com catalog (family → image).
_IMAGES: dict[str, str] = {
    "S80": "https://eds-chargers.com/wp-content/uploads/2025/10/s_80kw_04.png",
    "S120": "https://eds-chargers.com/wp-content/uploads/2025/10/s_120kw_01.png",
    "S160": "https://eds-chargers.com/wp-content/uploads/2025/10/s_160kw_01.png",
    "QS200": "https://eds-chargers.com/wp-content/uploads/2025/10/QS_200kW_05.png",
    "QS240": "https://eds-chargers.com/wp-content/uploads/2025/10/QS_240kW_03.png",
    "QS320": "https://eds-chargers.com/wp-content/uploads/2025/10/QS_320kW_04.png",
    "QS360": "https://eds-chargers.com/wp-content/uploads/2025/10/QS_360kW_04.png",
    "QS400": "https://eds-chargers.com/wp-content/uploads/2025/10/QS_400kW_05.png",
    "QS440": "https://eds-chargers.com/wp-content/uploads/2025/10/QS_440kW_03.png",
    "QS480": "https://eds-chargers.com/wp-content/uploads/2025/10/QS_480kW_05.png",
    "Q240": "https://eds-chargers.com/wp-content/uploads/2025/07/240kw_02-2.png",
    "Q320": "https://eds-chargers.com/wp-content/uploads/2025/10/320kw_11.png",
    "Q360": "https://eds-chargers.com/wp-content/uploads/2025/10/360kw_02.png",
    "Q400": "https://eds-chargers.com/wp-content/uploads/2025/10/400kw_11.png",
    "Q440": "https://eds-chargers.com/wp-content/uploads/2025/10/440kw_01.png",
    "Q480": "https://eds-chargers.com/wp-content/uploads/2025/10/480_kw_q-2.png",
    "SPLIT": "/static/commercial-chargers/split-hub.jpg",
    "DISPENSER": "/static/commercial-chargers/split-hub.jpg",
}

_LINKS: dict[str, str] = {
    "S80": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-s-80-kw/",
    "S120": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-s-120-kw/",
    "S160": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-s-160/",
    "QS200": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-qsa-200-%d0%ba%d0%b2%d1%82/",
    "QS240": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-qs-240-kw/",
    "QS320": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-qsa-320-%d0%ba%d0%b2%d1%82/",
    "QS360": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-qs-360-%d0%ba%d0%b2%d1%82/",
    "QS400": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-qsa-400-kw/",
    "QS440": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-qsa-440-%d0%ba%d0%b2%d1%82/",
    "QS480": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-qs-480-%d0%ba%d0%b2%d1%82/",
    "Q240": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-q-240-kw/",
    "Q320": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-qa-320-kw/",
    "Q360": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-q-360-kw/",
    "Q400": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-qa-400-kw/",
    "Q440": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-qa-440-kw/",
    "Q480": "https://eds-chargers.com/en/products/fast-charging-station-eds-chargers-q-480-kw/",
}

_SERIES_FORM = {
    "S": "single",
    "QS": "single",
    "Q": "dual",
    "SPLIT": "split",
    "DISPENSER": "dispenser",
}

_POWER_BUCKET_ORDER = {
    "40plus": 0,
    "120plus": 1,
    "160plus": 2,
    "240plus": 3,
}

_LAYOUT_ORDER = {
    "station": 0,
    "station_dcdc": 1,
    "split": 2,
    "split_dcdc": 3,
}

_PORT_ORDER = {
    "1dc": 0,
    "2dc": 1,
    "2dc_ac": 2,
    "2dc_2ac": 3,
    "3dc": 4,
    "4dc": 5,
}

# Comparison-shopping facets (not all values exist in the EDS sheet today).
_WARRANTY_YEARS = [1, 2, 3]
_WARRANTY_DOWNTIME = ["48h", "5d", "10d"]

# EDS Chargers SLA for the commercial catalog.
_EDS_SERVICE = {
    "warranty_years": 3,
    "warranty_downtime": "48h",
    "dedicated_manager": True,
    # Built to order: no local stock, shipment 2-3 months after the order.
    "lead_time": "2to3m",
}

# UGV Chargers SLA (datasheet: 24-month warranty; other terms match EDS catalog UX).
_UGV_SERVICE = {
    "warranty_years": 2,
    "warranty_downtime": "48h",
    "dedicated_manager": True,
    "lead_time": "2to3m",
}

_BRAND_ORDER = {
    "Eltis": 0,
    "EDS Chargers": 1,
    "UGV Chargers": 2,
    "E-port": 3,
    "Infi Power": 4,
    "Grasen": 5,
    "Octa": 6,
    "TELTONIKA": 7,
}

# Infi Power IDS via Grid Energy: 36-month warranty, shipment in 35 days.
_INFI_SERVICE = {
    "warranty_years": 3,
    "lead_time": "35d",
}

# Eltis Master lists a 24-month warranty. Prices on the site exclude VAT.
_ELTIS_SERVICE = {
    "warranty_years": 2,
}

# Octa commercial Smart Wall: 12-month warranty, shipment up to 2 weeks.
_OCTA_SERVICE = {
    "warranty_years": 1,
    "lead_time": "2w",
}


def _to_csv_export_url(url: str) -> str:
    """Accept edit or export Google Sheets URL; return gviz CSV export URL."""
    raw = (url or "").strip()
    if not raw:
        return raw
    if "export?format=csv" in raw or "/export?" in raw or "tqx=out:csv" in raw:
        return raw
    m = _SHEET_ID_RE.search(raw)
    if not m:
        return raw
    sheet_id = m.group(1)
    parsed = urlparse(raw)
    qs = parse_qs(parsed.query)
    frag = parse_qs((parsed.fragment or "").replace("?", "&"))
    gid = (qs.get("gid") or frag.get("gid") or [None])[0]
    params: dict[str, str] = {"tqx": "out:csv"}
    if gid is not None and str(gid).strip() != "":
        params["gid"] = str(gid).strip()
    return (
        f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?"
        + urlencode(params)
    )


def _csv_export_fallback_urls(url: str) -> list[str]:
    primary = _to_csv_export_url(url)
    out = [primary] if primary else []
    m = _SHEET_ID_RE.search(url or "")
    if not m:
        return out
    sheet_id = m.group(1)
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    frag = parse_qs((parsed.fragment or "").replace("?", "&"))
    gid = (qs.get("gid") or frag.get("gid") or [None])[0]
    candidates = [
        f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv",
        f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv",
    ]
    if gid is not None and str(gid).strip() != "":
        g = str(gid).strip()
        candidates.extend(
            [
                f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?"
                + urlencode({"tqx": "out:csv", "gid": g}),
                f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?"
                + urlencode({"format": "csv", "gid": g}),
            ]
        )
    for c in candidates:
        if c not in out:
            out.append(c)
    return out


async def _fetch_csv(url: str) -> str:
    last_exc: Optional[Exception] = None
    headers = {
        "User-Agent": "OpenEMS-CommercialChargers/1.0 (+https://220-km.com; price-list fetch)",
        "Accept": "text/csv,text/plain,*/*",
    }
    async with httpx.AsyncClient(follow_redirects=True, timeout=45.0, headers=headers) as client:
        for export in _csv_export_fallback_urls(url):
            try:
                resp = await client.get(export)
                if resp.status_code >= 400:
                    last_exc = httpx.HTTPStatusError(
                        f"{resp.status_code} for {export}",
                        request=resp.request,
                        response=resp,
                    )
                    logger.warning(
                        "commercial chargers sheet HTTP %s for %s",
                        resp.status_code,
                        export,
                    )
                    continue
                text = resp.content.decode("utf-8-sig", errors="replace")
                if "<html" in text[:200].lower():
                    last_exc = RuntimeError(f"HTML response for {export}")
                    logger.warning("commercial chargers sheet got HTML for %s", export)
                    continue
                return text
            except Exception as exc:
                last_exc = exc
                logger.warning("commercial chargers sheet fetch failed for %s: %s", export, exc)
    assert last_exc is not None
    raise last_exc


def _parse_number(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip().replace("\xa0", " ").replace(" ", "")
    if not s or s in ("—", "-", "–"):
        return None
    s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _normalize_series(raw: str) -> str:
    s = (raw or "").strip().upper()
    if s in _SERIES_FORM:
        return s
    return s


def _family_from_sku(sku: str, series: str) -> str:
    if series == "DISPENSER" or "DISPENSER" in (sku or "").upper():
        return "DISPENSER"
    m = _FAMILY_RE.match(sku or "")
    if m:
        return f"{m.group(1).upper()}{m.group(2)}"
    if series == "SPLIT":
        return "SPLIT"
    return series or "S"


def _connectors(title: str, config: str) -> list[str]:
    blob = f"{title} {config}".upper().replace("GB/T", "GBT")
    found: list[str] = []
    if "CCS" in blob:
        found.append("CCS2")
    if "GBT" in blob:
        found.append("GB/T")
    if "TYPE2" in blob or "TYPE 2" in blob or re.search(r"\+2?AC\b", blob):
        found.append("Type 2")
    if not found and "2 DC" in blob:
        found.extend(["CCS2", "GB/T"])
    return list(dict.fromkeys(found))


def _ports(config: str, title: str) -> Optional[str]:
    """Port layout for filters: 2 DC, 2 DC+AC, 2 DC+2 AC, 3 DC, 4 DC."""
    blob = f"{config} {title}".upper().replace(" ", "")
    if "2DC+2AC" in blob or "2DC+AC+AC" in blob:
        return "2dc_2ac"
    if "2DC+AC" in blob:
        return "2dc_ac"
    if "4DC" in blob:
        return "4dc"
    if "3DC" in blob:
        return "3dc"
    if "2DC" in blob or "2DC" in (config or "").upper().replace(" ", ""):
        return "2dc"
    if re.search(r"2\s*DC", f"{config} {title}", re.I):
        return "2dc"
    return None


def _cooling(series: str, config: str, title: str) -> Optional[str]:
    blob = f"{config} {title}".lower()
    if "рідин" in blob or "жидк" in blob or "liquid" in blob:
        return "liquid"
    if "повітр" in blob or "воздуш" in blob or "air" in blob:
        return "air"
    if series != "SPLIT" and "DISPENSER" not in series:
        return None
    if "700" in blob or "600" in blob:
        return "liquid"
    if "500" in blob:
        return "air"
    return None


def _power_bucket(kw: Optional[float], series: str) -> Optional[str]:
    """Tightest minimum-power filter this charger still matches.

    Catalog chips are cumulative: 40+, 120+, 160+, 240+. A 240 kW unit is
    stored as ``240plus`` and still appears under every lower chip.
    Split dispensers without a kW rating stay on the top filter.
    """
    if kw is None:
        if series in ("DISPENSER", "SPLIT"):
            return "240plus"
        return None
    if kw >= 240:
        return "240plus"
    if kw >= 160:
        return "160plus"
    if kw >= 120:
        return "120plus"
    if kw >= 40:
        return "40plus"
    return None


def _image_for(family: str, series: str) -> str:
    if family in _IMAGES:
        return _IMAGES[family]
    if series in _IMAGES:
        return _IMAGES[series]
    return _IMAGES.get("QS240", "")


def _link_for(family: str) -> str:
    return _LINKS.get(family, _CATALOG_URL)


def _find_sku(cols: list[str]) -> Optional[str]:
    for cell in cols:
        s = (cell or "").strip()
        if _SKU_RE.match(s):
            return s
    return None


def _ports_from_dc_count(count: Optional[float]) -> Optional[str]:
    if count is None:
        return None
    n = int(count)
    if n == 2:
        return "2dc"
    if n == 3:
        return "3dc"
    if n == 4:
        return "4dc"
    return None


def _connectors_from_csv(raw: str) -> list[str]:
    """Split a connectors cell like ``CCS2+GB/T+Type2`` into unique labels."""
    out: list[str] = []
    for part in re.split(r"[+|]", raw or ""):
        s = part.strip()
        if not s:
            continue
        key = s.upper().replace(" ", "")
        if key in ("CCS", "CCS2"):
            label = "CCS2"
        elif key in ("GBT", "GB/T", "GB\\T"):
            label = "GB/T"
        elif key in ("CHADEMO",):
            label = "CHAdeMO"
        elif key in ("NACS",):
            label = "NACS"
        elif key in ("TYPE2", "TYPE 2", "T22"):
            label = "Type 2"
        elif key in ("TYPE1",):
            label = "Type 1"
        else:
            label = s
        if label not in out:
            out.append(label)
    return out


def _connectors_from_ugv_sku(sku: str) -> list[str]:
    """Infer connectors from UGV SKU letters: H=CHAdeMO, C=CCS2, G=GB/T, N=NACS, T22=Type2."""
    # Drop brand/power prefix and trailing options so we only scan port codes.
    body = re.sub(r"^UGV-A\d+[A-Z]*-?", "", (sku or ""), flags=re.I)
    body = re.sub(r"-D-RMH.*$", "", body, flags=re.I)
    # Normalize Cyrillic С (U+0421) used in some SKUs to Latin C.
    body = body.replace("С", "C").replace("с", "C")
    found: list[str] = []
    if re.search(r"H\d+", body, re.I):
        found.append("CHAdeMO")
    # Count CCS codes: C320, C240, … but not the CG/DG cabinet letters already stripped.
    ccs_hits = len(re.findall(r"C\d+", body, re.I))
    for _ in range(max(ccs_hits, 1 if re.search(r"C\d+", body, re.I) else 0)):
        if "CCS2" not in found:
            found.append("CCS2")
            break
    if re.search(r"G\d+", body, re.I):
        found.append("GB/T")
    if re.search(r"N\d+", body, re.I):
        found.append("NACS")
    if re.search(r"T22", body, re.I):
        found.append("Type 2")
    return found


def catalog_layout(product: dict[str, Any]) -> str:
    """Architecture filter: station, station DC+DC, split, or split DC to DC.

    Infi Power monoblocks are station DC+DC. Eltis storage splits (series
    DC/DC) are split DC to DC. EDS and E-port split cabinets and dispensers
    are split. Every other SKU is a station.
    """
    brand = (product.get("brand") or "").lower()
    series = (product.get("series") or "").upper()
    form = (product.get("form") or "").lower()
    if "infi" in brand:
        return "station_dcdc"
    if "eltis" in brand and series == "DC/DC":
        return "split_dcdc"
    if form in ("split", "dispenser") and (
        "eds" in brand or "e-port" in brand or "eport" in brand
    ):
        return "split"
    return "station"


def _build_facets(products: list[dict[str, Any]]) -> dict[str, Any]:
    """Build filter facets over a merged commercial-charger product list."""
    series = sorted(
        {p["series"] for p in products if p.get("series")},
        key=lambda s: {"S": 0, "QS": 1, "Q": 2, "SPLIT": 3, "DISPENSER": 4, "UGV": 5}.get(
            s, 9
        ),
    )
    brands = sorted(
        {p["brand"] for p in products if p.get("brand")},
        key=lambda b: _BRAND_ORDER.get(b, 9),
    )
    connectors = sorted({c for p in products for c in (p.get("connectors") or [])})
    ports = sorted(
        {p["ports"] for p in products if p.get("ports")},
        key=lambda x: _PORT_ORDER.get(x, 9),
    )
    cooling = sorted({p["cooling"] for p in products if p.get("cooling")})
    power_buckets = sorted(
        {p["power_bucket"] for p in products if p.get("power_bucket")},
        key=lambda b: _POWER_BUCKET_ORDER.get(b, 9),
    )
    prices = [p["price"] for p in products if p.get("price") is not None]
    layouts = sorted(
        {p["layout"] for p in products if p.get("layout")},
        key=lambda item: _LAYOUT_ORDER.get(item, 9),
    )
    return {
        "brands": brands,
        "layouts": layouts,
        "series": series,
        "connectors": connectors,
        "ports": ports,
        "cooling": cooling,
        "power_buckets": power_buckets,
        "warranty_years": list(_WARRANTY_YEARS),
        "warranty_downtime": list(_WARRANTY_DOWNTIME),
        "dedicated_manager": [True, False],
        "price_min": min(prices) if prices else None,
        "price_max": max(prices) if prices else None,
    }


def parse_eds_price_csv(csv_text: str) -> dict[str, Any]:
    """Parse EDS retail CSV into catalog products + filter facets."""
    reader = csv.reader(io.StringIO(csv_text or ""))
    products: list[dict[str, Any]] = []
    notes: list[str] = []

    for raw in reader:
        cols = [(c or "").strip() for c in raw]
        if not any(cols):
            continue
        joined = " ".join(cols)
        if joined.startswith("*"):
            notes.append(joined)
            continue
        sku = _find_sku(cols)
        if not sku:
            continue
        # Positional: №, title, series, kW, config, sku, price
        title = cols[1] if len(cols) > 1 else sku
        series = _normalize_series(cols[2] if len(cols) > 2 else "")
        if not series:
            if "DISPENSER" in sku.upper():
                series = "DISPENSER"
            elif "SPLIT" in sku.upper():
                series = "SPLIT"
            elif sku.upper().startswith("EDS-QS"):
                series = "QS"
            elif sku.upper().startswith("EDS-Q"):
                series = "Q"
            else:
                series = "S"
        power_kw = _parse_number(cols[3] if len(cols) > 3 else "")
        config = cols[4] if len(cols) > 4 else ""
        price = _parse_number(cols[6] if len(cols) > 6 else "")
        if price is None:
            continue
        family = _family_from_sku(sku, series)
        products.append(
            {
                "id": sku,
                "sku": sku,
                "title": title,
                "brand": "EDS Chargers",
                "series": series,
                "family": family,
                "form": _SERIES_FORM.get(series, "single"),
                "config": config,
                "power_kw": power_kw,
                "power_bucket": _power_bucket(power_kw, series),
                "connectors": _connectors(title, config),
                "ports": _ports(config, title),
                "cooling": _cooling(series, config, title),
                "warranty_years": _EDS_SERVICE["warranty_years"],
                "warranty_downtime": _EDS_SERVICE["warranty_downtime"],
                "dedicated_manager": _EDS_SERVICE["dedicated_manager"],
                "lead_time": _EDS_SERVICE["lead_time"],
                "price": price,
                "currency": "EUR",
                "image": _image_for(family, series),
                "link": _link_for(family),
            }
        )

    products.sort(key=lambda p: (p["price"] is None, p["price"] or 0.0, p["title"]))
    return {
        "source": "eds-chargers.com",
        "count": len(products),
        "products": products,
        "notes": notes,
        "facets": _build_facets(products),
    }


def parse_ugv_csv(csv_text: str) -> dict[str, Any]:
    """Parse the static UGV DC price snapshot into catalog products."""
    reader = csv.DictReader(io.StringIO(csv_text or ""))
    products: list[dict[str, Any]] = []
    for row in reader:
        sku = (row.get("sku") or "").strip()
        if not sku:
            continue
        power_kw = _parse_number(row.get("power_kw"))
        price = _parse_number(row.get("price_eur_vat"))
        if price is None:
            continue
        dc_ports = _parse_number(row.get("dc_ports"))
        connectors = _connectors_from_csv(row.get("connectors") or "")
        if not connectors:
            connectors = _connectors_from_ugv_sku(sku)
        title = (row.get("title") or "").strip() or sku
        family = f"UGV{int(power_kw)}" if power_kw is not None else "UGV"
        products.append(
            {
                "id": sku,
                "sku": sku,
                "title": title,
                "brand": "UGV Chargers",
                "series": "UGV",
                "family": family,
                "form": "single",
                "config": f"{int(dc_ports)}DC" if dc_ports is not None else "",
                "power_kw": power_kw,
                "power_bucket": _power_bucket(power_kw, "UGV"),
                "connectors": connectors,
                "ports": _ports_from_dc_count(dc_ports),
                "cooling": None,
                "warranty_years": _UGV_SERVICE["warranty_years"],
                "warranty_downtime": _UGV_SERVICE["warranty_downtime"],
                "dedicated_manager": _UGV_SERVICE["dedicated_manager"],
                "lead_time": _UGV_SERVICE["lead_time"],
                "price": price,
                "currency": "EUR",
                "image": _UGV_IMAGE,
                "link": _UGV_CATALOG_URL,
            }
        )
    products.sort(key=lambda p: (p["price"] is None, p["price"] or 0.0, p["title"]))
    return {
        "source": "ugv.ua",
        "count": len(products),
        "products": products,
        "notes": [],
        "facets": _build_facets(products),
    }


def eport_lead_time(kw: Optional[float]) -> str:
    """E-port SLA: in stock below 120 kW, 2 months at 120 kW+."""
    if kw is not None and kw >= 120:
        return "2m"
    return "now"


def _eport_connectors(raw: str) -> list[str]:
    """Parse connector cell like ``CCS2+GB/T`` or ``GB/T`` into unique labels."""
    out: list[str] = []
    for part in re.split(r"[+|]", raw or ""):
        s = part.strip()
        if not s:
            continue
        key = s.upper().replace(" ", "")
        if key in ("CCS", "CCS2"):
            label = "CCS2"
        elif key in ("CCS1",):
            label = "CCS1"
        elif key in ("GBT", "GB/T", "GB\\T"):
            label = "GB/T"
        elif key in ("CHADEMO",):
            label = "CHAdeMO"
        elif key in ("NACS", "TESLA"):
            label = "NACS"
        elif key in ("TYPE1", "T1"):
            label = "Type 1"
        elif key in ("TYPE2", "T2"):
            label = "Type 2"
        else:
            label = s
        if label not in out:
            out.append(label)
    return out


def parse_eport_dc_csv(csv_text: str) -> dict[str, Any]:
    """Parse the static E-port snapshot.

    DC rows are UAH retail (``price_uah``). An AC row with ``price_usd`` stays
    in USD and is not run through the NBU conversion. ``power_kw`` on the AC
    wallbox is the highest port rating so a 7+22 kW unit stays under the 40 kW
    DC chips.
    """
    reader = csv.DictReader(io.StringIO(csv_text or ""))
    products: list[dict[str, Any]] = []
    for row in reader:
        sku = (row.get("sku") or "").strip()
        title = (row.get("title") or "").strip() or sku
        if not sku:
            continue
        power_kw = _parse_number(row.get("power_kw"))
        price_usd = _parse_number(row.get("price_usd"))
        price_uah = _parse_number(row.get("price_uah"))
        if price_usd is not None:
            price = price_usd
            currency = "USD"
        elif price_uah is not None:
            price = price_uah
            currency = "UAH"
        else:
            continue
        kind = (row.get("kind") or "").strip().lower()
        connectors = _eport_connectors(row.get("connector") or "")
        line_brand = (row.get("brand") or "").strip()
        image = (row.get("image") or "").strip()
        form = (row.get("form") or "single").strip() or "single"
        ports_raw = (row.get("ports") or "").strip()
        ac = kind == "ac"
        if ac:
            ports = None
        elif ports_raw in _PORT_ORDER:
            ports = ports_raw
        elif form == "split":
            ports = None
        elif len(connectors) >= 2:
            ports = "2dc"
        elif connectors:
            ports = "1dc"
        else:
            ports = None
        # Bucket by kW; use SPLIT/DISPENSER series only when form matches and kW unknown.
        bucket_series = "UGV"
        if form == "split":
            bucket_series = "SPLIT"
        elif form == "dispenser" and power_kw is None:
            bucket_series = "DISPENSER"
        family = f"EPORT{int(power_kw)}" if power_kw is not None else "EPORT"
        if ac:
            config = (row.get("config") or "").strip() or "2 AC"
        else:
            config = (
                f"{len(connectors)}DC"
                if connectors
                else ("SPLIT" if form == "split" else "")
            )
        products.append(
            {
                "id": sku,
                "sku": sku,
                "title": title,
                "brand": "E-port",
                "series": line_brand or "E-port",
                "family": family,
                "form": form,
                "config": config,
                "power_kw": power_kw,
                "power_bucket": _power_bucket(power_kw, bucket_series),
                "connectors": connectors,
                "ports": ports,
                "cooling": None,
                "warranty_years": None,
                "warranty_downtime": None,
                "dedicated_manager": None,
                # AC USD quote is the VAT-inclusive price and ships in up to 2 weeks.
                "lead_time": "2w" if ac and currency == "USD" else eport_lead_time(power_kw),
                "price": price,
                "price_vat": price if ac and currency == "USD" else None,
                "currency": currency,
                "image": image,
                "link": _EPORT_CATALOG_URL,
            }
        )
    products.sort(key=lambda p: (p["price"] is None, p["price"] or 0.0, p["title"]))
    return {
        "source": "e-port.energy",
        "count": len(products),
        "products": products,
        "notes": [],
        "facets": _build_facets(products),
    }


def parse_infi_csv(csv_text: str) -> dict[str, Any]:
    """Parse the Grid Energy Infi Power IDS snapshot (USD retail, VAT included)."""
    reader = csv.DictReader(io.StringIO(csv_text or ""))
    products: list[dict[str, Any]] = []
    for row in reader:
        sku = (row.get("sku") or "").strip()
        if not sku:
            continue
        power_kw = _parse_number(row.get("power_kw"))
        price = _parse_number(row.get("price_usd"))
        if price is None:
            continue
        dc_ports = _parse_number(row.get("dc_ports"))
        connectors = _connectors_from_csv(row.get("connectors") or "")
        title = (row.get("title") or "").strip() or sku
        link = (row.get("link") or "").strip() or _INFI_CATALOG_URL
        family = f"IDS{int(power_kw)}" if power_kw is not None else "IDS"
        products.append(
            {
                "id": sku,
                "sku": sku,
                "title": title,
                "brand": "Infi Power",
                "series": "IDS",
                "family": family,
                "form": "single",
                "config": f"{int(dc_ports)}DC" if dc_ports is not None else "",
                "power_kw": power_kw,
                "power_bucket": _power_bucket(power_kw, "IDS"),
                "connectors": connectors,
                "ports": _ports_from_dc_count(dc_ports),
                "cooling": None,
                "warranty_years": _INFI_SERVICE["warranty_years"],
                "warranty_downtime": None,
                "dedicated_manager": None,
                "lead_time": _INFI_SERVICE["lead_time"],
                "price": price,
                "currency": "USD",
                "image": _INFI_IMAGE,
                "link": link,
            }
        )
    products.sort(key=lambda p: (p["price"] is None, p["price"] or 0.0, p["title"]))
    return {
        "source": "gridenergy.in.ua",
        "count": len(products),
        "products": products,
        "notes": [],
        "facets": _build_facets(products),
    }


def parse_eltis_csv(csv_text: str) -> dict[str, Any]:
    """Parse the Eltis Master snapshot: DC stations, splits, and DC/DC storage.

    List prices are USD and exclude VAT. A blank price means the SKU is quoted
    on request (the 720 kW DC/DC system).
    """
    reader = csv.DictReader(io.StringIO(csv_text or ""))
    products: list[dict[str, Any]] = []
    for row in reader:
        sku = (row.get("sku") or "").strip()
        if not sku:
            continue
        power_kw = _parse_number(row.get("power_kw"))
        price = _parse_number(row.get("price_usd"))
        connectors = _connectors_from_csv(row.get("connectors") or "")
        title = (row.get("title") or "").strip() or sku
        link = (row.get("link") or "").strip()
        series = (row.get("series") or "").strip() or "Eltis"
        form = (row.get("form") or "single").strip() or "single"
        ports_raw = (row.get("ports") or "").strip()
        ports = ports_raw if ports_raw in _PORT_ORDER else None
        config = (row.get("config") or "").strip()
        image = (row.get("image") or "").strip()
        bucket_series = "SPLIT" if form == "split" else "ELT"
        family = f"ELT{int(power_kw)}" if power_kw is not None else "ELT"
        products.append(
            {
                "id": sku,
                "sku": sku,
                "title": title,
                "brand": "Eltis",
                "series": series,
                "family": family,
                "form": form,
                "config": config,
                "power_kw": power_kw,
                "power_bucket": _power_bucket(power_kw, bucket_series),
                "connectors": connectors,
                "ports": ports,
                "cooling": None,
                "warranty_years": _ELTIS_SERVICE["warranty_years"],
                "warranty_downtime": None,
                "dedicated_manager": None,
                "lead_time": None,
                "price": price,
                "currency": "USD",
                "image": image,
                "link": link,
            }
        )
    products.sort(key=lambda p: (p["price"] is None, p["price"] or 0.0, p["title"]))
    return {
        "source": "eltis-master.com.ua",
        "count": len(products),
        "products": products,
        "notes": [],
        "facets": _build_facets(products),
    }


def _load_fallback_csv() -> str:
    if not _FALLBACK_CSV.is_file():
        raise FileNotFoundError(str(_FALLBACK_CSV))
    return _FALLBACK_CSV.read_text(encoding="utf-8-sig")


def _load_ugv_csv() -> str:
    if not _UGV_CSV.is_file():
        raise FileNotFoundError(str(_UGV_CSV))
    return _UGV_CSV.read_text(encoding="utf-8-sig")


def _load_eport_csv() -> str:
    if not _EPORT_CSV.is_file():
        raise FileNotFoundError(str(_EPORT_CSV))
    return _EPORT_CSV.read_text(encoding="utf-8-sig")


def _load_infi_csv() -> str:
    if not _INFI_CSV.is_file():
        raise FileNotFoundError(str(_INFI_CSV))
    return _INFI_CSV.read_text(encoding="utf-8-sig")


def parse_grasen_csv(csv_text: str) -> dict[str, Any]:
    """Parse the Grasen snapshot.

    Client prices are USD: cash and a separate amount that includes VAT.
    A blank pair means the SKU is quoted on request. ``price`` is the cash
    amount so catalog sort uses the client cash quote.
    """
    reader = csv.DictReader(io.StringIO(csv_text or ""))
    products: list[dict[str, Any]] = []
    for row in reader:
        sku = (row.get("sku") or "").strip()
        if not sku:
            continue
        power_kw = _parse_number(row.get("power_kw"))
        price_cash = _parse_number(row.get("price_usd_cash"))
        price_vat = _parse_number(row.get("price_usd_vat"))
        connectors = _eport_connectors(row.get("connectors") or "")
        title = (row.get("title") or "").strip() or sku
        link = (row.get("link") or "").strip() or _GRASEN_STATION_URL
        series = (row.get("series") or "").strip() or "GSCS"
        form = (row.get("form") or "single").strip() or "single"
        ports_raw = (row.get("ports") or "").strip()
        ports = ports_raw if ports_raw in _PORT_ORDER else None
        image = (row.get("image") or "").strip()
        family = f"GSCS{int(power_kw)}" if power_kw is not None else "GSCS"
        products.append(
            {
                "id": sku,
                "sku": sku,
                "title": title,
                "brand": "Grasen",
                "series": series,
                "family": family,
                "form": form,
                "config": (row.get("config") or "").strip(),
                "power_kw": power_kw,
                "power_bucket": _power_bucket(power_kw, series),
                "connectors": connectors,
                "ports": ports,
                "cooling": None,
                "warranty_years": None,
                "warranty_downtime": None,
                "dedicated_manager": None,
                "lead_time": None,
                "price": price_cash,
                "price_cash": price_cash,
                "price_vat": price_vat,
                "currency": "USD",
                "image": image,
                "link": link,
            }
        )
    products.sort(key=lambda p: (p["price"] is None, p["price"] or 0.0, p["title"]))
    return {
        "source": "grasen",
        "count": len(products),
        "products": products,
        "notes": [],
        "facets": _build_facets(products),
    }


def parse_octa_csv(csv_text: str) -> dict[str, Any]:
    """Parse the Octa Smart Wall commercial snapshot (USD list prices).

    Cable outlets only. One port is Type 2 22 kW, or Type 1 7 kW, or GB/T
    7 kW. Two ports are the Type 2 22+22, Type 2 22 + Type 1 7, and
    Type 1 7+7 pairs. Three ports are a Type 2 22 kW cable plus two Type 1
    7 kW cables. Shipment is
    up to 2 weeks. ``power_kw`` is the highest port rating (7 or 22), not the
    sum of ports, so these AC wallboxes stay below the 40 kW DC catalog chips.
    """
    reader = csv.DictReader(io.StringIO(csv_text or ""))
    products: list[dict[str, Any]] = []
    for row in reader:
        sku = (row.get("sku") or "").strip()
        if not sku:
            continue
        power_kw = _parse_number(row.get("power_kw"))
        price = _parse_number(row.get("price_usd"))
        connectors = _connectors_from_csv(row.get("connectors") or "")
        title = (row.get("title") or "").strip() or sku
        link = (row.get("link") or "").strip() or _OCTA_CATALOG_URL
        series = (row.get("series") or "").strip() or "Smart Wall"
        form = (row.get("form") or "single").strip() or "single"
        image = (row.get("image") or "").strip()
        family = f"OCTA{int(power_kw)}" if power_kw is not None else "OCTA"
        products.append(
            {
                "id": sku,
                "sku": sku,
                "title": title,
                "brand": "Octa",
                "series": series,
                "family": family,
                "form": form,
                "config": (row.get("config") or "").strip(),
                "power_kw": power_kw,
                "power_bucket": _power_bucket(power_kw, series),
                "connectors": connectors,
                "ports": None,
                "cooling": None,
                "warranty_years": _OCTA_SERVICE["warranty_years"],
                "warranty_downtime": None,
                "dedicated_manager": None,
                "lead_time": _OCTA_SERVICE["lead_time"],
                "price": price,
                "currency": "USD",
                "image": image,
                "link": link,
            }
        )
    products.sort(key=lambda p: (p["price"] is None, p["price"] or 0.0, p["title"]))
    return {
        "source": "octa.energy",
        "count": len(products),
        "products": products,
        "notes": [],
        "facets": _build_facets(products),
    }


def _load_eltis_csv() -> str:
    if not _ELTIS_CSV.is_file():
        raise FileNotFoundError(str(_ELTIS_CSV))
    return _ELTIS_CSV.read_text(encoding="utf-8-sig")


def _load_grasen_csv() -> str:
    if not _GRASEN_CSV.is_file():
        raise FileNotFoundError(str(_GRASEN_CSV))
    return _GRASEN_CSV.read_text(encoding="utf-8-sig")


def _load_octa_csv() -> str:
    if not _OCTA_CSV.is_file():
        raise FileNotFoundError(str(_OCTA_CSV))
    return _OCTA_CSV.read_text(encoding="utf-8-sig")


def _load_teltonika_csv() -> str:
    if not _TELTONIKA_CSV.is_file():
        raise FileNotFoundError(str(_TELTONIKA_CSV))
    return _TELTONIKA_CSV.read_text(encoding="utf-8-sig")


def _teltonika_sku_from_home(product: dict[str, Any]) -> str:
    title = (product.get("title") or "").lower()
    cable = str(product.get("cable_cm") or "").strip()
    if cable or "кабел" in title or "cable" in title:
        return "TELTONIKA-EVC2-22-CABLE"
    return "TELTONIKA-EVC2-22-SOCKET"


def _teltonika_title_for_sku(sku: str, fallback: str) -> str:
    if sku == "TELTONIKA-EVC2-22-CABLE":
        return "TELTONIKA EVC 2 · Type 2 cable 22 kW"
    if sku == "TELTONIKA-EVC2-22-SOCKET":
        return "TELTONIKA EVC 2 · Type 2 socket 22 kW"
    return fallback or sku


def parse_teltonika_csv(csv_text: str) -> dict[str, Any]:
    """Parse the TELTONIKA EVC 2 commercial snapshot (UAH list prices)."""
    reader = csv.DictReader(io.StringIO(csv_text or ""))
    products: list[dict[str, Any]] = []
    for row in reader:
        sku = (row.get("sku") or "").strip()
        if not sku:
            continue
        power_kw = _parse_number(row.get("power_kw"))
        price = _parse_number(row.get("price_uah"))
        connectors = _connectors_from_csv(row.get("connectors") or "")
        title = (row.get("title") or "").strip() or sku
        products.append(
            {
                "id": sku,
                "sku": sku,
                "title": title,
                "brand": "TELTONIKA",
                "series": (row.get("series") or "").strip() or "EVC 2",
                "family": "TELTONIKA22",
                "form": (row.get("form") or "single").strip() or "single",
                "config": (row.get("config") or "").strip() or "1 AC",
                "power_kw": power_kw,
                "power_bucket": _power_bucket(power_kw, "EVC 2"),
                "connectors": connectors,
                "ports": None,
                "cooling": None,
                "warranty_years": None,
                "warranty_downtime": None,
                "dedicated_manager": None,
                "lead_time": None,
                "price": price,
                "currency": "UAH",
                "image": (row.get("image") or "").strip(),
                "link": (row.get("link") or "").strip() or _TELTONIKA_CATALOG_URL,
            }
        )
    products.sort(key=lambda p: (p["price"] is None, p["price"] or 0.0, p["title"]))
    return {
        "source": "teltonika-energy.com",
        "count": len(products),
        "products": products,
        "notes": [],
        "facets": _build_facets(products),
    }


def teltonika_payload_from_home_products(products: list[dict[str, Any]]) -> dict[str, Any]:
    """Map Sparks TELTONIKA home-catalog rows onto the commercial product shape."""
    mapped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for product in products:
        if (product.get("brand") or "").strip().upper() != "TELTONIKA":
            continue
        if (product.get("kind") or "charger") != "charger":
            continue
        sku = _teltonika_sku_from_home(product)
        if sku in seen:
            continue
        seen.add(sku)
        power_kw = product.get("power_kw")
        mapped.append(
            {
                "id": sku,
                "sku": sku,
                "title": _teltonika_title_for_sku(sku, product.get("title") or sku),
                "brand": "TELTONIKA",
                "series": "EVC 2",
                "family": "TELTONIKA22",
                "form": "single",
                "config": "1 AC",
                "power_kw": power_kw,
                "power_bucket": _power_bucket(power_kw, "EVC 2"),
                "connectors": list(product.get("connectors") or ["Type 2"]),
                "ports": None,
                "cooling": None,
                "warranty_years": None,
                "warranty_downtime": None,
                "dedicated_manager": None,
                "lead_time": None,
                "price": product.get("price"),
                "currency": (product.get("currency") or "UAH").upper(),
                "image": product.get("image") or "",
                "link": product.get("link") or _TELTONIKA_CATALOG_URL,
            }
        )
    mapped.sort(key=lambda p: (p["price"] is None, p["price"] or 0.0, p["title"]))
    return {
        "source": "sparkschargers.com.ua",
        "count": len(mapped),
        "products": mapped,
        "notes": [],
        "facets": _build_facets(mapped),
    }


def _merge_catalog(*parts: dict[str, Any]) -> dict[str, Any]:
    products: list[dict[str, Any]] = []
    notes: list[str] = []
    sources: list[str] = []
    for part in parts:
        products.extend(part.get("products") or [])
        notes.extend(part.get("notes") or [])
        src = part.get("source")
        if src:
            sources.append(str(src))
    products.sort(key=lambda p: (p["price"] is None, p["price"] or 0.0, p["title"]))
    stamped: list[dict[str, Any]] = []
    for product in products:
        item = dict(product)
        item["layout"] = catalog_layout(item)
        stamped.append(item)
    return {
        "source": "+".join(sources) if sources else "commercial-chargers",
        "count": len(stamped),
        "products": stamped,
        "notes": notes,
        "facets": _build_facets(stamped),
    }


def eport_prices_to_usd(
    payload: dict[str, Any], usd_uah: Optional[float]
) -> dict[str, Any]:
    """Convert E-port UAH retail prices to USD with today's NBU UAH/USD rate."""
    if not usd_uah or usd_uah <= 0:
        return payload
    products: list[dict[str, Any]] = []
    for p in payload.get("products") or []:
        q = dict(p)
        if (q.get("currency") or "").upper() == "UAH" and q.get("price") is not None:
            uah = float(q["price"])
            q["price_uah"] = uah
            q["price"] = round(uah / float(usd_uah), 2)
            q["currency"] = "USD"
            q["fx_usd_uah"] = float(usd_uah)
        products.append(q)
    out = dict(payload)
    out["products"] = products
    out["count"] = len(products)
    out["facets"] = _build_facets(products)
    out["fx_usd_uah"] = float(usd_uah)
    return out


@router.get("")
async def list_commercial_chargers(refresh: bool = False) -> dict[str, Any]:
    """Return EDS, UGV, E-port, Infi Power, Eltis, Grasen, Octa, and TELTONIKA commercial chargers."""
    ttl = max(60, int(settings.COMMERCIAL_CHARGERS_CACHE_TTL_SEC))
    now = time.time()
    if (
        not refresh
        and _CACHE["payload"] is not None
        and (now - float(_CACHE["ts"])) < ttl
    ):
        return _CACHE["payload"]

    sheet_url = (settings.COMMERCIAL_CHARGERS_SHEET_URL or "").strip()
    csv_text = ""
    source_kind = "fallback"
    if sheet_url:
        try:
            csv_text = await _fetch_csv(sheet_url)
            source_kind = "sheet"
        except Exception as exc:
            logger.warning("commercial chargers live sheet failed, using snapshot: %s", exc)

    if not csv_text:
        try:
            csv_text = _load_fallback_csv()
            source_kind = "fallback"
        except OSError as exc:
            raise HTTPException(
                status_code=503, detail="Commercial charger catalog is not configured"
            ) from exc

    try:
        eds_payload = parse_eds_price_csv(csv_text)
    except (csv.Error, ValueError) as exc:
        logger.warning("commercial chargers parse failed: %s", exc)
        raise HTTPException(status_code=502, detail="Invalid commercial charger catalog") from exc

    if eds_payload["count"] == 0 and source_kind == "sheet":
        try:
            eds_payload = parse_eds_price_csv(_load_fallback_csv())
            source_kind = "fallback"
        except OSError:
            pass

    try:
        ugv_payload = parse_ugv_csv(_load_ugv_csv())
    except (OSError, csv.Error, ValueError) as exc:
        logger.warning("UGV commercial chargers snapshot missing/invalid: %s", exc)
        ugv_payload = {"source": "ugv.ua", "count": 0, "products": [], "notes": [], "facets": {}}

    try:
        eport_payload = parse_eport_dc_csv(_load_eport_csv())
    except (OSError, csv.Error, ValueError) as exc:
        logger.warning("E-port commercial chargers snapshot missing/invalid: %s", exc)
        eport_payload = {
            "source": "e-port.energy",
            "count": 0,
            "products": [],
            "notes": [],
            "facets": {},
        }

    usd_uah: Optional[float] = None
    try:
        usd_uah = await fetch_usd_uah_rate_for_date(date.today())
    except Exception as exc:
        logger.warning("NBU USD/UAH for E-port prices failed: %s", exc)
    if usd_uah:
        eport_payload = eport_prices_to_usd(eport_payload, usd_uah)
    else:
        logger.warning("E-port prices left in UAH — NBU USD rate unavailable")

    try:
        infi_payload = parse_infi_csv(_load_infi_csv())
    except (OSError, csv.Error, ValueError) as exc:
        logger.warning("Infi Power commercial chargers snapshot missing/invalid: %s", exc)
        infi_payload = {
            "source": "gridenergy.in.ua",
            "count": 0,
            "products": [],
            "notes": [],
            "facets": {},
        }

    try:
        eltis_payload = parse_eltis_csv(_load_eltis_csv())
    except (OSError, csv.Error, ValueError) as exc:
        logger.warning("Eltis commercial chargers snapshot missing/invalid: %s", exc)
        eltis_payload = {
            "source": "eltis-master.com.ua",
            "count": 0,
            "products": [],
            "notes": [],
            "facets": {},
        }

    try:
        grasen_payload = parse_grasen_csv(_load_grasen_csv())
    except (OSError, csv.Error, ValueError) as exc:
        logger.warning("Grasen commercial chargers snapshot missing/invalid: %s", exc)
        grasen_payload = {
            "source": "grasen",
            "count": 0,
            "products": [],
            "notes": [],
            "facets": {},
        }

    try:
        octa_payload = parse_octa_csv(_load_octa_csv())
    except (OSError, csv.Error, ValueError) as exc:
        logger.warning("Octa commercial chargers snapshot missing/invalid: %s", exc)
        octa_payload = {
            "source": "octa.energy",
            "count": 0,
            "products": [],
            "notes": [],
            "facets": {},
        }

    teltonika_payload = {
        "source": "teltonika-energy.com",
        "count": 0,
        "products": [],
        "notes": [],
        "facets": {},
    }
    home_sheet_url = (settings.HOME_CHARGERS_FEED_URL or "").strip()
    if home_sheet_url:
        try:
            sparks_csv = await _fetch_csv(home_sheet_url)
            live = teltonika_payload_from_home_products(
                parse_prom_csv(sparks_csv).get("products") or []
            )
            if live["count"]:
                teltonika_payload = live
        except Exception as exc:
            logger.warning("TELTONIKA live Sparks feed failed, using snapshot: %s", exc)
    if not teltonika_payload["count"]:
        try:
            teltonika_payload = parse_teltonika_csv(_load_teltonika_csv())
        except (OSError, csv.Error, ValueError) as exc:
            logger.warning("TELTONIKA commercial chargers snapshot missing/invalid: %s", exc)
    if usd_uah:
        teltonika_payload = eport_prices_to_usd(teltonika_payload, usd_uah)
    else:
        logger.warning("TELTONIKA prices left in UAH — NBU USD rate unavailable")

    payload = _merge_catalog(
        eltis_payload,
        eds_payload,
        ugv_payload,
        eport_payload,
        infi_payload,
        grasen_payload,
        octa_payload,
        teltonika_payload,
    )
    payload["cached"] = False
    payload["cache_ttl_sec"] = ttl
    payload["source_kind"] = source_kind
    if usd_uah:
        payload["fx_usd_uah"] = usd_uah
    _CACHE["payload"] = {**payload, "cached": True}
    _CACHE["ts"] = now
    return payload

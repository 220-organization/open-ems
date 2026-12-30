"""Deye Cloud Open API v1 — token + station/inverter list (same auth flow as Java DeyeAuth)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

import httpx

from app import settings
from app.deye_flow_balance import device_uses_flow_balance, flow_balance_grid_w
from app.deye_inverter_pin import assert_inverter_write_pin, strip_inverter_pin_suffix

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

_token: Optional[str] = None
_token_expires_at: float = 0.0
_lock = asyncio.Lock()

# Inverter SoC %; live metrics from POST /device/latest:
# battery (W signed), load (W magnitude), PV (W production), grid (W signed import/export).
_soc_cache: dict[str, tuple[Optional[float], float]] = {}
# battery W, load W, pv W, grid W, grid frequency Hz, monotonic fetch time
_live_cache: dict[
    str,
    tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float], float],
] = {}
# Deye /device/latest: collectionTime (unix seconds), deviceState (1 online, 2 alarm, 3 offline).
_live_status_cache: dict[str, tuple[Optional[int], Optional[int]]] = {}
# True when GridVoltage* is present and only a few volts (islanded / off-grid).
_live_off_grid_cache: dict[str, bool] = {}
# Battery pack voltage from the latest /device/latest sample. None when that sample had no reading.
_live_battery_voltage_cache: dict[str, Optional[float]] = {}
# Marks serials whose currently cached power came from /station/latest plant fallback (not /device/latest).
# Cluster aggregation (UI / hourly history) must dedupe by station for these — otherwise plant totals
# get multiplied by the cluster size. Cleared / set in lockstep with ``_live_cache`` writes.
_live_from_station_fallback: dict[str, bool] = {}
# Station-level /station/latest: SoC + same power fields as device path, monotonic fetch time.
_station_live_cache: dict[
    str,
    tuple[
        Optional[float],
        Optional[float],
        Optional[float],
        Optional[float],
        Optional[float],
        Optional[float],
        float,
    ],
] = {}
_soc_lock = asyncio.Lock()
# Serialize /station/latest fetches so a 3-inverter cluster poll does not stampede Deye.
_station_fetch_lock = asyncio.Lock()
# Cluster-mean display SoC (same figure as the DAM chart), keyed by sorted serials.
_display_soc_cache: dict[str, tuple[Optional[float], float]] = {}
_display_soc_lock = asyncio.Lock()
_inverter_rows_cache: Optional[list["_InverterListRow"]] = None
_inverter_rows_cache_at_mono: float = 0.0
_inverter_rows_lock = asyncio.Lock()
SOC_CACHE_TTL_SEC = 300.0
ESS_POWER_CACHE_TTL_SEC = 25.0


_FLOW_IMBALANCE_TOLERANCE_W = 250.0


def _flow_balanced_load_and_grid_w(
    load_w: Optional[float],
    pv_w: Optional[float],
    grid_w: Optional[float],
    battery_w: Optional[float],
) -> tuple[Optional[float], Optional[float]]:
    """
    Enforce hub closure: load ≤ PV + grid + battery (signed W, battery + = discharge).

    When reported load exceeds available supply (common when grid is a single phase register),
    cap load to the balance. When grid is far below load − PV − battery, derive grid from load.
    """
    if load_w is None:
        return load_w, grid_w
    if pv_w is None and grid_w is None and battery_w is None:
        return load_w, grid_w

    pv = max(0.0, float(pv_w or 0))
    bat = float(battery_w or 0) if battery_w is not None else 0.0
    load = max(0.0, float(load_w))
    grid = float(grid_w) if grid_w is not None else None

    supply = pv + (grid if grid is not None else 0.0) + bat
    if grid is not None and load > supply + _FLOW_IMBALANCE_TOLERANCE_W:
        derived_grid = load - pv - bat
        if derived_grid - grid > _FLOW_IMBALANCE_TOLERANCE_W:
            return load_w, derived_grid
        return max(0.0, supply), grid_w
    return load_w, grid_w


def _finalize_live_metrics_for_sn(
    sn: str,
    bat: Optional[float],
    load_w: Optional[float],
    pv_w: Optional[float],
    grid_w: Optional[float],
    freq_hz: Optional[float],
) -> tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float]]:
    """Override grid with load − k×pv − battery for sites where Deye grid register is wrong."""
    if device_uses_flow_balance(sn):
        derived = flow_balance_grid_w(load_w, pv_w, bat)
        if derived is not None:
            # Avoid false grid import when PV is missing/zero but TotalGridPower is valid (smart-load / DC PV path).
            if pv_w is not None and float(pv_w) > 0:
                grid_w = derived
            elif grid_w is None:
                grid_w = derived
    else:
        load_w, grid_w = _flow_balanced_load_and_grid_w(load_w, pv_w, grid_w, bat)
    return bat, load_w, pv_w, grid_w, freq_hz


def deye_missing_env_names() -> list[str]:
    """Env var names that are unset (for startup / request logs only; no secrets)."""
    missing: list[str] = []
    if not settings.DEYE_APP_ID:
        missing.append("DEYE_APP_ID")
    if not settings.DEYE_APP_SECRET:
        missing.append("DEYE_APP_SECRET")
    if not settings.DEYE_EMAIL:
        missing.append("DEYE_EMAIL")
    if not settings.DEYE_PASSWORD:
        missing.append("DEYE_PASSWORD")
    return missing


def deye_configured() -> bool:
    return bool(
        settings.DEYE_APP_ID
        and settings.DEYE_APP_SECRET
        and settings.DEYE_EMAIL
        and settings.DEYE_PASSWORD,
    )


def _sha256_hex(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


async def _ensure_token(client: httpx.AsyncClient) -> str:
    global _token, _token_expires_at
    async with _lock:
        now = time.time()
        if _token and now < _token_expires_at - 300:
            logger.debug("Deye: using cached access token")
            return _token
        if not deye_configured():
            raise RuntimeError("Deye API credentials not configured")

        url = f"{settings.DEYE_API_BASE_URL}/account/token"
        logger.info("Deye: requesting access token from %s/account/token", settings.DEYE_API_BASE_URL)
        params = {"appId": settings.DEYE_APP_ID}
        body = {
            "appSecret": settings.DEYE_APP_SECRET,
            "email": settings.DEYE_EMAIL,
            "companyId": settings.DEYE_COMPANY_ID,
            "password": _sha256_hex(settings.DEYE_PASSWORD),
        }
        r = await client.post(
            url,
            params=params,
            json=body,
            headers={"Content-Type": "application/json"},
        )
        if r.status_code >= 400:
            logger.warning(
                "Deye: token HTTP %s — %s",
                r.status_code,
                (r.text or "")[:500],
            )
        r.raise_for_status()
        data = r.json()
        if not data.get("success"):
            msg = str(data.get("msg") or "Deye token request failed")
            logger.warning("Deye: token rejected success=false msg=%s", msg[:500])
            raise RuntimeError(msg)

        access = data.get("accessToken")
        expires_in = int(data.get("expiresIn") or 0)
        if not access or expires_in <= 0:
            logger.warning("Deye: token response missing accessToken or expiresIn")
            raise RuntimeError("Invalid Deye token response")

        _token = access
        _token_expires_at = now + expires_in
        logger.info("Deye: access token OK, expires_in=%ss", expires_in)
        return access


def _collect_station_list(payload: dict[str, Any]) -> list[dict[str, Any]]:
    inner = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not isinstance(inner, dict):
        return []
    raw = inner.get("stationList")
    if not isinstance(raw, list):
        raw = payload.get("stationList") or []
    return [x for x in raw if isinstance(x, dict)]


def _device_type(dev: dict[str, Any]) -> str:
    return str(dev.get("deviceType") or "").upper()


def _is_inverter_like_device(dev: dict[str, Any]) -> bool:
    """INVERTER*, FEED_IN_LIMIT ESS serials, and rows with no type."""
    dt = _device_type(dev)
    if not dt or "INVERTER" in dt or dt == "FEED_IN_LIMIT":
        return True
    return False


def _devices_from_station(st: dict[str, Any]) -> list[dict[str, Any]]:
    # listWithDevice returns deviceListItems (newer); older samples use deviceList / devices.
    dl = st.get("deviceListItems") or st.get("deviceList") or st.get("devices") or []
    if not isinstance(dl, list):
        return []
    inverter_like: list[dict[str, Any]] = []
    pcs: list[dict[str, Any]] = []
    for d in dl:
        if not isinstance(d, dict):
            continue
        sn = d.get("deviceSn") or d.get("deviceSN") or d.get("serialNumber")
        if not sn:
            continue
        if _is_inverter_like_device(d):
            inverter_like.append(d)
        elif _device_type(d) == "PCS":
            pcs.append(d)
    # Commercial BESS plants (PCS + BATTERY + COLLECTOR, no INVERTER) still need a
    # power source. PCS watts are per converter. Skip PCS when an inverter row exists
    # so the same plant is not counted twice. BATTERY and COLLECTOR stay out.
    if inverter_like:
        return inverter_like
    return pcs


def _log_list_with_device_round_trip(page: int, base: str, req_body: dict[str, Any], data: Any) -> None:
    """Log request/response shape for debugging empty inverter lists (no secrets)."""
    url = f"{base}/station/listWithDevice"
    logger.info("Deye: listWithDevice REQUEST POST %s body=%s", url, json.dumps(req_body))

    if not isinstance(data, dict):
        logger.info(
            "Deye: listWithDevice RESPONSE page=%s parsed_type=%s raw_text_trunc=%s",
            page,
            type(data).__name__,
            str(data)[:500],
        )
        return

    top_keys = sorted(data.keys())
    inner = data.get("data") if isinstance(data.get("data"), dict) else None
    stations = _collect_station_list(data)
    total = data.get("total")
    if isinstance(inner, dict):
        total = total if total is not None else inner.get("total") or inner.get("totalCount")

    logger.info(
        "Deye: listWithDevice RESPONSE page=%s success=%s top_keys=%s total=%s stationList_len=%s",
        page,
        data.get("success"),
        top_keys,
        total,
        len(stations),
    )

    if stations:
        st0 = stations[0]
        devs = st0.get("deviceListItems") or st0.get("deviceList") or st0.get("devices") or []
        n_dev = len(devs) if isinstance(devs, list) else -1
        logger.info(
            "Deye: listWithDevice sample station[0] keys=%s deviceList_len=%s",
            sorted(st0.keys()),
            n_dev,
        )
        if isinstance(devs, list) and devs and isinstance(devs[0], dict):
            d0 = devs[0]
            logger.info(
                "Deye: listWithDevice sample device[0] keys=%s deviceType=%r has_sn=%s",
                sorted(d0.keys()),
                d0.get("deviceType"),
                bool(d0.get("deviceSn") or d0.get("deviceSN") or d0.get("serialNumber")),
            )
    else:
        if isinstance(inner, dict):
            logger.info(
                "Deye: listWithDevice empty stationList — data.inner_keys=%s",
                sorted(inner.keys()),
            )
        try:
            snippet = json.dumps(data, default=str)[:2000]
            logger.info("Deye: listWithDevice RESPONSE json_trunc=%s", snippet)
        except Exception:
            logger.info("Deye: listWithDevice RESPONSE (could not json-dump)")


def _coerce_geo_float(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return v


def _parse_geo_from_dict(d: dict[str, Any], _depth: int = 0) -> tuple[Optional[float], Optional[float]]:
    """Best-effort lat/lon from Deye station or device payloads (field names vary by API version)."""
    if not d or _depth > 4:
        return None, None
    lat_keys = (
        "latitude",
        "lat",
        "stationLat",
        "stationLatitude",
        "geoLat",
        "locationLat",
        "latVal",
    )
    lon_keys = (
        "longitude",
        "lng",
        "lon",
        "stationLng",
        "stationLongitude",
        "geoLng",
        "locationLng",
        "lngVal",
    )
    lat: Optional[float] = None
    lon: Optional[float] = None
    for k in lat_keys:
        if k in d:
            lat = _coerce_geo_float(d.get(k))
            if lat is not None and -90.0 <= lat <= 90.0:
                break
            lat = None
    for k in lon_keys:
        if k in d:
            lon = _coerce_geo_float(d.get(k))
            if lon is not None and -180.0 <= lon <= 180.0:
                break
            lon = None
    nested = d.get("location") or d.get("geo") or d.get("position")
    if isinstance(nested, dict) and (lat is None or lon is None):
        nlat, nlon = _parse_geo_from_dict(nested, _depth + 1)
        if lat is None:
            lat = nlat
        if lon is None:
            lon = nlon
    return lat, lon


def _station_created_at_unix(st: dict[str, Any]) -> Optional[int]:
    """Plant add time from listWithDevice ``createdDate`` (unix seconds)."""
    raw = st.get("createdDate")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        n = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(n) or n <= 0:
        return None
    # Some payloads use milliseconds.
    if n > 10_000_000_000:
        n = n / 1000.0
    return int(n)


def _compose_inverter_label(pname: str, dname: str, sn: str) -> str:
    """Build list label from plant + device display names (already PIN-stripped by caller)."""
    p = (pname or "").strip()
    d = (dname or "").strip()
    s = (sn or "").strip()
    if p and d:
        return f"{p} — {d}"
    if p:
        return f"{p} — {s}" if s else p
    return d or s or "inverter"


@dataclass(frozen=True)
class _InverterListRow:
    device_sn: str
    label: str
    pin: Optional[str]
    lat: Optional[float]
    lon: Optional[float]
    station_id: Optional[str]
    # "pcs" for commercial BESS converters; fleet sums those serials instead of one representative.
    device_role: str = "inverter"
    # Unix seconds when the Deye plant was created (listWithDevice createdDate).
    created_at: Optional[int] = None


async def _list_inverter_rows() -> list[_InverterListRow]:
    """Raw inverter rows including optional PIN parsed from device name (not exposed in list API)."""
    global _inverter_rows_cache, _inverter_rows_cache_at_mono
    if not deye_configured():
        return []

    ttl = float(max(0, settings.DEYE_INVERTER_LIST_CACHE_TTL_SEC))
    now_mono = time.monotonic()
    if ttl > 0:
        async with _inverter_rows_lock:
            cached = _inverter_rows_cache
            if cached is not None and (now_mono - _inverter_rows_cache_at_mono) < ttl:
                logger.info("Deye: using cached inverter list (%s items, ttl=%ss)", len(cached), int(ttl))
                return list(cached)

    base = settings.DEYE_API_BASE_URL
    t0 = time.perf_counter()
    pages_fetched = 0
    async with httpx.AsyncClient(timeout=45.0) as client:
        token = await _ensure_token(client)
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        }

        items: list[_InverterListRow] = []
        seen: set[str] = set()
        page = 1
        # Deye Open API rejects size > 50 (e.g. msg "size max 50", code 2101006).
        page_size = 50

        logger.info("Deye: fetching inverter list (listWithDevice, page_size=%s)", page_size)

        while page <= 100:
            req_body = {
                "page": page,
                "size": page_size,
            }
            list_url = f"{base}/station/listWithDevice"
            r = await client.post(list_url, headers=headers, json=req_body)
            pages_fetched += 1
            logger.info(
                "Deye: listWithDevice HTTP status=%s page=%s url=%s",
                r.status_code,
                page,
                list_url,
            )
            if r.status_code >= 400:
                logger.warning(
                    "Deye: listWithDevice page=%s HTTP %s — %s",
                    page,
                    r.status_code,
                    (r.text or "")[:800],
                )
            r.raise_for_status()
            data = r.json()
            _log_list_with_device_round_trip(page, base, req_body, data)

            if isinstance(data, dict) and data.get("success") is False:
                msg = str(data.get("msg") or "Deye station list failed")
                logger.warning("Deye: listWithDevice success=false page=%s msg=%s", page, msg[:400])
                raise RuntimeError(msg)

            stations = _collect_station_list(data if isinstance(data, dict) else {})
            logger.info("Deye: listWithDevice page=%s parsed_station_count=%s", page, len(stations))
            if not stations:
                break

            page_inverter_count = 0
            for st in stations:
                for dev in _devices_from_station(st):
                    sn = str(dev.get("deviceSn") or dev.get("serialNumber") or "")
                    if not sn or sn in seen:
                        continue
                    seen.add(sn)
                    pname_raw = str(
                        st.get("stationName") or st.get("name") or st.get("title") or "",
                    ).strip()
                    pname_show, pin_from_plant = strip_inverter_pin_suffix(pname_raw)
                    dname_raw = str(dev.get("deviceName") or dev.get("name") or "").strip()
                    dname_show, pin_from_device = strip_inverter_pin_suffix(dname_raw)
                    pin_code = pin_from_device if pin_from_device is not None else pin_from_plant
                    label = _compose_inverter_label(pname_show, dname_show, sn)
                    st_lat, st_lon = _parse_geo_from_dict(st)
                    dev_lat, dev_lon = _parse_geo_from_dict(dev)
                    lat = dev_lat if dev_lat is not None else st_lat
                    lon = dev_lon if dev_lon is not None else st_lon
                    st_id_raw = st.get("id")
                    station_id = str(st_id_raw).strip() if st_id_raw is not None else None
                    station_id = station_id or None
                    role = "pcs" if _device_type(dev) == "PCS" else "inverter"
                    items.append(
                        _InverterListRow(
                            sn,
                            label,
                            pin_code,
                            lat,
                            lon,
                            station_id,
                            role,
                            _station_created_at_unix(st),
                        )
                    )
                    page_inverter_count += 1
            logger.info(
                "Deye: listWithDevice page=%s new_inverters_added=%s (total_so_far=%s)",
                page,
                page_inverter_count,
                len(items),
            )

            if len(stations) < page_size:
                break
            page += 1

        items.sort(key=lambda x: x.label.lower())
        elapsed = time.perf_counter() - t0
        logger.info(
            "Deye: inverter list done — %s device(s), %s page(s), %.2fs",
            len(items),
            pages_fetched,
            elapsed,
        )
        if ttl > 0:
            async with _inverter_rows_lock:
                _inverter_rows_cache = list(items)
                _inverter_rows_cache_at_mono = time.monotonic()
        return items


async def clear_inverter_list_cache() -> int:
    """Clear in-memory inverter list cache; returns number of cached rows before clear."""
    global _inverter_rows_cache, _inverter_rows_cache_at_mono
    async with _inverter_rows_lock:
        prev_count = len(_inverter_rows_cache or [])
        _inverter_rows_cache = None
        _inverter_rows_cache_at_mono = 0.0
    logger.info("Deye: inverter list cache cleared (previous_rows=%s)", prev_count)
    return prev_count


async def list_inverter_devices() -> list[dict[str, Any]]:
    """Inverters from POST /station/listWithDevice (plant list + device list, same data as cloud plant UI)."""
    rows = await _list_inverter_rows()
    return [
        {
            "deviceSn": r.device_sn,
            "label": r.label,
            "pinRequired": r.pin is not None,
            "deviceRole": r.device_role,
            "createdAt": r.created_at,
        }
        for r in rows
    ]


async def get_inverter_station_coordinates(device_sn: str) -> tuple[Optional[float], Optional[float]]:
    """Lat/lon from Deye listWithDevice (station or device). Not exposed via list_inverter_devices()."""
    sn = (device_sn or "").strip()
    if not sn:
        return None, None
    rows = await _list_inverter_rows()
    row = next((r for r in rows if r.device_sn == sn), None)
    if row is None:
        return None, None
    return row.lat, row.lon


async def assert_deye_write_pin(device_sn: str, pin: Optional[str]) -> None:
    """Require matching PIN when the inverter device name encodes one (trailing `` pin<digits>``)."""
    sn = (device_sn or "").strip()
    if not sn:
        return
    rows = await _list_inverter_rows()
    row = next((r for r in rows if r.device_sn == sn), None)
    if row is None:
        return
    assert_inverter_write_pin(pin, row.pin, row.label)


def _to_float_or_none(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


async def _station_id_for_device_sn(device_sn: str) -> Optional[str]:
    sn = (device_sn or "").strip()
    if not sn:
        return None
    rows = await _list_inverter_rows()
    row = next((r for r in rows if r.device_sn == sn), None)
    return row.station_id if row is not None else None


async def station_cluster_device_sns(device_sn: str) -> list[str]:
    """
    All inverter serials on the same Deye station (plant id from listWithDevice) as ``device_sn``.
    Single-device stations return a one-element list. Unknown serial returns ``[device_sn]``.
    """
    sn = (device_sn or "").strip()
    if not sn:
        return []
    rows = await _list_inverter_rows()
    row = next((r for r in rows if r.device_sn == sn), None)
    if row is None:
        return [sn]
    st_id = row.station_id
    if not st_id:
        return [sn]
    return sorted({r.device_sn for r in rows if r.station_id == st_id})


_DEVICE_HISTORY_KWH_FIELDS = {
    "consumption": "consumptionKwh",
    "production": "generationKwh",
    "electricitypurchasing": "importKwh",
    "gridfeedin": "exportKwh",
    "electricityselling": "exportKwh",
    "feedin": "exportKwh",
    "gridselling": "exportKwh",
    "export": "exportKwh",
}


def _device_history_item_label(item: dict[str, Any]) -> str:
    raw = str(item.get("key") or item.get("name") or "")
    return raw.strip().lower().replace("-", "").replace(" ", "")


def parse_device_history_energy_kwh(payload: Any) -> dict[str, Optional[float]]:
    """Sum Deye ``POST /device/history`` kWh counters.

    ``Production`` is PV, ``Consumption`` is load, ``ElectricityPurchasing`` is grid import,
    ``GridFeedIn`` / ``ElectricitySelling`` is grid export.
    """
    rows: list[dict[str, Any]] = []
    if isinstance(payload, dict) and isinstance(payload.get("dataList"), list):
        rows = [row for row in payload["dataList"] if isinstance(row, dict)]
    totals: dict[str, Optional[float]] = {
        "consumptionKwh": None,
        "generationKwh": None,
        "importKwh": None,
        "exportKwh": None,
    }
    for row in rows:
        items = row.get("itemList")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            field = _DEVICE_HISTORY_KWH_FIELDS.get(_device_history_item_label(item))
            value = _to_float_or_none(item.get("value"))
            if field is None or value is None:
                continue
            totals[field] = (totals[field] or 0.0) + value
    return totals


_station_history_cache: dict[tuple[str, int, str], tuple[float, dict[str, Any]]] = {}
_STATION_HISTORY_CACHE_TTL_SEC = 120.0
_measure_points_cache: dict[str, tuple[float, list[str]]] = {}
_MEASURE_POINTS_CACHE_TTL_SEC = 3600.0
# Deye /device/history (granularity=1, full day) rejects >5 measurePoints ("list too long").
_FRAME_MEASURE_POINTS_MAX = 5

# Prefer load + grid + PV channels (max 5). Many hybrids expose DCPowerPV* instead of PPV.
_FRAME_MEASURE_POINT_PREFERRED = (
    "UPSLoadPower",
    "TotalGridPower",
    "TotalDCInputPower",
    "DCPowerPV1",
    "DCPowerPV2",
    "DCPowerPV3",
    "DCPowerPV4",
    "PPV",
    "TotalSolarPower",
    "TotalConsumptionPower",
    "LoadPower",
    "TotalLoadPower",
    "PVPower",
    "GridPower",
    "GridActivePower",
    "BatteryPower",
    "SOC",
)


def _station_history_window(period: str, anchor_iso: str) -> tuple[int, str]:
    """Deye granularity and startAt/endAt for one Kyiv day, month, or year."""
    raw = (anchor_iso or "").strip()
    if period == "year":
        return 4, raw[:4]
    if period == "month":
        return 3, raw[:7]
    return 2, raw[:10]


def clear_station_history_cache_for_cluster(cluster: list[str], period: str, anchor_iso: str) -> None:
    """Drop cached Deye Cloud totals so the UI refreshes after a backfill."""
    granularity, start_at = _station_history_window(period, anchor_iso)
    if not start_at:
        return
    sns = sorted({(s or "").strip() for s in cluster if (s or "").strip()})
    if not sns:
        return
    _station_history_cache.pop((",".join(sns), granularity, start_at), None)


def _normalize_measure_point_key(name: str) -> str:
    return str(name or "").strip().upper().replace("-", "").replace("_", "").replace(" ", "")


def _filter_frame_measure_points(raw: list[str]) -> list[str]:
    """Keep a short list of power points; Deye history fails if measurePoints is huge."""
    available = [str(n).strip() for n in raw if str(n or "").strip()]
    by_norm = {_normalize_measure_point_key(n): n for n in available}
    out: list[str] = []
    seen: set[str] = set()
    for preferred in _FRAME_MEASURE_POINT_PREFERRED:
        hit = by_norm.get(_normalize_measure_point_key(preferred))
        if not hit or hit in seen:
            continue
        seen.add(hit)
        out.append(hit)
        if len(out) >= _FRAME_MEASURE_POINTS_MAX:
            return out
    if out:
        return out
    # Fallback: first N available names (still capped).
    return available[:_FRAME_MEASURE_POINTS_MAX]


async def fetch_device_measure_points(device_sn: str) -> list[str]:
    """Cached measure-point names from ``POST /device/measurePoints``."""
    sn = (device_sn or "").strip()
    if not sn:
        return []
    now = time.monotonic()
    cached = _measure_points_cache.get(sn)
    if cached is not None and now - cached[0] < _MEASURE_POINTS_CACHE_TTL_SEC:
        return list(cached[1])
    payload = await _post_deye_json(
        "/device/measurePoints",
        {"deviceSn": sn, "deviceType": "INVERTER"},
        timeout=30.0,
    )
    raw: list[str] = []
    if isinstance(payload, dict):
        mp = payload.get("measurePoints")
        if isinstance(mp, list):
            raw = [str(x) for x in mp if x is not None]
    filtered = _filter_frame_measure_points(raw)
    _measure_points_cache[sn] = (now, filtered)
    return list(filtered)


def _parse_history_frame_timestamp(raw: Any) -> Optional[datetime]:
    """Parse ``collectionTime`` from granularity=1 history rows into timezone-aware UTC."""
    unix = _collection_time_unix_sec(raw)
    if unix is not None:
        return datetime.fromtimestamp(unix, tz=timezone.utc)
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        # Deye sometimes returns "yyyy-MM-dd HH:mm:ss" (station local; treat as UTC if no offset).
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"):
            try:
                parsed = datetime.strptime(s.replace("Z", ""), fmt.replace("Z", ""))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return parsed.astimezone(timezone.utc)
            except ValueError:
                continue
        try:
            parsed = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except ValueError:
            return None
    return None


async def _history_day_frames_payload(
    sn: str,
    day: str,
    measure_points: list[str],
) -> dict[str, Any]:
    """POST /device/history granularity=1 for one day; retries with fewer points on 2101007."""
    pts = [p for p in measure_points if p][:_FRAME_MEASURE_POINTS_MAX]
    if not pts:
        raise RuntimeError("if granularity == 1，measurePoints should be passed")
    last_exc: Optional[BaseException] = None
    # Full-day frames reject more than ~5 points; shrink to essentials if needed.
    for limit in (len(pts), 3, 1):
        if limit <= 0:
            break
        body: dict[str, Any] = {
            "deviceSn": sn,
            "granularity": 1,
            "startAt": day,
            "endAt": day,
            "measurePoints": pts[:limit],
        }
        try:
            return await _post_deye_json("/device/history", body, timeout=60.0)
        except RuntimeError as exc:
            last_exc = exc
            msg = str(exc).lower()
            if "list too long" not in msg:
                raise
            logger.warning(
                "Deye day frames list too long sn=%s day=%s points=%s; retrying with fewer",
                sn,
                day,
                limit,
            )
            continue
    assert last_exc is not None
    raise last_exc


async def fetch_device_day_frames(
    device_sn: str,
    day_iso: str,
    measure_points: Optional[list[str]] = None,
) -> list[tuple[datetime, list[dict[str, Any]]]]:
    """
    Frame-level history for one calendar day (``granularity=1``).

    Returns sorted ``(collection_ts_utc, itemList)`` tuples. ``itemList`` entries are the raw
    measure-point dicts from Deye (same shape as ``/device/latest`` dataList rows).
    Pass ``measure_points`` to request registers that the power-chart filter would drop,
    such as BatteryVoltage.
    """
    sn = (device_sn or "").strip()
    day = (day_iso or "").strip()[:10]
    if not sn or len(day) < 10:
        return []
    if not deye_configured():
        return []
    if measure_points:
        measure_points = [str(p).strip() for p in measure_points if str(p or "").strip()]
    else:
        measure_points = await fetch_device_measure_points(sn)
        if not measure_points:
            # Still required by Deye for granularity=1; use hard preferred names.
            measure_points = list(_FRAME_MEASURE_POINT_PREFERRED[:3])
    payload = await _history_day_frames_payload(sn, day, measure_points)
    rows: list[dict[str, Any]] = []
    if isinstance(payload, dict) and isinstance(payload.get("dataList"), list):
        rows = [row for row in payload["dataList"] if isinstance(row, dict)]
    out: list[tuple[datetime, list[dict[str, Any]]]] = []
    for row in rows:
        # granularity=1 rows use ``time`` (unix sec string); some payloads use collectionTime.
        ts = _parse_history_frame_timestamp(row.get("collectionTime") or row.get("time"))
        if ts is None:
            continue
        items = row.get("itemList")
        if not isinstance(items, list):
            items = []
        item_dicts = [it for it in items if isinstance(it, dict)]
        out.append((ts, item_dicts))
    out.sort(key=lambda x: x[0])
    return out


async def fetch_device_day_totals(device_sn: str, day_iso: str) -> dict[str, Optional[float]]:
    """Daily kWh counters for one day (``granularity=2``)."""
    sn = (device_sn or "").strip()
    day = (day_iso or "").strip()[:10]
    empty = {
        "consumptionKwh": None,
        "generationKwh": None,
        "importKwh": None,
        "exportKwh": None,
    }
    if not sn or len(day) < 10 or not deye_configured():
        return empty
    payload = await _post_deye_json(
        "/device/history",
        {
            "deviceSn": sn,
            "granularity": 2,
            "startAt": day,
            "endAt": day,
        },
        timeout=30.0,
    )
    return parse_device_history_energy_kwh(payload)


async def fetch_device_station_history_energy(
    device_sn: str,
    period: str,
    anchor_iso: str,
) -> Optional[dict[str, Any]]:
    """kWh totals from Deye Cloud ``POST /device/history``, summed across the station cluster."""
    if not deye_configured():
        return None
    granularity, start_at = _station_history_window(period, anchor_iso)
    if not start_at:
        return None
    station_id = await _station_id_for_device_sn(device_sn)
    cluster = await station_cluster_device_sns(device_sn)
    if not cluster:
        return None
    cache_key = (",".join(cluster), granularity, start_at)
    now = time.monotonic()
    cached = _station_history_cache.get(cache_key)
    if cached is not None and now - cached[0] < _STATION_HISTORY_CACHE_TTL_SEC:
        return dict(cached[1])
    parsed: dict[str, Any] = {
        "consumptionKwh": None,
        "generationKwh": None,
        "importKwh": None,
        "exportKwh": None,
        "stationId": station_id,
        "deviceSns": cluster,
    }
    for sn in cluster:
        payload = await _post_deye_json(
            "/device/history",
            {
                "deviceSn": sn,
                "granularity": granularity,
                "startAt": start_at,
                "endAt": start_at,
            },
            timeout=30.0,
        )
        part = parse_device_history_energy_kwh(payload)
        for field in ("consumptionKwh", "generationKwh", "importKwh", "exportKwh"):
            value = part.get(field)
            if value is None:
                continue
            parsed[field] = (parsed[field] or 0.0) + value
    _station_history_cache[cache_key] = (now, parsed)
    return dict(parsed)


def _parse_soc_percent_value(raw: Any) -> Optional[float]:
    """SoC 0..100 %; Deye sometimes exposes a 0..1 fraction (e.g. 0.89 → 89 %)."""
    v = _to_float_or_none(raw)
    if v is None:
        return None
    if 0.0 < v <= 1.0:
        return v * 100.0
    if 0.0 <= v <= 100.0:
        return v
    return None


def _soc_percent_from_station_payload(payload: Any) -> Optional[float]:
    """Battery SoC from POST /station/latest JSON (plant-level; matches the Deye app overview)."""
    if not isinstance(payload, dict):
        return None
    for key in (
        "batterySoc",
        "batterySOC",
        "batSoc",
        "bmsSoc",
        "BmsSoc",
        "soc",
        "SOC",
        "batteryPercent",
        "batteryCapacitySoc",
        "remainSoc",
        "remainCapacitySoc",
    ):
        if key in payload:
            got = _parse_soc_percent_value(payload.get(key))
            if got is not None:
                return got
    return None


async def _fetch_station_latest_metrics(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    base: str,
    station_id: str,
) -> tuple[
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
]:
    """Fallback metrics for plants where device/latest lacks inverter-like registers."""
    r = await client.post(f"{base}/station/latest", headers=headers, json={"stationId": station_id})
    if r.status_code >= 400:
        logger.warning("Deye: station/latest HTTP %s stationId=%s — %s", r.status_code, station_id, (r.text or "")[:500])
        return None, None, None, None, None, None
    payload = r.json() if r.content else {}
    if isinstance(payload, dict) and payload.get("success") is False:
        logger.warning("Deye: station/latest success=false stationId=%s msg=%s", station_id, str(payload.get("msg") or "")[:300])
        return None, None, None, None, None, None
    soc_pct = _soc_percent_from_station_payload(payload)
    pv_w = _to_float_or_none(payload.get("generationPower"))
    load_w = _to_float_or_none(payload.get("consumptionPower"))
    bat_w = _to_float_or_none(payload.get("batteryPower"))
    # Prefer explicit grid power; fallback to wirePower when missing.
    grid_w = _to_float_or_none(payload.get("gridPower"))
    if grid_w is None:
        grid_w = _to_float_or_none(payload.get("wirePower"))
    freq_hz = _to_float_or_none(payload.get("gridFrequency"))
    return soc_pct, bat_w, load_w, pv_w, grid_w, freq_hz


async def _station_live_metrics_cached(
    station_id: str,
) -> tuple[
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
]:
    """(soc %, battery W, load W, pv W, grid W, freq Hz) from /station/latest, TTL ESS_POWER_CACHE_TTL_SEC."""
    sid = (station_id or "").strip()
    if not sid:
        return None, None, None, None, None, None

    async with _station_fetch_lock:
        async with _soc_lock:
            now = time.monotonic()
            st_hit = _station_live_cache.get(sid)
            if st_hit is not None:
                st_soc, st_bat, st_load, st_pv, st_grid, st_freq, sts = st_hit
                if now - sts < ESS_POWER_CACHE_TTL_SEC:
                    return st_soc, st_bat, st_load, st_pv, st_grid, st_freq

        base = settings.DEYE_API_BASE_URL.rstrip("/")
        fetch_time = time.monotonic()
        async with httpx.AsyncClient(timeout=45.0) as client:
            token = await _ensure_token(client)
            hdrs = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            }
            st_soc, st_bat, st_load, st_pv, st_grid, st_freq = await _fetch_station_latest_metrics(
                client, hdrs, base, sid
            )
        async with _soc_lock:
            _station_live_cache[sid] = (
                st_soc,
                st_bat,
                st_load,
                st_pv,
                st_grid,
                st_freq,
                fetch_time,
            )
        logger.info(
            "Deye: station/latest cached stationId=%s soc=%s batteryW=%s loadW=%s pvW=%s gridW=%s",
            sid,
            st_soc,
            st_bat,
            st_load,
            st_pv,
            st_grid,
        )
        return st_soc, st_bat, st_load, st_pv, st_grid, st_freq


def mean_cluster_soc_percent(values: list[Optional[float]]) -> Optional[float]:
    """Arithmetic mean of inverter SoC readings. Ignores missing values.

    This is the DAM-chart SoC (per-inverter ``/device/latest``, averaged across the plant).
    ``/station/latest`` ``batterySOC`` can sit several points away and is not used here.
    """
    nums: list[float] = []
    for raw in values:
        n = _to_float_or_none(raw)
        if n is None or n < 0.0 or n > 100.0:
            continue
        nums.append(n)
    if not nums:
        return None
    return sum(nums) / len(nums)


async def get_display_soc_percent_cached(device_sn: str) -> Optional[float]:
    """SoC for the UI and the 220 dynamic tariff.

    Mean of per-inverter ``/device/latest`` SoC on the plant — the same aggregation as the
    DAM chart. Plant ``batterySOC`` from ``/station/latest`` is only a fallback when every
    inverter SoC is missing (it can read ~96 while the chart is 91.7). Charge/discharge
    commands still use the single-inverter SoC from GET /soc.
    """
    sn = (device_sn or "").strip()
    if not sn or not deye_configured():
        return None
    cluster = await station_cluster_device_sns(sn)
    if not cluster:
        return None
    key = "|".join(cluster)
    now = time.monotonic()
    async with _display_soc_lock:
        hit = _display_soc_cache.get(key)
        if hit is not None and hit[0] is not None and now - hit[1] < ESS_POWER_CACHE_TTL_SEC:
            return hit[0]

    merged = await refresh_device_latest_batches(cluster)
    mean = mean_cluster_soc_percent([merged.get(member, (None,))[0] for member in cluster])
    if mean is None:
        station_id = await _station_id_for_device_sn(sn)
        if station_id:
            st_soc, *_rest = await _station_live_metrics_cached(station_id)
            if st_soc is not None:
                mean = st_soc
    async with _display_soc_lock:
        _display_soc_cache[key] = (mean, time.monotonic())
    return mean


_SOC_KEYS_EXACT = frozenset(
    {
        "SOC",
        "BMS_SOC",
        "BATTERY_SOC",
        "BAT_SOC",
        "TOTAL_SOC",
        "MASTER_SOC",
        "SLAVE_SOC",
        "UPS_SOC",
        "LI_BATTERY_SOC",
        "LITHIUM_BATTERY_SOC",
        "ENERGY_STORAGE_SOC",
        "STORAGE_SOC",
        "BATTERY_PERCENT",
        "BAT_PERCENT",
    }
)


def _soc_percent_from_device_data_entry(dev_entry: Any) -> Optional[float]:
    if not isinstance(dev_entry, dict):
        return None
    dl = dev_entry.get("dataList")
    if not isinstance(dl, list):
        return None
    for row in dl:
        if not isinstance(row, dict):
            continue
        k = _metric_key(row.get("key"))
        if k in _SOC_KEYS_EXACT:
            got = _parse_soc_percent_value(row.get("value"))
            if got is not None:
                return got
            continue
        if k.endswith("_SOC") and "GRID" not in k and "GENERATION" not in k and "GEN_" not in k:
            got = _parse_soc_percent_value(row.get("value"))
            if got is not None:
                return got
    return None


async def _fill_missing_metrics_from_station_latest(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    base: str,
    merged_fetch: dict[
        str,
        tuple[
            Optional[float],
            Optional[float],
            Optional[float],
            Optional[float],
            Optional[float],
            Optional[float],
        ],
    ],
    station_fallback_marks: Optional[set[str]] = None,
) -> None:
    """Fill missing SoC/power from /station/latest when /device/latest has gaps (one call per station).

    Important: ``/station/latest`` is plant-aggregated (totals for the whole Deye station). If the
    same plant-aggregated values are written for every cluster serial, callers that SUM across the
    cluster (snapshot persistence + ``hourly_inverter_history_for_kyiv_day_cluster`` + live UI)
    multiply the plant total by the cluster size. Therefore this function fills POWER on at most
    ONE representative serial per station — the lexicographically smallest serial in the batch
    that lacks /device/latest power — and only when no other serial in the same station has
    /device/latest power. SoC fallback is still applied to every missing serial because per-device
    SoC is meaningful (cluster aggregation averages SoC).

    ``station_fallback_marks`` (optional) is mutated to include serials that received POWER from
    the station fallback so callers can flag them in the live cache / API response.
    """
    if not merged_fetch:
        return
    rows = await _list_inverter_rows()
    sn_to_station: dict[str, str] = {
        r.device_sn: str(r.station_id).strip() for r in rows if r.station_id and str(r.station_id).strip()
    }

    # Group every batch serial (not just missing ones) by station to detect mixed
    # per-inverter / fallback states (per-inverter wins — never overlay plant totals).
    station_to_batch_sns: dict[str, list[str]] = {}
    for sn in merged_fetch.keys():
        st = sn_to_station.get(sn)
        if st:
            station_to_batch_sns.setdefault(st, []).append(sn)

    for st_id, all_sns in station_to_batch_sns.items():
        sns_missing_soc: list[str] = []
        sns_missing_power: list[str] = []
        any_device_power = False
        for sn in all_sns:
            soc, bat_w, load_w, pv_w, grid_w, _freq_hz = merged_fetch[sn]
            has_device_power = (
                bat_w is not None
                or load_w is not None
                or pv_w is not None
                or grid_w is not None
            )
            if has_device_power:
                any_device_power = True
            else:
                sns_missing_power.append(sn)
            if soc is None:
                sns_missing_soc.append(sn)

        # Skip /station/latest entirely when nothing is missing for this plant.
        need_power_fallback = bool(sns_missing_power) and not any_device_power
        if not sns_missing_soc and not need_power_fallback:
            continue

        st_soc, st_bat, st_load, st_pv, st_grid, st_freq = await _fetch_station_latest_metrics(
            client, headers, base, st_id
        )

        # SoC fallback applies to every missing serial (per-device SoC is meaningful).
        for sn in sns_missing_soc:
            old_soc, old_bat, old_load, old_pv, old_grid, old_freq = merged_fetch[sn]
            merged_fetch[sn] = (
                st_soc if old_soc is None else old_soc,
                old_bat,
                old_load,
                old_pv,
                old_grid,
                old_freq,
            )

        # Power fallback only when no serial in this station has /device/latest power, and
        # only on ONE representative serial (smallest sorted serial) so cluster sums equal
        # the plant total instead of N × plant total.
        if need_power_fallback:
            rep = min(sns_missing_power)
            old_soc, old_bat, old_load, old_pv, old_grid, old_freq = merged_fetch[rep]
            merged_fetch[rep] = (
                old_soc,
                st_bat if old_bat is None else old_bat,
                st_load if old_load is None else old_load,
                st_pv if old_pv is None else old_pv,
                st_grid if old_grid is None else old_grid,
                st_freq if old_freq is None else old_freq,
            )
            if station_fallback_marks is not None and (
                st_bat is not None
                or st_load is not None
                or st_pv is not None
                or st_grid is not None
            ):
                station_fallback_marks.add(rep)


def _row_value_to_watts(row: dict) -> Optional[float]:
    """Numeric register value as watts (handles kW unit when present)."""
    try:
        v = float(row.get("value"))
    except (TypeError, ValueError):
        return None
    unit = str(row.get("unit") or "").upper().replace(" ", "")
    if "KWH" in unit:
        return None
    if "KW" in unit:
        return v * 1000.0
    return v


def _metric_key(raw: Any) -> str:
    """Normalize Deye metric key to UPPER_SNAKE (handles camelCase e.g. TotalGridPower)."""
    s = str(raw or "").strip()
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    s = s.upper()
    s = re.sub(r"[^A-Z0-9]+", "_", s)
    return s.strip("_")


_PV_RATED_OR_META_KEY_FRAGMENTS = (
    "RATED",
    "CAPACITY",
    "NOMINAL",
    "INSTALLED",
    "NAMEPLATE",
    "DESIGN",
    "LIMIT",
    "SN",
    "VERSION",
    "CHANNELS",
    "ONLINE",
    "OPERATING",
    "SAFETY",
    "REGULATION",
    "SEQUENCE",
    "FREQUENCY",
    "FACTOR",
    "REACTIVE",
    "APPARENT",
    "DAILY",
    "CUMULATIVE",
    "PCS_",
    "PARALLEL_",
    "EXCHANGE",
    "COUPLED",
    "STS_",
    "GENERATION_PHASE",
    "GENERATOR_",
)


def _is_pv_rated_or_meta_metric_key(k: str) -> bool:
    """Exclude nameplate / plant-aggregate / non-solar keys from PV power parsing."""
    if k in ("MPPTSN", "NUMBER_OF_MPPT_CHANNELS", "POWER_FACTOR"):
        return True
    return any(frag in k for frag in _PV_RATED_OR_META_KEY_FRAGMENTS)


def _is_pv_instantaneous_power_key(k: str) -> bool:
    if _is_pv_rated_or_meta_metric_key(k):
        return False
    if k.startswith("DC_INPUT_POWER"):
        return True
    if "POWER" not in k:
        return False
    return "PV" in k or "SOLAR" in k or "MPPT" in k or k.startswith("PPV")


def _sum_dc_input_power_w(by_key: dict[str, float]) -> Optional[float]:
    """Sum per-string DC MPPT inputs (commercial 8-channel MPPT loggers)."""
    parts = [max(0.0, w) for k, w in by_key.items() if k.startswith("DC_INPUT_POWER")]
    if not parts:
        return None
    return sum(parts)


def _sum_dc_power_pv_w(by_key: dict[str, float]) -> Optional[float]:
    """Sum DCPowerPV1…N on hybrid / smart-load inverters (Deye Open API camelCase)."""
    parts = [max(0.0, w) for k, w in by_key.items() if k.startswith("DC_POWER_PV")]
    if not parts:
        return None
    return sum(parts)


def _battery_signed_watts_from_data_list(dl: Any) -> Optional[float]:
    """
    Signed battery power in watts: positive = discharging (from battery), negative = charging.
    Parsed from Deye device/latest dataList keys (firmware-dependent).
    """
    if not isinstance(dl, list):
        return None
    by_key: dict[str, float] = {}
    for row in dl:
        if not isinstance(row, dict):
            continue
        k = _metric_key(row.get("key"))
        w = _row_value_to_watts(row)
        if w is None:
            continue
        by_key[k] = w

    if "BATTERY_POWER" in by_key:
        return by_key["BATTERY_POWER"]
    if "BAT_POWER" in by_key:
        return by_key["BAT_POWER"]
    if "ESS_POWER" in by_key:
        return by_key["ESS_POWER"]
    if "BATTERY_OUTPUT_POWER" in by_key:
        return abs(by_key["BATTERY_OUTPUT_POWER"])
    if "BATTERY_INPUT_POWER" in by_key:
        return -abs(by_key["BATTERY_INPUT_POWER"])

    charge_keys = (
        "BATTERY_CHARGE_POWER",
        "BAT_CHARGE_POWER",
        "CHARGE_POWER",
        "BATTERY_CHARGING_POWER",
        "GRID_TO_BATTERY_POWER",
        "GRID_CHARGE_POWER",
    )
    discharge_keys = (
        "BATTERY_DISCHARGE_POWER",
        "BAT_DISCHARGE_POWER",
        "DISCHARGE_POWER",
        "BATTERY_DISCHARGING_POWER",
        "BATTERY_TO_GRID_POWER",
    )
    ch = next((by_key[k] for k in charge_keys if k in by_key), None)
    dch = next((by_key[k] for k in discharge_keys if k in by_key), None)
    if ch is not None or dch is not None:
        return (dch or 0.0) - (ch or 0.0)

    for k, w in by_key.items():
        if "SOC" in k or "VOLTAGE" in k:
            continue
        if "POWER" not in k or "BATTERY" not in k:
            continue
        return w
    return None


_LOAD_PLANT_AGGREGATE_OR_META_KEY_FRAGMENTS = (
    "PARALLEL_",
    "PCS_",
    "EXCHANGE",
    "REACTIVE",
    "APPARENT",
    "VOLTAGE",
    "CURRENT",
    "FREQUENCY",
    "CUMULATIVE",
    "DAILY",
    "SEQUENCE",
)


def _is_load_plant_aggregate_or_meta_key(k: str) -> bool:
    """Exclude parallel plant totals and non-power load registers."""
    if "GRID" in k:
        return True
    return any(frag in k for frag in _LOAD_PLANT_AGGREGATE_OR_META_KEY_FRAGMENTS)


def _sum_load_phase_active_power_w(by_key: dict[str, float]) -> Optional[float]:
    phases = [
        by_key[k]
        for k in (
            "LOAD_PHASE_A_ACTIVE_POWER",
            "LOAD_PHASE_B_ACTIVE_POWER",
            "LOAD_PHASE_C_ACTIVE_POWER",
        )
        if k in by_key
    ]
    if len(phases) >= 2:
        return sum(abs(x) for x in phases)
    return None


def _load_power_watts_from_data_list(dl: Any) -> Optional[float]:
    """
    Home / AC load power in watts (non-negative magnitude), from Deye dataList.
    """
    if not isinstance(dl, list):
        return None
    by_key: dict[str, float] = {}
    for row in dl:
        if not isinstance(row, dict):
            continue
        k = _metric_key(row.get("key"))
        w = _row_value_to_watts(row)
        if w is None:
            continue
        by_key[k] = w

    # Prefer UPS / output load (matches Deye flow graph) before plant-wide consumption totals.
    for ek in (
        "UPS_LOAD_POWER",
        "UPSLOAD_POWER",
        "OUTPUT_LOAD_POWER",
        "INVERTER_LOAD_POWER",
        "EPS_LOAD_POWER",
        "AC_LOAD_POWER",
        "LOAD_ACTIVE_POWER",
        "LOAD_POWER",
        "TOTAL_LOAD_ACTIVE_POWER",
        "TOTAL_LOAD_POWER",
        "TOTAL_CONSUMPTION_POWER",
        "CONSUMPTION_POWER",
        "HOME_LOAD_POWER",
        "HOUSE_LOAD_POWER",
        "LOCAL_LOAD_POWER",
        "FAMILY_LOAD_POWER",
        "SMART_LOAD_POWER",
        "PLOAD",
    ):
        if ek in by_key and not _is_load_plant_aggregate_or_meta_key(ek):
            return abs(by_key[ek])

    phase_sum = _sum_load_phase_active_power_w(by_key)
    if phase_sum is not None:
        return phase_sum

    candidates: list[float] = []
    for k, w in by_key.items():
        if _is_load_plant_aggregate_or_meta_key(k):
            continue
        if "BATTERY" in k or "PV" in k or "SOLAR" in k:
            continue
        if ("LOAD" in k or "CONSUMPTION" in k or "HOUSE" in k or "HOME" in k) and "POWER" in k:
            candidates.append(abs(w))
    if not candidates:
        return None
    if len(candidates) >= 2 and max(candidates) > 3.0 * min(candidates):
        return min(candidates)
    return max(candidates)


def _smart_load_power_watts_from_data_list(dl: Any) -> Optional[float]:
    """Smart Load port power (W); prefers SMART_LOAD_POWER, else home load registers."""
    if not isinstance(dl, list):
        return None
    by_key: dict[str, float] = {}
    for row in dl:
        if not isinstance(row, dict):
            continue
        k = _metric_key(row.get("key"))
        w = _row_value_to_watts(row)
        if w is None:
            continue
        by_key[k] = w
    for ek in ("SMART_LOAD_POWER", "SMARTLOAD_POWER", "GEN_LOAD_POWER"):
        if ek in by_key:
            return abs(by_key[ek])
    return _load_power_watts_from_data_list(dl)


def _gen_port_power_watts_from_data_list(dl: Any) -> Optional[float]:
    """Generator / Smart Load port instantaneous power (W) when reported separately."""
    if not isinstance(dl, list):
        return None
    by_key: dict[str, float] = {}
    for row in dl:
        if not isinstance(row, dict):
            continue
        k = _metric_key(row.get("key"))
        w = _row_value_to_watts(row)
        if w is None:
            continue
        by_key[k] = w
    for ek in (
        "SMART_LOAD_POWER",
        "SMARTLOAD_POWER",
        "GENERATION_POWER",
        "GEN_POWER",
        "GENERATOR_POWER",
        "GEN_OUTPUT_POWER",
    ):
        if ek in by_key:
            return abs(by_key[ek])
    for k, w in by_key.items():
        if ("GEN" in k or "GENERATOR" in k) and "POWER" in k and "GRID" not in k:
            return abs(w)
    return None


def _pv_power_watts_from_data_list(dl: Any) -> Optional[float]:
    """PV / solar production in watts (non-negative magnitude)."""
    if not isinstance(dl, list):
        return None
    by_key: dict[str, float] = {}
    for row in dl:
        if not isinstance(row, dict):
            continue
        k = _metric_key(row.get("key"))
        w = _row_value_to_watts(row)
        if w is None:
            continue
        by_key[k] = w

    # Commercial MPPT loggers (e.g. 8-string C&I): TotalSolarPower is instantaneous DC PV.
    if "TOTAL_SOLAR_POWER" in by_key:
        return max(0.0, by_key["TOTAL_SOLAR_POWER"])

    # Hybrid / smart-load inverters: TotalDCInputPower or DCPowerPV1…N (no PPV register).
    if "TOTAL_DC_INPUT_POWER" in by_key:
        return max(0.0, by_key["TOTAL_DC_INPUT_POWER"])

    dc_pv_sum = _sum_dc_power_pv_w(by_key)
    if dc_pv_sum is not None and dc_pv_sum > 0:
        return dc_pv_sum

    # Classic hybrid inverters: PPV is the authoritative total; split channels are MPPT inputs.
    ppv_total = max(0.0, by_key["PPV"]) if "PPV" in by_key else None
    pv_parts = [by_key[k] for k in ("PPV1", "PPV2", "PV1_POWER", "PV2_POWER") if k in by_key]

    if ppv_total is not None:
        return ppv_total

    if len(pv_parts) >= 2:
        return max(0.0, sum(max(0.0, x) for x in pv_parts))

    if len(pv_parts) == 1:
        return max(0.0, pv_parts[0])

    dc_sum = _sum_dc_input_power_w(by_key)
    if dc_sum is not None and dc_sum > 0:
        return dc_sum

    candidates: list[float] = []
    for ek in (
        "PV_POWER",
        "TOTAL_PV_POWER",
        "SOLAR_POWER",
        "PV_OUTPUT_POWER",
        "PV_GENERATION_POWER",
        "PV_PRODUCTION_POWER",
        "MPPT_TOTAL_POWER",
    ):
        if ek in by_key and not _is_pv_rated_or_meta_metric_key(ek):
            candidates.append(max(0.0, by_key[ek]))
    if candidates:
        return max(candidates)

    for k, w in by_key.items():
        if not _is_pv_instantaneous_power_key(k):
            continue
        candidates.append(max(0.0, w))
    if not candidates:
        return None
    if len(candidates) >= 2 and max(candidates) > 3.0 * min(candidates):
        # Rated/nameplate registers should already be excluded; when still ambiguous, trust the lower value.
        return min(candidates)
    return max(candidates)


def _grid_power_signed_watts_from_data_list(dl: Any) -> Optional[float]:
    """
    Grid power in watts (signed): positive = import from grid, negative = export to grid.
    """
    if not isinstance(dl, list):
        return None
    by_key: dict[str, float] = {}
    for row in dl:
        if not isinstance(row, dict):
            continue
        k = _metric_key(row.get("key"))
        w = _row_value_to_watts(row)
        if w is None:
            continue
        by_key[k] = w

    for ek in (
        "TOTAL_GRID_POWER",
        "GRID_TOTAL_POWER",
        "GRID_POWER",
        "GRID_ACTIVE_POWER",
        "UTILITY_POWER",
        "MAINS_POWER",
        "PGRID",
    ):
        if ek in by_key:
            return by_key[ek]

    import_keys = ("GRID_IMPORT_POWER", "GRID_BUY_POWER", "IMPORT_POWER", "GRID_CONSUMPTION_POWER")
    export_keys = ("GRID_EXPORT_POWER", "GRID_SELL_POWER", "EXPORT_POWER", "FEED_IN_POWER")
    imp = next((by_key[k] for k in import_keys if k in by_key), None)
    exp = next((by_key[k] for k in export_keys if k in by_key), None)
    if imp is not None or exp is not None:
        return (imp or 0.0) - (exp or 0.0)

    phase_keys = ("GRID_POWER_L1", "GRID_POWER_L2", "GRID_POWER_L3")
    phases = [by_key[k] for k in phase_keys if k in by_key]
    if len(phases) >= 2:
        return sum(phases)

    totals = [w for k, w in by_key.items() if k.startswith("TOTAL") and "GRID" in k and "POWER" in k]
    if totals:
        return totals[0]

    for k, w in sorted(by_key.items(), key=lambda kv: -abs(kv[1])):
        if "GRID" in k and "POWER" in k:
            return w
    return None


def _grid_frequency_hz_from_data_list(dl: Any) -> Optional[float]:
    """Grid / AC frequency in Hz from Deye dataList (keys vary by firmware)."""
    if not isinstance(dl, list):
        return None
    found: dict[str, float] = {}
    for row in dl:
        if not isinstance(row, dict):
            continue
        k = _metric_key(row.get("key"))
        if "FREQ" not in k and "FREQUENCY" not in k:
            continue
        if "BATTERY" in k or k.startswith("BAT"):
            continue
        try:
            v = float(row.get("value"))
        except (TypeError, ValueError):
            continue
        if 40.0 <= v <= 70.0:
            found[k] = v
    if not found:
        return None
    for prefer in (
        "GRID_FREQUENCY",
        "GRID_FREQ",
        "MAINS_FREQUENCY",
        "UTILITY_FREQUENCY",
        "AC_FREQUENCY",
        "AC_FREQ",
        "OUTPUT_FREQUENCY",
        "OUT_FREQUENCY",
        "OUT_FREQ",
        "EPS_FREQUENCY",
        "INVERTER_FREQUENCY",
        "PCU_FREQUENCY",
    ):
        if prefer in found:
            return found[prefer]
    return next(iter(found.values()))


def _grid_off_from_data_list(dl: Any) -> Optional[bool]:
    """True when the utility grid is absent.

    Off-grid Deye hybrids still report ~230 V on the AC output and 50 Hz there,
    while GridVoltage* falls to a few volts and GridFrequency is 0. A connected
    grid is about 200 V phase or 400 V line. Missing grid-voltage keys stay unknown.
    """
    if not isinstance(dl, list):
        return None
    voltages: list[float] = []
    for row in dl:
        if not isinstance(row, dict):
            continue
        key = _metric_key(row.get("key"))
        if "GRID" not in key or "VOLT" not in key or "CURRENT" in key:
            continue
        try:
            voltages.append(abs(float(row.get("value"))))
        except (TypeError, ValueError):
            continue
    if not voltages:
        return None
    return max(voltages) < 50.0


def _battery_voltage_v_from_data_list(dl: Any) -> Optional[float]:
    """Main battery pack voltage (V). BatteryVoltage2 is a separate, often unused, input."""
    if not isinstance(dl, list):
        return None
    for row in dl:
        if isinstance(row, dict) and _metric_key(row.get("key")) == "BATTERY_VOLTAGE":
            return _to_float_or_none(row.get("value"))
    return None


def _collection_time_unix_sec(raw: Any) -> Optional[int]:
    """Deye collectionTime is unix seconds; some payloads send milliseconds."""
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, str):
        s = raw.strip()
        if not s or not s.lstrip("-").isdigit():
            return None
        raw = int(s)
    if not isinstance(raw, (int, float)) or isinstance(raw, bool):
        return None
    if not math.isfinite(float(raw)):
        return None
    v = int(raw)
    if v > 10_000_000_000:
        v //= 1000
    if v <= 1_000_000_000:
        return None
    return v


def _device_state_int(raw: Any) -> Optional[int]:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, str):
        s = raw.strip()
        if not s or not s.lstrip("-").isdigit():
            return None
        raw = int(s)
    if not isinstance(raw, (int, float)) or isinstance(raw, bool):
        return None
    if not math.isfinite(float(raw)):
        return None
    return int(raw)


def _device_status_from_entry(dev_entry: Any) -> tuple[Optional[int], Optional[int]]:
    """(collectionTime unix seconds, deviceState). deviceState 3 means offline."""
    if not isinstance(dev_entry, dict):
        return None, None
    return _collection_time_unix_sec(dev_entry.get("collectionTime")), _device_state_int(dev_entry.get("deviceState"))


def _device_online_from_state(device_state: Optional[int]) -> Optional[bool]:
    """1 online, 2 alarm (still reporting), 3 offline. Unknown state is not treated as offline."""
    if device_state is None:
        return None
    return device_state != 3


def _parse_metrics_from_entry(
    dev_entry: Any,
) -> tuple[
    Optional[float], Optional[float], Optional[float], Optional[float], Optional[float], Optional[float]
]:
    """(soc %, battery W signed, load W, pv W, grid W signed, grid frequency Hz)."""
    soc = _soc_percent_from_device_data_entry(dev_entry)
    if not isinstance(dev_entry, dict):
        return soc, None, None, None, None, None
    dl = dev_entry.get("dataList")
    pwr = _battery_signed_watts_from_data_list(dl)
    load_w = _load_power_watts_from_data_list(dl)
    pv_w = _pv_power_watts_from_data_list(dl)
    grid_w = _grid_power_signed_watts_from_data_list(dl)
    freq_hz = _grid_frequency_hz_from_data_list(dl)
    return soc, pwr, load_w, pv_w, grid_w, freq_hz


def _resolve_batch_target_sn(entry: Any, sns: list[str], index: int) -> Optional[str]:
    sn_hint: Optional[str] = None
    if isinstance(entry, dict):
        for k in ("deviceSn", "deviceSN", "serialNumber"):
            raw = entry.get(k)
            if raw is not None:
                c = str(raw).strip()
                if c.isdigit():
                    sn_hint = c
                    break
    if sn_hint is not None and sn_hint in sns:
        return sn_hint
    if index < len(sns):
        return sns[index]
    return None


async def _post_latest_metrics_map(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    base: str,
    sns: list[str],
) -> dict[
    str,
    tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float], Optional[float]],
]:
    """POST /device/latest for up to 10 serials. Returns sn -> (soc %, bat W, load W, pv W, grid W, freq Hz)."""
    if not sns:
        return {}
    url = f"{base.rstrip('/')}/device/latest"
    empty6 = (None, None, None, None, None, None)
    out: dict[
        str,
        tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float], Optional[float]],
    ] = {sn: empty6 for sn in sns}
    r = await client.post(url, headers=headers, json={"deviceList": sns})
    if r.status_code >= 400:
        logger.warning(
            "Deye: device/latest HTTP %s batch_size=%s — %s",
            r.status_code,
            len(sns),
            (r.text or "")[:400],
        )
    r.raise_for_status()
    data = r.json()
    logger.info(
        "Deye: device/latest response batch_size=%s success=%s top_keys=%s",
        len(sns),
        data.get("success") if isinstance(data, dict) else None,
        sorted(data.keys()) if isinstance(data, dict) else [],
    )
    if not isinstance(data, dict):
        return out
    if data.get("success") is False:
        logger.warning(
            "Deye: device/latest success=false batch_size=%s msg=%s",
            len(sns),
            str(data.get("msg"))[:200],
        )
        return out
    ddl = data.get("deviceDataList")
    if not isinstance(ddl, list):
        return out
    logger.info("Deye: device/latest deviceDataList_len=%s", len(ddl))

    status_updates: dict[str, tuple[Optional[int], Optional[int]]] = {}
    off_grid_updates: dict[str, bool] = {}
    voltage_updates: dict[str, Optional[float]] = {}
    for i, entry in enumerate(ddl):
        soc, pwr, load_w, pv_w, grid_w, freq_hz = _parse_metrics_from_entry(entry)
        target = _resolve_batch_target_sn(entry, sns, i)
        if target is None or target not in out:
            continue
        ct, device_state = _device_status_from_entry(entry)
        off_grid = _grid_off_from_data_list(entry.get("dataList") if isinstance(entry, dict) else None)
        if off_grid is False:
            off_grid_updates[target] = False
        elif off_grid is True and off_grid_updates.get(target) is not False:
            off_grid_updates[target] = True
        voltage_v = _battery_voltage_v_from_data_list(entry.get("dataList") if isinstance(entry, dict) else None)
        if voltage_v is not None or target not in voltage_updates:
            voltage_updates[target] = voltage_v
        prev_status = status_updates.get(target)
        if prev_status is None:
            status_updates[target] = (ct, device_state)
        else:
            prev_ct, prev_state = prev_status
            status_updates[target] = (
                ct if ct is not None else prev_ct,
                device_state if device_state is not None else prev_state,
            )
        prev_soc, prev_pwr, prev_load, prev_pv, prev_grid, prev_freq = out[target]
        if soc is not None:
            prev_soc = soc
        if pwr is not None:
            prev_pwr = pwr
        if load_w is not None:
            prev_load = load_w
        if pv_w is not None:
            prev_pv = pv_w
        if grid_w is not None:
            prev_grid = grid_w
        if freq_hz is not None:
            prev_freq = freq_hz
        out[target] = (prev_soc, prev_pwr, prev_load, prev_pv, prev_grid, prev_freq)
    if sns:
        sample_sn = sns[0]
        sample = out.get(sample_sn)
        if sample is not None:
            _, sbat, sload, spv, sgrid, sfreq = sample
            logger.info(
                "Deye: parsed sample sn=%s batteryW=%s loadW=%s pvW=%s gridW=%s gridHz=%s",
                sample_sn,
                sbat,
                sload,
                spv,
                sgrid,
                sfreq,
            )
    if status_updates or off_grid_updates or voltage_updates:
        async with _soc_lock:
            _live_battery_voltage_cache.update(voltage_updates)
            for sn, (ct, device_state) in status_updates.items():
                prev_ct, prev_state = _live_status_cache.get(sn, (None, None))
                _live_status_cache[sn] = (
                    ct if ct is not None else prev_ct,
                    device_state if device_state is not None else prev_state,
                )
            for sn, off_grid in off_grid_updates.items():
                _live_off_grid_cache[sn] = off_grid
    return out


async def get_soc_map_cached(device_sns: list[str]) -> dict[str, Optional[float]]:
    """
    Map device serial -> SoC % using in-memory TTL cache (SOC_CACHE_TTL_SEC).
    Batches POST /device/latest in chunks of up to 10.
    """
    if not deye_configured():
        return {}

    unique: list[str] = []
    seen: set[str] = set()
    for s in device_sns:
        sn = str(s or "").strip()
        if not sn.isdigit() or sn in seen:
            continue
        seen.add(sn)
        unique.append(sn)
    if not unique:
        return {}

    now = time.monotonic()
    result: dict[str, Optional[float]] = {}
    to_fetch: list[str] = []

    async with _soc_lock:
        now = time.monotonic()
        for sn in unique:
            hit = _soc_cache.get(sn)
            if hit is not None:
                val, ts = hit
                if now - ts < SOC_CACHE_TTL_SEC:
                    result[sn] = val
                    continue
            to_fetch.append(sn)

    merged_fetch: dict[
        str,
        tuple[
            Optional[float],
            Optional[float],
            Optional[float],
            Optional[float],
            Optional[float],
            Optional[float],
        ],
    ] = {}
    fallback_marks: set[str] = set()
    if to_fetch:
        base = settings.DEYE_API_BASE_URL.rstrip("/")
        async with httpx.AsyncClient(timeout=45.0) as client:
            token = await _ensure_token(client)
            hdrs = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            }
            for off in range(0, len(to_fetch), 10):
                chunk = to_fetch[off : off + 10]
                part = await _post_latest_metrics_map(client, hdrs, base, chunk)
                merged_fetch.update(part)
            await _fill_missing_metrics_from_station_latest(
                client, hdrs, base, merged_fetch, fallback_marks
            )

        fetch_time = time.monotonic()
        async with _soc_lock:
            for sn, (soc, pwr, load_w, pv_w, grid_w, freq_hz) in merged_fetch.items():
                _soc_cache[sn] = (soc, fetch_time)
                obat: Optional[float] = None
                oload: Optional[float] = None
                opv: Optional[float] = None
                ogrid: Optional[float] = None
                ofreq: Optional[float] = None
                prev_live = _live_cache.get(sn)
                if prev_live is not None:
                    obat, oload, opv, ogrid, ofreq, _ = prev_live
                nbat = pwr if pwr is not None else obat
                nload = load_w if load_w is not None else oload
                npv = pv_w if pv_w is not None else opv
                ngrid = grid_w if grid_w is not None else ogrid
                nfreq = freq_hz if freq_hz is not None else ofreq
                _live_cache[sn] = (nbat, nload, npv, ngrid, nfreq, fetch_time)
                if sn in fallback_marks:
                    _live_from_station_fallback[sn] = True
                elif pwr is not None or load_w is not None or pv_w is not None or grid_w is not None:
                    # Fresh /device/latest power overrides any stale fallback flag.
                    _live_from_station_fallback.pop(sn, None)

    for sn in unique:
        if sn in result:
            continue
        result[sn] = merged_fetch[sn][0] if sn in merged_fetch else None

    return result


def _normalize_digit_serials(device_sns: list[str]) -> list[str]:
    unique: list[str] = []
    seen: set[str] = set()
    for s in device_sns:
        sn = str(s or "").strip()
        if not sn.isdigit() or sn in seen:
            continue
        seen.add(sn)
        unique.append(sn)
    return unique


async def refresh_device_latest_batches(
    device_sns: list[str],
) -> dict[
    str,
    tuple[
        Optional[float],
        Optional[float],
        Optional[float],
        Optional[float],
        Optional[float],
        Optional[float],
    ],
]:
    """
    Always POST /device/latest in batches of up to 10; refresh _soc_cache and _live_cache.
    Returns sn -> (soc %, battery W, load W, pv W, grid W signed, grid frequency Hz).
    """
    unique = _normalize_digit_serials(device_sns)
    if not unique:
        return {}

    merged_fetch: dict[
        str,
        tuple[
            Optional[float],
            Optional[float],
            Optional[float],
            Optional[float],
            Optional[float],
            Optional[float],
        ],
    ] = {}
    base = settings.DEYE_API_BASE_URL.rstrip("/")
    fallback_marks: set[str] = set()
    async with httpx.AsyncClient(timeout=45.0) as client:
        token = await _ensure_token(client)
        hdrs = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        }
        for off in range(0, len(unique), 10):
            chunk = unique[off : off + 10]
            part = await _post_latest_metrics_map(client, hdrs, base, chunk)
            merged_fetch.update(part)
        await _fill_missing_metrics_from_station_latest(
            client, hdrs, base, merged_fetch, fallback_marks
        )

    fetch_time = time.monotonic()
    async with _soc_lock:
        for sn, (soc, pwr, load_w, pv_w, grid_w, freq_hz) in merged_fetch.items():
            _soc_cache[sn] = (soc, fetch_time)
            obat: Optional[float] = None
            oload: Optional[float] = None
            opv: Optional[float] = None
            ogrid: Optional[float] = None
            ofreq: Optional[float] = None
            prev_live = _live_cache.get(sn)
            if prev_live is not None:
                obat, oload, opv, ogrid, ofreq, _ = prev_live
            nbat = pwr if pwr is not None else obat
            nload = load_w if load_w is not None else oload
            npv = pv_w if pv_w is not None else opv
            ngrid = grid_w if grid_w is not None else ogrid
            nfreq = freq_hz if freq_hz is not None else ofreq
            _live_cache[sn] = (nbat, nload, npv, ngrid, nfreq, fetch_time)
            if sn in fallback_marks:
                _live_from_station_fallback[sn] = True
            elif pwr is not None or load_w is not None or pv_w is not None or grid_w is not None:
                # Fresh /device/latest power overrides any stale fallback flag.
                _live_from_station_fallback.pop(sn, None)

    empty = (None, None, None, None, None, None)
    return {sn: merged_fetch.get(sn, empty) for sn in unique}


async def fetch_soc_map_refresh(device_sns: list[str]) -> dict[str, Optional[float]]:
    """
    Always calls Deye POST /device/latest (batched); updates _soc_cache and _live_cache.
    Use for DB snapshots so samples are not stuck behind SOC_CACHE_TTL_SEC.
    """
    if not deye_configured():
        return {}
    unique = _normalize_digit_serials(device_sns)
    if not unique:
        return {}
    merged = await refresh_device_latest_batches(unique)
    return {sn: merged[sn][0] for sn in unique}


async def get_live_metrics_cached(
    device_sn: str,
) -> tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float]]:
    """
    Latest (battery W signed, load W, pv W, grid W signed, grid frequency Hz) for one inverter.
    TTL ESS_POWER_CACHE_TTL_SEC. Same Deye call fills both.
    """
    bat, load_w, pv_w, grid_w, freq_hz, _station_id, _from_fallback = (
        await get_live_metrics_with_source_cached(device_sn)
    )
    return bat, load_w, pv_w, grid_w, freq_hz


async def get_live_metrics_with_source_cached(
    device_sn: str,
) -> tuple[
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[str],
    bool,
]:
    """
    Latest live metrics for one inverter plus source info for cluster aggregation.

    Returns (battery W signed, load W, pv W, grid W signed, grid frequency Hz, station_id,
    from_station_fallback). When ``from_station_fallback`` is True the returned power values
    come from /station/latest (plant aggregate, not per-inverter). UI cluster aggregation must
    dedupe such rows by ``station_id`` to avoid multiplying plant totals by the cluster size.
    """
    sn = (device_sn or "").strip()
    if not sn or not deye_configured():
        return None, None, None, None, None, None, False

    station_id = await _station_id_for_device_sn(sn)

    async with _soc_lock:
        now = time.monotonic()
        hit = _live_cache.get(sn)
        if hit is not None:
            bat, load_w, pv_w, grid_w, freq_hz, ts = hit
            has_any_live = bat is not None or load_w is not None or pv_w is not None or grid_w is not None
            # Do not keep returning cached all-null snapshots: try fresh /device/latest + /station/latest fallback.
            if (now - ts < ESS_POWER_CACHE_TTL_SEC) and has_any_live:
                fbat, fload, fpv, fgrid, ffreq = _finalize_live_metrics_for_sn(
                    sn, bat, load_w, pv_w, grid_w, freq_hz
                )
                return (
                    fbat,
                    fload,
                    fpv,
                    fgrid,
                    ffreq,
                    station_id,
                    bool(_live_from_station_fallback.get(sn, False)),
                )

    base = settings.DEYE_API_BASE_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=45.0) as client:
        token = await _ensure_token(client)
        hdrs = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        }
        merged = await _post_latest_metrics_map(client, hdrs, base, [sn])

    fetch_time = time.monotonic()
    soc, pwr, load_w, pv_w, grid_w, freq_hz = merged.get(sn, (None, None, None, None, None, None))
    from_station_fallback = False
    need_power = pwr is None and load_w is None and pv_w is None and grid_w is None
    need_soc = soc is None
    # FEED_IN_LIMIT-only plants: /device/latest may omit power and/or SoC; /station/latest has plant totals.
    if station_id and (need_power or need_soc):
        async with _soc_lock:
            now = time.monotonic()
            st_hit = _station_live_cache.get(station_id)
            if st_hit is not None:
                st_soc, st_bat, st_load, st_pv, st_grid, st_freq, sts = st_hit
                if now - sts < ESS_POWER_CACHE_TTL_SEC:
                    if need_power:
                        pwr, load_w, pv_w, grid_w, freq_hz = st_bat, st_load, st_pv, st_grid, st_freq
                        if (
                            st_bat is not None
                            or st_load is not None
                            or st_pv is not None
                            or st_grid is not None
                        ):
                            from_station_fallback = True
                    if need_soc and st_soc is not None:
                        soc = st_soc
        need_power = pwr is None and load_w is None and pv_w is None and grid_w is None
        need_soc = soc is None
        if need_power or need_soc:
            async with httpx.AsyncClient(timeout=45.0) as client:
                token = await _ensure_token(client)
                hdrs = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {token}",
                }
                st_soc, st_bat, st_load, st_pv, st_grid, st_freq = await _fetch_station_latest_metrics(
                    client, hdrs, base, station_id
                )
            async with _soc_lock:
                _station_live_cache[station_id] = (
                    st_soc,
                    st_bat,
                    st_load,
                    st_pv,
                    st_grid,
                    st_freq,
                    fetch_time,
                )
            if need_power:
                pwr, load_w, pv_w, grid_w, freq_hz = st_bat, st_load, st_pv, st_grid, st_freq
                if (
                    st_bat is not None
                    or st_load is not None
                    or st_pv is not None
                    or st_grid is not None
                ):
                    from_station_fallback = True
            if need_soc and st_soc is not None:
                soc = st_soc

    async with _soc_lock:
        _soc_cache[sn] = (soc, fetch_time)
        obat: Optional[float] = None
        oload: Optional[float] = None
        opv: Optional[float] = None
        ogrid: Optional[float] = None
        ofreq: Optional[float] = None
        prev_live = _live_cache.get(sn)
        if prev_live is not None:
            obat, oload, opv, ogrid, ofreq, _ = prev_live
        nbat = pwr if pwr is not None else obat
        nload = load_w if load_w is not None else oload
        npv = pv_w if pv_w is not None else opv
        ngrid = grid_w if grid_w is not None else ogrid
        nfreq = freq_hz if freq_hz is not None else ofreq
        _live_cache[sn] = (nbat, nload, npv, ngrid, nfreq, fetch_time)
        if from_station_fallback:
            _live_from_station_fallback[sn] = True
        elif pwr is not None or load_w is not None or pv_w is not None or grid_w is not None:
            _live_from_station_fallback.pop(sn, None)
    fbat, fload, fpv, fgrid, ffreq = _finalize_live_metrics_for_sn(sn, nbat, nload, npv, ngrid, nfreq)
    logger.info(
        "Deye: live metrics sn=%s batteryW=%s loadW=%s pvW=%s gridW=%s gridHz=%s stationFallback=%s",
        sn,
        fbat,
        fload,
        fpv,
        fgrid,
        ffreq,
        from_station_fallback,
    )
    return (
        fbat,
        fload,
        fpv,
        fgrid,
        ffreq,
        station_id,
        bool(_live_from_station_fallback.get(sn, False)),
    )


async def get_device_live_status(device_sn: str) -> tuple[Optional[int], Optional[bool]]:
    """
    Latest (collectionTime unix seconds, online) captured from POST /device/latest.

    Call after ``get_live_metrics_with_source_cached`` so a cache miss has already refreshed status.
    ``online`` is False only when Deye ``deviceState`` is 3 (offline).
    """
    sn = (device_sn or "").strip()
    if not sn:
        return None, None
    async with _soc_lock:
        hit = _live_status_cache.get(sn)
    if hit is None:
        return None, None
    collection_sec, device_state = hit
    return collection_sec, _device_online_from_state(device_state)


async def get_device_off_grid(device_sn: str) -> Optional[bool]:
    """True when the latest /device/latest sample shows the utility grid is down."""
    sn = (device_sn or "").strip()
    if not sn:
        return None
    async with _soc_lock:
        return _live_off_grid_cache.get(sn)


async def get_device_battery_voltage_v(device_sn: str) -> Optional[float]:
    """Battery voltage from the latest sample. Call after ``get_live_metrics_with_source_cached``."""
    async with _soc_lock:
        return _live_battery_voltage_cache.get((device_sn or "").strip())


async def get_battery_power_w_cached(device_sn: str) -> Optional[float]:
    """Battery W only; same cache as get_live_metrics_cached."""
    b, _, _, _, _ = await get_live_metrics_cached(device_sn)
    return b


async def fetch_device_soc_percent(device_sn: str) -> Optional[float]:
    """Single-serial SoC; uses the same TTL cache as get_soc_map_cached."""
    sn = (device_sn or "").strip()
    if not sn:
        return None
    m = await get_soc_map_cached([sn])
    return m.get(sn)


# Week + 6 TOU slots — same shape as Deye sample scripts (dynamic_control_*.py).
_TOU_DAYS: list[str] = [
    "SUNDAY",
    "MONDAY",
    "TUESDAY",
    "WEDNESDAY",
    "THURSDAY",
    "FRIDAY",
    "SATURDAY",
]
_TOU_TIMES: tuple[str, ...] = ("02:30", "06:30", "20:30", "21:30", "22:30", "23:30")

# Minimum TOU SoC % when restoring ZERO_EXPORT_TO_CT after discharge / when SoC read is missing.
_ZERO_EXPORT_CT_DEFAULT_TOU_SOC_PCT = 5.0


def _tou_setting_items(soc: float, power: int, *, enable_sell: bool = False) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for t in _TOU_TIMES:
        item: dict[str, Any] = {
            "enableGeneration": not enable_sell,
            "enableGridCharge": not enable_sell,
            "power": int(power),
            "soc": float(soc),
            "time": t,
        }
        # Grid/gen charge (register value 3) hides Sell on the time-of-use screen.
        if enable_sell:
            item["enableSell"] = True
        items.append(item)
    return items


def _body_selling_first(
    device_sn: str,
    tou_soc: float,
    rated_power: int,
    *,
    solar_sell_action: str = "on",
) -> dict[str, Any]:
    """SELLING_FIRST TOU template. Does not include ``maxSolarPower`` (PV ceiling stays on the inverter)."""
    rp = int(rated_power)
    return {
        "deviceSn": device_sn,
        "maxSellPower": rp,
        "solarSellAction": solar_sell_action,
        "touAction": "on",
        "touDays": list(_TOU_DAYS),
        "workMode": "SELLING_FIRST",
        "timeUseSettingItems": _tou_setting_items(tou_soc, rp, enable_sell=True),
    }


def _body_zero_export_target_soc(
    device_sn: str,
    tou_soc: float,
    rated_power: int,
    *,
    solar_sell_action: str = "on",
) -> dict[str, Any]:
    """ZERO_EXPORT_TO_CT with a uniform TOU SoC target (used to bias battery toward a higher SoC).

    ``maxSellPower`` is set to ``rated_power`` so a prior SELLING_FIRST session (e.g. EV-port export
    capped at job powerWt) does not leave grid sell capped at 500 W after restore.
    ``maxSolarPower`` is omitted: dynamicControl must not change the inverter PV ceiling.
    """
    power = int(rated_power)
    return {
        "deviceSn": device_sn,
        "maxSellPower": power,
        "solarSellAction": solar_sell_action,
        "touAction": "on",
        "touDays": list(_TOU_DAYS),
        "workMode": "ZERO_EXPORT_TO_CT",
        "timeUseSettingItems": _tou_setting_items(float(tou_soc), power),
    }


async def _post_strategy_dynamic_control(body: dict[str, Any]) -> None:
    """
    POST /strategy/dynamicControl — overwrites device TOU / work mode per Deye cloud semantics.
    See official samples: clientcode/strategy/dynamic_control_*.py

    ``maxSolarPower`` is always dropped. Sending it overwrites the inverter PV ceiling
    (the 10 kW template capped an 80 kW plant).
    """
    if not deye_configured():
        raise RuntimeError("Deye API credentials not configured")
    payload = {k: v for k, v in body.items() if k != "maxSolarPower"}
    base = settings.DEYE_API_BASE_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=90.0) as client:
        token = await _ensure_token(client)
        r = await client.post(
            f"{base}/strategy/dynamicControl",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
            json=payload,
        )
        snippet = (r.text or "")[:900]
        if r.status_code >= 400:
            logger.warning("Deye: dynamicControl HTTP %s — %s", r.status_code, snippet)
            r.raise_for_status()
        try:
            data = r.json()
        except Exception:
            return
        if isinstance(data, dict) and data.get("success") is False:
            msg = str(data.get("msg") or data.get("message") or "dynamicControl failed")
            logger.warning("Deye: dynamicControl success=false msg=%s raw=%s", msg[:300], snippet)
            raise RuntimeError(msg)


def _clamp_sell_power_w(p: int) -> int:
    """Same bounds as DEYE_DYNAMIC_CONTROL_RATED_POWER_W (settings._env_int 500..200_000)."""
    return max(500, min(200_000, int(p)))


async def strategy_power_w(device_sn: str) -> int:
    """Watts for maxSellPower and each time-of-use slot.

    The 10 kW env default capped an 80 kW inverter. Prefer the discharge limit
    the user stored, then the nameplate, and only then the template.
    """
    sn = (device_sn or "").strip()
    view: dict[str, Any] = {}
    if sn and deye_configured():
        try:
            from app.deye_manual_limits import read_manual_power_limits

            loaded = await read_manual_power_limits(sn)
            if isinstance(loaded, dict):
                view = loaded
        except Exception:
            logger.info("Deye strategy power: limits unavailable sn=%s", sn)
    for key in ("maxDischargePowerW", "ratedPowerW"):
        raw = view.get(key)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and int(raw) >= 500:
            return _clamp_sell_power_w(int(raw))
    return _clamp_sell_power_w(settings.DEYE_DYNAMIC_CONTROL_RATED_POWER_W)


async def apply_selling_first_max_power_w(
    device_sn: str,
    max_power_w: int,
    tou_soc: float,
) -> None:
    """
    SELLING_FIRST with max sell power set to ``max_power_w`` (e.g. EV station job powerWt).
    Does not send ``maxSolarPower``.
    ``tou_soc`` should be low enough to allow discharge during the session (see Deye TOU template).

    Solar sell stays off (``solarSellAction`` ``off``) so EV-port automation does not enable PV export
    sell on sites configured for zero-export / Solar Sell disabled in the inverter app.
    """
    await assert_inverter_owned(device_sn)
    sn = device_sn.strip()
    rp = _clamp_sell_power_w(max_power_w)
    await _post_strategy_dynamic_control(
        _body_selling_first(sn, float(tou_soc), rp, solar_sell_action="off")
    )


async def restore_zero_export_ct_current_soc(device_sn: str) -> None:
    """
    ZERO_EXPORT_TO_CT with TOU SoC = max(5%, current SoC) — power from the discharge limit.

    Used after EV-port SELLING_FIRST; resets maxSellPower to rated so grid sell is not left capped at
    the last EV job powerWt (minimum 500 W). Does not send maxSolarPower. Keeps solar sell off to match
    pre-session zero-export / Solar Sell disabled.
    """
    await assert_inverter_owned(device_sn)
    sn = device_sn.strip()
    rated = await strategy_power_w(sn)
    soc_map = await fetch_soc_map_refresh([sn])
    soc = soc_map.get(sn)
    if soc is None:
        tou_soc = _ZERO_EXPORT_CT_DEFAULT_TOU_SOC_PCT
    else:
        tou_soc = max(_ZERO_EXPORT_CT_DEFAULT_TOU_SOC_PCT, round(float(soc), 2))
    await _post_strategy_dynamic_control(
        _body_zero_export_target_soc(sn, tou_soc, rated, solar_sell_action="off")
    )


async def apply_self_consumption_zero_export_ct(
    device_sn: str,
    *,
    tou_soc_floor_pct: Optional[float] = None,
) -> None:
    """ZERO_EXPORT_TO_CT for self-consumption: bias battery toward a minimum SoC.

    When ``tou_soc_floor_pct`` is set (user's "till SoC X%" from peak pref row), TOU SoC is
    ``max(5%, floor)``. When omitted, uses 5% only (legacy / callers without a floor).

    Used when self-consumption mode is enabled and after peak export completes in self-consumption mode.
    """
    sn = (device_sn or "").strip()
    rated = await strategy_power_w(sn)
    if tou_soc_floor_pct is None:
        tou_soc = _ZERO_EXPORT_CT_DEFAULT_TOU_SOC_PCT
    else:
        tou_soc = max(
            _ZERO_EXPORT_CT_DEFAULT_TOU_SOC_PCT,
            round(float(tou_soc_floor_pct), 2),
        )
    await _post_strategy_dynamic_control(
        _body_zero_export_target_soc(sn, tou_soc, rated, solar_sell_action="off")
    )


async def assert_inverter_owned(device_sn: str) -> None:
    sn = (device_sn or "").strip()
    items = await list_inverter_devices()
    allowed = {str(it.get("deviceSn") or "").strip() for it in items if it.get("deviceSn")}
    if sn in allowed:
        return
    cluster = await station_cluster_device_sns(sn)
    if any(c in allowed for c in cluster):
        return
    raise ValueError(f"Inverter serial not in this account: {sn}")


_DISCHARGE_SOC_DELTA_MIN = 1.0
_DISCHARGE_SOC_DELTA_MAX = 100.0


async def _discharge_soc_delta_poll_loop_and_restore(
    sn: str,
    soc0_f: float,
    target: float,
    poll: float,
    timeout: float,
    rated: int,
    *,
    self_consumption: bool = False,
) -> tuple[bool, float, Optional[str], datetime]:
    """Poll until SoC at target; then restore ZERO_EXPORT_TO_CT.

    Restore TOU SoC:
    - Always max(5%, discharge target) — keeps the selected floor (for example, 20%).

    Restore keeps solar sell off (same as EV-port export) for zero-export / Solar Sell disabled sites.
    """
    hit_target = False
    last_soc: float = float(soc0_f)
    restore_error: Optional[str] = None
    export_ended_at = datetime.now(timezone.utc)
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            await asyncio.sleep(poll)
            refreshed = await fetch_soc_map_refresh([sn])
            cur = refreshed.get(sn)
            if cur is not None:
                last_soc = float(cur)
                if last_soc <= target + 0.08:
                    hit_target = True
                    break
    except Exception:
        logger.exception("Deye: discharge sequence failed before restore sn=%s", sn)
        raise
    finally:
        try:
            tou_soc_rest = max(_ZERO_EXPORT_CT_DEFAULT_TOU_SOC_PCT, round(float(target), 2))
            await _post_strategy_dynamic_control(
                _body_zero_export_target_soc(sn, tou_soc_rest, rated, solar_sell_action="on")
            )
        except Exception as exc:
            restore_error = str(exc)
            logger.exception("Deye: ZERO_EXPORT_TO_CT restore failed sn=%s", sn)
        finally:
            export_ended_at = datetime.now(timezone.utc)

    return hit_target, last_soc, restore_error, export_ended_at


async def discharge_soc_delta_then_zero_export_ct(
    device_sn: str,
    soc_delta_pct: float,
    *,
    return_after_start: bool = False,
    on_export_session_complete: Optional[Callable[[dict[str, Any]], Awaitable[None]]] = None,
    self_consumption: bool = False,
) -> dict[str, Any]:
    """
    1) Set workMode SELLING_FIRST via dynamicControl (discharge-friendly TOU template).
    2) Poll SoC until it drops by soc_delta_pct points or timeout.
    3) Set ZERO_EXPORT_TO_CT.
       - TOU SoC = max(5%, discharge target) — holds battery at the selected level.

    soc_delta_pct: 1..100 (percentage points of SoC to shed; use ~100% of current SoC for full discharge).

    When return_after_start is True, step 1 is awaited and the HTTP handler can return
    immediately; steps 2–3 continue in a background task (for UI loaders).

    ``on_export_session_complete`` receives the same shape as the sync return payload (including
    ``exportSession`` with ``endedAt``) after the session finishes; errors are logged, not raised.

    Warning: replaces the device's TOU schedule with the template (Deye API limitation).

    Solar sell is turned on for this sequence. Leaving it off drops System Work Mode
    Selling First on the inverter, so the battery only covers the house load.
    """
    delta = float(soc_delta_pct)
    if delta < _DISCHARGE_SOC_DELTA_MIN or delta > _DISCHARGE_SOC_DELTA_MAX:
        raise ValueError(
            f"soc_delta_pct must be between {_DISCHARGE_SOC_DELTA_MIN} and {_DISCHARGE_SOC_DELTA_MAX}"
        )

    await assert_inverter_owned(device_sn)
    sn = device_sn.strip()
    rated = await strategy_power_w(sn)
    soc_map = await fetch_soc_map_refresh([sn])
    soc0 = soc_map.get(sn)
    if soc0 is None:
        raise ValueError("SOC not available from device — cannot run discharge sequence")
    soc0_f = float(soc0)
    if soc0_f < delta:
        raise ValueError(
            f"SOC below {delta:.0f}% — cannot target a {delta:.0f} percentage-point discharge"
        )

    target = max(0.0, soc0_f - delta)
    poll = max(5, settings.DEYE_DISCHARGE_SOC_POLL_SEC)
    timeout = max(60, settings.DEYE_DISCHARGE_SOC_TIMEOUT_SEC)
    # TOU soc floor = desired SoC after discharge target (Deye samples use low soc to allow discharge)
    tou_soc_discharge = round(target, 2)

    selling = _body_selling_first(sn, tou_soc_discharge, rated, solar_sell_action="on")
    await _post_strategy_dynamic_control(selling)
    # dynamicControl drops enableSell. /order/sys/tou/update is what sets Sell on each slot.
    from app.deye_manual_limits import _post_order

    await _post_order(
        "/order/sys/tou/update",
        {"deviceSn": sn, "timeUseSettingItems": selling["timeUseSettingItems"]},
    )
    export_started_at = datetime.now(timezone.utc)

    if return_after_start:

        async def _bg_discharge() -> None:
            try:
                hit_target, last_soc, restore_error, export_ended_at = await _discharge_soc_delta_poll_loop_and_restore(
                    sn, soc0_f, target, poll, timeout, rated, self_consumption=self_consumption
                )
                completion: dict[str, Any] = {
                    "deviceSn": sn,
                    "socDeltaPercent": round(delta, 2),
                    "startSoc": soc0_f,
                    "targetSoc": float(target),
                    "lastSoc": last_soc,
                    "hitTarget": hit_target,
                    "workModeRestored": "ZERO_EXPORT_TO_CT" if not restore_error else None,
                    "respondAfterStart": False,
                    "exportSession": {
                        "startedAt": export_started_at.isoformat(),
                        "endedAt": export_ended_at.isoformat(),
                        "hitTarget": hit_target,
                        "pending": False,
                    },
                }
                if on_export_session_complete:
                    try:
                        await on_export_session_complete(completion)
                    except Exception:
                        logger.exception("Deye: on_export_session_complete failed sn=%s", sn)
                if restore_error:
                    logger.error(
                        "Deye: background discharge finished with restore error sn=%s err=%s",
                        sn,
                        restore_error,
                    )
            except Exception:
                logger.exception("Deye: background discharge task failed sn=%s", sn)

        asyncio.create_task(_bg_discharge())
        return {
            "deviceSn": sn,
            "socDeltaPercent": round(delta, 2),
            "startSoc": soc0_f,
            "targetSoc": float(target),
            "lastSoc": soc0_f,
            "hitTarget": False,
            "workModeRestored": None,
            "respondAfterStart": True,
            "exportSession": {
                "startedAt": export_started_at.isoformat(),
                "endedAt": None,
                "hitTarget": False,
                "pending": True,
            },
        }

    hit_target, last_soc, restore_error, export_ended_at = await _discharge_soc_delta_poll_loop_and_restore(
        sn, soc0_f, target, poll, timeout, rated, self_consumption=self_consumption
    )

    if restore_error:
        raise RuntimeError(f"Failed to restore ZERO_EXPORT_TO_CT: {restore_error}")

    result: dict[str, Any] = {
        "deviceSn": sn,
        "socDeltaPercent": round(delta, 2),
        "startSoc": soc0_f,
        "targetSoc": float(target),
        "lastSoc": last_soc,
        "hitTarget": hit_target,
        "workModeRestored": "ZERO_EXPORT_TO_CT",
        "respondAfterStart": False,
        "exportSession": {
            "startedAt": export_started_at.isoformat(),
            "endedAt": export_ended_at.isoformat(),
            "hitTarget": hit_target,
            "pending": False,
        },
    }
    if on_export_session_complete:
        try:
            await on_export_session_complete(result)
        except Exception:
            logger.exception("Deye: on_export_session_complete failed sn=%s", sn)
    return result


async def discharge_two_percent_then_zero_export_ct(device_sn: str) -> dict[str, Any]:
    """Backward-compatible name: fixed 2 percentage-point drop."""
    return await discharge_soc_delta_then_zero_export_ct(device_sn, 2.0)


# Percentage points to add: 5–100 in steps of 5, plus 2.
CHARGE_SOC_DELTA_PCT_ALLOWED: tuple[int, ...] = tuple(sorted({*range(5, 101, 5), 2}))


async def _charge_soc_delta_poll_loop_and_restore(
    sn: str,
    soc0_f: float,
    target: float,
    poll: float,
    timeout: float,
    rated: int,
    *,
    deadline: Optional[datetime] = None,
) -> tuple[bool, float, Optional[str]]:
    """Poll until SoC reaches charge target; then set ZERO_EXPORT_TO_CT TOU SoC to that target (no min-TOU clamp).

    Restore keeps solar sell off (same as EV / discharge export) for zero-export / Solar Sell disabled sites.

    Optional ``deadline`` (timezone-aware) stops polling when wall clock reaches that instant (e.g. Kyiv 07:00).
    """
    hit_target = False
    last_soc: float = float(soc0_f)
    restore_error: Optional[str] = None
    deadline_utc = deadline.astimezone(timezone.utc) if deadline is not None else None
    try:
        mono_deadline = time.monotonic() + timeout
        if deadline_utc is not None:
            wall_secs = (deadline_utc - datetime.now(timezone.utc)).total_seconds()
            if wall_secs <= 0:
                mono_deadline = time.monotonic()
            else:
                mono_deadline = min(mono_deadline, time.monotonic() + wall_secs)
        while time.monotonic() < mono_deadline:
            await asyncio.sleep(poll)
            refreshed = await fetch_soc_map_refresh([sn])
            cur = refreshed.get(sn)
            if cur is not None:
                last_soc = float(cur)
                if last_soc >= target - 0.08:
                    hit_target = True
                    break
    except Exception:
        logger.exception("Deye: charge sequence failed before restore sn=%s", sn)
        raise
    finally:
        try:
            tou_soc_rest = round(float(target), 2)
            await _post_strategy_dynamic_control(
                _body_zero_export_target_soc(sn, tou_soc_rest, rated, solar_sell_action="off")
            )
        except Exception as exc:
            restore_error = str(exc)
            logger.exception("Deye: ZERO_EXPORT_TO_CT restore failed after charge sn=%s", sn)

    return hit_target, last_soc, restore_error


async def charge_soc_delta_then_zero_export_ct(
    device_sn: str,
    soc_delta_pct: float,
    *,
    return_after_start: bool = False,
    deadline: Optional[datetime] = None,
) -> dict[str, Any]:
    """
    1) Set ZERO_EXPORT_TO_CT with a high TOU SoC target (current SoC + delta, capped at 100).
    2) Poll until SoC rises by approximately soc_delta_pct or timeout.
    3) Re-apply ZERO_EXPORT_TO_CT with TOU SoC set to the charge target (keeps that level in slots).

    soc_delta_pct: 5–100 in steps of 5, or 2 (percentage points to add toward 100% SoC).

    When return_after_start is True, step 1 is awaited and the caller may return immediately;
    steps 2–3 continue in a background task.

    Optional ``deadline`` (timezone-aware) caps the poll loop at a wall-clock instant (e.g. Kyiv 07:00).

    Solar sell is not enabled (``solarSellAction`` ``off``), consistent with EV-port and discharge export.
    """
    delta_f = float(soc_delta_pct)
    delta_i = int(round(delta_f))
    if delta_i not in CHARGE_SOC_DELTA_PCT_ALLOWED:
        allowed = ", ".join(str(x) for x in CHARGE_SOC_DELTA_PCT_ALLOWED)
        raise ValueError(f"soc_delta_pct for charge must be one of: {allowed}")

    await assert_inverter_owned(device_sn)
    sn = device_sn.strip()
    rated = await strategy_power_w(sn)
    soc_map = await fetch_soc_map_refresh([sn])
    soc0 = soc_map.get(sn)
    if soc0 is None:
        raise ValueError("SOC not available from device — cannot run charge sequence")
    soc0_f = float(soc0)
    target = min(100.0, soc0_f + float(delta_i))
    if soc0_f >= target - 0.05:
        raise ValueError(
            f"SOC already at or above charge target (~{target:.1f}%) — nothing to add by {delta_i}%"
        )

    poll = max(5, settings.DEYE_DISCHARGE_SOC_POLL_SEC)
    timeout = max(60, settings.DEYE_DISCHARGE_SOC_TIMEOUT_SEC)
    tou_soc_charge = round(target, 2)

    await _post_strategy_dynamic_control(
        _body_zero_export_target_soc(sn, tou_soc_charge, rated, solar_sell_action="off")
    )

    if return_after_start:

        async def _bg_charge() -> None:
            try:
                _, _, restore_error = await _charge_soc_delta_poll_loop_and_restore(
                    sn, soc0_f, target, poll, timeout, rated, deadline=deadline
                )
                if restore_error:
                    logger.error(
                        "Deye: background charge finished with restore error sn=%s err=%s",
                        sn,
                        restore_error,
                    )
            except Exception:
                logger.exception("Deye: background charge task failed sn=%s", sn)

        asyncio.create_task(_bg_charge())
        return {
            "deviceSn": sn,
            "socDeltaPercent": float(delta_i),
            "startSoc": soc0_f,
            "targetSoc": float(target),
            "lastSoc": soc0_f,
            "hitTarget": False,
            "workModeRestored": None,
            "respondAfterStart": True,
        }

    hit_target, last_soc, restore_error = await _charge_soc_delta_poll_loop_and_restore(
        sn, soc0_f, target, poll, timeout, rated, deadline=deadline
    )

    if restore_error:
        raise RuntimeError(f"Failed to restore ZERO_EXPORT_TO_CT: {restore_error}")

    return {
        "deviceSn": sn,
        "socDeltaPercent": float(delta_i),
        "startSoc": soc0_f,
        "targetSoc": float(target),
        "lastSoc": last_soc,
        "hitTarget": hit_target,
        "workModeRestored": "ZERO_EXPORT_TO_CT",
        "respondAfterStart": False,
    }


# --- Smart Load (Gen port "On Grid always on") — Deye Cloud customControl Modbus ---


class DeyeInverterOrderError(RuntimeError):
    """Deye order failed or was not applied; carries polled /order/{id} payload for API clients."""

    def __init__(self, message: str, *, deye_order: Optional[dict[str, Any]] = None):
        super().__init__(message)
        self.deye_order = deye_order


_DEYE_MODBUS_SLAVE_ID = 1
_DEYE_REG_SMART_LOAD_IO_MODE = 0x0085
_DEYE_REG_SMART_LOAD_FLAGS = 0x00B2
_DEYE_BIT_ON_GRID_ALWAYS_ON = 6
_DEYE_SMART_LOAD_MODBUS_FAIL_ANALYSIS = frozenset({"0500", "500"})

_SMART_LOAD_READ_PATHS = (
    "/order/sys/smartLoad/read",
    "/config/smartLoad/read",
    "/order/smartLoad/read",
)
_SMART_LOAD_UPDATE_PATHS = (
    "/order/sys/smartLoad/update",
    "/config/smartLoad/setup",
    "/order/smartLoad/setup",
    "/order/sys/smartLoad/setup",
)
_SMART_LOAD_CONTROL_PATHS = (
    "/order/sys/smartLoad/control",
    "/order/smartLoad/control",
)

_smart_load_api_path_cache: dict[str, str] = {}
_custom_control_locks: dict[str, asyncio.Lock] = {}
_custom_control_locks_guard = asyncio.Lock()


def _deye_error_is_concurrent(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return "2104004" in msg or "concurrent running" in msg or "concurrent" in msg


async def _custom_control_lock_for(sn: str) -> asyncio.Lock:
    key = (sn or "").strip()
    async with _custom_control_locks_guard:
        lock = _custom_control_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            _custom_control_locks[key] = lock
        return lock


def _deye_response_ok(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    if data.get("success") is False:
        return False
    code = data.get("code")
    if code in (0, 1000000, 1106000, "0", "1000000", "1106000"):
        return True
    return data.get("success") is True or "data" in data or "orderId" in data


def _unwrap_deye_payload(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    inner = data.get("data")
    if inner is not None:
        return inner
    return data


def _bool_from_deye_value(v: Any) -> Optional[bool]:
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(int(v))
    s = str(v).strip().lower()
    if s in ("1", "true", "on", "yes", "enabled"):
        return True
    if s in ("0", "false", "off", "no", "disabled"):
        return False
    if "always" in s and "on" in s:
        return True
    if s in ("on_grid_always_on", "ongridalwayson", "grid_always_on"):
        return True
    return None


def _find_on_grid_always_on_in_obj(obj: Any) -> Optional[bool]:
    """Walk Deye read response for On Grid always on flag or mode."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kn = str(k).lower().replace("_", "").replace(" ", "")
            if kn in ("ongridalwayson", "gridalwayson", "smartloadgridon"):
                b = _bool_from_deye_value(v)
                if b is not None:
                    return b
            if kn in ("smartloadmode", "genportmode", "iomode", "smartloadsetting"):
                b = _bool_from_deye_value(v)
                if b is not None:
                    return b
                if isinstance(v, str) and "always" in v.lower() and "grid" in v.lower():
                    return True
                if isinstance(v, (int, float)) and int(v) == 2:
                    return True
            nested = _find_on_grid_always_on_in_obj(v)
            if nested is not None:
                return nested
    elif isinstance(obj, list):
        for item in obj:
            nested = _find_on_grid_always_on_in_obj(item)
            if nested is not None:
                return nested
    return None


def deye_alert_title(name: Any) -> str:
    """Turn ``F14DC_OverCurr_Fault`` into ``F14 DC overcurrent``."""
    raw = str(name or "").strip()
    match = re.match(r"^(F\d+)", raw, flags=re.IGNORECASE)
    code = match.group(1).upper() if match else ""
    rest = raw[len(code) :] if code else raw
    rest = rest.replace("_", " ")
    rest = re.sub(r"over\s*curr", "overcurrent", rest, flags=re.IGNORECASE)
    rest = re.sub(r"\bfault\b", "", rest, flags=re.IGNORECASE)
    rest = re.sub(r"\s+", " ", rest).strip()
    if code and rest:
        return f"{code} {rest}"
    return raw


def normalize_deye_alert(row: Any) -> Optional[dict[str, Any]]:
    """One Deye ``/device/alertList`` row, or None when the row has no identity."""
    if not isinstance(row, dict):
        return None
    alert_id = str(row.get("alertId") or "").strip()
    name = str(row.get("alertName") or "").strip()
    if not alert_id and not name:
        return None
    try:
        start = int(row.get("alertStartTime"))
    except (TypeError, ValueError):
        start = None
    try:
        end = int(row.get("alertEndTime") or 0)
    except (TypeError, ValueError):
        end = 0
    status = row.get("status")
    active = end <= 0 and str(status) != "0"
    return {
        "id": alert_id or name,
        "name": name,
        "title": deye_alert_title(name),
        "protocol": row.get("protocolName"),
        "code": row.get("alertCode"),
        "level": row.get("level"),
        "startTime": start,
        "endTime": end or None,
        "active": active,
    }


_ALERT_CACHE_TTL_SEC = 12.0
_alert_cache: dict[str, tuple[float, dict[str, Any]]] = {}


async def fetch_device_alerts(device_sn: str, *, hours: int = 168) -> dict[str, Any]:
    """Recent inverter alarms from Deye ``POST /device/alertList``. Cached for a few seconds."""
    sn = str(device_sn or "").strip()
    window_h = max(1, min(int(hours), 24 * 30))
    cache_key = f"{sn}:{window_h}"
    now_mono = time.monotonic()
    cached = _alert_cache.get(cache_key)
    if cached is not None and now_mono - cached[0] < _ALERT_CACHE_TTL_SEC:
        return cached[1]
    now = int(time.time())
    payload = await _post_deye_json(
        "/device/alertList",
        {
            "deviceSn": sn,
            "startTimestamp": now - window_h * 3600,
            "endTimestamp": now,
            "page": 1,
            "size": 50,
        },
    )
    items: list[dict[str, Any]] = []
    for row in payload.get("alertList") or []:
        item = normalize_deye_alert(row)
        if item is not None:
            items.append(item)
    items.sort(key=lambda item: (not item["active"], -(item["startTime"] or 0)))
    result = {
        "deviceSn": sn,
        "total": payload.get("total") if isinstance(payload.get("total"), int) else len(items),
        "items": items,
    }
    _alert_cache[cache_key] = (now_mono, result)
    return result


async def _post_deye_json(path: str, body: dict[str, Any], *, timeout: float = 90.0) -> dict[str, Any]:
    if not deye_configured():
        raise RuntimeError("Deye API credentials not configured")
    base = settings.DEYE_API_BASE_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=timeout) as client:
        token = await _ensure_token(client)
        r = await client.post(
            f"{base}{path}",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
            json=body,
        )
        snippet = (r.text or "")[:900]
        if r.status_code >= 400:
            logger.warning("Deye: POST %s HTTP %s — %s", path, r.status_code, snippet)
            r.raise_for_status()
        try:
            data = r.json()
        except Exception as exc:
            raise RuntimeError(f"Invalid JSON from {path}") from exc
        if isinstance(data, dict) and data.get("success") is False:
            msg = str(data.get("msg") or data.get("message") or "request failed")
            code = str(data.get("code") or "")
            if code == "2104004" or "concurrent" in msg.lower():
                logger.info("Deye: POST %s concurrent — %s", path, msg[:120])
            else:
                logger.warning("Deye: POST %s success=false msg=%s raw=%s", path, msg[:300], snippet)
            raise RuntimeError(msg)
        return data if isinstance(data, dict) else {"data": data}


# GET /order/{id} status: 0 waiting, 100 sending, 300 upgrading, 400 terminated,
# 500 failed, 666 succeeded. error is a device/cloud code; msg is often the
# envelope word "success" even when the order failed.
_DEYE_ORDER_PENDING = {0, 100, 300}
_DEYE_ORDER_ERROR_TEXT = {
    "501": "another command is already running",
    "502": "this inverter does not support the command",
    "505": "Deye system error",
    "510": "Deye could not parse the command",
    "511": "invalid command version",
    "530": "the inverter rejected the command",
    "540": "the inverter did not respond",
    "570": "firmware download failed",
    "571": "firmware verification failed",
    "572": "firmware name error",
    "573": "the inverter did not accept the command",
}
_DEYE_ORDER_RETRY_CODES = {None, "501", "540", "573"}


class DeyeOrderFailed(DeyeInverterOrderError):
    """Polled order ended in failure or never left the sending state."""

    def __init__(
        self,
        message: str,
        *,
        order_id: Any = None,
        code: Optional[str] = None,
        status: Optional[int] = None,
        deye_order: Optional[dict[str, Any]] = None,
    ):
        super().__init__(message, deye_order=deye_order)
        self.order_id = order_id
        self.code = code
        self.status = status


def _deye_order_status(payload: Any) -> Optional[int]:
    if not isinstance(payload, dict):
        return None
    raw = payload.get("status")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def deye_order_failure_message(payload: dict[str, Any]) -> str:
    """Human text for a finished non-success order. Ignores envelope msg='success'."""
    order_id = payload.get("orderId")
    code = str(payload.get("error") or "").strip()
    reason = _DEYE_ORDER_ERROR_TEXT.get(code)
    if reason:
        return f"Deye order {order_id} failed: {reason} ({code})"
    status = _deye_order_status(payload)
    detail = str(payload.get("error") or "").strip()
    if not detail:
        detail = f"order status {status}"
    return f"Deye order {order_id} failed: {detail}"


def deye_order_failure_is_retryable(exc: BaseException) -> bool:
    """True when the inverter was busy or silent, so the same command can be sent again."""
    if not isinstance(exc, DeyeOrderFailed):
        return "timed out" in str(exc)
    return exc.code in _DEYE_ORDER_RETRY_CODES


def modbus_write_from_order_result(order_result: Any) -> Optional[tuple[int, int]]:
    """Register and value from a Modbus FC6/FC16 frame echoed in orderResult."""
    raw = str(order_result or "").strip().replace(" ", "")
    if not raw:
        return None
    try:
        data = bytes.fromhex(raw)
    except ValueError:
        return None
    if len(data) < 6:
        return None
    function = data[1]
    register = (data[2] << 8) | data[3]
    if function == 6 and len(data) >= 6:
        return register, (data[4] << 8) | data[5]
    if function == 16 and len(data) >= 9 and data[6] >= 2:
        return register, (data[7] << 8) | data[8]
    return None


def _deye_order_failed(payload: dict[str, Any]) -> DeyeOrderFailed:
    return DeyeOrderFailed(
        deye_order_failure_message(payload),
        order_id=payload.get("orderId"),
        code=str(payload.get("error") or "").strip() or None,
        status=_deye_order_status(payload),
        deye_order=payload,
    )


async def _poll_deye_order_if_needed(data: dict[str, Any], *, timeout_sec: float = 60.0) -> dict[str, Any]:
    order_id = data.get("orderId")
    if order_id is None:
        return data
    base = settings.DEYE_API_BASE_URL.rstrip("/")
    deadline = time.monotonic() + max(5.0, timeout_sec)
    last: Optional[dict[str, Any]] = None

    async def _fetch(client: httpx.AsyncClient, hdrs: dict[str, str]) -> Optional[dict[str, Any]]:
        r = await client.get(f"{base}/order/{order_id}", headers=hdrs)
        if r.status_code >= 400:
            return None
        try:
            payload = r.json()
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None

    def _finish(payload: dict[str, Any]) -> Optional[dict[str, Any]]:
        status = _deye_order_status(payload)
        if status == 666:
            return payload
        if status not in _DEYE_ORDER_PENDING and status is not None:
            logger.warning(
                "Deye order %s failed status=%s error=%s",
                order_id,
                status,
                payload.get("error"),
            )
            raise _deye_order_failed(payload)
        return None

    async with httpx.AsyncClient(timeout=25.0) as client:
        token = await _ensure_token(client)
        hdrs = {"Authorization": f"Bearer {token}"}
        while time.monotonic() < deadline:
            payload = await _fetch(client, hdrs)
            if payload is None:
                await asyncio.sleep(2.0)
                continue
            last = payload
            done = _finish(payload)
            if done is not None:
                return done
            await asyncio.sleep(2.0)
        # Cloud often flips 100 → 500 a moment after its own 60s device timeout.
        await asyncio.sleep(2.0)
        payload = await _fetch(client, hdrs)
        if payload is not None:
            last = payload
            done = _finish(payload)
            if done is not None:
                return done
    status = _deye_order_status(last)
    raise DeyeOrderFailed(
        f"Deye order {order_id} timed out",
        order_id=order_id,
        code=None,
        status=status,
        deye_order=last,
    )


async def _post_deye_first_working(
    paths: tuple[str, ...],
    body: dict[str, Any],
    *,
    cache_key: str,
) -> tuple[str, dict[str, Any]]:
    cached = _smart_load_api_path_cache.get(cache_key)
    if cached:
        try:
            data = await _post_deye_json(cached, body)
            if _deye_response_ok(data):
                return cached, data
        except Exception:
            _smart_load_api_path_cache.pop(cache_key, None)
    last_exc: Optional[Exception] = None
    for path in paths:
        try:
            data = await _post_deye_json(path, body)
            if _deye_response_ok(data):
                _smart_load_api_path_cache[cache_key] = path
                logger.info("Deye smart-load: using endpoint %s", path)
                return path, data
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (404, 405):
                last_exc = exc
                continue
            raise
        except Exception as exc:
            last_exc = exc
            continue
    if last_exc:
        raise RuntimeError(f"No working SmartLoad endpoint ({cache_key})") from last_exc
    raise RuntimeError(f"No working SmartLoad endpoint ({cache_key})")


async def _post_deye_custom_control_cmd(
    device_sn: str,
    cmd: dict[str, Any],
    *,
    max_attempts: int = 6,
) -> dict[str, Any]:
    """POST /order/customControl — content must be a JSON string (Deye batch remote control)."""
    sn = (device_sn or "").strip()
    if not sn:
        raise ValueError("device_sn required")
    content = json.dumps(cmd, separators=(",", ":"))
    lock = await _custom_control_lock_for(sn)
    last_exc: Optional[Exception] = None
    async with lock:
        for attempt in range(max(1, max_attempts)):
            try:
                data = await _post_deye_json(
                    "/order/customControl",
                    {"deviceSn": sn, "content": content},
                )
                return await _poll_deye_order_if_needed(data)
            except RuntimeError as exc:
                if _deye_error_is_concurrent(exc) and attempt + 1 < max_attempts:
                    wait = min(15.0, 2.0 * (attempt + 1))
                    logger.info(
                        "Deye customControl concurrent sn=%s cmd=%s — retry in %.0fs (%s/%s)",
                        sn,
                        cmd.get("cmd"),
                        wait,
                        attempt + 1,
                        max_attempts,
                    )
                    last_exc = exc
                    await asyncio.sleep(wait)
                    continue
                raise
    if last_exc:
        raise last_exc
    raise RuntimeError("customControl failed")


def _modbus_crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc


def _build_modbus_rtu_hex(
    slave_id: int,
    function_code: int,
    register: int,
    *,
    count: int = 1,
    values: Optional[list[int]] = None,
) -> str:
    if function_code == 3:
        message = bytes(
            [
                slave_id,
                function_code,
                (register >> 8) & 0xFF,
                register & 0xFF,
                (count >> 8) & 0xFF,
                count & 0xFF,
            ]
        )
    elif function_code == 6:
        if not values:
            raise ValueError("values required for function_code 6")
        value = int(values[0]) & 0xFFFF
        message = bytes(
            [
                slave_id,
                function_code,
                (register >> 8) & 0xFF,
                register & 0xFF,
                (value >> 8) & 0xFF,
                value & 0xFF,
            ]
        )
    elif function_code == 16:
        if not values:
            raise ValueError("values required for function_code 16")
        byte_count = len(values) * 2
        message = bytes(
            [
                slave_id,
                function_code,
                (register >> 8) & 0xFF,
                register & 0xFF,
                (len(values) >> 8) & 0xFF,
                len(values) & 0xFF,
                byte_count,
            ]
        )
        for value in values:
            v = int(value) & 0xFFFF
            message += bytes([(v >> 8) & 0xFF, v & 0xFF])
    else:
        raise ValueError(f"unsupported function_code {function_code}")
    crc = _modbus_crc16(message)
    message += bytes([crc & 0xFF, (crc >> 8) & 0xFF])
    return " ".join(f"{byte:02X}" for byte in message)


def _deye_modbus_analysis_hex(analysis: Any) -> str:
    return str(analysis or "").strip().replace(" ", "").upper()


def _deye_modbus_analysis_failed(analysis: Any, *, expect_fc: Optional[int] = None) -> bool:
    """True when analysisResult is not a successful Modbus RTU response (e.g. 0500 = device rejected)."""
    raw = _deye_modbus_analysis_hex(analysis)
    if not raw or raw in _DEYE_SMART_LOAD_MODBUS_FAIL_ANALYSIS:
        return True
    if len(raw) < 6:
        return True
    try:
        data = bytes.fromhex(raw)
    except ValueError:
        return True
    if len(data) < 3:
        return True
    if data[1] & 0x80:
        return True
    if expect_fc is not None and data[1] != expect_fc:
        return True
    return False


def _parse_modbus_read_u16s(analysis: Any) -> Optional[list[int]]:
    """Every register in an FC3 response. None when the frame is not a read."""
    raw = _deye_modbus_analysis_hex(analysis)
    if _deye_modbus_analysis_failed(raw, expect_fc=3):
        return None
    try:
        data = bytes.fromhex(raw)
    except ValueError:
        return None
    if len(data) < 5 or data[1] != 3:
        return None
    byte_count = data[2]
    if byte_count < 2 or byte_count % 2 or len(data) < 3 + byte_count + 2:
        return None
    return [(data[3 + i] << 8) | data[4 + i] for i in range(0, byte_count, 2)]


def _parse_modbus_read_u16(analysis: Any) -> Optional[int]:
    values = _parse_modbus_read_u16s(analysis)
    if not values:
        return None
    return values[0]


def _on_grid_always_on_from_register_value(value: int) -> bool:
    return bool(int(value) & (1 << _DEYE_BIT_ON_GRID_ALWAYS_ON))


async def _post_deye_custom_control_hex(
    device_sn: str,
    content_hex: str,
    *,
    max_attempts: int = 6,
    assume_locked: bool = False,
    poll_timeout_sec: float = 60.0,
) -> dict[str, Any]:
    """POST /order/customControl with Modbus RTU hex payload (official Deye remote-control format)."""
    sn = (device_sn or "").strip()
    if not sn:
        raise ValueError("device_sn required")

    async def _send() -> dict[str, Any]:
        last_exc: Optional[Exception] = None
        attempts = max(1, max_attempts)
        for attempt in range(attempts):
            try:
                data = await _post_deye_json(
                    "/order/customControl",
                    {
                        "deviceSn": sn,
                        "content": content_hex,
                        "timeoutSeconds": 600,
                    },
                )
                return await _poll_deye_order_if_needed(data, timeout_sec=poll_timeout_sec)
            except RuntimeError as exc:
                if _deye_error_is_concurrent(exc) and attempt + 1 < attempts:
                    wait = min(15.0, 2.0 * (attempt + 1))
                    logger.info(
                        "Deye customControl modbus concurrent sn=%s — retry in %.0fs (%s/%s)",
                        sn,
                        wait,
                        attempt + 1,
                        attempts,
                    )
                    last_exc = exc
                    await asyncio.sleep(wait)
                    continue
                raise
        if last_exc:
            raise last_exc
        raise RuntimeError("customControl modbus failed")

    if assume_locked:
        return await _send()
    lock = await _custom_control_lock_for(sn)
    async with lock:
        return await _send()


async def _read_holding_registers_modbus(
    device_sn: str,
    register: int,
    count: int,
    *,
    assume_locked: bool = False,
    poll_timeout_sec: float = 60.0,
    max_attempts: int = 6,
) -> Optional[list[int]]:
    """FC3 of ``count`` registers. None when the frame is short or the order fails."""
    width = max(1, int(count))
    content = _build_modbus_rtu_hex(
        _DEYE_MODBUS_SLAVE_ID,
        3,
        register,
        count=width,
    )
    polled = await _post_deye_custom_control_hex(
        device_sn,
        content,
        max_attempts=max_attempts,
        assume_locked=assume_locked,
        poll_timeout_sec=poll_timeout_sec,
    )
    values = _parse_modbus_read_u16s(polled.get("analysisResult"))
    if values is None or len(values) < width:
        return None
    return values[:width]


async def _read_holding_register_modbus(
    device_sn: str,
    register: int,
    *,
    assume_locked: bool = False,
    poll_timeout_sec: float = 60.0,
    max_attempts: int = 6,
) -> Optional[int]:
    values = await _read_holding_registers_modbus(
        device_sn,
        register,
        1,
        assume_locked=assume_locked,
        poll_timeout_sec=poll_timeout_sec,
        max_attempts=max_attempts,
    )
    if not values:
        return None
    return values[0]


async def _write_holding_register_modbus(device_sn: str, register: int, value: int) -> dict[str, Any]:
    content = _build_modbus_rtu_hex(
        _DEYE_MODBUS_SLAVE_ID,
        6,
        register,
        values=[int(value) & 0xFFFF],
    )
    polled = await _post_deye_custom_control_hex(device_sn, content)
    analysis = polled.get("analysisResult")
    if _deye_modbus_analysis_failed(analysis, expect_fc=6):
        raise DeyeInverterOrderError(
            "Deye inverter rejected SmartLoad register write "
            f"(analysisResult={analysis!r}). "
            "Use Deye app: Device → Remote Control → Batch Command → SmartLoad Setting → Read, then Setup. "
            "Gen port IO mode must be SmartLoad or Generator.",
            deye_order=polled,
        )
    return polled


async def read_smart_load_config(device_sn: str, *, remote: bool = True) -> dict[str, Any]:
    """Read SmartLoad On Grid always on from Modbus register 0x00B2 bit 6 (customControl read)."""
    sn = (device_sn or "").strip()
    if not sn:
        raise ValueError("device_sn required")
    from app.deye_smart_load_state import get_gen_on_grid_always_on

    on_grid: Optional[bool] = get_gen_on_grid_always_on(sn)
    raw: dict[str, Any] = {}
    if remote:
        try:
            reg_val = await _read_holding_register_modbus(sn, _DEYE_REG_SMART_LOAD_FLAGS)
            io_mode = await _read_holding_register_modbus(sn, _DEYE_REG_SMART_LOAD_IO_MODE)
            if reg_val is not None:
                on_grid = _on_grid_always_on_from_register_value(reg_val)
                raw = {
                    "register0x00B2": reg_val,
                    "ioModeRegister0x0085": io_mode,
                    "onGridAlwaysOn": on_grid,
                }
        except Exception as exc:
            logger.debug("Deye smart-load modbus read failed sn=%s — %s", sn, exc)
    return {
        "deviceSn": sn,
        "raw": raw if isinstance(raw, dict) else {"value": raw},
        "onGridAlwaysOn": on_grid,
    }


async def set_gen_port_on_grid_always_on(device_sn: str, enabled: bool) -> dict[str, Any]:
    """Toggle Gen port On Grid always on via Modbus 0x00B2 bit 6; verify read-back (not JSON echo)."""
    sn = (device_sn or "").strip()
    if not sn:
        raise ValueError("device_sn required")
    want = bool(enabled)
    current = await _read_holding_register_modbus(sn, _DEYE_REG_SMART_LOAD_FLAGS)
    if current is None:
        raise RuntimeError(
            "Could not read SmartLoad register 0x00B2 from inverter (no Modbus response). "
            "Check that the device is online in Deye Cloud."
        )
    bit_mask = 1 << _DEYE_BIT_ON_GRID_ALWAYS_ON
    new_val = (current | bit_mask) if want else (current & ~bit_mask)
    polled: dict[str, Any]
    if new_val == current:
        polled = {
            "status": 666,
            "analysisResult": "noop",
            "orderResult": json.dumps(
                {
                    "cmd": "smartLoadSetup",
                    "onGridAlwaysOn": want,
                    "register0x00B2": current,
                    "verified": True,
                    "unchanged": True,
                },
                separators=(",", ":"),
            ),
        }
    else:
        polled = await _write_holding_register_modbus(sn, _DEYE_REG_SMART_LOAD_FLAGS, new_val)
        verified_val = await _read_holding_register_modbus(sn, _DEYE_REG_SMART_LOAD_FLAGS)
        if verified_val is None:
            raise RuntimeError("SmartLoad write sent but read-back of register 0x00B2 failed")
        actual = _on_grid_always_on_from_register_value(verified_val)
        if actual != want:
            raise DeyeInverterOrderError(
                "Deye cloud accepted the order but the inverter did not change "
                f"(register 0x00B2={verified_val}, onGridAlwaysOn={actual}, wanted={want}). "
                "Try SmartLoad Setting → Read then Setup in the Deye app.",
                deye_order={
                    **dict(polled),
                    "verifiedRegister0x00B2": verified_val,
                },
            )
        polled = dict(polled)
        polled["orderResult"] = json.dumps(
            {
                "cmd": "smartLoadSetup",
                "onGridAlwaysOn": actual,
                "register0x00B2": verified_val,
                "verified": True,
            },
            separators=(",", ":"),
        )
    logger.info(
        "Deye smart-load: modbus onGridAlwaysOn=%s sn=%s register0x00B2=%s analysis=%s",
        want,
        sn,
        json.loads(str(polled.get("orderResult") or "{}")).get("register0x00B2"),
        polled.get("analysisResult"),
    )
    return polled


def on_grid_always_on_from_deye_order(deye_order: dict[str, Any]) -> Optional[bool]:
    """Parse verified smartLoadSetup result (read-back), not unverified JSON echo."""
    if not isinstance(deye_order, dict):
        return None
    order_result = deye_order.get("orderResult")
    parsed: Any = order_result
    if isinstance(order_result, str) and order_result.strip():
        try:
            parsed = json.loads(order_result)
        except json.JSONDecodeError:
            parsed = None
    if isinstance(parsed, dict):
        if parsed.get("verified") is True and "onGridAlwaysOn" in parsed:
            return bool(parsed["onGridAlwaysOn"])
        reg = parsed.get("register0x00B2")
        if reg is not None:
            try:
                return _on_grid_always_on_from_register_value(int(reg))
            except (TypeError, ValueError):
                pass
        if "onGridAlwaysOn" in parsed and parsed.get("cmd") == "smartLoadSetup":
            return None
    return _find_on_grid_always_on_in_obj(parsed)


async def fetch_smart_load_live_metrics(
    device_sn: str,
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """
    Latest (pv W, smart_load W, gen_port W) from POST /device/latest.

    Applies flow-balance finalize for the device SN.
    """
    sn = (device_sn or "").strip()
    if not sn or not deye_configured():
        return None, None, None
    base = settings.DEYE_API_BASE_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=45.0) as client:
        token = await _ensure_token(client)
        hdrs = {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
        r = await client.post(f"{base}/device/latest", headers=hdrs, json={"deviceList": [sn]})
        if r.status_code >= 400:
            logger.warning("Deye smart-load metrics: device/latest HTTP %s sn=%s", r.status_code, sn)
            return None, None, None
        try:
            payload = r.json()
        except Exception:
            return None, None, None
        ddl = payload.get("deviceDataList") if isinstance(payload, dict) else None
        if not isinstance(ddl, list) or not ddl:
            return None, None, None
        entry = ddl[0] if isinstance(ddl[0], dict) else None
        if entry is None:
            return None, None, None
        dl = entry.get("dataList")
        soc, bat, load_w, pv_w, grid_w, freq_hz = _parse_metrics_from_entry(entry)
        sl_w = _smart_load_power_watts_from_data_list(dl)
        gen_w = _gen_port_power_watts_from_data_list(dl)
    _bat, sl_f, pv_f, _grid, _freq = _finalize_live_metrics_for_sn(
        sn, bat, sl_w if sl_w is not None else load_w, pv_w, grid_w, freq_hz
    )
    gen_out = gen_w if gen_w is not None else sl_f
    return pv_f, sl_f, gen_out


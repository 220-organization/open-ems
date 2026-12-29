"""Proxy 220-km.com public B2B REST endpoints (avoids browser CORS when using the power-flow page)."""

import logging
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.ev_port_power_service import (
    fetch_ev_ports_power_w,
    get_ev_port_energy_totals,
    get_ev_port_hourly_chart_from_db,
    run_ev_port_power_snapshot,
)
from app.settings import B2B_API_BASE_URL, EV_PORT_DEVICE_CLIENT_UI_ID

logger = logging.getLogger(__name__)

# Public device API (same host as B2B in production): nearest stations + job payload.
_DEVICE_NEAREST_PATH = "/api/device/v2/station/nearest"
_DEVICE_STATION_ALL_PATH = "/api/device/v2/station/all"
_DEVICE_STATION_STATUS_PATH = "/api/device/v2/station/status"
_DEVICE_STATION_INFO_PATH = "/api/device/v2/station"

router = APIRouter(prefix="/api/b2b", tags=["b2b-proxy"])

# Avoid stale dashboards: browsers may cache GET; power-flow polls these every few seconds.
_NO_STORE_CACHE = {"Cache-Control": "no-store, max-age=0, must-revalidate"}

# GET /b2b/public/day-kwh is IP rate-limited upstream; cache aggressively (process-local).
_DAY_KWH_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_DAY_KWH_TTL_SEC = 6 * 3600
_CHARGING_AVG_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CHARGING_AVG_TTL_SEC = 3600


async def _proxy_get(path: str, params: Optional[dict[str, str]] = None) -> Any:
    url = f"{B2B_API_BASE_URL}{path}"
    q = f" params={params}" if params else ""
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            response = await client.get(url, params=params or {})
    except httpx.RequestError as exc:
        logger.warning("B2B proxy GET %s%s — transport error: %s", path, q, exc)
        raise HTTPException(status_code=502, detail=f"Upstream request failed: {exc}") from exc
    if response.status_code >= 400:
        logger.warning(
            "B2B proxy GET %s%s — upstream HTTP %s",
            path,
            q,
            response.status_code,
        )
        raise HTTPException(
            status_code=response.status_code,
            detail=response.text[:2000] if response.text else "Upstream error",
        )
    logger.debug("B2B proxy GET %s%s — OK %s", path, q, response.status_code)
    return response.json()


async def _proxy_get_optional(path: str, params: Optional[dict[str, str]] = None) -> Optional[Any]:
    """Like ``_proxy_get`` but returns None on transport/HTTP errors (for best-effort enrich)."""
    url = f"{B2B_API_BASE_URL}{path}"
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            response = await client.get(url, params=params or {})
    except httpx.RequestError as exc:
        logger.debug("B2B proxy optional GET %s — transport error: %s", path, exc)
        return None
    if response.status_code >= 400:
        return None
    try:
        return response.json()
    except ValueError:
        return None


async def _fetch_station_info_payload(station_number: str, client_ui_id: str) -> Optional[dict[str, Any]]:
    sn = (station_number or "").strip()
    if not sn:
        return None
    cid = (client_ui_id or "").strip() or EV_PORT_DEVICE_CLIENT_UI_ID
    payload = await _proxy_get_optional(
        _DEVICE_STATION_INFO_PATH,
        {"station_number": sn, "clientUiId": cid},
    )
    return payload if isinstance(payload, dict) else None


async def _fetch_day_kwh_json(iso_date: str) -> Optional[dict[str, Any]]:
    """GET /b2b/public/day-kwh?date=YYYY-MM-DD (UTC calendar day). Returns None on transport/HTTP errors."""
    now = time.monotonic()
    cached = _DAY_KWH_CACHE.get(iso_date)
    if cached is not None and now - cached[0] < _DAY_KWH_TTL_SEC:
        return cached[1]
    url = f"{B2B_API_BASE_URL}/b2b/public/day-kwh"
    params = {"date": iso_date}
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            response = await client.get(url, params=params)
    except httpx.RequestError as exc:
        logger.warning("B2B day-kwh GET date=%s — transport error: %s", iso_date, exc)
        return None
    if response.status_code != 200:
        logger.warning(
            "B2B day-kwh GET date=%s — HTTP %s",
            iso_date,
            response.status_code,
        )
        return None
    try:
        data = response.json()
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    _DAY_KWH_CACHE[iso_date] = (now, data)
    return data


def _volume_weighted_tariff_uah_per_kwh(day_payload: dict[str, Any]) -> tuple[float, float]:
    """
    Returns (sum tariff*kWh, sum kWh) for 220 network hours with positive energy and finite tariff.
    """
    kwhs = day_payload.get("hourlyKwh220")
    tariffs = day_payload.get("hourlyTariff220")
    if not isinstance(kwhs, list) or not isinstance(tariffs, list):
        return (0.0, 0.0)
    n = min(len(kwhs), len(tariffs), 24)
    wsum = 0.0
    ksum = 0.0
    for i in range(n):
        try:
            k = float(kwhs[i] or 0.0)
        except (TypeError, ValueError):
            continue
        if k <= 1e-12:
            continue
        tf = tariffs[i]
        if tf is None:
            continue
        try:
            tv = float(tf)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(tv):
            continue
        wsum += k * tv
        ksum += k
    return (wsum, ksum)


@router.get("/charging-network-tariff-avg")
async def charging_network_tariff_avg(
    days: int = Query(default=7, ge=1, le=14, description="Completed UTC calendar days to include (excluding today)"),
) -> JSONResponse:
    """
    Volume-weighted average 220-km charging tariff (UAH/kWh) from public day-kwh hourly series.
    Cached server-side to stay under upstream day-kwh rate limits.
    """
    cache_key = str(days)
    now = time.monotonic()
    hit = _CHARGING_AVG_CACHE.get(cache_key)
    if hit is not None and now - hit[0] < _CHARGING_AVG_TTL_SEC:
        return JSONResponse(content=hit[1], headers=_NO_STORE_CACHE)

    today_utc = datetime.now(timezone.utc).date()
    total_w = 0.0
    total_k = 0.0
    days_with_energy = 0
    for i in range(1, days + 1):
        d = today_utc - timedelta(days=i)
        iso = d.isoformat()
        payload = await _fetch_day_kwh_json(iso)
        if not payload:
            continue
        w, k = _volume_weighted_tariff_uah_per_kwh(payload)
        if k > 1e-12:
            total_w += w
            total_k += k
            days_with_energy += 1

    if total_k <= 1e-12:
        body: dict[str, Any] = {
            "ok": False,
            "avgUahPerKwh": None,
            "daysRequested": days,
            "daysWithEnergy": days_with_energy,
        }
    else:
        body = {
            "ok": True,
            "avgUahPerKwh": total_w / total_k,
            "daysRequested": days,
            "daysWithEnergy": days_with_energy,
        }
    _CHARGING_AVG_CACHE[cache_key] = (now, body)
    return JSONResponse(content=body, headers=_NO_STORE_CACHE)


@router.get("/realtime-power")
async def realtime_power(
    station: Optional[str] = Query(default=None, description="Optional station number, e.g. 655"),
) -> Any:
    """Proxies GET /b2b/public/realtime-power — aggregate charging power (MW)."""
    params = {}
    if station is not None and station != "":
        params["station"] = station
    data = await _proxy_get("/b2b/public/realtime-power", params if params else None)
    return JSONResponse(content=data, headers=_NO_STORE_CACHE)


@router.get("/miner-power")
async def miner_power() -> Any:
    """Proxies GET /b2b/public/miner-power — Binance Pool miner snapshot when configured."""
    data = await _proxy_get("/b2b/public/miner-power")
    return JSONResponse(content=data, headers=_NO_STORE_CACHE)


# Fleet stations sit around Kyiv. A browser far outside the search radius (Spain, Asia)
# would otherwise get an empty port dropdown while the EV node still shows network power.
_FLEET_ORIGIN_LAT = 50.4501
_FLEET_ORIGIN_LON = 30.5234


def use_fleet_origin_fallback(lat: float, lon: float, item_count: int) -> bool:
    """Retry from the fleet origin when the caller's location has no active ports."""
    if item_count > 0:
        return False
    return abs(float(lat) - _FLEET_ORIGIN_LAT) > 0.05 or abs(float(lon) - _FLEET_ORIGIN_LON) > 0.05


def _job_is_in_progress(job: Any) -> bool:
    if not isinstance(job, dict):
        return False
    state = job.get("state")
    if state is None:
        return False
    return str(state).strip().upper().replace("-", "_") == "IN_PROGRESS"


def _active_ports_from_nearest(raw: Any) -> list[dict[str, Any]]:
    """Stations in ``nearest`` whose job state is IN_PROGRESS."""
    if not isinstance(raw, list):
        return []
    items_out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw:
        if not isinstance(row, dict):
            continue
        job = row.get("job")
        if job is None or not _job_is_in_progress(job):
            continue
        num = row.get("number")
        if num is None:
            continue
        key = str(num).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        name = row.get("name")
        cost_pk = row.get("costPerKwt")
        try:
            cost_per_kwt = int(cost_pk) if cost_pk is not None else None
        except (TypeError, ValueError):
            cost_per_kwt = None
        items_out.append(
            {
                "number": key,
                "label": (str(name).strip() if name is not None else "") or key,
                "address": str(row.get("address") or "").strip(),
                "location": str(row.get("address") or "").strip(),
                "distanceMeters": row.get("distanceMeters"),
                "powerWt": job.get("powerWt") if isinstance(job, dict) else None,
                "maxPowerWt": row.get("maxPowerWt"),
                # Station list tariff (kopecks/kWh); UAH/kWh = costPerKwt/100 — same as ChargingPage.
                "costPerKwt": cost_per_kwt,
            }
        )

    def _dist_key(it: dict[str, Any]) -> tuple[bool, float]:
        d = it.get("distanceMeters")
        if d is None:
            return (True, 0.0)
        try:
            return (False, float(d))
        except (TypeError, ValueError):
            return (True, 0.0)

    items_out.sort(key=_dist_key)
    return items_out


async def _fetch_nearest_stations(
    lat: float,
    lon: float,
    distance_m: int,
    top: int,
) -> tuple[Optional[list[Any]], Optional[str]]:
    """GET station/nearest. ``(None, detail)`` on transport or HTTP failure."""
    url = f"{B2B_API_BASE_URL}{_DEVICE_NEAREST_PATH}"
    params = {
        "lat": str(lat),
        "lon": str(lon),
        "distance_m": str(distance_m),
        "top": str(top),
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, params=params)
    except httpx.RequestError as exc:
        logger.warning("Device nearest GET — transport error: %s", exc)
        return None, str(exc)
    if response.status_code >= 400:
        logger.warning(
            "Device nearest GET — HTTP %s %s",
            response.status_code,
            (response.text or "")[:300],
        )
        detail = response.text[:500] if response.text else "Upstream error"
        return None, detail
    raw = response.json()
    return raw if isinstance(raw, list) else [], None


@router.get("/charging-ports")
async def charging_ports(
    lat: float = Query(default=_FLEET_ORIGIN_LAT, description="Origin latitude (e.g. user or Kyiv default)"),
    lon: float = Query(default=_FLEET_ORIGIN_LON, description="Origin longitude"),
    distance_m: int = Query(default=2_000_000, ge=1, le=20_000_000, description="Search radius, meters"),
    top: int = Query(default=500, ge=1, le=2000, description="Max stations from upstream nearest API"),
) -> JSONResponse:
    """
    Stations with an active charging job (job present, state IN_PROGRESS) for Power flow port filter.
    Upstream: GET /api/device/v2/station/nearest (same base URL as B2B).
    Each item includes ``costPerKwt`` (kopecks/kWh) when the upstream Station payload has it, for session tariff UI.

    When the browser location is outside the fleet (no active jobs in range), the list falls back
    to the Kyiv origin so the dropdown matches the network-wide EV power on the node.
    """
    raw, detail = await _fetch_nearest_stations(lat, lon, distance_m, top)
    if raw is None:
        return JSONResponse(
            content={"ok": False, "items": [], "detail": detail or "Upstream error"},
            headers=_NO_STORE_CACHE,
        )
    items_out = _active_ports_from_nearest(raw)
    if use_fleet_origin_fallback(lat, lon, len(items_out)):
        logger.info(
            "charging-ports empty at lat=%s lon=%s; falling back to fleet origin",
            lat,
            lon,
        )
        raw_fleet, detail_fleet = await _fetch_nearest_stations(
            _FLEET_ORIGIN_LAT, _FLEET_ORIGIN_LON, distance_m, top
        )
        if raw_fleet is None:
            return JSONResponse(
                content={"ok": False, "items": [], "detail": detail_fleet or "Upstream error"},
                headers=_NO_STORE_CACHE,
            )
        items_out = _active_ports_from_nearest(raw_fleet)

    return JSONResponse(content={"ok": True, "items": items_out}, headers=_NO_STORE_CACHE)


@router.get("/ev-ports")
async def ev_ports_catalog() -> JSONResponse:
    """All 220-km.com ports with address, for plant pickers and location-grouped dropdowns."""
    from app.ev_port_catalog import list_ev_port_catalog

    items = await list_ev_port_catalog()
    return JSONResponse(content={"ok": True, "items": items}, headers=_NO_STORE_CACHE)


async def _fetch_ev_ports_power(acdc: str) -> JSONResponse:
    """Sum live EV charger power (W) from GET /api/device/v2/station/all?acdc=…"""
    kind = (acdc or "").strip().lower()
    if kind not in ("dc", "ac", "bb"):
        return JSONResponse(
            content={"ok": False, "powerW": None, "activeSessions": 0, "detail": "invalid acdc"},
            headers=_NO_STORE_CACHE,
            status_code=400,
        )
    power_w, sessions = await fetch_ev_ports_power_w(kind)
    if power_w is None:
        return JSONResponse(
            content={
                "ok": False,
                "powerW": None,
                "activeSessions": 0,
                "detail": "Upstream error",
            },
            headers=_NO_STORE_CACHE,
        )
    return JSONResponse(
        content={"ok": True, "powerW": power_w, "activeSessions": sessions, "acdc": kind},
        headers=_NO_STORE_CACHE,
    )


@router.get("/ev-ports-power")
async def ev_ports_power(
    acdc: str = Query(
        ...,
        min_length=2,
        max_length=2,
        description="ac | dc | bb (Blockbaster ports 625/629/627/628)",
    ),
) -> JSONResponse:
    """Sum live EV charger power (W) from GET /api/device/v2/station/all?acdc=ac|dc|all."""
    return await _fetch_ev_ports_power(acdc)


@router.get("/dc-ev-power")
async def dc_ev_power() -> JSONResponse:
    """Backward-compatible alias for GET /ev-ports-power?acdc=dc."""
    return await _fetch_ev_ports_power("dc")


@router.get("/ac-ev-power")
async def ac_ev_power() -> JSONResponse:
    """Sum live AC EV charger power (W) from GET /api/device/v2/station/all?acdc=ac."""
    return await _fetch_ev_ports_power("ac")


@router.get("/ev-ports-hourly")
async def ev_ports_hourly(
    acdc: str = Query(
        ...,
        min_length=2,
        max_length=2,
        description="ac | dc | bb (BB ports)",
    ),
    date: str = Query(..., min_length=10, max_length=10, description="Kyiv calendar day YYYY-MM-DD"),
    session: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Hourly grid import kWh for DC/AC/BB EV fleet from ev_port_power_sample (5-min buckets)."""
    payload = await get_ev_port_hourly_chart_from_db(session, acdc, date)
    status = 400 if payload.get("reason") in ("invalid_acdc", "bad_date") else 200
    return JSONResponse(content=payload, headers=_NO_STORE_CACHE, status_code=status)


@router.get("/ev-ports-totals")
async def ev_ports_totals(
    acdc: str = Query(
        ...,
        min_length=2,
        max_length=2,
        description="ac | dc | bb (BB ports)",
    ),
    period: str = Query(
        "day",
        description="Aggregation period: day, month, or year (Kyiv calendar boundaries).",
    ),
    date: str = Query(..., min_length=10, max_length=10, description="Anchor Kyiv day YYYY-MM-DD"),
    session: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Day/month/year energy totals for an EV fleet (same shape as Deye soc-history-totals)."""
    payload = await get_ev_port_energy_totals(session, acdc, period, date)
    status = 400 if payload.get("reason") in ("invalid_acdc", "bad_date") else 200
    return JSONResponse(content=payload, headers=_NO_STORE_CACHE, status_code=status)


@router.post("/ev-ports-power-snapshot")
async def ev_ports_power_snapshot(session: AsyncSession = Depends(get_db)) -> JSONResponse:
    """Run one EV port power DB snapshot (same as the background task)."""
    try:
        n = await run_ev_port_power_snapshot(session)
        await session.commit()
        return JSONResponse(content={"ok": True, "fleetsUpdated": int(n)}, headers=_NO_STORE_CACHE)
    except Exception as exc:
        logger.exception("POST /ev-ports-power-snapshot failed")
        return JSONResponse(
            content={"ok": False, "detail": str(exc)[:400]},
            headers=_NO_STORE_CACHE,
            status_code=500,
        )


@router.get("/station-status")
async def station_status(
    station_number: str = Query(
        ...,
        min_length=1,
        max_length=32,
        description="Charging station number, e.g. 738",
    ),
    client_ui_id: Optional[str] = Query(
        default=None,
        alias="clientUiId",
        description="Public device client id (defaults from EV_PORT_DEVICE_CLIENT_UI_ID)",
    ),
) -> JSONResponse:
    """Proxies GET /api/device/v2/station/status — job powerWt and station list price for power-flow EV node."""
    cid = (client_ui_id or "").strip() or EV_PORT_DEVICE_CLIENT_UI_ID
    sn = station_number.strip()
    params = {"station_number": sn, "clientUiId": cid}
    data = await _proxy_get(_DEVICE_STATION_STATUS_PATH, params)
    if not isinstance(data, dict):
        data = {}
    info = await _fetch_station_info_payload(sn, cid)
    if info:
        cost_pk = info.get("costPerKwt")
        try:
            cost_per_kwt = int(cost_pk) if cost_pk is not None else None
        except (TypeError, ValueError):
            cost_per_kwt = None
        if cost_per_kwt is not None and cost_per_kwt > 0:
            data["costPerKwt"] = cost_per_kwt
        max_pw = info.get("maxPowerWt")
        try:
            max_power_wt = int(max_pw) if max_pw is not None else None
        except (TypeError, ValueError):
            max_power_wt = None
        if max_power_wt is not None and max_power_wt > 0:
            data["maxPowerWt"] = max_power_wt
    return JSONResponse(content=data, headers=_NO_STORE_CACHE)

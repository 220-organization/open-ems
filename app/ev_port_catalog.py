"""220-km.com EV port catalog from B2B station/all (location + live power)."""

from __future__ import annotations

import logging
import math
import time
from typing import Any, Optional

import httpx

from app.ev_port_power_service import _station_number_from_row
from app.settings import B2B_API_BASE_URL

logger = logging.getLogger(__name__)

_DEVICE_STATION_ALL_PATH = "/api/device/v2/station/all"
_CATALOG_TTL_SEC = 8.0
_catalog_cache: tuple[float, list[dict[str, Any]]] | None = None


def _float_or_none(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def _job_power_w(job: Any) -> Optional[float]:
    if not isinstance(job, dict):
        return None
    state = str(job.get("state") or "").strip().upper().replace("-", "_")
    if state and state != "IN_PROGRESS":
        return 0.0
    pw = _float_or_none(job.get("powerWt"))
    if pw is None:
        return 0.0
    return max(0.0, pw)


def catalog_item_from_station_row(row: Any) -> Optional[dict[str, Any]]:
    """Normalize one station/all row into a plant-source / picker item."""
    if not isinstance(row, dict):
        return None
    number = _station_number_from_row(row)
    if not number:
        return None
    address = str(row.get("address") or "").strip()
    max_power = _float_or_none(row.get("maxPowerWt"))
    power_w = _job_power_w(row.get("job"))
    if power_w is None:
        power_w = 0.0
    label = f"#{number}"
    return {
        "provider": "ev",
        "sourceId": number,
        "number": number,
        "label": label,
        "address": address,
        "location": address,
        "powerWt": power_w,
        "maxPowerWt": max_power,
        "online": bool(row.get("online")) if row.get("online") is not None else None,
    }


def catalog_from_station_rows(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw:
        item = catalog_item_from_station_row(row)
        if item is None:
            continue
        number = item["number"]
        if number in seen:
            continue
        seen.add(number)
        items.append(item)

    def _sort_key(it: dict[str, Any]) -> tuple[str, tuple[int, Any]]:
        loc = str(it.get("location") or "")
        num = str(it.get("number") or "")
        try:
            num_key: tuple[int, Any] = (0, int(num))
        except ValueError:
            num_key = (1, num)
        return (loc.casefold(), num_key)

    items.sort(key=_sort_key)
    return items


async def fetch_station_all_rows() -> Optional[list[Any]]:
    url = f"{B2B_API_BASE_URL}{_DEVICE_STATION_ALL_PATH}"
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, params={"acdc": "all"})
    except httpx.RequestError as exc:
        logger.warning("EV port catalog: transport error: %s", exc)
        return None
    if response.status_code >= 400:
        logger.warning(
            "EV port catalog: HTTP %s %s",
            response.status_code,
            (response.text or "")[:300],
        )
        return None
    try:
        raw = response.json()
    except ValueError:
        logger.warning("EV port catalog: invalid JSON")
        return None
    return raw if isinstance(raw, list) else []


async def list_ev_port_catalog(*, use_cache: bool = True) -> list[dict[str, Any]]:
    global _catalog_cache
    now = time.monotonic()
    if use_cache and _catalog_cache is not None:
        cached_at, cached_items = _catalog_cache
        if now - cached_at < _CATALOG_TTL_SEC:
            return list(cached_items)
    raw = await fetch_station_all_rows()
    if raw is None:
        if _catalog_cache is not None:
            return list(_catalog_cache[1])
        return []
    items = catalog_from_station_rows(raw)
    _catalog_cache = (now, items)
    return list(items)


async def get_ev_port_live(source_id: str) -> Optional[dict[str, Any]]:
    number = str(source_id or "").strip()
    if not number:
        return None
    for item in await list_ev_port_catalog():
        if str(item.get("number") or "") == number:
            return item
    return None


def sum_ev_port_power_w(items: list[dict[str, Any]], numbers: set[str]) -> tuple[float, int]:
    total = 0.0
    sessions = 0
    for item in items:
        if str(item.get("number") or "") not in numbers:
            continue
        pw = _float_or_none(item.get("powerWt")) or 0.0
        if pw > 0:
            total += pw
            sessions += 1
    return (total, sessions)

"""Aggregate live power-flow across plant members (deye / huawei / ubetter / gridlab / ev)."""

from __future__ import annotations

import asyncio
import logging
from calendar import monthrange
from datetime import date, datetime, timedelta
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.plant_store import get_plant, list_plants, member_to_dict

logger = logging.getLogger(__name__)

KYIV = ZoneInfo("Europe/Kyiv")
SocHistoryPeriod = Literal["day", "month", "year"]


def _float_or_none(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if f != f:
        return None
    return f


def _sum_optional(values: list[Optional[float]]) -> Optional[float]:
    nums = [v for v in values if v is not None]
    if not nums:
        return None
    return float(sum(nums))


def plant_kirchhoff_balance(
    *,
    solar_w: Optional[float],
    battery_w: Optional[float],
    grid_measured_w: Optional[float],
    ev_w: Optional[float],
) -> tuple[float, float]:
    """Return (load_w, grid_w) so solar + grid + battery = load + EV."""
    solar = max(0.0, float(solar_w)) if solar_w is not None else 0.0
    battery = float(battery_w) if battery_w is not None else 0.0
    grid_measured = float(grid_measured_w) if grid_measured_w is not None else 0.0
    ev = max(0.0, float(ev_w)) if ev_w is not None else 0.0
    hub = max(0.0, solar + grid_measured + battery)
    load_w = hub if ev > hub else max(0.0, hub - ev)
    grid_w = load_w + ev - solar - battery
    return load_w, grid_w


def _provider(value: Any) -> str:
    return str(value or "").strip().lower()


def cabinet_meters_grid(providers: list[Any]) -> bool:
    """True when a Ubetter cabinet is the site grid meter for this plant.

    A Huawei meter in the same plant sits behind the cabinet, so adding both counts the
    same power twice. Huawei then contributes solar only.
    """
    return any(_provider(p) == "ubetter" for p in providers)


def cabinet_hourly_load_kwh(
    load_kwh: list[Optional[float]],
    huawei_pv_kwh: list[Optional[float]],
    ev_kwh: list[Optional[float]],
) -> list[Optional[float]]:
    """Site load per hour = cabinet load + Huawei solar behind it - EV."""
    out: list[Optional[float]] = []
    for h in range(24):
        if load_kwh[h] is None:
            out.append(None)
            continue
        hub = max(0.0, float(load_kwh[h]) + max(0.0, float(huawei_pv_kwh[h] or 0.0)))
        ev = max(0.0, float(ev_kwh[h] or 0.0))
        # EV above the hub means the ports are outside these meters.
        out.append(hub if ev > hub else hub - ev)
    return out


def weighted_soc(
    samples: list[tuple[Optional[float], Optional[float]]],
) -> Optional[float]:
    """Capacity-weighted SoC; falls back to simple average when no capacities."""
    weighted_num = 0.0
    weighted_den = 0.0
    plain: list[float] = []
    for soc, cap in samples:
        if soc is None:
            continue
        plain.append(float(soc))
        if cap is not None and cap > 0:
            weighted_num += float(soc) * float(cap)
            weighted_den += float(cap)
    if weighted_den > 0:
        return weighted_num / weighted_den
    if plain:
        return sum(plain) / len(plain)
    return None


async def _fetch_member_power(provider: str, source_id: str) -> dict[str, Any]:
    provider = (provider or "").strip().lower()
    source_id = (source_id or "").strip()
    if provider == "deye":
        from app.deye_api import (
            deye_configured,
            get_device_battery_voltage_v,
            get_display_soc_percent_cached,
            get_live_metrics_with_source_cached,
        )
        from app.deye_voltage_soc import soc_percent_from_voltage, uses_voltage_soc

        if not deye_configured():
            return {"ok": False, "reason": "not_configured"}
        bat, load_w, pv_w, grid_w, _grid_hz, _station_id, _fallback = (
            await get_live_metrics_with_source_cached(source_id)
        )
        if uses_voltage_soc(source_id):
            soc = soc_percent_from_voltage(
                source_id, await get_device_battery_voltage_v(source_id)
            )
        else:
            soc = await get_display_soc_percent_cached(source_id)
        return {
            "ok": True,
            "pvPowerW": _float_or_none(pv_w),
            "gridPowerW": _float_or_none(grid_w),
            "loadPowerW": _float_or_none(load_w),
            "batteryPowerW": _float_or_none(bat),
            "socPercent": _float_or_none(soc),
        }
    if provider == "huawei":
        from app.huawei_api import get_power_flow, huawei_configured

        if not huawei_configured():
            return {"ok": False, "reason": "not_configured"}
        body = await get_power_flow(source_id)
        if not isinstance(body, dict) or not body.get("ok"):
            return {
                "ok": False,
                "reason": str((body or {}).get("reason") or "huawei_error")[:120],
            }
        # Huawei uses essSocPercent; batteryPowerW is not exposed by get_power_flow today.
        soc = body.get("essSocPercent")
        if soc is None:
            soc = body.get("socPercent")
        return {
            "ok": True,
            "pvPowerW": _float_or_none(body.get("pvPowerW")),
            "gridPowerW": _float_or_none(body.get("gridPowerW")),
            "loadPowerW": _float_or_none(body.get("loadPowerW")),
            "batteryPowerW": _float_or_none(body.get("batteryPowerW")),
            "socPercent": _float_or_none(soc),
        }
    if provider == "ubetter":
        from app.ubetter_api import get_power_flow, ubetter_configured

        if not ubetter_configured():
            return {"ok": False, "reason": "not_configured"}
        body = await get_power_flow(source_id)
        if not isinstance(body, dict) or not body.get("ok"):
            return {
                "ok": False,
                "reason": str((body or {}).get("reason") or "ubetter_error")[:120],
            }
        return {
            "ok": True,
            "pvPowerW": _float_or_none(body.get("pvPowerW")),
            "gridPowerW": _float_or_none(body.get("gridPowerW")),
            "loadPowerW": _float_or_none(body.get("loadPowerW")),
            "batteryPowerW": _float_or_none(body.get("batteryPowerW")),
            "socPercent": _float_or_none(body.get("socPercent")),
        }
    if provider == "gridlab":
        from app import settings
        from app.gridlab_api import gridlab_configured
        from app.gridlab_power_service import build_live_power_flow

        if not gridlab_configured():
            return {"ok": False, "reason": "not_configured"}
        try:
            if int(source_id) != int(settings.GRIDLAB_DEVICE_ID):
                return {"ok": False, "reason": "device_not_allowed"}
        except (TypeError, ValueError):
            return {"ok": False, "reason": "invalid_device_id"}
        body = await build_live_power_flow(use_cache=True)
        if not isinstance(body, dict) or not body.get("ok"):
            return {
                "ok": False,
                "reason": str((body or {}).get("reason") or "gridlab_error")[:120],
            }
        return {
            "ok": True,
            "pvPowerW": _float_or_none(body.get("pvPowerW")),
            "gridPowerW": _float_or_none(body.get("gridPowerW")),
            "loadPowerW": _float_or_none(body.get("loadPowerW")),
            "batteryPowerW": _float_or_none(body.get("batteryPowerW")),
            "socPercent": _float_or_none(body.get("socPercent")),
        }
    if provider == "ev":
        from app.ev_port_catalog import get_ev_port_live

        row = await get_ev_port_live(source_id)
        if row is None:
            return {"ok": False, "reason": "port_not_found"}
        power_w = _float_or_none(row.get("powerWt"))
        if power_w is None:
            power_w = 0.0
        return {
            "ok": True,
            "pvPowerW": None,
            "gridPowerW": None,
            "loadPowerW": max(0.0, power_w),
            "batteryPowerW": None,
            "socPercent": None,
            "evPowerW": max(0.0, power_w),
        }
    return {"ok": False, "reason": "unknown_provider"}


async def list_enabled_plants_public(db: AsyncSession) -> list[dict[str, Any]]:
    rows = await list_plants(db, enabled_only=True, include_members=True)
    out: list[dict[str, Any]] = []
    for row in rows:
        out.append(
            {
                "id": row["id"],
                "name": row["name"],
                "sortOrder": row["sortOrder"],
                "memberCount": len(row.get("members") or []),
                "members": [
                    {
                        "provider": m["provider"],
                        "sourceId": m["sourceId"],
                        "label": m["label"],
                        "capacityKwh": m.get("capacityKwh"),
                    }
                    for m in (row.get("members") or [])
                ],
            }
        )
    return out


async def get_plant_power_flow(db: AsyncSession, plant_id: int) -> dict[str, Any]:
    plant = await get_plant(db, plant_id, include_members=True)
    if plant is None or not plant.enabled:
        return {"ok": False, "reason": "not_found", "plantId": plant_id}
    members = list(plant.members or [])
    if not members:
        return {
            "ok": True,
            "plantId": int(plant.id),
            "name": plant.name,
            "pvPowerW": None,
            "gridPowerW": None,
            "gridMeasuredPowerW": None,
            "loadPowerW": None,
            "batteryPowerW": None,
            "socPercent": None,
            "evPowerW": None,
            "members": [],
        }

    async def _one(m) -> dict[str, Any]:
        base = member_to_dict(m)
        try:
            metrics = await _fetch_member_power(m.provider, m.source_id)
        except Exception as exc:
            logger.warning(
                "Plant %s member %s/%s failed: %s",
                plant.id,
                m.provider,
                m.source_id,
                exc,
            )
            return {
                **base,
                "ok": False,
                "error": str(exc)[:200],
                "pvPowerW": None,
                "gridPowerW": None,
                "loadPowerW": None,
                "batteryPowerW": None,
                "socPercent": None,
                "evPowerW": None,
            }
        if not metrics.get("ok"):
            return {
                **base,
                "ok": False,
                "error": str(metrics.get("reason") or "error")[:200],
                "pvPowerW": None,
                "gridPowerW": None,
                "loadPowerW": None,
                "batteryPowerW": None,
                "socPercent": None,
                "evPowerW": None,
            }
        return {
            **base,
            "ok": True,
            "error": None,
            "pvPowerW": metrics.get("pvPowerW"),
            "gridPowerW": metrics.get("gridPowerW"),
            "loadPowerW": metrics.get("loadPowerW"),
            "batteryPowerW": metrics.get("batteryPowerW"),
            "socPercent": metrics.get("socPercent"),
            "evPowerW": metrics.get("evPowerW"),
        }

    member_rows = await asyncio.gather(*[_one(m) for m in members])
    ok_rows = [r for r in member_rows if r.get("ok")]
    ess_rows = [r for r in ok_rows if str(r.get("provider") or "").lower() != "ev"]
    ev_rows = [r for r in ok_rows if str(r.get("provider") or "").lower() == "ev"]
    soc_samples = [
        (_float_or_none(r.get("socPercent")), _float_or_none(r.get("capacityKwh")))
        for r in ess_rows
    ]
    pv_w = _sum_optional([_float_or_none(r.get("pvPowerW")) for r in ess_rows])
    cabinet_grid = cabinet_meters_grid([m.provider for m in members])
    meter_rows = [
        r for r in ess_rows if not (cabinet_grid and _provider(r.get("provider")) == "huawei")
    ]
    grid_w = _sum_optional([_float_or_none(r.get("gridPowerW")) for r in meter_rows])
    grid_measured_w = grid_w
    # Without the cabinet reading, load and grid are unknown rather than zero.
    grid_meter_missing = cabinet_grid and not any(
        _provider(r.get("provider")) == "ubetter" and r.get("gridPowerW") is not None
        for r in ok_rows
    )
    battery_w = _sum_optional([_float_or_none(r.get("batteryPowerW")) for r in ess_rows])
    ev_w = _sum_optional([_float_or_none(r.get("evPowerW") or r.get("loadPowerW")) for r in ev_rows])
    # Hub balance: solar + grid + battery = load + EV.
    # Prefer source meters over summing member load meters (they often disagree).
    source_parts = [v for v in (pv_w, grid_w, battery_w) if v is not None]
    if grid_meter_missing:
        load_w = grid_w = grid_measured_w = None
    elif source_parts:
        load_w, grid_balanced_w = plant_kirchhoff_balance(
            solar_w=pv_w,
            battery_w=battery_w,
            grid_measured_w=grid_w,
            ev_w=ev_w,
        )
        grid_w = grid_balanced_w
    else:
        load_w = _sum_optional([_float_or_none(r.get("loadPowerW")) for r in ess_rows])
        if load_w is None:
            load_w = ev_w
        elif ev_w is not None:
            load_w, grid_w = plant_kirchhoff_balance(
                solar_w=pv_w,
                battery_w=battery_w,
                grid_measured_w=grid_w,
                ev_w=ev_w,
            )
    return {
        "ok": True,
        "plantId": int(plant.id),
        "name": plant.name,
        "pvPowerW": pv_w,
        "gridPowerW": grid_w,
        "gridMeasuredPowerW": grid_measured_w,
        "gridMeterMissing": grid_meter_missing,
        "loadPowerW": load_w,
        "batteryPowerW": battery_w,
        "socPercent": weighted_soc(soc_samples),
        "evPowerW": ev_w,
        "members": member_rows,
    }


def _empty_hour_lists() -> tuple[
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[bool]],
]:
    return (
        [None] * 24,
        [None] * 24,
        [None] * 24,
        [None] * 24,
        [None] * 24,
        [None] * 24,
    )


def _sum_hour_lists(
    parts: list[list[Optional[float]]],
) -> list[Optional[float]]:
    out: list[Optional[float]] = []
    for h in range(24):
        vals = [row[h] for row in parts if row[h] is not None]
        out.append(float(sum(vals)) if vals else None)
    return out


def _or_hour_bools(parts: list[list[Optional[bool]]]) -> list[Optional[bool]]:
    out: list[Optional[bool]] = []
    for h in range(24):
        known = [row[h] for row in parts if row[h] is not None]
        if not known:
            out.append(None)
        else:
            out.append(any(known))
    return out


async def _member_day_history(
    db: AsyncSession,
    provider: str,
    source_id: str,
    trade_day: date,
) -> tuple[
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[bool]],
]:
    provider = (provider or "").strip().lower()
    source_id = (source_id or "").strip()
    if not source_id:
        return _empty_hour_lists()
    try:
        if provider == "deye":
            from app.deye_soc_service import hourly_inverter_history_for_kyiv_day

            soc, grid, hz, pv, load, _imp = await hourly_inverter_history_for_kyiv_day(
                db, source_id, trade_day
            )
            return soc, grid, hz, pv, load, [None] * 24
        if provider == "ubetter":
            from app.ubetter_power_service import hourly_device_history_for_kyiv_day

            return await hourly_device_history_for_kyiv_day(db, source_id, trade_day)
        if provider == "gridlab":
            from app.gridlab_power_service import hourly_device_history_for_kyiv_day

            soc, grid, hz, pv, load = await hourly_device_history_for_kyiv_day(
                db, int(source_id), trade_day
            )
            return soc, grid, hz, pv, load, [None] * 24
        if provider == "huawei":
            from app.huawei_power_service import get_station_hourly_chart_from_db

            body = await get_station_hourly_chart_from_db(
                db, source_id, trade_day.isoformat()
            )
            hours = body.get("hours") if isinstance(body, dict) else None
            soc = [None] * 24
            grid = [None] * 24
            hz = [None] * 24
            pv = [None] * 24
            load = [None] * 24
            off = [None] * 24
            if isinstance(hours, list):
                for row in hours:
                    if not isinstance(row, dict):
                        continue
                    try:
                        h = int(row.get("hour") or 0) - 1
                    except (TypeError, ValueError):
                        continue
                    if h < 0 or h > 23:
                        continue
                    imp = _float_or_none(row.get("gridImportKwh")) or 0.0
                    exp = abs(_float_or_none(row.get("gridExportKwh")) or 0.0)
                    # Average W over the hour from net grid kWh.
                    grid[h] = (imp - exp) * 1000.0
                    pv[h] = _float_or_none(row.get("generationKwh"))
                    cons = _float_or_none(row.get("consumptionKwh"))
                    load[h] = abs(cons) if cons is not None else None
            return soc, grid, hz, pv, load, off
    except Exception:
        logger.exception(
            "Plant member history failed provider=%s source=%s",
            provider,
            source_id,
        )
    return _empty_hour_lists()


async def get_plant_soc_history_day(
    db: AsyncSession,
    plant_id: int,
    trade_day: date,
) -> dict[str, Any]:
    """Merge member day histories: capacity-weighted SoC, summed energy/grid."""
    plant = await get_plant(db, plant_id, include_members=True)
    if plant is None or not plant.enabled:
        return {
            "ok": False,
            "reason": "not_found",
            "plantId": plant_id,
            "date": trade_day.isoformat(),
            "hourlySocPercent": [None] * 24,
            "hourlyGridPowerW": [None] * 24,
            "hourlyGridFrequencyHz": [None] * 24,
            "hourlyPvKwh": [None] * 24,
            "hourlyLoadKwh": [None] * 24,
            "hourlyEvKwh": [None] * 24,
            "hourlyOffGrid": [None] * 24,
        }
    members = list(plant.members or [])
    if not members:
        return {
            "ok": True,
            "configured": True,
            "plantId": int(plant.id),
            "name": plant.name,
            "date": trade_day.isoformat(),
            "hourlySocPercent": [None] * 24,
            "hourlyGridPowerW": [None] * 24,
            "hourlyGridFrequencyHz": [None] * 24,
            "hourlyPvKwh": [None] * 24,
            "hourlyLoadKwh": [None] * 24,
            "hourlyEvKwh": [None] * 24,
            "hourlyOffGrid": [None] * 24,
            "members": [],
        }

    histories = await asyncio.gather(
        *[_member_day_history(db, m.provider, m.source_id, trade_day) for m in members]
    )

    soc_parts: list[list[Optional[float]]] = []
    cap_parts: list[Optional[float]] = []
    grid_parts: list[list[Optional[float]]] = []
    hz_parts: list[list[Optional[float]]] = []
    pv_parts: list[list[Optional[float]]] = []
    load_parts: list[list[Optional[float]]] = []
    off_parts: list[list[Optional[bool]]] = []
    member_meta: list[dict[str, Any]] = []

    cabinet_grid = cabinet_meters_grid([m.provider for m in members])
    huawei_pv_parts: list[list[Optional[float]]] = []

    for m, hist in zip(members, histories):
        soc, grid, hz, pv, load, off = hist
        cap = _float_or_none(m.capacity_kwh)
        soc_parts.append(soc)
        cap_parts.append(cap)
        hz_parts.append(hz)
        pv_parts.append(pv)
        if cabinet_grid and _provider(m.provider) == "huawei":
            huawei_pv_parts.append(pv)
        else:
            grid_parts.append(grid)
            load_parts.append(load)
        off_parts.append(off)
        member_meta.append(
            {
                **member_to_dict(m),
                "hasSoc": any(v is not None for v in soc),
                "hasEnergy": any(v is not None for v in pv)
                or any(v is not None for v in load),
            }
        )

    hourly_soc: list[Optional[float]] = []
    for h in range(24):
        samples = [(soc_parts[i][h], cap_parts[i]) for i in range(len(soc_parts))]
        hourly_soc.append(weighted_soc(samples))

    caps = [c for c in cap_parts if c is not None and c > 0]
    capacity_kwh = float(sum(caps)) if caps else None

    ev_numbers = {
        str(m.source_id).strip()
        for m in members
        if str(m.provider or "").strip().lower() == "ev" and str(m.source_id or "").strip()
    }
    hourly_ev: list[Optional[float]] = [None] * 24
    if ev_numbers:
        from app.ev_port_power_service import get_plant_hourly_ev_kwh

        hourly_ev = await get_plant_hourly_ev_kwh(db, ev_numbers, trade_day)

    hourly_load = _sum_hour_lists(load_parts)
    if cabinet_grid:
        hourly_load = cabinet_hourly_load_kwh(
            hourly_load, _sum_hour_lists(huawei_pv_parts), hourly_ev
        )

    return {
        "ok": True,
        "configured": True,
        "plantId": int(plant.id),
        "name": plant.name,
        "date": trade_day.isoformat(),
        "capacityKwh": capacity_kwh,
        "hourlySocPercent": hourly_soc,
        "hourlyGridPowerW": _sum_hour_lists(grid_parts),
        "hourlyGridFrequencyHz": [
            next(
                (
                    hz_parts[i][h]
                    for i in range(len(hz_parts))
                    if hz_parts[i][h] is not None
                ),
                None,
            )
            for h in range(24)
        ],
        "hourlyPvKwh": _sum_hour_lists(pv_parts),
        "hourlyLoadKwh": hourly_load,
        "hourlyEvKwh": hourly_ev,
        "hourlyOffGrid": _or_hour_bools(off_parts),
        "members": member_meta,
    }


def _period_dates_kyiv(period: SocHistoryPeriod, anchor_day: date) -> list[date]:
    today_kyiv = datetime.now(KYIV).date()
    if period == "day":
        return [anchor_day] if anchor_day <= today_kyiv else []
    if period == "month":
        cursor = anchor_day.replace(day=1)
        last = monthrange(anchor_day.year, anchor_day.month)[1]
        out: list[date] = []
        while cursor.day <= last and cursor.month == anchor_day.month:
            if cursor > today_kyiv:
                break
            out.append(cursor)
            cursor += timedelta(days=1)
        return out
    cursor = date(anchor_day.year, 1, 1)
    out = []
    while cursor.year == anchor_day.year:
        if cursor > today_kyiv:
            break
        out.append(cursor)
        cursor += timedelta(days=1)
    return out


def _sum_from_hourly_arr(arr: list[Optional[float]]) -> tuple[Optional[float], bool]:
    total = 0.0
    has_any = False
    for i in range(24):
        raw = arr[i] if i < len(arr) else None
        if raw is None:
            continue
        try:
            num = float(raw)
        except (TypeError, ValueError):
            continue
        if not num or num < 0:
            num = 0.0
        total += num
        has_any = True
    return (total if has_any else None), has_any


def _sum_grid_import_kwh(
    hourly_grid_w: list[Optional[float]],
) -> tuple[Optional[float], bool]:
    total = 0.0
    has_any = False
    for i in range(24):
        raw = hourly_grid_w[i] if i < len(hourly_grid_w) else None
        if raw is None:
            continue
        try:
            w = float(raw)
        except (TypeError, ValueError):
            continue
        if w > 0:
            total += w / 1000.0
            has_any = True
    return (total if has_any else None), has_any


def _accumulate_kwh(
    acc: dict[str, Optional[float]],
    part: Optional[dict[str, Any]],
    fields: tuple[str, ...],
) -> bool:
    """Add finite field values from ``part`` into ``acc``. Returns True if any added."""
    if not isinstance(part, dict):
        return False
    added = False
    for field in fields:
        v = _float_or_none(part.get(field))
        if v is None:
            continue
        acc[field] = (acc[field] or 0.0) + float(v)
        added = True
    return added


async def _member_deye_cloud_totals(
    source_id: str,
    period: SocHistoryPeriod,
    anchor_iso: str,
) -> tuple[Optional[dict[str, Any]], bool]:
    try:
        from app.deye_api import deye_configured, fetch_device_station_history_energy

        if not deye_configured():
            return None, False
        body = await fetch_device_station_history_energy(source_id, period, anchor_iso)
        return body if isinstance(body, dict) else None, False
    except Exception:
        logger.exception("Plant Deye cloud totals failed sn=%s", source_id)
        return None, True


async def _member_ubetter_cloud_totals(
    source_id: str,
    period: SocHistoryPeriod,
    anchor_day: date,
) -> tuple[Optional[dict[str, Any]], bool]:
    try:
        from app.ubetter_api import get_energy, pick_energy_cloud_totals, ubetter_configured

        if not ubetter_configured():
            return None, False
        year = f"{anchor_day.year:04d}"
        month = f"{anchor_day.month:02d}"
        if period == "day":
            energy_body = await get_energy(source_id, year=year, month=month)
        elif period == "month":
            energy_body = await get_energy(source_id, year=year)
        else:
            energy_body = await get_energy(source_id)
        if not energy_body.get("ok"):
            return None, True
        picked = pick_energy_cloud_totals(
            energy_body.get("items"),
            period=period,
            anchor_day=anchor_day,
        )
        return picked, False
    except Exception:
        logger.exception("Plant Ubetter cloud totals failed sn=%s", source_id)
        return None, True


async def _member_huawei_cloud_totals(
    db: AsyncSession,
    source_id: str,
    period: SocHistoryPeriod,
    anchor_iso: str,
) -> tuple[Optional[dict[str, Any]], bool]:
    try:
        from app.huawei_api import huawei_configured
        from app.huawei_station_energy_service import get_or_refresh_totals

        if not huawei_configured():
            return None, False
        body = await get_or_refresh_totals(db, source_id, period, anchor_iso)
        if not isinstance(body, dict) or not body.get("ok"):
            return None, True
        cloud = body.get("huaweiCloud")
        if isinstance(cloud, dict):
            return cloud, bool(body.get("huaweiCloudError"))
        # Some responses put kWh on the root.
        return {
            "consumptionKwh": body.get("consumptionKwh"),
            "generationKwh": body.get("generationKwh"),
            "importKwh": body.get("importKwh"),
        }, bool(body.get("huaweiCloudError"))
    except Exception:
        logger.exception("Plant Huawei cloud totals failed station=%s", source_id)
        return None, True


async def get_plant_soc_history_totals(
    db: AsyncSession,
    plant_id: int,
    period: SocHistoryPeriod,
    anchor_day: date,
) -> dict[str, Any]:
    """Sum plant member Open EMS samples + vendor cloud API totals for the period."""
    plant = await get_plant(db, plant_id, include_members=True)
    if plant is None or not plant.enabled:
        return {
            "ok": False,
            "reason": "not_found",
            "plantId": plant_id,
            "period": period,
            "date": anchor_day.isoformat(),
            "consumptionKwh": None,
            "generationKwh": None,
            "importKwh": None,
            "daysRequested": 0,
            "daysWithData": 0,
        }

    period_days = _period_dates_kyiv(period, anchor_day)
    sum_cons = 0.0
    sum_gen = 0.0
    sum_import = 0.0
    any_cons = False
    any_gen = False
    any_import = False
    days_with_data = 0

    for day in period_days:
        hist = await get_plant_soc_history_day(db, plant_id, day)
        if not hist.get("ok"):
            continue
        day_has_data = False
        cons, has_cons = _sum_from_hourly_arr(hist.get("hourlyLoadKwh") or [])
        if has_cons and cons is not None:
            sum_cons += cons
            any_cons = True
            day_has_data = True
        gen, has_gen = _sum_from_hourly_arr(hist.get("hourlyPvKwh") or [])
        if has_gen and gen is not None:
            sum_gen += gen
            any_gen = True
            day_has_data = True
        imp, has_imp = _sum_grid_import_kwh(hist.get("hourlyGridPowerW") or [])
        if has_imp and imp is not None:
            sum_import += imp
            any_import = True
            day_has_data = True
        if day_has_data:
            days_with_data += 1

    members = list(plant.members or [])
    anchor_iso = anchor_day.isoformat()
    deye_acc: dict[str, Optional[float]] = {
        "consumptionKwh": None,
        "generationKwh": None,
        "importKwh": None,
    }
    ubetter_acc: dict[str, Optional[float]] = {
        "chargeKwh": None,
        "dischargeKwh": None,
    }
    huawei_acc: dict[str, Optional[float]] = {
        "consumptionKwh": None,
        "generationKwh": None,
        "importKwh": None,
    }
    deye_cloud_error = False
    ubetter_cloud_error = False
    huawei_cloud_error = False
    has_deye = False
    has_ubetter = False
    has_huawei = False

    cloud_tasks = []
    for m in members:
        provider = (m.provider or "").strip().lower()
        source_id = (m.source_id or "").strip()
        if not source_id:
            continue
        if provider == "deye":
            has_deye = True
            cloud_tasks.append(("deye", _member_deye_cloud_totals(source_id, period, anchor_iso)))
        elif provider == "ubetter":
            has_ubetter = True
            cloud_tasks.append(
                ("ubetter", _member_ubetter_cloud_totals(source_id, period, anchor_day))
            )
        elif provider == "huawei":
            has_huawei = True
            cloud_tasks.append(
                ("huawei", _member_huawei_cloud_totals(db, source_id, period, anchor_iso))
            )

    if cloud_tasks:
        results = await asyncio.gather(*(task for _, task in cloud_tasks))
        for (provider, _), (part, err) in zip(cloud_tasks, results):
            if provider == "deye":
                if err:
                    deye_cloud_error = True
                _accumulate_kwh(
                    deye_acc,
                    part,
                    ("consumptionKwh", "generationKwh", "importKwh"),
                )
            elif provider == "ubetter":
                if err:
                    ubetter_cloud_error = True
                _accumulate_kwh(ubetter_acc, part, ("chargeKwh", "dischargeKwh"))
            elif provider == "huawei":
                if err:
                    huawei_cloud_error = True
                _accumulate_kwh(
                    huawei_acc,
                    part,
                    ("consumptionKwh", "generationKwh", "importKwh"),
                )

    def _nonzero_or_none(acc: dict[str, Optional[float]]) -> Optional[dict[str, Optional[float]]]:
        if all(v is None for v in acc.values()):
            return None
        return dict(acc)

    return {
        "ok": True,
        "configured": True,
        "plantId": int(plant.id),
        "name": plant.name,
        "period": period,
        "date": anchor_iso,
        "consumptionKwh": sum_cons if any_cons else None,
        "generationKwh": sum_gen if any_gen else None,
        "importKwh": sum_import if any_import else None,
        "daysRequested": len(period_days),
        "daysWithData": days_with_data,
        "memberCount": len(members),
        "hasDeyeMembers": has_deye,
        "hasUbetterMembers": has_ubetter,
        "hasHuaweiMembers": has_huawei,
        "deyeCloud": _nonzero_or_none(deye_acc) if has_deye else None,
        "deyeCloudError": deye_cloud_error if has_deye else False,
        "ubetterCloud": _nonzero_or_none(ubetter_acc) if has_ubetter else None,
        "ubetterCloudError": ubetter_cloud_error if has_ubetter else False,
        "huaweiCloud": _nonzero_or_none(huawei_acc) if has_huawei else None,
        "huaweiCloudError": huawei_cloud_error if has_huawei else False,
    }

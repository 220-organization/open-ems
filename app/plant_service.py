"""Aggregate live power-flow across plant members (deye / huawei / ubetter / gridlab)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.plant_store import get_plant, list_plants, member_to_dict

logger = logging.getLogger(__name__)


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
            get_display_soc_percent_cached,
            get_live_metrics_with_source_cached,
        )

        if not deye_configured():
            return {"ok": False, "reason": "not_configured"}
        bat, load_w, pv_w, grid_w, _grid_hz, _station_id, _fallback = (
            await get_live_metrics_with_source_cached(source_id)
        )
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
            "loadPowerW": None,
            "batteryPowerW": None,
            "socPercent": None,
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
        }

    member_rows = await asyncio.gather(*[_one(m) for m in members])
    ok_rows = [r for r in member_rows if r.get("ok")]
    soc_samples = [
        (_float_or_none(r.get("socPercent")), _float_or_none(r.get("capacityKwh")))
        for r in ok_rows
    ]
    return {
        "ok": True,
        "plantId": int(plant.id),
        "name": plant.name,
        "pvPowerW": _sum_optional([_float_or_none(r.get("pvPowerW")) for r in ok_rows]),
        "gridPowerW": _sum_optional([_float_or_none(r.get("gridPowerW")) for r in ok_rows]),
        "loadPowerW": _sum_optional([_float_or_none(r.get("loadPowerW")) for r in ok_rows]),
        "batteryPowerW": _sum_optional(
            [_float_or_none(r.get("batteryPowerW")) for r in ok_rows]
        ),
        "socPercent": weighted_soc(soc_samples),
        "members": member_rows,
    }

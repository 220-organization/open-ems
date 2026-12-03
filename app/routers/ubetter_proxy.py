"""Ubetter EMS Open API — device list + realtime summary (no secrets in browser)."""

import logging
from datetime import date as date_cls
from datetime import datetime, timedelta
from typing import Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.oree_dam_service import KYIV
from app.ubetter_api import (
    UbetterApiError,
    UbetterAuthError,
    UbetterUpstreamHttpError,
    get_device_summary,
    get_energy,
    get_power_flow,
    apply_run_strategy_settings,
    get_run_strategy,
    list_devices,
    pick_energy_cloud_totals,
    start_manual_charge,
    start_manual_discharge,
    ubetter_configured,
    ubetter_missing_env_names,
)
from app.ubetter_event_service import (
    list_stored_events,
    record_ubetter_command,
    sync_device_alarms_from_cloud,
)
from app.ubetter_power_service import hourly_device_history_for_kyiv_day, run_ubetter_power_snapshot

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

router = APIRouter(prefix="/api/ubetter", tags=["ubetter"])

_NO_STORE_CACHE = {"Cache-Control": "no-store, max-age=0, must-revalidate"}

SocHistoryPeriod = Literal["day", "month", "year"]

# Power-flow Charge Now / Discharge Now. Same literal as the UI confirm field.
UBETTER_COMMAND_PASSWORD = "3759"


def _period_dates_kyiv(period: SocHistoryPeriod, anchor_day: date_cls) -> list[date_cls]:
    today_kyiv = datetime.now(KYIV).date()
    if period == "day":
        return [anchor_day] if anchor_day <= today_kyiv else []
    if period == "month":
        cursor = anchor_day.replace(day=1)
        out: list[date_cls] = []
        while cursor.month == anchor_day.month and cursor.year == anchor_day.year:
            if cursor > today_kyiv:
                break
            out.append(cursor)
            cursor += timedelta(days=1)
        return out
    cursor = anchor_day.replace(month=1, day=1)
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


def _sum_grid_import_kwh(hourly_grid_w: list[Optional[float]]) -> tuple[Optional[float], bool]:
    """Mean grid W over a Kyiv hour → import kWh (W/1000 when grid_power_w > 0)."""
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


def ubetter_command_password_ok(password: Optional[str]) -> bool:
    return (password or "").strip() == UBETTER_COMMAND_PASSWORD


async def _remember_sent_command(db: AsyncSession, sn: str, result: dict) -> None:
    """Store a successful cloud write on the inverter event list. Failures stay out of the log."""
    if not isinstance(result, dict) or not result.get("ok") or not isinstance(result.get("strategy"), dict):
        return
    verified = None
    try:
        got = await get_run_strategy(sn)
        if isinstance(got, dict) and got.get("ok") and isinstance(got.get("strategy"), dict):
            verified = got
    except Exception as exc:
        _log_ubetter_route_error("record command verify", exc)
    try:
        await record_ubetter_command(db, sn, command=result, verified=verified)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        _log_ubetter_route_error("record command", exc)


class UbetterChargeBody(BaseModel):
    sn: str = Field(..., min_length=1, max_length=128)
    chargeSocPercent: int = Field(..., ge=1, le=100, description="Target SoC % when charging")
    dischargeSocPercent: int = Field(10, ge=0, le=99, description="Discharge floor SoC % (limits)")
    powerKw: Optional[float] = Field(None, gt=0, le=500)
    strategy: int = Field(
        3,
        ge=0,
        le=7,
        description="Ignored. Charge keeps the strategy already on the device.",
    )
    chargePowerKw: Optional[float] = Field(None, gt=0, le=500)
    dischargePowerKw: Optional[float] = Field(None, gt=0, le=500)
    password: str = Field("", max_length=64)


class UbetterDischargeBody(BaseModel):
    sn: str = Field(..., min_length=1, max_length=128)
    dischargeSocPercent: int = Field(..., ge=0, le=99, description="Target SoC % when discharging")
    chargeSocPercent: int = Field(95, ge=1, le=100, description="Charge ceiling SoC % (limits)")
    powerKw: Optional[float] = Field(None, gt=0, le=500)
    strategy: int = Field(
        3,
        ge=0,
        le=7,
        description="Ignored. Discharge keeps the strategy already on the device.",
    )
    chargePowerKw: Optional[float] = Field(None, gt=0, le=500)
    dischargePowerKw: Optional[float] = Field(None, gt=0, le=500)
    password: str = Field("", max_length=64)


class UbetterStrategySettingsBody(BaseModel):
    sn: str = Field(..., min_length=1, max_length=128)
    strategy: int = Field(
        ...,
        ge=0,
        le=7,
        description="V2.1 strategy: 0, 1, 3, 4, 5, 6, or 7. 2 is not writable.",
    )
    chargePowerKw: Optional[float] = Field(None, gt=0, le=500)
    dischargePowerKw: Optional[float] = Field(None, gt=0, le=500)
    password: str = Field("", max_length=64)


def _log_ubetter_route_error(context: str, exc: BaseException) -> None:
    if isinstance(exc, UbetterAuthError):
        logger.warning("%s — Ubetter auth failed: %s", context, exc)
        return
    if isinstance(exc, UbetterApiError):
        logger.warning("%s — Ubetter API error: %s", context, exc)
        return
    if isinstance(exc, UbetterUpstreamHttpError):
        logger.warning("%s — Ubetter upstream HTTP: %s", context, exc)
        return
    if isinstance(exc, httpx.RequestError):
        logger.warning("%s — Ubetter request error: %s", context, exc)
        return
    logger.exception("%s — failed: %s", context, exc)


@router.get("/devices")
async def get_devices_route():
    if not ubetter_configured():
        missing = ubetter_missing_env_names()
        logger.warning(
            "GET /api/ubetter/devices — not configured (missing: %s)",
            ", ".join(missing) if missing else "UBETTER_*",
        )
        return JSONResponse(
            content={"configured": False, "items": []},
            headers=_NO_STORE_CACHE,
        )
    try:
        items = await list_devices()
        logger.info("GET /api/ubetter/devices — OK, %s device(s)", len(items))
        return JSONResponse(
            content={"configured": True, "items": items},
            headers=_NO_STORE_CACHE,
        )
    except UbetterAuthError as exc:
        logger.warning("GET /api/ubetter/devices — login failed (graceful empty list)")
        return JSONResponse(
            content={
                "configured": True,
                "items": [],
                "ubetterAuthFailed": True,
                "reason": "login_failed",
                "detail": str(exc)[:400],
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        _log_ubetter_route_error("GET /api/ubetter/devices", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/power-flow")
async def get_power_flow_route(
    sn: str = Query(
        ...,
        min_length=1,
        max_length=128,
        description="Device serial number from GET /api/ubetter/devices",
    ),
):
    if not ubetter_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "reason": "not_configured"},
            headers=_NO_STORE_CACHE,
        )
    try:
        body = await get_power_flow(sn)
        return JSONResponse(content=body, headers=_NO_STORE_CACHE)
    except UbetterAuthError as exc:
        _log_ubetter_route_error("GET /api/ubetter/power-flow", exc)
        return JSONResponse(
            content={
                "ok": False,
                "configured": True,
                "reason": "ubetter_login_failed",
                "detail": str(exc)[:400],
                "sn": (sn or "").strip() or None,
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        _log_ubetter_route_error("GET /api/ubetter/power-flow", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/device-summary")
async def get_device_summary_route(
    sn: str = Query(
        ...,
        min_length=1,
        max_length=128,
        description="Device serial number",
    ),
):
    if not ubetter_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "reason": "not_configured"},
            headers=_NO_STORE_CACHE,
        )
    try:
        body = await get_device_summary(sn)
        return JSONResponse(content=body, headers=_NO_STORE_CACHE)
    except UbetterAuthError as exc:
        _log_ubetter_route_error("GET /api/ubetter/device-summary", exc)
        return JSONResponse(
            content={
                "ok": False,
                "configured": True,
                "reason": "ubetter_login_failed",
                "detail": str(exc)[:400],
                "sn": (sn or "").strip() or None,
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        _log_ubetter_route_error("GET /api/ubetter/device-summary", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/run-strategy")
async def get_run_strategy_route(
    sn: str = Query(..., min_length=1, max_length=128, description="Device serial number"),
):
    if not ubetter_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "reason": "not_configured"},
            headers=_NO_STORE_CACHE,
        )
    try:
        body = await get_run_strategy(sn)
        return JSONResponse(content=body, headers=_NO_STORE_CACHE)
    except UbetterAuthError as exc:
        _log_ubetter_route_error("GET /api/ubetter/run-strategy", exc)
        return JSONResponse(
            content={"ok": False, "configured": True, "reason": "ubetter_login_failed", "detail": str(exc)[:400]},
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        _log_ubetter_route_error("GET /api/ubetter/run-strategy", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/run-strategy")
async def post_run_strategy_route(
    body: UbetterStrategySettingsBody,
    db: AsyncSession = Depends(get_db),
):
    """Write the V2.1 strategy block and power limits. Does not replace slots."""
    if not ubetter_command_password_ok(body.password):
        return JSONResponse(
            content={"ok": False, "reason": "bad_password", "detail": "Wrong password."},
            status_code=403,
            headers=_NO_STORE_CACHE,
        )
    if not ubetter_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "reason": "not_configured"},
            headers=_NO_STORE_CACHE,
        )
    try:
        result = await apply_run_strategy_settings(
            body.sn,
            strategy=body.strategy,
            charge_power_kw=body.chargePowerKw,
            discharge_power_kw=body.dischargePowerKw,
        )
        await _remember_sent_command(db, body.sn, result)
        status = 200 if result.get("ok") else 409
        return JSONResponse(content=result, status_code=status, headers=_NO_STORE_CACHE)
    except UbetterAuthError as exc:
        _log_ubetter_route_error("POST /api/ubetter/run-strategy", exc)
        return JSONResponse(
            content={"ok": False, "configured": True, "reason": "ubetter_login_failed", "detail": str(exc)[:400]},
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        _log_ubetter_route_error("POST /api/ubetter/run-strategy", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/charge")
async def post_charge_route(
    body: UbetterChargeBody,
    db: AsyncSession = Depends(get_db),
):
    """Charge via Open API run-strategy. Keeps the strategy already set."""
    if not ubetter_command_password_ok(body.password):
        return JSONResponse(
            content={"ok": False, "reason": "bad_password", "detail": "Wrong password."},
            status_code=403,
            headers=_NO_STORE_CACHE,
        )
    if not ubetter_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "reason": "not_configured"},
            headers=_NO_STORE_CACHE,
        )
    try:
        result = await start_manual_charge(
            body.sn,
            charge_soc_percent=body.chargeSocPercent,
            discharge_soc_percent=body.dischargeSocPercent,
            power_kw=body.powerKw,
            charge_power_kw=body.chargePowerKw,
            discharge_power_kw=body.dischargePowerKw,
        )
        await _remember_sent_command(db, body.sn, result)
        status = 200 if result.get("ok") else 409
        return JSONResponse(content=result, status_code=status, headers=_NO_STORE_CACHE)
    except UbetterAuthError as exc:
        _log_ubetter_route_error("POST /api/ubetter/charge", exc)
        return JSONResponse(
            content={"ok": False, "configured": True, "reason": "ubetter_login_failed", "detail": str(exc)[:400]},
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        _log_ubetter_route_error("POST /api/ubetter/charge", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/discharge")
async def post_discharge_route(
    body: UbetterDischargeBody,
    db: AsyncSession = Depends(get_db),
):
    """Discharge via Open API run-strategy. Keeps the strategy already set."""
    if not ubetter_command_password_ok(body.password):
        return JSONResponse(
            content={"ok": False, "reason": "bad_password", "detail": "Wrong password."},
            status_code=403,
            headers=_NO_STORE_CACHE,
        )
    if not ubetter_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "reason": "not_configured"},
            headers=_NO_STORE_CACHE,
        )
    try:
        result = await start_manual_discharge(
            body.sn,
            discharge_soc_percent=body.dischargeSocPercent,
            charge_soc_percent=body.chargeSocPercent,
            power_kw=body.powerKw,
            charge_power_kw=body.chargePowerKw,
            discharge_power_kw=body.dischargePowerKw,
        )
        await _remember_sent_command(db, body.sn, result)
        status = 200 if result.get("ok") else 409
        return JSONResponse(content=result, status_code=status, headers=_NO_STORE_CACHE)
    except UbetterAuthError as exc:
        _log_ubetter_route_error("POST /api/ubetter/discharge", exc)
        return JSONResponse(
            content={"ok": False, "configured": True, "reason": "ubetter_login_failed", "detail": str(exc)[:400]},
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        _log_ubetter_route_error("POST /api/ubetter/discharge", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/events")
async def get_events_route(
    sn: str = Query(..., min_length=1, max_length=128, description="Ubetter device serial number"),
    hours: int = Query(168, ge=1, le=720, description="How far back to list stored alarms"),
    kind: str = Query("", max_length=16, description="command returns stored commands and skips the cloud alarm sync"),
    db: AsyncSession = Depends(get_db),
):
    """Alarm log from ubetter_event. The live faultList is stored before the list is returned."""
    if not ubetter_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "items": [], "total": 0},
            headers=_NO_STORE_CACHE,
        )
    device_sn = sn.strip()
    commands_only = kind.strip() == "command"
    if not commands_only:
        try:
            await sync_device_alarms_from_cloud(db, device_sn)
            await db.commit()
        except Exception as exc:
            await db.rollback()
            _log_ubetter_route_error("GET /api/ubetter/events sync", exc)
    try:
        items = await list_stored_events(
            db,
            device_sn,
            hours=hours,
            alarm_source="command" if commands_only else None,
        )
    except Exception as exc:
        logger.exception("GET /api/ubetter/events — failed sn=%s: %s", device_sn, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "sn": device_sn,
            "total": len(items),
            "items": items,
        },
        headers=_NO_STORE_CACHE,
    )


@router.get("/soc-history-day")
async def get_soc_history_day_route(
    sn: str = Query(
        ...,
        min_length=1,
        max_length=128,
        description="Ubetter device serial number",
    ),
    date: str = Query(
        ...,
        min_length=10,
        max_length=10,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Calendar day YYYY-MM-DD (Europe/Kyiv boundaries)",
    ),
    db: AsyncSession = Depends(get_db),
):
    """Mean SoC / grid / PV / load per Kyiv hour from ubetter_power_sample (5-min buckets)."""
    if not ubetter_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "sn": sn,
                "date": date,
                "hourlySocPercent": [None] * 24,
                "hourlyGridPowerW": [None] * 24,
                "hourlyGridFrequencyHz": [None] * 24,
                "hourlyPvKwh": [None] * 24,
                "hourlyLoadKwh": [None] * 24,
                "hourlyOffGrid": [None] * 24,
            },
            headers=_NO_STORE_CACHE,
        )
    try:
        trade_day = date_cls.fromisoformat(date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; use YYYY-MM-DD") from exc
    try:
        (
            hourly_soc,
            hourly_grid_w,
            hourly_grid_hz,
            hourly_pv_kwh,
            hourly_load_kwh,
            hourly_off_grid,
        ) = await hourly_device_history_for_kyiv_day(db, sn, trade_day)
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "sn": sn,
                "date": date,
                "hourlySocPercent": hourly_soc,
                "hourlyGridPowerW": hourly_grid_w,
                "hourlyGridFrequencyHz": hourly_grid_hz,
                "hourlyPvKwh": hourly_pv_kwh,
                "hourlyLoadKwh": hourly_load_kwh,
                "hourlyOffGrid": hourly_off_grid,
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("GET /api/ubetter/soc-history-day — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/power-snapshot")
async def post_power_snapshot_route(db: AsyncSession = Depends(get_db)):
    """Manual trigger: fetch live Ubetter metrics and upsert current 5-min bucket."""
    if not ubetter_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "reason": "not_configured"},
            headers=_NO_STORE_CACHE,
        )
    try:
        n = await run_ubetter_power_snapshot(db)
        await db.commit()
        return JSONResponse(content={"ok": True, "configured": True, "rowsUpserted": n}, headers=_NO_STORE_CACHE)
    except Exception as exc:
        logger.exception("POST /api/ubetter/power-snapshot — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/soc-history-totals")
async def get_soc_history_totals_route(
    sn: str = Query(..., min_length=1, max_length=128, description="Ubetter device serial number"),
    period: SocHistoryPeriod = Query(
        "day",
        description="Aggregation period: day, month, or year (Kyiv calendar boundaries).",
    ),
    date: str = Query(
        ...,
        min_length=10,
        max_length=10,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Anchor calendar day YYYY-MM-DD (Kyiv).",
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Open EMS consumption/PV/import from ``ubetter_power_sample``, plus Ubetter cloud
    charge/discharge for the same day/month/year (``ubetterCloud``).
    """
    if not ubetter_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "sn": sn,
                "period": period,
                "date": date,
                "consumptionKwh": None,
                "generationKwh": None,
                "importKwh": None,
                "daysRequested": 0,
                "daysWithData": 0,
                "ubetterCloud": None,
                "ubetterCloudError": False,
            },
            headers=_NO_STORE_CACHE,
        )
    try:
        anchor_day = date_cls.fromisoformat(date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; use YYYY-MM-DD") from exc

    device_sn = sn.strip()
    period_days = _period_dates_kyiv(period, anchor_day)
    sum_cons = 0.0
    sum_gen = 0.0
    sum_import = 0.0
    any_cons = False
    any_gen = False
    any_import = False
    days_with_data = 0
    try:
        for day in period_days:
            (
                _soc,
                hourly_grid_w,
                _freq,
                hourly_pv_kwh,
                hourly_load_kwh,
                _off,
            ) = await hourly_device_history_for_kyiv_day(db, device_sn, day)
            day_has_data = False
            cons, has_cons = _sum_from_hourly_arr(hourly_load_kwh)
            if has_cons and cons is not None:
                sum_cons += cons
                any_cons = True
                day_has_data = True
            gen, has_gen = _sum_from_hourly_arr(hourly_pv_kwh)
            if has_gen and gen is not None:
                sum_gen += gen
                any_gen = True
                day_has_data = True
            imp, has_imp = _sum_grid_import_kwh(hourly_grid_w)
            if has_imp and imp is not None:
                sum_import += imp
                any_import = True
                day_has_data = True
            if day_has_data:
                days_with_data += 1
    except Exception as exc:
        logger.exception("GET /api/ubetter/soc-history-totals — Open EMS samples failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    ubetter_cloud = None
    ubetter_cloud_error = False
    try:
        year = f"{anchor_day.year:04d}"
        month = f"{anchor_day.month:02d}"
        if period == "day":
            energy_body = await get_energy(device_sn, year=year, month=month)
        elif period == "month":
            energy_body = await get_energy(device_sn, year=year)
        else:
            energy_body = await get_energy(device_sn)
        if not energy_body.get("ok"):
            ubetter_cloud_error = True
        else:
            ubetter_cloud = pick_energy_cloud_totals(
                energy_body.get("items"),
                period=period,
                anchor_day=anchor_day,
            )
    except Exception as exc:
        _log_ubetter_route_error("GET /api/ubetter/soc-history-totals cloud energy", exc)
        ubetter_cloud_error = True

    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "sn": device_sn,
            "period": period,
            "date": date,
            "consumptionKwh": sum_cons if any_cons else None,
            "generationKwh": sum_gen if any_gen else None,
            "importKwh": sum_import if any_import else None,
            "daysRequested": len(period_days),
            "daysWithData": days_with_data,
            "ubetterCloud": ubetter_cloud,
            "ubetterCloudError": ubetter_cloud_error,
        },
        headers=_NO_STORE_CACHE,
    )


@router.get("/energy")
async def get_energy_route(
    sn: str = Query(..., min_length=1, max_length=128, description="Device serial number"),
    year: Optional[str] = Query(None, min_length=4, max_length=4, description="Year, e.g. 2026"),
    month: Optional[str] = Query(None, min_length=2, max_length=2, description="Month, e.g. 06"),
):
    if not ubetter_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "reason": "not_configured"},
            headers=_NO_STORE_CACHE,
        )
    try:
        body = await get_energy(sn, year=year, month=month)
        return JSONResponse(content=body, headers=_NO_STORE_CACHE)
    except UbetterAuthError as exc:
        _log_ubetter_route_error("GET /api/ubetter/energy", exc)
        return JSONResponse(
            content={
                "ok": False,
                "configured": True,
                "reason": "ubetter_login_failed",
                "detail": str(exc)[:400],
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        _log_ubetter_route_error("GET /api/ubetter/energy", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

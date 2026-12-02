"""Expose Deye inverter list for the Power flow UI (server-side token; no secrets in browser)."""

import asyncio
import logging
import uuid
from datetime import date as date_cls
from datetime import datetime
from datetime import timedelta
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import async_session_factory, get_db
from app.deye_battery_capacity_service import fleet_battery_capacity_summary
from app.deye_manual_discharge_store import persist_manual_discharge_session_from_api_result
from app.deye_manual_limits import apply_manual_power_limits, kw_to_watts, read_manual_power_limits
from app.askoe_export import ASKOE_PAYMENT_DESCRIPTION, build_askoe_for_period
from app.deye_energy_backfill_payment import (
    BACKFILL_UAH_PER_DAY,
    access_password_ok,
    backfill_amount_uah,
    create_backfill_invoice,
    is_backfill_free_enabled,
    with_query as backfill_with_query,
)
from app.deye_energy_backfill_service import backfill_device_period, period_dates_kyiv
from app.rdn_consultation_payment import fetch_invoice_status
from app.deye_command_log import list_deye_commands, record_deye_command
from app.deye_api import (
    assert_deye_write_pin,
    assert_inverter_owned,
    charge_soc_delta_then_zero_export_ct,
    deye_configured,
    deye_missing_env_names,
    discharge_soc_delta_then_zero_export_ct,
    DeyeInverterOrderError,
    fetch_device_alerts,
    fetch_device_soc_percent,
    fetch_device_station_history_energy,
    get_inverter_station_coordinates,
    get_device_live_status,
    get_device_off_grid,
    get_display_soc_percent_cached,
    get_live_metrics_cached,
    get_live_metrics_with_source_cached,
    get_soc_map_cached,
    list_inverter_devices,
    read_smart_load_config,
    set_gen_port_on_grid_always_on,
    on_grid_always_on_from_deye_order,
    station_cluster_device_sns,
)
from app.deye_low_dam_charge_service import (
    get_charge_soc_delta_stored,
    get_low_dam_charge_pref,
    set_low_dam_charge_from_ui,
)
from app.deye_night_charge_service import get_night_charge_pref, set_night_charge_from_ui
from app.deye_self_consumption_auto_dam_service import (
    get_self_consumption_auto_dam_pref,
    set_self_consumption_auto_dam_from_ui,
    sync_self_consumption_auto_dam_for_device,
)
from app.deye_self_consumption_service import (
    get_self_consumption_pref,
    set_self_consumption_from_ui,
)
from app.deye_smart_load_service import (
    get_smart_load_pref,
    set_smart_load_from_ui,
)
from app.deye_smart_load_state import (
    get_gen_on_grid_always_on,
    set_gen_on_grid_always_on as set_gen_on_grid_state,
)
from app.deye_peak_auto_service import (
    get_discharge_soc_delta_stored,
    get_peak_auto_pref,
    resolve_stored_discharge_delta_points,
    set_peak_auto_from_ui,
)
from app.deye_roi_capex_service import (
    get_roi_capex,
    get_roi_capex_map_for_devices,
    period_start_utc_from_kyiv_calendar_date,
    upsert_roi_capex,
)
from app.deye_roi_service import (
    compute_roi_pv_kwh_and_value_uah,
    compute_roi_pv_kwh_and_value_uah_cluster,
    compute_roi_pv_kwh_and_value_uah_previous_kyiv_month,
    compute_roi_pv_kwh_and_value_uah_previous_kyiv_month_cluster,
)
from app.deye_soc_service import (
    hourly_inverter_history_for_kyiv_day,
    hourly_inverter_history_for_kyiv_day_cluster,
    hourly_off_grid_for_kyiv_day,
    kyiv_day_has_energy_backfill,
    prefer_hourly_energy_for_day,
)
from app.solar_clear_sky import kyiv_day_hourly_clear_sky_weights
from app.solar_forecast_open_meteo import (
    fetch_today_tomorrow_insolation_forecast,
    fetch_hourly_insolation_by_day,
    fetch_tomorrow_insolation_percent,
)
from app import settings

logger = logging.getLogger(__name__)


async def _remember_deye_command(db: AsyncSession, sn: str, action: str, result: dict[str, Any]) -> None:
    """Store an accepted inverter command. A log failure must not undo the command."""
    try:
        await record_deye_command(db, sn, action=action, result=result)
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Deye command log failed sn=%s action=%s", sn, action)
logger.setLevel(logging.INFO)


async def _persist_manual_discharge_session(payload: dict[str, Any]) -> None:
    async with async_session_factory() as session:
        await persist_manual_discharge_session_from_api_result(session, payload)
        await session.commit()


router = APIRouter(prefix="/api/deye", tags=["deye"])

_NO_STORE_CACHE = {"Cache-Control": "no-store, max-age=0, must-revalidate"}

_KYIV_TZ = ZoneInfo("Europe/Kiev")


def _deye_debug_responses() -> bool:
    """Local ./run-local.sh (OPEN_EMS_SERVE_SPA=0): expose raw Deye order payloads in JSON."""
    return not settings.OPEN_EMS_SERVE_SPA


def _deye_order_payload_for_client(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {"value": data}
    keys = (
        "orderId",
        "status",
        "code",
        "msg",
        "success",
        "orderResult",
        "analysisResult",
        "error",
        "requestId",
        "connectionStatus",
        "collectionTime",
    )
    return {k: data[k] for k in keys if k in data}


def _deye_client_error_payload(
    exc: BaseException,
    deye_order: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Structured Deye block for API error JSON (all environments, not debug-only)."""
    order = deye_order
    if isinstance(exc, DeyeInverterOrderError) and exc.deye_order:
        order = exc.deye_order
    payload: dict[str, Any] = {"error": str(exc)}
    if isinstance(order, dict):
        for key, value in _deye_order_payload_for_client(order).items():
            if key not in payload:
                payload[key] = value
    return payload


_MAX_INVERTER_SOCS = 200

DischargeSocDeltaPctOption = Literal[
    0, 1, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95
]
ChargeSocDeltaPctOption = Literal[
    2, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100
]
SocHistoryPeriod = Literal["day", "month", "year"]


class InverterSocsBody(BaseModel):
    deviceSns: list[str] = Field(default_factory=list, max_length=_MAX_INVERTER_SOCS)


class Discharge2PctBody(BaseModel):
    """socDeltaPercent: optional; when omitted, uses stored per-device target SoC % (resolved to a delta at run time).

    Manual discharge accepts 1–100 percentage points (explicit delta in percentage points).

    respondAfterStart: return immediately after the inverter accepts the command; polling + restore run in background.
    """

    deviceSn: str = Field(..., min_length=6, max_length=64)
    socDeltaPercent: Optional[float] = Field(
        default=None,
        ge=1,
        le=100,
        description="SoC drop in percentage points (1–100). Peak-auto prefs: target SoC 0–95 step 5, or 1 (%).",
    )
    respondAfterStart: bool = False
    pin: Optional[str] = Field(default=None, max_length=12)


class PeakAutoDischargeBody(BaseModel):
    deviceSn: str = Field(..., min_length=6, max_length=64)
    enabled: bool
    dischargeSocDeltaPct: DischargeSocDeltaPctOption = 80
    pin: Optional[str] = Field(default=None, max_length=12)


class ManualPowerLimitsBody(BaseModel):
    """Explicit manual limits. Omitted fields are left unchanged on the inverter."""

    deviceSn: str = Field(..., min_length=6, max_length=64)
    maxSolarPowerKw: Optional[float] = Field(default=None, ge=0.5, le=200)
    maxChargePowerKw: Optional[float] = Field(default=None, ge=0.5, le=200)
    maxDischargePowerKw: Optional[float] = Field(default=None, ge=0.5, le=200)
    pin: Optional[str] = Field(default=None, max_length=12)


class Charge2PctBody(BaseModel):
    """socDeltaPercent: optional; when omitted, uses stored per-device prefs (default 10)."""

    deviceSn: str = Field(..., min_length=6, max_length=64)
    socDeltaPercent: Optional[ChargeSocDeltaPctOption] = None
    respondAfterStart: bool = False
    pin: Optional[str] = Field(default=None, max_length=12)


class LowDamChargeBody(BaseModel):
    deviceSn: str = Field(..., min_length=6, max_length=64)
    enabled: bool
    chargeSocDeltaPct: ChargeSocDeltaPctOption = 10
    pin: Optional[str] = Field(default=None, max_length=12)


class NightChargeBody(BaseModel):
    deviceSn: str = Field(..., min_length=6, max_length=64)
    enabled: bool
    chargeSocDeltaPct: ChargeSocDeltaPctOption = 10
    pin: Optional[str] = Field(default=None, max_length=12)


class SelfConsumptionBody(BaseModel):
    deviceSn: str = Field(..., min_length=6, max_length=64)
    enabled: bool
    pin: Optional[str] = Field(default=None, max_length=12)


class SelfConsumptionAutoDamBody(BaseModel):
    deviceSn: str = Field(..., min_length=6, max_length=64)
    enabled: bool
    pin: Optional[str] = Field(default=None, max_length=12)


class SmartLoadBody(BaseModel):
    deviceSn: str = Field(..., min_length=6, max_length=64)
    enabled: bool
    pin: Optional[str] = Field(default=None, max_length=12)


class SmartLoadGenPortBody(BaseModel):
    """Debug: write Gen port On Grid always on directly to Deye (not DB pref only)."""

    deviceSn: str = Field(..., min_length=6, max_length=64)
    enabled: bool
    pin: Optional[str] = Field(default=None, max_length=12)


class RoiSettingsBody(BaseModel):
    deviceSn: str = Field(..., min_length=6, max_length=64)
    capexUsd: float = Field(..., gt=0, le=1e12)
    pin: Optional[str] = Field(default=None, max_length=12)
    periodStartDate: Optional[str] = Field(
        default=None,
        max_length=10,
        description="YYYY-MM-DD Kyiv calendar day; ROI starts at Kyiv midnight. Omit for current UTC time.",
    )


class EnergyBackfillBody(BaseModel):
    deviceSn: str = Field(..., min_length=6, max_length=64)
    period: SocHistoryPeriod = "day"
    date: str = Field(
        ...,
        min_length=10,
        max_length=10,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Anchor calendar day YYYY-MM-DD (Kyiv).",
    )
    pin: Optional[str] = Field(default=None, max_length=12)
    paymentId: Optional[str] = Field(
        default=None,
        max_length=64,
        description="Paid Monobank payment id for this period (required unless accessPassword).",
    )
    accessPassword: Optional[str] = Field(
        default=None,
        max_length=64,
        description="Special access password that skips payment.",
    )


class EnergyBackfillPayBody(BaseModel):
    deviceSn: str = Field(..., min_length=6, max_length=64)
    period: SocHistoryPeriod = "day"
    date: str = Field(
        ...,
        min_length=10,
        max_length=10,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    redirectUrl: str = Field(..., min_length=8, max_length=2000)
    pin: Optional[str] = Field(default=None, max_length=12)


# In-memory backfill job registry (single-process; lost on restart).
_backfill_jobs: dict[str, dict[str, Any]] = {}
_backfill_active_by_station: dict[str, str] = {}
_backfill_jobs_lock = asyncio.Lock()
# Paid entitlements: payment_id → metadata (consumed when backfill starts).
_backfill_payments: dict[str, dict[str, Any]] = {}
_askoe_payments: dict[str, dict[str, Any]] = {}
_BACKFILL_SUCCESS = frozenset({"SUCCESS"})


def _backfill_quote(period: SocHistoryPeriod, date_iso: str) -> dict[str, Any]:
    anchor = date_cls.fromisoformat(date_iso)
    days = _period_dates_kyiv(period, anchor)
    days_count = len(days)
    amount = backfill_amount_uah(days_count)
    return {
        "period": period,
        "date": date_iso,
        "daysCount": days_count,
        "uahPerDay": BACKFILL_UAH_PER_DAY,
        "amountUah": amount,
    }


def _consume_backfill_payment(
    payment_id: Optional[str],
    *,
    device_sn: str,
    period: str,
    date_iso: str,
) -> None:
    """Require a successful unused payment matching this backfill scope."""
    pid = (payment_id or "").strip()
    if not pid:
        raise HTTPException(status_code=402, detail="payment_required")
    row = _backfill_payments.get(pid)
    if row is None:
        raise HTTPException(status_code=402, detail="payment_not_found")
    if row.get("consumed"):
        raise HTTPException(status_code=402, detail="payment_already_used")
    status = str(row.get("status") or "").upper()
    if status not in _BACKFILL_SUCCESS:
        raise HTTPException(status_code=402, detail="payment_not_paid")
    if (
        str(row.get("deviceSn") or "") != device_sn
        or str(row.get("period") or "") != period
        or str(row.get("date") or "") != date_iso
    ):
        raise HTTPException(status_code=402, detail="payment_scope_mismatch")
    expected_days = int(row.get("daysCount") or 0)
    actual_days = len(_period_dates_kyiv(period, date_cls.fromisoformat(date_iso)))  # type: ignore[arg-type]
    if expected_days and expected_days != actual_days:
        raise HTTPException(status_code=402, detail="payment_days_mismatch")
    row["consumed"] = True


async def _refresh_backfill_payment_status(payment_id: str) -> dict[str, Any]:
    row = _backfill_payments.get(payment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="payment not found")
    if str(row.get("status") or "").upper() not in _BACKFILL_SUCCESS:
        invoice_id = str(row.get("invoiceId") or "")
        if invoice_id.startswith("local-test-"):
            row["status"] = "SUCCESS"
        else:
            remote = await asyncio.to_thread(fetch_invoice_status, invoice_id)
            if remote:
                row["status"] = remote
    return row


def _backfill_job_public(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "jobId": job.get("jobId"),
        "status": job.get("status"),
        "deviceSn": job.get("deviceSn"),
        "period": job.get("period"),
        "date": job.get("date"),
        "daysDone": job.get("daysDone", 0),
        "daysTotal": job.get("daysTotal", 0),
        "rowsWritten": job.get("rowsWritten"),
        "error": job.get("error"),
    }


async def _run_energy_backfill_job(
    job_id: str,
    station_key: str,
    device_sn: str,
    period: str,
    date_iso: str,
) -> None:
    try:
        async with async_session_factory() as session:

            def _progress(done: int, total: int) -> None:
                job = _backfill_jobs.get(job_id)
                if job is not None:
                    job["daysDone"] = done
                    job["daysTotal"] = total

            result = await backfill_device_period(
                session,
                device_sn,
                period,
                date_iso,
                progress_cb=_progress,
            )
        job = _backfill_jobs.get(job_id)
        if job is not None:
            job["status"] = "done"
            job["daysDone"] = result.get("daysDone", job.get("daysDone", 0))
            job["daysTotal"] = result.get("daysTotal", job.get("daysTotal", 0))
            job["rowsWritten"] = result.get("rowsWritten")
            job["error"] = None
    except Exception as exc:
        logger.exception("energy-backfill job %s failed: %s", job_id, exc)
        job = _backfill_jobs.get(job_id)
        if job is not None:
            job["status"] = "error"
            job["error"] = str(exc)
    finally:
        async with _backfill_jobs_lock:
            if _backfill_active_by_station.get(station_key) == job_id:
                _backfill_active_by_station.pop(station_key, None)


def _period_dates_kyiv(period: SocHistoryPeriod, anchor_day: date_cls) -> list[date_cls]:
    return period_dates_kyiv(period, anchor_day)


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
    hourly_import_kwh: Optional[list[Optional[float]]] = None,
) -> tuple[Optional[float], bool]:
    """Sum grid import kWh; prefer explicit override kWh when present for an hour."""
    total = 0.0
    has_any = False
    for i in range(24):
        ovr = None
        if hourly_import_kwh is not None and i < len(hourly_import_kwh):
            ovr = hourly_import_kwh[i]
        if ovr is not None:
            try:
                total += max(0.0, float(ovr))
                has_any = True
            except (TypeError, ValueError):
                pass
            continue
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


@router.get("/inverters")
async def get_inverters(db: AsyncSession = Depends(get_db)):
    """
    Inverters under your Deye Cloud plants (Open API /station/listWithDevice).
    Requires DEYE_* env vars; returns empty list when not configured.

    Each item may include ``capexUsd`` when ROI CAPEX is stored in ``deye_roi_capex``
    and ``capacityKwh`` from the last deep-discharge estimate (for the source dropdown).
    """
    if not deye_configured():
        missing = deye_missing_env_names()
        logger.warning(
            "GET /api/deye/inverters — not configured (missing: %s)",
            ", ".join(missing) if missing else "DEYE_*",
        )
        return JSONResponse(
            content={"configured": False, "items": []},
            headers=_NO_STORE_CACHE,
        )
    try:
        items = await list_inverter_devices()
        sns = [str(it.get("deviceSn") or "").strip() for it in items if it.get("deviceSn")]
        try:
            capex_map = await get_roi_capex_map_for_devices(db, sns)
            for it in items:
                sn = str(it.get("deviceSn") or "").strip()
                if sn:
                    it["capexUsd"] = capex_map.get(sn)
        except Exception:
            logger.exception("GET /api/deye/inverters — CAPEX merge failed; returning without capexUsd")
            for it in items:
                it["capexUsd"] = None
        try:
            summary = await fleet_battery_capacity_summary(db)
            capacity_map = summary.get("deviceCapacitiesKwh") or {}
            for it in items:
                sn = str(it.get("deviceSn") or "").strip()
                if not sn:
                    continue
                cap = capacity_map.get(sn)
                try:
                    cap_f = float(cap) if cap is not None else None
                except (TypeError, ValueError):
                    cap_f = None
                it["capacityKwh"] = round(cap_f, 1) if cap_f is not None and cap_f > 0 else None
        except Exception:
            logger.exception("GET /api/deye/inverters — capacity merge failed; returning without capacityKwh")
            for it in items:
                it["capacityKwh"] = None
        logger.info("GET /api/deye/inverters — OK, %s inverter(s)", len(items))
        return JSONResponse(
            content={"configured": True, "items": items},
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("GET /api/deye/inverters — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/soc")
async def get_inverter_soc(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial (same as dropdown deviceSn)",
    ),
):
    """Battery SoC % from POST /device/latest (Open API), when DEYE_* is configured."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "socPercent": None},
            headers=_NO_STORE_CACHE,
        )
    try:
        soc = await fetch_device_soc_percent(deviceSn)
        if soc is None:
            return JSONResponse(
                content={
                    "ok": False,
                    "configured": True,
                    "socPercent": None,
                    "detail": "SOC not available for this device",
                },
                headers=_NO_STORE_CACHE,
            )
        return JSONResponse(
            content={"ok": True, "configured": True, "socPercent": soc},
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("GET /api/deye/soc — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/soc-history-day")
async def get_soc_history_day(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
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
    """
    Mean SoC % and mean grid power (W signed: + import, − export) per Kyiv local hour from deye_soc_sample.

    For configured balance-site serials (see app.deye_flow_balance), hourly grid is derived from stored
    load/PV/battery samples when all three exist: grid = load − 2×PV − battery (same as Power flow).

    ``hourlyPvKwh`` / ``hourlyLoadKwh`` are approximate kWh per hour from mean W in that hour
    (needs balance-input columns + PV/load snapshots).
    """
    if not deye_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "deviceSn": deviceSn,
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
        cluster = await station_cluster_device_sns(deviceSn.strip())
        if len(cluster) > 1:
            hourly_soc, hourly_grid_w, hourly_grid_hz, hourly_pv_kwh, hourly_load_kwh, _ = (
                await hourly_inverter_history_for_kyiv_day_cluster(db, cluster, trade_day)
            )
        else:
            hourly_soc, hourly_grid_w, hourly_grid_hz, hourly_pv_kwh, hourly_load_kwh, _ = (
                await hourly_inverter_history_for_kyiv_day(db, deviceSn, trade_day)
            )
        hourly_off_grid = await hourly_off_grid_for_kyiv_day(db, cluster or [deviceSn.strip()], trade_day)
        energy_backfilled = False
        if prefer_hourly_energy_for_day(trade_day):
            energy_backfilled = await kyiv_day_has_energy_backfill(
                db, cluster or [deviceSn.strip()], trade_day
            )
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "deviceSn": deviceSn,
                "clusterDeviceSns": cluster,
                "date": date,
                "hourlySocPercent": hourly_soc,
                "hourlyGridPowerW": hourly_grid_w,
                "hourlyGridFrequencyHz": hourly_grid_hz,
                "hourlyPvKwh": hourly_pv_kwh,
                "hourlyLoadKwh": hourly_load_kwh,
                "hourlyOffGrid": hourly_off_grid,
                "energyBackfilled": energy_backfilled,
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("GET /api/deye/soc-history-day — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/soc-history-totals")
async def get_soc_history_totals(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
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
    """Consumption/PV/grid-import totals for a Kyiv day/month/year in one API request."""
    if not deye_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "deviceSn": deviceSn,
                "period": period,
                "date": date,
                "consumptionKwh": None,
                "generationKwh": None,
                "importKwh": None,
                "daysRequested": 0,
                "daysWithData": 0,
            },
            headers=_NO_STORE_CACHE,
        )
    try:
        anchor_day = date_cls.fromisoformat(date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; use YYYY-MM-DD") from exc
    try:
        cluster = await station_cluster_device_sns(deviceSn.strip())
        period_days = _period_dates_kyiv(period, anchor_day)
        sum_cons = 0.0
        sum_gen = 0.0
        sum_import = 0.0
        any_cons = False
        any_gen = False
        any_import = False
        days_with_data = 0
        for day in period_days:
            if len(cluster) > 1:
                (
                    _,
                    hourly_grid_w,
                    _,
                    hourly_pv_kwh,
                    hourly_load_kwh,
                    hourly_import_kwh,
                ) = await hourly_inverter_history_for_kyiv_day_cluster(db, cluster, day)
            else:
                (
                    _,
                    hourly_grid_w,
                    _,
                    hourly_pv_kwh,
                    hourly_load_kwh,
                    hourly_import_kwh,
                ) = await hourly_inverter_history_for_kyiv_day(db, deviceSn, day)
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
            imp, has_imp = _sum_grid_import_kwh(hourly_grid_w, hourly_import_kwh)
            if has_imp and imp is not None:
                sum_import += imp
                any_import = True
                day_has_data = True
            if day_has_data:
                days_with_data += 1
        deye_cloud = None
        deye_cloud_error = False
        try:
            deye_cloud = await fetch_device_station_history_energy(deviceSn.strip(), period, date)
        except Exception:
            logger.exception("GET /api/deye/soc-history-totals — Deye Cloud station/history failed")
            deye_cloud_error = True
        # Exact kWh when every completed day in the period has a Cloud backfill row.
        # The current Kyiv day is realtime 5-min samples, so a period that includes today is not exact.
        today_kyiv = datetime.now(_KYIV_TZ).date()
        completed_days = [day for day in period_days if prefer_hourly_energy_for_day(day, today=today_kyiv)]
        includes_today = any(day >= today_kyiv for day in period_days)
        energy_backfilled = False
        if completed_days and not includes_today:
            checks = [
                await kyiv_day_has_energy_backfill(db, cluster or [deviceSn.strip()], day)
                for day in completed_days
            ]
            energy_backfilled = bool(checks) and all(checks)
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "deviceSn": deviceSn,
                "clusterDeviceSns": cluster,
                "period": period,
                "date": date,
                "consumptionKwh": sum_cons if any_cons else None,
                "generationKwh": sum_gen if any_gen else None,
                "importKwh": sum_import if any_import else None,
                "daysRequested": len(period_days),
                "daysWithData": days_with_data,
                "energyBackfilled": energy_backfilled,
                "deyeCloud": deye_cloud,
                "deyeCloudError": deye_cloud_error,
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("GET /api/deye/soc-history-totals — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/energy-backfill/quote")
async def get_energy_backfill_quote(
    deviceSn: str = Query(..., min_length=6, max_length=32, pattern=r"^[0-9]+$"),
    period: SocHistoryPeriod = Query("day"),
    date: str = Query(..., min_length=10, max_length=10, pattern=r"^\d{4}-\d{2}-\d{2}$"),
) -> JSONResponse:
    """Price for backfilling the selected period (22 UAH × calendar days)."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False},
            status_code=503,
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        quote = _backfill_quote(period, date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; use YYYY-MM-DD") from exc
    if int(quote["daysCount"]) < 1:
        raise HTTPException(status_code=400, detail="no_days_in_period")
    # Prod always requires Monobank (or AA9220YD). Free only with DEYE_BACKFILL_ALLOW_FREE=1.
    payment_required = not is_backfill_free_enabled()
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "deviceSn": sn,
            "paymentRequired": payment_required,
            "localFreeEnabled": not payment_required,
            **quote,
        },
        headers=_NO_STORE_CACHE,
    )


class AskoeExportBody(BaseModel):
    deviceSn: str = Field(..., min_length=6, max_length=64)
    period: SocHistoryPeriod = "day"
    date: str = Field(..., min_length=10, max_length=10, pattern=r"^\d{4}-\d{2}-\d{2}$")
    paymentId: Optional[str] = Field(default=None, max_length=80)
    accessPassword: Optional[str] = Field(default=None, max_length=64)
    pin: Optional[str] = Field(default=None, max_length=64)


def _askoe_authorized(body: AskoeExportBody, sn: str) -> None:
    """Local free flag or the access password, otherwise a paid unused invoice."""
    if is_backfill_free_enabled():
        return
    if access_password_ok(body.accessPassword) or access_password_ok(body.pin):
        return
    pid = (body.paymentId or "").strip()
    row = _askoe_payments.get(pid)
    if row is None or row.get("consumed"):
        raise HTTPException(status_code=402, detail="payment_required")
    if str(row.get("status") or "").upper() not in _BACKFILL_SUCCESS:
        raise HTTPException(status_code=402, detail="payment_not_paid")
    if (
        str(row.get("deviceSn") or "") != sn
        or str(row.get("period") or "") != body.period
        or str(row.get("date") or "") != body.date
    ):
        raise HTTPException(status_code=402, detail="payment_scope_mismatch")
    row["consumed"] = True


@router.get("/askoe-export/quote")
async def get_askoe_export_quote(
    deviceSn: str = Query(..., min_length=6, max_length=64),
    period: SocHistoryPeriod = Query("day"),
    date: str = Query(..., min_length=10, max_length=10, pattern=r"^\d{4}-\d{2}-\d{2}$"),
) -> JSONResponse:
    """Price for an ASKOE workbook of the selected period (22 UAH × calendar days)."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False},
            status_code=503,
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        quote = _backfill_quote(period, date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; use YYYY-MM-DD") from exc
    if int(quote["daysCount"]) < 1:
        raise HTTPException(status_code=400, detail="no_days_in_period")
    payment_required = not is_backfill_free_enabled()
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "deviceSn": sn,
            "paymentRequired": payment_required,
            **quote,
        },
        headers=_NO_STORE_CACHE,
    )


@router.post("/askoe-export/pay")
async def post_askoe_export_pay(body: EnergyBackfillPayBody, request: Request) -> JSONResponse:
    """Monobank invoice for an ASKOE download. Same 22 UAH per day as energy backfill."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False},
            status_code=503,
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        quote = _backfill_quote(body.period, body.date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; use YYYY-MM-DD") from exc
    days_count = int(quote["daysCount"])
    amount_uah = int(quote["amountUah"])
    if days_count < 1 or amount_uah < 1:
        raise HTTPException(status_code=400, detail="no_days_in_period")
    payment_id = str(uuid.uuid4())
    redirect_url = backfill_with_query(body.redirectUrl, askoePayment=payment_id)
    host = (request.headers.get("x-forwarded-host") or request.url.hostname or "").split(",")[0].strip()
    webhook_url = None
    if host and host not in {"localhost", "127.0.0.1"}:
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
        webhook_url = f"{proto}://{host}/api/deye/energy-backfill/webhook"
    try:
        invoice = await asyncio.to_thread(
            create_backfill_invoice,
            amount_uah=amount_uah,
            days=days_count,
            redirect_url=redirect_url,
            reference=payment_id,
            webhook_url=webhook_url,
            description=ASKOE_PAYMENT_DESCRIPTION,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        logger.exception("askoe-export pay Monobank failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    invoice_id = str(invoice.get("invoiceId") or "").strip()
    page_url = str(invoice.get("pageUrl") or "").strip()
    if not invoice_id or not page_url:
        raise HTTPException(status_code=502, detail="Monobank invoice incomplete")
    _askoe_payments[payment_id] = {
        "paymentId": payment_id,
        "invoiceId": invoice_id,
        "status": "CREATED",
        "deviceSn": sn,
        "period": body.period,
        "date": body.date,
        "daysCount": days_count,
        "amountUah": amount_uah,
        "consumed": False,
        "pageUrl": page_url,
    }
    return JSONResponse(
        status_code=201,
        content={
            "ok": True,
            "paymentId": payment_id,
            "invoiceId": invoice_id,
            "pageUrl": page_url,
            "amountUah": amount_uah,
            "daysCount": days_count,
            "uahPerDay": BACKFILL_UAH_PER_DAY,
        },
        headers=_NO_STORE_CACHE,
    )


@router.get("/askoe-export/pay/{paymentId}")
async def get_askoe_export_payment(paymentId: str) -> JSONResponse:
    pid = str(paymentId or "").strip()
    row = _askoe_payments.get(pid)
    if row is None:
        raise HTTPException(status_code=404, detail="payment not found")
    if str(row.get("status") or "").upper() not in _BACKFILL_SUCCESS:
        invoice_id = str(row.get("invoiceId") or "")
        if invoice_id.startswith("local-test-"):
            row["status"] = "SUCCESS"
        else:
            remote = await asyncio.to_thread(fetch_invoice_status, invoice_id)
            if remote:
                row["status"] = remote
    return JSONResponse(
        content={
            "ok": True,
            "paymentId": pid,
            "status": row.get("status"),
            "deviceSn": row.get("deviceSn"),
            "period": row.get("period"),
            "date": row.get("date"),
            "amountUah": row.get("amountUah"),
            "daysCount": row.get("daysCount"),
        },
        headers=_NO_STORE_CACHE,
    )


@router.post("/askoe-export")
async def post_askoe_export(
    body: AskoeExportBody,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Download hourly consumption as an ASKOE xlsx. 22 UAH per calendar day."""
    if not deye_configured():
        raise HTTPException(status_code=503, detail="DEYE_* not set")
    sn = body.deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
        anchor = date_cls.fromisoformat(body.date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.paymentId:
        await get_askoe_export_payment(body.paymentId)
    _askoe_authorized(body, sn)
    try:
        blob, filename, _days = await build_askoe_for_period(db, sn, body.period, anchor)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=blob,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/energy-backfill/pay")
async def post_energy_backfill_pay(
    body: EnergyBackfillPayBody,
    request: Request,
) -> JSONResponse:
    """Create a Monobank invoice for the selected backfill period."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False},
            status_code=503,
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await assert_deye_write_pin(sn, body.pin)
    try:
        quote = _backfill_quote(body.period, body.date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; use YYYY-MM-DD") from exc
    days_count = int(quote["daysCount"])
    amount_uah = int(quote["amountUah"])
    if days_count < 1 or amount_uah < 1:
        raise HTTPException(status_code=400, detail="no_days_in_period")

    payment_id = str(uuid.uuid4())
    redirect_url = backfill_with_query(body.redirectUrl, deyeBackfillPayment=payment_id)
    host = (request.headers.get("x-forwarded-host") or request.url.hostname or "").split(",")[0].strip()
    webhook_url = None
    if host and host not in {"localhost", "127.0.0.1"}:
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
        webhook_url = f"{proto}://{host}/api/deye/energy-backfill/webhook"

    try:
        invoice = await asyncio.to_thread(
            create_backfill_invoice,
            amount_uah=amount_uah,
            days=days_count,
            redirect_url=redirect_url,
            reference=payment_id,
            webhook_url=webhook_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        logger.exception("energy-backfill pay Monobank failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    invoice_id = str(invoice.get("invoiceId") or "").strip()
    page_url = str(invoice.get("pageUrl") or "").strip()
    if not invoice_id or not page_url:
        raise HTTPException(status_code=502, detail="Monobank invoice incomplete")

    _backfill_payments[payment_id] = {
        "paymentId": payment_id,
        "invoiceId": invoice_id,
        "status": "CREATED",
        "deviceSn": sn,
        "period": body.period,
        "date": body.date,
        "daysCount": days_count,
        "amountUah": amount_uah,
        "uahPerDay": BACKFILL_UAH_PER_DAY,
        "consumed": False,
        "pageUrl": page_url,
    }
    return JSONResponse(
        status_code=201,
        content={
            "ok": True,
            "configured": True,
            "paymentId": payment_id,
            "invoiceId": invoice_id,
            "pageUrl": page_url,
            "amountUah": amount_uah,
            "daysCount": days_count,
            "uahPerDay": BACKFILL_UAH_PER_DAY,
        },
        headers=_NO_STORE_CACHE,
    )


@router.post("/energy-backfill/pay-test")
async def post_energy_backfill_pay_test(body: EnergyBackfillPayBody) -> JSONResponse:
    """Local-only: mark a backfill payment as SUCCESS without Monobank."""
    if not is_backfill_free_enabled():
        raise HTTPException(status_code=404, detail="not found")
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False},
            status_code=503,
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await assert_deye_write_pin(sn, body.pin)
    quote = _backfill_quote(body.period, body.date)
    days_count = int(quote["daysCount"])
    amount_uah = int(quote["amountUah"])
    if days_count < 1:
        raise HTTPException(status_code=400, detail="no_days_in_period")
    payment_id = str(uuid.uuid4())
    _backfill_payments[payment_id] = {
        "paymentId": payment_id,
        "invoiceId": f"local-test-{payment_id}",
        "status": "SUCCESS",
        "deviceSn": sn,
        "period": body.period,
        "date": body.date,
        "daysCount": days_count,
        "amountUah": amount_uah,
        "uahPerDay": BACKFILL_UAH_PER_DAY,
        "consumed": False,
        "pageUrl": None,
    }
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "paymentId": payment_id,
            "invoiceId": f"local-test-{payment_id}",
            "status": "SUCCESS",
            "amountUah": amount_uah,
            "daysCount": days_count,
            "uahPerDay": BACKFILL_UAH_PER_DAY,
        },
        headers=_NO_STORE_CACHE,
    )


@router.get("/energy-backfill/pay/{paymentId}")
async def get_energy_backfill_payment(paymentId: str) -> JSONResponse:
    """Poll Monobank status for a backfill payment."""
    pid = str(paymentId or "").strip()
    row = await _refresh_backfill_payment_status(pid)
    return JSONResponse(
        content={
            "ok": True,
            "paymentId": pid,
            "invoiceId": row.get("invoiceId"),
            "status": row.get("status"),
            "deviceSn": row.get("deviceSn"),
            "period": row.get("period"),
            "date": row.get("date"),
            "daysCount": row.get("daysCount"),
            "amountUah": row.get("amountUah"),
            "uahPerDay": row.get("uahPerDay"),
            "consumed": bool(row.get("consumed")),
        },
        headers=_NO_STORE_CACHE,
    )


@router.post("/energy-backfill/webhook")
async def post_energy_backfill_webhook(request: Request) -> JSONResponse:
    """Monobank webhook: mark payment SUCCESS when invoice pays."""
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    invoice_id = str(payload.get("invoiceId") or "").strip()
    status = str(payload.get("status") or "").upper()
    reference = str(payload.get("reference") or "").strip()
    stores = (_backfill_payments, _askoe_payments)
    if reference:
        for store in stores:
            if reference in store and status:
                store[reference]["status"] = status
    elif invoice_id:
        for store in stores:
            for row in store.values():
                if str(row.get("invoiceId") or "") == invoice_id and status:
                    row["status"] = status
                    break
    return JSONResponse(content={"ok": True}, headers=_NO_STORE_CACHE)


@router.post("/energy-backfill")
async def post_energy_backfill(body: EnergyBackfillBody) -> JSONResponse:
    """
    Start a background job that backfills hourly kWh from Deye Cloud into ``deye_hourly_energy``
    for the selected day/month/year (Kyiv calendar). Requires paid paymentId or accessPassword.
    """
    if not deye_configured():
        missing = deye_missing_env_names()
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "detail": "DEYE_* not set"
                + (f" (missing: {', '.join(missing)})" if missing else ""),
            },
            status_code=503,
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        date_cls.fromisoformat(body.date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; use YYYY-MM-DD") from exc

    # Local DEYE_BACKFILL_ALLOW_FREE=1: skip payment + inverter PIN. Otherwise require
    # access password (AA9220YD, also accepted from the pin field) or a paid paymentId.
    local_skip = is_backfill_free_enabled()
    access_ok = access_password_ok(body.accessPassword) or access_password_ok(body.pin)
    if not local_skip and not access_ok:
        await assert_deye_write_pin(sn, body.pin)
        pid = (body.paymentId or "").strip()
        if pid:
            await _refresh_backfill_payment_status(pid)
        _consume_backfill_payment(
            body.paymentId,
            device_sn=sn,
            period=body.period,
            date_iso=body.date,
        )

    cluster = await station_cluster_device_sns(sn)
    station_key = ",".join(cluster) if cluster else sn

    async with _backfill_jobs_lock:
        existing_id = _backfill_active_by_station.get(station_key)
        if existing_id:
            existing = _backfill_jobs.get(existing_id)
            if existing and existing.get("status") == "running":
                return JSONResponse(
                    status_code=202,
                    content={"ok": True, "configured": True, **_backfill_job_public(existing)},
                    headers=_NO_STORE_CACHE,
                )
        job_id = str(uuid.uuid4())
        days = _period_dates_kyiv(body.period, date_cls.fromisoformat(body.date))
        job = {
            "jobId": job_id,
            "status": "running",
            "deviceSn": sn,
            "period": body.period,
            "date": body.date,
            "daysDone": 0,
            "daysTotal": len(days),
            "rowsWritten": None,
            "error": None,
            "stationKey": station_key,
        }
        _backfill_jobs[job_id] = job
        _backfill_active_by_station[station_key] = job_id

    asyncio.create_task(
        _run_energy_backfill_job(job_id, station_key, sn, body.period, body.date)
    )
    return JSONResponse(
        status_code=202,
        content={"ok": True, "configured": True, **_backfill_job_public(job)},
        headers=_NO_STORE_CACHE,
    )


@router.get("/energy-backfill/job/{jobId}")
async def get_energy_backfill_job(jobId: str) -> JSONResponse:
    """Poll status of a Deye energy backfill job."""
    job = _backfill_jobs.get(str(jobId or "").strip())
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return JSONResponse(
        content={"ok": True, **_backfill_job_public(job)},
        headers=_NO_STORE_CACHE,
    )


@router.get("/roi-stats")
async def get_roi_stats(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
    startIso: str = Query(
        ...,
        min_length=8,
        max_length=64,
        description="ROI period start (ISO-8601, e.g. from Setup ROI statistics)",
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    ``totalValueUah`` is grid **arbitrage** UAH in the ROI window (import−export kWh per sample × DAM hourly
    UAH/kWh, Kyiv day/hour), not load-weighted DAM value.

    ``totalConsumptionKwh`` / ``totalPvKwh`` / ``dailyConsumptionKwh`` still describe load and PV (reference).

    ``previousMonth`` uses the same arbitrage formula for the previous Kyiv calendar month, intersected
    with [ROI start, now).
    """
    if not deye_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "detail": "deye_not_configured",
            },
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        cluster = await station_cluster_device_sns(sn)
        if len(cluster) > 1:
            data = await compute_roi_pv_kwh_and_value_uah_cluster(db, cluster, startIso)
            previous_month = await compute_roi_pv_kwh_and_value_uah_previous_kyiv_month_cluster(
                db, cluster, startIso
            )
        else:
            data = await compute_roi_pv_kwh_and_value_uah(db, sn, startIso)
            previous_month = await compute_roi_pv_kwh_and_value_uah_previous_kyiv_month(
                db, sn, startIso
            )
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "deviceSn": sn,
                "clusterDeviceSns": cluster,
                **data,
                "previousMonth": previous_month,
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("GET /api/deye/roi-stats — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/roi-settings")
async def get_roi_settings(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
    db: AsyncSession = Depends(get_db),
):
    """CAPEX (USD) and ROI period start from deye_roi_capex (Setup ROI statistics)."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False},
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        row = await get_roi_capex(db, sn)
        if row is None:
            return JSONResponse(
                content={"ok": True, "configured": True, "hasRow": False},
                headers=_NO_STORE_CACHE,
            )
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "hasRow": True,
                "capexUsd": row["capexUsd"],
                "periodStartIso": row["periodStartIso"],
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("GET /api/deye/roi-settings — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/roi-settings")
async def post_roi_settings(
    body: RoiSettingsBody,
    db: AsyncSession = Depends(get_db),
):
    """Save CAPEX and ROI period start (Kyiv calendar date or current UTC if omitted)."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False},
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await assert_deye_write_pin(sn, body.pin)
    period_start_override = None
    psd = (body.periodStartDate or "").strip()
    if psd:
        try:
            period_start_override = period_start_utc_from_kyiv_calendar_date(psd)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid periodStartDate; use YYYY-MM-DD",
            ) from None
    try:
        period_start = await upsert_roi_capex(db, sn, body.capexUsd, period_start_at=period_start_override)
        await db.commit()
        iso = period_start.isoformat().replace("+00:00", "Z")
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "capexUsd": body.capexUsd,
                "periodStartIso": iso,
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("POST /api/deye/roi-settings — failed: %s", exc)
        await db.rollback()
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/solar-insolation")
async def get_solar_insolation(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial; coordinates resolved server-side (not returned).",
    ),
) -> JSONResponse:
    """
    Today + tomorrow insolation (0–100 %) and today's cloud cover class (one Open-Meteo request).

    GPS is never sent to the browser.
    """
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "today": None, "tomorrow": None},
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    lat, lon = await get_inverter_station_coordinates(sn)
    if lat is None or lon is None:
        return JSONResponse(
            content={
                "ok": False,
                "configured": True,
                "today": None,
                "tomorrow": None,
                "detail": "no_station_coordinates",
            },
            headers=_NO_STORE_CACHE,
        )
    payload = await fetch_today_tomorrow_insolation_forecast(lat, lon)
    if payload is None:
        return JSONResponse(
            content={
                "ok": False,
                "configured": True,
                "today": None,
                "tomorrow": None,
                "detail": "forecast_unavailable",
            },
            headers=_NO_STORE_CACHE,
        )
    return JSONResponse(
        content={"ok": True, "configured": True, **payload},
        headers=_NO_STORE_CACHE,
    )


@router.get("/solar-insolation-hourly")
async def get_solar_insolation_hourly(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial; coordinates resolved server-side (not returned).",
    ),
) -> JSONResponse:
    """
    Hourly insolation bar chart for local today and tomorrow (Open-Meteo shortwave radiation).

    GPS is never sent to the browser; only normalized hourly bar levels are returned.
    """
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "today": None, "tomorrow": None},
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    lat, lon = await get_inverter_station_coordinates(sn)
    if lat is None or lon is None:
        return JSONResponse(
            content={
                "ok": False,
                "configured": True,
                "today": None,
                "tomorrow": None,
                "detail": "no_station_coordinates",
            },
            headers=_NO_STORE_CACHE,
        )
    payload = await fetch_hourly_insolation_by_day(lat, lon)
    if payload is None:
        return JSONResponse(
            content={
                "ok": False,
                "configured": True,
                "today": None,
                "tomorrow": None,
                "detail": "forecast_unavailable",
            },
            headers=_NO_STORE_CACHE,
        )
    return JSONResponse(
        content={"ok": True, "configured": True, **payload},
        headers=_NO_STORE_CACHE,
    )


@router.get("/clear-sky-hourly-shape")
async def get_clear_sky_hourly_shape(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial; coordinates resolved server-side (not returned).",
    ),
    trade_day: date_cls = Query(
        ...,
        alias="date",
        description="Kyiv calendar day (YYYY-MM-DD);24 weights for chart hours 1–24.",
    ),
) -> JSONResponse:
    """
    Relative clear-sky PV shape: 24 weights (≥0) for Kyiv-local hours from plant GPS and date.

    Used by the DAM chart to estimate clipped PV after SoC reaches ~100% (lost solar kWh / income).
    """
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "hourlyWeights": None},
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    lat, lon = await get_inverter_station_coordinates(sn)
    if lat is None or lon is None:
        return JSONResponse(
            content={
                "ok": False,
                "configured": True,
                "hourlyWeights": None,
                "detail": "no_station_coordinates",
            },
            headers=_NO_STORE_CACHE,
        )
    weights = kyiv_day_hourly_clear_sky_weights(float(lat), float(lon), trade_day)
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "date": trade_day.isoformat(),
            "hourlyWeights": weights,
        },
        headers=_NO_STORE_CACHE,
    )


@router.get("/solar-insolation-tomorrow")
async def get_solar_insolation_tomorrow(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial; coordinates resolved server-side from listWithDevice (not returned).",
    ),
) -> JSONResponse:
    """
    Tomorrow insolation index (0–100 %) from Open-Meteo for the plant/device location in Deye Cloud.

    GPS is never sent to the browser; only the percentage and optional local forecast date are returned.
    Prefer GET /solar-insolation when the UI needs today + tomorrow in one call.
    """
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "insolationPct": None},
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    try:
        await assert_inverter_owned(sn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    lat, lon = await get_inverter_station_coordinates(sn)
    if lat is None or lon is None:
        return JSONResponse(
            content={
                "ok": False,
                "configured": True,
                "insolationPct": None,
                "detail": "no_station_coordinates",
            },
            headers=_NO_STORE_CACHE,
        )
    pct, day = await fetch_tomorrow_insolation_percent(lat, lon)
    if pct is None:
        return JSONResponse(
            content={
                "ok": False,
                "configured": True,
                "insolationPct": None,
                "detail": "forecast_unavailable",
            },
            headers=_NO_STORE_CACHE,
        )
    return JSONResponse(
        content={"ok": True, "configured": True, "insolationPct": pct, "date": day},
        headers=_NO_STORE_CACHE,
    )


@router.get("/alerts")
async def get_device_alerts(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
    hours: int = Query(168, ge=1, le=720),
    kind: str = Query(
        "",
        max_length=16,
        description="command returns stored commands and skips the cloud alarm fetch",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Cloud alarms plus commands this app sent to the inverter."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "items": [], "total": 0},
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    if kind.strip() == "command":
        try:
            await assert_inverter_owned(sn)
            commands = await list_deye_commands(db, sn, hours=hours)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("GET /api/deye/alerts — command log failed sn=%s", sn)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "deviceSn": sn,
                "total": len(commands),
                "items": commands,
            },
            headers=_NO_STORE_CACHE,
        )
    try:
        await assert_inverter_owned(sn)
        data = await fetch_device_alerts(sn, hours=hours)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("GET /api/deye/alerts — failed sn=%s: %s", sn, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    try:
        commands = await list_deye_commands(db, sn, hours=hours)
    except Exception:
        logger.exception("GET /api/deye/alerts — command log failed sn=%s", sn)
        commands = []
    items = list(data["items"]) + commands
    items.sort(key=lambda item: -(item.get("startTime") or 0))
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "deviceSn": data["deviceSn"],
            "total": len(items),
            "items": items,
        },
        headers=_NO_STORE_CACHE,
    )


@router.get("/ess-power")
async def get_ess_power(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial (selected in Power flow UI)",
    ),
):
    """
    Live metrics from POST /device/latest (same response): batteryPowerW signed (positive = discharge),
    loadPowerW non-negative (home/AC load), pvPowerW non-negative (PV production),
    gridPowerW signed (positive import from grid, negative export). Cached ~25s.

    ``socPercent`` is the mean of per-inverter SoC on the plant (same figure as the DAM chart).
    Plant ``batterySOC`` from POST /station/latest is only a fallback when inverter SoC is missing.
    Per-inverter SoC remains on GET /soc and POST /inverter-socs for write commands.

    For multi-inverter (1 MWh-class) Deye stations where /device/latest omits power, values fall
    back to /station/latest plant totals — ``stationFallback=true`` and ``stationId`` mark such
    rows so the UI can dedupe them by station instead of summing N copies of the same plant total.
    """
    if not deye_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "batteryPowerW": None,
                "loadPowerW": None,
                "pvPowerW": None,
                "gridPowerW": None,
                "gridFrequencyHz": None,
                "socPercent": None,
                "stationId": None,
                "stationFallback": False,
                "collectionTime": None,
                "online": None,
                "offGrid": None,
            },
            headers=_NO_STORE_CACHE,
        )
    try:
        bat, load_w, pv_w, grid_w, grid_hz, station_id, station_fallback = (
            await get_live_metrics_with_source_cached(deviceSn)
        )
        soc = await get_display_soc_percent_cached(deviceSn)
        collection_time, online = await get_device_live_status(deviceSn)
        off_grid = await get_device_off_grid(deviceSn)
        logger.info(
            "GET /api/deye/ess-power — sn=%s batteryW=%s loadW=%s pvW=%s gridW=%s gridHz=%s soc=%s stationId=%s stationFallback=%s collectionTime=%s online=%s",
            deviceSn,
            bat,
            load_w,
            pv_w,
            grid_w,
            grid_hz,
            soc,
            station_id,
            station_fallback,
            collection_time,
            online,
        )
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "batteryPowerW": bat,
                "loadPowerW": load_w,
                "pvPowerW": pv_w,
                "gridPowerW": grid_w,
                "gridFrequencyHz": grid_hz,
                "socPercent": soc,
                "stationId": station_id,
                "stationFallback": bool(station_fallback),
                "collectionTime": collection_time,
                "online": online,
                "offGrid": off_grid,
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("GET /api/deye/ess-power — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/inverter-socs")
async def post_inverter_socs(body: InverterSocsBody):
    """
    Battery SoC % for many inverters; server-side TTL memory cache (5 min), batched Deye calls.
    """
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "items": []},
            headers=_NO_STORE_CACHE,
        )
    sns: list[str] = []
    seen: set[str] = set()
    for s in body.deviceSns[:_MAX_INVERTER_SOCS]:
        sn = str(s or "").strip()
        if len(sn) < 6 or len(sn) > 32 or not sn.isdigit():
            continue
        if sn not in seen:
            seen.add(sn)
            sns.append(sn)
    if not sns:
        return JSONResponse(
            content={"ok": True, "configured": True, "items": []},
            headers=_NO_STORE_CACHE,
        )
    try:
        m = await get_soc_map_cached(sns)
        items = []
        for sn in sns:
            collection_time, online = await get_device_live_status(sn)
            items.append(
                {
                    "deviceSn": sn,
                    "socPercent": m.get(sn),
                    "online": online,
                    "collectionTime": collection_time,
                }
            )
        logger.info("POST /api/deye/inverter-socs — OK, %s serial(s)", len(sns))
        return JSONResponse(
            content={"ok": True, "configured": True, "items": items},
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("POST /api/deye/inverter-socs — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/peak-auto-discharge")
async def get_peak_auto_discharge(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Per-device preference: backend auto discharge at Kyiv hour of today’s DAM price peak (DB)."""
    if not deye_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "enabled": False,
                "dischargeSocDeltaPct": 80,
            },
            headers=_NO_STORE_CACHE,
        )
    en, pct = await get_peak_auto_pref(db, deviceSn.strip())
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "deviceSn": deviceSn.strip(),
            "enabled": en,
            "dischargeSocDeltaPct": pct,
        },
        headers=_NO_STORE_CACHE,
    )


@router.post("/peak-auto-discharge")
async def post_peak_auto_discharge(
    body: PeakAutoDischargeBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Upsert preference; enabling checks device is in listWithDevice for this account."""
    if not deye_configured():
        missing = deye_missing_env_names()
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "enabled": False,
                "detail": "DEYE_* not set"
                + (f" (missing: {', '.join(missing)})" if missing else ""),
            },
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_deye_write_pin(sn, body.pin)
        await set_peak_auto_from_ui(db, sn, body.enabled, body.dischargeSocDeltaPct)
        await db.commit()
    except HTTPException:
        await db.rollback()
        raise
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        await db.rollback()
        logger.exception("POST /api/deye/peak-auto-discharge — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    content = {
        "ok": True,
        "configured": True,
        "deviceSn": sn,
        "enabled": body.enabled,
        "dischargeSocDeltaPct": body.dischargeSocDeltaPct,
    }
    await _remember_deye_command(db, sn, "peak-auto-discharge", content)
    return JSONResponse(content=content, headers=_NO_STORE_CACHE)


@router.get("/power-limits")
async def get_power_limits(deviceSn: str = Query(..., min_length=6, max_length=64)) -> JSONResponse:
    """Current maxSolarPower and battery charge/discharge limits (battery also as kW when voltage is known)."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "detail": "DEYE_* not set"},
            headers=_NO_STORE_CACHE,
        )
    try:
        view = await read_manual_power_limits(deviceSn.strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("GET /api/deye/power-limits — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return JSONResponse(content={"ok": True, "configured": True, **view}, headers=_NO_STORE_CACHE)


@router.post("/power-limits")
async def post_power_limits(
    body: ManualPowerLimitsBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Manual set: maxSolarPower (W) and battery max charge/discharge power (converted to current)."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "detail": "DEYE_* not set"},
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_deye_write_pin(sn, body.pin)
        applied = await apply_manual_power_limits(
            sn,
            max_solar_power_w=None if body.maxSolarPowerKw is None else kw_to_watts(body.maxSolarPowerKw),
            max_charge_power_w=None if body.maxChargePowerKw is None else kw_to_watts(body.maxChargePowerKw),
            max_discharge_power_w=None
            if body.maxDischargePowerKw is None
            else kw_to_watts(body.maxDischargePowerKw),
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("POST /api/deye/power-limits — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    content = {"ok": True, "configured": True, **applied}
    await _remember_deye_command(db, sn, "power-limits", content)
    return JSONResponse(content=content, headers=_NO_STORE_CACHE)


@router.post("/discharge-2pct")
async def post_discharge_2pct(
    body: Discharge2PctBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    Set Deye strategy to SELLING_FIRST, wait until SoC drops by socDeltaPercent (1–100 points) or timeout,
    then ZERO_EXPORT_TO_CT. If socDeltaPercent is omitted, uses stored per-device target SoC % (0–95).
    Overwrites device TOU template per Deye /strategy/dynamicControl (see Deye sample scripts).
    Long-running: ensure reverse-proxy read timeout > DEYE_DISCHARGE_SOC_TIMEOUT_SEC.
    """
    if not deye_configured():
        missing = deye_missing_env_names()
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "detail": "DEYE_* not set"
                + (f" (missing: {', '.join(missing)})" if missing else ""),
            },
            headers=_NO_STORE_CACHE,
        )
    try:
        sn = body.deviceSn.strip()
        await assert_deye_write_pin(sn, body.pin)
        delta = body.socDeltaPercent
        if delta is None:
            stored = await get_discharge_soc_delta_stored(db, sn)
            delta = await resolve_stored_discharge_delta_points(sn, int(stored))
        else:
            delta = float(delta)
        result = await discharge_soc_delta_then_zero_export_ct(
            sn,
            float(delta),
            return_after_start=body.respondAfterStart,
            on_export_session_complete=_persist_manual_discharge_session,
        )
        content = {"ok": True, "configured": True, **result}
        await _remember_deye_command(db, sn, "discharge", content)
        return JSONResponse(content=content, headers=_NO_STORE_CACHE)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("POST /api/deye/discharge-2pct — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/low-dam-charge")
async def get_low_dam_charge(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Per-device preference: auto charge at Kyiv hour of today's minimum DAM price (DB)."""
    if not deye_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "enabled": False,
                "chargeSocDeltaPct": 10,
            },
            headers=_NO_STORE_CACHE,
        )
    en, pct = await get_low_dam_charge_pref(db, deviceSn.strip())
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "deviceSn": deviceSn.strip(),
            "enabled": en,
            "chargeSocDeltaPct": pct,
        },
        headers=_NO_STORE_CACHE,
    )


@router.post("/low-dam-charge")
async def post_low_dam_charge(
    body: LowDamChargeBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Upsert low-DAM auto charge preference."""
    if not deye_configured():
        missing = deye_missing_env_names()
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "enabled": False,
                "detail": "DEYE_* not set"
                + (f" (missing: {', '.join(missing)})" if missing else ""),
            },
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_deye_write_pin(sn, body.pin)
        await set_low_dam_charge_from_ui(db, sn, body.enabled, body.chargeSocDeltaPct)
        await db.commit()
    except HTTPException:
        await db.rollback()
        raise
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        await db.rollback()
        logger.exception("POST /api/deye/low-dam-charge — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    content = {
        "ok": True,
        "configured": True,
        "deviceSn": sn,
        "enabled": body.enabled,
        "chargeSocDeltaPct": body.chargeSocDeltaPct,
    }
    await _remember_deye_command(db, sn, "low-dam-charge", content)
    return JSONResponse(content=content, headers=_NO_STORE_CACHE)


@router.get("/night-charge")
async def get_night_charge(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Per-device preference: auto charge during Kyiv 23:00–06:59 (Europe/Kyiv)."""
    if not deye_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "nightChargeEnabled": False,
                "chargeSocDeltaPct": 10,
            },
            headers=_NO_STORE_CACHE,
        )
    en, pct = await get_night_charge_pref(db, deviceSn.strip())
    sc = await get_self_consumption_pref(db, deviceSn.strip()) if en else False
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "deviceSn": deviceSn.strip(),
            "nightChargeEnabled": en,
            "chargeSocDeltaPct": pct,
            "selfConsumptionEnabled": bool(sc) if en else None,
        },
        headers=_NO_STORE_CACHE,
    )


@router.post("/night-charge")
async def post_night_charge(
    body: NightChargeBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Upsert night-window charge; enabling turns off peak + low DAM prefs and enables self-consumption."""
    if not deye_configured():
        missing = deye_missing_env_names()
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "nightChargeEnabled": False,
                "detail": "DEYE_* not set"
                + (f" (missing: {', '.join(missing)})" if missing else ""),
            },
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_deye_write_pin(sn, body.pin)
        snap = await set_night_charge_from_ui(db, sn, body.enabled, int(body.chargeSocDeltaPct))
        await db.commit()
    except HTTPException:
        await db.rollback()
        raise
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        await db.rollback()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        await db.rollback()
        logger.exception("POST /api/deye/night-charge — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    content = {
        "ok": True,
        "configured": True,
        "deviceSn": sn,
        **snap,
    }
    await _remember_deye_command(db, sn, "night-charge", content)
    return JSONResponse(content=content, headers=_NO_STORE_CACHE)


@router.post("/charge-2pct")
async def post_charge_2pct(
    body: Charge2PctBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    Charge battery toward higher SoC via dynamicControl (same long-running semantics as discharge).
    socDeltaPercent: 2, 10, 20, 50, or 100 — optional; uses stored per-device prefs when omitted.
    """
    if not deye_configured():
        missing = deye_missing_env_names()
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "detail": "DEYE_* not set"
                + (f" (missing: {', '.join(missing)})" if missing else ""),
            },
            headers=_NO_STORE_CACHE,
        )
    try:
        sn = body.deviceSn.strip()
        await assert_deye_write_pin(sn, body.pin)
        delta = body.socDeltaPercent
        if delta is None:
            n_en, n_pct = await get_night_charge_pref(db, sn)
            delta = int(n_pct) if n_en else await get_charge_soc_delta_stored(db, sn)
        result = await charge_soc_delta_then_zero_export_ct(
            sn, float(delta), return_after_start=body.respondAfterStart
        )
        content = {"ok": True, "configured": True, **result}
        await _remember_deye_command(db, sn, "charge", content)
        return JSONResponse(content=content, headers=_NO_STORE_CACHE)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("POST /api/deye/charge-2pct — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/self-consumption")
async def get_self_consumption(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Per-device preference: auto discharge by DAM > battery LCOE rule."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "enabled": False},
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    auto_dam = await get_self_consumption_auto_dam_pref(db, sn)
    self_consumption_enabled = await get_self_consumption_pref(db, sn)
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "deviceSn": sn,
            # enabled / autoDamEnabled: DAM-vs-LCOE rule armed (UI toggle). May be true while
            # selfConsumptionEnabled is false (e.g. current hour DAM not above LCOE yet).
            "enabled": auto_dam,
            "autoDamEnabled": bool(auto_dam),
            "selfConsumptionEnabled": bool(self_consumption_enabled),
        },
        headers=_NO_STORE_CACHE,
    )


@router.post("/self-consumption")
async def post_self_consumption(
    body: SelfConsumptionBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Single toggle: enable/disable auto DAM > LCOE self-consumption mode."""
    if not deye_configured():
        missing = deye_missing_env_names()
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "enabled": False,
                "detail": "DEYE_* not set" + (f" (missing: {', '.join(missing)})" if missing else ""),
            },
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_deye_write_pin(sn, body.pin)
        # Keep a single UI toggle: "Self consumption" now controls DAM > LCOE auto mode.
        await set_self_consumption_auto_dam_from_ui(db, sn, body.enabled)
        if body.enabled:
            await sync_self_consumption_auto_dam_for_device(db, sn)
        else:
            await set_self_consumption_from_ui(db, sn, False)
        auto_dam_after = await get_self_consumption_auto_dam_pref(db, sn)
        sc_after = await get_self_consumption_pref(db, sn)
        await db.commit()
    except HTTPException:
        await db.rollback()
        raise
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        await db.rollback()
        logger.exception("POST /api/deye/self-consumption — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    content = {
        "ok": True,
        "configured": True,
        "deviceSn": sn,
        "enabled": bool(auto_dam_after),
        "autoDamEnabled": bool(auto_dam_after),
        "selfConsumptionEnabled": bool(sc_after),
    }
    await _remember_deye_command(db, sn, "self-consumption", content)
    return JSONResponse(content=content, headers=_NO_STORE_CACHE)


@router.get("/self-consumption-auto-dam")
async def get_self_consumption_auto_dam(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Per-device: auto self-consumption from current Kyiv hour DAM vs reference battery LCOE."""
    if not deye_configured():
        return JSONResponse(
            content={"ok": False, "configured": False, "enabled": False},
            headers=_NO_STORE_CACHE,
        )
    enabled = await get_self_consumption_auto_dam_pref(db, deviceSn.strip())
    return JSONResponse(
        content={"ok": True, "configured": True, "deviceSn": deviceSn.strip(), "enabled": enabled},
        headers=_NO_STORE_CACHE,
    )


@router.post("/self-consumption-auto-dam")
async def post_self_consumption_auto_dam(
    body: SelfConsumptionAutoDamBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Upsert auto DAM vs LCOE rule; applies one sync in the same transaction when enabling."""
    if not deye_configured():
        missing = deye_missing_env_names()
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "enabled": False,
                "detail": "DEYE_* not set"
                + (f" (missing: {', '.join(missing)})" if missing else ""),
            },
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_deye_write_pin(sn, body.pin)
        await set_self_consumption_auto_dam_from_ui(db, sn, body.enabled)
        await sync_self_consumption_auto_dam_for_device(db, sn)
        sc_after = await get_self_consumption_pref(db, sn)
        await db.commit()
    except HTTPException:
        await db.rollback()
        raise
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        await db.rollback()
        logger.exception("POST /api/deye/self-consumption-auto-dam — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "deviceSn": sn,
            "enabled": body.enabled,
            "selfConsumptionEnabled": bool(sc_after),
        },
        headers=_NO_STORE_CACHE,
    )


@router.get("/smart-load")
async def get_smart_load(
    deviceSn: str = Query(
        ...,
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Per-device smart-load automation pref and live Gen port On Grid always on state."""
    if not deye_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "smartLoadEnabled": False,
                "genOnGridAlwaysOn": None,
            },
            headers=_NO_STORE_CACHE,
        )
    sn = deviceSn.strip()
    enabled = await get_smart_load_pref(db, sn)
    gen_on = get_gen_on_grid_always_on(sn)
    try:
        cfg = await read_smart_load_config(sn, remote=True)
        live = cfg.get("onGridAlwaysOn")
        if isinstance(live, bool):
            gen_on = live
            set_gen_on_grid_state(sn, live)
    except Exception as exc:
        logger.debug("GET smart-load live read sn=%s — %s", sn, exc)
    return JSONResponse(
        content={
            "ok": True,
            "configured": True,
            "deviceSn": sn,
            "smartLoadEnabled": enabled,
            "enabled": enabled,
            "genOnGridAlwaysOn": gen_on,
        },
        headers=_NO_STORE_CACHE,
    )


@router.post("/smart-load")
async def post_smart_load(
    body: SmartLoadBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Upsert smart-load automation pref (PV vs Smart Load, Gen port On Grid always on)."""
    if not deye_configured():
        missing = deye_missing_env_names()
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "smartLoadEnabled": False,
                "detail": "DEYE_* not set"
                + (f" (missing: {', '.join(missing)})" if missing else ""),
            },
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    try:
        await assert_deye_write_pin(sn, body.pin)
        await set_smart_load_from_ui(db, sn, body.enabled)
        await db.commit()
    except HTTPException:
        await db.rollback()
        raise
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        await db.rollback()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        await db.rollback()
        logger.exception("POST /api/deye/smart-load — failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    content = {
        "ok": True,
        "configured": True,
        "deviceSn": sn,
        "smartLoadEnabled": body.enabled,
        "enabled": body.enabled,
    }
    await _remember_deye_command(db, sn, "smart-load", content)
    return JSONResponse(content=content, headers=_NO_STORE_CACHE)


@router.post("/smart-load/gen-port")
async def post_smart_load_gen_port(
    body: SmartLoadGenPortBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Debug: toggle Gen port On Grid always on on the inverter immediately (Deye Cloud write)."""
    if not deye_configured():
        missing = deye_missing_env_names()
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "detail": "DEYE_* not set"
                + (f" (missing: {', '.join(missing)})" if missing else ""),
            },
            status_code=503,
            headers=_NO_STORE_CACHE,
        )
    sn = body.deviceSn.strip()
    deye_order: Optional[dict[str, Any]] = None
    gen_on = body.enabled
    try:
        await assert_deye_write_pin(sn, body.pin)
        deye_order = await set_gen_port_on_grid_always_on(sn, body.enabled)
        status = deye_order.get("status") if isinstance(deye_order, dict) else None
        if status not in (666, None):
            msg = str(
                (deye_order or {}).get("error")
                or (deye_order or {}).get("msg")
                or f"Deye order status {status}"
            )
            raise RuntimeError(msg)
        confirmed = on_grid_always_on_from_deye_order(deye_order or {})
        if confirmed is None:
            analysis = (deye_order or {}).get("analysisResult")
            raise DeyeInverterOrderError(
                "Deye order finished but On Grid always on was not confirmed on the inverter "
                f"(analysisResult={analysis!r}). "
                "The cloud may echo your request without applying it — use Deye app "
                "Remote Control → Batch Command → SmartLoad Setting → Read, then Setup.",
                deye_order=deye_order if isinstance(deye_order, dict) else None,
            )
        gen_on = confirmed
        set_gen_on_grid_state(sn, gen_on)
        if _deye_debug_responses() and deye_order:
            logger.info(
                "POST /api/deye/smart-load/gen-port — deye sn=%s enabled=%s payload=%s",
                sn,
                body.enabled,
                _deye_order_payload_for_client(deye_order),
            )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (RuntimeError, DeyeInverterOrderError) as exc:
        logger.warning(
            "POST /api/deye/smart-load/gen-port — failed sn=%s enabled=%s: %s",
            sn,
            body.enabled,
            exc,
        )
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "configured": True,
                "deviceSn": sn,
                "detail": str(exc),
                "deye": _deye_client_error_payload(exc, deye_order),
            },
            headers=_NO_STORE_CACHE,
        )
    except Exception as exc:
        logger.exception("POST /api/deye/smart-load/gen-port — failed: %s", exc)
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "configured": True,
                "deviceSn": sn,
                "detail": str(exc),
                "deye": _deye_client_error_payload(exc, deye_order),
            },
            headers=_NO_STORE_CACHE,
        )
    content: dict[str, Any] = {
        "ok": True,
        "configured": True,
        "deviceSn": sn,
        "genOnGridAlwaysOn": gen_on,
        "requested": body.enabled,
    }
    if _deye_debug_responses() and deye_order:
        content["deye"] = _deye_order_payload_for_client(deye_order)
    await _remember_deye_command(db, sn, "gen-port", content)
    return JSONResponse(
        content=content,
        headers=_NO_STORE_CACHE,
    )

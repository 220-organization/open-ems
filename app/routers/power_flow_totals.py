"""Power-flow totals: fleet or per-device grid export (kWh) + DAM month tariff comparison."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import date, datetime, timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.deye_battery_capacity_service import estimate_device_capacity_kwh, fleet_battery_capacity_summary
from app.deye_api import (
    deye_configured,
    get_inverter_station_coordinates,
    get_live_metrics_with_source_cached,
    list_inverter_devices,
)
from app.deye_inverter_pin import strip_inverter_pin_tokens_anywhere
from app.ev_port_power_service import (
    ev_port_import_weighted_dam_kyiv,
    ev_port_import_weighted_dam_mtd_kyiv,
)
from app.huawei_api import get_power_flow, huawei_configured, list_stations
from app.lost_solar_deye import (
    lost_solar_hourly_breakdown_one_kyiv_day,
    lost_solar_hourly_breakdown_one_kyiv_day_ubetter,
    sum_lost_solar_all_sample_kyiv_days,
    sum_lost_solar_all_sample_kyiv_days_ubetter,
)
from app.models import DeyeManualDischargeSession, DeyePeakAutoDischargeFired, OreeDamPrice
from app.nbu_fx_service import fetch_usd_uah_rate_for_date
from app.oree_dam_service import KYIV, oree_dam_configured
from app import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/power-flow", tags=["power-flow"])

_NO_STORE = {"Cache-Control": "no-store, max-age=0, must-revalidate"}

# Same retail formula as PowerFlowPage landing tariff (DAM avg + distribution + VAT).
_LANDING_TARIFF_DISTRIBUTION_UAH_PER_KWH = 3.5
_LANDING_TARIFF_VAT_MULTIPLIER = 1.2

_REFERENCE_LCOE_TTL_SEC = 6 * 3600
_reference_lcoe_mono = 0.0
_reference_lcoe_body: Optional[dict[str, Any]] = None


def _kyiv_today() -> date:
    return datetime.now(KYIV).date()


def _month_first(d: date) -> date:
    return date(d.year, d.month, 1)


def _prev_calendar_month(ref: date) -> tuple[date, date]:
    first_this = _month_first(ref)
    last_prev = first_this - timedelta(days=1)
    first_prev = _month_first(last_prev)
    return first_prev, last_prev


async def _sum_export_kwh(session: AsyncSession, device_sn: Optional[str] = None) -> float:
    """
    Approximate export to grid (kWh) from 5‑min ``deye_soc_sample`` rows where ``grid_power_w < 0``.

    Plain SUM over samples only — **not** derived from peak-DAM or manual-discharge session tables.
    When ``device_sn`` is set, only rows for that inverter serial are summed; otherwise fleet-wide sum.
    """
    sn = (device_sn or "").strip()
    if sn:
        r = await session.execute(
            text(
                """
                SELECT COALESCE(SUM(
                    CASE WHEN grid_power_w < 0 THEN ABS(grid_power_w)::double precision / 12000.0
                    ELSE 0 END
                ), 0)::double precision
                FROM deye_soc_sample
                WHERE device_sn = :sn
                """
            ),
            {"sn": sn},
        )
    else:
        r = await session.execute(
            text(
                """
                SELECT COALESCE(SUM(
                    CASE WHEN grid_power_w < 0 THEN ABS(grid_power_w)::double precision / 12000.0
                    ELSE 0 END
                ), 0)::double precision
                FROM deye_soc_sample
                """
            )
        )
    v = r.scalar_one()
    return float(v or 0.0)


async def _sum_gridlab_export_kwh(session: AsyncSession, device_id: int) -> float:
    """
    Grid export (kWh) for one GridLab BESS: prefer PCC hourly meter (``energy_export_kwh``),
    fill hours without meter rows from 5‑min ``gridlab_power_sample`` (``grid_power_w < 0``).
    """
    if device_id <= 0:
        return 0.0
    pcc = int(settings.GRIDLAB_PCC_METER_ID)
    r = await session.execute(
        text(
            """
            WITH meter AS (
                SELECT
                    m.target_date AS kyiv_day,
                    m.hour AS kyiv_hour,
                    m.energy_export_kwh::double precision AS export_kwh
                FROM gridlab_hourly_meter m
                WHERE m.device_id = :did
                  AND m.meter_id = :pcc
                  AND m.energy_export_kwh IS NOT NULL
            ),
            samples AS (
                SELECT
                    ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) AS kyiv_day,
                    (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int) AS kyiv_hour,
                    SUM(
                        CASE WHEN s.grid_power_w < 0
                        THEN ABS(s.grid_power_w)::double precision / 12000.0
                        ELSE 0 END
                    ) AS export_kwh
                FROM gridlab_power_sample s
                WHERE s.device_id = :did
                GROUP BY 1, 2
            )
            SELECT COALESCE(SUM(COALESCE(m.export_kwh, s.export_kwh)), 0)::double precision
            FROM meter m
            FULL OUTER JOIN samples s
                ON m.kyiv_day = s.kyiv_day AND m.kyiv_hour = s.kyiv_hour
            """
        ),
        {"did": int(device_id), "pcc": pcc},
    )
    return float(r.scalar_one() or 0.0)


async def _sum_huawei_export_kwh(session: AsyncSession, station_code: str) -> float:
    """
    Grid export (kWh) from 5‑min ``huawei_power_sample`` rows where ``grid_power_w < 0``,
    same |W|/12000 energy per bucket as Deye samples.
    """
    st = (station_code or "").strip()
    if not st:
        return 0.0
    r = await session.execute(
        text(
            """
            SELECT COALESCE(SUM(
                CASE WHEN grid_power_w < 0 THEN ABS(grid_power_w)::double precision / 12000.0
                ELSE 0 END
            ), 0)::double precision
            FROM huawei_power_sample
            WHERE station_code = :st
            """
        ),
        {"st": st},
    )
    return float(r.scalar_one() or 0.0)


async def _sum_ubetter_export_kwh(session: AsyncSession, device_sn: str) -> float:
    """
    Grid export (kWh) from 5‑min ``ubetter_power_sample`` rows where ``grid_power_w < 0``,
    same |W|/12000 energy per bucket as Deye/Huawei samples.
    """
    sn = (device_sn or "").strip()
    if not sn:
        return 0.0
    r = await session.execute(
        text(
            """
            SELECT COALESCE(SUM(
                CASE WHEN grid_power_w < 0 THEN ABS(grid_power_w)::double precision / 12000.0
                ELSE 0 END
            ), 0)::double precision
            FROM ubetter_power_sample
            WHERE device_sn = :sn
            """
        ),
        {"sn": sn},
    )
    return float(r.scalar_one() or 0.0)


async def _sum_arbitrage_revenue_uah(
    session: AsyncSession,
    device_sn: Optional[str] = None,
    *,
    kyiv_day_ge: Optional[date] = None,
    kyiv_day_le: Optional[date] = None,
) -> float:
    """
    Total arbitrage (UAH) = sum over Kyiv calendar days of each day's net DAM cash from the grid.

    For every Kyiv (day, hour), aggregate import and export kWh from 5‑min ``deye_soc_sample`` rows
    (same W/12000 formula as elsewhere). Join OREE DAM for that Kyiv trade day and period (hour + 1).
    Per hour (same as the DAM chart «arbitrage for this day»)::

        + hourly_export_kWh × DAM_UAH_per_kWh  −  hourly_import_kWh × DAM_UAH_per_kWh

    Hours without a DAM price row are omitted. The grand total is ``Σ hour_uah``, which equals
    **Σ_daily (sum of hour_uah in that day)** — i.e. the sum of the same per‑day figure shown in the
    Power Flow DAM chart («DAM export value minus DAM import cost»), extended over all samples in range.

    Optional ``kyiv_day_ge`` / ``kyiv_day_le`` restrict by Kyiv calendar date (inclusive).
    """
    zone = settings.OREE_COMPARE_ZONE_EIC
    sn = (device_sn or "").strip()
    date_pred = ""
    params: dict[str, Any] = {"zone": zone}
    if kyiv_day_ge is not None:
        date_pred += " AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :kyiv_d0"
        params["kyiv_d0"] = kyiv_day_ge
    if kyiv_day_le is not None:
        date_pred += " AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :kyiv_d1"
        params["kyiv_d1"] = kyiv_day_le
    device_pred = " AND s.device_sn = :sn" if sn else ""
    if sn:
        params["sn"] = sn

    sql = (
        """
        WITH hourly AS (
            SELECT
                ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) AS kyiv_day,
                (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int) AS kyiv_hour,
                SUM(
                    CASE WHEN s.grid_power_w > 0 THEN s.grid_power_w::double precision / 12000.0 ELSE 0 END
                ) AS import_kwh,
                SUM(
                    CASE WHEN s.grid_power_w < 0 THEN ABS(s.grid_power_w)::double precision / 12000.0 ELSE 0 END
                ) AS export_kwh
            FROM deye_soc_sample s
            WHERE s.grid_power_w IS NOT NULL
              AND s.grid_power_w <> 0
        """
        + date_pred
        + device_pred
        + """
            GROUP BY 1, 2
        ),
        hour_net AS (
            SELECT
                h.kyiv_day,
                (h.export_kwh * (p.price_uah_mwh / 1000.0))
                - (h.import_kwh * (p.price_uah_mwh / 1000.0)) AS hour_uah
            FROM hourly h
            INNER JOIN oree_dam_price p ON p.trade_day = h.kyiv_day
                AND p.zone_eic = :zone
                AND p.period = h.kyiv_hour + 1
            WHERE h.import_kwh > 1e-18 OR h.export_kwh > 1e-18
        )
        SELECT COALESCE(SUM(hour_uah), 0)::double precision
        FROM hour_net
        """
    )
    r = await session.execute(text(sql), params)
    v = r.scalar_one()
    return float(v or 0.0)


async def _sum_arbitrage_revenue_uah_huawei(
    session: AsyncSession,
    station_code: str,
    *,
    kyiv_day_ge: Optional[date] = None,
    kyiv_day_le: Optional[date] = None,
) -> float:
    """
    Same hourly DAM net as ``_sum_arbitrage_revenue_uah``, but import/export from ``huawei_power_sample``.
    """
    zone = settings.OREE_COMPARE_ZONE_EIC
    st = (station_code or "").strip()
    if not st:
        return 0.0
    date_pred = ""
    params: dict[str, Any] = {"zone": zone, "st": st}
    if kyiv_day_ge is not None:
        date_pred += " AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :kyiv_d0"
        params["kyiv_d0"] = kyiv_day_ge
    if kyiv_day_le is not None:
        date_pred += " AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :kyiv_d1"
        params["kyiv_d1"] = kyiv_day_le

    sql = (
        """
        WITH hourly AS (
            SELECT
                ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) AS kyiv_day,
                (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int) AS kyiv_hour,
                SUM(
                    CASE WHEN s.grid_power_w > 0 THEN s.grid_power_w::double precision / 12000.0 ELSE 0 END
                ) AS import_kwh,
                SUM(
                    CASE WHEN s.grid_power_w < 0 THEN ABS(s.grid_power_w)::double precision / 12000.0 ELSE 0 END
                ) AS export_kwh
            FROM huawei_power_sample s
            WHERE s.station_code = :st
              AND s.grid_power_w IS NOT NULL
              AND s.grid_power_w <> 0
        """
        + date_pred
        + """
            GROUP BY 1, 2
        ),
        hour_net AS (
            SELECT
                h.kyiv_day,
                (h.export_kwh * (p.price_uah_mwh / 1000.0))
                - (h.import_kwh * (p.price_uah_mwh / 1000.0)) AS hour_uah
            FROM hourly h
            INNER JOIN oree_dam_price p ON p.trade_day = h.kyiv_day
                AND p.zone_eic = :zone
                AND p.period = h.kyiv_hour + 1
            WHERE h.import_kwh > 1e-18 OR h.export_kwh > 1e-18
        )
        SELECT COALESCE(SUM(hour_uah), 0)::double precision
        FROM hour_net
        """
    )
    r = await session.execute(text(sql), params)
    v = r.scalar_one()
    return float(v or 0.0)


async def _arbitrage_kyiv_month_mom_fields(
    session: AsyncSession, device_sn: Optional[str]
) -> tuple[Optional[float], int, int]:
    """
    Month-over-month % for arbitrage: Kyiv current month MTD vs the same number of calendar days
    in the previous Kyiv month (day 1 .. min(today, prev_month_last)).
    Returns (pct_change, kyiv_year, kyiv_month) for the current month label; pct is None if undefined.
    """
    today = _kyiv_today()
    month_first = _month_first(today)
    mtd_days = (today - month_first).days + 1
    prev_start, prev_end = _prev_calendar_month(today)
    comp_end = prev_start + timedelta(days=mtd_days - 1)
    if comp_end > prev_end:
        comp_end = prev_end
    curr = await _sum_arbitrage_revenue_uah(
        session, device_sn, kyiv_day_ge=month_first, kyiv_day_le=today
    )
    prev_slice = await _sum_arbitrage_revenue_uah(
        session, device_sn, kyiv_day_ge=prev_start, kyiv_day_le=comp_end
    )
    pct: Optional[float] = None
    if prev_slice > 1e-9:
        pct = (curr - prev_slice) / prev_slice * 100.0
    return pct, today.year, today.month


async def _arbitrage_kyiv_month_mom_fields_huawei(
    session: AsyncSession, station_code: str
) -> tuple[Optional[float], int, int]:
    today = _kyiv_today()
    month_first = _month_first(today)
    mtd_days = (today - month_first).days + 1
    prev_start, prev_end = _prev_calendar_month(today)
    comp_end = prev_start + timedelta(days=mtd_days - 1)
    if comp_end > prev_end:
        comp_end = prev_end
    curr = await _sum_arbitrage_revenue_uah_huawei(
        session, station_code, kyiv_day_ge=month_first, kyiv_day_le=today
    )
    prev_slice = await _sum_arbitrage_revenue_uah_huawei(
        session, station_code, kyiv_day_ge=prev_start, kyiv_day_le=comp_end
    )
    pct: Optional[float] = None
    if prev_slice > 1e-9:
        pct = (curr - prev_slice) / prev_slice * 100.0
    return pct, today.year, today.month


async def _peak_dam_cumulative_export_kwh_for_device(
    session: AsyncSession, device_sn: str
) -> dict[str, Any]:
    """
    Sum ``export_session_kwh`` over all peak-DAM auto-discharge rows for this inverter (all time).
    JSON key remains ``peakDamLastSession`` / ``exportSessionKwh`` for API compatibility.
    """
    sn = (device_sn or "").strip()
    if not sn:
        return {}
    r = await session.execute(
        select(func.coalesce(func.sum(DeyePeakAutoDischargeFired.export_session_kwh), 0.0)).where(
            DeyePeakAutoDischargeFired.device_sn == sn,
            DeyePeakAutoDischargeFired.export_session_kwh.isnot(None),
        )
    )
    total = float(r.scalar_one() or 0.0)
    return {
        "exportSessionKwh": total,
        "allTimePeakExportTotal": True,
    }


async def _manual_discharge_cumulative_export_kwh_for_device(
    session: AsyncSession, device_sn: str
) -> dict[str, Any]:
    """
    Sum ``export_session_kwh`` over all manual discharge rows for this inverter (all time).
    JSON key remains ``manualDischargeLastSession`` / ``exportSessionKwh`` for API compatibility.
    """
    sn = (device_sn or "").strip()
    if not sn:
        return {}
    r = await session.execute(
        select(func.coalesce(func.sum(DeyeManualDischargeSession.export_session_kwh), 0.0)).where(
            DeyeManualDischargeSession.device_sn == sn,
            DeyeManualDischargeSession.export_session_kwh.isnot(None),
        )
    )
    total = float(r.scalar_one() or 0.0)
    return {
        "exportSessionKwh": total,
        "allTimeManualExportTotal": True,
    }


async def _fleet_sum_all_peak_dam_export_kwh(session: AsyncSession) -> float:
    """Sum ``export_session_kwh`` over every peak-DAM fired row (all inverters, all time)."""
    r = await session.execute(
        select(func.coalesce(func.sum(DeyePeakAutoDischargeFired.export_session_kwh), 0.0)).where(
            DeyePeakAutoDischargeFired.export_session_kwh.isnot(None),
        )
    )
    return float(r.scalar_one() or 0.0)


async def _fleet_sum_all_manual_discharge_export_kwh(session: AsyncSession) -> float:
    """Sum ``export_session_kwh`` over every manual discharge row (all inverters, all time)."""
    r = await session.execute(
        select(func.coalesce(func.sum(DeyeManualDischargeSession.export_session_kwh), 0.0)).where(
            DeyeManualDischargeSession.export_session_kwh.isnot(None),
        )
    )
    return float(r.scalar_one() or 0.0)


def _clamp_session_cumulative_to_total_export(payload: dict[str, Any]) -> None:
    """
    Peak / manual cumulative kWh come from session tables; total export is the plain sample sum.
    Session aggregates can drift from samples after partial deletes or bad seeds — never show
    session totals above total grid export (subset invariant).
    """
    total = payload.get("totalExportKwh")
    if total is None:
        return
    try:
        t = float(total)
    except (TypeError, ValueError):
        return
    if not math.isfinite(t) or t < 0:
        return

    for key in ("peakDamLastSession", "manualDischargeLastSession"):
        block = payload.get(key)
        if not isinstance(block, dict):
            continue
        raw = block.get("exportSessionKwh")
        if not isinstance(raw, (int, float)):
            continue
        p = float(raw)
        if not math.isfinite(p) or p < 0:
            continue
        if p > t:
            block["exportSessionKwh"] = t


def _landing_retail_uah_per_kwh(dam_avg_uah_per_kwh: Optional[float]) -> Optional[float]:
    if dam_avg_uah_per_kwh is None:
        return None
    x = float(dam_avg_uah_per_kwh)
    if not math.isfinite(x):
        return None
    return (x + _LANDING_TARIFF_DISTRIBUTION_UAH_PER_KWH) * _LANDING_TARIFF_VAT_MULTIPLIER


def _grid_balancing_sample_sql_parts(
    device_sn: Optional[str],
    huawei_station_code: Optional[str],
    d0: date,
    d1: date,
    *,
    ubetter_sn: Optional[str] = None,
) -> tuple[str, str, dict[str, Any]] | None:
    """(sample_from, device_pred, params) for grid-balancing queries; None if invalid scope."""
    zone = settings.OREE_COMPARE_ZONE_EIC
    sn = (device_sn or "").strip()
    hw = (huawei_station_code or "").strip()
    ub = (ubetter_sn or "").strip()
    scope_n = sum(1 for x in (sn, hw, ub) if x)
    if scope_n > 1:
        return None
    if hw:
        return (
            "huawei_power_sample s",
            " AND s.station_code = :hw",
            {"zone": zone, "d0": d0, "d1": d1, "hw": hw},
        )
    if ub:
        return (
            "ubetter_power_sample s",
            " AND s.device_sn = :ub",
            {"zone": zone, "d0": d0, "d1": d1, "ub": ub},
        )
    if sn:
        return (
            "deye_soc_sample s",
            " AND s.device_sn = :sn",
            {"zone": zone, "d0": d0, "d1": d1, "sn": sn},
        )
    return ("deye_soc_sample s", "", {"zone": zone, "d0": d0, "d1": d1})


_GRID_BALANCING_PCT_SQL = """
        WITH hourly AS (
            SELECT
                ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) AS kyiv_day,
                (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int) AS kyiv_hour,
                SUM(
                    CASE WHEN s.grid_power_w > 0 THEN s.grid_power_w::double precision / 12000.0
                    ELSE 0 END
                ) AS import_kwh
            FROM {sample_from}
            WHERE s.grid_power_w IS NOT NULL
              AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d0
              AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d1
            {device_pred}
            GROUP BY 1, 2
        ),
        dam_hourly AS (
            SELECT
                p.trade_day AS kyiv_day,
                (p.period - 1)::int AS kyiv_hour,
                (p.price_uah_mwh / 1000.0)::double precision AS dam_uah
            FROM oree_dam_price p
            WHERE p.zone_eic = :zone
              AND p.trade_day >= :d0
              AND p.trade_day <= :d1
        ),
        peak_hour AS (
            SELECT DISTINCT ON (kyiv_day)
                kyiv_day,
                kyiv_hour AS peak_hour
            FROM dam_hourly
            ORDER BY kyiv_day, dam_uah DESC, kyiv_hour ASC
        ),
        daily AS (
            SELECT
                h.kyiv_day,
                SUM(h.import_kwh)::double precision AS total_kwh,
                SUM(
                    CASE
                        WHEN LEAST(
                            ABS(h.kyiv_hour - p.peak_hour),
                            24 - ABS(h.kyiv_hour - p.peak_hour)
                        ) <= 1
                        THEN h.import_kwh
                        ELSE 0
                    END
                )::double precision AS peak_window_kwh
            FROM hourly h
            INNER JOIN peak_hour p ON p.kyiv_day = h.kyiv_day
            GROUP BY h.kyiv_day
        ),
        daily_scores AS (
            SELECT
                kyiv_day,
                total_kwh,
                peak_window_kwh,
                CASE
                    WHEN peak_window_kwh <= 1e-9 THEN 100.0
                    WHEN total_kwh <= 1e-9 THEN NULL::double precision
                    ELSE LEAST(
                        100.0,
                        GREATEST(0.0, 100.0 * (1.0 - peak_window_kwh / total_kwh))
                    )
                END AS day_pct
            FROM daily
        )
        SELECT
            AVG(day_pct)::double precision AS balancing_pct,
            COALESCE(SUM(peak_window_kwh), 0)::double precision AS peak_window_import_kwh,
            COALESCE(SUM(total_kwh), 0)::double precision AS import_total_kwh,
            COUNT(day_pct)::int AS scored_days
        FROM daily_scores
        WHERE day_pct IS NOT NULL
        """


async def _grid_balancing_pct_kyiv(
    session: AsyncSession,
    d0: date,
    d1: date,
    *,
    device_sn: Optional[str] = None,
    huawei_station_code: Optional[str] = None,
    ubetter_sn: Optional[str] = None,
) -> tuple[Optional[float], float, float]:
    """
    Average daily grid-balancing score (0–100) for Kyiv [d0, d1].

    Per day: peak DAM hour (max UAH/kWh, earliest tie) ±1 clock hour window.
    Day score = 100% when peak-window import is 0; else 100×(1 − peak_window/total).
    """
    parts = _grid_balancing_sample_sql_parts(
        device_sn, huawei_station_code, d0, d1, ubetter_sn=ubetter_sn
    )
    if parts is None:
        return None, 0.0, 0.0
    sample_from, device_pred, params = parts
    sql = _GRID_BALANCING_PCT_SQL.format(sample_from=sample_from, device_pred=device_pred)
    r = await session.execute(text(sql), params)
    row = r.one()
    scored = int(row[3] or 0)
    if scored <= 0:
        return None, 0.0, 0.0
    pct = row[0]
    if pct is None or not math.isfinite(float(pct)):
        return None, float(row[1] or 0.0), float(row[2] or 0.0)
    return float(pct), float(row[1] or 0.0), float(row[2] or 0.0)


async def _grid_balancing_kyiv_month_mom_fields(
    session: AsyncSession,
    *,
    device_sn: Optional[str] = None,
    huawei_station_code: Optional[str] = None,
    ubetter_sn: Optional[str] = None,
) -> tuple[Optional[float], Optional[float], int, int]:
    """(balancing_pct_mtd, mom_delta_pp, kyiv_year, kyiv_month).

    mom = current Kyiv MTD % minus previous calendar month % (full month), same as the monthly chart bars.
    """
    today = _kyiv_today()
    month_first = _month_first(today)
    prev_start, prev_end = _prev_calendar_month(today)
    curr, _, _ = await _grid_balancing_pct_kyiv(
        session,
        month_first,
        today,
        device_sn=device_sn,
        huawei_station_code=huawei_station_code,
        ubetter_sn=ubetter_sn,
    )
    prev, _, _ = await _grid_balancing_pct_kyiv(
        session,
        prev_start,
        prev_end,
        device_sn=device_sn,
        huawei_station_code=huawei_station_code,
        ubetter_sn=ubetter_sn,
    )
    mom_pp: Optional[float] = None
    if curr is not None and prev is not None:
        mom_pp = curr - prev
    return curr, mom_pp, today.year, today.month


async def _monthly_grid_balancing_bars(
    session: AsyncSession,
    months: int = 12,
    *,
    device_sn: Optional[str] = None,
    huawei_station_code: Optional[str] = None,
    ubetter_sn: Optional[str] = None,
) -> list[dict[str, Any]]:
    """One bar per Kyiv month: average daily grid-balancing % (peak DAM hour ±1)."""
    if not oree_dam_configured():
        return []
    today = _kyiv_today()
    n = max(1, min(int(months), 36))
    raw_bars: list[dict[str, Any]] = []
    y, m = today.year, today.month
    for i in range(n):
        first = date(y, m, 1)
        if i == 0:
            end = today
            partial = True
        else:
            if m == 12:
                end = date(y, 12, 31)
            else:
                end = date(y, m + 1, 1) - timedelta(days=1)
            partial = False
        pct, peak_kwh, total_kwh = await _grid_balancing_pct_kyiv(
            session,
            first,
            end,
            device_sn=device_sn,
            huawei_station_code=huawei_station_code,
            ubetter_sn=ubetter_sn,
        )
        raw_bars.append(
            {
                "monthStart": first.isoformat(),
                "monthLabel": f"{y:04d}-{m:02d}",
                "balancingPct": pct,
                "peakWindowImportKwh": peak_kwh,
                "importTotalKwh": total_kwh,
                "partialMonth": partial,
            }
        )
        last_prev = first - timedelta(days=1)
        y, m = last_prev.year, last_prev.month
    raw_bars.reverse()
    return raw_bars


async def _deye_import_weighted_dam_kyiv(
    session: AsyncSession, device_sn: str, d0: date, d1: date
) -> tuple[float, Optional[float]]:
    """Grid import kWh and import-weighted DAM UAH/kWh for one Deye inverter over a Kyiv date range.

    Completed Kyiv days present in ``deye_hourly_energy`` use that backfill ``import_kwh`` (including 0).
    The current Kyiv day and hours without a backfill row use 5‑min ``deye_soc_sample`` (W/12000).
    """
    sn = (device_sn or "").strip()
    if not sn:
        return 0.0, None
    zone = settings.OREE_COMPARE_ZONE_EIC
    sql = """
        WITH sample_hourly AS (
            SELECT
                ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) AS kyiv_day,
                (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int) AS kyiv_hour,
                SUM(
                    CASE WHEN s.grid_power_w > 0
                        THEN s.grid_power_w::double precision / 12000.0
                        ELSE 0
                    END
                ) AS import_kwh
            FROM deye_soc_sample s
            WHERE s.device_sn = :sn
              AND s.grid_power_w IS NOT NULL
              AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d0
              AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d1
            GROUP BY 1, 2
        ),
        backfill_hourly AS (
            SELECT
                ((e.hour_start AT TIME ZONE 'Europe/Kiev')::date) AS kyiv_day,
                (EXTRACT(HOUR FROM (e.hour_start AT TIME ZONE 'Europe/Kiev'))::int) AS kyiv_hour,
                e.import_kwh::double precision AS import_kwh
            FROM deye_hourly_energy e
            WHERE e.device_sn = :sn
              AND e.import_kwh IS NOT NULL
              AND ((e.hour_start AT TIME ZONE 'Europe/Kiev')::date) >= :d0
              AND ((e.hour_start AT TIME ZONE 'Europe/Kiev')::date) <= :d1
              AND ((e.hour_start AT TIME ZONE 'Europe/Kiev')::date) < :today
        ),
        hourly AS (
            SELECT
                COALESCE(b.kyiv_day, s.kyiv_day) AS kyiv_day,
                COALESCE(b.kyiv_hour, s.kyiv_hour) AS kyiv_hour,
                COALESCE(b.import_kwh, s.import_kwh) AS import_kwh
            FROM sample_hourly s
            FULL OUTER JOIN backfill_hourly b
                ON b.kyiv_day = s.kyiv_day AND b.kyiv_hour = s.kyiv_hour
        )
        SELECT
            COALESCE(SUM(h.import_kwh), 0)::double precision AS import_kwh,
            COALESCE(SUM(h.import_kwh * (p.price_uah_mwh / 1000.0)), 0)::double precision AS cost_uah
        FROM hourly h
        INNER JOIN oree_dam_price p ON p.trade_day = h.kyiv_day
            AND p.zone_eic = :zone
            AND p.period = h.kyiv_hour + 1
        WHERE h.import_kwh > 0
    """
    r = await session.execute(
        text(sql), {"sn": sn, "zone": zone, "d0": d0, "d1": d1, "today": _kyiv_today()}
    )
    row = r.one()
    import_kwh = float(row[0] or 0.0)
    cost_uah = float(row[1] or 0.0)
    if import_kwh <= 1e-12:
        return import_kwh, None
    return import_kwh, cost_uah / import_kwh


async def _huawei_import_weighted_dam_kyiv(
    session: AsyncSession, station_code: str, d0: date, d1: date
) -> tuple[float, Optional[float]]:
    """Same as ``_deye_import_weighted_dam_kyiv`` for ``huawei_power_sample`` (grid_power_w > 0)."""
    st = (station_code or "").strip()
    if not st:
        return 0.0, None
    zone = settings.OREE_COMPARE_ZONE_EIC
    sql = """
        SELECT
            COALESCE(SUM(
                CASE WHEN s.grid_power_w > 0 THEN s.grid_power_w::double precision / 12000.0 ELSE 0 END
            ), 0)::double precision AS import_kwh,
            COALESCE(SUM(
                (CASE WHEN s.grid_power_w > 0 THEN s.grid_power_w::double precision / 12000.0 ELSE 0 END)
                * (p.price_uah_mwh / 1000.0)
            ), 0)::double precision AS cost_uah
        FROM huawei_power_sample s
        INNER JOIN oree_dam_price p ON p.trade_day = ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date)
            AND p.zone_eic = :zone
            AND p.period = (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int + 1)
        WHERE s.station_code = :st
          AND s.grid_power_w IS NOT NULL
          AND s.grid_power_w > 0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d1
    """
    r = await session.execute(text(sql), {"st": st, "zone": zone, "d0": d0, "d1": d1})
    row = r.one()
    import_kwh = float(row[0] or 0.0)
    cost_uah = float(row[1] or 0.0)
    if import_kwh <= 1e-12:
        return import_kwh, None
    return import_kwh, cost_uah / import_kwh


async def _ubetter_import_weighted_dam_kyiv(
    session: AsyncSession, device_sn: str, d0: date, d1: date
) -> tuple[float, Optional[float]]:
    """Same as ``_huawei_import_weighted_dam_kyiv`` for ``ubetter_power_sample`` (grid_power_w > 0)."""
    sn = (device_sn or "").strip()
    if not sn:
        return 0.0, None
    zone = settings.OREE_COMPARE_ZONE_EIC
    sql = """
        SELECT
            COALESCE(SUM(
                CASE WHEN s.grid_power_w > 0 THEN s.grid_power_w::double precision / 12000.0 ELSE 0 END
            ), 0)::double precision AS import_kwh,
            COALESCE(SUM(
                (CASE WHEN s.grid_power_w > 0 THEN s.grid_power_w::double precision / 12000.0 ELSE 0 END)
                * (p.price_uah_mwh / 1000.0)
            ), 0)::double precision AS cost_uah
        FROM ubetter_power_sample s
        INNER JOIN oree_dam_price p ON p.trade_day = ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date)
            AND p.zone_eic = :zone
            AND p.period = (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int + 1)
        WHERE s.device_sn = :sn
          AND s.grid_power_w IS NOT NULL
          AND s.grid_power_w > 0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d1
    """
    r = await session.execute(text(sql), {"sn": sn, "zone": zone, "d0": d0, "d1": d1})
    row = r.one()
    import_kwh = float(row[0] or 0.0)
    cost_uah = float(row[1] or 0.0)
    if import_kwh <= 1e-12:
        return import_kwh, None
    return import_kwh, cost_uah / import_kwh


async def _ubetter_import_weighted_dam_mtd_kyiv(
    session: AsyncSession, device_sn: str
) -> tuple[float, Optional[float]]:
    """Kyiv MTD import-weighted DAM for one Ubetter device."""
    today = _kyiv_today()
    return await _ubetter_import_weighted_dam_kyiv(session, device_sn, _month_first(today), today)


async def _sample_export_revenue_kyiv(
    session: AsyncSession,
    *,
    table: str,
    id_column: str,
    id_value: Any,
    d0: date,
    d1: date,
) -> tuple[float, float]:
    """
    Grid export kWh and DAM revenue (UAH) from 5‑min samples (``grid_power_w < 0``, |W|/12000).

    ``table`` / ``id_column`` are fixed literals from callers (not user input).
    """
    if id_value is None or (isinstance(id_value, str) and not str(id_value).strip()):
        return 0.0, 0.0
    zone = settings.OREE_COMPARE_ZONE_EIC
    sql = f"""
        SELECT
            COALESCE(SUM(
                CASE WHEN s.grid_power_w < 0
                    THEN ABS(s.grid_power_w)::double precision / 12000.0
                    ELSE 0 END
            ), 0)::double precision AS export_kwh,
            COALESCE(SUM(
                (CASE WHEN s.grid_power_w < 0
                    THEN ABS(s.grid_power_w)::double precision / 12000.0
                    ELSE 0 END)
                * (p.price_uah_mwh / 1000.0)
            ), 0)::double precision AS revenue_uah
        FROM {table} s
        INNER JOIN oree_dam_price p ON p.trade_day = ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date)
            AND p.zone_eic = :zone
            AND p.period = (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int + 1)
        WHERE s.{id_column} = :id
          AND s.grid_power_w IS NOT NULL
          AND s.grid_power_w < 0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d1
    """
    r = await session.execute(
        text(sql), {"id": id_value, "zone": zone, "d0": d0, "d1": d1}
    )
    row = r.one()
    return float(row[0] or 0.0), float(row[1] or 0.0)


async def _sample_import_export_dam_uah_all(
    session: AsyncSession,
    *,
    table: str,
    id_column: Optional[str] = None,
    id_value: Any = None,
) -> tuple[float, float]:
    """
    All-time DAM import cost and export revenue (UAH) from 5‑min samples.

    ``table`` / ``id_column`` are fixed literals from callers (not user input).
    When ``id_column`` is None, sums the whole table (Deye fleet).
    """
    zone = settings.OREE_COMPARE_ZONE_EIC
    device_pred = ""
    params: dict[str, Any] = {"zone": zone}
    if id_column and id_value is not None and (
        not isinstance(id_value, str) or str(id_value).strip()
    ):
        device_pred = f" AND s.{id_column} = :id"
        params["id"] = id_value
    sql = f"""
        SELECT
            COALESCE(SUM(
                (CASE WHEN s.grid_power_w > 0
                    THEN s.grid_power_w::double precision / 12000.0
                    ELSE 0 END)
                * (p.price_uah_mwh / 1000.0)
            ), 0)::double precision AS import_cost_uah,
            COALESCE(SUM(
                (CASE WHEN s.grid_power_w < 0
                    THEN ABS(s.grid_power_w)::double precision / 12000.0
                    ELSE 0 END)
                * (p.price_uah_mwh / 1000.0)
            ), 0)::double precision AS export_revenue_uah
        FROM {table} s
        INNER JOIN oree_dam_price p ON p.trade_day = ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date)
            AND p.zone_eic = :zone
            AND p.period = (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int + 1)
        WHERE s.grid_power_w IS NOT NULL
          AND s.grid_power_w <> 0
        {device_pred}
    """
    r = await session.execute(text(sql), params)
    row = r.one()
    return float(row[0] or 0.0), float(row[1] or 0.0)


async def _monthly_export_bars(
    session: AsyncSession,
    months: int = 12,
    *,
    device_sn: Optional[str] = None,
    huawei_station_code: Optional[str] = None,
    ubetter_sn: Optional[str] = None,
    gridlab_device_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """
    One bar per Kyiv calendar month: total grid export kWh and DAM export revenue (UAH).

    Oldest month first. Current month is MTD (``partialMonth``).
    """
    today = _kyiv_today()
    sn = (device_sn or "").strip()
    hw = (huawei_station_code or "").strip()
    ub = (ubetter_sn or "").strip()
    gl = int(gridlab_device_id) if gridlab_device_id and int(gridlab_device_id) > 0 else 0
    n = max(1, min(int(months), 36))
    raw_bars: list[dict[str, Any]] = []
    y, m = today.year, today.month
    for i in range(n):
        first = date(y, m, 1)
        if i == 0:
            end = today
            partial = True
        else:
            if m == 12:
                end = date(y, 12, 31)
            else:
                end = date(y, m + 1, 1) - timedelta(days=1)
            partial = False
        export_kwh = 0.0
        revenue_uah = 0.0
        if sn:
            export_kwh, revenue_uah = await _sample_export_revenue_kyiv(
                session,
                table="deye_soc_sample",
                id_column="device_sn",
                id_value=sn,
                d0=first,
                d1=end,
            )
        elif hw:
            export_kwh, revenue_uah = await _sample_export_revenue_kyiv(
                session,
                table="huawei_power_sample",
                id_column="station_code",
                id_value=hw,
                d0=first,
                d1=end,
            )
        elif ub:
            export_kwh, revenue_uah = await _sample_export_revenue_kyiv(
                session,
                table="ubetter_power_sample",
                id_column="device_sn",
                id_value=ub,
                d0=first,
                d1=end,
            )
        elif gl:
            export_kwh, revenue_uah = await _sample_export_revenue_kyiv(
                session,
                table="gridlab_power_sample",
                id_column="device_id",
                id_value=gl,
                d0=first,
                d1=end,
            )
        else:
            # Fleet: all Deye samples (same source as landing-totals fleet export).
            zone = settings.OREE_COMPARE_ZONE_EIC
            sql = """
                SELECT
                    COALESCE(SUM(
                        CASE WHEN s.grid_power_w < 0
                            THEN ABS(s.grid_power_w)::double precision / 12000.0
                            ELSE 0 END
                    ), 0)::double precision AS export_kwh,
                    COALESCE(SUM(
                        (CASE WHEN s.grid_power_w < 0
                            THEN ABS(s.grid_power_w)::double precision / 12000.0
                            ELSE 0 END)
                        * (p.price_uah_mwh / 1000.0)
                    ), 0)::double precision AS revenue_uah
                FROM deye_soc_sample s
                INNER JOIN oree_dam_price p
                    ON p.trade_day = ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date)
                    AND p.zone_eic = :zone
                    AND p.period = (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int + 1)
                WHERE s.grid_power_w IS NOT NULL
                  AND s.grid_power_w < 0
                  AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d0
                  AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d1
            """
            r = await session.execute(
                text(sql), {"zone": zone, "d0": first, "d1": end}
            )
            row = r.one()
            export_kwh = float(row[0] or 0.0)
            revenue_uah = float(row[1] or 0.0)
        raw_bars.append(
            {
                "monthStart": first.isoformat(),
                "monthLabel": f"{y:04d}-{m:02d}",
                "exportKwh": export_kwh,
                "exportRevenueUah": revenue_uah,
                "partialMonth": partial,
            }
        )
        last_prev = first - timedelta(days=1)
        y, m = last_prev.year, last_prev.month
    raw_bars.reverse()
    return raw_bars


async def _gridlab_import_weighted_dam_kyiv(
    session: AsyncSession, device_id: int, d0: date, d1: date
) -> tuple[float, Optional[float]]:
    """Same as ``_deye_import_weighted_dam_kyiv`` for ``gridlab_power_sample`` (grid_power_w > 0)."""
    if device_id <= 0:
        return 0.0, None
    zone = settings.OREE_COMPARE_ZONE_EIC
    sql = """
        SELECT
            COALESCE(SUM(
                CASE WHEN s.grid_power_w > 0 THEN s.grid_power_w::double precision / 12000.0 ELSE 0 END
            ), 0)::double precision AS import_kwh,
            COALESCE(SUM(
                (CASE WHEN s.grid_power_w > 0 THEN s.grid_power_w::double precision / 12000.0 ELSE 0 END)
                * (p.price_uah_mwh / 1000.0)
            ), 0)::double precision AS cost_uah
        FROM gridlab_power_sample s
        INNER JOIN oree_dam_price p ON p.trade_day = ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date)
            AND p.zone_eic = :zone
            AND p.period = (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int + 1)
        WHERE s.device_id = :device_id
          AND s.grid_power_w IS NOT NULL
          AND s.grid_power_w > 0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d1
    """
    r = await session.execute(
        text(sql), {"device_id": int(device_id), "zone": zone, "d0": d0, "d1": d1}
    )
    row = r.one()
    import_kwh = float(row[0] or 0.0)
    cost_uah = float(row[1] or 0.0)
    if import_kwh <= 1e-12:
        return import_kwh, None
    return import_kwh, cost_uah / import_kwh


async def _gridlab_import_weighted_dam_mtd_kyiv(
    session: AsyncSession, device_id: int
) -> tuple[float, Optional[float]]:
    """Kyiv MTD import-weighted DAM for one GridLab BESS device."""
    today = _kyiv_today()
    return await _gridlab_import_weighted_dam_kyiv(
        session, device_id, _month_first(today), today
    )


def _parse_gridlab_device_id(raw: Optional[str]) -> Optional[int]:
    s = (raw or "").strip()
    if not s or not s.isdigit():
        return None
    try:
        n = int(s)
    except ValueError:
        return None
    return n if n > 0 else None


def _parse_plant_id(raw: Optional[str]) -> Optional[int]:
    """Positive integer plant id from query string (same rules as gridlabDeviceId)."""
    return _parse_gridlab_device_id(raw)


def _combine_import_weighted_dam(
    parts: list[tuple[float, Optional[float]]],
) -> tuple[float, Optional[float]]:
    """Merge per-member (import_kwh, dam_avg) into plant volume-weighted DAM."""
    total_imp = 0.0
    weighted = 0.0
    any_dam = False
    for imp_raw, dam in parts:
        try:
            imp = float(imp_raw or 0.0)
        except (TypeError, ValueError):
            continue
        if imp <= 1e-12 or dam is None:
            if imp > 1e-12:
                total_imp += imp
            continue
        try:
            dam_f = float(dam)
        except (TypeError, ValueError):
            total_imp += imp
            continue
        if dam_f != dam_f:  # NaN
            total_imp += imp
            continue
        total_imp += imp
        weighted += imp * dam_f
        any_dam = True
    if not any_dam or total_imp <= 1e-12:
        return total_imp, None
    return total_imp, weighted / total_imp


async def _member_import_weighted_dam_kyiv(
    session: AsyncSession,
    provider: str,
    source_id: str,
    start: date,
    end: date,
) -> tuple[float, Optional[float]]:
    """Import-weighted DAM for one plant member (deye/huawei/ubetter/gridlab)."""
    prov = (provider or "").strip().lower()
    sid = (source_id or "").strip()
    if not sid:
        return 0.0, None
    if prov == "deye":
        return await _deye_import_weighted_dam_kyiv(session, sid, start, end)
    if prov == "huawei":
        return await _huawei_import_weighted_dam_kyiv(session, sid, start, end)
    if prov == "ubetter":
        return await _ubetter_import_weighted_dam_kyiv(session, sid, start, end)
    if prov == "gridlab":
        gl = _parse_gridlab_device_id(sid)
        if not gl:
            return 0.0, None
        return await _gridlab_import_weighted_dam_kyiv(session, gl, start, end)
    return 0.0, None


async def _plant_import_weighted_dam_kyiv(
    session: AsyncSession,
    plant_id: int,
    start: date,
    end: date,
) -> tuple[float, Optional[float]]:
    """
    Plant-scoped import-weighted DAM: sum member import × DAM / sum import across
    all deye/huawei/ubetter/gridlab members.
    """
    from app.plant_store import get_plant

    plant = await get_plant(session, int(plant_id), include_members=True)
    if plant is None or not getattr(plant, "members", None):
        return 0.0, None
    # Sequential: one AsyncSession must not run concurrent awaits.
    parts: list[tuple[float, Optional[float]]] = []
    for row in plant.members:
        provider = str(getattr(row, "provider", "") or "")
        source_id = str(getattr(row, "source_id", "") or "")
        parts.append(
            await _member_import_weighted_dam_kyiv(session, provider, source_id, start, end)
        )
    return _combine_import_weighted_dam(parts)


async def _plant_import_weighted_dam_mtd_kyiv(
    session: AsyncSession, plant_id: int
) -> tuple[float, Optional[float]]:
    today = _kyiv_today()
    return await _plant_import_weighted_dam_kyiv(session, plant_id, _month_first(today), today)


async def _monthly_retail_tariff_bars(
    session: AsyncSession,
    months: int = 12,
    *,
    device_sn: Optional[str] = None,
    huawei_station_code: Optional[str] = None,
    ev_ports_acdc: Optional[str] = None,
    gridlab_device_id: Optional[int] = None,
    ubetter_sn: Optional[str] = None,
    plant_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """
    One bar per Kyiv calendar month: retail incl. distribution + VAT.

    Fleet (no device): plain average DAM over the month.
    Per Deye inverter: volume-weighted DAM from backfilled hourly import when present, else 5‑min samples.
    Plant: volume-weighted DAM across all plant members' grid import.
    Oldest month first.
    """
    if not oree_dam_configured():
        return []
    today = _kyiv_today()
    zone = settings.OREE_COMPARE_ZONE_EIC
    sn = (device_sn or "").strip()
    hw = (huawei_station_code or "").strip()
    ub = (ubetter_sn or "").strip()
    ev = (ev_ports_acdc or "").strip().lower()
    if ev not in ("dc", "ac", "bb"):
        ev = ""
    gl = int(gridlab_device_id) if gridlab_device_id and int(gridlab_device_id) > 0 else 0
    pid = int(plant_id) if plant_id and int(plant_id) > 0 else 0
    device_scope = bool(sn or hw or ev or gl or ub or pid)
    n = max(1, min(int(months), 36))
    raw_bars: list[dict[str, Any]] = []
    y, m = today.year, today.month
    for i in range(n):
        first = date(y, m, 1)
        if i == 0:
            end = today
            partial = True
        else:
            if m == 12:
                end = date(y, 12, 31)
            else:
                end = date(y, m + 1, 1) - timedelta(days=1)
            partial = False
        dam_avg: Optional[float] = None
        import_kwh: Optional[float] = None
        if device_scope:
            if pid:
                import_kwh, dam_avg = await _plant_import_weighted_dam_kyiv(session, pid, first, end)
            elif sn:
                import_kwh, dam_avg = await _deye_import_weighted_dam_kyiv(session, sn, first, end)
            elif hw:
                import_kwh, dam_avg = await _huawei_import_weighted_dam_kyiv(session, hw, first, end)
            elif ub:
                import_kwh, dam_avg = await _ubetter_import_weighted_dam_kyiv(session, ub, first, end)
            elif gl:
                import_kwh, dam_avg = await _gridlab_import_weighted_dam_kyiv(session, gl, first, end)
            else:
                import_kwh, dam_avg = await ev_port_import_weighted_dam_kyiv(session, ev, first, end)
        else:
            dam_avg = await _avg_dam_uah_per_kwh(session, zone, first, end)
        retail = _landing_retail_uah_per_kwh(dam_avg)
        fleet_avg_retail: Optional[float] = None
        if device_scope:
            calendar_dam_avg = await _avg_dam_uah_per_kwh(session, zone, first, end)
            fleet_avg_retail = _landing_retail_uah_per_kwh(calendar_dam_avg)
        raw_bars.append(
            {
                "monthStart": first.isoformat(),
                "monthLabel": f"{y:04d}-{m:02d}",
                "damAvgUahPerKwh": dam_avg,
                "retailUahPerKwh": retail,
                "fleetAvgRetailUahPerKwh": fleet_avg_retail,
                "gridImportKwh": import_kwh,
                "partialMonth": partial,
                "importWeighted": device_scope and dam_avg is not None,
            }
        )
        last_prev = first - timedelta(days=1)
        y, m = last_prev.year, last_prev.month
    raw_bars.reverse()
    return raw_bars


async def _avg_dam_uah_per_kwh(
    session: AsyncSession, zone: str, start: date, end: date
) -> Optional[float]:
    r = await session.execute(
        select(func.avg(OreeDamPrice.price_uah_mwh), func.count()).where(
            OreeDamPrice.zone_eic == zone,
            OreeDamPrice.trade_day >= start,
            OreeDamPrice.trade_day <= end,
        )
    )
    avg_mwh, cnt = r.one()
    if (cnt or 0) == 0 or avg_mwh is None:
        return None
    return float(avg_mwh) / 1000.0


async def _device_import_weighted_dam_mtd_kyiv(
    session: AsyncSession, device_sn: str
) -> tuple[float, Optional[float]]:
    """Kyiv MTD import-weighted DAM for one Deye inverter."""
    today = _kyiv_today()
    return await _deye_import_weighted_dam_kyiv(session, device_sn, _month_first(today), today)


async def _huawei_station_import_weighted_dam_mtd_kyiv(
    session: AsyncSession, station_code: str
) -> tuple[float, Optional[float]]:
    """Kyiv MTD import-weighted DAM for one Huawei plant."""
    today = _kyiv_today()
    return await _huawei_import_weighted_dam_kyiv(
        session, station_code, _month_first(today), today
    )


async def _finalize_landing_response(
    session: AsyncSession,
    payload: dict[str, Any],
    *,
    deye_device_sn_for_import_mtd: Optional[str] = None,
    huawei_station_code_for_import_mtd: Optional[str] = None,
    ev_ports_acdc_for_import_mtd: Optional[str] = None,
    gridlab_device_id_for_import_mtd: Optional[int] = None,
    ubetter_sn_for_import_mtd: Optional[str] = None,
    plant_id_for_import_mtd: Optional[int] = None,
) -> JSONResponse:
    """Attach Kyiv DAM month comparison and optional per-device/plant import-weighted DAM MTD."""
    today = _kyiv_today()
    zone = settings.OREE_COMPARE_ZONE_EIC
    dam: dict[str, Any] = {
        "configured": oree_dam_configured(),
        "zoneEic": zone,
        "currentMonthStart": None,
        "currentMonthEnd": None,
        "currentAvgUahPerKwh": None,
        "prevMonthStart": None,
        "prevMonthEnd": None,
        "prevAvgUahPerKwh": None,
        "pctChangeVsPrevMonth": None,
    }
    payload["dam"] = dam

    if not oree_dam_configured():
        return JSONResponse(content=payload, headers=_NO_STORE)

    first_mtd = _month_first(today)
    dam["currentMonthStart"] = first_mtd.isoformat()
    dam["currentMonthEnd"] = today.isoformat()
    prev_start, prev_end = _prev_calendar_month(today)
    dam["prevMonthStart"] = prev_start.isoformat()
    dam["prevMonthEnd"] = prev_end.isoformat()

    try:
        cur_avg = await _avg_dam_uah_per_kwh(session, zone, first_mtd, today)
        prev_avg = await _avg_dam_uah_per_kwh(session, zone, prev_start, prev_end)
        dam["currentAvgUahPerKwh"] = cur_avg
        dam["prevAvgUahPerKwh"] = prev_avg
        if cur_avg is not None and prev_avg is not None and prev_avg > 0:
            dam["pctChangeVsPrevMonth"] = (cur_avg - prev_avg) / prev_avg * 100.0
    except Exception as exc:
        logger.exception("landing-totals DAM averages: %s", exc)
        dam["detail"] = "dam_avg_failed"

    sn_imp = (deye_device_sn_for_import_mtd or "").strip()
    hw_imp = (huawei_station_code_for_import_mtd or "").strip()
    ub_imp = (ubetter_sn_for_import_mtd or "").strip()
    ev_imp = (ev_ports_acdc_for_import_mtd or "").strip().lower()
    if ev_imp not in ("dc", "ac", "bb"):
        ev_imp = ""
    gl_imp = (
        int(gridlab_device_id_for_import_mtd)
        if gridlab_device_id_for_import_mtd and int(gridlab_device_id_for_import_mtd) > 0
        else 0
    )
    plant_imp = (
        int(plant_id_for_import_mtd)
        if plant_id_for_import_mtd and int(plant_id_for_import_mtd) > 0
        else 0
    )
    if oree_dam_configured():
        if plant_imp:
            try:
                imp_kwh, wavg = await _plant_import_weighted_dam_mtd_kyiv(session, plant_imp)
                dam["currentMonthDeviceGridImportKwhMtd"] = imp_kwh
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = wavg
                prev_imp, prev_wavg = await _plant_import_weighted_dam_kyiv(
                    session, plant_imp, prev_start, prev_end
                )
                dam["prevMonthDeviceGridImportKwh"] = prev_imp
                dam["prevMonthDeviceImportWeightedAvgDamUahPerKwh"] = prev_wavg
            except Exception as exc:
                logger.exception("landing-totals plant import weighted DAM: %s", exc)
                dam["currentMonthDeviceGridImportKwhMtd"] = None
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = None
                dam["deviceImportDamDetail"] = "plant_import_dam_failed"
        elif sn_imp:
            try:
                imp_kwh, wavg = await _device_import_weighted_dam_mtd_kyiv(session, sn_imp)
                dam["currentMonthDeviceGridImportKwhMtd"] = imp_kwh
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = wavg
                prev_imp, prev_wavg = await _deye_import_weighted_dam_kyiv(
                    session, sn_imp, prev_start, prev_end
                )
                dam["prevMonthDeviceGridImportKwh"] = prev_imp
                dam["prevMonthDeviceImportWeightedAvgDamUahPerKwh"] = prev_wavg
            except Exception as exc:
                logger.exception("landing-totals device import weighted DAM: %s", exc)
                dam["currentMonthDeviceGridImportKwhMtd"] = None
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = None
                dam["deviceImportDamDetail"] = "device_import_dam_failed"
        elif hw_imp:
            try:
                imp_kwh, wavg = await _huawei_station_import_weighted_dam_mtd_kyiv(session, hw_imp)
                dam["currentMonthDeviceGridImportKwhMtd"] = imp_kwh
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = wavg
                prev_imp, prev_wavg = await _huawei_import_weighted_dam_kyiv(
                    session, hw_imp, prev_start, prev_end
                )
                dam["prevMonthDeviceGridImportKwh"] = prev_imp
                dam["prevMonthDeviceImportWeightedAvgDamUahPerKwh"] = prev_wavg
            except Exception as exc:
                logger.exception("landing-totals Huawei station import weighted DAM: %s", exc)
                dam["currentMonthDeviceGridImportKwhMtd"] = None
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = None
                dam["deviceImportDamDetail"] = "huawei_station_import_dam_failed"
        elif ub_imp:
            try:
                imp_kwh, wavg = await _ubetter_import_weighted_dam_mtd_kyiv(session, ub_imp)
                dam["currentMonthDeviceGridImportKwhMtd"] = imp_kwh
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = wavg
                prev_imp, prev_wavg = await _ubetter_import_weighted_dam_kyiv(
                    session, ub_imp, prev_start, prev_end
                )
                dam["prevMonthDeviceGridImportKwh"] = prev_imp
                dam["prevMonthDeviceImportWeightedAvgDamUahPerKwh"] = prev_wavg
            except Exception as exc:
                logger.exception("landing-totals Ubetter import weighted DAM: %s", exc)
                dam["currentMonthDeviceGridImportKwhMtd"] = None
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = None
                dam["deviceImportDamDetail"] = "ubetter_import_dam_failed"
        elif gl_imp:
            try:
                imp_kwh, wavg = await _gridlab_import_weighted_dam_mtd_kyiv(session, gl_imp)
                dam["currentMonthDeviceGridImportKwhMtd"] = imp_kwh
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = wavg
                prev_imp, prev_wavg = await _gridlab_import_weighted_dam_kyiv(
                    session, gl_imp, prev_start, prev_end
                )
                dam["prevMonthDeviceGridImportKwh"] = prev_imp
                dam["prevMonthDeviceImportWeightedAvgDamUahPerKwh"] = prev_wavg
            except Exception as exc:
                logger.exception("landing-totals GridLab import weighted DAM: %s", exc)
                dam["currentMonthDeviceGridImportKwhMtd"] = None
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = None
                dam["deviceImportDamDetail"] = "gridlab_import_dam_failed"
        elif ev_imp:
            try:
                imp_kwh, wavg = await ev_port_import_weighted_dam_mtd_kyiv(session, ev_imp)
                dam["currentMonthDeviceGridImportKwhMtd"] = imp_kwh
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = wavg
                prev_imp, prev_wavg = await ev_port_import_weighted_dam_kyiv(
                    session, ev_imp, prev_start, prev_end
                )
                dam["prevMonthDeviceGridImportKwh"] = prev_imp
                dam["prevMonthDeviceImportWeightedAvgDamUahPerKwh"] = prev_wavg
            except Exception as exc:
                logger.exception("landing-totals EV port import weighted DAM: %s", exc)
                dam["currentMonthDeviceGridImportKwhMtd"] = None
                dam["currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd"] = None
                dam["deviceImportDamDetail"] = "ev_port_import_dam_failed"

        # Export-weighted DAM (MTD + previous calendar month) — same shape as import-weighted.
        async def _attach_export_weighted(
            *,
            table: str,
            id_column: str,
            id_value: Any,
            detail_key: str,
        ) -> None:
            try:
                exp_kwh, rev = await _sample_export_revenue_kyiv(
                    session,
                    table=table,
                    id_column=id_column,
                    id_value=id_value,
                    d0=first_mtd,
                    d1=today,
                )
                dam["currentMonthDeviceGridExportKwhMtd"] = exp_kwh
                dam["currentMonthDeviceExportWeightedAvgDamUahPerKwhMtd"] = (
                    (rev / exp_kwh) if exp_kwh > 1e-12 else None
                )
                prev_exp, prev_rev = await _sample_export_revenue_kyiv(
                    session,
                    table=table,
                    id_column=id_column,
                    id_value=id_value,
                    d0=prev_start,
                    d1=prev_end,
                )
                dam["prevMonthDeviceGridExportKwh"] = prev_exp
                dam["prevMonthDeviceExportWeightedAvgDamUahPerKwh"] = (
                    (prev_rev / prev_exp) if prev_exp > 1e-12 else None
                )
            except Exception as exc:
                logger.exception("landing-totals %s export weighted DAM: %s", detail_key, exc)
                dam["currentMonthDeviceGridExportKwhMtd"] = None
                dam["currentMonthDeviceExportWeightedAvgDamUahPerKwhMtd"] = None
                dam["deviceExportDamDetail"] = f"{detail_key}_export_dam_failed"

        if sn_imp:
            await _attach_export_weighted(
                table="deye_soc_sample",
                id_column="device_sn",
                id_value=sn_imp,
                detail_key="deye",
            )
        elif hw_imp:
            await _attach_export_weighted(
                table="huawei_power_sample",
                id_column="station_code",
                id_value=hw_imp,
                detail_key="huawei",
            )
        elif ub_imp:
            await _attach_export_weighted(
                table="ubetter_power_sample",
                id_column="device_sn",
                id_value=ub_imp,
                detail_key="ubetter",
            )
        elif gl_imp:
            await _attach_export_weighted(
                table="gridlab_power_sample",
                id_column="device_id",
                id_value=gl_imp,
                detail_key="gridlab",
            )

    gb: dict[str, Any] = {"configured": oree_dam_configured()}
    if oree_dam_configured():
        try:
            pct_mtd, mom_pp, mom_y, mom_m = await _grid_balancing_kyiv_month_mom_fields(
                session,
                device_sn=sn_imp or None,
                huawei_station_code=hw_imp or None,
                ubetter_sn=ub_imp or None,
            )
            gb["balancingPctMtd"] = pct_mtd
            gb["kyivMonthMomDeltaPp"] = mom_pp
            gb["kyivMonthMomYear"] = mom_y
            gb["kyivMonthMomMonth"] = mom_m
        except Exception as exc:
            logger.exception("landing-totals grid balancing: %s", exc)
            gb["balancingPctMtd"] = None
            gb["kyivMonthMomDeltaPp"] = None
            gb["detail"] = "grid_balancing_failed"
    else:
        gb["balancingPctMtd"] = None
        gb["kyivMonthMomDeltaPp"] = None
    payload["gridBalancing"] = gb

    # All-time DAM import cost / export revenue for landing metric dropdown labels.
    payload["totalImportCostUah"] = None
    payload["totalExportRevenueUah"] = None
    # Plant scope uses PlantTotalsPanel for energy money; skip fleet fallback here.
    if oree_dam_configured() and not ev_imp and not plant_imp:
        try:
            if sn_imp:
                imp_uah, exp_uah = await _sample_import_export_dam_uah_all(
                    session,
                    table="deye_soc_sample",
                    id_column="device_sn",
                    id_value=sn_imp,
                )
            elif hw_imp:
                imp_uah, exp_uah = await _sample_import_export_dam_uah_all(
                    session,
                    table="huawei_power_sample",
                    id_column="station_code",
                    id_value=hw_imp,
                )
            elif ub_imp:
                imp_uah, exp_uah = await _sample_import_export_dam_uah_all(
                    session,
                    table="ubetter_power_sample",
                    id_column="device_sn",
                    id_value=ub_imp,
                )
            elif gl_imp:
                imp_uah, exp_uah = await _sample_import_export_dam_uah_all(
                    session,
                    table="gridlab_power_sample",
                    id_column="device_id",
                    id_value=gl_imp,
                )
            else:
                imp_uah, exp_uah = await _sample_import_export_dam_uah_all(
                    session, table="deye_soc_sample"
                )
            payload["totalImportCostUah"] = imp_uah
            payload["totalExportRevenueUah"] = exp_uah
        except Exception as exc:
            logger.exception("landing-totals import/export DAM UAH totals: %s", exc)

    return JSONResponse(content=payload, headers=_NO_STORE)


@router.get("/fleet-battery-capacity")
async def fleet_battery_capacity(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    """
    Fleet nominal BESS capacity (kWh/MWh) from the latest deep discharge per device:
    load − grid import − solar during the session window, scaled by SoC drop.
    """
    try:
        payload = await fleet_battery_capacity_summary(db)
    except Exception as exc:
        logger.exception("fleet-battery-capacity failed: %s", exc)
        return JSONResponse(
            content={"ok": False, "error": "fleet_battery_capacity_failed"},
            headers=_NO_STORE,
        )
    return JSONResponse(content=payload, headers=_NO_STORE)


@router.get("/device-battery-capacity")
async def device_battery_capacity(
    device_sn: str = Query(
        ...,
        alias="deviceSn",
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Per-device nominal kWh from the latest qualifying deep discharge."""
    try:
        cap = await estimate_device_capacity_kwh(db, device_sn)
    except Exception as exc:
        logger.exception("device-battery-capacity failed sn=%s: %s", device_sn, exc)
        return JSONResponse(
            content={"ok": False, "deviceSn": device_sn.strip(), "error": "device_battery_capacity_failed"},
            headers=_NO_STORE,
        )
    return JSONResponse(
        content={
            "ok": True,
            "deviceSn": device_sn.strip(),
            "capacityKwh": round(cap, 1) if cap is not None else None,
            "capacityMwh": round(cap / 1000.0, 2) if cap is not None else None,
        },
        headers=_NO_STORE,
    )


@router.get("/landing-totals")
async def landing_totals(
    device_sn: Optional[str] = Query(
        default=None,
        alias="deviceSn",
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Optional Deye inverter serial — when set, totalExportKwh is for this device only.",
    ),
    huawei_station_code: Optional[str] = Query(
        default=None,
        alias="huaweiStationCode",
        min_length=1,
        max_length=64,
        pattern=r"^[\w\-.=]+$",
        description="Optional Huawei FusionSolar plant code — when set, totals use huawei_power_sample only.",
    ),
    ubetter_sn: Optional[str] = Query(
        default=None,
        alias="ubetterSn",
        min_length=1,
        max_length=128,
        pattern=r"^[\w\-.]+$",
        description="Optional Ubetter device serial — when set, totals use ubetter_power_sample only.",
    ),
    ev_ports_acdc: Optional[str] = Query(
        default=None,
        alias="evPortsAcdc",
        min_length=2,
        max_length=2,
        pattern=r"^(dc|ac|bb)$",
        description="Optional EV fleet (dc|ac|bb) — monthly rates from ev_port_power_sample import.",
    ),
    gridlab_device_id: Optional[str] = Query(
        default=None,
        alias="gridlabDeviceId",
        min_length=1,
        max_length=16,
        pattern=r"^[0-9]+$",
        description="Optional GridLab BESS device id — import-weighted DAM from gridlab_power_sample.",
    ),
    plant_id: Optional[str] = Query(
        default=None,
        alias="plantId",
        min_length=1,
        max_length=16,
        pattern=r"^[0-9]+$",
        description="Optional plant id — import-weighted DAM across all plant members.",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    ``totalExportKwh`` is the plain sum of grid export energy from 5‑min ``deye_soc_sample`` rows (all inverters,
    or one device when ``deviceSn`` is set). It does **not** use peak-DAM or manual-discharge session aggregates.
    Also DAM average UAH/kWh for Kyiv current month MTD vs previous full calendar month (OREE_COMPARE_ZONE_EIC).
    When ``deviceSn`` is set, ``dam.currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd`` is the volume-weighted
    OREE DAM UAH/kWh over grid import for Kyiv MTD. Completed days in ``deye_hourly_energy`` use backfilled
    ``import_kwh``; the current Kyiv day and other hours use 5‑min samples (``grid_power_w > 0``, W/12000).
    ``dam.currentMonthDeviceGridImportKwhMtd`` is the matched import kWh sum.
    ``arbitrageRevenueUah`` is the sum over Kyiv days of per‑day net (export − import) × DAM UAH/kWh on
    hourly buckets from ``deye_soc_sample``, matching the DAM chart «arbitrage for this day» summed across days.
    ``arbitrageKyivMonthMomPct`` compares current Kyiv month MTD arbitrage to the same calendar-day span
    in the previous Kyiv month (``arbitrageKyivMonthMomYear`` / ``arbitrageKyivMonthMomMonth`` label the month).

    ``peakDamLastSession`` (name kept for compatibility) carries **cumulative** peak auto-discharge export kWh:
    sum of every ``export_session_kwh`` in ``deye_peak_auto_discharge_fired`` for the device, or fleet-wide sum
    of all such rows when ``deviceSn`` is omitted. Values are **capped** at ``totalExportKwh`` when session sums
    exceed the plain sample total (inconsistent DB / seeds).

    ``manualDischargeLastSession`` (name kept for compatibility) is **cumulative** manual UI/API discharge export kWh:
    sum of every ``export_session_kwh`` in ``deye_manual_discharge_session``, same device vs fleet-wide pattern.
    Also capped at ``totalExportKwh`` when above the sample total.

    When ``deviceSn`` is set, ``lostSolarKwhTotal`` is the sum of per-day clipped-PV estimates (same model as the
    DAM chart) over every Kyiv calendar day that has ``deye_soc_sample`` rows for that device. Missing or failed
    aggregate yields ``0.0``.

    When ``huaweiStationCode`` is set, ``totalExportKwh`` and arbitrage come from ``huawei_power_sample`` for that
    plant; peak/manual session fields are omitted. ``dam.currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd`` uses
    the same import-weighted hourly DAM join over ``huawei_power_sample`` (``grid_power_w > 0``) Kyiv MTD as for
    Deye. ``deviceSn`` must not be sent together with ``huaweiStationCode``.

    When ``gridlabDeviceId`` is set, ``totalExportKwh`` is PCC hourly-meter export (filled from
    ``gridlab_power_sample`` where meter hours are missing). ``dam.currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd``
    uses the same import-weighted hourly DAM join over ``gridlab_power_sample`` (``grid_power_w > 0``) as for Deye.

    When ``ubetterSn`` is set, ``totalExportKwh`` and import-weighted DAM come from ``ubetter_power_sample``
    for that device (``grid_power_w < 0`` export, ``grid_power_w > 0`` import). Mutually exclusive with other scopes.

    When ``plantId`` is set, ``dam.currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd`` is the volume-weighted
    DAM across all plant members' grid import (Deye/Huawei/Ubetter/GridLab). Mutually exclusive with other scopes.
    """
    hw = (huawei_station_code or "").strip()
    sn_req = (device_sn or "").strip()
    ub = (ubetter_sn or "").strip()
    ev = (ev_ports_acdc or "").strip().lower()
    if ev not in ("dc", "ac", "bb"):
        ev = ""
    gl = _parse_gridlab_device_id(gridlab_device_id)
    pid = _parse_plant_id(plant_id)
    scope_count = sum(1 for x in (hw, sn_req, ev, gl, ub, pid) if x)
    if scope_count > 1:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "landing_totals_scope_mutually_exclusive"},
            headers=_NO_STORE,
        )

    if pid:
        payload_plant: dict[str, Any] = {
            "ok": True,
            "exportScope": "plant",
            "plantId": pid,
        }
        return await _finalize_landing_response(
            db,
            payload_plant,
            plant_id_for_import_mtd=pid,
        )

    if ev:
        payload_ev: dict[str, Any] = {"ok": True, "exportScope": "ev_ports", "evPortsAcdc": ev}
        return await _finalize_landing_response(
            db,
            payload_ev,
            ev_ports_acdc_for_import_mtd=ev,
        )

    if gl:
        payload_gl: dict[str, Any] = {"ok": True, "exportScope": "gridlab", "gridlabDeviceId": gl}
        try:
            payload_gl["totalExportKwh"] = await _sum_gridlab_export_kwh(db, gl)
        except Exception as exc:
            logger.exception("landing-totals GridLab export sum: %s", exc)
            payload_gl["totalExportKwh"] = None
            payload_gl["exportError"] = "export_sum_failed"
        return await _finalize_landing_response(
            db,
            payload_gl,
            gridlab_device_id_for_import_mtd=gl,
        )

    if ub:
        payload_ub: dict[str, Any] = {"ok": True, "exportScope": "ubetter", "ubetterSn": ub}
        try:
            payload_ub["totalExportKwh"] = await _sum_ubetter_export_kwh(db, ub)
        except Exception as exc:
            logger.exception("landing-totals Ubetter export sum: %s", exc)
            payload_ub["totalExportKwh"] = None
            payload_ub["exportError"] = "export_sum_failed"
        try:
            lost_total = await sum_lost_solar_all_sample_kyiv_days_ubetter(
                db, ub, lat=None, lon=None
            )
            payload_ub["lostSolarKwhTotal"] = float(lost_total) if lost_total is not None else 0.0
        except Exception as exc:
            logger.exception("landing-totals Ubetter lost solar total: %s", exc)
            payload_ub["lostSolarKwhTotal"] = 0.0
        return await _finalize_landing_response(
            db,
            payload_ub,
            ubetter_sn_for_import_mtd=ub,
        )

    if hw:
        payload: dict[str, Any] = {"ok": True, "exportScope": "huawei", "huaweiStationCode": hw}
        try:
            payload["totalExportKwh"] = await _sum_huawei_export_kwh(db, hw)
        except Exception as exc:
            logger.exception("landing-totals Huawei export sum: %s", exc)
            payload["totalExportKwh"] = None
            payload["exportError"] = "export_sum_failed"
        try:
            payload["arbitrageRevenueUah"] = await _sum_arbitrage_revenue_uah_huawei(db, hw)
        except Exception as exc:
            logger.exception("landing-totals Huawei arbitrage sum: %s", exc)
            payload["arbitrageRevenueUah"] = None
            payload["arbitrageError"] = "arbitrage_sum_failed"
        try:
            mom_pct, mom_y, mom_m = await _arbitrage_kyiv_month_mom_fields_huawei(db, hw)
            payload["arbitrageKyivMonthMomPct"] = mom_pct
            payload["arbitrageKyivMonthMomYear"] = mom_y
            payload["arbitrageKyivMonthMomMonth"] = mom_m
        except Exception as exc:
            logger.exception("landing-totals Huawei arbitrage MoM: %s", exc)
            payload["arbitrageKyivMonthMomPct"] = None
            payload["arbitrageKyivMonthMomYear"] = None
            payload["arbitrageKyivMonthMomMonth"] = None
        return await _finalize_landing_response(
            db, payload, deye_device_sn_for_import_mtd=None, huawei_station_code_for_import_mtd=hw
        )

    payload: dict[str, Any] = {"ok": True, "exportScope": "device" if device_sn else "fleet"}
    if device_sn:
        payload["deviceSn"] = device_sn.strip()
    try:
        payload["totalExportKwh"] = await _sum_export_kwh(db, device_sn)
    except Exception as exc:
        logger.exception("landing-totals export sum: %s", exc)
        payload["totalExportKwh"] = None
        payload["exportError"] = "export_sum_failed"

    try:
        payload["arbitrageRevenueUah"] = await _sum_arbitrage_revenue_uah(db, device_sn)
    except Exception as exc:
        logger.exception("landing-totals arbitrage sum: %s", exc)
        payload["arbitrageRevenueUah"] = None
        payload["arbitrageError"] = "arbitrage_sum_failed"

    try:
        mom_pct, mom_y, mom_m = await _arbitrage_kyiv_month_mom_fields(db, device_sn)
        payload["arbitrageKyivMonthMomPct"] = mom_pct
        payload["arbitrageKyivMonthMomYear"] = mom_y
        payload["arbitrageKyivMonthMomMonth"] = mom_m
    except Exception as exc:
        logger.exception("landing-totals arbitrage MoM: %s", exc)
        payload["arbitrageKyivMonthMomPct"] = None
        payload["arbitrageKyivMonthMomYear"] = None
        payload["arbitrageKyivMonthMomMonth"] = None

    if device_sn:
        try:
            peak_cum = await _peak_dam_cumulative_export_kwh_for_device(db, device_sn)
            if peak_cum:
                payload["peakDamLastSession"] = peak_cum
        except Exception as exc:
            logger.exception("landing-totals peak DAM cumulative kWh: %s", exc)
        try:
            manual_cum = await _manual_discharge_cumulative_export_kwh_for_device(db, device_sn)
            if manual_cum:
                payload["manualDischargeLastSession"] = manual_cum
        except Exception as exc:
            logger.exception("landing-totals manual discharge cumulative kWh: %s", exc)
        lat: Optional[float] = None
        lon: Optional[float] = None
        try:
            lat, lon = await get_inverter_station_coordinates(device_sn.strip())
        except Exception as exc:
            logger.warning(
                "landing-totals lost solar total: station coords unavailable (%s); using synthetic clear-sky weights",
                exc,
            )
        try:
            lost_total = await sum_lost_solar_all_sample_kyiv_days(
                db, device_sn.strip(), lat=lat, lon=lon
            )
            # Always a number so the landing counter shows a total (0 when no computable days).
            payload["lostSolarKwhTotal"] = float(lost_total) if lost_total is not None else 0.0
        except Exception as exc:
            logger.exception("landing-totals lost solar total: %s", exc)
            payload["lostSolarKwhTotal"] = 0.0
    else:
        try:
            peak_sum = await _fleet_sum_all_peak_dam_export_kwh(db)
            payload["peakDamLastSession"] = {
                "exportSessionKwh": peak_sum,
                "fleetAggregate": True,
                "allTimePeakExportTotal": True,
            }
        except Exception as exc:
            logger.exception("landing-totals fleet peak DAM cumulative kWh: %s", exc)
        try:
            manual_sum = await _fleet_sum_all_manual_discharge_export_kwh(db)
            payload["manualDischargeLastSession"] = {
                "exportSessionKwh": manual_sum,
                "fleetAggregate": True,
                "allTimeManualExportTotal": True,
            }
        except Exception as exc:
            logger.exception("landing-totals fleet manual discharge cumulative kWh: %s", exc)

    _clamp_session_cumulative_to_total_export(payload)

    deye_sn_mtd = device_sn.strip() if device_sn else None
    return await _finalize_landing_response(
        db, payload, deye_device_sn_for_import_mtd=deye_sn_mtd
    )


async def _hourly_export_bars_kyiv(
    session: AsyncSession,
    *,
    device_sn: Optional[str],
    days: int,
    hourly_scope: str,
) -> dict[str, Any]:
    """
    Per Kyiv calendar hour: grid export kWh from 5‑min samples (|W|/12000 when grid_power_w < 0).

    ``hourly_scope``: ``total`` — all grid export; ``peak`` — only buckets inside peak-DAM auto session
    windows; ``manual`` — only buckets inside manual discharge session windows.
    DAM UAH/kWh joined on Kyiv day/hour.
    """
    today = _kyiv_today()
    d_end = today
    d_start = today - timedelta(days=max(1, days) - 1)
    zone = settings.OREE_COMPARE_ZONE_EIC
    sn = (device_sn or "").strip()
    use_device = bool(sn)

    if hourly_scope == "peak":
        sql = """
            WITH session_windows AS (
                SELECT
                    f.device_sn,
                    f.export_session_start_at,
                    f.export_session_end_at
                FROM deye_peak_auto_discharge_fired f
                WHERE f.export_session_start_at IS NOT NULL
                  AND f.export_session_end_at IS NOT NULL
                  AND (:use_device = false OR f.device_sn = :sn)
            ),
            hourly AS (
                SELECT
                    ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) AS kyiv_day,
                    (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int) AS kyiv_hour,
                    SUM(
                        CASE WHEN s.grid_power_w < 0
                        THEN ABS(s.grid_power_w)::double precision / 12000.0
                        ELSE 0 END
                    ) AS export_kwh
                FROM deye_soc_sample s
                INNER JOIN session_windows w
                    ON s.device_sn = w.device_sn
                   AND s.bucket_start >= w.export_session_start_at
                   AND s.bucket_start <= w.export_session_end_at
                WHERE ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d_start
                  AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d_end
                  AND (:use_device = false OR s.device_sn = :sn)
                GROUP BY 1, 2
            )
            SELECT
                h.kyiv_day,
                h.kyiv_hour,
                h.export_kwh,
                (p.price_uah_mwh / 1000.0) AS dam_uah_per_kwh
            FROM hourly h
            LEFT JOIN oree_dam_price p ON p.trade_day = h.kyiv_day
                AND p.zone_eic = :zone
                AND p.period = h.kyiv_hour + 1
            WHERE h.export_kwh > 1e-9
            ORDER BY h.kyiv_day, h.kyiv_hour
        """
    elif hourly_scope == "manual":
        sql = """
            WITH session_windows AS (
                SELECT
                    m.device_sn,
                    m.export_session_start_at,
                    m.export_session_end_at
                FROM deye_manual_discharge_session m
                WHERE m.export_session_start_at IS NOT NULL
                  AND m.export_session_end_at IS NOT NULL
                  AND (:use_device = false OR m.device_sn = :sn)
            ),
            hourly AS (
                SELECT
                    ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) AS kyiv_day,
                    (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int) AS kyiv_hour,
                    SUM(
                        CASE WHEN s.grid_power_w < 0
                        THEN ABS(s.grid_power_w)::double precision / 12000.0
                        ELSE 0 END
                    ) AS export_kwh
                FROM deye_soc_sample s
                INNER JOIN session_windows w
                    ON s.device_sn = w.device_sn
                   AND s.bucket_start >= w.export_session_start_at
                   AND s.bucket_start <= w.export_session_end_at
                WHERE ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d_start
                  AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d_end
                  AND (:use_device = false OR s.device_sn = :sn)
                GROUP BY 1, 2
            )
            SELECT
                h.kyiv_day,
                h.kyiv_hour,
                h.export_kwh,
                (p.price_uah_mwh / 1000.0) AS dam_uah_per_kwh
            FROM hourly h
            LEFT JOIN oree_dam_price p ON p.trade_day = h.kyiv_day
                AND p.zone_eic = :zone
                AND p.period = h.kyiv_hour + 1
            WHERE h.export_kwh > 1e-9
            ORDER BY h.kyiv_day, h.kyiv_hour
        """
    else:
        sql = """
            WITH hourly AS (
                SELECT
                    ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) AS kyiv_day,
                    (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int) AS kyiv_hour,
                    SUM(
                        CASE WHEN s.grid_power_w < 0
                        THEN ABS(s.grid_power_w)::double precision / 12000.0
                        ELSE 0 END
                    ) AS export_kwh
                FROM deye_soc_sample s
                WHERE ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d_start
                  AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d_end
                  AND (:use_device = false OR s.device_sn = :sn)
                GROUP BY 1, 2
            )
            SELECT
                h.kyiv_day,
                h.kyiv_hour,
                h.export_kwh,
                (p.price_uah_mwh / 1000.0) AS dam_uah_per_kwh
            FROM hourly h
            LEFT JOIN oree_dam_price p ON p.trade_day = h.kyiv_day
                AND p.zone_eic = :zone
                AND p.period = h.kyiv_hour + 1
            WHERE h.export_kwh > 1e-9
            ORDER BY h.kyiv_day, h.kyiv_hour
        """
    r = await session.execute(
        text(sql),
        {
            "d_start": d_start,
            "d_end": d_end,
            "use_device": use_device,
            "sn": sn,
            "zone": zone,
        },
    )
    rows = r.mappings().all()
    bars: list[dict[str, Any]] = []
    for row in rows:
        kd = row["kyiv_day"]
        kh = int(row["kyiv_hour"])
        ek = float(row["export_kwh"] or 0.0)
        dam = row["dam_uah_per_kwh"]
        bars.append(
            {
                "dayIso": kd.isoformat() if hasattr(kd, "isoformat") else str(kd),
                "hour": kh,
                "exportKwh": ek,
                "damUahPerKwh": float(dam) if dam is not None else None,
            }
        )
    return {
        "exportScope": "device" if use_device else "fleet",
        **({"deviceSn": sn} if use_device else {}),
        "zoneEic": zone,
        "kyivDayStart": d_start.isoformat(),
        "kyivDayEnd": d_end.isoformat(),
        "days": max(1, days),
        "hourlyScope": hourly_scope,
        "bars": bars,
    }


async def _hourly_export_bars_kyiv_gridlab(
    session: AsyncSession,
    *,
    device_id: int,
    days: int,
    hourly_scope: str,
) -> dict[str, Any]:
    """
    Per Kyiv calendar hour: GridLab PCC ``energy_export_kwh``, with 5‑min sample fallback.

    Peak / manual session scopes do not apply (read-only BESS) — returns empty bars.
    """
    today = _kyiv_today()
    d_end = today
    d_start = today - timedelta(days=max(1, days) - 1)
    zone = settings.OREE_COMPARE_ZONE_EIC
    payload: dict[str, Any] = {
        "exportScope": "gridlab",
        "gridlabDeviceId": int(device_id),
        "zoneEic": zone,
        "kyivDayStart": d_start.isoformat(),
        "kyivDayEnd": d_end.isoformat(),
        "days": max(1, days),
        "hourlyScope": hourly_scope,
        "bars": [],
    }
    if hourly_scope in ("peak", "manual") or device_id <= 0:
        return payload

    pcc = int(settings.GRIDLAB_PCC_METER_ID)
    sql = """
        WITH meter AS (
            SELECT
                m.target_date AS kyiv_day,
                m.hour AS kyiv_hour,
                m.energy_export_kwh::double precision AS export_kwh
            FROM gridlab_hourly_meter m
            WHERE m.device_id = :did
              AND m.meter_id = :pcc
              AND m.target_date >= :d_start
              AND m.target_date <= :d_end
              AND m.energy_export_kwh IS NOT NULL
        ),
        samples AS (
            SELECT
                ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) AS kyiv_day,
                (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int) AS kyiv_hour,
                SUM(
                    CASE WHEN s.grid_power_w < 0
                    THEN ABS(s.grid_power_w)::double precision / 12000.0
                    ELSE 0 END
                ) AS export_kwh
            FROM gridlab_power_sample s
            WHERE s.device_id = :did
              AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d_start
              AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d_end
            GROUP BY 1, 2
        ),
        hourly AS (
            SELECT
                COALESCE(m.kyiv_day, s.kyiv_day) AS kyiv_day,
                COALESCE(m.kyiv_hour, s.kyiv_hour) AS kyiv_hour,
                COALESCE(m.export_kwh, s.export_kwh) AS export_kwh
            FROM meter m
            FULL OUTER JOIN samples s
                ON m.kyiv_day = s.kyiv_day AND m.kyiv_hour = s.kyiv_hour
        )
        SELECT
            h.kyiv_day,
            h.kyiv_hour,
            h.export_kwh,
            (p.price_uah_mwh / 1000.0) AS dam_uah_per_kwh
        FROM hourly h
        LEFT JOIN oree_dam_price p ON p.trade_day = h.kyiv_day
            AND p.zone_eic = :zone
            AND p.period = h.kyiv_hour + 1
        WHERE h.export_kwh > 1e-9
        ORDER BY h.kyiv_day, h.kyiv_hour
    """
    r = await session.execute(
        text(sql),
        {
            "did": int(device_id),
            "pcc": pcc,
            "d_start": d_start,
            "d_end": d_end,
            "zone": zone,
        },
    )
    bars: list[dict[str, Any]] = []
    for row in r.mappings().all():
        kd = row["kyiv_day"]
        kh = int(row["kyiv_hour"])
        ek = float(row["export_kwh"] or 0.0)
        dam = row["dam_uah_per_kwh"]
        bars.append(
            {
                "dayIso": kd.isoformat() if hasattr(kd, "isoformat") else str(kd),
                "hour": kh,
                "exportKwh": ek,
                "damUahPerKwh": float(dam) if dam is not None else None,
            }
        )
    payload["bars"] = bars
    return payload


async def _lost_solar_hourly_bars_kyiv(
    session: AsyncSession,
    *,
    device_sn: Optional[str] = None,
    ubetter_sn: Optional[str] = None,
    days: int,
) -> dict[str, Any]:
    sn = (device_sn or "").strip()
    ub = (ubetter_sn or "").strip()
    if not sn and not ub:
        return {
            "chartKind": "lost_solar",
            "deviceSn": "",
            "ubetterSn": "",
            "zoneEic": settings.OREE_COMPARE_ZONE_EIC,
            "kyivDayStart": _kyiv_today().isoformat(),
            "kyivDayEnd": _kyiv_today().isoformat(),
            "days": max(1, days),
            "bars": [],
        }

    lat: Optional[float] = None
    lon: Optional[float] = None
    if sn:
        try:
            lat, lon = await get_inverter_station_coordinates(sn)
        except Exception as exc:
            logger.warning(
                "lost-solar-hourly-bars: station coords unavailable (%s); using synthetic clear-sky weights",
                exc,
            )

    end = _kyiv_today()
    n = max(1, min(31, int(days)))
    d_start = end - timedelta(days=n - 1)
    zone = settings.OREE_COMPARE_ZONE_EIC

    bars_raw: list[tuple[date, int, float]] = []
    for k in range(n):
        d = end - timedelta(days=k)
        if ub:
            br = await lost_solar_hourly_breakdown_one_kyiv_day_ubetter(
                session, ub, d, lat=lat, lon=lon
            )
        else:
            br = await lost_solar_hourly_breakdown_one_kyiv_day(session, sn, d, lat=lat, lon=lon)
        if not br:
            continue
        for hour, lkwh in br:
            if lkwh > 1e-9:
                bars_raw.append((d, int(hour), float(lkwh)))

    bars_raw.sort(key=lambda x: (x[0], x[1]))

    dam_map: dict[tuple[date, int], Optional[float]] = {}
    if bars_raw:
        r = await session.execute(
            text(
                """
                SELECT trade_day, period, (price_uah_mwh / 1000.0) AS dam_uah_per_kwh
                FROM oree_dam_price
                WHERE zone_eic = :zone
                  AND trade_day >= :d_start
                  AND trade_day <= :d_end
                """
            ),
            {"zone": zone, "d_start": d_start, "d_end": end},
        )
        for row in r.mappings().all():
            td = row["trade_day"]
            if hasattr(td, "date"):
                td = td.date()
            period = int(row["period"])
            dam_map[(td, period)] = float(row["dam_uah_per_kwh"]) if row["dam_uah_per_kwh"] is not None else None

    bars: list[dict[str, Any]] = []
    for kd, kh, lkwh in bars_raw:
        if hasattr(kd, "date"):
            kd = kd.date()
        dam = dam_map.get((kd, kh + 1))
        bars.append(
            {
                "dayIso": kd.isoformat() if hasattr(kd, "isoformat") else str(kd),
                "hour": kh,
                "lostSolarKwh": lkwh,
                "damUahPerKwh": dam,
            }
        )

    return {
        "chartKind": "lost_solar",
        "deviceSn": sn or None,
        "ubetterSn": ub or None,
        "zoneEic": zone,
        "kyivDayStart": d_start.isoformat(),
        "kyivDayEnd": end.isoformat(),
        "days": n,
        "bars": bars,
    }


@router.get("/monthly-grid-balancing-bars")
async def monthly_grid_balancing_bars(
    months: int = Query(
        default=12,
        ge=1,
        le=36,
        description="Number of Kyiv calendar months ending with the current month (MTD).",
    ),
    device_sn: Optional[str] = Query(
        default=None,
        alias="deviceSn",
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter — grid import in low-DAM hours from deye_soc_sample.",
    ),
    huawei_station_code: Optional[str] = Query(
        default=None,
        alias="huaweiStationCode",
        min_length=1,
        max_length=64,
        pattern=r"^[\w\-.=]+$",
        description="Huawei plant — grid import in low-DAM hours from huawei_power_sample.",
    ),
    ubetter_sn: Optional[str] = Query(
        default=None,
        alias="ubetterSn",
        min_length=1,
        max_length=128,
        pattern=r"^[\w\-.]+$",
        description="Ubetter device — grid import from ubetter_power_sample.",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    Monthly «Grid balancing» bars: average daily score from peak DAM hour ±1 import share.

    Peak DAM hour = clock hour with the highest DAM UAH/kWh that trade day (earliest tie).
    """
    sn = (device_sn or "").strip()
    hw = (huawei_station_code or "").strip()
    ub = (ubetter_sn or "").strip()
    scope_count = sum(1 for x in (sn, hw, ub) if x)
    if scope_count > 1:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "scope_mutually_exclusive"},
            headers=_NO_STORE,
        )
    if not oree_dam_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "zoneEic": settings.OREE_COMPARE_ZONE_EIC,
                "months": months,
                "bars": [],
            },
            headers=_NO_STORE,
        )
    try:
        bars = await _monthly_grid_balancing_bars(
            db,
            months=months,
            device_sn=sn or None,
            huawei_station_code=hw or None,
            ubetter_sn=ub or None,
        )
        scope = "device" if sn else "huawei" if hw else "ubetter" if ub else "fleet"
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "zoneEic": settings.OREE_COMPARE_ZONE_EIC,
                "months": len(bars),
                "scope": scope,
                "deviceSn": sn or None,
                "huaweiStationCode": hw or None,
                "ubetterSn": ub or None,
                "bars": bars,
            },
            headers=_NO_STORE,
        )
    except Exception as exc:
        logger.exception("monthly-grid-balancing-bars: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "monthly_grid_balancing_bars_failed"},
            headers=_NO_STORE,
        )


@router.get("/monthly-retail-tariff-bars")
async def monthly_retail_tariff_bars(
    months: int = Query(
        default=12,
        ge=1,
        le=36,
        description="Number of Kyiv calendar months ending with the current month (MTD).",
    ),
    device_sn: Optional[str] = Query(
        default=None,
        alias="deviceSn",
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter — import-weighted DAM per month; backfill hours override 5-min samples.",
    ),
    huawei_station_code: Optional[str] = Query(
        default=None,
        alias="huaweiStationCode",
        min_length=1,
        max_length=64,
        pattern=r"^[\w\-.=]+$",
        description="Huawei plant — import-weighted DAM per month from huawei_power_sample.",
    ),
    ubetter_sn: Optional[str] = Query(
        default=None,
        alias="ubetterSn",
        min_length=1,
        max_length=128,
        pattern=r"^[\w\-.]+$",
        description="Ubetter device — import-weighted DAM per month from ubetter_power_sample.",
    ),
    ev_ports_acdc: Optional[str] = Query(
        default=None,
        alias="evPortsAcdc",
        min_length=2,
        max_length=2,
        pattern=r"^(dc|ac|bb)$",
        description="EV fleet (dc|ac|bb) — import-weighted DAM per month from ev_port_power_sample.",
    ),
    gridlab_device_id: Optional[str] = Query(
        default=None,
        alias="gridlabDeviceId",
        min_length=1,
        max_length=16,
        pattern=r"^[0-9]+$",
        description="GridLab BESS device id — import-weighted DAM per month from gridlab_power_sample.",
    ),
    plant_id: Optional[str] = Query(
        default=None,
        alias="plantId",
        min_length=1,
        max_length=16,
        pattern=r"^[0-9]+$",
        description="Plant id — import-weighted DAM per month across all plant members.",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    Monthly retail tariff (DAM + distribution + VAT) for the landing «Monthly rates» bar chart.

    Without deviceSn/huaweiStationCode/ubetterSn/gridlabDeviceId/plantId: fleet average DAM per month.
    With device or plant: volume-weighted DAM from that scope's grid import × hourly DAM.
    Each device/plant-scoped bar also includes ``fleetAvgRetailUahPerKwh`` (Ukraine calendar DAM + dist + VAT).
    """
    sn = (device_sn or "").strip()
    hw = (huawei_station_code or "").strip()
    ub = (ubetter_sn or "").strip()
    ev = (ev_ports_acdc or "").strip().lower()
    if ev not in ("dc", "ac", "bb"):
        ev = ""
    gl = _parse_gridlab_device_id(gridlab_device_id)
    pid = _parse_plant_id(plant_id)
    scope_count = sum(1 for x in (sn, hw, ev, gl, ub, pid) if x)
    if scope_count > 1:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "scope_mutually_exclusive"},
            headers=_NO_STORE,
        )
    if not oree_dam_configured():
        return JSONResponse(
            content={
                "ok": False,
                "configured": False,
                "zoneEic": settings.OREE_COMPARE_ZONE_EIC,
                "months": months,
                "bars": [],
            },
            headers=_NO_STORE,
        )
    try:
        bars = await _monthly_retail_tariff_bars(
            db,
            months=months,
            device_sn=sn or None,
            huawei_station_code=hw or None,
            ev_ports_acdc=ev or None,
            gridlab_device_id=gl,
            ubetter_sn=ub or None,
            plant_id=pid,
        )
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "zoneEic": settings.OREE_COMPARE_ZONE_EIC,
                "months": len(bars),
                "scope": (
                    "import_weighted_dam"
                    if (sn or hw or ev or gl or ub or pid)
                    else "fleet_dam_avg"
                ),
                "deviceSn": sn or None,
                "huaweiStationCode": hw or None,
                "ubetterSn": ub or None,
                "evPortsAcdc": ev or None,
                "gridlabDeviceId": gl,
                "plantId": pid,
                "bars": bars,
            },
            headers=_NO_STORE,
        )
    except Exception as exc:
        logger.exception("monthly-retail-tariff-bars: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "monthly_retail_tariff_bars_failed"},
            headers=_NO_STORE,
        )


@router.get("/monthly-export-bars")
async def monthly_export_bars(
    months: int = Query(
        default=12,
        ge=1,
        le=36,
        description="Number of Kyiv calendar months ending with the current month (MTD).",
    ),
    device_sn: Optional[str] = Query(
        default=None,
        alias="deviceSn",
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter — monthly export kWh + DAM revenue from deye_soc_sample.",
    ),
    huawei_station_code: Optional[str] = Query(
        default=None,
        alias="huaweiStationCode",
        min_length=1,
        max_length=64,
        pattern=r"^[\w\-.=]+$",
        description="Huawei plant — monthly export from huawei_power_sample.",
    ),
    ubetter_sn: Optional[str] = Query(
        default=None,
        alias="ubetterSn",
        min_length=1,
        max_length=128,
        pattern=r"^[\w\-.]+$",
        description="Ubetter device — monthly export from ubetter_power_sample.",
    ),
    gridlab_device_id: Optional[str] = Query(
        default=None,
        alias="gridlabDeviceId",
        min_length=1,
        max_length=16,
        pattern=r"^[0-9]+$",
        description="GridLab BESS device id — monthly export from gridlab_power_sample.",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    Monthly grid export (kWh) and DAM revenue (UAH) for the landing «Total export» chart.

    Layout matches monthly retail tariff bars: one category per Kyiv calendar month.
    Without a device scope, sums the Deye fleet samples.
    """
    sn = (device_sn or "").strip()
    hw = (huawei_station_code or "").strip()
    ub = (ubetter_sn or "").strip()
    gl = _parse_gridlab_device_id(gridlab_device_id)
    scope_count = sum(1 for x in (sn, hw, ub, gl) if x)
    if scope_count > 1:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "scope_mutually_exclusive"},
            headers=_NO_STORE,
        )
    try:
        bars = await _monthly_export_bars(
            db,
            months=months,
            device_sn=sn or None,
            huawei_station_code=hw or None,
            ubetter_sn=ub or None,
            gridlab_device_id=gl,
        )
        # Keep only months with export volume or DAM revenue.
        bars = [
            b
            for b in bars
            if (b.get("exportKwh") or 0) > 1e-9 or (b.get("exportRevenueUah") or 0) > 1e-9
        ]
        scope = (
            "device"
            if sn
            else "huawei"
            if hw
            else "ubetter"
            if ub
            else "gridlab"
            if gl
            else "fleet"
        )
        return JSONResponse(
            content={
                "ok": True,
                "configured": True,
                "zoneEic": settings.OREE_COMPARE_ZONE_EIC,
                "months": len(bars),
                "scope": scope,
                "deviceSn": sn or None,
                "huaweiStationCode": hw or None,
                "ubetterSn": ub or None,
                "gridlabDeviceId": gl,
                "bars": bars,
            },
            headers=_NO_STORE,
        )
    except Exception as exc:
        logger.exception("monthly-export-bars: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "monthly_export_bars_failed"},
            headers=_NO_STORE,
        )


@router.get("/export-hourly-bars")
async def export_hourly_bars(
    device_sn: Optional[str] = Query(
        default=None,
        alias="deviceSn",
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial — omit for fleet-wide hourly export.",
    ),
    gridlab_device_id: Optional[str] = Query(
        default=None,
        alias="gridlabDeviceId",
        min_length=1,
        max_length=16,
        pattern=r"^[0-9]+$",
        description="GridLab BESS device id — PCC hourly export (not combined with deviceSn).",
    ),
    days: int = Query(
        default=7,
        ge=1,
        le=120,
        description="Kyiv calendar days ending today (inclusive).",
    ),
    hourly_scope: str = Query(
        "total",
        alias="hourlyScope",
        pattern=r"^(total|peak|manual)$",
        description="total = all grid export; peak = peak-DAM auto session windows only; manual = manual discharge session windows only.",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    Hourly grid export (kWh) for the last ``days`` Kyiv days: one bar per hour with export > 0.

    ``hourlyScope`` selects which ``deye_soc_sample`` buckets to sum: all export, only peak-DAM
    auto-discharge sessions, or only manual discharge sessions.
    When ``gridlabDeviceId`` is set, bars come from PCC ``gridlab_hourly_meter`` (5‑min sample fallback);
    peak/manual scopes return no bars.
    DAM UAH/kWh when present in ``oree_dam_price``.
    """
    gl = _parse_gridlab_device_id(gridlab_device_id)
    sn = (device_sn or "").strip()
    if gl and sn:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "export_hourly_scope_mutually_exclusive"},
            headers=_NO_STORE,
        )
    try:
        if gl:
            payload = await _hourly_export_bars_kyiv_gridlab(
                db,
                device_id=gl,
                days=days,
                hourly_scope=hourly_scope,
            )
        else:
            payload = await _hourly_export_bars_kyiv(
                db,
                device_sn=device_sn,
                days=days,
                hourly_scope=hourly_scope,
            )
        payload["ok"] = True
        return JSONResponse(content=payload, headers=_NO_STORE)
    except Exception as exc:
        logger.exception("export-hourly-bars: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "export_hourly_bars_failed"},
            headers=_NO_STORE,
        )


@router.get("/lost-solar-hourly-bars")
async def lost_solar_hourly_bars(
    device_sn: Optional[str] = Query(
        default=None,
        alias="deviceSn",
        min_length=6,
        max_length=32,
        pattern=r"^[0-9]+$",
        description="Deye inverter serial — lost solar from deye_soc_sample.",
    ),
    ubetter_sn: Optional[str] = Query(
        default=None,
        alias="ubetterSn",
        min_length=1,
        max_length=128,
        pattern=r"^[\w\-.]+$",
        description="Ubetter device — lost solar from ubetter_power_sample.",
    ),
    days: int = Query(
        default=7,
        ge=1,
        le=31,
        description="Kyiv calendar days ending today (inclusive).",
    ),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """
    Hourly clipped-PV (kWh) for the last ``days`` Kyiv days: one bar per hour with estimated loss > 0.
    DAM UAH/kWh when present in ``oree_dam_price`` (hour ``period`` = Kyiv hour + 1, same as export bars).
    """
    sn = (device_sn or "").strip()
    ub = (ubetter_sn or "").strip()
    if bool(sn) == bool(ub):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "device_sn_or_ubetter_sn_required"},
            headers=_NO_STORE,
        )
    try:
        payload = await _lost_solar_hourly_bars_kyiv(
            db, device_sn=sn or None, ubetter_sn=ub or None, days=days
        )
        payload["ok"] = True
        return JSONResponse(content=payload, headers=_NO_STORE)
    except Exception as exc:
        logger.exception("lost-solar-hourly-bars: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": "lost_solar_hourly_bars_failed"},
            headers=_NO_STORE,
        )


def _deye_representative_device_sns(items: list[dict[str, Any]]) -> list[str]:
    """One representative serial per Deye cluster (same grouping as PowerFlowPage UI)."""
    by_key: dict[str, str] = {}
    for row in items:
        sn = str(row.get("deviceSn") or "").strip()
        if not sn:
            continue
        label = str(row.get("label") or "")
        short = strip_inverter_pin_tokens_anywhere(label) or sn
        key = short.strip() or sn
        prev = by_key.get(key)
        if not prev or sn < prev:
            by_key[key] = sn
    return list(by_key.values())


def _dedupe_deye_power_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop duplicate /station/latest plant totals (see PowerFlowPage cluster dedupe)."""
    uniq_rows: list[dict[str, Any]] = []
    seen_station_fallback: set[str] = set()
    seen_tuple: set[str] = set()
    for row in rows:
        st_id = "" if row.get("stationId") is None else str(row.get("stationId")).strip()
        if row.get("stationFallback") is True and st_id:
            if st_id in seen_station_fallback:
                continue
            seen_station_fallback.add(st_id)
            uniq_rows.append(row)
            continue
        tuple_key = "|".join(
            [
                str(row.get("batteryPowerW") if row.get("batteryPowerW") is not None else "n"),
                str(row.get("loadPowerW") if row.get("loadPowerW") is not None else "n"),
                str(row.get("pvPowerW") if row.get("pvPowerW") is not None else "n"),
                str(row.get("gridPowerW") if row.get("gridPowerW") is not None else "n"),
                str(row.get("gridFrequencyHz") if row.get("gridFrequencyHz") is not None else "n"),
            ]
        )
        if tuple_key in seen_tuple:
            continue
        seen_tuple.add(tuple_key)
        uniq_rows.append(row)
    return uniq_rows


def _sum_power_field(rows: list[dict[str, Any]], key: str, *, floor_zero: bool = False) -> Optional[float]:
    has_any = False
    total = 0.0
    for row in rows:
        raw = row.get(key)
        if raw is None or not math.isfinite(float(raw)):
            continue
        has_any = True
        value = float(raw)
        total += max(0.0, value) if floor_zero else value
    return total if has_any else None


async def _fetch_deye_fleet_power_rows() -> list[dict[str, Any]]:
    if not deye_configured():
        return []
    items = await list_inverter_devices()
    sns = _deye_representative_device_sns(items)
    if not sns:
        return []

    async def fetch_one(sn: str) -> Optional[dict[str, Any]]:
        try:
            bat, load_w, pv_w, grid_w, grid_hz, station_id, station_fallback = (
                await get_live_metrics_with_source_cached(sn)
            )
            return {
                "deviceSn": sn,
                "batteryPowerW": bat,
                "loadPowerW": load_w,
                "pvPowerW": pv_w,
                "gridPowerW": grid_w,
                "gridFrequencyHz": grid_hz,
                "stationId": station_id,
                "stationFallback": bool(station_fallback),
            }
        except Exception as exc:
            logger.warning("fleet-live Deye ess-power sn=%s failed: %s", sn, exc)
            return None

    results = await asyncio.gather(*(fetch_one(sn) for sn in sns))
    return [row for row in results if row is not None]


async def _fetch_huawei_fleet_power_rows() -> list[dict[str, Any]]:
    if not huawei_configured():
        return []
    try:
        stations = await list_stations()
    except Exception as exc:
        logger.warning("fleet-live Huawei stations failed: %s", exc)
        return []

    codes = [str(st.get("stationCode") or "").strip() for st in stations]
    codes = [code for code in codes if code]
    if not codes:
        return []

    async def fetch_one(station_code: str) -> Optional[dict[str, Any]]:
        try:
            body = await get_power_flow(station_code)
            if not body.get("ok"):
                return None
            return {
                "stationCode": station_code,
                "batteryPowerW": body.get("batteryPowerW"),
                "loadPowerW": body.get("loadPowerW"),
                "pvPowerW": body.get("pvPowerW"),
                "gridPowerW": body.get("gridPowerW"),
            }
        except Exception as exc:
            logger.warning("fleet-live Huawei power-flow code=%s failed: %s", station_code, exc)
            return None

    results = await asyncio.gather(*(fetch_one(code) for code in codes))
    return [row for row in results if row is not None]


@router.get("/fleet-live")
async def fleet_live() -> JSONResponse:
    """
    Aggregate live fleet power (W) from Deye + Huawei for external embeds (e.g. 220-km.com/b2b flow graph).
    """
    deye_rows = _dedupe_deye_power_rows(await _fetch_deye_fleet_power_rows())
    huawei_rows = await _fetch_huawei_fleet_power_rows()
    all_rows = deye_rows + huawei_rows

    load_w = _sum_power_field(all_rows, "loadPowerW", floor_zero=True)
    pv_w = _sum_power_field(all_rows, "pvPowerW", floor_zero=True)
    grid_w = _sum_power_field(all_rows, "gridPowerW", floor_zero=False)
    battery_w = _sum_power_field(all_rows, "batteryPowerW", floor_zero=False)

    return JSONResponse(
        content={
            "ok": True,
            "configured": deye_configured() or huawei_configured(),
            "deyeSources": len(deye_rows),
            "huaweiSources": len(huawei_rows),
            "loadPowerW": load_w,
            "pvPowerW": pv_w,
            "gridPowerW": grid_w,
            "batteryPowerW": battery_w,
        },
        headers=_NO_STORE,
    )


@router.get("/reference-lcoe")
async def reference_lcoe() -> JSONResponse:
    """
    Illustrative UAH/kWh for Power-flow nodes: LiFePO4 (8000 equiv. cycles) and tier-1 PV (20y),
    from reference USD CAPEX assumptions × NBU UAH/USD. Tune via POWER_FLOW_* env vars — not a site quote.
    """
    global _reference_lcoe_mono, _reference_lcoe_body
    now = time.monotonic()
    if _reference_lcoe_body is not None and now - _reference_lcoe_mono < _REFERENCE_LCOE_TTL_SEC:
        return JSONResponse(content=_reference_lcoe_body, headers=_NO_STORE)

    today = date.today()
    uah_per_usd = await fetch_usd_uah_rate_for_date(today)
    if uah_per_usd is None or not math.isfinite(uah_per_usd) or uah_per_usd <= 0:
        err: dict[str, Any] = {"ok": False, "detail": "nbu_usd_unavailable"}
        return JSONResponse(content=err, headers=_NO_STORE)

    from app.ref_battery_lcoe import compute_reference_battery_uah_per_kwh

    battery_uah = await compute_reference_battery_uah_per_kwh(today)
    if battery_uah is None:
        err = {"ok": False, "detail": "nbu_usd_unavailable"}
        return JSONResponse(content=err, headers=_NO_STORE)

    dod = float(settings.POWER_FLOW_BATTERY_USABLE_DOD)
    cyc = max(1, int(settings.POWER_FLOW_BATTERY_EQUIV_CYCLES))
    pack = float(settings.POWER_FLOW_REF_LIFEPO4_USD_PER_KWH)
    bop = float(settings.POWER_FLOW_BATTERY_BOP_MULT)

    pv_w = float(settings.POWER_FLOW_REF_PV_USD_PER_W)
    years = max(1, int(settings.POWER_FLOW_PV_LIFE_YEARS))
    yld = float(settings.POWER_FLOW_PV_YIELD_KWH_PER_KW_YEAR)
    denom_pv = max(1e-12, yld * float(years))
    solar_uah = (pv_w * 1000.0 * uah_per_usd) / denom_pv

    body: dict[str, Any] = {
        "ok": True,
        "nbuUahPerUsd": round(uah_per_usd, 4),
        "batteryAmortizedUahPerKwh": round(battery_uah, 4),
        "solarAmortizedUahPerKwh": round(solar_uah, 4),
        "assumptions": {
            "lifepo4RefUsdPerKwhNominal": pack,
            "batteryBopMultiplier": bop,
            "batteryUsableDod": dod,
            "batteryEquivCycles": cyc,
            "pvInstalledUsdPerW": pv_w,
            "pvLifetimeYears": years,
            "pvYieldKwhPerKwYear": yld,
        },
    }
    _reference_lcoe_mono = now
    _reference_lcoe_body = body
    return JSONResponse(content=body, headers=_NO_STORE)

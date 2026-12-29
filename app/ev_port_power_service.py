"""Persist EV port aggregate power (B2B station/all) to PostgreSQL and build hourly grid-import charts."""

from __future__ import annotations

import logging
import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional

import httpx
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import settings
from app.huawei_power_service import floor_to_5min_utc
from app.models import EvPortPowerSample, EvPortStationPowerSample
from app.oree_dam_service import KYIV
from app.settings import B2B_API_BASE_URL

logger = logging.getLogger(__name__)

_DEVICE_STATION_ALL_PATH = "/api/device/v2/station/all"
_KWH_PER_BUCKET_DIVISOR = 12000.0
# dc | ac = full AC/DC fleets; bb = Blockbaster DC ports (625, 629, 627, 628)
_EV_ACDC_VALUES = ("dc", "ac", "bb")
BLOCKBASTER_STATION_NUMBERS = frozenset({"625", "629", "627", "628"})
# Stored in ev_port_power_sample.acdc (String(2))
EV_PORTS_ACDC_BLOCKBASTER = "bb"


def normalize_ev_ports_acdc(acdc: str) -> Optional[str]:
    kind = (acdc or "").strip().lower()
    return kind if kind in _EV_ACDC_VALUES else None


def _station_number_from_row(row: dict[str, Any]) -> str:
    n = row.get("number")
    if n is not None and str(n).strip():
        return str(n).strip()
    job = row.get("job")
    if isinstance(job, dict):
        sn = job.get("stationNumber")
        if sn is not None and str(sn).strip():
            return str(sn).strip()
    return ""


def sum_ev_power_w_from_station_rows(
    raw: Any,
    *,
    station_numbers: Optional[frozenset[str]] = None,
) -> tuple[float, int]:
    """Sum job.powerWt for stations with a non-null job (skip idle ports).

    When ``station_numbers`` is set, only those station ``number`` values are included
    (Blockbaster set uses one ``acdc=all`` fetch then filters).
    """
    if not isinstance(raw, list):
        return (0.0, 0)
    total = 0.0
    sessions = 0
    for row in raw:
        if not isinstance(row, dict):
            continue
        if station_numbers is not None:
            if _station_number_from_row(row) not in station_numbers:
                continue
        job = row.get("job")
        if job is None:
            continue
        if not isinstance(job, dict):
            continue
        pw = job.get("powerWt")
        if pw is None:
            continue
        try:
            w = float(pw)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(w) or w <= 0:
            continue
        total += w
        sessions += 1
    return (total, sessions)


def _parse_date_iso(date_iso: str) -> Optional[date]:
    s = (date_iso or "").strip()
    if len(s) != 10 or s[4] != "-" or s[7] != "-":
        return None
    try:
        y = int(s[0:4])
        m = int(s[5:7])
        d = int(s[8:10])
        return date(y, m, d)
    except ValueError:
        return None


def _kyiv_day_bounds(trade_day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(trade_day, time.min, tzinfo=KYIV)
    end = start + timedelta(days=1)
    return start, end


def _normalize_acdc(acdc: str) -> Optional[str]:
    return normalize_ev_ports_acdc(acdc)


async def ev_port_import_weighted_dam_kyiv(
    session: AsyncSession,
    acdc: str,
    d0: date,
    d1: date,
    *,
    zone_eic: str,
) -> tuple[float, Optional[float]]:
    """Grid import kWh and import-weighted DAM UAH/kWh for one EV fleet (dc|ac) over a Kyiv date range."""
    from sqlalchemy import text

    kind = normalize_ev_ports_acdc(acdc)
    if not kind:
        return 0.0, None
    sql = """
        SELECT
            COALESCE(SUM(s.power_w::double precision / 12000.0), 0)::double precision AS import_kwh,
            COALESCE(SUM(
                (s.power_w::double precision / 12000.0) * (p.price_uah_mwh / 1000.0)
            ), 0)::double precision AS cost_uah
        FROM ev_port_power_sample s
        INNER JOIN oree_dam_price p ON p.trade_day = ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date)
            AND p.zone_eic = :zone
            AND p.period = (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int + 1)
        WHERE s.acdc = :acdc
          AND s.power_w IS NOT NULL
          AND s.power_w > 0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d1
    """
    r = await session.execute(text(sql), {"acdc": kind, "zone": zone_eic, "d0": d0, "d1": d1})
    row = r.one()
    import_kwh = float(row[0] or 0.0)
    cost_uah = float(row[1] or 0.0)
    if import_kwh <= 1e-12:
        return import_kwh, None
    return import_kwh, cost_uah / import_kwh


async def fetch_ev_ports_power_w(acdc: str) -> tuple[Optional[float], int]:
    """Fetch live aggregate EV power (W) and active session count from B2B station/all.

    ``dc`` / ``ac`` → ``?acdc=dc|ac`` and sum all active jobs.
    ``bb`` (Blockbaster) → one ``?acdc=all`` call, filter ports 625/629/627/628, sum powerWt.
    """
    kind = _normalize_acdc(acdc)
    if kind is None:
        return (None, 0)
    url = f"{B2B_API_BASE_URL}{_DEVICE_STATION_ALL_PATH}"
    query_acdc = "all" if kind == EV_PORTS_ACDC_BLOCKBASTER else kind
    station_filter = (
        BLOCKBASTER_STATION_NUMBERS if kind == EV_PORTS_ACDC_BLOCKBASTER else None
    )
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, params={"acdc": query_acdc})
    except httpx.RequestError as exc:
        logger.warning("EV port power snapshot (%s): transport error: %s", kind, exc)
        return (None, 0)
    if response.status_code >= 400:
        logger.warning(
            "EV port power snapshot (%s): HTTP %s %s",
            kind,
            response.status_code,
            (response.text or "")[:300],
        )
        return (None, 0)
    try:
        raw = response.json()
    except ValueError:
        raw = None
    power_w, sessions = sum_ev_power_w_from_station_rows(raw, station_numbers=station_filter)
    return (power_w, sessions)


async def upsert_ev_port_power_sample(
    session: AsyncSession,
    acdc: str,
    bucket_start: datetime,
    power_w: Optional[float],
    active_sessions: Optional[int],
) -> None:
    kind = _normalize_acdc(acdc)
    if kind is None:
        return
    stmt = pg_insert(EvPortPowerSample).values(
        acdc=kind,
        bucket_start=bucket_start,
        power_w=power_w,
        active_sessions=active_sessions,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[EvPortPowerSample.acdc, EvPortPowerSample.bucket_start],
        set_={
            "power_w": stmt.excluded.power_w,
            "active_sessions": stmt.excluded.active_sessions,
        },
    )
    await session.execute(stmt)


def _parse_iso_datetime(value: Any) -> Optional[datetime]:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _job_power_w_for_sample(job: Any) -> float:
    if not isinstance(job, dict):
        return 0.0
    state = str(job.get("state") or "").strip().upper().replace("-", "_")
    if state and state != "IN_PROGRESS":
        return 0.0
    pw = job.get("powerWt")
    try:
        w = float(pw)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(w) or w <= 0:
        return 0.0
    return w


def hourly_ev_kwh_from_station_jobs(
    raw: Any,
    station_numbers: set[str],
    trade_day: date,
    *,
    now: Optional[datetime] = None,
) -> list[float]:
    """Spread in-progress job energy across Kyiv hours of ``trade_day``.

    Uses ``chargedWtH`` and session overlap. Finished sessions are not in station/all,
    so this only reconstructs ports that are still charging.
    """
    hours = [0.0] * 24
    if not isinstance(raw, list) or not station_numbers:
        return hours
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    day_start, day_end = _kyiv_day_bounds(trade_day)
    day_start_utc = day_start.astimezone(timezone.utc)
    day_end_utc = day_end.astimezone(timezone.utc)
    window_end = min(now_utc, day_end_utc)
    if window_end <= day_start_utc:
        return hours

    for row in raw:
        if not isinstance(row, dict):
            continue
        number = _station_number_from_row(row)
        if number not in station_numbers:
            continue
        job = row.get("job")
        if not isinstance(job, dict):
            continue
        state = str(job.get("state") or "").strip().upper().replace("-", "_")
        if state and state != "IN_PROGRESS":
            continue
        try:
            charged_wh = float(job.get("chargedWtH") or 0.0)
        except (TypeError, ValueError):
            charged_wh = 0.0
        if not math.isfinite(charged_wh) or charged_wh <= 0:
            continue
        started = _parse_iso_datetime(job.get("startedOn"))
        if started is None:
            continue
        duration_s = None
        try:
            duration_s = float(job.get("durationS"))
        except (TypeError, ValueError):
            duration_s = None
        session_end = now_utc
        if duration_s is not None and math.isfinite(duration_s) and duration_s > 0:
            session_end = min(now_utc, started + timedelta(seconds=duration_s))
        session_span = (session_end - started).total_seconds()
        if session_span <= 0:
            continue
        overlap_start = max(started, day_start_utc)
        overlap_end = min(session_end, window_end)
        overlap_s = (overlap_end - overlap_start).total_seconds()
        if overlap_s <= 0:
            continue
        energy_kwh_day = (charged_wh / 1000.0) * (overlap_s / session_span)
        for h in range(24):
            hour_start = (day_start + timedelta(hours=h)).astimezone(timezone.utc)
            hour_end = hour_start + timedelta(hours=1)
            slice_start = max(overlap_start, hour_start)
            slice_end = min(overlap_end, hour_end)
            slice_s = (slice_end - slice_start).total_seconds()
            if slice_s <= 0:
                continue
            hours[h] += energy_kwh_day * (slice_s / overlap_s)
    return hours


def merge_hourly_ev_kwh(
    sampled: list[Optional[float]],
    reconstructed: list[float],
) -> list[Optional[float]]:
    """Prefer the larger of sampled vs reconstructed energy for each hour."""
    out: list[Optional[float]] = []
    for h in range(24):
        sample = sampled[h] if h < len(sampled) else None
        recon = reconstructed[h] if h < len(reconstructed) else 0.0
        sample_v = float(sample) if sample is not None else None
        recon_v = float(recon) if recon and recon > 0 else 0.0
        if sample_v is None and recon_v <= 0:
            out.append(sample_v)
        elif sample_v is None:
            out.append(round(recon_v, 4))
        else:
            out.append(round(max(sample_v, recon_v), 4))
    return out


async def upsert_ev_port_station_power_sample(
    session: AsyncSession,
    station_number: str,
    bucket_start: datetime,
    power_w: Optional[float],
) -> None:
    number = str(station_number or "").strip()
    if not number:
        return
    stmt = pg_insert(EvPortStationPowerSample).values(
        station_number=number,
        bucket_start=bucket_start,
        power_w=power_w,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[
            EvPortStationPowerSample.station_number,
            EvPortStationPowerSample.bucket_start,
        ],
        set_={"power_w": stmt.excluded.power_w},
    )
    await session.execute(stmt)


async def snapshot_ev_port_station_power(
    session: AsyncSession,
    bucket: datetime,
    raw: Any,
) -> int:
    """Upsert one 5-minute sample per station from a station/all payload."""
    if not isinstance(raw, list):
        return 0
    n = 0
    seen: set[str] = set()
    for row in raw:
        if not isinstance(row, dict):
            continue
        number = _station_number_from_row(row)
        if not number or number in seen:
            continue
        seen.add(number)
        await upsert_ev_port_station_power_sample(
            session, number, bucket, _job_power_w_for_sample(row.get("job"))
        )
        n += 1
    return n


async def fetch_station_all_raw() -> Optional[list[Any]]:
    url = f"{B2B_API_BASE_URL}{_DEVICE_STATION_ALL_PATH}"
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, params={"acdc": "all"})
    except httpx.RequestError as exc:
        logger.warning("EV station/all snapshot: transport error: %s", exc)
        return None
    if response.status_code >= 400:
        logger.warning(
            "EV station/all snapshot: HTTP %s %s",
            response.status_code,
            (response.text or "")[:300],
        )
        return None
    try:
        raw = response.json()
    except ValueError:
        return None
    return raw if isinstance(raw, list) else []


async def get_station_hourly_ev_kwh_from_db(
    session: AsyncSession,
    station_numbers: set[str],
    trade_day: date,
) -> tuple[list[Optional[float]], bool]:
    """Hourly EV kWh for selected ports. Second value is True when any sample exists."""
    hours: list[Optional[float]] = [None] * 24
    if not station_numbers:
        return hours, False
    start_kyiv, end_kyiv = _kyiv_day_bounds(trade_day)
    start_utc = start_kyiv.astimezone(timezone.utc)
    end_utc = end_kyiv.astimezone(timezone.utc)
    result = await session.execute(
        select(
            EvPortStationPowerSample.bucket_start,
            EvPortStationPowerSample.power_w,
        ).where(
            EvPortStationPowerSample.station_number.in_(sorted(station_numbers)),
            EvPortStationPowerSample.bucket_start >= start_utc,
            EvPortStationPowerSample.bucket_start < end_utc,
        )
    )
    rows = result.all()
    if not rows:
        return hours, False
    totals = [0.0] * 24
    seen = [False] * 24
    for bucket_start, power_w in rows:
        local = bucket_start.astimezone(KYIV)
        h = int(local.hour)
        if h < 0 or h > 23:
            continue
        seen[h] = True
        if power_w is None:
            continue
        totals[h] += max(0.0, float(power_w)) / _KWH_PER_BUCKET_DIVISOR
    for h in range(24):
        if seen[h]:
            hours[h] = round(totals[h], 4)
    return hours, True


async def get_plant_hourly_ev_kwh(
    session: AsyncSession,
    station_numbers: set[str],
    trade_day: date,
) -> list[Optional[float]]:
    """Hourly EV kWh for plant ports: 5-min samples merged with live-job reconstruction."""
    sampled, _has_samples = await get_station_hourly_ev_kwh_from_db(
        session, station_numbers, trade_day
    )
    reconstructed = [0.0] * 24
    today_kyiv = datetime.now(KYIV).date()
    if trade_day == today_kyiv and station_numbers:
        raw = await fetch_station_all_raw()
        if raw is not None:
            reconstructed = hourly_ev_kwh_from_station_jobs(
                raw, station_numbers, trade_day
            )
    merged = merge_hourly_ev_kwh(sampled, reconstructed)
    if all(v is None for v in merged) and any(v > 0 for v in reconstructed):
        return [round(v, 4) for v in reconstructed]
    if all(v is None for v in merged):
        return [0.0] * 24 if station_numbers else [None] * 24
    return [0.0 if v is None else v for v in merged]


async def run_ev_port_power_snapshot(session: AsyncSession) -> int:
    """Fetch DC, AC, and Blockbaster fleet power into the current 5-minute UTC bucket."""
    bucket = floor_to_5min_utc(datetime.now(timezone.utc))
    n = 0
    for kind in _EV_ACDC_VALUES:
        power_w, sessions = await fetch_ev_ports_power_w(kind)
        if power_w is None and sessions == 0:
            power_v: Optional[float] = 0.0
            sessions_v: Optional[int] = 0
        else:
            power_v = max(0.0, float(power_w or 0.0))
            sessions_v = int(sessions)
        await upsert_ev_port_power_sample(session, kind, bucket, power_v, sessions_v)
        n += 1
    raw = await fetch_station_all_raw()
    if raw is not None:
        n += await snapshot_ev_port_station_power(session, bucket, raw)
    return n


async def get_ev_port_hourly_chart_from_db(
    session: AsyncSession,
    acdc: str,
    date_iso: str,
) -> dict[str, Any]:
    """Hourly grid import kWh for one Kyiv day from ev_port_power_sample."""
    kind = _normalize_acdc(acdc)
    d = _parse_date_iso(date_iso)
    if kind is None:
        return {"ok": False, "configured": True, "reason": "invalid_acdc"}
    if d is None:
        return {"ok": False, "configured": True, "reason": "bad_date"}

    start_kyiv, end_kyiv = _kyiv_day_bounds(d)
    start_utc = start_kyiv.astimezone(timezone.utc)
    end_utc = end_kyiv.astimezone(timezone.utc)

    result = await session.execute(
        select(EvPortPowerSample.bucket_start, EvPortPowerSample.power_w).where(
            EvPortPowerSample.acdc == kind,
            EvPortPowerSample.bucket_start >= start_utc,
            EvPortPowerSample.bucket_start < end_utc,
        )
    )
    rows = result.all()

    imp_h = [0.0] * 24
    for bucket_start, power_w in rows:
        if power_w is None:
            continue
        local = bucket_start.astimezone(KYIV)
        h = int(local.hour)
        if 0 <= h <= 23:
            imp_h[h] += max(0.0, float(power_w)) / _KWH_PER_BUCKET_DIVISOR

    hours = []
    for h in range(24):
        hours.append(
            {
                "hour": h + 1,
                "gridImportKwh": round(imp_h[h], 4),
                "gridExportKwh": 0.0,
                "generationKwh": 0.0,
                "consumptionKwh": 0.0,
            }
        )
    totals = {
        "gridImportKwh": round(sum(imp_h), 4),
        "gridExportKwh": 0.0,
        "generationKwh": 0.0,
        "consumptionKwh": 0.0,
    }

    out: dict[str, Any] = {
        "ok": True,
        "configured": True,
        "acdc": kind,
        "date": date_iso,
        "timezone": "Europe/Kyiv",
        "source": "ev_port_power_sample",
        "sampleIntervalMinutes": 5,
        "hours": hours,
        "totals": totals,
    }
    if not rows:
        out["empty"] = True
    return out


async def get_ev_port_energy_totals(
    session: AsyncSession,
    acdc: str,
    period: str,
    date_iso: str,
) -> dict[str, Any]:
    """
    Sum grid-import kWh for EV fleet over a Kyiv day / month / year.
    Same response fields as Deye ``soc-history-totals`` (consumption ≈ import for chargers).
    """
    kind = _normalize_acdc(acdc)
    d = _parse_date_iso(date_iso)
    if kind is None:
        return {"ok": False, "configured": True, "reason": "invalid_acdc"}
    if d is None:
        return {"ok": False, "configured": True, "reason": "bad_date"}

    period_key = (period or "day").strip().lower()
    if period_key not in ("day", "month", "year"):
        period_key = "day"

    today_kyiv = datetime.now(KYIV).date()
    if period_key == "day":
        period_days = [d] if d <= today_kyiv else []
    elif period_key == "month":
        cursor = d.replace(day=1)
        period_days = []
        while cursor.month == d.month and cursor.year == d.year:
            if cursor > today_kyiv:
                break
            period_days.append(cursor)
            cursor += timedelta(days=1)
    else:
        cursor = d.replace(month=1, day=1)
        period_days = []
        while cursor.year == d.year:
            if cursor > today_kyiv:
                break
            period_days.append(cursor)
            cursor += timedelta(days=1)

    sum_import = 0.0
    days_with_data = 0
    for day in period_days:
        day_payload = await get_ev_port_hourly_chart_from_db(session, kind, day.isoformat())
        if not day_payload.get("ok"):
            continue
        totals = day_payload.get("totals") or {}
        imp = totals.get("gridImportKwh")
        if imp is None or not math.isfinite(float(imp)):
            continue
        v = float(imp)
        if v > 0 or not day_payload.get("empty"):
            # Count days that have any sample rows even if import rounds to 0.
            if not day_payload.get("empty"):
                days_with_data += 1
            sum_import += max(0.0, v)

    has_any = days_with_data > 0 or sum_import > 0
    return {
        "ok": True,
        "configured": True,
        "acdc": kind,
        "period": period_key,
        "date": date_iso,
        # Chargers: load ≈ grid import; no on-site PV generation.
        "consumptionKwh": round(sum_import, 4) if has_any else None,
        "generationKwh": 0.0 if has_any else None,
        "importKwh": round(sum_import, 4) if has_any else None,
        "daysRequested": len(period_days),
        "daysWithData": days_with_data,
    }


async def ev_port_import_weighted_dam_kyiv(
    session: AsyncSession,
    acdc: str,
    d0: date,
    d1: date,
) -> tuple[float, Optional[float]]:
    """Grid import kWh and import-weighted DAM UAH/kWh for one EV fleet (dc|ac) over a Kyiv date range."""
    kind = _normalize_acdc(acdc)
    if kind is None:
        return 0.0, None
    zone = settings.OREE_COMPARE_ZONE_EIC
    sql = """
        SELECT
            COALESCE(SUM(s.power_w::double precision / 12000.0), 0)::double precision AS import_kwh,
            COALESCE(SUM(
                (s.power_w::double precision / 12000.0) * (p.price_uah_mwh / 1000.0)
            ), 0)::double precision AS cost_uah
        FROM ev_port_power_sample s
        INNER JOIN oree_dam_price p ON p.trade_day = ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date)
            AND p.zone_eic = :zone
            AND p.period = (EXTRACT(HOUR FROM (s.bucket_start AT TIME ZONE 'Europe/Kiev'))::int + 1)
        WHERE s.acdc = :acdc
          AND s.power_w IS NOT NULL
          AND s.power_w > 0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) >= :d0
          AND ((s.bucket_start AT TIME ZONE 'Europe/Kiev')::date) <= :d1
    """
    r = await session.execute(text(sql), {"acdc": kind, "zone": zone, "d0": d0, "d1": d1})
    row = r.one()
    import_kwh = float(row[0] or 0.0)
    cost_uah = float(row[1] or 0.0)
    if import_kwh <= 1e-12:
        return import_kwh, None
    return import_kwh, cost_uah / import_kwh


async def ev_port_import_weighted_dam_mtd_kyiv(
    session: AsyncSession,
    acdc: str,
) -> tuple[float, Optional[float]]:
    """Kyiv MTD import-weighted DAM for one EV fleet."""
    today = datetime.now(KYIV).date()
    first = date(today.year, today.month, 1)
    return await ev_port_import_weighted_dam_kyiv(session, acdc, first, today)

"""Persist Deye SoC / grid power samples to PostgreSQL and read hourly aggregates (Kyiv calendar day)."""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.deye_api import (
    _battery_voltage_v_from_data_list,
    deye_configured,
    fetch_device_day_frames,
    get_device_battery_voltage_v,
    get_device_off_grid,
    list_inverter_devices,
    refresh_device_latest_batches,
)
from app.deye_voltage_soc import (
    VOLTAGE_SOC_RANGE_V,
    stored_soc_percent_for_snapshot,
    uses_voltage_soc,
)
from app.deye_flow_balance import (
    FLOW_BALANCE_DEVICE_SNS,
    FLOW_BALANCE_PV_FACTOR,
    effective_pv_generation_watts,
)
from app.models import DeyeHourlyEnergy, DeyeSocSample
from app.oree_dam_service import KYIV

logger = logging.getLogger(__name__)

# Cached True once columns exist. Before that, re-probe each call (migration may run without restart).
_balance_input_columns_ready: bool = False
_off_grid_column_ready: bool = False


async def deye_soc_balance_input_columns_ready(session: AsyncSession) -> bool:
    """
    True when deye_soc_sample has load_power_w, pv_power_w, battery_power_w (migration applied).
    While columns are missing, probes every call so Flyway can enable balance without API restart.
    """
    global _balance_input_columns_ready
    if _balance_input_columns_ready:
        return True
    r = await session.execute(
        text(
            "SELECT COUNT(*)::int FROM information_schema.columns "
            "WHERE table_name = 'deye_soc_sample' "
            "AND column_name IN ('load_power_w', 'pv_power_w', 'battery_power_w')"
        )
    )
    n = r.scalar_one()
    ok = int(n or 0) >= 3
    if ok:
        _balance_input_columns_ready = True
    return ok


async def deye_soc_off_grid_column_ready(session: AsyncSession) -> bool:
    """True when ``deye_soc_sample.off_grid`` exists (migration applied)."""
    global _off_grid_column_ready
    if _off_grid_column_ready:
        return True
    r = await session.execute(
        text(
            "SELECT COUNT(*)::int FROM information_schema.columns "
            "WHERE table_name = 'deye_soc_sample' AND column_name = 'off_grid'"
        )
    )
    ok = int(r.scalar_one() or 0) >= 1
    if ok:
        _off_grid_column_ready = True
    return ok


def classify_hour_off_grid(
    off_flags: list[Optional[bool]],
    freq_hz: list[Optional[float]],
) -> Optional[bool]:
    """Whether one Kyiv hour was off-grid.

    A stored ``off_grid`` sample wins. Older rows have no flag: grid frequency was
    stored only for 40–70 Hz, so an hour of samples with no frequency is the
    historical off-grid signal (Deye reports 0 Hz when the utility is absent).
    """
    if any(flag is True for flag in off_flags):
        return True
    if any(flag is False for flag in off_flags):
        return False
    if not freq_hz:
        return None
    if all(hz is None for hz in freq_hz):
        return True
    return False


def floor_to_5min_utc(when: datetime) -> datetime:
    """UTC instant aligned to the start of its 5-minute wall bucket."""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    utc = when.astimezone(timezone.utc)
    epoch = int(utc.timestamp())
    floored = epoch - (epoch % 300)
    return datetime.fromtimestamp(floored, tz=timezone.utc)


def _kyiv_day_bounds(trade_day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(trade_day, time.min, tzinfo=KYIV)
    end = start + timedelta(days=1)
    return start, end


async def upsert_deye_sample(
    session: AsyncSession,
    device_sn: str,
    bucket_start: datetime,
    soc_percent: Optional[float],
    grid_power_w: Optional[float],
    grid_frequency_hz: Optional[float] = None,
    load_power_w: Optional[float] = None,
    pv_power_w: Optional[float] = None,
    pv_generation_w: Optional[float] = None,
    battery_power_w: Optional[float] = None,
    off_grid: Optional[bool] = None,
) -> None:
    if (
        soc_percent is None
        and grid_power_w is None
        and grid_frequency_hz is None
        and load_power_w is None
        and pv_power_w is None
        and pv_generation_w is None
        and battery_power_w is None
    ):
        return
    extras = await deye_soc_balance_input_columns_ready(session)
    store_off_grid = await deye_soc_off_grid_column_ready(session)
    off_grid_value = off_grid if store_off_grid else None
    if extras:
        values = dict(
            device_sn=device_sn,
            bucket_start=bucket_start,
            soc_percent=soc_percent,
            grid_power_w=grid_power_w,
            grid_frequency_hz=grid_frequency_hz,
            load_power_w=load_power_w,
            pv_power_w=pv_power_w,
            pv_generation_w=pv_generation_w,
            battery_power_w=battery_power_w,
        )
        if store_off_grid:
            values["off_grid"] = off_grid_value
        stmt = pg_insert(DeyeSocSample).values(**values)
        updates = {
            "soc_percent": func.coalesce(stmt.excluded.soc_percent, DeyeSocSample.soc_percent),
            "grid_power_w": func.coalesce(stmt.excluded.grid_power_w, DeyeSocSample.grid_power_w),
            "grid_frequency_hz": func.coalesce(
                stmt.excluded.grid_frequency_hz,
                DeyeSocSample.grid_frequency_hz,
            ),
            "load_power_w": func.coalesce(stmt.excluded.load_power_w, DeyeSocSample.load_power_w),
            "pv_power_w": func.coalesce(stmt.excluded.pv_power_w, DeyeSocSample.pv_power_w),
            "pv_generation_w": func.coalesce(stmt.excluded.pv_generation_w, DeyeSocSample.pv_generation_w),
            "battery_power_w": func.coalesce(
                stmt.excluded.battery_power_w,
                DeyeSocSample.battery_power_w,
            ),
        }
        if store_off_grid:
            updates["off_grid"] = func.coalesce(stmt.excluded.off_grid, DeyeSocSample.off_grid)
        stmt = stmt.on_conflict_do_update(index_elements=["device_sn", "bucket_start"], set_=updates)
    else:
        values = dict(
            device_sn=device_sn,
            bucket_start=bucket_start,
            soc_percent=soc_percent,
            grid_power_w=grid_power_w,
            grid_frequency_hz=grid_frequency_hz,
        )
        if store_off_grid:
            values["off_grid"] = off_grid_value
        stmt = pg_insert(DeyeSocSample).values(**values)
        updates = {
            "soc_percent": func.coalesce(stmt.excluded.soc_percent, DeyeSocSample.soc_percent),
            "grid_power_w": func.coalesce(stmt.excluded.grid_power_w, DeyeSocSample.grid_power_w),
            "grid_frequency_hz": func.coalesce(
                stmt.excluded.grid_frequency_hz,
                DeyeSocSample.grid_frequency_hz,
            ),
        }
        if store_off_grid:
            updates["off_grid"] = func.coalesce(stmt.excluded.off_grid, DeyeSocSample.off_grid)
        stmt = stmt.on_conflict_do_update(index_elements=["device_sn", "bucket_start"], set_=updates)
    await session.execute(stmt)


async def run_deye_soc_snapshot(session: AsyncSession) -> int:
    """
    List all inverters, fetch fresh metrics from Deye, upsert per device per 5-min bucket.
      - soc_percent: 0..100 when available
      - grid_power_w: signed W (positive = grid import, negative = export)
      - load_power_w, pv_power_w, battery_power_w: for hourly grid balance on calibrated SN
      - pv_generation_w: effective PV (W) for ROI/load energy — raw PV × FLOW_BALANCE_PV_FACTOR where needed
    """
    if not deye_configured():
        return 0
    items = await list_inverter_devices()
    sns = [str(it.get("deviceSn") or "").strip() for it in items if it.get("deviceSn")]
    if not sns:
        return 0
    merged = await refresh_device_latest_batches(sns)
    bucket = floor_to_5min_utc(datetime.now(timezone.utc))
    n = 0
    for sn in sns:
        soc, bat_w, load_w, pv_w, grid_w, freq_hz = merged.get(
            sn, (None, None, None, None, None, None)
        )
        soc_val: Optional[float] = None
        if soc is not None:
            try:
                fv = float(soc)
                if 0 <= fv <= 100:
                    soc_val = fv
            except (TypeError, ValueError):
                pass
        if uses_voltage_soc(sn):
            soc_val = stored_soc_percent_for_snapshot(
                sn, soc_val, await get_device_battery_voltage_v(sn)
            )
        grid_val: Optional[float] = None
        if grid_w is not None:
            try:
                grid_val = float(grid_w)
            except (TypeError, ValueError):
                pass
        freq_val: Optional[float] = None
        if freq_hz is not None:
            try:
                fv = float(freq_hz)
                if 40.0 <= fv <= 70.0:
                    freq_val = fv
            except (TypeError, ValueError):
                pass
        load_val: Optional[float] = None
        if load_w is not None:
            try:
                load_val = max(0.0, float(load_w))
            except (TypeError, ValueError):
                pass
        pv_val: Optional[float] = None
        pv_gen_val: Optional[float] = None
        if pv_w is not None:
            try:
                pv_val = max(0.0, float(pv_w))
                pv_gen_val = effective_pv_generation_watts(sn, pv_val)
            except (TypeError, ValueError):
                pass
        bat_val: Optional[float] = None
        if bat_w is not None:
            try:
                bat_val = float(bat_w)
            except (TypeError, ValueError):
                pass
        if (
            soc_val is None
            and grid_val is None
            and freq_val is None
            and load_val is None
            and pv_val is None
            and bat_val is None
        ):
            continue
        await upsert_deye_sample(
            session,
            sn,
            bucket,
            soc_val,
            grid_val,
            freq_val,
            load_val,
            pv_val,
            pv_gen_val,
            bat_val,
            off_grid=await get_device_off_grid(sn),
        )
        n += 1
    return n


def nearest_battery_voltage_v(
    frames: list[tuple[datetime, list[dict[str, Any]]]],
    at: datetime,
    *,
    max_delta_sec: float = 600.0,
) -> Optional[float]:
    """BatteryVoltage from the history frame closest to ``at``, within ``max_delta_sec``."""
    best_v: Optional[float] = None
    best_dt: Optional[float] = None
    target = at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)
    for ts, items in frames:
        voltage = _battery_voltage_v_from_data_list(items)
        if voltage is None:
            continue
        stamp = ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
        delta = abs((stamp - target).total_seconds())
        if best_dt is None or delta < best_dt:
            best_dt = delta
            best_v = voltage
    if best_dt is None or best_dt > max_delta_sec:
        return None
    return best_v


async def backfill_voltage_soc_samples(session: AsyncSession, trade_day: date) -> int:
    """Rewrite stored SoC for voltage-only packs from Deye BatteryVoltage day frames."""
    if not deye_configured():
        return 0
    start_kyiv, end_kyiv = _kyiv_day_bounds(trade_day)
    start_utc = start_kyiv.astimezone(timezone.utc)
    end_utc = end_kyiv.astimezone(timezone.utc)
    updated = 0
    for sn in sorted(VOLTAGE_SOC_RANGE_V):
        try:
            frames = await fetch_device_day_frames(sn, trade_day.isoformat(), ["BatteryVoltage"])
        except Exception:
            logger.exception("Voltage SoC backfill history failed sn=%s day=%s", sn, trade_day)
            continue
        if not frames:
            # Deye history can be empty for a voltage-only pack. The old stored 0 % is the
            # missing BMS register, not an empty battery, so drop it from the chart.
            cleared = await session.execute(
                update(DeyeSocSample)
                .where(
                    DeyeSocSample.device_sn == sn,
                    DeyeSocSample.bucket_start >= start_utc,
                    DeyeSocSample.bucket_start < end_utc,
                    DeyeSocSample.soc_percent == 0,
                )
                .values(soc_percent=None)
            )
            updated += int(cleared.rowcount or 0)
            continue
        result = await session.execute(
            select(DeyeSocSample.bucket_start).where(
                DeyeSocSample.device_sn == sn,
                DeyeSocSample.bucket_start >= start_utc,
                DeyeSocSample.bucket_start < end_utc,
            )
        )
        for (bucket_start,) in result.all():
            voltage = nearest_battery_voltage_v(frames, bucket_start)
            soc = stored_soc_percent_for_snapshot(sn, None, voltage)
            if soc is None:
                continue
            await session.execute(
                update(DeyeSocSample)
                .where(
                    DeyeSocSample.device_sn == sn,
                    DeyeSocSample.bucket_start == bucket_start,
                )
                .values(soc_percent=soc)
            )
            updated += 1
    return updated


def _mean_or_none(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return sum(values) / len(values)


def _mean_power_w_to_kwh_hour(mean_w: Optional[float]) -> Optional[float]:
    """Approximate kWh in the hour from mean power (W) over 5-min samples in that hour."""
    if mean_w is None:
        return None
    return float(mean_w) / 1000.0


def _effective_pv_watts_for_sample(
    device_sn: str,
    pv_w: Optional[float],
    pv_generation_w: Optional[float],
) -> Optional[float]:
    if pv_generation_w is not None:
        return float(pv_generation_w)
    if pv_w is None:
        return None
    return float(effective_pv_generation_watts(device_sn, float(pv_w)))


def prefer_hourly_energy_for_day(trade_day: date, *, today: Optional[date] = None) -> bool:
    """Completed Kyiv days use ``deye_hourly_energy``. The current day stays on 5-min samples."""
    current = today if today is not None else datetime.now(KYIV).date()
    return trade_day < current


async def kyiv_day_has_energy_backfill(
    session: AsyncSession,
    device_sns: list[str],
    trade_day: date,
) -> bool:
    """True when at least one ``deye_hourly_energy`` row exists for the Kyiv calendar day."""
    sns = sorted({(s or "").strip() for s in device_sns if (s or "").strip()})
    if not sns:
        return False
    start_kyiv, end_kyiv = _kyiv_day_bounds(trade_day)
    start_utc = start_kyiv.astimezone(timezone.utc)
    end_utc = end_kyiv.astimezone(timezone.utc)
    result = await session.execute(
        select(DeyeHourlyEnergy.device_sn)
        .where(
            DeyeHourlyEnergy.device_sn.in_(sns),
            DeyeHourlyEnergy.hour_start >= start_utc,
            DeyeHourlyEnergy.hour_start < end_utc,
        )
        .limit(1)
    )
    return result.first() is not None


async def _hourly_energy_overrides(
    session: AsyncSession,
    device_sns: list[str],
    start_utc: datetime,
    end_utc: datetime,
) -> tuple[
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
]:
    """
    Sum ``deye_hourly_energy`` rows for the given serials into 24 Kyiv-hour slots.

    Returns (consumption_kwh, generation_kwh, import_kwh, export_kwh). A slot is None when
    no override row exists for that hour.
    """
    sns = sorted({(s or "").strip() for s in device_sns if (s or "").strip()})
    cons = [None] * 24
    gen = [None] * 24
    imp = [None] * 24
    exp = [None] * 24
    if not sns:
        return cons, gen, imp, exp
    result = await session.execute(
        select(
            DeyeHourlyEnergy.hour_start,
            DeyeHourlyEnergy.consumption_kwh,
            DeyeHourlyEnergy.generation_kwh,
            DeyeHourlyEnergy.import_kwh,
            DeyeHourlyEnergy.export_kwh,
        ).where(
            DeyeHourlyEnergy.device_sn.in_(sns),
            DeyeHourlyEnergy.hour_start >= start_utc,
            DeyeHourlyEnergy.hour_start < end_utc,
        )
    )
    for hour_start, c, g, i, e in result.all():
        local = hour_start.astimezone(KYIV)
        h = int(local.hour)
        if not (0 <= h <= 23):
            continue
        if c is not None:
            cons[h] = (cons[h] or 0.0) + float(c)
        if g is not None:
            gen[h] = (gen[h] or 0.0) + float(g)
        if i is not None:
            imp[h] = (imp[h] or 0.0) + float(i)
        if e is not None:
            exp[h] = (exp[h] or 0.0) + float(e)
    return cons, gen, imp, exp


def _apply_hourly_energy_overrides(
    grid_out: list[Optional[float]],
    pv_kwh_out: list[Optional[float]],
    load_kwh_out: list[Optional[float]],
    ovr_cons: list[Optional[float]],
    ovr_gen: list[Optional[float]],
    ovr_imp: list[Optional[float]],
    ovr_exp: list[Optional[float]],
) -> list[Optional[float]]:
    """
    Prefer backfilled kWh for load/PV/grid. Returns hourly import kWh (override or None).

    Grid mean W for an overridden hour is ``(import - export) * 1000``.
    """
    import_kwh_out: list[Optional[float]] = [None] * 24
    for h in range(24):
        has = (
            ovr_cons[h] is not None
            or ovr_gen[h] is not None
            or ovr_imp[h] is not None
            or ovr_exp[h] is not None
        )
        if not has:
            continue
        if ovr_cons[h] is not None:
            load_kwh_out[h] = float(ovr_cons[h])
        if ovr_gen[h] is not None:
            pv_kwh_out[h] = float(ovr_gen[h])
        imp_v = float(ovr_imp[h]) if ovr_imp[h] is not None else 0.0
        exp_v = float(ovr_exp[h]) if ovr_exp[h] is not None else 0.0
        if ovr_imp[h] is not None or ovr_exp[h] is not None:
            grid_out[h] = (imp_v - exp_v) * 1000.0
            import_kwh_out[h] = imp_v if ovr_imp[h] is not None else 0.0
    return import_kwh_out


async def hourly_inverter_history_for_kyiv_day(
    session: AsyncSession,
    device_sn: str,
    trade_day: date,
) -> tuple[
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
]:
    """
    Six lists of 24 values (chart hours 0..23 mapped to display hours 1..24):

    - mean SoC %, mean grid power (W signed), mean grid frequency (Hz)
    - PV energy (kWh) and load energy (kWh) per Kyiv hour
    - grid import energy (kWh) when a ``deye_hourly_energy`` override exists for that hour
      (otherwise None — callers fall back to positive grid W / 1000)

    Completed Kyiv days prefer backfilled ``deye_hourly_energy`` for load/PV/grid.
    The current Kyiv day is realtime: 5-min samples only, even if hourly rows exist.
    """
    sn = (device_sn or "").strip()
    if not sn:
        empty = [None] * 24
        return empty, empty, empty, empty, empty, empty

    start_kyiv, end_kyiv = _kyiv_day_bounds(trade_day)
    start_utc = start_kyiv.astimezone(timezone.utc)
    end_utc = end_kyiv.astimezone(timezone.utc)

    extras = await deye_soc_balance_input_columns_ready(session)
    if extras:
        result = await session.execute(
            select(
                DeyeSocSample.bucket_start,
                DeyeSocSample.soc_percent,
                DeyeSocSample.grid_power_w,
                DeyeSocSample.grid_frequency_hz,
                DeyeSocSample.load_power_w,
                DeyeSocSample.pv_power_w,
                DeyeSocSample.pv_generation_w,
                DeyeSocSample.battery_power_w,
            ).where(
                DeyeSocSample.device_sn == sn,
                DeyeSocSample.bucket_start >= start_utc,
                DeyeSocSample.bucket_start < end_utc,
            )
        )
        rows = result.all()
    else:
        result = await session.execute(
            select(
                DeyeSocSample.bucket_start,
                DeyeSocSample.soc_percent,
                DeyeSocSample.grid_power_w,
                DeyeSocSample.grid_frequency_hz,
            ).where(
                DeyeSocSample.device_sn == sn,
                DeyeSocSample.bucket_start >= start_utc,
                DeyeSocSample.bucket_start < end_utc,
            )
        )
        rows = [(a, b, c, d, None, None, None, None) for (a, b, c, d) in result.all()]

    soc_buckets: list[list[float]] = [[] for _ in range(24)]
    grid_buckets: list[list[float]] = [[] for _ in range(24)]
    freq_buckets: list[list[float]] = [[] for _ in range(24)]
    balance_buckets: list[list[float]] = [[] for _ in range(24)]
    pv_w_buckets: list[list[float]] = [[] for _ in range(24)]
    load_w_buckets: list[list[float]] = [[] for _ in range(24)]
    for bucket_start, soc, grid_w, freq_hz, load_w, pv_w, pv_gen_w, bat_w in rows:
        local = bucket_start.astimezone(KYIV)
        h = int(local.hour)
        if 0 <= h <= 23:
            if soc is not None:
                soc_buckets[h].append(float(soc))
            if grid_w is not None:
                grid_buckets[h].append(float(grid_w))
            if freq_hz is not None:
                freq_buckets[h].append(float(freq_hz))
            if load_w is not None and pv_w is not None and bat_w is not None:
                balance_buckets[h].append(
                    float(load_w)
                    - FLOW_BALANCE_PV_FACTOR * float(pv_w)
                    - float(bat_w)
                )
            eff_pv = _effective_pv_watts_for_sample(sn, pv_w, pv_gen_w)
            if eff_pv is not None:
                pv_w_buckets[h].append(eff_pv)
            if load_w is not None:
                load_w_buckets[h].append(float(load_w))

    soc_out = [_mean_or_none(soc_buckets[i]) for i in range(24)]
    grid_out = [_mean_or_none(grid_buckets[i]) for i in range(24)]
    freq_out = [_mean_or_none(freq_buckets[i]) for i in range(24)]
    balance_out = [_mean_or_none(balance_buckets[i]) for i in range(24)]

    if sn in FLOW_BALANCE_DEVICE_SNS:
        grid_out = [
            balance_out[i] if balance_out[i] is not None else grid_out[i] for i in range(24)
        ]

    if extras:
        pv_kwh_out = [_mean_power_w_to_kwh_hour(_mean_or_none(pv_w_buckets[i])) for i in range(24)]
        load_kwh_out = [_mean_power_w_to_kwh_hour(_mean_or_none(load_w_buckets[i])) for i in range(24)]
    else:
        pv_kwh_out = [None] * 24
        load_kwh_out = [None] * 24

    import_kwh_out = await _hourly_energy_or_samples(
        session, [sn], trade_day, start_utc, end_utc, grid_out, pv_kwh_out, load_kwh_out
    )

    return soc_out, grid_out, freq_out, pv_kwh_out, load_kwh_out, import_kwh_out


async def hourly_off_grid_for_kyiv_day(
    session: AsyncSession,
    device_sns: list[str],
    trade_day: date,
) -> list[Optional[bool]]:
    """24 flags (Kyiv hours 0..23). True when that hour was off the utility grid."""
    sns = sorted({(s or "").strip() for s in device_sns if (s or "").strip()})
    empty: list[Optional[bool]] = [None] * 24
    if not sns:
        return empty
    start_kyiv, end_kyiv = _kyiv_day_bounds(trade_day)
    start_utc = start_kyiv.astimezone(timezone.utc)
    end_utc = end_kyiv.astimezone(timezone.utc)
    store_off_grid = await deye_soc_off_grid_column_ready(session)
    columns = [DeyeSocSample.bucket_start, DeyeSocSample.grid_frequency_hz]
    if store_off_grid:
        columns.append(DeyeSocSample.off_grid)
    result = await session.execute(
        select(*columns).where(
            DeyeSocSample.device_sn.in_(sns),
            DeyeSocSample.bucket_start >= start_utc,
            DeyeSocSample.bucket_start < end_utc,
        )
    )
    flags: list[list[Optional[bool]]] = [[] for _ in range(24)]
    freqs: list[list[Optional[float]]] = [[] for _ in range(24)]
    for row in result.all():
        local = row[0].astimezone(KYIV)
        hour = int(local.hour)
        if not 0 <= hour <= 23:
            continue
        freqs[hour].append(None if row[1] is None else float(row[1]))
        if store_off_grid:
            flags[hour].append(row[2] if isinstance(row[2], bool) else None)
    return [classify_hour_off_grid(flags[i], freqs[i]) for i in range(24)]


def _round_for_dedup(value: Optional[float]) -> Optional[float]:
    """Bucket-level dedup key — round to 6 decimals so float noise doesn't defeat tuple match."""
    if value is None:
        return None
    return round(float(value), 6)


async def hourly_inverter_history_for_kyiv_day_cluster(
    session: AsyncSession,
    device_sns: list[str],
    trade_day: date,
) -> tuple[
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
    list[Optional[float]],
]:
    """
    Same shape as ``hourly_inverter_history_for_kyiv_day``, but for multiple serials on one station.

    Per-bucket aggregation across cluster serials:

    - SoC + grid frequency: averaged within each 5-minute bucket, then averaged within the hour.
    - Power (grid / PV / load): identical (pv, load, grid, battery) tuples within a 5-minute bucket
      are deduped before summing — every serial in a 1 MWh-class plant that records the same
      ``/station/latest`` plant-aggregate values would otherwise produce ``N × plant-total`` per
      hour. Distinct per-inverter values still sum (per-inverter mode), so summed cluster output
      always equals the actual plant total.
    """
    sns = sorted({(s or "").strip() for s in device_sns if (s or "").strip()})
    if not sns:
        empty = [None] * 24
        return empty, empty, empty, empty, empty, empty
    if len(sns) == 1:
        return await hourly_inverter_history_for_kyiv_day(session, sns[0], trade_day)

    start_kyiv, end_kyiv = _kyiv_day_bounds(trade_day)
    start_utc = start_kyiv.astimezone(timezone.utc)
    end_utc = end_kyiv.astimezone(timezone.utc)

    extras = await deye_soc_balance_input_columns_ready(session)
    if extras:
        result = await session.execute(
            select(
                DeyeSocSample.device_sn,
                DeyeSocSample.bucket_start,
                DeyeSocSample.soc_percent,
                DeyeSocSample.grid_power_w,
                DeyeSocSample.grid_frequency_hz,
                DeyeSocSample.load_power_w,
                DeyeSocSample.pv_power_w,
                DeyeSocSample.pv_generation_w,
                DeyeSocSample.battery_power_w,
            ).where(
                DeyeSocSample.device_sn.in_(sns),
                DeyeSocSample.bucket_start >= start_utc,
                DeyeSocSample.bucket_start < end_utc,
            )
        )
        rows = result.all()
    else:
        result = await session.execute(
            select(
                DeyeSocSample.device_sn,
                DeyeSocSample.bucket_start,
                DeyeSocSample.soc_percent,
                DeyeSocSample.grid_power_w,
                DeyeSocSample.grid_frequency_hz,
            ).where(
                DeyeSocSample.device_sn.in_(sns),
                DeyeSocSample.bucket_start >= start_utc,
                DeyeSocSample.bucket_start < end_utc,
            )
        )
        rows = [
            (sn, bs, soc, grid, freq, None, None, None, None)
            for (sn, bs, soc, grid, freq) in result.all()
        ]

    by_bucket: dict[datetime, list[tuple]] = {}
    for sn, bucket_start, soc, grid_w, freq_hz, load_w, pv_w, pv_gen_w, bat_w in rows:
        by_bucket.setdefault(bucket_start, []).append(
            (sn, soc, grid_w, freq_hz, load_w, pv_w, pv_gen_w, bat_w)
        )

    soc_buckets: list[list[float]] = [[] for _ in range(24)]
    grid_buckets: list[list[float]] = [[] for _ in range(24)]
    freq_buckets: list[list[float]] = [[] for _ in range(24)]
    pv_w_buckets: list[list[float]] = [[] for _ in range(24)]
    load_w_buckets: list[list[float]] = [[] for _ in range(24)]

    for bucket_start, group in by_bucket.items():
        local = bucket_start.astimezone(KYIV)
        h = int(local.hour)
        if not (0 <= h <= 23):
            continue

        soc_vals = [float(r[1]) for r in group if r[1] is not None]
        if soc_vals:
            soc_buckets[h].append(sum(soc_vals) / len(soc_vals))
        freq_vals = [float(r[3]) for r in group if r[3] is not None]
        if freq_vals:
            freq_buckets[h].append(sum(freq_vals) / len(freq_vals))

        # Per-bucket dedup of identical (pv, load, grid, battery) tuples — every serial whose
        # row was filled from /station/latest plant aggregate collapses to one entry.
        seen_power: set[tuple[Optional[float], Optional[float], Optional[float], Optional[float]]] = set()
        unique_power_rows: list[tuple] = []
        for r in group:
            sn, _soc, grid_w, _freq_hz, load_w, pv_w, pv_gen_w, bat_w = r
            if grid_w is None and load_w is None and pv_w is None and bat_w is None:
                continue
            sig = (
                _round_for_dedup(pv_w),
                _round_for_dedup(load_w),
                _round_for_dedup(grid_w),
                _round_for_dedup(bat_w),
            )
            if sig in seen_power:
                continue
            seen_power.add(sig)
            unique_power_rows.append(r)

        sum_grid = 0.0
        has_grid = False
        sum_pv = 0.0
        has_pv = False
        sum_load = 0.0
        has_load = False
        for sn, _soc, grid_w, _freq_hz, load_w, pv_w, pv_gen_w, bat_w in unique_power_rows:
            if grid_w is not None:
                sum_grid += float(grid_w)
                has_grid = True
            eff_pv = _effective_pv_watts_for_sample(sn, pv_w, pv_gen_w)
            if eff_pv is not None:
                sum_pv += eff_pv
                has_pv = True
            if load_w is not None:
                sum_load += float(load_w)
                has_load = True

        if has_grid:
            grid_buckets[h].append(sum_grid)
        if has_pv:
            pv_w_buckets[h].append(sum_pv)
        if has_load:
            load_w_buckets[h].append(sum_load)

    soc_out = [_mean_or_none(soc_buckets[i]) for i in range(24)]
    grid_out = [_mean_or_none(grid_buckets[i]) for i in range(24)]
    freq_out = [_mean_or_none(freq_buckets[i]) for i in range(24)]
    pv_kwh_out = [_mean_power_w_to_kwh_hour(_mean_or_none(pv_w_buckets[i])) for i in range(24)]
    load_kwh_out = [_mean_power_w_to_kwh_hour(_mean_or_none(load_w_buckets[i])) for i in range(24)]

    import_kwh_out = await _hourly_energy_or_samples(
        session, sns, trade_day, start_utc, end_utc, grid_out, pv_kwh_out, load_kwh_out
    )
    return soc_out, grid_out, freq_out, pv_kwh_out, load_kwh_out, import_kwh_out


async def _hourly_energy_or_samples(
    session: AsyncSession,
    device_sns: list[str],
    trade_day: date,
    start_utc: datetime,
    end_utc: datetime,
    grid_out: list[Optional[float]],
    pv_kwh_out: list[Optional[float]],
    load_kwh_out: list[Optional[float]],
) -> list[Optional[float]]:
    """Apply Deye hourly kWh on completed days. Today keeps the 5-min sample series."""
    if not prefer_hourly_energy_for_day(trade_day):
        return [None] * 24
    ovr_cons, ovr_gen, ovr_imp, ovr_exp = await _hourly_energy_overrides(
        session, device_sns, start_utc, end_utc
    )
    return _apply_hourly_energy_overrides(
        grid_out, pv_kwh_out, load_kwh_out, ovr_cons, ovr_gen, ovr_imp, ovr_exp
    )

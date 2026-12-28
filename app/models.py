import datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Double,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Note(Base):
    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)


class DeyeSocSample(Base):
    """
    Deye metrics sampled every ~5 minutes (UTC bucket_start aligned to 5 min).

    pv_power_w: raw PV from Deye (grid balance formulas use this with FLOW_BALANCE_PV_FACTOR).
    pv_generation_w: effective PV for generation/ROI (raw × factor on calibrated sites).
    """

    __tablename__ = "deye_soc_sample"

    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    bucket_start: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    soc_percent: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    grid_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    grid_frequency_hz: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    # True when utility voltage was absent at this sample. NULL = not recorded yet.
    off_grid: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    load_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    pv_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    pv_generation_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    battery_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DeyeHourlyEnergy(Base):
    """
    Hourly kWh backfilled from Deye Cloud ``/device/history`` (frame shape scaled to daily totals).

    ``hour_start`` is the UTC start of the Kyiv-local hour. Prefer these rows over 5-min sample
    approximations for completed Kyiv days. The current day stays on 5-min samples.
    """

    __tablename__ = "deye_hourly_energy"

    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    hour_start: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    consumption_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    generation_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    import_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    export_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, server_default="deye_cloud")
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EvPortPowerSample(Base):
    """
    Aggregate EV charger power (W) per fleet (dc | ac | bb) in 5-minute UTC buckets.
    ``bb`` = Blockbaster ports 625/629/627/628. Stored power_w is total charging power
    (= grid import for the EV-ports power-flow view).
    """

    __tablename__ = "ev_port_power_sample"

    acdc: Mapped[str] = mapped_column(String(2), primary_key=True)
    bucket_start: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    active_sessions: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EvPortStationPowerSample(Base):
    """Per-port EV charging power (W) in 5-minute UTC buckets."""

    __tablename__ = "ev_port_station_power_sample"

    station_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    bucket_start: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class UbetterPowerSample(Base):
    """
    Ubetter EMS metrics in 5-minute UTC buckets (same cadence as deye_soc_sample).
    grid_power_w > 0 = import, < 0 = export; battery_power_w > 0 = discharge (Deye/UI sign).
    """

    __tablename__ = "ubetter_power_sample"

    device_sn: Mapped[str] = mapped_column(String(128), primary_key=True)
    bucket_start: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    soc_percent: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    grid_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    load_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    pv_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    pv_generation_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    battery_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    # True when energyFlow.gridData.gridConnected was false. NULL = not recorded yet.
    off_grid: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class UbetterEvent(Base):
    """One Ubetter alarm from detail ``faultList``. Rows stay after the alarm clears."""

    __tablename__ = "ubetter_event"

    device_sn: Mapped[str] = mapped_column(String(128), primary_key=True)
    alarm_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    alarm_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    alarm_name_en: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    alarm_source: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    alarm_level: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    event_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_fault: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    occurred_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cleared_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    component_category_en: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    component_model_en: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fault_position: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Pretty JSON of a command sent from this app. Null for cloud alarms.
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DeyeCommandEvent(Base):
    """One command this app sent to a Deye inverter. Shown beside cloud alarms."""

    __tablename__ = "deye_command_event"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    device_sn: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class GridLabPowerSample(Base):
    """
    GridLab BESS live metrics in 5-minute UTC buckets.
    grid_power_w > 0 = import, < 0 = export; battery_power_w > 0 = discharge.
    """

    __tablename__ = "gridlab_power_sample"

    device_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bucket_start: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    soc_percent: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    battery_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    grid_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    pv_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    load_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    ev_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    is_online: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GridLabMeterReading(Base):
    """Cumulative meter registers snapshot at 5-minute UTC buckets."""

    __tablename__ = "gridlab_meter_reading"

    device_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    meter_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bucket_start: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    power_kw: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    kwh_import: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    kwh_export: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GridLabHourlyMeter(Base):
    """Hourly meter energy deltas from GridLab /history/meter (Kyiv calendar day/hour)."""

    __tablename__ = "gridlab_hourly_meter"

    device_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    meter_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_date: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    hour: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    energy_import_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    energy_export_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    avg_power_kw: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    samples: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GridLabHourlySoc(Base):
    """Hourly SoC at hour boundary from GridLab /history/soc (Kyiv calendar)."""

    __tablename__ = "gridlab_hourly_soc"

    device_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_date: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    hour: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    soc_percent: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    sample_ts: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GridLabHourlyFlow(Base):
    """Hourly energy flows from GridLab /history/flows (may be empty upstream)."""

    __tablename__ = "gridlab_hourly_flow"

    device_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_date: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    hour: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    pv_total: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    pv_to_bess: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    pv_to_grid: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    grid_to_bess: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    bess_to_grid: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    bess_to_load: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    grid_to_load: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    load: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    losses: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    fiscal_grid_import: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    fiscal_grid_export: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class HuaweiPowerSample(Base):
    """
    Huawei plant power in 5-minute UTC buckets (aligned with Deye snapshot cadence).
    Same sign convention as Deye / Power flow UI: grid_power_w > 0 = import, < 0 = export.
    """

    __tablename__ = "huawei_power_sample"

    station_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    bucket_start: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    pv_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    grid_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    load_power_w: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DeyeRoiCapex(Base):
    """User-configured CAPEX (USD) and ROI period start per inverter (Setup ROI statistics)."""

    __tablename__ = "deye_roi_capex"

    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    capex_usd: Mapped[float] = mapped_column(Double, nullable=False)
    period_start_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class OreeDamLazyFetch(Base):
    """OREE API pull attempts for a trade_day when using chart-day lazy sync (Kyiv tomorrow only)."""

    __tablename__ = "oree_dam_lazy_fetch"

    trade_day: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DeyePeakAutoDischargePref(Base):
    """Per-inverter: peak-DAM auto flag; discharge_soc_delta_pct is target SoC % (0–95 step 5, or 1)."""

    __tablename__ = "deye_peak_auto_discharge_pref"
    __table_args__ = (
        CheckConstraint(
            "discharge_soc_delta_pct IN (0, 1, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95)",
            name="chk_peak_pref_discharge_soc_delta_pct",
        ),
    )

    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    discharge_soc_delta_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DeyePeakAutoDischargeFired(Base):
    """Successful peak-hour auto discharge (retry allowed if row missing / failed attempt not stored)."""

    __tablename__ = "deye_peak_auto_discharge_fired"

    trade_day: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    peak_hour: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    success_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    export_session_start_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    export_session_end_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    export_session_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    peak_discharge_hit_target: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)


class DeyeManualDischargeSession(Base):
    """Manual discharge from UI/API: export kWh for one completed SELLING_FIRST session."""

    __tablename__ = "deye_manual_discharge_session"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_sn: Mapped[str] = mapped_column(String(64), nullable=False)
    success_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    export_session_start_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    export_session_end_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    export_session_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    discharge_hit_target: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)


class DeyeSelfConsumptionPref(Base):
    """Per-inverter: self-consumption flag (battery discharges freely to load; TOU SoC = 5%)."""

    __tablename__ = "deye_self_consumption_pref"

    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DeyeSelfConsumptionAutoDamPref(Base):
    """Per-inverter: when enabled, server toggles self-consumption from DAM (Kyiv hour) vs reference battery LCOE."""

    __tablename__ = "deye_self_consumption_auto_dam_pref"

    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DeyeLowDamChargePref(Base):
    """Per-inverter: low-DAM auto charge flag and SoC rise % (5–100 step 5, or 2)."""

    __tablename__ = "deye_low_dam_charge_pref"

    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    charge_soc_delta_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=10)
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DeyeLowDamChargeFired(Base):
    """Successful low-hour auto charge (one row per Kyiv day / device / low hour)."""

    __tablename__ = "deye_low_dam_charge_fired"

    trade_day: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    low_hour: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    success_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DeyeNightChargePref(Base):
    """Per-inverter: night-window (Kyiv 23:00–06:59) auto charge flag and SoC rise % (same set as low-DAM charge)."""

    __tablename__ = "deye_night_charge_pref"

    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    charge_soc_delta_pct: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=10)
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DeyeNightChargeFired(Base):
    """Successful night-window auto charge (one row per night anchor / device)."""

    __tablename__ = "deye_night_charge_fired"

    night_window_start: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    success_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DeyeSmartLoadPref(Base):
    """Per-inverter: smart-load automation (PV vs Smart Load, Gen port On Grid always on)."""

    __tablename__ = "deye_smart_load_pref"

    device_sn: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class OreeDamPrice(Base):
    """Hourly DAM price from OREE (UAH/MWh); period 1..24."""

    __tablename__ = "oree_dam_price"

    trade_day: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    zone_eic: Mapped[str] = mapped_column(String(64), primary_key=True)
    period: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    price_uah_mwh: Mapped[float] = mapped_column(Double, nullable=False)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class EntsoeDamPrice(Base):
    """Hourly DAM price from ENTSO-E Transparency (EUR/MWh); period 1..24."""

    __tablename__ = "entsoe_dam_price"

    trade_day: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    zone_eic: Mapped[str] = mapped_column(String(64), primary_key=True)
    period: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    price_eur_mwh: Mapped[float] = mapped_column(Double, nullable=False)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class HuaweiStationListCache(Base):
    """
    getStationList result cached per pageNo:pageSize key.
    Used as a 407-rate-limit fallback so the station list survives process restarts.
    """

    __tablename__ = "huawei_station_list_cache"

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    saved_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    items: Mapped[Any] = mapped_column(JSONB, nullable=False, default=list)


class HuaweiPowerFlowCache(Base):
    """
    Last successful power-flow JSON per station (getDevRealKpi) for failCode 407 fallback.
    """

    __tablename__ = "huawei_power_flow_cache"

    station_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    saved_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False)


class HuaweiPowerDevicesCache(Base):
    """
    Resolved meter+inverter device pair per stationCode.
    Avoids a getDevList call on every power-flow request after first resolution.
    """

    __tablename__ = "huawei_power_devices_cache"

    station_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    saved_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    meter_dev_id: Mapped[str] = mapped_column(String(64), nullable=False)
    meter_dev_type_id: Mapped[int] = mapped_column(Integer, nullable=False)
    inverter_dev_id: Mapped[str] = mapped_column(String(64), nullable=False)
    inverter_dev_type_id: Mapped[int] = mapped_column(Integer, nullable=False)


class HuaweiStationEnergyTotals(Base):
    """
    Cached station energy KPIs from FusionSolar getKpiStationDay/Month/Year.

    period in ('day', 'month', 'year').
    period_key: 'YYYY-MM-DD' for day; 'YYYY-MM' for month; 'YYYY' for year.
    Background scheduler refreshes; UI reads from this table.
    """

    __tablename__ = "huawei_station_energy_totals"

    station_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    period: Mapped[str] = mapped_column(String(8), primary_key=True)
    period_key: Mapped[str] = mapped_column(String(16), primary_key=True)
    saved_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    pv_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    consumption_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    grid_import_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    grid_export_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    self_consumption_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    radiation_kwh_m2: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    theory_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    perpower_ratio: Mapped[Optional[float]] = mapped_column(Double, nullable=True)


class OreeDamIndex(Base):
    """OREE /damindexes band prices (UAH/MWh); UI shows UAH/kWh = MWh/1000."""

    __tablename__ = "oree_dam_index"

    trade_day: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    zone_code: Mapped[str] = mapped_column(String(16), primary_key=True)
    band: Mapped[str] = mapped_column(String(16), primary_key=True)
    price_uah_mwh: Mapped[float] = mapped_column(Double, nullable=False)
    percent_vs_prev: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class BessDiscountRequest(Base):
    """Lead: customer requested volume discount on Order BESS page."""

    __tablename__ = "bess_discount_request"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    preset_id: Mapped[str] = mapped_column(String(64), nullable=False)
    business_type: Mapped[str] = mapped_column(String(32), nullable=False)
    units: Mapped[int] = mapped_column(Integer, nullable=False)
    total_usd: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    contact: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    kit_json: Mapped[Optional[Any]] = mapped_column(JSONB, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SalesBuyRequest(Base):
    """Station / BESS buy (and discount) leads shown on admin Buy Request + calendar."""

    __tablename__ = "sales_buy_request"

    id: Mapped[Any] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    slot_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    slot_label: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    amount_label: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="'requested'")
    page_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    payload: Mapped[Optional[Any]] = mapped_column(JSONB, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MarketplaceLocation(Base):
    """Public marketplace location offer / looking request (moderation via /admin)."""

    __tablename__ = "marketplace_location"

    id: Mapped[Any] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    request_type: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    phone: Mapped[str] = mapped_column(Text, nullable=False)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    kw_available: Mapped[str] = mapped_column(String(16), nullable=False)
    distribution_contract: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    messenger: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    locations: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default="'[]'::jsonb")
    parking_photos: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default="'[]'::jsonb")
    connection_point_photos: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default="'[]'::jsonb")
    distribution_contract_photos: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default="'[]'::jsonb"
    )
    distance_meters: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    price_per_kwh_extra: Mapped[Optional[Any]] = mapped_column(Numeric(4, 2), nullable=True)
    monthly_price_parking: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    min_rent_years: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    restroom_coffee_nearby: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    more_stations_possible: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    parking_spaces_now: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    parking_spaces_future: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    landlord_legal_form: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    view_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="'PUBLISHED'")
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class RdnConsultation(Base):
    """Paid consultation or callback request shown on the RDN consultation admin tab."""

    __tablename__ = "rdn_consultation"

    id: Mapped[Any] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    slot_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    slot_label: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    amount_uah: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="'created'")
    invoice_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    payment_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MarketplaceInfoPayment(Base):
    """Monobank payment for location info unlock / publication / heatmap zoom."""

    __tablename__ = "marketplace_info_payment"

    id: Mapped[Any] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    location_id: Mapped[Optional[Any]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("marketplace_location.id", ondelete="CASCADE"), nullable=True
    )
    payment_kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default="'location_info'")
    invoice_id: Mapped[str] = mapped_column(Text, nullable=False)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="'CREATED'")
    client_ui_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_on: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class UbetterAccount(Base):
    """Ubetter EMS Open API tenant credentials managed from /admin."""

    __tablename__ = "ubetter_account"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    username: Mapped[str] = mapped_column(String(128), nullable=False)
    tenant_username: Mapped[str] = mapped_column(String(128), nullable=False)
    password_enc: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Plant(Base):
    """Named group of ESS sources shown as one Power Flow picker entry."""

    __tablename__ = "plant"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    members: Mapped[list["PlantMember"]] = relationship(
        "PlantMember",
        back_populates="plant",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class PlantMember(Base):
    """One vendor source belonging to a plant."""

    __tablename__ = "plant_member"
    __table_args__ = (
        UniqueConstraint("plant_id", "provider", "source_id", name="uq_plant_member_source"),
        CheckConstraint(
            "provider IN ('deye', 'huawei', 'ubetter', 'gridlab', 'ev')",
            name="ck_plant_member_provider",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    plant_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("plant.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False, server_default="")
    capacity_kwh: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    plant: Mapped["Plant"] = relationship("Plant", back_populates="members")

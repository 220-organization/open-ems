import os
from dotenv import load_dotenv

from pathlib import Path

# Load open-ems/.env into the process environment (local dev; Docker/k8s can still inject vars).
_APP_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_APP_ROOT / ".env")


def _env_bool(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True
    return default


# When False, FastAPI does not serve the React production build (split dev: CRA on its own port).
# Docker/production: unset or true. Local ./run-local.sh sets OPEN_EMS_SERVE_SPA=0.
OPEN_EMS_SERVE_SPA: bool = _env_bool("OPEN_EMS_SERVE_SPA", True)

# Upstream public B2B API (same paths as Spring B2BPublicController).
# Production React uses REACT_APP_HOST + REACT_APP_PORT → https://220-km.com:8080
B2B_API_BASE_URL: str = os.environ.get("B2B_API_BASE_URL", "https://220-km.com:8080").rstrip("/")

# Deye Cloud Open API (developer portal — not the same as the web UI session).
# Token: POST /account/token?appId=… ; plants/devices: POST /station/listWithDevice
DEYE_API_BASE_URL: str = os.environ.get(
    "DEYE_API_BASE_URL",
    "https://eu1-developer.deyecloud.com/v1.0",
).rstrip("/")
DEYE_APP_ID: str = (os.environ.get("DEYE_APP_ID") or "").strip()
DEYE_APP_SECRET: str = (os.environ.get("DEYE_APP_SECRET") or "").strip()
DEYE_EMAIL: str = (os.environ.get("DEYE_EMAIL") or "").strip()
DEYE_PASSWORD: str = os.environ.get("DEYE_PASSWORD") or ""
DEYE_COMPANY_ID: str = (os.environ.get("DEYE_COMPANY_ID") or "0").strip()
def _parse_dev_mock_device_sns() -> tuple[str, ...]:
    """
    Comma-separated Deye serials (digits) for local UI when DEYE_* is unset.
    Power flow + DB-backed charts work; cloud writes (discharge) still require real DEYE_*.
    """
    raw = (os.environ.get("DEYE_DEV_MOCK_DEVICE_SNS") or "").strip()
    if not raw:
        return tuple()
    out: list[str] = []
    for part in raw.split(","):
        s = part.strip()
        if s.isdigit() and len(s) >= 6:
            out.append(s)
    return tuple(dict.fromkeys(out))


DEYE_DEV_MOCK_DEVICE_SNS: tuple[str, ...] = _parse_dev_mock_device_sns()

# Huawei FusionSolar Northbound (Basic APIs) — use same regional host as the browser portal.
HUAWEI_BASE_URL: str = os.environ.get(
    "HUAWEI_BASE_URL",
    "https://eu5.fusionsolar.huawei.com",
).rstrip("/")
HUAWEI_USER_NAME: str = (os.environ.get("HUAWEI_USER_NAME") or "").strip()
HUAWEI_SYSTEM_CODE: str = (os.environ.get("HUAWEI_SYSTEM_CODE") or "").strip()
# Master switch for Northbound calls (credentials alone are not enough when False).
# ./run-local.sh sets HUAWEI_ENABLED=0 by default; pass -huawai to use .env credentials.
HUAWEI_ENABLED: bool = _env_bool("HUAWEI_ENABLED", True)

# Ubetter EMS Open API (third-party REST — device list + power-flow + manual charge/discharge).
# Docs: https://eur.ubetter.com.cn/ems-open-api/swagger-ui/index.html (ems-open-api v1).
# Tenants run in parallel when their passwords are set:
#   UBETTER_PASSWORD       → cabinettest (lab / vendor share)
#   UBETTER_220KM_PASSWORD → dedicated 220km (prod UBT-241K Ukraine-CD01-005)
#   UBETTER_INDEX_PASSWORD → tenant index (EU Open API)
UBETTER_ENABLED: bool = _env_bool("UBETTER_ENABLED", True)
UBETTER_BASE_URL: str = (
    os.environ.get("UBETTER_BASE_URL") or "https://eur.ubetter.com.cn/ems-open-api"
).rstrip("/")
UBETTER_USERNAME: str = (os.environ.get("UBETTER_USERNAME") or "cabinettest").strip()
UBETTER_PASSWORD: str = os.environ.get("UBETTER_PASSWORD") or ""
UBETTER_TENANT_USERNAME: str = (os.environ.get("UBETTER_TENANT_USERNAME") or "cabinettest").strip()
# Dedicated production tenant (runs alongside cabinettest when password is set).
UBETTER_220KM_USERNAME: str = (os.environ.get("UBETTER_220KM_USERNAME") or "220km").strip()
UBETTER_220KM_PASSWORD: str = os.environ.get("UBETTER_220KM_PASSWORD") or ""
UBETTER_220KM_TENANT_USERNAME: str = (
    os.environ.get("UBETTER_220KM_TENANT_USERNAME") or "220km"
).strip()
# Tenant "index" on the EU Open API (runs alongside the others when password is set).
UBETTER_INDEX_USERNAME: str = (os.environ.get("UBETTER_INDEX_USERNAME") or "index").strip()
UBETTER_INDEX_PASSWORD: str = os.environ.get("UBETTER_INDEX_PASSWORD") or ""
UBETTER_INDEX_TENANT_USERNAME: str = (
    os.environ.get("UBETTER_INDEX_TENANT_USERNAME") or "index"
).strip()

# GridLab External BESS API (read-only JWT) — https://gridlab.com.ua/docs
# Device 16 (BESS 500/1075); meters selected by explicit IDs (roles overlap — do not sum by role).
# Only GRIDLAB_PASSWORD is configurable via env; everything else is hardcoded for this site.
GRIDLAB_ENABLED: bool = True
GRIDLAB_BASE_URL: str = "https://gridlab.com.ua"
GRIDLAB_USERNAME: str = "api_220km"
GRIDLAB_PASSWORD: str = os.environ.get("GRIDLAB_PASSWORD") or ""

# OREE / DAM API (same as Java OreeDamPriceSyncService — api.oree.com.ua).
OREE_API_BASE_URL: str = os.environ.get(
    "OREE_API_BASE_URL",
    "https://api.oree.com.ua/index.php/api",
).rstrip("/")
OREE_API_DAM_PRICES_PATH: str = (os.environ.get("OREE_API_DAM_PRICES_PATH") or "/damprices").strip()
OREE_API_DAM_INDEXES_PATH: str = (os.environ.get("OREE_API_DAM_INDEXES_PATH") or "/damindexes").strip()
OREE_API_KEY: str = (os.environ.get("OREE_API_KEY") or os.environ.get("OREE_API_API_KEY") or "").strip()
OREE_COMPARE_ZONE_EIC: str = (
    os.environ.get("OREE_COMPARE_ZONE_EIC") or "10Y1001C--000182"
).strip()

# Daily OREE → DB sync (Europe/Kiev wall clock).
OREE_DAM_DAILY_SYNC_ENABLED: bool = _env_bool("OREE_DAM_DAILY_SYNC_ENABLED", True)


def _env_int(name: str, default: int, min_v: int, max_v: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        v = int(raw)
    except ValueError:
        return default
    return max(min_v, min(max_v, v))


def _env_float(name: str, default: float, min_v: float, max_v: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        v = float(raw)
    except ValueError:
        return default
    return max(min_v, min(max_v, v))


# Max age of a cached getStationList row before refreshing from Northbound; also used to skip getStationList
# while the Postgres/RAM snapshot is younger than this (reduces failCode 407 on shared Northbound accounts).
# Env var name kept for compatibility.
HUAWEI_STATION_LIST_CACHE_TTL_SEC: int = _env_int(
    "HUAWEI_STATION_LIST_DISK_TTL_SEC",
    604800,
    300,
    2592000,
)  # default 7d; min 5m; max 30d
# After failCode 407 with no list to return, do not call getStationList again for this long (reduces log/API noise).
HUAWEI_STATION_LIST_COOLDOWN_AFTER_407_SEC: int = _env_int(
    "HUAWEI_STATION_LIST_COOLDOWN_AFTER_407_SEC",
    300,
    60,
    3600,
)
# Optional: pin Northbound device ids for getDevRealKpi (skip getDevList discovery when both set).
HUAWEI_METER_DEV_ID: str = (os.environ.get("HUAWEI_METER_DEV_ID") or "").strip()
HUAWEI_METER_DEV_TYPE_ID: int = _env_int("HUAWEI_METER_DEV_TYPE_ID", 47, 1, 999)
HUAWEI_INVERTER_DEV_ID: str = (os.environ.get("HUAWEI_INVERTER_DEV_ID") or "").strip()
HUAWEI_INVERTER_DEV_TYPE_ID: int = _env_int("HUAWEI_INVERTER_DEV_TYPE_ID", 1, 1, 999)
# Comma-separated FusionSolar ``devTypeId`` values treated as battery / ESS (getDevList).
HUAWEI_BATTERY_DEV_TYPE_IDS: str = (os.environ.get("HUAWEI_BATTERY_DEV_TYPE_IDS") or "39,52").strip()
# Ubetter EMS Open API — in-memory cache TTLs (device list / power-flow).
UBETTER_DEVICE_LIST_CACHE_TTL_SEC: int = 300
UBETTER_POWER_FLOW_CACHE_TTL_SEC: int = 30
# Persist Ubetter SoC / grid / PV / load to Postgres — UTC 5-minute buckets (same as Deye).
UBETTER_POWER_SNAPSHOT_ENABLED: bool = _env_bool("UBETTER_POWER_SNAPSHOT_ENABLED", True)
UBETTER_POWER_SNAPSHOT_INTERVAL_SEC: int = _env_int("UBETTER_POWER_SNAPSHOT_INTERVAL_SEC", 300, 60, 3600)
# Manual charge/discharge (Open API strategy=0): default PCS power cap in kW when upstream omits power.
UBETTER_MANUAL_POWER_KW: float = _env_float("UBETTER_MANUAL_POWER_KW", 50.0, 1.0, 500.0)

# GridLab BESS — device 16 topology (hardcoded; do not sum all meters of a role).
GRIDLAB_DEVICE_ID: int = 16
GRIDLAB_PCC_METER_ID: int = 21
GRIDLAB_PV_METER_ID: int = 23
GRIDLAB_LOAD_METER_ID: int = 22
GRIDLAB_EV_METER_IDS: tuple[int, ...] = (27, 28)
GRIDLAB_STATUS_CACHE_TTL_SEC: int = 10
GRIDLAB_METERS_CACHE_TTL_SEC: int = 15
GRIDLAB_STALE_MAX_AGE_SEC: int = 60
GRIDLAB_POWER_SNAPSHOT_ENABLED: bool = True
GRIDLAB_POWER_SNAPSHOT_INTERVAL_SEC: int = 300
GRIDLAB_HISTORY_SYNC_ENABLED: bool = True
GRIDLAB_HISTORY_SYNC_HOUR_KYIV: int = 1
GRIDLAB_HISTORY_BACKFILL_DAYS: int = 7


def _parse_oree_sync_hours_kyiv() -> tuple[int, ...]:
    """
    Europe/Kiev wall-clock hours for scheduled OREE DAM pulls (comma-separated), default 12–15.
    If OREE_DAM_SYNC_HOURS_KYIV is unset, OREE_DAM_DAILY_SYNC_HOUR_KYIV (single hour) is still honored.
    """
    raw = (os.environ.get("OREE_DAM_SYNC_HOURS_KYIV") or "").strip()
    if raw:
        hs: list[int] = []
        for part in raw.split(","):
            p = part.strip()
            if not p:
                continue
            try:
                h = int(p)
                if 0 <= h <= 23:
                    hs.append(h)
            except ValueError:
                pass
        return tuple(sorted(set(hs))) if hs else (12, 13, 14, 15)
    legacy = (os.environ.get("OREE_DAM_DAILY_SYNC_HOUR_KYIV") or "").strip()
    if legacy:
        try:
            h = int(legacy)
            if 0 <= h <= 23:
                return (h,)
        except ValueError:
            pass
    return (12, 13, 14, 15)


# Scheduled OREE DAM sync: these Kyiv hours (see oree_dam_scheduler).
OREE_DAM_SYNC_HOURS_KYIV: tuple[int, ...] = _parse_oree_sync_hours_kyiv()
OREE_DAM_DAILY_SYNC_MINUTE_KYIV: int = _env_int("OREE_DAM_DAILY_SYNC_MINUTE_KYIV", 0, 0, 59)

# Allow POST /api/dam/sync (off by default — OREE only via daily scheduler).
OREE_DAM_MANUAL_SYNC_ENABLED: bool = _env_bool("OREE_DAM_MANUAL_SYNC_ENABLED", False)

# Max on-demand OREE pulls via GET /api/dam/chart-day when DB empty for Kyiv tomorrow (0 = off; UI never triggers OREE).
OREE_DAM_LAZY_FETCH_MAX: int = _env_int("OREE_DAM_LAZY_FETCH_MAX", 5, 0, 50)

# ENTSO-E Transparency Platform REST API — day-ahead prices (DocumentType A44 / ProcessType A01).
# Token: https://transparency.entsoe.eu/ → My Account → generate token; see docs/ENTSOE_TRANSPARENCY_DAM.md
ENTSOE_API_BASE_URL: str = os.environ.get(
    "ENTSOE_API_BASE_URL",
    "https://web-api.tp.entsoe.eu/api",
).rstrip("/")
ENTSOE_SECURITY_TOKEN: str = (os.environ.get("ENTSOE_SECURITY_TOKEN") or "").strip()
# Transparency REST: recommended User-Agent (identify your client); see ENTSO-E usage policy.
ENTSOE_HTTP_USER_AGENT: str = (
    os.environ.get("ENTSOE_HTTP_USER_AGENT") or "OpenEMS/1.0 (open-ems; ENTSO-E Transparency)"
).strip()


# Always persisted by daily ENTSO-E sync (same zones as DAM chart overlays / picker). Not configurable via env.
_ENTSOE_DAM_ZONE_EICS_BASE: tuple[str, ...] = (
    "10YES-REE------0",  # Spain (ES)
    "10YPL-AREA-----S",  # Poland (PL)
    "10Y1001C--000182",  # Ukraine (UA / UA_ENTSO)
)


def _parse_entsoe_zone_eics() -> tuple[str, ...]:
    """
    Built-in ES/PL/UA plus optional extras from ENTSOE_DAM_ZONE_EICS (comma-separated EICs).
    Extras are merged and de-duplicated — env cannot remove chart zones.
    """
    raw = (os.environ.get("ENTSOE_DAM_ZONE_EICS") or "").strip()
    extras = tuple(x.strip() for x in raw.split(",") if x.strip()) if raw else ()
    seen: set[str] = set()
    out: list[str] = []
    for z in _ENTSOE_DAM_ZONE_EICS_BASE:
        if z not in seen:
            seen.add(z)
            out.append(z)
    for z in extras:
        if z not in seen:
            seen.add(z)
            out.append(z)
    return tuple(out)


ENTSOE_DAM_ZONE_EICS: tuple[str, ...] = _parse_entsoe_zone_eics()

# IANA zone for delivery-day midnight bounds (periodStart/periodEnd in UTC).
ENTSOE_DOMAIN_TIMEZONE: dict[str, str] = {
    "10YES-REE------0": "Europe/Madrid",
    "10YPL-AREA-----S": "Europe/Warsaw",
    "10Y1001C--000182": "Europe/Kyiv",  # Ukraine (UCTE) — same EIC as OREE_COMPARE_ZONE_EIC
}

ENTSOE_ZONE_ALIASES: dict[str, str] = {
    "ES": "10YES-REE------0",
    "PL": "10YPL-AREA-----S",
    "UA_ENTSO": "10Y1001C--000182",
}

ENTSOE_DAM_DAILY_SYNC_ENABLED: bool = _env_bool("ENTSOE_DAM_DAILY_SYNC_ENABLED", True)

# When True, skip a scheduled run if every ENTSOE_DAM_ZONE_EICS zone already has 24 hourly rows for the delivery day.
# When False (default), always pull ES/PL (etc.) at each Brussels window so DB stays refreshed.
ENTSOE_DAM_DAILY_SYNC_SKIP_IF_COMPLETE: bool = _env_bool("ENTSOE_DAM_DAILY_SYNC_SKIP_IF_COMPLETE", False)


def _parse_entsoe_sync_hours_brussels() -> tuple[int, ...]:
    raw = (os.environ.get("ENTSOE_DAM_SYNC_HOURS_BRUSSELS") or "").strip()
    if raw:
        hs: list[int] = []
        for part in raw.split(","):
            p = part.strip()
            if not p:
                continue
            try:
                h = int(p)
                if 0 <= h <= 23:
                    hs.append(h)
            except ValueError:
                pass
        return tuple(sorted(set(hs))) if hs else (12, 13, 14, 15)
    return (12, 13, 14, 15)


ENTSOE_DAM_SYNC_HOURS_BRUSSELS: tuple[int, ...] = _parse_entsoe_sync_hours_brussels()
ENTSOE_DAM_DAILY_SYNC_MINUTE_BRUSSELS: int = _env_int("ENTSOE_DAM_DAILY_SYNC_MINUTE_BRUSSELS", 0, 0, 59)
ENTSOE_DAM_MANUAL_SYNC_ENABLED: bool = _env_bool("ENTSOE_DAM_MANUAL_SYNC_ENABLED", False)

# GET /api/dam/entsoe/chart-day: if DB has no prices for the requested delivery day, fetch ENTSO-E once and upsert (backfill).
ENTSOE_CHART_DAY_LAZY_FETCH: bool = _env_bool("ENTSOE_CHART_DAY_LAZY_FETCH", True)

# Persist Deye SoC to DB on a fixed interval (all inverters from listWithDevice; UTC 5-min buckets).
DEYE_SOC_SNAPSHOT_ENABLED: bool = _env_bool("DEYE_SOC_SNAPSHOT_ENABLED", True)
DEYE_SOC_SNAPSHOT_INTERVAL_SEC: int = _env_int("DEYE_SOC_SNAPSHOT_INTERVAL_SEC", 300, 60, 3600)
# Completed Kyiv days: pull hourly kWh from Deye Cloud. The current day stays on 5-min samples.
# Nightly job refreshes yesterday only, one inverter at a time.
# Deye Cloud preliminary limit is 60 requests/minute per API key. One device-day is about
# 3 POSTs (measure points, frame history, daily totals), so the gap keeps this job near 12 QPM
# and leaves the rest for the 5-minute live snapshot.
DEYE_HOURLY_ENERGY_SYNC_ENABLED: bool = _env_bool("DEYE_HOURLY_ENERGY_SYNC_ENABLED", True)
DEYE_HOURLY_ENERGY_SYNC_HOUR_KYIV: int = _env_int("DEYE_HOURLY_ENERGY_SYNC_HOUR_KYIV", 2, 0, 23)
DEYE_HOURLY_ENERGY_DEVICE_INTERVAL_SEC: int = _env_int(
    "DEYE_HOURLY_ENERGY_DEVICE_INTERVAL_SEC", 15, 0, 300
)
# Cache TTL for Deye inverter listWithDevice rows (0 disables cache; UI still sends no-store).
DEYE_INVERTER_LIST_CACHE_TTL_SEC: int = _env_int("DEYE_INVERTER_LIST_CACHE_TTL_SEC", 300, 0, 3600)

# Persist Huawei PV/grid/load (getDevRealKpi via get_power_flow) to Postgres — UTC 5-minute buckets (same as Deye) for hourly charts.
HUAWEI_POWER_SNAPSHOT_ENABLED: bool = _env_bool("HUAWEI_POWER_SNAPSHOT_ENABLED", True)
HUAWEI_POWER_SNAPSHOT_INTERVAL_SEC: int = _env_int(
    "HUAWEI_POWER_SNAPSHOT_INTERVAL_SEC", 600, 60, 3600
)
# Max age for Huawei live KPI fallbacks (power-flow RAM/DB, plant-status RAM) on Northbound 407.
HUAWEI_LIVE_KPI_CACHE_TTL_SEC: int = _env_int("HUAWEI_LIVE_KPI_CACHE_TTL_SEC", 600, 60, 3600)
# UI power-flow: max sample/cache age before showing rate-limit instead of stale watts (default = live TTL).
HUAWEI_POWER_SAMPLE_STALE_DISPLAY_SEC: int = _env_int(
    "HUAWEI_POWER_SAMPLE_STALE_DISPLAY_SEC", 1800, 300, 604800
)
# After failCode 407, scheduler skips live Northbound until this cooldown elapses.
HUAWEI_NORTHBOUND_COOLDOWN_AFTER_407_SEC: int = _env_int(
    "HUAWEI_NORTHBOUND_COOLDOWN_AFTER_407_SEC", 300, 60, 3600
)
# Min seconds between FusionSolar thirdData POSTs (Northbound: ~1 concurrent req/min).
HUAWEI_NORTHBOUND_MIN_INTERVAL_SEC: int = _env_int(
    "HUAWEI_NORTHBOUND_MIN_INTERVAL_SEC", 62, 0, 300
)
# getDevList topology cache — device ids rarely change; avoid one list call per UI refresh.
HUAWEI_DEV_LIST_CACHE_TTL_SEC: int = _env_int("HUAWEI_DEV_LIST_CACHE_TTL_SEC", 86400, 300, 604800)

# Persist EV port aggregate power (B2B station/all?acdc=dc|ac) to Postgres — UTC 5-minute buckets.
EV_PORT_POWER_SNAPSHOT_ENABLED: bool = _env_bool("EV_PORT_POWER_SNAPSHOT_ENABLED", True)
EV_PORT_POWER_SNAPSHOT_INTERVAL_SEC: int = _env_int(
    "EV_PORT_POWER_SNAPSHOT_INTERVAL_SEC", 300, 60, 3600
)

# Persist Huawei station energy KPIs (getKpiStationDay/Month/Year) to Postgres — UI reads from DB.
HUAWEI_STATION_ENERGY_SNAPSHOT_ENABLED: bool = _env_bool(
    "HUAWEI_STATION_ENERGY_SNAPSHOT_ENABLED", True
)
HUAWEI_STATION_ENERGY_SNAPSHOT_INTERVAL_SEC: int = _env_int(
    "HUAWEI_STATION_ENERGY_SNAPSHOT_INTERVAL_SEC", 900, 120, 7200
)
# Per-period TTL for the GET /api/huawei/station-energy lazy refresh path.
# Day rollups change frequently → short TTL; month/year less so → longer TTL.
HUAWEI_STATION_ENERGY_DAY_TTL_SEC: int = _env_int(
    "HUAWEI_STATION_ENERGY_DAY_TTL_SEC", 900, 60, 86400
)
HUAWEI_STATION_ENERGY_MONTH_TTL_SEC: int = _env_int(
    "HUAWEI_STATION_ENERGY_MONTH_TTL_SEC", 1800, 120, 86400
)
HUAWEI_STATION_ENERGY_YEAR_TTL_SEC: int = _env_int(
    "HUAWEI_STATION_ENERGY_YEAR_TTL_SEC", 7200, 300, 604800
)

# POST /strategy/dynamicControl — template power (W) for timeUseSettingItems and maxSellPower.
# Never sent as maxSolarPower: that field is the inverter PV ceiling and must stay unchanged.
DEYE_DYNAMIC_CONTROL_RATED_POWER_W: int = _env_int("DEYE_DYNAMIC_CONTROL_RATED_POWER_W", 10_000, 500, 200_000)
# discharge-2pct: poll SoC and max wait (blocking HTTP — raise reverse-proxy read timeouts if needed).
DEYE_DISCHARGE_SOC_POLL_SEC: int = _env_int("DEYE_DISCHARGE_SOC_POLL_SEC", 15, 5, 120)
DEYE_DISCHARGE_SOC_TIMEOUT_SEC: int = _env_int("DEYE_DISCHARGE_SOC_TIMEOUT_SEC", 14400, 120, 28800)

# Backend: discharge ~2% SoC once per (Kyiv calendar day, inverter, DAM peak hour) when pref enabled.
DEYE_PEAK_AUTO_DISCHARGE_SCHEDULER_ENABLED: bool = _env_bool("DEYE_PEAK_AUTO_DISCHARGE_SCHEDULER_ENABLED", True)
DEYE_PEAK_AUTO_DISCHARGE_INTERVAL_SEC: int = _env_int("DEYE_PEAK_AUTO_DISCHARGE_INTERVAL_SEC", 600, 20, 600)

# Backend: charge SoC toward target once per (Kyiv day, inverter, DAM minimum-price hour) when pref enabled.
DEYE_LOW_DAM_CHARGE_SCHEDULER_ENABLED: bool = _env_bool("DEYE_LOW_DAM_CHARGE_SCHEDULER_ENABLED", True)
DEYE_LOW_DAM_CHARGE_INTERVAL_SEC: int = _env_int("DEYE_LOW_DAM_CHARGE_INTERVAL_SEC", 600, 20, 600)

# Backend: charge SoC during Kyiv night window 23:00–07:00 when pref enabled (one success per window per device).
DEYE_NIGHT_CHARGE_SCHEDULER_ENABLED: bool = _env_bool("DEYE_NIGHT_CHARGE_SCHEDULER_ENABLED", True)
DEYE_NIGHT_CHARGE_INTERVAL_SEC: int = _env_int("DEYE_NIGHT_CHARGE_INTERVAL_SEC", 30, 20, 600)

# Backend: toggle self-consumption when current Kyiv hour DAM (UAH/kWh) exceeds reference battery LCOE (per-device pref).
DEYE_SELF_CONSUMPTION_AUTO_DAM_SCHEDULER_ENABLED: bool = _env_bool(
    "DEYE_SELF_CONSUMPTION_AUTO_DAM_SCHEDULER_ENABLED", True
)
DEYE_SELF_CONSUMPTION_AUTO_DAM_INTERVAL_SEC: int = _env_int(
    "DEYE_SELF_CONSUMPTION_AUTO_DAM_INTERVAL_SEC", 300, 30, 3600
)

# EV port binding: inverter label must contain ``evport<station>`` (e.g. ``evport738``). Poll 220-km station status and
# match export power to job powerWt while state is IN_PROGRESS (see deye_ev_port_export_service). Active only when DEYE_* is set.
DEYE_EV_PORT_EXPORT_INTERVAL_SEC: int = _env_int("DEYE_EV_PORT_EXPORT_INTERVAL_SEC", 30, 15, 300)
# GET /api/device/v2/station/status — public clientUiId (override with ``clientui<token>`` in the inverter label).
EV_PORT_DEVICE_CLIENT_UI_ID: str = (os.environ.get("EV_PORT_DEVICE_CLIENT_UI_ID") or "dtbhrny").strip() or "dtbhrny"
# TOU SoC floor while SELLING_FIRST tracks an active EV job (low value allows discharge / export). Hardcoded — not env-overridable.
DEYE_EV_PORT_EXPORT_TOU_SOC_PCT: int = 5

# Backend: compare PV vs Smart Load every N seconds; manage Gen port "On Grid always on" (Deye SmartLoad API).
DEYE_SMART_LOAD_SCHEDULER_ENABLED: bool = _env_bool("DEYE_SMART_LOAD_SCHEDULER_ENABLED", True)
DEYE_SMART_LOAD_INTERVAL_SEC: int = _env_int("DEYE_SMART_LOAD_INTERVAL_SEC", 300, 60, 3600)
DEYE_SMART_LOAD_MIN_SL_W: int = _env_int("DEYE_SMART_LOAD_MIN_SL_W", 100, 0, 50_000)
DEYE_SMART_LOAD_PV_BELOW_STREAK: int = _env_int("DEYE_SMART_LOAD_PV_BELOW_STREAK", 3, 1, 12)
DEYE_SMART_LOAD_HOURLY_PROBE_ENABLED: bool = _env_bool("DEYE_SMART_LOAD_HOURLY_PROBE_ENABLED", True)
DEYE_SMART_LOAD_FORECAST_SKIP_INSOLATION_PCT: int = _env_int(
    "DEYE_SMART_LOAD_FORECAST_SKIP_INSOLATION_PCT", 15, 0, 100
)
# Min samples in yesterday's Kyiv hour bucket to skip hourly probe (all pv < sl).
DEYE_SMART_LOAD_YESTERDAY_SKIP_MIN_SAMPLES: int = _env_int(
    "DEYE_SMART_LOAD_YESTERDAY_SKIP_MIN_SAMPLES", 2, 1, 12
)

# Per-client IP HTTP rate limit (sliding 60s window, in-process memory). Trust X-Forwarded-For only behind a trusted proxy.
RATE_LIMIT_ENABLED: bool = _env_bool("RATE_LIMIT_ENABLED", True)
RATE_LIMIT_PER_IP_PER_MINUTE: int = _env_int("RATE_LIMIT_PER_IP_PER_MINUTE", 780, 1, 10_000)


def _parse_csv_env(name: str) -> list[str]:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return []
    return [x.strip() for x in raw.split(",") if x.strip()]


# CORS: ``allow_origins=["*"]`` with ``allow_credentials=True`` is invalid — browsers get no usable
# Access-Control-Allow-Origin. Defaults: production UI origins + regex for localhost / 127.0.0.1 (any port).
_cors_origins_explicit = _parse_csv_env("CORS_ALLOW_ORIGINS")
_default_cors_origins = (
    "https://220-km.com",
    "https://220-km.com:9220",
)
CORS_ALLOW_ORIGINS: tuple[str, ...] = (
    tuple(_cors_origins_explicit) if _cors_origins_explicit else tuple(_default_cors_origins)
)
_cors_regex_explicit = (os.environ.get("CORS_ALLOW_ORIGIN_REGEX") or "").strip()
CORS_ALLOW_ORIGIN_REGEX: str = (
    _cors_regex_explicit if _cors_regex_explicit else r"https?://(localhost|127\.0\.0\.1)(:\d+)?$"
)

# Power-flow node: illustrative LCOE (UAH/kWh) from reference CAPEX + NBU USD/UAH (not site-specific).
# LiFePO4: pack reference $/kWh (nominal cell/pack tier) × BOP multiplier, amortised over usable DOD × equivalent cycles.
POWER_FLOW_REF_LIFEPO4_USD_PER_KWH: float = _env_float(
    "POWER_FLOW_REF_LIFEPO4_USD_PER_KWH", 105.0, 40.0, 400.0
)
POWER_FLOW_BATTERY_BOP_MULT: float = _env_float("POWER_FLOW_BATTERY_BOP_MULT", 2.45, 1.0, 5.0)
POWER_FLOW_BATTERY_USABLE_DOD: float = _env_float("POWER_FLOW_BATTERY_USABLE_DOD", 0.9, 0.5, 1.0)
POWER_FLOW_BATTERY_EQUIV_CYCLES: int = _env_int("POWER_FLOW_BATTERY_EQUIV_CYCLES", 8000, 1000, 20_000)
# Tier-1 PV: installed $/W (modules+BOS), amortised over yield kWh/kWp/year × lifetime years.
POWER_FLOW_REF_PV_USD_PER_W: float = _env_float("POWER_FLOW_REF_PV_USD_PER_W", 0.30, 0.08, 1.5)
POWER_FLOW_PV_LIFE_YEARS: int = _env_int("POWER_FLOW_PV_LIFE_YEARS", 20, 5, 40)
POWER_FLOW_PV_YIELD_KWH_PER_KW_YEAR: float = _env_float(
    "POWER_FLOW_PV_YIELD_KWH_PER_KW_YEAR", 900.0, 700.0, 2000.0
)

# Order BESS — BIOM Google Sheets (promo + installer price lists).
# Prefer /export?format=csv&gid=… links; edit URLs are converted to CSV export in the router.
# Set via env / GitHub Actions secrets — never commit real sheet URLs.
BESS_PROMO_SHEET_URL: str = (os.environ.get("BESS_PROMO_SHEET_URL") or "").strip()
BESS_INSTALL_SHEET_URL: str = (os.environ.get("BESS_INSTALL_SHEET_URL") or "").strip()
# Energotrendy Ukrainy (ETU) public Deye/Dyness UAH price list. Default is the public sheet;
# set BESS_ETU_SHEET_URL=off to disable.
_BESS_ETU_DEFAULT = (
    "https://docs.google.com/spreadsheets/d/18wGG5ngwgVpOurMB9MlIV-dKlpGiQvTq-Q50WTz0SbY"
)
_bess_etu_raw = (os.environ.get("BESS_ETU_SHEET_URL") or "").strip()
if _bess_etu_raw.lower() in ("0", "off", "false", "none"):
    BESS_ETU_SHEET_URL: str = ""
elif _bess_etu_raw:
    BESS_ETU_SHEET_URL = _bess_etu_raw
else:
    BESS_ETU_SHEET_URL = _BESS_ETU_DEFAULT
BESS_PRICE_CACHE_TTL_SEC: int = _env_int("BESS_PRICE_CACHE_TTL_SEC", 600, 60, 86_400)

# Buy Home charger — Sparks Chargers PROM Google Sheet (public product export).
# HOME_CHARGERS_SHEET_URL aliases HOME_CHARGERS_FEED_URL. Set either to off to disable.
_HOME_CHARGERS_FEED_DEFAULT = (
    "https://docs.google.com/spreadsheets/d/1TH520cXCXptBr3ODTHyYEZiF5f8nZZoG/"
    "edit?gid=100970197#gid=100970197"
)
_home_chargers_feed_raw = (
    (os.environ.get("HOME_CHARGERS_SHEET_URL") or os.environ.get("HOME_CHARGERS_FEED_URL") or "")
    .strip()
)
if _home_chargers_feed_raw.lower() in ("0", "off", "false", "none"):
    HOME_CHARGERS_FEED_URL: str = ""
elif _home_chargers_feed_raw:
    HOME_CHARGERS_FEED_URL = _home_chargers_feed_raw
else:
    HOME_CHARGERS_FEED_URL = _HOME_CHARGERS_FEED_DEFAULT
HOME_CHARGERS_CACHE_TTL_SEC: int = _env_int("HOME_CHARGERS_CACHE_TTL_SEC", 600, 60, 86_400)

# Buy commercial EV charger — EDS Chargers retail Google Sheet (Прайс EDS).
_COMMERCIAL_CHARGERS_SHEET_DEFAULT = (
    "https://docs.google.com/spreadsheets/d/1VTxLuYOWle38_1SGOBsnq1ihmoJEPDIJGNVpBkIEN7s/"
    "edit?gid=270605016#gid=270605016"
)
_commercial_chargers_sheet_raw = (os.environ.get("COMMERCIAL_CHARGERS_SHEET_URL") or "").strip()
if _commercial_chargers_sheet_raw.lower() in ("0", "off", "false", "none"):
    COMMERCIAL_CHARGERS_SHEET_URL: str = ""
elif _commercial_chargers_sheet_raw:
    COMMERCIAL_CHARGERS_SHEET_URL = _commercial_chargers_sheet_raw
else:
    COMMERCIAL_CHARGERS_SHEET_URL = _COMMERCIAL_CHARGERS_SHEET_DEFAULT
COMMERCIAL_CHARGERS_CACHE_TTL_SEC: int = _env_int(
    "COMMERCIAL_CHARGERS_CACHE_TTL_SEC", 600, 60, 86_400
)

# Telegram — Order BESS contact / discount leads → support 220 chat
TELEGRAM_API_TOKEN: str = (os.environ.get("TELEGRAM_API_TOKEN") or "").strip()
TELEGRAM_SUPPORT_CHAT_ID: str = (
    (os.environ.get("TELEGRAM_SUPPORT_CHAT_ID") or "").strip()
    or (os.environ.get("TELEGRAM_BESS_CHAT_ID") or "").strip()
    or "-1002241228588"
)

# Open EMS admin (marketplace moderation). Defaults committed like activecharge admin-portal.
OPEN_EMS_ADMIN_PASSWORD: str = (os.environ.get("OPEN_EMS_ADMIN_PASSWORD") or "220220Ma").strip()
OPEN_EMS_ADMIN_TOKEN: str = (
    os.environ.get("OPEN_EMS_ADMIN_TOKEN") or "openEmsAdminToken220220Ma"
).strip()
# Optional Fernet key for /admin-managed secrets (ubetter_account.password_enc).
# When empty, secret_box derives one from OPEN_EMS_ADMIN_TOKEN via HMAC-SHA256.
OPEN_EMS_SECRET_KEY: str = (os.environ.get("OPEN_EMS_SECRET_KEY") or "").strip()

# Marketplace uploads + Monobank (info unlock / publication / heatmap).
# Docker sets MARKETPLACE_DATA_DIR=/app/data/marketplace. Local runs keep files in the repo.
MARKETPLACE_DATA_DIR: str = (
    os.environ.get("MARKETPLACE_DATA_DIR")
    or str(_APP_ROOT / "data" / "marketplace")
).strip()
MARKETPLACE_PUBLIC_BASE_URL: str = (os.environ.get("MARKETPLACE_PUBLIC_BASE_URL") or "").rstrip("/")
MARKETPLACE_PAYMENT_TOKEN: str = (os.environ.get("MARKETPLACE_PAYMENT_TOKEN") or "").strip()
MARKETPLACE_PROPOSE_INFO_PAYMENT_CENTS: int = _env_int(
    "MARKETPLACE_PROPOSE_INFO_PAYMENT_CENTS", 99900, 100, 10_000_000
)
MARKETPLACE_LOOKING_INFO_PAYMENT_CENTS: int = _env_int(
    "MARKETPLACE_LOOKING_INFO_PAYMENT_CENTS", 9900, 100, 10_000_000
)
MARKETPLACE_PUBLICATION_PAYMENT_CENTS: int = _env_int(
    "MARKETPLACE_PUBLICATION_PAYMENT_CENTS", 99900, 100, 10_000_000
)
MARKETPLACE_HEATMAP_PAYMENT_CENTS: int = _env_int(
    "MARKETPLACE_HEATMAP_PAYMENT_CENTS", 4400, 100, 10_000_000
)
MARKETPLACE_PAYMENT_CALLBACK_BASE: str = (
    os.environ.get("MARKETPLACE_PAYMENT_CALLBACK_BASE") or "https://220-km.com:9220"
).rstrip("/")
MARKETPLACE_PAY_REDIRECT_BASE: str = (
    os.environ.get("MARKETPLACE_PAY_REDIRECT_BASE") or "https://220-km.com:9220/marketplace"
).rstrip("/")
MARKETPLACE_ADMIN_UI_URL: str = (
    os.environ.get("MARKETPLACE_ADMIN_UI_URL") or "https://220-km.com:9220/admin"
).rstrip("/")
MARKETPLACE_ALLOW_TEST_PAYMENT: bool = _env_bool("MARKETPLACE_ALLOW_TEST_PAYMENT", False)
MARKETPLACE_MAX_UPLOAD_BYTES: int = _env_int(
    "MARKETPLACE_MAX_UPLOAD_BYTES", 20 * 1024 * 1024, 1024, 50 * 1024 * 1024
)

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
  Customized,
} from "recharts";
import "./dam-chart.css";
import "./askoe-emulator.css";
import {
  DEYE_FLOW_BALANCE_PV_FACTOR,
  usesDeyeFlowBalance,
} from "./deyeFlowBalanceSites";
import HuaweiTotalsPanel from "./HuaweiTotalsPanel";
import UbetterTotalsPanel from "./UbetterTotalsPanel";
import GridLabTotalsPanel from "./GridLabTotalsPanel";
import DeyeTotalsPanel from "./DeyeTotalsPanel";
import PlantTotalsPanel from "./PlantTotalsPanel";
import { computeIdealArbitrageDay, sizePerfectBattery } from "./idealArbitrage";
import { useKwhCalibration } from "./KwhCalibrationContext";
import { useTheme } from "./useTheme";
import { VYRII_EMS_LOGO_SRC } from "./vyriiEmsLogo";
import {
  COMMAND_DOT_COLOR,
  commandMarkersForTradeDay,
} from "./commandChartMarkers";

function apiUrl(path) {
  const base = (process.env.REACT_APP_API_BASE_URL || "").replace(/\/$/, "");
  if (!base) return path;
  return `${base}${path}`;
}

// Panel revision tag (correlates with ui/src/emsModuleRev.js).
const _DAM_CHART_PANEL_REV = "78ff467a71c2";

const DAM_XLSX_AMOUNT_UAH = 5000;
const DAM_XLSX_PAID_KEY = "damXlsxPaidPaymentId";
const DAM_XLSX_DRAFT_KEY = "damXlsxPayDraft";
const DAM_XLSX_PAYMENT_QUERY = "damXlsxPayment";

function isLocalhostDev() {
  if (typeof window === "undefined") return false;
  const { hostname } = window.location;
  return hostname === "localhost" || hostname === "127.0.0.1";
}

function readDamXlsxPaidId() {
  try {
    return (sessionStorage.getItem(DAM_XLSX_PAID_KEY) || "").trim() || "";
  } catch {
    return "";
  }
}

function writeDamXlsxPaidId(paymentId) {
  try {
    if (paymentId) sessionStorage.setItem(DAM_XLSX_PAID_KEY, paymentId);
    else sessionStorage.removeItem(DAM_XLSX_PAID_KEY);
  } catch {
    /* ignore */
  }
}

function readDamXlsxDraft() {
  try {
    const raw = sessionStorage.getItem(DAM_XLSX_DRAFT_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

function writeDamXlsxDraft(draft) {
  try {
    sessionStorage.setItem(DAM_XLSX_DRAFT_KEY, JSON.stringify(draft));
  } catch {
    /* ignore */
  }
}

function clearDamXlsxDraft() {
  try {
    sessionStorage.removeItem(DAM_XLSX_DRAFT_KEY);
  } catch {
    /* ignore */
  }
}

function takeDamXlsxPaymentIdFromUrl() {
  if (typeof window === "undefined") return null;
  const url = new URL(window.location.href);
  const paymentId = (url.searchParams.get(DAM_XLSX_PAYMENT_QUERY) || "").trim();
  if (!paymentId) return null;
  url.searchParams.delete(DAM_XLSX_PAYMENT_QUERY);
  window.history.replaceState(
    {},
    "",
    `${url.pathname}${url.search}${url.hash}`,
  );
  return paymentId;
}

function damXlsxRedirectUrl() {
  if (typeof window === "undefined") return "";
  const url = new URL(window.location.href);
  url.searchParams.delete(DAM_XLSX_PAYMENT_QUERY);
  return url.toString();
}

const DAM_GRID_BARS_OPEN_KEY = "pf-dam-grid-bars-open-v3";
const DAM_PV_LOAD_BARS_OPEN_KEY = "pf-dam-pv-load-bars-open-v3";

/** Persist expand/collapse; default collapsed (user opens Мережа / Gen·Cons when needed). */
function readDamEnergySectionOpen(storageKey) {
  try {
    const v = localStorage.getItem(storageKey);
    if (v === "1") return true;
    if (v === "0") return false;
  } catch {
    /* ignore */
  }
  return false;
}

function writeDamEnergySectionOpen(storageKey, open) {
  try {
    localStorage.setItem(storageKey, open ? "1" : "0");
  } catch {
    /* ignore */
  }
}

/** Matches `dam-chart.css` — on small screens Y-axis labels are hidden; series stay toggleable via legend. */
const DAM_CHART_MOBILE_MAX_PX = 600;

/** Touch: compact tip on contact; full tip after hold. */
const DAM_TIP_HOLD_MS = 400;
const DAM_TIP_MOVE_CANCEL_PX = 12;

function useDamChartMobileLayout() {
  const [isMobile, setIsMobile] = useState(
    () =>
      typeof window !== "undefined" &&
      window.matchMedia(`(max-width: ${DAM_CHART_MOBILE_MAX_PX}px)`).matches,
  );
  useEffect(() => {
    const mq = window.matchMedia(`(max-width: ${DAM_CHART_MOBILE_MAX_PX}px)`);
    const onChange = () => setIsMobile(mq.matches);
    onChange();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return isMobile;
}

/**
 * Desktop: full hover tooltip. Touch: keep the active dots + a compact price/kWh
 * tip; expand to the full popup only while holding (~400 ms).
 */
function useDamChartTooltipHold() {
  const [isTouchUi, setIsTouchUi] = useState(
    () =>
      typeof window !== "undefined" &&
      window.matchMedia("(hover: none), (pointer: coarse)").matches,
  );
  const [holdActive, setHoldActive] = useState(false);
  const holdActiveRef = useRef(false);
  const timerRef = useRef(null);
  const startRef = useRef(null);

  useEffect(() => {
    const mq = window.matchMedia("(hover: none), (pointer: coarse)");
    const onChange = () => setIsTouchUi(mq.matches);
    onChange();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(
    () => () => {
      clearTimeout(timerRef.current);
    },
    [],
  );

  const endHold = useCallback(() => {
    clearTimeout(timerRef.current);
    timerRef.current = null;
    startRef.current = null;
    holdActiveRef.current = false;
    setHoldActive(false);
  }, []);

  const bindHoldHandlers = useMemo(() => {
    if (!isTouchUi) return {};
    return {
      onTouchStart: (event) => {
        const touch = event.touches?.[0];
        if (!touch) return;
        startRef.current = { x: touch.clientX, y: touch.clientY };
        clearTimeout(timerRef.current);
        holdActiveRef.current = false;
        setHoldActive(false);
        timerRef.current = setTimeout(() => {
          holdActiveRef.current = true;
          setHoldActive(true);
        }, DAM_TIP_HOLD_MS);
      },
      onTouchMove: (event) => {
        if (holdActiveRef.current) return;
        const touch = event.touches?.[0];
        const start = startRef.current;
        if (!touch || !start) return;
        if (
          Math.hypot(touch.clientX - start.x, touch.clientY - start.y) >
          DAM_TIP_MOVE_CANCEL_PX
        ) {
          endHold();
        }
      },
      onTouchEnd: endHold,
      onTouchCancel: endHold,
    };
  }, [isTouchUi, endHold]);

  return {
    /** Touch + not holding → compact tip; desktop / hold → full tip. */
    tipCompact: isTouchUi && !holdActive,
    bindHoldHandlers,
  };
}

const ENTSOE_ZONE_OPTIONS = [
  { value: "ES", label: "Spain (ES)" },
  { value: "PL", label: "Poland (PL)" },
];

/** Deye serials where DAM panel must not show grid export (negative grid flow). */
const DEYE_NO_EXPORT_DEVICE_SNS = new Set(["2512291445"]);

/** ENTSO-E zones on the Ukraine (OREE) chart — EUR/kWh (or UAH/kWh via NBU); includes UA bidding zone as alternative to OREE. */
const ENTSOE_OREE_OVERLAY_ZONES = ["ES", "PL", "UA_ENTSO"];

/**
 * OREE ENTSO-E overlay tokens in ``currency`` / ``damOverlay`` (comma-separated, case-insensitive).
 * SoC / ideal SoC / grid frequency toggles use separate params: ``damSoc``, ``damSocIdeal``,
 * ``damHz`` (alias ``damFrequency`` on read).
 * Primary DAM line (OREE UA / ENTSO-E zone): default visible; ``damPrimary=0`` or ``damUa=0`` hides.
 */
function parseDamOverlayCurrencyParam(raw) {
  const s = String(raw ?? "").trim();
  if (!s) return { es: false, pl: false, uaEntsoe: false };
  const tokens = s
    .split(/[,+]/)
    .map((x) => x.trim().toLowerCase())
    .filter(Boolean);
  const set = new Set(tokens);
  return {
    es: set.has("es"),
    pl: set.has("pl"),
    uaEntsoe: set.has("ua_entso") || set.has("ua_entsoe") || set.has("uaents"),
  };
}

function buildDamCurrencyQueryParam(overlay) {
  const parts = [];
  if (overlay.uaEntsoe) parts.push("ua_entso");
  if (overlay.es) parts.push("es");
  if (overlay.pl) parts.push("pl");
  return parts.join(",");
}

/** Primary DAM line: default visible; ``damPrimary=0`` or ``damUa=0`` hides (empty chart if overlays are off too). */
function parseDamPrimaryVisibleFromSearchParams(searchParams) {
  const raw = searchParams.get("damPrimary") ?? searchParams.get("damUa");
  if (raw == null || raw === "") return true;
  const s = String(raw).trim().toLowerCase();
  if (s === "0" || s === "false" || s === "off" || s === "no") return false;
  return true;
}

/** SoC line on DAM chart: default visible; ``damSoc=0`` hides. */
function parseDamSocVisibleFromSearchParams(searchParams) {
  const raw = searchParams.get("damSoc");
  if (raw == null || raw === "") return true;
  const s = String(raw).trim().toLowerCase();
  if (s === "0" || s === "false" || s === "off" || s === "no") return false;
  return true;
}

/** Ideal arbitrage SoC line: default hidden; ``damSocIdeal=1`` shows. */
function parseDamSocIdealVisibleFromSearchParams(searchParams) {
  const raw = searchParams.get("damSocIdeal");
  if (raw == null || raw === "") return false;
  const s = String(raw).trim().toLowerCase();
  if (s === "1" || s === "true" || s === "on" || s === "yes") return true;
  return false;
}

/** Grid frequency line: default hidden; ``damHz=1`` or ``damFrequency=1`` shows. */
function parseDamHzVisibleFromSearchParams(searchParams) {
  const raw = searchParams.get("damHz") ?? searchParams.get("damFrequency");
  if (raw == null || raw === "") return false;
  const s = String(raw).trim().toLowerCase();
  if (s === "1" || s === "true" || s === "on" || s === "yes") return true;
  return false;
}

function brusselsCalendarIso() {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Europe/Brussels",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  } catch {
    return new Date().toISOString().slice(0, 10);
  }
}

function maxTradeDayBrusselsIso() {
  return addCalendarDays(brusselsCalendarIso(), 1);
}

function clampTradeDayIsoForMarket(iso, market) {
  const cap =
    market === "entsoe" ? maxTradeDayBrusselsIso() : maxTradeDayKyivIso();
  return iso > cap ? cap : iso;
}

/** Calendar “today” for DAM trade-day semantics (Kyiv for OREE, Brussels for ENTSO-E). */
function tradeCalendarTodayIso(market) {
  return market === "entsoe" ? brusselsCalendarIso() : kyivCalendarIso();
}

const COMMAND_DOT_R = 5;

/** Keep a fractional hour inside the plot so a dot near midnight still sits on the axis. */
function clampCommandDotX(scale, xHour, offset) {
  const raw = typeof scale === "function" ? scale(xHour) : NaN;
  if (!Number.isFinite(raw)) return null;
  const left = Number(offset?.left);
  const width = Number(offset?.width);
  if (!Number.isFinite(left) || !Number.isFinite(width)) return raw;
  return Math.min(left + width, Math.max(left, raw));
}

/** Pink dots on the DAM x-axis at the Kyiv time a command was sent. */
function CommandAxisDots({ xAxisMap, offset, markers, activeId, onHover }) {
  const xAxis = xAxisMap
    ? Object.values(xAxisMap).find((axis) => typeof axis?.scale === "function")
    : null;
  if (!xAxis || !offset || !markers?.length) return null;
  const axisY = offset.top + offset.height;
  const cy = axisY - COMMAND_DOT_R;
  return (
    <g className="dam-command-dots">
      {markers.map((marker) => {
        const cx = clampCommandDotX(xAxis.scale, marker.xHour, offset);
        if (cx == null) return null;
        const active = marker.id === activeId;
        return (
          <g
            key={marker.id}
            className="dam-command-dot"
            onMouseEnter={(event) => {
              event.stopPropagation();
              onHover?.({
                id: marker.id,
                cx,
                cy: axisY,
                clock: marker.clock,
                text: marker.text,
              });
            }}
            onMouseMove={(event) => event.stopPropagation()}
            onMouseLeave={(event) => {
              event.stopPropagation();
              onHover?.(null);
            }}
          >
            <circle cx={cx} cy={cy} r={12} fill="transparent" />
            <circle
              cx={cx}
              cy={cy}
              r={active ? COMMAND_DOT_R + 1 : COMMAND_DOT_R}
              fill={COMMAND_DOT_COLOR}
              stroke="#ffffff"
              strokeWidth={1.5}
            >
              <title>{marker.text}</title>
            </circle>
          </g>
        );
      })}
    </g>
  );
}

/** X-axis `hour` bucket → compact tooltip clock (hour start of the slot). */
function formatDamBarTooltipClockHour(hour) {
  const h = Number(hour);
  if (!Number.isFinite(h)) return String(hour ?? "");
  const clamped = Math.min(Math.max(Math.round(h), 0), 24);
  return `${String(clamped).padStart(2, "0")}:00`;
}

const GRID_OFFGRID_BAR = "#e53935";

function gridEnergyBarFill(row) {
  if (row?.gridKw == null || !Number.isFinite(row.gridKw))
    return "rgba(90, 90, 110, 0.2)";
  if (row.gridOffGrid) return GRID_OFFGRID_BAR;
  return row.gridKw >= 0 ? "#f59e0b" : "#38bdf8";
}

function gridIdealBarFill(row) {
  if (row?.gridIdealKw == null || !Number.isFinite(row.gridIdealKw))
    return "transparent";
  return row.gridIdealKw >= 0
    ? "rgba(245, 158, 11, 0.3)"
    : "rgba(56, 189, 248, 0.3)";
}

function getHourlyDamPerKwhFromPayload(p) {
  if (!p?.ok) return null;
  if (
    Array.isArray(p.hourlyPriceDamEurPerKwh) &&
    p.hourlyPriceDamEurPerKwh.length
  ) {
    return p.hourlyPriceDamEurPerKwh;
  }
  if (
    Array.isArray(p.hourlyPriceDamUahPerKwh) &&
    p.hourlyPriceDamUahPerKwh.length
  ) {
    return p.hourlyPriceDamUahPerKwh;
  }
  return null;
}

function readDamChartParamsFromUrl() {
  const marketDefault = "oree";
  const zoneDefault = "ES";
  try {
    const u = new URLSearchParams(window.location.search);
    const m = u.get("market");
    const market = m === "oree" || m === "entsoe" ? m : marketDefault;
    const z = (u.get("zone") || zoneDefault).toUpperCase();
    const zone = ENTSOE_ZONE_OPTIONS.some((o) => o.value === z)
      ? z
      : zoneDefault;
    const todayIso = tradeCalendarTodayIso(market);
    const dq = u.get("date");
    let date = dq && /^\d{4}-\d{2}-\d{2}$/.test(dq) ? dq : todayIso;
    date = clampTradeDayIsoForMarket(date, market);
    const cur = u.get("currency") ?? u.get("damOverlay") ?? "";
    const priceOverlay = parseDamOverlayCurrencyParam(cur);
    const primary = parseDamPrimaryVisibleFromSearchParams(u);
    const soc = parseDamSocVisibleFromSearchParams(u);
    const socIdeal = parseDamSocIdealVisibleFromSearchParams(u);
    const hz = parseDamHzVisibleFromSearchParams(u);
    const overlay = { ...priceOverlay, primary, soc, socIdeal, hz };
    return { date, market, zone, overlay };
  } catch {
    return {
      date: clampTradeDayIsoForMarket(
        tradeCalendarTodayIso(marketDefault),
        marketDefault,
      ),
      market: marketDefault,
      zone: zoneDefault,
      overlay: {
        es: false,
        pl: false,
        uaEntsoe: false,
        primary: true,
        soc: true,
        socIdeal: false,
        hz: false,
      },
    };
  }
}

function getInitialDamChartState() {
  return readDamChartParamsFromUrl();
}

/**
 * Sync DAM date, market, ENTSO-E zone, overlay ``currency`` list, primary line, and Deye extras ``damSoc`` / ``damHz``
 * into the page URL (embedded + fullpage).
 */
function replaceUrlDamChartState(isoDate, market, zone, overlay) {
  try {
    const u = new URL(window.location.href);
    const todayIso = tradeCalendarTodayIso(market);
    if (isoDate === todayIso) u.searchParams.delete("date");
    else u.searchParams.set("date", isoDate);
    u.searchParams.set("market", market);
    u.searchParams.set("zone", zone);
    const c = buildDamCurrencyQueryParam(overlay);
    if (c) u.searchParams.set("currency", c);
    else u.searchParams.delete("currency");
    u.searchParams.delete("damOverlay");
    if (overlay.primary === false) u.searchParams.set("damPrimary", "0");
    else u.searchParams.delete("damPrimary");
    u.searchParams.delete("damUa");
    if (overlay.soc === false) u.searchParams.set("damSoc", "0");
    else u.searchParams.delete("damSoc");
    if (overlay.socIdeal === true) u.searchParams.set("damSocIdeal", "1");
    else u.searchParams.delete("damSocIdeal");
    if (overlay.hz === true) {
      u.searchParams.set("damHz", "1");
      u.searchParams.delete("damFrequency");
    } else {
      u.searchParams.delete("damHz");
      u.searchParams.delete("damFrequency");
    }
    window.history.replaceState({}, "", u);
  } catch {
    /* ignore */
  }
}

function kyivCalendarIso() {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Europe/Kyiv",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  } catch {
    return new Date().toISOString().slice(0, 10);
  }
}

function addCalendarDays(iso, deltaDays) {
  const [y, m, d] = iso.split("-").map(Number);
  const u = new Date(Date.UTC(y, m - 1, d + deltaDays));
  const yy = u.getUTCFullYear();
  const mm = String(u.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(u.getUTCDate()).padStart(2, "0");
  return `${yy}-${mm}-${dd}`;
}

/** Display trade day as DD.MM.YYYY from ISO yyyy-mm-dd. */
function formatTradeDayDdMmYyyy(iso) {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso || "—";
  const [y, m, d] = iso.split("-");
  return `${d}.${m}.${y}`;
}

/** Last selectable DAM trade day: tomorrow in Europe/Kyiv (aligned with lazy OREE rules). */
function maxTradeDayKyivIso() {
  return addCalendarDays(kyivCalendarIso(), 1);
}

function readInverterFromSearchOnce() {
  try {
    const v = new URLSearchParams(window.location.search).get("inverter");
    return v && /^\d{6,32}$/.test(v.trim()) ? v.trim() : "";
  } catch {
    return "";
  }
}

/** Rounded-up “nice” positive bound for symmetric Y domains (avoids 7.142857-style auto ticks). */
function niceSymmetricCap(rawMax) {
  if (!Number.isFinite(rawMax) || rawMax <= 0) return 0.25;
  const x = Math.abs(rawMax);
  const pow10 = 10 ** Math.floor(Math.log10(x));
  const n = x / pow10;
  const nice = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return nice * pow10;
}

/** Left Y-axis band width — same on DAM line chart and grid bar chart so hours align vertically. */
/** Wide enough for Y-axis labels (e.g. Gen/Cons, kWh) across synced DAM charts. */
const DAM_LEFT_Y_AXIS_WIDTH = 72;

/** Right SoC / placeholder axis width — bottom chart uses a hidden right axis with the same width so plot areas match. */
const DAM_RIGHT_Y_AXIS_WIDTH = 48;

/** Right grid-frequency (Hz) axis — extra width for 2-decimal locale + unit (e.g. 49,99 Гц). */
const DAM_HZ_Y_AXIS_WIDTH = 72;

/** Second left Y-axis width for ENTSO-E EUR overlay (Ukraine OREE mode). */
const DAM_ENTSOE_OVERLAY_AXIS_WIDTH = 52;

/** Hour index on X-axis (data uses 1–24): show even ticks only. */
const DAM_HOUR_X_TICKS = Object.freeze([
  2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24,
]);

/** Half-hour gutters on the X domain so hour-1 bars do not sit on the Y-axis (keep in sync across DAM charts). */
const DAM_X_AXIS_DOMAIN = Object.freeze([0.5, 24.5]);

/** Treat SoC as “full” for lost-PV heuristics (hourly % may be rounded). */
function isSocFullPercent(socPercent) {
  return (
    socPercent != null &&
    Number.isFinite(Number(socPercent)) &&
    Number(socPercent) > 94
  );
}

function medianPositive(nums) {
  const s = nums
    .filter((x) => Number.isFinite(x) && x > 0)
    .sort((a, b) => a - b);
  if (!s.length) return null;
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

/** Fallback shape when /api/deye/clear-sky-hourly-shape is unavailable (no coords / offline). */
function syntheticMiddayClearSkyWeights24() {
  const w = new Array(24).fill(0);
  for (let i = 0; i < 24; i++) {
    const dist = Math.abs(i + 0.5 - 12.5);
    if (dist < 8) w[i] = Math.max(0, 1 - (dist / 8) ** 2);
  }
  return w;
}

/**
 * Lost PV after the first ~100% SoC hour: compare clear-sky-shaped forecast vs measured hourly kWh.
 *
 * Scale is calibrated from pre-full hours as median(pv_kwh / weight). Forecast hours are those with
 * full SoC; lost_kWh = max(0, predicted − actual) per hour. Income uses the same DAM kWh price as
 * the primary chart series for that hour.
 */
function computeLostSolarForecast(rows, clearSkyWeights) {
  if (!Array.isArray(rows) || rows.length !== 24) return null;
  let i0 = -1;
  for (let i = 0; i < 24; i++) {
    if (isSocFullPercent(rows[i]?.socPercent)) {
      i0 = i;
      break;
    }
  }
  if (i0 < 0) return null;
  let fullHours = 0;
  for (const r of rows) {
    if (isSocFullPercent(r?.socPercent)) fullHours += 1;
  }
  if (fullHours < 1) return null;

  const weights =
    clearSkyWeights != null && clearSkyWeights.length === 24
      ? clearSkyWeights.map((x) =>
          Number.isFinite(Number(x)) ? Math.max(0, Number(x)) : 0,
        )
      : syntheticMiddayClearSkyWeights24();

  const ratios = [];
  for (let i = 0; i < i0; i++) {
    const pv = rows[i]?.pvKwh;
    const ww = weights[i];
    if (
      pv != null &&
      Number.isFinite(Number(pv)) &&
      Number(pv) > 0 &&
      ww > 1e-8
    ) {
      ratios.push(Number(pv) / ww);
    }
  }
  let scale = medianPositive(ratios);
  if (scale == null) {
    const pv0 = rows[i0]?.pvKwh;
    const ww0 = weights[i0];
    if (
      pv0 != null &&
      Number.isFinite(Number(pv0)) &&
      Number(pv0) > 0 &&
      ww0 > 1e-8
    ) {
      scale = Number(pv0) / ww0;
    }
  }
  if (scale == null || !Number.isFinite(scale) || scale <= 0) return null;

  let totalKwh = 0;
  let totalMoney = 0;
  const hourMoney = new Array(24).fill(null);
  for (let i = i0; i < 24; i++) {
    if (!isSocFullPercent(rows[i]?.socPercent)) continue;
    const predicted = scale * weights[i];
    const pv = rows[i]?.pvKwh;
    const actual =
      pv != null && Number.isFinite(Number(pv)) && Number(pv) > 0
        ? Number(pv)
        : 0;
    const diff = predicted - actual;
    if (diff > 0) {
      totalKwh += diff;
      const dam = rows[i]?.damPriceKwh;
      if (dam != null && Number.isFinite(Number(dam))) {
        const m = diff * Number(dam);
        totalMoney += m;
        hourMoney[i] = m;
      }
    }
  }
  return { totalKwh, totalMoney, hourMoney };
}

function formatDamLineTooltipItem(
  entry,
  t,
  fmtDamTooltip,
  fmtEur,
  fmt1,
  fmtHz,
  damUnitLabel,
  damLineSeriesName,
  damEntsoeOverlaySeriesNames,
  damMarket,
  entsoeZone,
  damEntsoeOverlaySeriesNameEs,
  damEntsoeOverlaySeriesNamePl,
  damEntsoeOverlaySeriesNameUaEntsoe,
  entsoeOverlayUahMode,
  preferEurDisplay,
) {
  const value = entry?.value;
  const name = entry?.name;
  const row = entry?.payload;
  if (value == null || value === "") return { display: "—", label: name };
  const entsoeTipLabel = () =>
    t("damTooltipDamEntsoeLabel", { zone: entsoeZone });
  if (
    damEntsoeOverlaySeriesNames?.length &&
    damEntsoeOverlaySeriesNames.includes(name)
  ) {
    const n = Number(value);
    if (!Number.isFinite(n))
      return {
        display: "—",
        label: t("damTooltipDamEntsoeLabel", { zone: name }),
      };
    if (entsoeOverlayUahMode && row) {
      let eurRaw = null;
      if (name === damEntsoeOverlaySeriesNameEs) eurRaw = row.damEntsoeEsEurKwh;
      else if (name === damEntsoeOverlaySeriesNamePl)
        eurRaw = row.damEntsoePlEurKwh;
      else if (name === damEntsoeOverlaySeriesNameUaEntsoe)
        eurRaw = row.damEntsoeUaEntsoeEurKwh;
      const eur =
        eurRaw != null && Number.isFinite(Number(eurRaw))
          ? Number(eurRaw)
          : null;
      if (eur != null) {
        const isEs = name === damEntsoeOverlaySeriesNameEs;
        const isPl = name === damEntsoeOverlaySeriesNamePl;
        if (isEs || isPl) {
          return {
            display: `${fmtDamTooltip.format(n)} ${t("damTooltipDamUnit")}`,
            label: t("damTooltipDamEntsoeLabel", { zone: isPl ? "PL" : "ES" }),
          };
        }
        return {
          display: `${fmtEur.format(eur)} ${t("damTooltipDamUnitEur")} (${fmtDamTooltip.format(n)} ${t("damTooltipDamUnit")})`,
          label:
            name === damEntsoeOverlaySeriesNameUaEntsoe
              ? t("damSeriesDamUaEntsoe")
              : t("damTooltipDamEntsoeLabel", {
                  zone: name === damEntsoeOverlaySeriesNamePl ? "PL" : "ES",
                }),
        };
      }
    }
    return {
      display: `${fmtEur.format(n)} ${t("damTooltipDamUnitEur")}`,
      label:
        name === damEntsoeOverlaySeriesNameUaEntsoe
          ? t("damSeriesDamUaEntsoe")
          : t("damTooltipDamEntsoeLabel", {
              zone:
                name === damEntsoeOverlaySeriesNamePl
                  ? "PL"
                  : name === damEntsoeOverlaySeriesNameEs
                    ? "ES"
                    : name,
            }),
    };
  }
  if (name === damLineSeriesName) {
    const n = Number(value);
    const primaryLabel =
      damMarket === "entsoe" ? entsoeTipLabel() : t("damTooltipDamUaLabel");
    if (!Number.isFinite(n)) return { display: "—", label: primaryLabel };
    const fmtPrimary =
      damMarket === "entsoe" || preferEurDisplay ? fmtEur : fmtDamTooltip;
    return {
      display: `${fmtPrimary.format(n)} ${damUnitLabel}`,
      label: primaryLabel,
    };
  }
  const socLabel = t("damSeriesSoc");
  if (name === socLabel)
    return { display: `${fmt1.format(value)} %`, label: socLabel };
  const socIdealLabel = t("damSeriesSocIdeal");
  if (name === socIdealLabel)
    return { display: `${fmt1.format(value)} %`, label: socIdealLabel };
  const hzLabel = t("damSeriesGridFreq");
  if (name === hzLabel)
    return { display: `${fmtHz.format(value)} Hz`, label: hzLabel };
  return { display: `${fmt1.format(value)}`, label: name };
}

function DamLineChartTooltip({
  active,
  payload,
  label,
  t,
  fmtDamTooltip,
  fmt1,
  fmtHz,
  fmtUah,
  fmtEur,
  damUnitLabel,
  lostSolarHourMoney,
  lostSolarCurrency,
  damLineSeriesName,
  damEntsoeOverlaySeriesNames,
  damMarket,
  entsoeZone,
  damEntsoeOverlaySeriesNameEs,
  damEntsoeOverlaySeriesNamePl,
  damEntsoeOverlaySeriesNameUaEntsoe,
  entsoeOverlayUahMode,
  preferEurDisplay,
  isDark,
  compact = false,
}) {
  if (!active || !payload?.length) return null;
  const row = payload[0]?.payload;
  const tooltipContentStyle = isDark
    ? {
        background: "rgba(24, 8, 32, 0.94)",
        border: "1px solid rgba(252, 1, 155, 0.35)",
        borderRadius: 10,
        color: "#fff",
        padding: "8px 12px",
      }
    : {
        background: "rgba(255, 255, 255, 0.97)",
        border: "1px solid rgba(193, 0, 185, 0.28)",
        borderRadius: 10,
        color: "#1a0a1e",
        padding: "8px 12px",
      };
  const labelStyle = isDark
    ? { color: "rgba(255, 248, 252, 0.95)" }
    : { color: "rgba(20, 5, 30, 0.92)" };
  const itemStyle = isDark
    ? { color: "rgba(255, 248, 252, 0.95)" }
    : { color: "rgba(20, 5, 30, 0.88)" };
  const clock = formatDamBarTooltipClockHour(label);

  // Touch contact: time + localized xx.xx uah|eur; hold for full tip.
  if (compact) {
    const primary =
      payload.find((entry) => entry?.name === damLineSeriesName) ||
      payload.find((entry) => {
        const key = String(entry?.dataKey || "");
        return key === "damPriceKwh" || key === "damPriceEurKwh";
      }) ||
      payload[0];
    const n = Number(primary?.value);
    const useEur = damMarket === "entsoe" || preferEurDisplay;
    const unitShort = useEur
      ? t("damTipCompactUnitEur")
      : t("damTipCompactUnitUah");
    const price = Number.isFinite(n) ? `${fmtEur.format(n)} ${unitShort}` : "—";
    return (
      <div className="recharts-default-tooltip" style={tooltipContentStyle}>
        <p
          className="recharts-tooltip-label"
          style={{ ...labelStyle, margin: 0 }}
        >
          {clock} · {price}
        </p>
      </div>
    );
  }

  const hi =
    label != null && lostSolarHourMoney?.length === 24 ? Number(label) - 1 : -1;
  const lostSolarIncomeAtHour =
    hi >= 0 && hi < 24 ? lostSolarHourMoney[hi] : null;
  const showLostSolar =
    lostSolarIncomeAtHour != null &&
    Number.isFinite(lostSolarIncomeAtHour) &&
    lostSolarIncomeAtHour > 0 &&
    isSocFullPercent(row?.socPercent);

  return (
    <div className="recharts-default-tooltip" style={tooltipContentStyle}>
      <p className="recharts-tooltip-label" style={labelStyle}>
        {clock}
      </p>
      <ul
        className="recharts-tooltip-item-list"
        style={{ margin: "4px 0 0", padding: 0, listStyle: "none" }}
      >
        {payload.map((entry, i) => {
          const { display, label: itemLabel } = formatDamLineTooltipItem(
            entry,
            t,
            fmtDamTooltip,
            fmtEur,
            fmt1,
            fmtHz,
            damUnitLabel,
            damLineSeriesName,
            damEntsoeOverlaySeriesNames,
            damMarket,
            entsoeZone,
            damEntsoeOverlaySeriesNameEs,
            damEntsoeOverlaySeriesNamePl,
            damEntsoeOverlaySeriesNameUaEntsoe,
            entsoeOverlayUahMode,
            preferEurDisplay,
          );
          return (
            <li
              key={i}
              className="recharts-tooltip-item"
              style={{ ...itemStyle, color: entry.color }}
            >
              <span className="recharts-tooltip-item-name">{itemLabel}</span>
              <span className="recharts-tooltip-item-separator">: </span>
              <span className="recharts-tooltip-item-value">{display}</span>
            </li>
          );
        })}
      </ul>
      {showLostSolar ? (
        <p
          style={{ ...itemStyle, marginTop: 8, marginBottom: 0, fontSize: 12 }}
        >
          {t("damTooltipLostSolarIncome")}:{" "}
          {lostSolarCurrency === "eur"
            ? `${fmtEur.format(lostSolarIncomeAtHour)} ${t("roiValueEurUnit")}`
            : `${fmtUah.format(lostSolarIncomeAtHour)} ${t("roiValueUahUnit")}`}
        </p>
      ) : null}
    </div>
  );
}

function fiveSymmetricTicks(lo, hi) {
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || lo >= hi) return [0];
  const step = (hi - lo) / 4;
  return [lo, lo + step, lo + 2 * step, lo + 3 * step, hi];
}

/** Kyiv local hour 0–23 for `date`, using wall clock in Europe/Kyiv. */
function kyivHourIndexNowForDate(tradeDayIso) {
  try {
    const todayKyiv = kyivCalendarIso();
    if (tradeDayIso !== todayKyiv) return null;
    const parts = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/Kyiv",
      hour: "numeric",
      hour12: false,
    }).formatToParts(new Date());
    const hp = parts.find((p) => p.type === "hour");
    if (!hp) return null;
    const h = parseInt(hp.value, 10);
    return Number.isFinite(h) ? h % 24 : null;
  } catch {
    return null;
  }
}

/**
 * @param {'embedded' | 'fullpage'} variant — fullpage: URL ?date= sync + top nav; embedded: bottom of Power flow only.
 * @param {string} [inverterSn] — Deye serial; when set, overlays mean SoC % per hour (from DB) on the chart.
 * @param {string} [huaweiStationCode] — FusionSolar plant code; grid/PV/load bars from DB (`/api/huawei/station-hourly`). Mutually exclusive with Deye bar data in practice.
 * @param {string} [ubetterDeviceSn] — Ubetter EMS device SN; energy totals from `/api/ubetter/energy`.
 * @param {string} [gridlabDeviceId] — GridLab BESS device id; SoC history from `/api/gridlab/soc-history-day`.
 * @param {string} [plantId] — Plant id; aggregated SoC/energy from `/api/plants/{id}/soc-history-day`.
 * @param {'dc' | 'ac' | 'bb'} [evPortsAcdc] — EV fleet (fast/slow/BB chargers); grid import bars from DB (`/api/b2b/ev-ports-hourly`).
 * @param {number} [liveEvPortsPowerW] — live aggregate EV power (W) for current-hour overlay when DB samples are sparse.
 * @param {number} [liveSocPercent] — current SoC (cluster average when several inverters). Replaces today's blue-line point.
 * @param {number} [commandEventsReload] — bump after a command so the x-axis dots refresh immediately.
 * @param {object} [emulatorAskoe] — parsed DTEK ASKOE workbook for the perfect-arbitrage emulator.
 */
export default function DamChartPanel({
  t,
  getBcp47Locale,
  variant = "embedded",
  chartHeight,
  locale,
  SUPPORTED,
  LOCALE_NAMES,
  onLangSelectChange,
  inverterSn: inverterSnProp,
  huaweiStationCode: huaweiStationCodeProp,
  ubetterDeviceSn: ubetterDeviceSnProp,
  gridlabDeviceId: gridlabDeviceIdProp,
  plantId: plantIdProp,
  evPortsAcdc: evPortsAcdcProp,
  liveEvPortsPowerW,
  liveSocPercent,
  commandEventsReload = 0,
  emulatorAskoe = null,
}) {
  const { theme, cycleTheme, isDark } = useTheme();
  const { isApproximate, formatEnergyKwh } = useKwhCalibration();

  // Chart color palette — adapts to resolved light/dark theme.
  const CHART = useMemo(
    () =>
      isDark
        ? {
            axisText: "rgba(255,248,252,0.75)",
            axisTextMuted: "rgba(255,248,252,0.72)",
            axisTextAmber: "rgba(251, 191, 36, 0.92)",
            axisTextBlue: "rgba(147, 197, 253, 0.9)",
            axisTextHz: "rgba(250, 204, 21, 0.92)",
            gridStroke: "rgba(252, 1, 155, 0.12)",
            gridStrokeFaint: "rgba(252, 1, 155, 0.08)",
            gridStrokeIndexes: "rgba(252, 1, 155, 0.10)",
            refLineStroke: "rgba(255,248,252,0.35)",
            circleBorder: "rgba(255,255,255,0.45)",
            tooltipBg: "rgba(24, 8, 32, 0.94)",
            tooltipBorder: "1px solid rgba(252, 1, 155, 0.35)",
            tooltipColor: "#fff",
            tooltipLabelColor: "rgba(255, 248, 252, 0.95)",
            tooltipCursor: "rgba(252, 1, 155, 0.06)",
            hzAxisLine: "rgba(250, 204, 21, 0.35)",
            hzAxisLabel: "rgba(250, 204, 21, 0.75)",
          }
        : {
            axisText: "rgba(20,5,30,0.68)",
            axisTextMuted: "rgba(20,5,30,0.58)",
            axisTextAmber: "rgba(146, 70, 0, 0.88)",
            axisTextBlue: "rgba(30, 90, 200, 0.88)",
            axisTextHz: "rgba(133, 95, 0, 0.88)",
            gridStroke: "rgba(193, 0, 185, 0.15)",
            gridStrokeFaint: "rgba(193, 0, 185, 0.10)",
            gridStrokeIndexes: "rgba(193, 0, 185, 0.12)",
            refLineStroke: "rgba(20,5,30,0.22)",
            circleBorder: "rgba(0,0,0,0.20)",
            tooltipBg: "rgba(255, 255, 255, 0.97)",
            tooltipBorder: "1px solid rgba(193, 0, 185, 0.28)",
            tooltipColor: "#1a0a1e",
            tooltipLabelColor: "rgba(20, 5, 30, 0.92)",
            tooltipCursor: "rgba(193, 0, 185, 0.06)",
            hzAxisLine: "rgba(133, 95, 0, 0.35)",
            hzAxisLabel: "rgba(133, 95, 0, 0.70)",
          },
    [isDark],
  );

  const barTooltipStyle = useMemo(
    () => ({
      background: CHART.tooltipBg,
      border: CHART.tooltipBorder,
      borderRadius: 10,
      color: CHART.tooltipColor,
      padding: "8px 12px",
    }),
    [CHART],
  );

  const [damUrlBootstrap] = useState(() => getInitialDamChartState());
  const [tradeDay, setTradeDay] = useState(damUrlBootstrap.date);
  const [damMarket, setDamMarket] = useState(damUrlBootstrap.market);
  const [damXlsxYear, setDamXlsxYear] = useState(() =>
    Number(tradeCalendarTodayIso(damUrlBootstrap.market).slice(0, 4)),
  );
  const [damXlsxYears, setDamXlsxYears] = useState(null);
  const [damXlsxBusy, setDamXlsxBusy] = useState(false);
  const [damXlsxError, setDamXlsxError] = useState("");
  const [damXlsxPaymentId, setDamXlsxPaymentId] = useState(() =>
    readDamXlsxPaidId(),
  );
  const [damDownloadHost, setDamDownloadHost] = useState(null);
  const [commandEvents, setCommandEvents] = useState([]);
  const [commandDotTip, setCommandDotTip] = useState(null);
  useEffect(() => {
    if (variant !== "embedded") {
      setDamDownloadHost(null);
      return undefined;
    }
    setDamDownloadHost(document.getElementById("pf-dam-download-slot"));
    return undefined;
  }, [variant]);
  const [entsoeZone, setEntsoeZone] = useState(damUrlBootstrap.zone);
  const [payload, setPayload] = useState(null);
  /** Per-zone ENTSO-E chart-day payloads when primary market is Ukraine (OREE); keys ES, PL, UA_ENTSO. */
  const [entsoeOverlayByZone, setEntsoeOverlayByZone] = useState({});
  /** Line visibility toggled from the legend (UA / ENTSO-E primary, ES/PL overlay, SoC, ideal SoC, Hz). */
  const [damSeriesVisible, setDamSeriesVisible] = useState({
    primary: damUrlBootstrap.overlay.primary !== false,
    es: damUrlBootstrap.overlay.es,
    pl: damUrlBootstrap.overlay.pl,
    uaEntsoe: damUrlBootstrap.overlay.uaEntsoe,
    soc: damUrlBootstrap.overlay.soc !== false,
    socIdeal: damUrlBootstrap.overlay.socIdeal === true,
    hz: damUrlBootstrap.overlay.hz === true,
  });
  const [loadError, setLoadError] = useState("");
  const [loading, setLoading] = useState(true);
  const [socPayload, setSocPayload] = useState(null);
  const [socError, setSocError] = useState("");
  const [socLoading, setSocLoading] = useState(false);
  /** D−1 soc-history-day for missing/future load & PV in the ideal schedule. */
  const [prevDaySocPayload, setPrevDaySocPayload] = useState(null);
  const [batteryCapacityKwh, setBatteryCapacityKwh] = useState(null);
  const [batteryPowerLimitsKw, setBatteryPowerLimitsKw] = useState(null);
  /** After Deye Cloud backfill, day kWh are exact counters — drop ``~`` approximation. */
  const energyBackfilled = Boolean(socPayload?.energyBackfilled);
  const energyIsApproximate = isApproximate && !energyBackfilled;
  /** Live grid power (W, Deye signed); used when hourly DB aggregates are missing. */
  const [liveGridPowerW, setLiveGridPowerW] = useState(null);
  const [liveOffGrid, setLiveOffGrid] = useState(null);
  const [liveLoadPowerW, setLiveLoadPowerW] = useState(null);
  const [livePvPowerW, setLivePvPowerW] = useState(null);
  const [liveBatteryPowerW, setLiveBatteryPowerW] = useState(null);
  const [gridBarsOpen, setGridBarsOpen] = useState(() =>
    readDamEnergySectionOpen(DAM_GRID_BARS_OPEN_KEY),
  );
  const [pvLoadBarsOpen, setPvLoadBarsOpen] = useState(() =>
    readDamEnergySectionOpen(DAM_PV_LOAD_BARS_OPEN_KEY),
  );
  /** Gen/cons chart legend toggles. EV stays hidden until switched on. */
  const [pvLoadSeriesVisible, setPvLoadSeriesVisible] = useState({
    pv: true,
    load: true,
    ev: false,
  });
  const [urlInverterOnce] = useState(readInverterFromSearchOnce);
  /** NBU UAH per 1 EUR — scales ENTSO-E EUR/kWh onto the same axis as Ukraine DAM (UAH/kWh). */
  const [eurUahRate, setEurUahRate] = useState(null);
  const [eurUahRateLabel, setEurUahRateLabel] = useState(null);
  /** Reference battery LCOE, UAH per stored kWh. Null until the request settles. */
  const [batteryLcoeUahPerKwh, setBatteryLcoeUahPerKwh] = useState(null);
  const [huaweiHourly, setHuaweiHourly] = useState(null);
  const [huaweiSnapshotBusy, setHuaweiSnapshotBusy] = useState(false);
  const [evPortsHourly, setEvPortsHourly] = useState(null);
  const [evPortsSnapshotBusy, setEvPortsSnapshotBusy] = useState(false);
  /** 24 clear-sky weights from server (plant GPS); improves lost-solar kWh after SoC ~100%. */
  const [clearSkyWeights, setClearSkyWeights] = useState(null);
  const tradeDayLineInputRef = useRef(null);
  const tradeDayGridInputRef = useRef(null);
  const tradeDayPvInputRef = useRef(null);

  const onGridBarsToggle = useCallback((e) => {
    const open = e.currentTarget.open;
    setGridBarsOpen(open);
    writeDamEnergySectionOpen(DAM_GRID_BARS_OPEN_KEY, open);
  }, []);

  const onPvLoadBarsToggle = useCallback((e) => {
    const open = e.currentTarget.open;
    setPvLoadBarsOpen(open);
    writeDamEnergySectionOpen(DAM_PV_LOAD_BARS_OPEN_KEY, open);
  }, []);

  const effectiveInverterSn = (
    (inverterSnProp && String(inverterSnProp).trim()) ||
    (variant === "fullpage" ? urlInverterOnce : "")
  ).trim();
  const effectiveHuaweiStation =
    (huaweiStationCodeProp && String(huaweiStationCodeProp).trim()) || "";
  const effectiveUbetterDevice =
    (ubetterDeviceSnProp && String(ubetterDeviceSnProp).trim()) || "";
  const effectiveGridlabDevice =
    (gridlabDeviceIdProp && String(gridlabDeviceIdProp).trim()) || "";
  const effectivePlantId = (plantIdProp && String(plantIdProp).trim()) || "";
  const hasPlantEvSeries = Boolean(
    effectivePlantId && socPayload?.ok && Array.isArray(socPayload.hourlyEvKwh),
  );
  const pvBarsVisible = pvLoadSeriesVisible.pv;
  const loadBarsVisible = pvLoadSeriesVisible.load;
  const evBarsVisible = hasPlantEvSeries && pvLoadSeriesVisible.ev;
  const effectiveEvPortsAcdc =
    evPortsAcdcProp === "dc" ||
    evPortsAcdcProp === "ac" ||
    evPortsAcdcProp === "bb"
      ? evPortsAcdcProp
      : "";
  const deyeNoExportMode =
    Boolean(effectiveInverterSn) &&
    DEYE_NO_EXPORT_DEVICE_SNS.has(effectiveInverterSn);
  const emulatorMode = Boolean(emulatorAskoe?.days?.length);
  const emulatorDayByIso = useMemo(() => {
    const map = new Map();
    if (!emulatorMode) return map;
    for (const day of emulatorAskoe.days) {
      const iso = String(day?.date || "").trim();
      // Keep the first block when a DTEK file repeats calendar labels.
      if (iso && !map.has(iso)) map.set(iso, day);
    }
    return map;
  }, [emulatorMode, emulatorAskoe]);
  const emulatorDateList = useMemo(
    () => [...emulatorDayByIso.keys()].sort(),
    [emulatorDayByIso],
  );
  // Workbook-order first day (first sheet × first column), not chronological min.
  const emulatorOpenDate = useMemo(() => {
    if (!emulatorMode || !emulatorDateList.length) return null;
    const fromFile = String(emulatorAskoe?.firstDate || "").trim();
    if (fromFile && emulatorDayByIso.has(fromFile)) return fromFile;
    return emulatorDateList[0];
  }, [emulatorMode, emulatorAskoe, emulatorDateList, emulatorDayByIso]);
  const emulatorFileKey = useMemo(() => {
    if (!emulatorMode || !emulatorOpenDate) return "";
    return [
      emulatorAskoe?.fileName || "",
      emulatorAskoe?.serial || "",
      emulatorOpenDate,
      emulatorDateList[emulatorDateList.length - 1] || "",
      String(emulatorDateList.length),
    ].join("|");
  }, [emulatorMode, emulatorAskoe, emulatorOpenDate, emulatorDateList]);

  useEffect(() => {
    if (!emulatorMode || !emulatorOpenDate) return;
    // Always open the file's first sheet day (e.g. 01.11.2025), ignore URL date.
    setTradeDay(emulatorOpenDate);
  }, [emulatorMode, emulatorFileKey, emulatorOpenDate]);

  useEffect(() => {
    if (!emulatorMode) return;
    setDamMarket("oree");
    setDamSeriesVisible((v) => ({
      ...v,
      primary: true,
      soc: false,
      socIdeal: true,
      hz: false,
    }));
  }, [emulatorMode]);

  const showEnergyBars = Boolean(
    emulatorMode ||
    effectiveInverterSn ||
    effectiveHuaweiStation ||
    effectiveEvPortsAcdc ||
    effectiveUbetterDevice ||
    effectiveGridlabDevice ||
    effectivePlantId,
  );
  const showPvLoadBars = Boolean(
    emulatorMode ||
    effectiveInverterSn ||
    effectiveHuaweiStation ||
    effectiveUbetterDevice ||
    effectiveGridlabDevice ||
    effectivePlantId,
  );
  const showDeyeExtras = Boolean(
    emulatorMode ||
    ((effectiveInverterSn ||
      effectiveUbetterDevice ||
      effectiveGridlabDevice ||
      effectivePlantId) &&
      !effectiveHuaweiStation),
  );

  const commandMarkerLabels = useMemo(
    () => ({
      schedule: t("ubetterSlotsLabel"),
      charge: t("ubetterChargePower"),
      discharge: t("ubetterDischargePower"),
      idle: t("ubetterSlotIdle"),
      unit: t("powerLimitUnit"),
    }),
    [t],
  );

  useEffect(() => {
    setCommandEvents([]);
    setCommandDotTip(null);
  }, [effectiveUbetterDevice, effectiveInverterSn]);

  useEffect(() => {
    const ubetterSn = effectiveUbetterDevice;
    const deyeSn = ubetterSn ? "" : effectiveInverterSn;
    if (!ubetterSn && !deyeSn) return undefined;
    let cancelled = false;
    const load = async () => {
      const path = ubetterSn
        ? `/api/ubetter/events?${new URLSearchParams({
            sn: ubetterSn,
            hours: "720",
            kind: "command",
          })}`
        : `/api/deye/alerts?${new URLSearchParams({
            deviceSn: deyeSn,
            hours: "720",
            kind: "command",
          })}`;
      try {
        const r = await fetch(apiUrl(path), { cache: "no-store" });
        const data = await r.json().catch(() => ({}));
        if (cancelled || !r.ok || data?.ok === false) return;
        setCommandEvents(Array.isArray(data.items) ? data.items : []);
      } catch {
        /* keep the dots already on the axis */
      }
    };
    void load();
    const id = setInterval(() => void load(), 20_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [effectiveUbetterDevice, effectiveInverterSn, commandEventsReload]);

  const commandMarkers = useMemo(
    () =>
      commandMarkersForTradeDay(commandEvents, tradeDay, commandMarkerLabels),
    [commandEvents, tradeDay, commandMarkerLabels],
  );

  useEffect(() => {
    setCommandDotTip((tip) =>
      tip && !commandMarkers.some((marker) => marker.id === tip.id)
        ? null
        : tip,
    );
  }, [commandMarkers]);

  const damChartMobile = useDamChartMobileLayout();
  const { tipCompact: damTipCompact, bindHoldHandlers: damTipHold } =
    useDamChartTooltipHold();

  const h = chartHeight ?? (variant === "embedded" ? 300 : 420);
  const gridBarH = 148;

  const bcp47 = getBcp47Locale();
  const fmt1 = useMemo(
    () =>
      new Intl.NumberFormat(bcp47, {
        minimumFractionDigits: 0,
        maximumFractionDigits: 1,
      }),
    [bcp47],
  );

  const fmtDamTooltip = useMemo(
    () =>
      new Intl.NumberFormat(bcp47, {
        minimumFractionDigits: 3,
        maximumFractionDigits: 3,
      }),
    [bcp47],
  );

  const fmtGridKwTick = useMemo(
    () =>
      new Intl.NumberFormat(bcp47, {
        minimumFractionDigits: 0,
        maximumFractionDigits: 2,
      }),
    [bcp47],
  );

  const fmtKwhTick = useMemo(
    () =>
      new Intl.NumberFormat(bcp47, {
        minimumFractionDigits: 0,
        maximumFractionDigits: 2,
      }),
    [bcp47],
  );

  const fmtHz = useMemo(
    () =>
      new Intl.NumberFormat(bcp47, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }),
    [bcp47],
  );

  const fmtUah = useMemo(
    () =>
      new Intl.NumberFormat(bcp47, {
        minimumFractionDigits: 3,
        maximumFractionDigits: 3,
      }),
    [bcp47],
  );

  const fmtEur = useMemo(
    () =>
      new Intl.NumberFormat(bcp47, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }),
    [bcp47],
  );

  /** Spanish UI shows DAM in EUR (OREE converted via NBU; ENTSO-E overlays stay native EUR). */
  const preferEurDisplay = locale === "es";
  const damAxisIsEur = damMarket === "entsoe" || preferEurDisplay;
  const scaleOverlaysToUah =
    damMarket === "oree" && !preferEurDisplay && eurUahRate > 0;
  const damUnitLabel = damAxisIsEur
    ? t("damTooltipDamUnitEur")
    : t("damTooltipDamUnit");

  const damLineSeriesName = useMemo(
    () =>
      damMarket === "oree"
        ? t("damSeriesDamUa")
        : t("damSeriesDamEntsoe", { zone: entsoeZone }),
    [damMarket, entsoeZone, t],
  );

  const damEntsoeOverlaySeriesNameEs = useMemo(
    () => t("damSeriesDamEntsoe", { zone: "ES" }),
    [t],
  );
  const damEntsoeOverlaySeriesNamePl = useMemo(
    () => t("damSeriesDamEntsoe", { zone: "PL" }),
    [t],
  );
  const damEntsoeOverlaySeriesNameUaEntsoe = useMemo(
    () => t("damSeriesDamUaEntsoe"),
    [t],
  );

  const showEntsoeOverlayAxis = useMemo(() => {
    if (damMarket !== "oree") return false;
    return ENTSOE_OREE_OVERLAY_ZONES.some((z) => {
      const p = entsoeOverlayByZone[z];
      return p && p.entsoeConfigured !== false;
    });
  }, [damMarket, entsoeOverlayByZone]);

  const showEntsoeEurAxis = useMemo(
    () =>
      showEntsoeOverlayAxis &&
      (damSeriesVisible.es ||
        damSeriesVisible.pl ||
        damSeriesVisible.uaEntsoe) &&
      !scaleOverlaysToUah &&
      !preferEurDisplay,
    [
      showEntsoeOverlayAxis,
      damSeriesVisible.es,
      damSeriesVisible.pl,
      damSeriesVisible.uaEntsoe,
      scaleOverlaysToUah,
      preferEurDisplay,
    ],
  );

  const overlayUsesDamAxis = useMemo(
    () =>
      showEntsoeOverlayAxis &&
      (damSeriesVisible.es ||
        damSeriesVisible.pl ||
        damSeriesVisible.uaEntsoe) &&
      (scaleOverlaysToUah || preferEurDisplay),
    [
      showEntsoeOverlayAxis,
      damSeriesVisible.es,
      damSeriesVisible.pl,
      damSeriesVisible.uaEntsoe,
      scaleOverlaysToUah,
      preferEurDisplay,
    ],
  );

  const showDamPriceAxis = damSeriesVisible.primary || overlayUsesDamAxis;

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const r = await fetch(
          apiUrl(`/api/fx/eur-uah?date=${encodeURIComponent(tradeDay)}`),
          {
            cache: "no-store",
          },
        );
        const d = await r.json();
        if (cancelled) return;
        if (d?.ok && d.rate != null && Number.isFinite(Number(d.rate))) {
          setEurUahRate(Number(d.rate));
          setEurUahRateLabel(d.exchangedate || d.nbu_query_date || tradeDay);
        }
      } catch {
        /* keep previous EUR/UAH while the next date is loading or if fetch fails */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [tradeDay]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const r = await fetch(apiUrl("/api/power-flow/reference-lcoe"), {
          cache: "no-store",
        });
        const d = await r.json();
        if (cancelled) return;
        const b = Number(d?.batteryAmortizedUahPerKwh);
        setBatteryLcoeUahPerKwh(d?.ok && Number.isFinite(b) && b > 0 ? b : 0);
      } catch {
        if (!cancelled) setBatteryLcoeUahPerKwh(0);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (damMarket !== "oree") {
      setDamSeriesVisible((v) => ({
        ...v,
        es: false,
        pl: false,
        uaEntsoe: false,
      }));
    }
  }, [damMarket]);

  const maxTradeDay =
    damMarket === "entsoe" ? maxTradeDayBrusselsIso() : maxTradeDayKyivIso();
  /** Calendar “today” for the active market zone — used only to disable the redundant Today jump. */
  const calendarTodayIso = tradeCalendarTodayIso(damMarket);

  useEffect(() => {
    if (tradeDay > maxTradeDay) setTradeDay(maxTradeDay);
  }, [tradeDay, maxTradeDay]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const q = new URLSearchParams({ market: damMarket });
      if (damMarket === "entsoe") q.set("zone", entsoeZone);
      try {
        const r = await fetch(apiUrl(`/api/dam/xlsx-years?${q}`), {
          cache: "no-store",
        });
        const d = await r.json();
        if (cancelled) return;
        const years = Array.isArray(d?.years)
          ? d.years
              .map((n) => Number(n))
              .filter((n) => Number.isInteger(n) && n >= 2000 && n <= 2100)
          : [];
        setDamXlsxYears(years);
      } catch {
        if (!cancelled) setDamXlsxYears([]);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [damMarket, entsoeZone]);

  useEffect(() => {
    if (!Array.isArray(damXlsxYears) || damXlsxYears.length === 0) return;
    if (!damXlsxYears.includes(damXlsxYear)) {
      setDamXlsxYear(damXlsxYears[damXlsxYears.length - 1]);
    }
  }, [damXlsxYears, damXlsxYear]);

  useEffect(() => {
    const fromUrl = takeDamXlsxPaymentIdFromUrl();
    const stored = readDamXlsxPaidId();
    const paymentId = fromUrl || stored;
    if (!paymentId) return undefined;

    let cancelled = false;
    let attempts = 0;

    const markPaid = () => {
      writeDamXlsxPaidId(paymentId);
      setDamXlsxPaymentId(paymentId);
    };

    const downloadAfterPay = async () => {
      const draft = readDamXlsxDraft();
      clearDamXlsxDraft();
      setDamXlsxBusy(true);
      setDamXlsxError("");
      try {
        await fetchPaidDamXlsxFile(paymentId, {
          year: draft?.year,
          market: draft?.market,
          zone: draft?.zone,
        });
      } catch (e) {
        if (!cancelled)
          setDamXlsxError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled) setDamXlsxBusy(false);
      }
    };

    const poll = async () => {
      attempts += 1;
      try {
        const r = await fetch(
          apiUrl(`/api/dam/xlsx-payments/${encodeURIComponent(paymentId)}`),
          {
            cache: "no-store",
          },
        );
        let data = null;
        if (r.status === 404) {
          const draft = readDamXlsxDraft();
          if (fromUrl && draft?.invoiceId) {
            const fallback = await fetch(
              apiUrl("/api/dam/xlsx-invoice-status"),
              {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  invoice_id: draft.invoiceId,
                  payment_id: paymentId,
                }),
              },
            );
            if (!fallback.ok) throw new Error(`status ${fallback.status}`);
            data = await fallback.json();
          } else {
            writeDamXlsxPaidId("");
            if (!cancelled) setDamXlsxPaymentId("");
            if (!cancelled) setDamXlsxBusy(false);
            return;
          }
        } else if (!r.ok) {
          throw new Error(`status ${r.status}`);
        } else {
          data = await r.json();
        }
        if (cancelled) return;
        const status = String(data.status || "").toUpperCase();
        if (status === "SUCCESS") {
          markPaid();
          if (fromUrl) await downloadAfterPay();
          else if (!cancelled) setDamXlsxBusy(false);
          return;
        }
        if (["FAILURE", "EXPIRED", "REVERSED"].includes(status)) {
          writeDamXlsxPaidId("");
          setDamXlsxPaymentId("");
          setDamXlsxBusy(false);
          setDamXlsxError(t("damDownloadPricesPayFailed"));
          return;
        }
      } catch {
        if (cancelled) return;
        if (!fromUrl) {
          writeDamXlsxPaidId("");
          setDamXlsxPaymentId("");
          setDamXlsxBusy(false);
          return;
        }
        if (attempts >= 8) {
          setDamXlsxBusy(false);
          setDamXlsxError(t("damDownloadPricesPayFailed"));
          return;
        }
      }
      if (!cancelled && fromUrl && attempts < 12) {
        window.setTimeout(poll, 2000);
      } else if (!cancelled && fromUrl) {
        setDamXlsxBusy(false);
        setDamXlsxError(t("damDownloadPricesPayProcessing"));
      }
    };

    if (fromUrl) {
      setDamXlsxBusy(true);
      setDamXlsxError("");
    }
    poll();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- return from Monobank once on mount
  }, []);

  useEffect(() => {
    replaceUrlDamChartState(tradeDay, damMarket, entsoeZone, {
      primary: damSeriesVisible.primary,
      es: damSeriesVisible.es,
      pl: damSeriesVisible.pl,
      uaEntsoe: damSeriesVisible.uaEntsoe,
      soc: damSeriesVisible.soc,
      socIdeal: damSeriesVisible.socIdeal,
      hz: damSeriesVisible.hz,
    });
  }, [
    tradeDay,
    damMarket,
    entsoeZone,
    damSeriesVisible.primary,
    damSeriesVisible.es,
    damSeriesVisible.pl,
    damSeriesVisible.uaEntsoe,
    damSeriesVisible.soc,
    damSeriesVisible.socIdeal,
    damSeriesVisible.hz,
  ]);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const q = new URLSearchParams({ date: tradeDay });
      if (damMarket === "entsoe") {
        q.set("zone", entsoeZone);
        const r = await fetch(apiUrl(`/api/dam/entsoe/chart-day?${q}`), {
          cache: "no-store",
        });
        if (!r.ok) throw new Error((await r.text()) || r.statusText);
        const data = await r.json();
        setPayload(data);
        return;
      }
      // Primary OREE chart first so "Завантаження…" ends before ENTSO overlays
      // (lazy ENTSO-E sync for ES/PL/UA can take seconds and used to block the line).
      const qOree = new URLSearchParams({ date: tradeDay });
      const rOree = await fetch(apiUrl(`/api/dam/chart-day?${qOree}`), {
        cache: "no-store",
      });
      if (!rOree.ok) throw new Error((await rOree.text()) || rOree.statusText);
      const oreeData = await rOree.json();
      setPayload(oreeData);
      setLoading(false);

      const qBatch = new URLSearchParams({
        date: tradeDay,
        zones: ENTSOE_OREE_OVERLAY_ZONES.join(","),
      });
      let byZone = {};
      const rBatch = await fetch(
        apiUrl(`/api/dam/entsoe/chart-day-zones?${qBatch}`),
        { cache: "no-store" },
      );
      if (rBatch.ok) {
        const batch = await rBatch.json();
        if (batch?.ok && batch.zones) {
          for (const z of ENTSOE_OREE_OVERLAY_ZONES) {
            const zd = batch.zones[z];
            if (zd) {
              byZone[z] = {
                ok: true,
                entsoeConfigured: batch.entsoeConfigured,
                hourlyPriceDamEurPerKwh: zd.hourlyPriceDamEurPerKwh,
              };
            }
          }
        }
      }
      if (Object.keys(byZone).length === 0) {
        const qEnt = (z) => new URLSearchParams({ date: tradeDay, zone: z });
        const rEnts = await Promise.all(
          ENTSOE_OREE_OVERLAY_ZONES.map((z) =>
            fetch(apiUrl(`/api/dam/entsoe/chart-day?${qEnt(z)}`), {
              cache: "no-store",
            }),
          ),
        );
        for (let i = 0; i < ENTSOE_OREE_OVERLAY_ZONES.length; i++) {
          const z = ENTSOE_OREE_OVERLAY_ZONES[i];
          if (rEnts[i].ok) {
            byZone[z] = await rEnts[i].json();
          }
        }
      }
      setEntsoeOverlayByZone(byZone);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [tradeDay, damMarket, entsoeZone]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (
      emulatorMode ||
      effectiveHuaweiStation ||
      (!effectiveInverterSn &&
        !effectiveUbetterDevice &&
        !effectiveGridlabDevice &&
        !effectivePlantId)
    ) {
      setSocPayload(null);
      setSocError("");
      setSocLoading(false);
      return undefined;
    }
    let cancelled = false;
    const loadSoc = async (initial) => {
      if (initial) {
        setSocLoading(true);
        setSocError("");
      }
      try {
        let path;
        let q;
        if (effectivePlantId) {
          path = `/api/plants/${encodeURIComponent(effectivePlantId)}/soc-history-day`;
          q = new URLSearchParams({ date: tradeDay });
        } else if (effectiveGridlabDevice) {
          path = "/api/gridlab/soc-history-day";
          q = new URLSearchParams({
            deviceId: effectiveGridlabDevice,
            date: tradeDay,
          });
        } else if (effectiveUbetterDevice) {
          path = "/api/ubetter/soc-history-day";
          q = new URLSearchParams({
            sn: effectiveUbetterDevice,
            date: tradeDay,
          });
        } else {
          path = "/api/deye/soc-history-day";
          q = new URLSearchParams({
            deviceSn: effectiveInverterSn,
            date: tradeDay,
          });
        }
        const r = await fetch(apiUrl(`${path}?${q}`), { cache: "no-store" });
        if (!r.ok) throw new Error((await r.text()) || r.statusText);
        const data = await r.json();
        if (cancelled) return;
        setSocPayload(data);
        if (
          effectivePlantId &&
          data?.capacityKwh != null &&
          Number.isFinite(Number(data.capacityKwh))
        ) {
          setBatteryCapacityKwh(Number(data.capacityKwh));
        }
      } catch (e) {
        if (!cancelled && initial)
          setSocError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled && initial) setSocLoading(false);
      }
    };
    loadSoc(true);
    const pollId = setInterval(() => {
      loadSoc(false);
    }, 60_000);
    const onBackfillDone = (ev) => {
      const sn = String(ev?.detail?.deviceSn || "").trim();
      const day = String(ev?.detail?.date || "").trim();
      if (sn && effectiveInverterSn && sn !== effectiveInverterSn) return;
      if (day && day !== tradeDay) return;
      loadSoc(false);
    };
    window.addEventListener("deye-energy-backfill-done", onBackfillDone);
    return () => {
      cancelled = true;
      clearInterval(pollId);
      window.removeEventListener("deye-energy-backfill-done", onBackfillDone);
    };
  }, [
    tradeDay,
    effectiveInverterSn,
    effectiveUbetterDevice,
    effectiveGridlabDevice,
    effectivePlantId,
    effectiveHuaweiStation,
    emulatorMode,
  ]);

  // Ideal arbitrage: capacity, charge/discharge limits, and D−1 load/PV (Deye or plant).
  useEffect(() => {
    if (
      emulatorMode ||
      effectiveHuaweiStation ||
      effectiveUbetterDevice ||
      effectiveGridlabDevice ||
      (!effectiveInverterSn && !effectivePlantId)
    ) {
      setPrevDaySocPayload(null);
      setBatteryCapacityKwh(null);
      setBatteryPowerLimitsKw(null);
      return undefined;
    }
    let cancelled = false;
    const prevDay = addCalendarDays(tradeDay, -1);
    (async () => {
      try {
        if (effectivePlantId) {
          const prevRes = await fetch(
            apiUrl(
              `/api/plants/${encodeURIComponent(effectivePlantId)}/soc-history-day?${new URLSearchParams(
                { date: prevDay },
              )}`,
            ),
            { cache: "no-store" },
          );
          const prevJson = await prevRes.json().catch(() => ({}));
          if (cancelled) return;
          const capFromPrev =
            prevJson?.capacityKwh != null &&
            Number.isFinite(Number(prevJson.capacityKwh))
              ? Number(prevJson.capacityKwh)
              : null;
          setBatteryCapacityKwh(capFromPrev);
          setBatteryPowerLimitsKw(null);
          setPrevDaySocPayload(prevJson?.ok ? prevJson : null);
          return;
        }
        const [capRes, limRes, prevRes] = await Promise.all([
          fetch(
            apiUrl(
              `/api/power-flow/device-battery-capacity?deviceSn=${encodeURIComponent(effectiveInverterSn)}`,
            ),
            { cache: "no-store" },
          ),
          fetch(
            apiUrl(
              `/api/deye/power-limits?deviceSn=${encodeURIComponent(effectiveInverterSn)}`,
            ),
            {
              cache: "no-store",
            },
          ),
          fetch(
            apiUrl(
              `/api/deye/soc-history-day?${new URLSearchParams({
                deviceSn: effectiveInverterSn,
                date: prevDay,
              })}`,
            ),
            { cache: "no-store" },
          ),
        ]);
        const [capJson, limJson, prevJson] = await Promise.all([
          capRes.json().catch(() => ({})),
          limRes.json().catch(() => ({})),
          prevRes.json().catch(() => ({})),
        ]);
        if (cancelled) return;
        const cap =
          capJson?.ok &&
          capJson.capacityKwh != null &&
          Number.isFinite(Number(capJson.capacityKwh))
            ? Number(capJson.capacityKwh)
            : null;
        setBatteryCapacityKwh(cap);
        if (limJson?.ok) {
          const chargeW =
            limJson.maxChargePowerW != null &&
            Number.isFinite(Number(limJson.maxChargePowerW))
              ? Number(limJson.maxChargePowerW)
              : limJson.ratedPowerW != null &&
                  Number.isFinite(Number(limJson.ratedPowerW))
                ? Number(limJson.ratedPowerW)
                : null;
          const dischargeW =
            limJson.maxDischargePowerW != null &&
            Number.isFinite(Number(limJson.maxDischargePowerW))
              ? Number(limJson.maxDischargePowerW)
              : limJson.ratedPowerW != null &&
                  Number.isFinite(Number(limJson.ratedPowerW))
                ? Number(limJson.ratedPowerW)
                : null;
          setBatteryPowerLimitsKw({
            maxChargeKw: chargeW != null ? chargeW / 1000 : null,
            maxDischargeKw: dischargeW != null ? dischargeW / 1000 : null,
          });
        } else {
          setBatteryPowerLimitsKw(null);
        }
        setPrevDaySocPayload(prevJson?.ok ? prevJson : null);
      } catch {
        if (!cancelled) {
          setBatteryCapacityKwh(null);
          setBatteryPowerLimitsKw(null);
          setPrevDaySocPayload(null);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [
    tradeDay,
    effectiveInverterSn,
    effectivePlantId,
    effectiveHuaweiStation,
    effectiveUbetterDevice,
    effectiveGridlabDevice,
    emulatorMode,
  ]);

  useEffect(() => {
    if (!effectiveInverterSn || effectiveHuaweiStation) {
      setClearSkyWeights(null);
      return undefined;
    }
    let cancelled = false;
    (async () => {
      try {
        const q = new URLSearchParams({
          deviceSn: effectiveInverterSn,
          date: tradeDay,
        });
        const r = await fetch(apiUrl(`/api/deye/clear-sky-hourly-shape?${q}`), {
          cache: "no-store",
        });
        const j = await r.json().catch(() => ({}));
        if (cancelled) return;
        if (
          j?.ok &&
          Array.isArray(j.hourlyWeights) &&
          j.hourlyWeights.length === 24
        ) {
          setClearSkyWeights(
            j.hourlyWeights.map((x) =>
              Number.isFinite(Number(x)) ? Number(x) : 0,
            ),
          );
        }
      } catch {
        /* keep previous value on transient fetch errors */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [tradeDay, effectiveInverterSn, effectiveHuaweiStation]);

  useEffect(() => {
    if (
      effectiveHuaweiStation ||
      (!effectiveInverterSn && !effectiveUbetterDevice)
    ) {
      setLiveGridPowerW(null);
      setLiveOffGrid(null);
      setLiveLoadPowerW(null);
      setLivePvPowerW(null);
      setLiveBatteryPowerW(null);
      return undefined;
    }
    if (effectiveUbetterDevice) {
      let cancelled = false;
      const loadLive = async () => {
        try {
          const r = await fetch(
            apiUrl(
              `/api/ubetter/power-flow?sn=${encodeURIComponent(effectiveUbetterDevice)}`,
            ),
            { cache: "no-store" },
          );
          const d = await r.json();
          if (cancelled) return;
          if (!d?.ok || d?.configured === false) {
            setLiveOffGrid(null);
            return;
          }
          setLiveOffGrid(
            d.offGrid === true ? true : d.offGrid === false ? false : null,
          );
        } catch {
          if (!cancelled) setLiveOffGrid(null);
        }
      };
      setLiveGridPowerW(null);
      setLiveLoadPowerW(null);
      setLivePvPowerW(null);
      setLiveBatteryPowerW(null);
      loadLive();
      const id = setInterval(loadLive, 25_000);
      return () => {
        cancelled = true;
        clearInterval(id);
      };
    }
    let cancelled = false;
    const loadLive = async () => {
      try {
        const r = await fetch(
          apiUrl(
            `/api/deye/ess-power?deviceSn=${encodeURIComponent(effectiveInverterSn)}`,
          ),
          {
            cache: "no-store",
          },
        );
        const d = await r.json();
        if (cancelled || !d?.ok || d?.configured === false) {
          if (!cancelled) {
            setLiveGridPowerW(null);
            setLiveOffGrid(null);
            setLiveLoadPowerW(null);
            setLivePvPowerW(null);
            setLiveBatteryPowerW(null);
          }
          return;
        }
        const g = d.gridPowerW;
        const l = d.loadPowerW;
        const pv = d.pvPowerW;
        const bat = d.batteryPowerW;
        if (!cancelled) {
          setLiveGridPowerW(
            g != null && Number.isFinite(Number(g)) ? Number(g) : null,
          );
          setLiveOffGrid(
            d.offGrid === true ? true : d.offGrid === false ? false : null,
          );
          setLiveLoadPowerW(
            l != null && Number.isFinite(Number(l)) ? Number(l) : null,
          );
          setLivePvPowerW(
            pv != null && Number.isFinite(Number(pv)) ? Number(pv) : null,
          );
          setLiveBatteryPowerW(
            bat != null && Number.isFinite(Number(bat)) ? Number(bat) : null,
          );
        }
      } catch {
        if (!cancelled) {
          setLiveGridPowerW(null);
          setLiveOffGrid(null);
          setLiveLoadPowerW(null);
          setLivePvPowerW(null);
          setLiveBatteryPowerW(null);
        }
      }
    };
    loadLive();
    const id = setInterval(loadLive, 25_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [effectiveInverterSn, effectiveHuaweiStation, effectiveUbetterDevice]);

  useEffect(() => {
    if (!effectiveHuaweiStation) {
      setHuaweiHourly(null);
      return undefined;
    }
    let cancelled = false;
    const load = async () => {
      try {
        const q = new URLSearchParams({
          stationCodes: effectiveHuaweiStation,
          date: tradeDay,
        });
        const r = await fetch(apiUrl(`/api/huawei/station-hourly?${q}`), {
          cache: "no-store",
        });
        const j = await r.json().catch(() => ({}));
        if (!cancelled) setHuaweiHourly(j);
      } catch {
        if (!cancelled) setHuaweiHourly(null);
      }
    };
    void load();
    const id = setInterval(load, 60_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [effectiveHuaweiStation, tradeDay]);

  useEffect(() => {
    if (!effectiveEvPortsAcdc) {
      setEvPortsHourly(null);
      return undefined;
    }
    let cancelled = false;
    const load = async () => {
      try {
        const q = new URLSearchParams({
          acdc: effectiveEvPortsAcdc,
          date: tradeDay,
        });
        const r = await fetch(apiUrl(`/api/b2b/ev-ports-hourly?${q}`), {
          cache: "no-store",
        });
        const j = await r.json().catch(() => ({}));
        if (!cancelled) setEvPortsHourly(j);
      } catch {
        if (!cancelled) setEvPortsHourly(null);
      }
    };
    void load();
    const id = setInterval(load, 60_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [effectiveEvPortsAcdc, tradeDay]);

  const runHuaweiPowerSnapshot = useCallback(async () => {
    if (!effectiveHuaweiStation) return;
    setHuaweiSnapshotBusy(true);
    try {
      const r = await fetch(apiUrl("/api/huawei/power-snapshot"), {
        method: "POST",
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      const j = await r.json().catch(() => ({}));
      if (j?.ok) {
        const q = new URLSearchParams({
          stationCodes: effectiveHuaweiStation,
          date: tradeDay,
        });
        const r2 = await fetch(apiUrl(`/api/huawei/station-hourly?${q}`), {
          cache: "no-store",
        });
        const j2 = await r2.json().catch(() => ({}));
        setHuaweiHourly(j2);
      }
    } catch {
      /* keep previous hourly state */
    } finally {
      setHuaweiSnapshotBusy(false);
    }
  }, [effectiveHuaweiStation, tradeDay]);

  const runEvPortsPowerSnapshot = useCallback(async () => {
    if (!effectiveEvPortsAcdc) return;
    setEvPortsSnapshotBusy(true);
    try {
      const r = await fetch(apiUrl("/api/b2b/ev-ports-power-snapshot"), {
        method: "POST",
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      const j = await r.json().catch(() => ({}));
      if (j?.ok) {
        const q = new URLSearchParams({
          acdc: effectiveEvPortsAcdc,
          date: tradeDay,
        });
        const r2 = await fetch(apiUrl(`/api/b2b/ev-ports-hourly?${q}`), {
          cache: "no-store",
        });
        const j2 = await r2.json().catch(() => ({}));
        setEvPortsHourly(j2);
      }
    } catch {
      /* keep previous hourly state */
    } finally {
      setEvPortsSnapshotBusy(false);
    }
  }, [effectiveEvPortsAcdc, tradeDay]);

  const rows = useMemo(() => {
    const damArr = getHourlyDamPerKwhFromPayload(payload);
    if (!payload?.ok || !Array.isArray(damArr)) return [];
    // Ignore DAM/ENTSO-E series from a previous trade day while the new day loads.
    const pricesAreForTradeDay = String(payload?.date || "") === tradeDay;
    const dam = pricesAreForTradeDay ? damArr : damArr.map(() => null);
    const esPayload =
      pricesAreForTradeDay && damMarket === "oree"
        ? entsoeOverlayByZone.ES
        : null;
    const plPayload =
      pricesAreForTradeDay && damMarket === "oree"
        ? entsoeOverlayByZone.PL
        : null;
    const uaEntsoPayload =
      pricesAreForTradeDay && damMarket === "oree"
        ? entsoeOverlayByZone.UA_ENTSO
        : null;
    const entsoeEsEurArr =
      esPayload?.ok && Array.isArray(esPayload.hourlyPriceDamEurPerKwh)
        ? esPayload.hourlyPriceDamEurPerKwh
        : null;
    const entsoePlEurArr =
      plPayload?.ok && Array.isArray(plPayload.hourlyPriceDamEurPerKwh)
        ? plPayload.hourlyPriceDamEurPerKwh
        : null;
    const entsoeUaEntsoeEurArr =
      uaEntsoPayload?.ok &&
      Array.isArray(uaEntsoPayload.hourlyPriceDamEurPerKwh)
        ? uaEntsoPayload.hourlyPriceDamEurPerKwh
        : null;
    const fx = eurUahRate;
    const socArr =
      socPayload?.ok &&
      socPayload?.configured &&
      Array.isArray(socPayload.hourlySocPercent)
        ? socPayload.hourlySocPercent
        : null;
    const gridArr =
      socPayload?.ok &&
      socPayload?.configured &&
      Array.isArray(socPayload.hourlyGridPowerW)
        ? socPayload.hourlyGridPowerW
        : null;
    const freqArr =
      socPayload?.ok &&
      socPayload?.configured &&
      Array.isArray(socPayload.hourlyGridFrequencyHz)
        ? socPayload.hourlyGridFrequencyHz
        : null;
    const offGridArr =
      socPayload?.ok &&
      socPayload?.configured &&
      Array.isArray(socPayload.hourlyOffGrid)
        ? socPayload.hourlyOffGrid
        : null;
    const pvKwhArr =
      socPayload?.ok &&
      socPayload?.configured &&
      Array.isArray(socPayload.hourlyPvKwh)
        ? socPayload.hourlyPvKwh
        : null;
    const loadKwhArr =
      socPayload?.ok &&
      socPayload?.configured &&
      Array.isArray(socPayload.hourlyLoadKwh)
        ? socPayload.hourlyLoadKwh
        : null;
    const evKwhArr =
      socPayload?.ok &&
      socPayload?.configured &&
      Array.isArray(socPayload.hourlyEvKwh)
        ? socPayload.hourlyEvKwh
        : null;
    const out = Array.from({ length: 24 }, (_, i) => {
      let socPercent = null;
      if (socArr && socArr[i] != null && Number.isFinite(Number(socArr[i]))) {
        socPercent = Number(socArr[i]);
      }
      let gridKw = null;
      if (
        gridArr &&
        gridArr[i] != null &&
        Number.isFinite(Number(gridArr[i]))
      ) {
        gridKw = Number(gridArr[i]) / 1000;
      }
      let gridFreqHz = null;
      if (
        freqArr &&
        freqArr[i] != null &&
        Number.isFinite(Number(freqArr[i]))
      ) {
        gridFreqHz = Number(freqArr[i]);
      }
      let pvKwh = null;
      if (
        pvKwhArr &&
        pvKwhArr[i] != null &&
        Number.isFinite(Number(pvKwhArr[i]))
      ) {
        pvKwh = Number(pvKwhArr[i]);
      }
      let consKwhNeg = null;
      if (
        loadKwhArr &&
        loadKwhArr[i] != null &&
        Number.isFinite(Number(loadKwhArr[i]))
      ) {
        consKwhNeg = -Math.abs(Number(loadKwhArr[i]));
      }
      let evKwh = null;
      let evKwhNeg = null;
      if (
        evKwhArr &&
        evKwhArr[i] != null &&
        Number.isFinite(Number(evKwhArr[i]))
      ) {
        evKwh = Math.abs(Number(evKwhArr[i]));
        evKwhNeg = -evKwh;
      }
      return {
        hour: i + 1,
        damPriceKwh:
          dam[i] != null && Number.isFinite(Number(dam[i]))
            ? Number(dam[i])
            : null,
        damPriceEurKwh:
          damMarket === "entsoe" &&
          dam[i] != null &&
          Number.isFinite(Number(dam[i]))
            ? Number(dam[i])
            : damMarket === "oree" &&
                fx != null &&
                fx > 0 &&
                dam[i] != null &&
                Number.isFinite(Number(dam[i]))
              ? Number(dam[i]) / fx
              : null,
        damEntsoeEsEurKwh:
          entsoeEsEurArr &&
          entsoeEsEurArr[i] != null &&
          Number.isFinite(Number(entsoeEsEurArr[i]))
            ? Number(entsoeEsEurArr[i])
            : null,
        damEntsoePlEurKwh:
          entsoePlEurArr &&
          entsoePlEurArr[i] != null &&
          Number.isFinite(Number(entsoePlEurArr[i]))
            ? Number(entsoePlEurArr[i])
            : null,
        damEntsoeEsUahKwh:
          fx != null &&
          fx > 0 &&
          entsoeEsEurArr &&
          entsoeEsEurArr[i] != null &&
          Number.isFinite(Number(entsoeEsEurArr[i]))
            ? Number(entsoeEsEurArr[i]) * fx
            : null,
        damEntsoePlUahKwh:
          fx != null &&
          fx > 0 &&
          entsoePlEurArr &&
          entsoePlEurArr[i] != null &&
          Number.isFinite(Number(entsoePlEurArr[i]))
            ? Number(entsoePlEurArr[i]) * fx
            : null,
        damEntsoeUaEntsoeEurKwh:
          entsoeUaEntsoeEurArr &&
          entsoeUaEntsoeEurArr[i] != null &&
          Number.isFinite(Number(entsoeUaEntsoeEurArr[i]))
            ? Number(entsoeUaEntsoeEurArr[i])
            : null,
        damEntsoeUaEntsoeUahKwh:
          fx != null &&
          fx > 0 &&
          entsoeUaEntsoeEurArr &&
          entsoeUaEntsoeEurArr[i] != null &&
          Number.isFinite(Number(entsoeUaEntsoeEurArr[i]))
            ? Number(entsoeUaEntsoeEurArr[i]) * fx
            : null,
        socPercent,
        gridKw,
        gridFreqHz,
        gridOffGrid: offGridArr?.[i] === true,
        gridKwLive: false,
        gridKwFromLoad: false,
        pvKwh,
        consKwhNeg,
        evKwh,
        evKwhNeg,
        pvLoadLive: false,
      };
    });

    if (emulatorMode) {
      const day = emulatorDayByIso.get(tradeDay);
      const hours = Array.isArray(day?.hourlyKwh) ? day.hourlyKwh : null;
      for (let i = 0; i < 24; i++) {
        const load =
          hours && hours[i] != null && Number.isFinite(Number(hours[i]))
            ? Math.abs(Number(hours[i]))
            : null;
        out[i] = {
          ...out[i],
          socPercent: null,
          gridFreqHz: null,
          gridOffGrid: false,
          // No PV in the ASKOE A+ file — gen/load chart shows load only.
          pvKwh: null,
          consKwhNeg: load != null ? -load : null,
          // Grid without BESS = site load (all import); ideal overlay can export.
          gridKw: load != null ? load : null,
          gridKwLive: false,
          gridKwFromLoad: true,
          pvLoadLive: false,
        };
      }
    }

    if (
      effectiveHuaweiStation &&
      huaweiHourly?.ok &&
      Array.isArray(huaweiHourly.hours)
    ) {
      const byHour = new Map(
        huaweiHourly.hours.map((h) => [Number(h.hour), h]),
      );
      for (let i = 0; i < 24; i++) {
        const hr = byHour.get(i + 1);
        if (!hr) continue;
        const slot = out[i];
        const gImp = hr.gridImportKwh;
        const gExp = hr.gridExportKwh;
        let gridKw = null;
        const hasImp =
          gImp != null && Number.isFinite(Number(gImp)) && Number(gImp) !== 0;
        const hasExp =
          gExp != null && Number.isFinite(Number(gExp)) && Number(gExp) !== 0;
        if (hasImp || hasExp) {
          gridKw = Number(gImp || 0) + Number(gExp || 0);
        }
        let pvKwh = null;
        if (
          hr.generationKwh != null &&
          Number.isFinite(Number(hr.generationKwh)) &&
          Number(hr.generationKwh) !== 0
        ) {
          pvKwh = Number(hr.generationKwh);
        }
        let consKwhNeg = null;
        if (
          hr.consumptionKwh != null &&
          Number.isFinite(Number(hr.consumptionKwh)) &&
          Number(hr.consumptionKwh) !== 0
        ) {
          consKwhNeg = Number(hr.consumptionKwh);
        }
        out[i] = {
          ...slot,
          gridKw,
          pvKwh,
          consKwhNeg,
          gridKwLive: false,
          gridKwFromLoad: false,
          pvLoadLive: false,
        };
      }
    }

    if (
      effectiveEvPortsAcdc &&
      evPortsHourly?.ok &&
      Array.isArray(evPortsHourly.hours)
    ) {
      const byHour = new Map(
        evPortsHourly.hours.map((h) => [Number(h.hour), h]),
      );
      for (let i = 0; i < 24; i++) {
        const hr = byHour.get(i + 1);
        if (!hr) continue;
        const gImp = hr.gridImportKwh;
        if (
          gImp == null ||
          !Number.isFinite(Number(gImp)) ||
          Number(gImp) === 0
        )
          continue;
        out[i] = {
          ...out[i],
          gridKw: Number(gImp),
          gridKwLive: false,
          gridKwFromLoad: false,
          pvLoadLive: false,
        };
      }
    }

    if (!effectiveHuaweiStation && !effectiveEvPortsAcdc) {
      const liveGridKw =
        liveGridPowerW != null && Number.isFinite(Number(liveGridPowerW))
          ? Number(liveGridPowerW) / 1000
          : null;
      const liveLoadKw =
        liveLoadPowerW != null && Number.isFinite(Number(liveLoadPowerW))
          ? Number(liveLoadPowerW) / 1000
          : null;
      const hi = kyivHourIndexNowForDate(tradeDay);
      if (hi != null) {
        const hasAnyGrid = out.some(
          (r) => r.gridKw != null && Number.isFinite(r.gridKw),
        );
        const slot = out[hi];
        const slotEmpty = slot.gridKw == null || !Number.isFinite(slot.gridKw);
        let fallbackKw = liveGridKw;
        let fallbackFromLoad = false;
        if (
          fallbackKw != null &&
          Math.abs(fallbackKw) < 0.2 &&
          liveLoadKw != null &&
          liveLoadKw > 0
        ) {
          fallbackKw = liveLoadKw;
          fallbackFromLoad = true;
        }
        if (fallbackKw != null && (slotEmpty || !hasAnyGrid)) {
          out[hi] = {
            ...slot,
            gridKw: fallbackKw,
            gridKwLive: true,
            gridKwFromLoad: fallbackFromLoad,
          };
        }
      }
      if (
        usesDeyeFlowBalance(effectiveInverterSn) &&
        hi != null &&
        liveLoadPowerW != null &&
        livePvPowerW != null &&
        liveBatteryPowerW != null &&
        Number.isFinite(Number(liveLoadPowerW)) &&
        Number.isFinite(Number(livePvPowerW)) &&
        Number.isFinite(Number(liveBatteryPowerW))
      ) {
        const balW =
          Number(liveLoadPowerW) -
          DEYE_FLOW_BALANCE_PV_FACTOR * Number(livePvPowerW) -
          Number(liveBatteryPowerW);
        const slot = out[hi];
        out[hi] = {
          ...slot,
          gridKw: balW / 1000,
          gridKwLive: true,
          gridKwFromLoad: false,
        };
      }
      if (hi != null && effectiveInverterSn) {
        const hasAnyPv = out.some(
          (r) => r.pvKwh != null && Number.isFinite(r.pvKwh),
        );
        const hasAnyLoad = out.some(
          (r) => r.consKwhNeg != null && Number.isFinite(r.consKwhNeg),
        );
        const slot = out[hi];
        let pvK = slot.pvKwh;
        let cNeg = slot.consKwhNeg;
        if (
          livePvPowerW != null &&
          Number.isFinite(Number(livePvPowerW)) &&
          (pvK == null || !hasAnyPv)
        ) {
          const raw = Number(livePvPowerW);
          const eff = usesDeyeFlowBalance(effectiveInverterSn)
            ? raw * DEYE_FLOW_BALANCE_PV_FACTOR
            : raw;
          pvK = eff / 1000;
        }
        if (
          liveLoadPowerW != null &&
          Number.isFinite(Number(liveLoadPowerW)) &&
          (cNeg == null || !hasAnyLoad)
        ) {
          cNeg = -Math.abs(Number(liveLoadPowerW)) / 1000;
        }
        if (pvK !== slot.pvKwh || cNeg !== slot.consKwhNeg) {
          out[hi] = {
            ...slot,
            pvKwh: pvK ?? slot.pvKwh,
            consKwhNeg: cNeg ?? slot.consKwhNeg,
            pvLoadLive: true,
          };
        }
      }
    }

    if (
      effectiveEvPortsAcdc &&
      !effectiveHuaweiStation &&
      !effectiveInverterSn
    ) {
      const hi = kyivHourIndexNowForDate(tradeDay);
      const liveKw =
        liveEvPortsPowerW != null && Number.isFinite(Number(liveEvPortsPowerW))
          ? Number(liveEvPortsPowerW) / 1000
          : null;
      if (hi != null && liveKw != null && liveKw > 0) {
        const hasAnyGrid = out.some(
          (r) => r.gridKw != null && Number.isFinite(r.gridKw),
        );
        const slot = out[hi];
        const slotEmpty = slot.gridKw == null || !Number.isFinite(slot.gridKw);
        if (slotEmpty || !hasAnyGrid) {
          out[hi] = {
            ...slot,
            gridKw: liveKw,
            gridKwLive: true,
            gridKwFromLoad: false,
          };
        }
      }
    }
    const liveSocHour = kyivHourIndexNowForDate(tradeDay);
    if (
      liveSocHour != null &&
      liveOffGrid === true &&
      out[liveSocHour] &&
      out[liveSocHour].gridKw != null &&
      Number.isFinite(out[liveSocHour].gridKw)
    ) {
      out[liveSocHour] = { ...out[liveSocHour], gridOffGrid: true };
    }
    if (
      liveSocHour != null &&
      liveSocPercent != null &&
      Number.isFinite(Number(liveSocPercent)) &&
      out[liveSocHour]
    ) {
      out[liveSocHour] = {
        ...out[liveSocHour],
        socPercent: Number(liveSocPercent),
      };
    }
    if (deyeNoExportMode) {
      return out.map((slot) =>
        slot.gridKw != null && Number.isFinite(slot.gridKw) && slot.gridKw < 0
          ? { ...slot, gridKw: 0 }
          : slot,
      );
    }
    return out;
  }, [
    payload,
    damMarket,
    entsoeOverlayByZone,
    socPayload,
    tradeDay,
    liveGridPowerW,
    liveLoadPowerW,
    livePvPowerW,
    liveBatteryPowerW,
    effectiveInverterSn,
    effectiveHuaweiStation,
    effectiveEvPortsAcdc,
    deyeNoExportMode,
    huaweiHourly,
    evPortsHourly,
    liveEvPortsPowerW,
    liveSocPercent,
    liveOffGrid,
    eurUahRate,
    emulatorMode,
    emulatorDayByIso,
  ]);

  const idealPlan = useMemo(() => {
    if (emulatorMode) return null;
    if (
      !effectiveInverterSn ||
      effectiveHuaweiStation ||
      effectiveUbetterDevice ||
      effectiveGridlabDevice
    ) {
      return null;
    }
    if (batteryCapacityKwh == null || !(batteryCapacityKwh > 0)) return null;
    const maxChargeKw = batteryPowerLimitsKw?.maxChargeKw;
    const maxDischargeKw = batteryPowerLimitsKw?.maxDischargeKw;
    if (!(maxChargeKw > 0) && !(maxDischargeKw > 0)) return null;
    if (batteryLcoeUahPerKwh == null) return null;
    if (!rows.length) return null;

    const useEur = damMarket === "entsoe" || preferEurDisplay;
    const batteryLcoePerKwh =
      batteryLcoeUahPerKwh > 0
        ? useEur && eurUahRate > 0
          ? batteryLcoeUahPerKwh / eurUahRate
          : useEur
            ? 0
            : batteryLcoeUahPerKwh
        : 0;
    const prices = rows.map((r) => {
      const v =
        useEur && damMarket === "oree" ? r.damPriceEurKwh : r.damPriceKwh;
      return v != null && Number.isFinite(Number(v)) ? Number(v) : null;
    });
    const prevLoad = prevDaySocPayload?.hourlyLoadKwh;
    const prevPv = prevDaySocPayload?.hourlyPvKwh;
    const loadKwh = rows.map((r, i) => {
      if (r.consKwhNeg != null && Number.isFinite(Number(r.consKwhNeg)))
        return Math.abs(Number(r.consKwhNeg));
      const y = prevLoad?.[i];
      return y != null && Number.isFinite(Number(y)) ? Math.abs(Number(y)) : 0;
    });
    const pvKwh = rows.map((r, i) => {
      if (r.pvKwh != null && Number.isFinite(Number(r.pvKwh)))
        return Math.max(0, Number(r.pvKwh));
      const y = prevPv?.[i];
      return y != null && Number.isFinite(Number(y))
        ? Math.max(0, Number(y))
        : 0;
    });
    const offGrid = rows.map((r) => r.gridOffGrid === true);
    let startSoc = 50;
    for (const r of rows) {
      if (r.socPercent != null && Number.isFinite(Number(r.socPercent))) {
        startSoc = Number(r.socPercent);
        break;
      }
    }
    const actualGridKwh = rows.map((r) =>
      r.gridKw != null && Number.isFinite(Number(r.gridKw))
        ? Number(r.gridKw)
        : null,
    );
    return computeIdealArbitrageDay({
      prices,
      loadKwh,
      pvKwh,
      offGrid,
      startSocPercent: startSoc,
      capacityKwh: batteryCapacityKwh,
      maxChargeKw: maxChargeKw > 0 ? maxChargeKw : maxDischargeKw,
      maxDischargeKw: maxDischargeKw > 0 ? maxDischargeKw : maxChargeKw,
      allowExport: !deyeNoExportMode,
      batteryLcoePerKwh,
      actualGridKwh,
    });
  }, [
    rows,
    emulatorMode,
    effectiveInverterSn,
    effectiveHuaweiStation,
    effectiveUbetterDevice,
    effectiveGridlabDevice,
    batteryCapacityKwh,
    batteryPowerLimitsKw,
    prevDaySocPayload,
    damMarket,
    preferEurDisplay,
    deyeNoExportMode,
    batteryLcoeUahPerKwh,
    eurUahRate,
  ]);

  const emulatorPerfect = useMemo(() => {
    if (!emulatorMode) return null;
    const day = emulatorDayByIso.get(tradeDay);
    if (!day) return null;
    if (batteryLcoeUahPerKwh == null) return null;
    if (!rows.length) return null;
    const prices = rows.map((r) =>
      r.damPriceKwh != null && Number.isFinite(Number(r.damPriceKwh))
        ? Number(r.damPriceKwh)
        : null,
    );
    const loadKwh = Array.from({ length: 24 }, (_, i) => {
      const v = day.hourlyKwh?.[i];
      return v != null && Number.isFinite(Number(v)) ? Math.abs(Number(v)) : 0;
    });
    return sizePerfectBattery({
      prices,
      loadKwh,
      batteryLcoePerKwh: Math.max(0, Number(batteryLcoeUahPerKwh) || 0),
    });
  }, [emulatorMode, emulatorDayByIso, tradeDay, batteryLcoeUahPerKwh, rows]);

  const activeIdealPlan = emulatorPerfect?.plan || idealPlan;

  const chartRows = useMemo(() => {
    if (!activeIdealPlan?.hours?.length) {
      return rows.map((r) => ({
        ...r,
        socIdealPercent: null,
        gridIdealKw: null,
      }));
    }
    // Emulator: the only grid series is perfect-arbitrage import/export.
    if (emulatorMode) {
      return rows.map((r, i) => {
        const h = activeIdealPlan.hours[i];
        const idealGrid =
          h?.gridKwh != null && Number.isFinite(Number(h.gridKwh))
            ? Number(h.gridKwh)
            : null;
        return {
          ...r,
          socIdealPercent: h?.socPercent ?? null,
          gridKw: idealGrid,
          gridKwFromLoad: false,
          gridIdealKw: null,
        };
      });
    }
    return rows.map((r, i) => {
      const h = activeIdealPlan.hours[i];
      return {
        ...r,
        socIdealPercent: h?.socPercent ?? null,
        // Off-grid hours: no ideal bar (grid forced to 0 in the model).
        gridIdealKw: r.gridOffGrid ? null : (h?.gridKwh ?? null),
      };
    });
  }, [rows, activeIdealPlan, emulatorMode]);

  const hasIdealPlan = Boolean(activeIdealPlan?.hours?.length);
  // Dual grid bars (fact vs ideal) — device mode only; emulator is ideal-only.
  const hasIdealOverlay = Boolean(!emulatorMode && hasIdealPlan);

  const lostSolarForecast = useMemo(
    () => computeLostSolarForecast(chartRows, clearSkyWeights),
    [chartRows, clearSkyWeights],
  );

  const gridDomain = useMemo(() => {
    const vals = [];
    for (const r of chartRows) {
      if (r.gridKw != null && Number.isFinite(r.gridKw)) vals.push(r.gridKw);
      if (r.gridIdealKw != null && Number.isFinite(r.gridIdealKw))
        vals.push(r.gridIdealKw);
    }
    if (!vals.length) return [-0.25, 0.25];
    const raw = Math.max(...vals.map((v) => Math.abs(v)), 0.25);
    const cap = niceSymmetricCap(raw);
    return [-cap, cap];
  }, [chartRows]);

  const gridYTicks = useMemo(
    () => fiveSymmetricTicks(gridDomain[0], gridDomain[1]),
    [gridDomain],
  );

  const pvLoadDomain = useMemo(() => {
    const vals = [];
    for (const r of rows) {
      if (pvBarsVisible && r.pvKwh != null && Number.isFinite(r.pvKwh))
        vals.push(r.pvKwh);
      if (
        loadBarsVisible &&
        r.consKwhNeg != null &&
        Number.isFinite(r.consKwhNeg)
      )
        vals.push(Math.abs(r.consKwhNeg));
      if (evBarsVisible && r.evKwhNeg != null && Number.isFinite(r.evKwhNeg))
        vals.push(Math.abs(r.evKwhNeg));
    }
    if (!vals.length) return [-0.25, 0.25];
    const raw = Math.max(...vals, 0.25);
    const cap = niceSymmetricCap(raw);
    return [-cap, cap];
  }, [rows, pvBarsVisible, loadBarsVisible, evBarsVisible]);

  const pvLoadYTicks = useMemo(
    () => fiveSymmetricTicks(pvLoadDomain[0], pvLoadDomain[1]),
    [pvLoadDomain],
  );

  const hzDomain = useMemo(() => {
    const vals = rows
      .map((r) => r.gridFreqHz)
      .filter((v) => v != null && Number.isFinite(v));
    if (!vals.length) return [49.5, 50.5];
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const span = hi - lo;
    const pad = span < 0.02 ? 0.08 : Math.max(0.04, span * 0.25);
    return [lo - pad, hi + pad];
  }, [rows]);

  const showSocAxis = Boolean(
    showDeyeExtras &&
    (damSeriesVisible.soc ||
      (damSeriesVisible.socIdeal && hasIdealPlan) ||
      (emulatorMode && hasIdealPlan)),
  );

  const emulatorDayIdx = emulatorMode ? emulatorDateList.indexOf(tradeDay) : -1;
  const emulatorPrevDisabled =
    emulatorMode && (emulatorDayIdx <= 0 || emulatorDateList.length === 0);
  const emulatorNextDisabled =
    emulatorMode &&
    (emulatorDayIdx < 0 || emulatorDayIdx >= emulatorDateList.length - 1);
  const emulatorDayMissing =
    emulatorMode &&
    emulatorDateList.length > 0 &&
    !emulatorDayByIso.has(tradeDay);
  const emulatorDateMin = emulatorDateList[0] || undefined;
  const emulatorDateMax =
    emulatorDateList.length > 0
      ? emulatorDateList[emulatorDateList.length - 1]
      : undefined;

  const fmtAskoeMoney = useMemo(
    () =>
      new Intl.NumberFormat(bcp47, {
        minimumFractionDigits: 0,
        maximumFractionDigits: 2,
      }),
    [bcp47],
  );

  const lineChartRightMargin = useMemo(() => {
    if (damChartMobile) return 8;
    if (!showDeyeExtras) return 16;
    const { hz } = damSeriesVisible;
    if (showSocAxis && hz)
      return DAM_RIGHT_Y_AXIS_WIDTH + DAM_HZ_Y_AXIS_WIDTH + 28;
    if (showSocAxis) return 52;
    if (hz) return DAM_HZ_Y_AXIS_WIDTH + 28;
    return 16;
  }, [showDeyeExtras, damSeriesVisible, damChartMobile, showSocAxis]);

  /** Same horizontal gutters + matched right-axis bands so LineChart and ComposedChart X domains align. */
  const damLineChartMargin = useMemo(
    () =>
      damChartMobile
        ? { top: 4, right: lineChartRightMargin, left: 8, bottom: 4 }
        : {
            top: 8,
            right: lineChartRightMargin,
            left: showEntsoeEurAxis ? 4 : 8,
            bottom: 10,
          },
    [damChartMobile, lineChartRightMargin, showEntsoeEurAxis],
  );

  const damComposedChartMargin = useMemo(
    () =>
      damChartMobile
        ? { top: 4, right: lineChartRightMargin, left: 8, bottom: 8 }
        : {
            top: 6,
            right: lineChartRightMargin,
            left: 8,
            bottom: 28,
          },
    [damChartMobile, lineChartRightMargin],
  );

  const onDateInput = (e) => {
    const v = e.target.value;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(v)) return;
    if (emulatorMode) {
      if (emulatorDayByIso.has(v)) setTradeDay(v);
      return;
    }
    setTradeDay(clampTradeDayIsoForMarket(v, damMarket));
  };

  const goPrev = () => {
    if (emulatorMode && emulatorDateList.length) {
      setTradeDay((d) => {
        const idx = emulatorDateList.indexOf(d);
        if (idx > 0) return emulatorDateList[idx - 1];
        if (idx < 0) return emulatorDateList[0];
        return d;
      });
      return;
    }
    setTradeDay((d) => addCalendarDays(d, -1));
  };
  const goNext = () => {
    if (emulatorMode && emulatorDateList.length) {
      setTradeDay((d) => {
        const idx = emulatorDateList.indexOf(d);
        if (idx >= 0 && idx < emulatorDateList.length - 1) {
          return emulatorDateList[idx + 1];
        }
        if (idx < 0) return emulatorDateList[0];
        return d;
      });
      return;
    }
    setTradeDay((d) => {
      const next = addCalendarDays(d, 1);
      const cap =
        damMarket === "entsoe"
          ? maxTradeDayBrusselsIso()
          : maxTradeDayKyivIso();
      return next > cap ? cap : next;
    });
  };
  const goToday = () => {
    if (emulatorMode && emulatorOpenDate) {
      setTradeDay(emulatorOpenDate);
      return;
    }
    setTradeDay(
      damMarket === "entsoe" ? brusselsCalendarIso() : kyivCalendarIso(),
    );
  };

  const damXlsxYearList = Array.isArray(damXlsxYears) ? damXlsxYears : [];
  const damXlsxYearIdx = damXlsxYearList.indexOf(damXlsxYear);
  const goPrevXlsxYear = () => {
    if (damXlsxYearIdx > 0) setDamXlsxYear(damXlsxYearList[damXlsxYearIdx - 1]);
  };
  const goNextXlsxYear = () => {
    if (damXlsxYearIdx >= 0 && damXlsxYearIdx < damXlsxYearList.length - 1) {
      setDamXlsxYear(damXlsxYearList[damXlsxYearIdx + 1]);
    }
  };

  const fetchPaidDamXlsxFile = async (paymentId, opts = {}) => {
    const year = opts.year != null ? Number(opts.year) : damXlsxYear;
    const market = opts.market || damMarket;
    const zone = opts.zone || entsoeZone;
    const q = new URLSearchParams({
      year: String(year),
      market,
      paymentId,
    });
    if (market === "entsoe") q.set("zone", zone);
    const r = await fetch(apiUrl(`/api/dam/prices.xlsx?${q}`), {
      cache: "no-store",
    });
    if (!r.ok) {
      let msg = r.statusText || String(r.status);
      const txt = await r.text();
      try {
        const j = JSON.parse(txt);
        if (j?.detail) msg = String(j.detail);
      } catch {
        if (txt) msg = txt;
      }
      throw new Error(msg);
    }
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download =
      market === "entsoe"
        ? `dam-prices-entsoe-${zone}-${year}.xlsx`
        : `dam-prices-oree-${year}.xlsx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const startDamXlsxPayment = async () => {
    writeDamXlsxDraft({
      year: damXlsxYear,
      market: damMarket,
      zone: entsoeZone,
    });
    const res = await fetch(apiUrl("/api/dam/xlsx-pay"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ redirect_url: damXlsxRedirectUrl() }),
    });
    if (!res.ok) throw new Error(`pay ${res.status}`);
    const data = await res.json();
    if (!data?.page_url) throw new Error("missing page_url");
    writeDamXlsxDraft({
      year: damXlsxYear,
      market: damMarket,
      zone: entsoeZone,
      paymentId: data.payment_id,
      invoiceId: data.invoice_id,
    });
    window.location.assign(data.page_url);
  };

  const downloadDamPricesXlsx = async () => {
    if (!damXlsxYearList.length) return;
    setDamXlsxBusy(true);
    setDamXlsxError("");
    try {
      if (damXlsxPaymentId) {
        await fetchPaidDamXlsxFile(damXlsxPaymentId);
        return;
      }
      await startDamXlsxPayment();
    } catch (e) {
      setDamXlsxError(e instanceof Error ? e.message : String(e));
      setDamXlsxBusy(false);
    }
  };

  const skipDamXlsxPaymentTest = async () => {
    if (damXlsxBusy || !isLocalhostDev()) return;
    setDamXlsxBusy(true);
    setDamXlsxError("");
    try {
      const res = await fetch(apiUrl("/api/dam/xlsx-pay-test"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
      });
      if (!res.ok) throw new Error(`pay-test ${res.status}`);
      const data = await res.json();
      if (
        String(data.status || "").toUpperCase() !== "SUCCESS" ||
        !data.payment_id
      ) {
        throw new Error("pay-test not success");
      }
      writeDamXlsxPaidId(data.payment_id);
      setDamXlsxPaymentId(data.payment_id);
      await fetchPaidDamXlsxFile(data.payment_id);
    } catch (e) {
      setDamXlsxError(e instanceof Error ? e.message : String(e));
    } finally {
      setDamXlsxBusy(false);
    }
  };

  const openTradeDayPicker = useCallback((inputRef) => {
    const el = inputRef?.current;
    if (!el) return;
    if (typeof el.showPicker === "function") {
      try {
        el.showPicker();
        return;
      } catch {
        /* fall through */
      }
    }
    el.click();
  }, []);

  const showEmbeddedHeadDateBar = variant !== "fullpage" && !showEnergyBars;

  const hasChart = Boolean(payload?.ok) && chartRows.length === 24;
  const hasAnyDamPrice = useMemo(
    () =>
      chartRows.some(
        (r) => r.damPriceKwh != null && Number.isFinite(Number(r.damPriceKwh)),
      ),
    [chartRows],
  );
  const emulatorDamPricesMissing = Boolean(
    emulatorMode &&
    !emulatorDayMissing &&
    !loading &&
    String(payload?.date || "") === tradeDay &&
    !hasAnyDamPrice,
  );

  const marketControls = (
    <div
      className="dam-market-toolbar"
      role="group"
      aria-label={t("damMarketLabel")}
    >
      <select
        className="pf-lang-select dam-market-select"
        aria-label={t("damMarketLabel")}
        value={damMarket}
        onChange={(e) => {
          const m = e.target.value;
          setDamMarket(m);
          setTradeDay((d) => clampTradeDayIsoForMarket(d, m));
        }}
      >
        <option value="entsoe">{t("damMarketEntsoe")}</option>
        <option value="oree">{t("damMarketOree")}</option>
      </select>
      {damMarket === "entsoe" ? (
        <select
          className="pf-lang-select dam-market-select"
          aria-label={t("damEntsoeZoneLabel")}
          value={entsoeZone}
          onChange={(e) => setEntsoeZone(e.target.value)}
        >
          {ENTSOE_ZONE_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      ) : null}
    </div>
  );

  const dateBar = (
    <div className="dam-date-bar" role="group" aria-label={t("damDateLabel")}>
      <button
        type="button"
        className="dam-date-btn"
        onClick={goPrev}
        disabled={emulatorPrevDisabled}
        aria-label={t("damPrevDay")}
      >
        ‹
      </button>
      <input
        className="dam-date-input"
        type="date"
        value={tradeDay}
        min={emulatorMode ? emulatorDateMin : undefined}
        max={emulatorMode ? emulatorDateMax : maxTradeDay}
        onChange={onDateInput}
        aria-label={t("damDateLabel")}
      />
      <button
        type="button"
        className="dam-date-btn"
        onClick={goNext}
        disabled={emulatorMode ? emulatorNextDisabled : tradeDay >= maxTradeDay}
        aria-label={t("damNextDay")}
      >
        ›
      </button>
      {emulatorMode && emulatorDateList.length > 0 ? (
        <span className="dam-date-emulator-pos" aria-live="polite">
          {t("askoeDayPosition", {
            current: String(Math.max(1, emulatorDayIdx + 1)),
            total: String(emulatorDateList.length),
          })}
        </span>
      ) : null}
      <button
        type="button"
        className="dam-date-btn dam-date-btn--today"
        onClick={goToday}
        disabled={
          emulatorMode
            ? !emulatorOpenDate || tradeDay === emulatorOpenDate
            : tradeDay === calendarTodayIso
        }
        aria-label={t("damToday")}
      >
        {t("damToday")}
      </button>
    </div>
  );

  const downloadBar = (
    <div className="dam-xlsx-toolbar">
      {damXlsxYearList.length > 0 ? (
        <div
          className="dam-xlsx-years"
          role="group"
          aria-label={t("damDownloadYearSwitcherAria")}
        >
          <button
            type="button"
            className="dam-date-btn"
            onClick={goPrevXlsxYear}
            disabled={damXlsxYearIdx <= 0}
            aria-label={t("damPrevYear")}
          >
            ‹
          </button>
          <span className="dam-xlsx-year-value">{damXlsxYear}</span>
          <button
            type="button"
            className="dam-date-btn"
            onClick={goNextXlsxYear}
            disabled={
              damXlsxYearIdx < 0 || damXlsxYearIdx >= damXlsxYearList.length - 1
            }
            aria-label={t("damNextYear")}
          >
            ›
          </button>
        </div>
      ) : null}
      <button
        type="button"
        className="dam-xlsx-download"
        onClick={() => void downloadDamPricesXlsx()}
        disabled={damXlsxBusy || damXlsxYearList.length === 0}
        aria-label={
          damXlsxPaymentId
            ? t("damDownloadPrices")
            : t("damDownloadPricesPay", { amount: DAM_XLSX_AMOUNT_UAH })
        }
      >
        {damXlsxBusy
          ? damXlsxPaymentId
            ? t("damDownloadPricesBusy")
            : t("damDownloadPricesPaying")
          : damXlsxPaymentId
            ? t("damDownloadPrices")
            : t("damDownloadPricesPay", { amount: DAM_XLSX_AMOUNT_UAH })}
      </button>
      {!damXlsxPaymentId && isLocalhostDev() ? (
        <button
          type="button"
          className="dam-xlsx-download dam-xlsx-download--test"
          onClick={() => void skipDamXlsxPaymentTest()}
          disabled={damXlsxBusy || damXlsxYearList.length === 0}
        >
          {t("rdnCallbackPayTestSkip")}
        </button>
      ) : null}
      {!damXlsxPaymentId ? (
        <p className="dam-xlsx-pay-hint">
          {t("damDownloadPricesPayHint", { amount: DAM_XLSX_AMOUNT_UAH })}
        </p>
      ) : null}
      {damXlsxError ? (
        <p className="dam-xlsx-error" role="alert">
          {t("damError")}: {damXlsxError}
        </p>
      ) : null}
    </div>
  );

  const renderSectionDateBar = (inputRef, idSuffix, classNameExtra = "") => (
    <div
      className={`dam-date-bar dam-date-bar--section${classNameExtra ? ` ${classNameExtra}` : ""}`.trim()}
      role="group"
      aria-label={t("damDateLabel")}
    >
      <button
        type="button"
        className="dam-date-btn"
        onClick={goPrev}
        disabled={emulatorPrevDisabled}
        aria-label={t("damPrevDay")}
      >
        ‹
      </button>
      <div className="dam-date-field">
        <span className="dam-date-field__text">
          {formatTradeDayDdMmYyyy(tradeDay)}
        </span>
        <button
          type="button"
          className="dam-date-field__calendar"
          onClick={() => openTradeDayPicker(inputRef)}
          aria-label={t("damOpenDatePickerAria")}
        >
          <svg
            width="18"
            height="18"
            viewBox="0 0 24 24"
            aria-hidden="true"
            focusable="false"
          >
            <path
              fill="currentColor"
              d="M19 4h-1V2h-2v2H8V2H6v2H5c-1.11 0-1.99.9-1.99 2L3 20c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 16H5V10h14v10zM5 8V6h14v2H5zm2 4h5v5H7v-5z"
            />
          </svg>
        </button>
        <input
          ref={inputRef}
          id={`dam-section-trade-day-${variant}-${idSuffix}`}
          className="dam-date-field__native"
          type="date"
          tabIndex={-1}
          value={tradeDay}
          min={emulatorMode ? emulatorDateMin : undefined}
          max={emulatorMode ? emulatorDateMax : maxTradeDay}
          onChange={onDateInput}
          aria-hidden="true"
        />
      </div>
      <button
        type="button"
        className="dam-date-btn"
        onClick={goNext}
        disabled={emulatorMode ? emulatorNextDisabled : tradeDay >= maxTradeDay}
        aria-label={t("damNextDay")}
      >
        ›
      </button>
      {emulatorMode && emulatorDateList.length > 0 ? (
        <span className="dam-date-emulator-pos" aria-live="polite">
          {t("askoeDayPosition", {
            current: String(Math.max(1, emulatorDayIdx + 1)),
            total: String(emulatorDateList.length),
          })}
        </span>
      ) : null}
      <button
        type="button"
        className="dam-date-btn dam-date-btn--today"
        onClick={goToday}
        disabled={
          emulatorMode
            ? !emulatorOpenDate || tradeDay === emulatorOpenDate
            : tradeDay === calendarTodayIso
        }
        aria-label={t("damToday")}
      >
        {t("damToday")}
      </button>
    </div>
  );

  const logoSrc = VYRII_EMS_LOGO_SRC;

  return (
    <div className="dam-chart-panel-root" data-ems-rev={_DAM_CHART_PANEL_REV}>
      {variant === "fullpage" ? (
        <div
          className={`dam-page-loader${loading ? " dam-page-loader--visible" : ""}`}
          aria-hidden={!loading}
          role="status"
          aria-label={loading ? t("damLoading") : undefined}
        >
          <img
            className="dam-page-loader__logo"
            src={logoSrc}
            alt=""
            width={96}
            height={96}
            decoding="async"
          />
        </div>
      ) : null}
      {variant === "embedded" && damDownloadHost
        ? createPortal(downloadBar, damDownloadHost)
        : null}
      {variant === "fullpage" ? (
        <header className="pf-header dam-header">
          {marketControls}
          {showEnergyBars ? null : dateBar}
          <button
            type="button"
            className="pf-theme-btn"
            onClick={cycleTheme}
            aria-label={
              theme === "dark"
                ? "Switch to system theme"
                : theme === "light"
                  ? "Switch to dark theme"
                  : "Switch to light theme"
            }
            title={
              theme === "dark"
                ? "Dark theme (click for system)"
                : theme === "light"
                  ? "Light theme (click for dark)"
                  : "System theme (click for light)"
            }
          >
            {theme === "dark" ? (
              <svg
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M21 12.79A9 9 0 1 1 11.21 3a7 7 0 0 0 9.79 9.79z" />
              </svg>
            ) : theme === "light" ? (
              <svg
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <circle cx="12" cy="12" r="5" />
                <line x1="12" y1="1" x2="12" y2="3" />
                <line x1="12" y1="21" x2="12" y2="23" />
                <line x1="4.22" y1="4.22" x2="5.64" y2="5.64" />
                <line x1="18.36" y1="18.36" x2="19.78" y2="19.78" />
                <line x1="1" y1="12" x2="3" y2="12" />
                <line x1="21" y1="12" x2="23" y2="12" />
                <line x1="4.22" y1="19.78" x2="5.64" y2="18.36" />
                <line x1="18.36" y1="5.64" x2="19.78" y2="4.22" />
              </svg>
            ) : (
              <svg
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <rect x="2" y="3" width="20" height="14" rx="2" ry="2" />
                <line x1="8" y1="21" x2="16" y2="21" />
                <line x1="12" y1="17" x2="12" y2="21" />
              </svg>
            )}
          </button>
        </header>
      ) : (
        <div className="dam-embedded-head">
          <div className="dam-embedded-head-main">
            <h2 className="dam-title dam-title-embedded">
              {t("damChartHeading")}
            </h2>
          </div>
          {showEmbeddedHeadDateBar ? dateBar : null}
        </div>
      )}

      {damMarket === "oree" && payload && !payload.oreeConfigured ? (
        <div className="dam-banner dam-banner-warn" role="status">
          {t("damOreeNotConfigured")}
        </div>
      ) : null}

      {damMarket === "entsoe" && payload && !payload.entsoeConfigured ? (
        <div className="dam-banner dam-banner-warn" role="status">
          {t("damEntsoeNotConfigured")}
        </div>
      ) : null}

      {damMarket === "oree" && payload?.syncTriggered ? (
        <div className="dam-banner dam-banner-info" role="status">
          {t("damSyncNote")}
        </div>
      ) : null}

      {damMarket === "oree" &&
      payload?.lazyOree?.exhausted &&
      !hasAnyDamPrice ? (
        <div className="dam-banner dam-banner-warn" role="status">
          {t("damLazyOreeExhausted")}
        </div>
      ) : null}

      {emulatorDayMissing ? (
        <div className="dam-banner dam-banner-warn" role="status">
          {t("askoeDayMissing")}
        </div>
      ) : null}

      {emulatorDamPricesMissing ? (
        <div className="dam-banner dam-banner-warn" role="status">
          {t("askoeDamPricesMissing")}
        </div>
      ) : null}

      {effectiveHuaweiStation && huaweiHourly?.ok && huaweiHourly.empty ? (
        <div
          className="dam-banner dam-banner-info dam-banner--with-action"
          role="status"
        >
          <span className="dam-banner__message">
            {t("damHuaweiDbSamplesHint")}
          </span>
          <button
            type="button"
            className="dam-banner__btn"
            onClick={() => void runHuaweiPowerSnapshot()}
            disabled={huaweiSnapshotBusy}
          >
            {huaweiSnapshotBusy
              ? t("damHuaweiUpdateNowBusy")
              : t("damHuaweiUpdateNow")}
          </button>
        </div>
      ) : null}

      {effectiveEvPortsAcdc && evPortsHourly?.ok && evPortsHourly.empty ? (
        <div
          className="dam-banner dam-banner-info dam-banner--with-action"
          role="status"
        >
          <span className="dam-banner__message">
            {t("damEvPortsDbSamplesHint")}
          </span>
          <button
            type="button"
            className="dam-banner__btn"
            onClick={() => void runEvPortsPowerSnapshot()}
            disabled={evPortsSnapshotBusy}
          >
            {evPortsSnapshotBusy
              ? t("damHuaweiUpdateNowBusy")
              : t("damHuaweiUpdateNow")}
          </button>
        </div>
      ) : null}

      <div
        className={
          variant === "fullpage"
            ? "dam-chart-card"
            : "dam-chart-card dam-chart-card-embedded"
        }
      >
        {variant === "fullpage" ? (
          <div className="dam-title-with-compare">
            <h1 className="dam-title">{t("damChartHeading")}</h1>
            {downloadBar}
          </div>
        ) : null}

        <div className="dam-status-slot" aria-live="polite">
          {loadError ? (
            <p className="dam-error dam-status-slot__item" role="alert">
              {t("damError")}: {loadError}
            </p>
          ) : loading && !hasChart && variant !== "fullpage" ? (
            <p className="dam-loading dam-status-slot__item">
              {t("damLoading")}
            </p>
          ) : showDeyeExtras && socLoading && !loading && hasChart ? (
            <p className="dam-loading dam-soc-loading dam-status-slot__item">
              {t("damSocLoading")}
            </p>
          ) : showDeyeExtras && socError ? (
            <p className="dam-error dam-status-slot__item" role="status">
              {t("damSocHistoryError")}: {socError}
            </p>
          ) : null}
        </div>

        {hasChart ? (
          <div
            className={
              loading
                ? "dam-chart-content dam-chart-content--loading"
                : "dam-chart-content"
            }
          >
            {showEnergyBars
              ? renderSectionDateBar(
                  tradeDayLineInputRef,
                  "line",
                  "dam-date-bar--above-chart",
                )
              : null}
            {emulatorMode && emulatorPerfect ? (
              <div className="askoe-emulator-summary" role="status">
                <p>
                  {t("askoeSummaryBattery", {
                    kwh: fmt1.format(emulatorPerfect.capacityKwh),
                    kw: fmt1.format(emulatorPerfect.powerKw),
                  })}
                </p>
                <p>
                  {t("askoeSummaryCharged", {
                    kwh: fmt1.format(emulatorPerfect.chargedKwh),
                    uah: fmtAskoeMoney.format(emulatorPerfect.spend),
                  })}
                </p>
                <p>
                  {t("askoeSummaryDischarged", {
                    kwh: fmt1.format(emulatorPerfect.dischargedKwh),
                    uah: fmtAskoeMoney.format(emulatorPerfect.income),
                  })}
                </p>
                <p className="askoe-emulator-summary__income">
                  {t("askoeSummaryDayIncome", {
                    uah: fmtAskoeMoney.format(emulatorPerfect.dayIncome),
                  })}
                </p>
              </div>
            ) : null}
            <div
              className="dam-recharts-wrap dam-recharts-wrap--line-stack"
              style={{ minHeight: `calc(${h}px + 42px)` }}
              {...damTipHold}
            >
              <ResponsiveContainer width="100%" height={h}>
                <LineChart
                  data={chartRows}
                  syncId="dam-day"
                  margin={damLineChartMargin}
                  isAnimationActive={false}
                >
                  <CartesianGrid
                    stroke={CHART.gridStroke}
                    strokeDasharray="3 3"
                  />
                  <XAxis
                    dataKey="hour"
                    type="number"
                    domain={DAM_X_AXIS_DOMAIN}
                    ticks={DAM_HOUR_X_TICKS}
                    allowDecimals={false}
                    padding={{ left: 0, right: 0 }}
                    tick={{ fill: CHART.axisText, fontSize: 11 }}
                    tickLine={false}
                    hide={damChartMobile}
                  />
                  {showEntsoeEurAxis ? (
                    <YAxis
                      yAxisId="entsoeEur"
                      orientation="left"
                      width={DAM_ENTSOE_OVERLAY_AXIS_WIDTH}
                      hide={damChartMobile}
                      tick={{ fill: CHART.axisTextAmber, fontSize: 11 }}
                      tickLine={false}
                      tickFormatter={(v) => fmtEur.format(v)}
                      axisLine={{ stroke: CHART.axisTextAmber }}
                      label={{
                        value: t("damTariffAxisEntsoeOverlay"),
                        angle: -90,
                        position: "insideLeft",
                        offset: 8,
                        style: {
                          fill: CHART.axisTextAmber,
                          fontSize: 10,
                          textAnchor: "end",
                        },
                      }}
                    />
                  ) : null}
                  {showDamPriceAxis ? (
                    <YAxis
                      yAxisId="dam"
                      width={DAM_LEFT_Y_AXIS_WIDTH}
                      hide={damChartMobile}
                      tick={{ fill: CHART.axisText, fontSize: 11 }}
                      tickLine={false}
                      tickFormatter={(v) =>
                        damAxisIsEur
                          ? fmtEur.format(v)
                          : fmtDamTooltip.format(v)
                      }
                      axisLine={{ stroke: "rgba(252, 1, 155, 0.25)" }}
                      label={{
                        value: damAxisIsEur
                          ? t("damTariffAxisEur")
                          : t("damTariffAxis"),
                        angle: -90,
                        position: "insideLeft",
                        offset: 10,
                        style: {
                          fill: "rgba(255,248,252,0.55)",
                          fontSize: 11,
                          textAnchor: "end",
                        },
                      }}
                    />
                  ) : showEnergyBars && !damChartMobile ? (
                    <YAxis
                      yAxisId="dam"
                      width={DAM_LEFT_Y_AXIS_WIDTH}
                      tick={false}
                      tickLine={false}
                      axisLine={false}
                    />
                  ) : null}
                  {showSocAxis ? (
                    <YAxis
                      yAxisId="soc"
                      orientation="right"
                      domain={[0, 100]}
                      width={DAM_RIGHT_Y_AXIS_WIDTH}
                      hide={damChartMobile}
                      tick={{ fill: CHART.axisTextBlue, fontSize: 11 }}
                      tickLine={false}
                      tickFormatter={(v) => fmt1.format(v)}
                      axisLine={{ stroke: CHART.axisTextBlue }}
                      label={{
                        value: t("damSocAxis"),
                        angle: 90,
                        position: "insideRight",
                        offset: 10,
                        style: {
                          fill: CHART.axisTextBlue,
                          fontSize: 11,
                          textAnchor: "end",
                        },
                      }}
                    />
                  ) : null}
                  {showDeyeExtras && damSeriesVisible.hz ? (
                    <YAxis
                      yAxisId="hz"
                      orientation="right"
                      domain={hzDomain}
                      width={DAM_HZ_Y_AXIS_WIDTH}
                      hide={damChartMobile}
                      tick={{
                        fill: CHART.axisTextHz,
                        fontSize: 11,
                        dx: 6,
                      }}
                      tickLine={false}
                      tickFormatter={(v) => fmtHz.format(v)}
                      axisLine={{ stroke: CHART.hzAxisLine }}
                      label={{
                        value: t("damGridFreqAxis"),
                        angle: 90,
                        position: "insideRight",
                        offset: 14,
                        style: {
                          fill: CHART.hzAxisLabel,
                          fontSize: 11,
                          textAnchor: "end",
                        },
                      }}
                    />
                  ) : null}
                  <Tooltip
                    content={(tooltipProps) => (
                      <DamLineChartTooltip
                        {...tooltipProps}
                        t={t}
                        fmtDamTooltip={fmtDamTooltip}
                        fmt1={fmt1}
                        fmtHz={fmtHz}
                        fmtUah={fmtUah}
                        fmtEur={fmtEur}
                        damUnitLabel={damUnitLabel}
                        lostSolarHourMoney={
                          preferEurDisplay &&
                          damMarket === "oree" &&
                          eurUahRate > 0 &&
                          Array.isArray(lostSolarForecast?.hourMoney)
                            ? lostSolarForecast.hourMoney.map((m) =>
                                m != null && Number.isFinite(m)
                                  ? m / eurUahRate
                                  : m,
                              )
                            : (lostSolarForecast?.hourMoney ?? null)
                        }
                        lostSolarCurrency={
                          damMarket === "entsoe" ||
                          (preferEurDisplay &&
                            damMarket === "oree" &&
                            eurUahRate > 0)
                            ? "eur"
                            : "uah"
                        }
                        damLineSeriesName={damLineSeriesName}
                        damEntsoeOverlaySeriesNames={
                          showEntsoeOverlayAxis
                            ? [
                                ...(damSeriesVisible.uaEntsoe
                                  ? [damEntsoeOverlaySeriesNameUaEntsoe]
                                  : []),
                                ...(damSeriesVisible.es
                                  ? [damEntsoeOverlaySeriesNameEs]
                                  : []),
                                ...(damSeriesVisible.pl
                                  ? [damEntsoeOverlaySeriesNamePl]
                                  : []),
                              ]
                            : []
                        }
                        damMarket={damMarket}
                        entsoeZone={entsoeZone}
                        damEntsoeOverlaySeriesNameEs={
                          damEntsoeOverlaySeriesNameEs
                        }
                        damEntsoeOverlaySeriesNamePl={
                          damEntsoeOverlaySeriesNamePl
                        }
                        damEntsoeOverlaySeriesNameUaEntsoe={
                          damEntsoeOverlaySeriesNameUaEntsoe
                        }
                        entsoeOverlayUahMode={scaleOverlaysToUah}
                        preferEurDisplay={preferEurDisplay}
                        isDark={isDark}
                        compact={damTipCompact}
                      />
                    )}
                  />
                  {damSeriesVisible.primary ? (
                    <Line
                      yAxisId="dam"
                      type="monotone"
                      dataKey={
                        preferEurDisplay && damMarket === "oree"
                          ? "damPriceEurKwh"
                          : "damPriceKwh"
                      }
                      name={damLineSeriesName}
                      stroke="#22c55e"
                      strokeWidth={2.2}
                      dot={{ r: 2.5, fill: "#22c55e" }}
                      connectNulls
                      isAnimationActive={false}
                    />
                  ) : null}
                  {showEntsoeOverlayAxis && damSeriesVisible.uaEntsoe ? (
                    <Line
                      yAxisId={
                        scaleOverlaysToUah || preferEurDisplay
                          ? "dam"
                          : "entsoeEur"
                      }
                      type="monotone"
                      dataKey={
                        scaleOverlaysToUah
                          ? "damEntsoeUaEntsoeUahKwh"
                          : "damEntsoeUaEntsoeEurKwh"
                      }
                      name={damEntsoeOverlaySeriesNameUaEntsoe}
                      stroke="#22d3ee"
                      strokeWidth={2}
                      strokeDasharray="4 3"
                      dot={{ r: 2, fill: "#22d3ee" }}
                      connectNulls
                      isAnimationActive={false}
                    />
                  ) : null}
                  {showEntsoeOverlayAxis && damSeriesVisible.es ? (
                    <Line
                      yAxisId={
                        scaleOverlaysToUah || preferEurDisplay
                          ? "dam"
                          : "entsoeEur"
                      }
                      type="monotone"
                      dataKey={
                        scaleOverlaysToUah
                          ? "damEntsoeEsUahKwh"
                          : "damEntsoeEsEurKwh"
                      }
                      name={damEntsoeOverlaySeriesNameEs}
                      stroke="#f59e0b"
                      strokeWidth={2}
                      strokeDasharray="5 4"
                      dot={{ r: 2, fill: "#f59e0b" }}
                      connectNulls
                      isAnimationActive={false}
                    />
                  ) : null}
                  {showEntsoeOverlayAxis && damSeriesVisible.pl ? (
                    <Line
                      yAxisId={
                        scaleOverlaysToUah || preferEurDisplay
                          ? "dam"
                          : "entsoeEur"
                      }
                      type="monotone"
                      dataKey={
                        scaleOverlaysToUah
                          ? "damEntsoePlUahKwh"
                          : "damEntsoePlEurKwh"
                      }
                      name={damEntsoeOverlaySeriesNamePl}
                      stroke="#c084fc"
                      strokeWidth={2}
                      strokeDasharray="6 5"
                      dot={{ r: 2, fill: "#c084fc" }}
                      connectNulls
                      isAnimationActive={false}
                    />
                  ) : null}
                  {showDeyeExtras && !emulatorMode && damSeriesVisible.soc ? (
                    <Line
                      yAxisId="soc"
                      type="monotone"
                      dataKey="socPercent"
                      name={t("damSeriesSoc")}
                      stroke="#60a5fa"
                      strokeWidth={2}
                      dot={{ r: 2.2, fill: "#60a5fa" }}
                      connectNulls
                      isAnimationActive={false}
                    />
                  ) : null}
                  {showDeyeExtras &&
                  hasIdealPlan &&
                  (emulatorMode || damSeriesVisible.socIdeal) ? (
                    <Line
                      yAxisId="soc"
                      type="monotone"
                      dataKey="socIdealPercent"
                      name={
                        emulatorMode
                          ? t("damSeriesSoc")
                          : t("damSeriesSocIdeal")
                      }
                      stroke="#60a5fa"
                      strokeOpacity={emulatorMode ? 1 : 0.35}
                      strokeWidth={2}
                      strokeDasharray={emulatorMode ? undefined : "5 4"}
                      dot={emulatorMode ? { r: 2.2, fill: "#60a5fa" } : false}
                      connectNulls
                      isAnimationActive={false}
                    />
                  ) : null}
                  {showDeyeExtras && damSeriesVisible.hz ? (
                    <Line
                      yAxisId="hz"
                      type="monotone"
                      dataKey="gridFreqHz"
                      name={t("damSeriesGridFreq")}
                      stroke="#facc15"
                      strokeWidth={1.85}
                      dot={{ r: 2, fill: "#facc15" }}
                      connectNulls
                      isAnimationActive={false}
                    />
                  ) : null}
                  {commandMarkers.length ? (
                    <Customized
                      component={CommandAxisDots}
                      markers={commandMarkers}
                      activeId={commandDotTip?.id}
                      onHover={setCommandDotTip}
                    />
                  ) : null}
                </LineChart>
              </ResponsiveContainer>
              {commandDotTip ? (
                <div
                  className="dam-command-dot-tip"
                  style={{
                    ...barTooltipStyle,
                    left: commandDotTip.cx,
                    top: commandDotTip.cy,
                  }}
                  role="tooltip"
                >
                  <p
                    className="dam-command-dot-tip__time"
                    style={{ color: CHART.tooltipLabelColor }}
                  >
                    {commandDotTip.clock}
                  </p>
                  <p className="dam-command-dot-tip__text">
                    {commandDotTip.text}
                  </p>
                </div>
              ) : null}
              <ul className="dam-line-legend" aria-label={t("damChartHeading")}>
                <li>
                  <button
                    type="button"
                    className={`dam-line-legend-item dam-line-legend-item--toggle ${
                      damSeriesVisible.primary
                        ? "dam-line-legend-item--on"
                        : "dam-line-legend-item--off"
                    }`}
                    aria-pressed={damSeriesVisible.primary}
                    aria-label={t("damLegendAriaToggleLine", {
                      label: damLineSeriesName,
                    })}
                    onClick={() =>
                      setDamSeriesVisible((v) => ({
                        ...v,
                        primary: !v.primary,
                      }))
                    }
                  >
                    <i
                      className={`dam-line-legend-swatch dam-line-legend-swatch--primary ${
                        damSeriesVisible.primary
                          ? ""
                          : "dam-line-legend-swatch--muted"
                      }`}
                      aria-hidden
                    />
                    {damLineSeriesName}
                  </button>
                </li>
                {showEntsoeOverlayAxis ? (
                  <li>
                    <button
                      type="button"
                      className={`dam-line-legend-item dam-line-legend-item--toggle ${
                        damSeriesVisible.uaEntsoe
                          ? "dam-line-legend-item--on"
                          : "dam-line-legend-item--off"
                      }`}
                      aria-pressed={damSeriesVisible.uaEntsoe}
                      aria-label={t("damLegendAriaToggleUaEntsoe")}
                      onClick={() =>
                        setDamSeriesVisible((v) => ({
                          ...v,
                          uaEntsoe: !v.uaEntsoe,
                        }))
                      }
                    >
                      <i
                        className={`dam-line-legend-swatch dam-line-legend-swatch--ua-entso ${
                          damSeriesVisible.uaEntsoe
                            ? ""
                            : "dam-line-legend-swatch--muted"
                        }`}
                        aria-hidden
                      />
                      {damEntsoeOverlaySeriesNameUaEntsoe}
                    </button>
                  </li>
                ) : null}
                {showEntsoeOverlayAxis ? (
                  <li>
                    <button
                      type="button"
                      className={`dam-line-legend-item dam-line-legend-item--toggle ${
                        damSeriesVisible.es
                          ? "dam-line-legend-item--on"
                          : "dam-line-legend-item--off"
                      }`}
                      aria-pressed={damSeriesVisible.es}
                      aria-label={t("damLegendAriaToggleEntsoe", {
                        zone: "ES",
                      })}
                      onClick={() =>
                        setDamSeriesVisible((v) => ({ ...v, es: !v.es }))
                      }
                    >
                      <i
                        className={`dam-line-legend-swatch dam-line-legend-swatch--es ${
                          damSeriesVisible.es
                            ? ""
                            : "dam-line-legend-swatch--muted"
                        }`}
                        aria-hidden
                      />
                      {damEntsoeOverlaySeriesNameEs}
                    </button>
                  </li>
                ) : null}
                {showEntsoeOverlayAxis ? (
                  <li>
                    <button
                      type="button"
                      className={`dam-line-legend-item dam-line-legend-item--toggle ${
                        damSeriesVisible.pl
                          ? "dam-line-legend-item--on"
                          : "dam-line-legend-item--off"
                      }`}
                      aria-pressed={damSeriesVisible.pl}
                      aria-label={t("damLegendAriaToggleEntsoe", {
                        zone: "PL",
                      })}
                      onClick={() =>
                        setDamSeriesVisible((v) => ({ ...v, pl: !v.pl }))
                      }
                    >
                      <i
                        className={`dam-line-legend-swatch dam-line-legend-swatch--pl ${
                          damSeriesVisible.pl
                            ? ""
                            : "dam-line-legend-swatch--muted"
                        }`}
                        aria-hidden
                      />
                      {damEntsoeOverlaySeriesNamePl}
                    </button>
                  </li>
                ) : null}
                {showDeyeExtras && !emulatorMode ? (
                  <li>
                    <button
                      type="button"
                      className={`dam-line-legend-item dam-line-legend-item--toggle ${
                        damSeriesVisible.soc
                          ? "dam-line-legend-item--on"
                          : "dam-line-legend-item--off"
                      }`}
                      aria-pressed={damSeriesVisible.soc}
                      aria-label={t("damLegendAriaToggleLine", {
                        label: t("damSeriesSoc"),
                      })}
                      onClick={() =>
                        setDamSeriesVisible((v) => ({ ...v, soc: !v.soc }))
                      }
                    >
                      <i
                        className={`dam-line-legend-swatch dam-line-legend-swatch--soc ${
                          damSeriesVisible.soc
                            ? ""
                            : "dam-line-legend-swatch--muted"
                        }`}
                        aria-hidden
                      />
                      {t("damSeriesSoc")}
                    </button>
                  </li>
                ) : null}
                {showDeyeExtras && hasIdealPlan ? (
                  <li>
                    <button
                      type="button"
                      className={`dam-line-legend-item dam-line-legend-item--toggle ${
                        emulatorMode || damSeriesVisible.socIdeal
                          ? "dam-line-legend-item--on"
                          : "dam-line-legend-item--off"
                      }`}
                      aria-pressed={emulatorMode || damSeriesVisible.socIdeal}
                      aria-label={t("damLegendAriaToggleLine", {
                        label: emulatorMode
                          ? t("damSeriesSoc")
                          : t("damSeriesSocIdeal"),
                      })}
                      onClick={() => {
                        if (emulatorMode) return;
                        setDamSeriesVisible((v) => ({
                          ...v,
                          socIdeal: !v.socIdeal,
                        }));
                      }}
                    >
                      <i
                        className={`dam-line-legend-swatch ${
                          emulatorMode
                            ? "dam-line-legend-swatch--soc"
                            : "dam-line-legend-swatch--soc-ideal"
                        } ${
                          emulatorMode || damSeriesVisible.socIdeal
                            ? ""
                            : "dam-line-legend-swatch--muted"
                        }`}
                        aria-hidden
                      />
                      {emulatorMode
                        ? t("damSeriesSoc")
                        : t("damSeriesSocIdeal")}
                    </button>
                  </li>
                ) : null}
                {showDeyeExtras ? (
                  <li>
                    <button
                      type="button"
                      className={`dam-line-legend-item dam-line-legend-item--toggle ${
                        damSeriesVisible.hz
                          ? "dam-line-legend-item--on"
                          : "dam-line-legend-item--off"
                      }`}
                      aria-pressed={damSeriesVisible.hz}
                      aria-label={t("damLegendAriaToggleLine", {
                        label: t("damSeriesGridFreq"),
                      })}
                      onClick={() =>
                        setDamSeriesVisible((v) => ({ ...v, hz: !v.hz }))
                      }
                    >
                      <i
                        className={`dam-line-legend-swatch dam-line-legend-swatch--hz ${
                          damSeriesVisible.hz
                            ? ""
                            : "dam-line-legend-swatch--muted"
                        }`}
                        aria-hidden
                      />
                      {t("damSeriesGridFreq")}
                    </button>
                  </li>
                ) : null}
              </ul>
              {scaleOverlaysToUah &&
              eurUahRateLabel &&
              showEntsoeOverlayAxis ? (
                <p className="dam-line-entsoe-uah-footnote" role="note">
                  {t("damEntsoeEurUahFootnote", {
                    date: String(eurUahRateLabel),
                    rate: fmtDamTooltip.format(eurUahRate),
                  })}
                </p>
              ) : null}
              {preferEurDisplay &&
              damMarket === "oree" &&
              damSeriesVisible.primary &&
              eurUahRate > 0 &&
              eurUahRateLabel ? (
                <p className="dam-line-entsoe-uah-footnote" role="note">
                  {t("damOreeEurUahFootnote", {
                    date: String(eurUahRateLabel),
                    rate: fmtDamTooltip.format(eurUahRate),
                  })}
                </p>
              ) : null}
            </div>
          </div>
        ) : null}

        {hasChart && showEnergyBars ? (
          <details
            className={`dam-energy-bars-details dam-grid-bars-wrap${loading ? " dam-chart-content--loading" : ""}`}
            open={gridBarsOpen}
            onToggle={onGridBarsToggle}
          >
            <summary className="dam-energy-bars-summary">
              <span className="dam-grid-bars-caption">
                {t("damGridBarsCaption")}
              </span>
            </summary>
            <div className="dam-energy-bars-details-body" {...damTipHold}>
              {renderSectionDateBar(
                tradeDayGridInputRef,
                "grid",
                "dam-date-bar--above-chart",
              )}
              <ResponsiveContainer width="100%" height={gridBarH}>
                <ComposedChart
                  data={chartRows}
                  syncId="dam-day"
                  margin={damComposedChartMargin}
                  isAnimationActive={false}
                >
                  <CartesianGrid
                    stroke={CHART.gridStrokeFaint}
                    strokeDasharray="3 3"
                    vertical={false}
                  />
                  <XAxis
                    dataKey="hour"
                    type="number"
                    domain={DAM_X_AXIS_DOMAIN}
                    ticks={DAM_HOUR_X_TICKS}
                    allowDecimals={false}
                    padding={{ left: 0, right: 0 }}
                    tick={{ fill: CHART.axisText, fontSize: 11 }}
                    tickLine={false}
                    hide={damChartMobile}
                    label={{
                      value: t("damHourAxis"),
                      position: "insideBottom",
                      offset: -10,
                      fill: "rgba(255,248,252,0.55)",
                      fontSize: 11,
                    }}
                  />
                  <YAxis
                    domain={gridDomain}
                    ticks={gridYTicks}
                    width={DAM_LEFT_Y_AXIS_WIDTH}
                    hide={damChartMobile}
                    tick={{ fill: CHART.axisTextMuted, fontSize: 10 }}
                    tickLine={false}
                    tickFormatter={(v) => fmtGridKwTick.format(v)}
                    label={{
                      value: t("damGridPowerAxis"),
                      angle: -90,
                      position: "insideLeft",
                      offset: 10,
                      style: {
                        fill: "rgba(255,248,252,0.55)",
                        fontSize: 10,
                        textAnchor: "end",
                      },
                    }}
                  />
                  {/* Match LineChart right Y-axis band widths so Cartesian X width is identical. */}
                  {!damChartMobile && showSocAxis ? (
                    <YAxis
                      yAxisId="sync-right-margin"
                      orientation="right"
                      domain={[0, 100]}
                      width={DAM_RIGHT_Y_AXIS_WIDTH}
                      tick={false}
                      tickLine={false}
                      axisLine={false}
                    />
                  ) : null}
                  {!damChartMobile && showDeyeExtras && damSeriesVisible.hz ? (
                    <YAxis
                      yAxisId="sync-hz-margin"
                      orientation="right"
                      domain={[0, 1]}
                      width={DAM_HZ_Y_AXIS_WIDTH}
                      tick={false}
                      tickLine={false}
                      axisLine={false}
                    />
                  ) : null}
                  <ReferenceLine
                    y={0}
                    stroke={CHART.refLineStroke}
                    strokeDasharray="4 4"
                  />
                  <Tooltip
                    wrapperStyle={{ outline: "none" }}
                    content={({ active, payload, label }) => {
                      if (!active || !payload?.length) return null;
                      const row = payload[0]?.payload;
                      const unit = t("damEnergyKwhUnit");
                      const formatKw = (raw, approx) => {
                        if (raw == null || raw === "") return "—";
                        const kw = Number(raw);
                        if (!Number.isFinite(kw)) return "—";
                        if (approx) {
                          return kw < 0
                            ? `~- ${fmt1.format(Math.abs(kw))} ${unit}`
                            : `~ ${fmt1.format(kw)} ${unit}`;
                        }
                        return kw < 0
                          ? `- ${fmt1.format(Math.abs(kw))} ${unit}`
                          : `${fmt1.format(kw)} ${unit}`;
                      };
                      const clock = formatDamBarTooltipClockHour(label);
                      const gridKwh = formatKw(
                        row?.gridKw,
                        energyIsApproximate,
                      );
                      if (damTipCompact) {
                        return (
                          <div
                            className="recharts-default-tooltip"
                            style={barTooltipStyle}
                          >
                            <p
                              className="recharts-tooltip-label"
                              style={{
                                color: CHART.tooltipLabelColor,
                                margin: 0,
                              }}
                            >
                              {clock} · {gridKwh}
                            </p>
                          </div>
                        );
                      }
                      const idealKw = row?.gridIdealKw;
                      const idealSoc = row?.socIdealPercent;
                      let idealLine = null;
                      if (idealKw != null && Number.isFinite(Number(idealKw))) {
                        const signed =
                          Number(idealKw) >= 0
                            ? `+${fmt1.format(Number(idealKw))}`
                            : fmt1.format(Number(idealKw));
                        idealLine =
                          idealSoc != null && Number.isFinite(Number(idealSoc))
                            ? t("damIdealHourHint", {
                                kwh: signed,
                                soc: fmt1.format(Number(idealSoc)),
                              })
                            : `${t("damSeriesGridIdeal")}: ${signed} ${unit}`;
                      }
                      return (
                        <div
                          className="recharts-default-tooltip"
                          style={barTooltipStyle}
                        >
                          <p
                            className="recharts-tooltip-label"
                            style={{
                              color: CHART.tooltipLabelColor,
                              margin: 0,
                            }}
                          >
                            {clock}
                          </p>
                          <p
                            className="recharts-tooltip-item"
                            style={{
                              color: CHART.tooltipLabelColor,
                              margin: "4px 0 0",
                            }}
                          >
                            {gridKwh}
                          </p>
                          {idealLine ? (
                            <p
                              className="recharts-tooltip-item"
                              style={{
                                color: "rgba(96, 165, 250, 0.95)",
                                margin: "4px 0 0",
                              }}
                            >
                              {idealLine}
                            </p>
                          ) : null}
                          {row?.gridOffGrid ? (
                            <p
                              className="recharts-tooltip-item"
                              style={{
                                color: GRID_OFFGRID_BAR,
                                margin: "4px 0 0",
                                fontWeight: 600,
                              }}
                            >
                              offgrid
                            </p>
                          ) : null}
                        </div>
                      );
                    }}
                  />
                  {hasIdealOverlay ? (
                    <Bar
                      dataKey="gridIdealKw"
                      name={t("damSeriesGridIdeal")}
                      maxBarSize={26}
                      minPointSize={0}
                      isAnimationActive={false}
                      tooltipType="none"
                    >
                      {chartRows.map((e, i) => (
                        <Cell
                          key={`grid-ideal-${i}`}
                          fill={gridIdealBarFill(e)}
                        />
                      ))}
                    </Bar>
                  ) : null}
                  <Bar
                    dataKey="gridKw"
                    name={t("damSeriesGrid")}
                    maxBarSize={26}
                    minPointSize={8}
                    isAnimationActive={false}
                  >
                    {chartRows.map((e, i) => (
                      <Cell key={`grid-${i}`} fill={gridEnergyBarFill(e)} />
                    ))}
                  </Bar>
                  <Scatter
                    dataKey="gridKw"
                    tooltipType="none"
                    legendType="none"
                    isAnimationActive={false}
                    shape={(dotProps) => {
                      const { cx, cy, payload } = dotProps;
                      const v = payload?.gridKw;
                      if (
                        v == null ||
                        !Number.isFinite(v) ||
                        cx == null ||
                        cy == null
                      )
                        return null;
                      const fill = gridEnergyBarFill(payload);
                      return (
                        <circle
                          cx={cx}
                          cy={cy}
                          r={5.5}
                          fill={fill}
                          stroke={CHART.circleBorder}
                          strokeWidth={1.2}
                        />
                      );
                    }}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </details>
        ) : null}

        {hasChart && showPvLoadBars ? (
          <details
            className={`dam-energy-bars-details dam-pv-load-bars-wrap${loading ? " dam-chart-content--loading" : ""}`}
            open={pvLoadBarsOpen}
            onToggle={onPvLoadBarsToggle}
          >
            <summary className="dam-energy-bars-summary">
              <span className="dam-grid-bars-caption">
                {t("damPvLoadBarsCaption")}
              </span>
            </summary>
            <div className="dam-energy-bars-details-body" {...damTipHold}>
              {renderSectionDateBar(
                tradeDayPvInputRef,
                "pv",
                "dam-date-bar--above-chart",
              )}
              <ResponsiveContainer width="100%" height={gridBarH}>
                <ComposedChart
                  data={chartRows}
                  syncId="dam-day"
                  margin={damComposedChartMargin}
                  isAnimationActive={false}
                >
                  <CartesianGrid
                    stroke={CHART.gridStrokeFaint}
                    strokeDasharray="3 3"
                    vertical={false}
                  />
                  <XAxis
                    dataKey="hour"
                    type="number"
                    domain={DAM_X_AXIS_DOMAIN}
                    ticks={DAM_HOUR_X_TICKS}
                    allowDecimals={false}
                    padding={{ left: 0, right: 0 }}
                    tick={{ fill: CHART.axisText, fontSize: 11 }}
                    tickLine={false}
                    hide={damChartMobile}
                    label={{
                      value: t("damHourAxis"),
                      position: "insideBottom",
                      offset: -10,
                      fill: "rgba(255,248,252,0.55)",
                      fontSize: 11,
                    }}
                  />
                  <YAxis
                    domain={pvLoadDomain}
                    ticks={pvLoadYTicks}
                    width={DAM_LEFT_Y_AXIS_WIDTH}
                    hide={damChartMobile}
                    tick={{ fill: CHART.axisTextMuted, fontSize: 10 }}
                    tickLine={false}
                    tickFormatter={(v) =>
                      energyIsApproximate
                        ? `~ ${fmtKwhTick.format(v)}`
                        : fmtKwhTick.format(v)
                    }
                    label={{
                      value: t("damPvLoadEnergyAxis"),
                      angle: -90,
                      position: "insideLeft",
                      offset: 10,
                      style: {
                        fill: "rgba(255,248,252,0.55)",
                        fontSize: 10,
                        textAnchor: "end",
                      },
                    }}
                  />
                  {!damChartMobile && showSocAxis ? (
                    <YAxis
                      yAxisId="sync-right-margin"
                      orientation="right"
                      domain={[0, 100]}
                      width={DAM_RIGHT_Y_AXIS_WIDTH}
                      tick={false}
                      tickLine={false}
                      axisLine={false}
                    />
                  ) : null}
                  {!damChartMobile && showDeyeExtras && damSeriesVisible.hz ? (
                    <YAxis
                      yAxisId="sync-hz-margin"
                      orientation="right"
                      domain={[0, 1]}
                      width={DAM_HZ_Y_AXIS_WIDTH}
                      tick={false}
                      tickLine={false}
                      axisLine={false}
                    />
                  ) : null}
                  <ReferenceLine
                    y={0}
                    stroke={CHART.refLineStroke}
                    strokeDasharray="4 4"
                  />
                  <Tooltip
                    wrapperStyle={{ outline: "none" }}
                    content={({ active, payload, label }) => {
                      if (!active || !payload?.length) return null;
                      const row = payload[0]?.payload;
                      const unit = t("damEnergyKwhUnit");
                      const genVal = energyBackfilled
                        ? row?.pvKwh != null &&
                          Number.isFinite(Number(row.pvKwh))
                          ? `${fmt1.format(Number(row.pvKwh))} ${unit}`
                          : `— ${unit}`
                        : formatEnergyKwh(row?.pvKwh, fmt1, unit);
                      const consRaw = row?.consKwhNeg;
                      const consVal =
                        consRaw != null &&
                        consRaw !== "" &&
                        Number.isFinite(Number(consRaw)) &&
                        Number.isFinite(Math.abs(Number(consRaw)))
                          ? energyBackfilled
                            ? `${fmt1.format(Math.abs(Number(consRaw)))} ${unit}`
                            : formatEnergyKwh(
                                Math.abs(Number(consRaw)),
                                fmt1,
                                unit,
                              )
                          : "—";
                      const genLine = `${t("damPvLoadTooltipGen")}: ${genVal}`;
                      const consLine = `${t("damPvLoadTooltipCons")}: ${consVal}`;
                      const evRaw = row?.evKwh;
                      const evVal =
                        evRaw != null &&
                        evRaw !== "" &&
                        Number.isFinite(Number(evRaw))
                          ? energyBackfilled
                            ? `${fmt1.format(Math.abs(Number(evRaw)))} ${unit}`
                            : formatEnergyKwh(
                                Math.abs(Number(evRaw)),
                                fmt1,
                                unit,
                              )
                          : "—";
                      const evLine = `${t("damPvLoadTooltipEv")}: ${evVal}`;
                      return (
                        <div
                          className="recharts-default-tooltip"
                          style={barTooltipStyle}
                        >
                          <p
                            className="recharts-tooltip-label"
                            style={{
                              color: CHART.tooltipLabelColor,
                              margin: 0,
                            }}
                          >
                            {formatDamBarTooltipClockHour(label)}
                          </p>
                          {pvBarsVisible ? (
                            <p
                              className="recharts-tooltip-item"
                              style={{
                                color: CHART.tooltipLabelColor,
                                margin: "4px 0 0",
                              }}
                            >
                              {genLine}
                            </p>
                          ) : null}
                          {loadBarsVisible ? (
                            <p
                              className="recharts-tooltip-item"
                              style={{
                                color: CHART.tooltipLabelColor,
                                margin: "2px 0 0",
                              }}
                            >
                              {consLine}
                            </p>
                          ) : null}
                          {evBarsVisible ? (
                            <p
                              className="recharts-tooltip-item"
                              style={{
                                color: CHART.tooltipLabelColor,
                                margin: "2px 0 0",
                              }}
                            >
                              {evLine}
                            </p>
                          ) : null}
                        </div>
                      );
                    }}
                  />
                  {pvBarsVisible ? (
                    <Bar
                      dataKey="pvKwh"
                      name={t("damSeriesPvKwh")}
                      maxBarSize={22}
                      minPointSize={6}
                      isAnimationActive={false}
                    >
                      {rows.map((e, i) => (
                        <Cell
                          key={`pv-${i}`}
                          fill={
                            e.pvKwh == null || !Number.isFinite(e.pvKwh)
                              ? "rgba(90, 90, 110, 0.2)"
                              : "#22c55e"
                          }
                        />
                      ))}
                    </Bar>
                  ) : null}
                  {evBarsVisible ? (
                    <Bar
                      dataKey="evKwhNeg"
                      name={t("damSeriesEvKwh")}
                      maxBarSize={22}
                      minPointSize={6}
                      isAnimationActive={false}
                    >
                      {rows.map((e, i) => (
                        <Cell
                          key={`ev-${i}`}
                          fill={
                            e.evKwhNeg == null || !Number.isFinite(e.evKwhNeg)
                              ? "rgba(90, 90, 110, 0.2)"
                              : "#38bdf8"
                          }
                        />
                      ))}
                    </Bar>
                  ) : null}
                  {loadBarsVisible ? (
                    <Bar
                      dataKey="consKwhNeg"
                      name={t("damSeriesLoadKwh")}
                      maxBarSize={22}
                      minPointSize={6}
                      isAnimationActive={false}
                    >
                      {rows.map((e, i) => (
                        <Cell
                          key={`load-${i}`}
                          fill={
                            e.consKwhNeg == null ||
                            !Number.isFinite(e.consKwhNeg)
                              ? "rgba(90, 90, 110, 0.2)"
                              : "#fb923c"
                          }
                        />
                      ))}
                    </Bar>
                  ) : null}
                  {pvBarsVisible ? (
                    <Scatter
                      dataKey="pvKwh"
                      tooltipType="none"
                      legendType="none"
                      isAnimationActive={false}
                      shape={(dotProps) => {
                        const { cx, cy, payload } = dotProps;
                        const v = payload?.pvKwh;
                        if (
                          v == null ||
                          !Number.isFinite(v) ||
                          cx == null ||
                          cy == null
                        )
                          return null;
                        return (
                          <circle
                            cx={cx}
                            cy={cy}
                            r={5}
                            fill="#22c55e"
                            stroke={CHART.circleBorder}
                            strokeWidth={1.2}
                          />
                        );
                      }}
                    />
                  ) : null}
                  {loadBarsVisible ? (
                    <Scatter
                      dataKey="consKwhNeg"
                      tooltipType="none"
                      legendType="none"
                      isAnimationActive={false}
                      shape={(dotProps) => {
                        const { cx, cy, payload } = dotProps;
                        const v = payload?.consKwhNeg;
                        if (
                          v == null ||
                          !Number.isFinite(v) ||
                          cx == null ||
                          cy == null
                        )
                          return null;
                        return (
                          <circle
                            cx={cx}
                            cy={cy}
                            r={5}
                            fill="#fb923c"
                            stroke={CHART.circleBorder}
                            strokeWidth={1.2}
                          />
                        );
                      }}
                    />
                  ) : null}
                  {evBarsVisible ? (
                    <Scatter
                      dataKey="evKwhNeg"
                      tooltipType="none"
                      legendType="none"
                      isAnimationActive={false}
                      shape={(dotProps) => {
                        const { cx, cy, payload } = dotProps;
                        const v = payload?.evKwhNeg;
                        if (
                          v == null ||
                          !Number.isFinite(v) ||
                          cx == null ||
                          cy == null
                        )
                          return null;
                        return (
                          <circle
                            cx={cx}
                            cy={cy}
                            r={5}
                            fill="#38bdf8"
                            stroke={CHART.circleBorder}
                            strokeWidth={1.2}
                          />
                        );
                      }}
                    />
                  ) : null}
                </ComposedChart>
              </ResponsiveContainer>
              <ul
                className="dam-line-legend"
                aria-label={t("damPvLoadBarsCaption")}
              >
                {[
                  {
                    key: "pv",
                    label: t("damSeriesPvKwh"),
                    color: "#22c55e",
                    on: pvBarsVisible,
                  },
                  {
                    key: "load",
                    label: t("damSeriesLoadKwh"),
                    color: "#fb923c",
                    on: loadBarsVisible,
                  },
                  ...(hasPlantEvSeries
                    ? [
                        {
                          key: "ev",
                          label: t("damSeriesEvKwh"),
                          color: "#38bdf8",
                          on: evBarsVisible,
                        },
                      ]
                    : []),
                ].map(({ key, label, color, on }) => (
                  <li key={key}>
                    <button
                      type="button"
                      className={`dam-line-legend-item dam-line-legend-item--toggle ${
                        on
                          ? "dam-line-legend-item--on"
                          : "dam-line-legend-item--off"
                      }`}
                      aria-pressed={on}
                      aria-label={t("damLegendAriaToggleLine", { label })}
                      onClick={() =>
                        setPvLoadSeriesVisible((v) => ({
                          ...v,
                          [key]: !v[key],
                        }))
                      }
                    >
                      <i
                        className="dam-line-legend-swatch"
                        style={{ background: color }}
                      />
                      {label}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </details>
        ) : null}

        {effectivePlantId ? (
          <PlantTotalsPanel
            plantId={effectivePlantId}
            tradeDay={tradeDay}
            apiUrl={apiUrl}
            t={t}
            getBcp47Locale={getBcp47Locale}
            onTradeDayChange={(nextIso) =>
              setTradeDay(clampTradeDayIsoForMarket(nextIso, damMarket))
            }
          />
        ) : null}
        {!effectivePlantId && effectiveHuaweiStation ? (
          <HuaweiTotalsPanel
            stationCode={effectiveHuaweiStation}
            tradeDay={tradeDay}
            apiUrl={apiUrl}
            t={t}
            getBcp47Locale={getBcp47Locale}
          />
        ) : null}
        {!effectivePlantId && effectiveGridlabDevice ? (
          <GridLabTotalsPanel
            deviceId={effectiveGridlabDevice}
            apiUrl={apiUrl}
            t={t}
            getBcp47Locale={getBcp47Locale}
          />
        ) : null}
        {!effectivePlantId && effectiveUbetterDevice ? (
          <UbetterTotalsPanel
            deviceSn={effectiveUbetterDevice}
            tradeDay={tradeDay}
            apiUrl={apiUrl}
            t={t}
            getBcp47Locale={getBcp47Locale}
            onTradeDayChange={(nextIso) =>
              setTradeDay(clampTradeDayIsoForMarket(nextIso, damMarket))
            }
          />
        ) : null}
        {!effectivePlantId &&
        ((effectiveInverterSn &&
          !effectiveHuaweiStation &&
          !effectiveUbetterDevice &&
          !effectiveGridlabDevice &&
          !effectiveEvPortsAcdc) ||
          effectiveGridlabDevice ||
          effectiveEvPortsAcdc) ? (
          <DeyeTotalsPanel
            tradeDay={tradeDay}
            inverterSn={
              effectiveGridlabDevice || effectiveEvPortsAcdc
                ? undefined
                : effectiveInverterSn
            }
            gridlabDeviceId={effectiveGridlabDevice || undefined}
            evPortsAcdc={effectiveEvPortsAcdc || undefined}
            apiUrl={apiUrl}
            t={t}
            getBcp47Locale={getBcp47Locale}
            onTradeDayChange={(nextIso) =>
              setTradeDay(clampTradeDayIsoForMarket(nextIso, damMarket))
            }
          />
        ) : null}
      </div>
    </div>
  );
}

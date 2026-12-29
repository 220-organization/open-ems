import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import {
  BINANCE_MINER_URL,
  evStationOpenUrl,
  evStationPowerPortsToPoll,
  SITE_220KM_HOME,
  FLOW_DOT_MOTION_DUR,
  computeSimulatedSources,
  computeWideGeometry,
  edgeInsetPx,
  flowMotionPath,
  formatInverterOfflineAge,
  formatInverterOfflineLabel,
  formatInverterUpdatedAgo,
  formatPower,
  formatPowerKwInteger,
  aggregateDeyeClusterPower,
  pickClusterLiveStatus,
  pickClusterSocPercent,
  plantKirchhoffBalance,
} from "./powerFlowEngine";
import AskoeEmulatorUpload from "./AskoeEmulatorUpload";
import DamChartPanel from "./DamChartPanel";
import RdnConsultationCallback from "./RdnConsultationCallback";
import DeyeInverterMessengerModal from "./DeyeInverterMessengerModal";
import PeakExportHourlyChartModal from "./PeakExportHourlyChartModal";
import MonthlyRetailTariffChartModal from "./MonthlyRetailTariffChartModal";
import MonthlyExportChartModal from "./MonthlyExportChartModal";
import GridBalancingChartModal from "./GridBalancingChartModal";
import SolarNodePopupContent from "./SolarNodePopupContent";
import RoiStackStatistics from "./RoiStackStatistics";
import {
  KwhCalibrationProvider,
  useKwhCalibration,
} from "./KwhCalibrationContext";
import { VYRII_EMS_LOGO_SRC } from "./vyriiEmsLogo";
import PartnerHubLogo from "./PartnerHubLogo";
import {
  DEYE_FLOW_BALANCE_PV_FACTOR,
  usesDeyeFlowBalance,
} from "./deyeFlowBalanceSites";
import {
  compareSourceLabels,
  evPortStationNumbersForInverter,
  inverterSelectShortLabel,
  newestThenAlphabetical,
  sourceMenuTextMatches,
} from "./deyeInverterDisplay";
import {
  clearInverterPinCache,
  readCachedInverterPin,
  rememberInverterPin,
} from "./deyeInverterPinCache";
import {
  ESS_PREFIX_AC_EV,
  ESS_PREFIX_DEYE,
  ESS_PREFIX_DC_EV,
  ESS_PREFIX_EMULATOR,
  ESS_PREFIX_HUAWEI,
  ESS_PREFIX_UBETTER,
  ESS_PREFIX_GRIDLAB,
  ESS_PREFIX_PLANT,
  evPortsAcdcFromProvider,
  ESS_SELECTION_STORAGE_KEY,
  normalizeEssSelectionValue,
  parseEssSelection,
} from "./essSelection";
import { groupPortsByLocation } from "./evPortLocation";
import PfScrollNumber from "./PfScrollNumber";
import RoundedQrImage from "./RoundedQrImage";
import SharePageModal from "./SharePageModal";
import KioskFleetGenConsChart from "./KioskFleetGenConsChart";
import { openEmsUrlWithoutKiosk, openEmsUrlWithKiosk } from "./openEmsKiosk";
import { buildSharePageModalPayload, usePageShareUrl } from "./sharePageQr";
import { useMinWidth } from "./useMinWidth";
import { useScreenWakeLock } from "./useScreenWakeLock";
import "./power-flow.css";
import "./dam-chart.css";
import "./openEmsKiosk.css";
import { useOpenEmsSeo } from "./useOpenEmsSeo";

// Page revision tag (correlates with ui/src/emsModuleRev.js).
const _POWER_FLOW_PAGE_REV = "41293f67a2a4";

function formatGenPortDeyeFeedback(data) {
  if (!data?.deye) return "";
  try {
    return `Deye: ${JSON.stringify(data.deye)}`;
  } catch {
    return "";
  }
}

/** Deye control reads that the account is not allowed to perform. Not a user-facing fault. */
function isDeyeOperationPermissionError(detail) {
  return /operation permission/i.test(String(detail ?? ""));
}

function ubetterChargeCtrlLabel(ctrl) {
  if (ctrl === 1) return "charge";
  if (ctrl === 2) return "discharge";
  if (ctrl === 0) return "idle";
  return String(ctrl ?? "?");
}

const UBETTER_STRATEGY_BLOCKS = {
  0: "manual",
  1: "backup",
  3: "peakValley",
  4: "fixedTime",
  5: "selfConsumption",
  6: "aiAuto",
  7: "transformerExpand",
};

function ubetterStrategyBlock(strategy) {
  if (!strategy || typeof strategy !== "object") return {};
  const name = UBETTER_STRATEGY_BLOCKS[Number(strategy.strategy)];
  if (name && strategy[name] && typeof strategy[name] === "object")
    return strategy[name];
  return strategy;
}

/** Flat view of a V2.1 run-strategy payload (one block + optional slots). */
function ubetterStrategyView(strategy) {
  if (!strategy || typeof strategy !== "object") {
    return { strategy: null, slots: [] };
  }
  const block = ubetterStrategyBlock(strategy);
  return {
    strategy: strategy.strategy,
    chargeCtrl:
      block.chargeCtrl != null ? block.chargeCtrl : strategy.chargeCtrl,
    chargeSoc: block.chargeSoc != null ? block.chargeSoc : strategy.chargeSoc,
    dischargeSoc:
      block.dischargeSoc != null ? block.dischargeSoc : strategy.dischargeSoc,
    chargePower:
      block.chargePower != null ? block.chargePower : strategy.chargePower,
    dischargePower:
      block.dischargePower != null
        ? block.dischargePower
        : strategy.dischargePower,
    slots: Array.isArray(strategy.slots) ? strategy.slots : [],
  };
}

function formatUbetterSlots(slots) {
  if (!Array.isArray(slots) || slots.length === 0) return null;
  if (slots.length > 1) return `slots=${slots.length}`;
  const slot = slots[0];
  const mode = ubetterChargeCtrlLabel(slot.mode);
  const power = slot.power != null ? ` ${slot.power} kW` : "";
  return `slots=${slot.startTime || "?"}-${slot.endTime || "?"} ${mode}${power}`;
}

function formatUbetterStrategyLine(prefix, strategy) {
  if (!strategy || typeof strategy !== "object") return null;
  const view = ubetterStrategyView(strategy);
  const parts = [`${prefix}strategy=${view.strategy ?? "?"}`];
  if (view.chargeCtrl != null) {
    parts.push(
      `chargeCtrl=${view.chargeCtrl} (${ubetterChargeCtrlLabel(view.chargeCtrl)})`,
    );
  }
  if (view.chargeSoc != null) parts.push(`chargeSoc=${view.chargeSoc}%`);
  if (view.dischargeSoc != null)
    parts.push(`dischargeSoc=${view.dischargeSoc}%`);
  if (view.chargePower != null)
    parts.push(`chargePower=${view.chargePower} kW`);
  if (view.dischargePower != null)
    parts.push(`dischargePower=${view.dischargePower} kW`);
  const slots = formatUbetterSlots(view.slots);
  if (slots) parts.push(slots);
  return parts.join(" · ");
}

/** Human-readable Ubetter Open API payload for the command result modal. */
function formatUbetterCloudFeedback(commandData, verifiedData) {
  const lines = ["Ubetter cloud"];
  const putLine = formatUbetterStrategyLine(
    "PUT run-strategy → ",
    commandData?.strategy,
  );
  if (putLine) lines.push(`  ${putLine}`);
  const getLine = formatUbetterStrategyLine(
    "GET run-strategy → ",
    verifiedData?.strategy,
  );
  if (getLine) lines.push(`  ${getLine}`);
  if (commandData?.reason && !commandData?.ok) {
    lines.push(`  reason=${commandData.reason}`);
  }
  if (commandData?.detail) {
    lines.push(`  detail=${String(commandData.detail)}`);
  }
  lines.push("");
  try {
    lines.push(
      JSON.stringify(
        {
          command: commandData,
          verified: verifiedData,
        },
        null,
        2,
      ),
    );
  } catch {
    lines.push(String(commandData));
  }
  return lines.join("\n");
}

/** Text shown in the command-result dialog (cloud dump when present). */
function commandResultCopyText(modal) {
  if (!modal || modal.phase !== "result") return "";
  const cloud = String(modal.cloudOutput || "").trim();
  if (cloud) return cloud;
  return String(modal.message || "").trim();
}

function copyTextWithExecCommand(text) {
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.top = "0";
  area.style.left = "0";
  area.style.width = "2em";
  area.style.height = "2em";
  area.style.padding = "0";
  area.style.border = "none";
  area.style.outline = "none";
  area.style.boxShadow = "none";
  area.style.background = "transparent";
  document.body.appendChild(area);
  area.focus();
  area.select();
  area.setSelectionRange(0, text.length);
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  document.body.removeChild(area);
  return ok;
}

async function copyTextToClipboard(text) {
  // execCommand has to run inside the click, before any await drops the gesture.
  if (copyTextWithExecCommand(text)) return true;
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    return false;
  }
  return false;
}

async function fetchUbetterRunStrategy(sn) {
  const q = new URLSearchParams({ sn });
  const r = await fetch(`${apiUrl("/api/ubetter/run-strategy")}?${q}`, {
    cache: "no-store",
  });
  let data = {};
  try {
    data = await r.json();
  } catch {
    /* ignore */
  }
  return { ok: r.ok && data.ok, data };
}

function genOnGridAlwaysOnFromApiData(data) {
  if (data && typeof data.genOnGridAlwaysOn === "boolean")
    return data.genOnGridAlwaysOn;
  const orderResult = data?.deye?.orderResult;
  if (typeof orderResult === "string" && orderResult.trim()) {
    try {
      const parsed = JSON.parse(orderResult);
      if (
        parsed?.verified === true &&
        typeof parsed.onGridAlwaysOn === "boolean"
      ) {
        return parsed.onGridAlwaysOn;
      }
    } catch {
      /* ignore */
    }
  }
  return undefined;
}

/** Wide viewport — kiosk entry button (aligned with B2B graphView=1 at 992px). */
const KIOSK_WIDE_MIN_PX = 992;

/** Huawei Northbound thirdData — strict rate limits (failCode 407 if polled too often). */
const HUAWEI_NORTHBOUND_POLL_MS = 600_000;
/** Ubetter EMS Open API — live summary poll interval. */
const UBETTER_POLL_MS = 30_000;
/** GridLab External BESS API — live status/meters poll interval. */
const GRIDLAB_POLL_MS = 30_000;

function apiUrl(path) {
  const base = (process.env.REACT_APP_API_BASE_URL || "").replace(/\/$/, "");
  if (!base) return path;
  return `${base}${path}`;
}

/** Kyiv calendar date YYYY-MM-DD for OREE DAM trade day (aligned with DamChartPanel /api/dam/chart-day). */
function kyivCalendarIsoForDam() {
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

/** Kyiv local wall-clock hour 0–23 (Europe/Kyiv); indexes hourlyPriceDamUahPerKwh[0..23] (period 1..24). */
function kyivWallHour0to23() {
  try {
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

function EvCarMark({ className = "" }) {
  return (
    <svg
      className={className}
      viewBox="0 0 96 64"
      aria-hidden="true"
      focusable="false"
      xmlns="http://www.w3.org/2000/svg"
    >
      <defs>
        <linearGradient id="pfEvStationBody" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#ff5fc8" />
          <stop offset="55%" stopColor="#fc019b" />
          <stop offset="100%" stopColor="#7a0566" />
        </linearGradient>
        {/* 220-km.com brand: vivid magenta body */}
        <linearGradient id="pfEvCarBody" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#ff4db8" />
          <stop offset="48%" stopColor="#fc019b" />
          <stop offset="100%" stopColor="#82004f" />
        </linearGradient>
        <linearGradient id="pfEvGlass" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#1e083a" />
          <stop offset="100%" stopColor="#09011a" />
        </linearGradient>
      </defs>

      {/* Ground shadows */}
      <ellipse cx="62" cy="57.5" rx="32" ry="1.7" fill="rgba(252,1,155,0.2)" />
      <ellipse cx="13" cy="57.5" rx="11" ry="1.3" fill="rgba(252,1,155,0.14)" />

      {/* === Fast charging station === */}
      <g className="pf-node-icon__ev-station">
        <rect x="2" y="55" width="20" height="2.5" rx="1.25" fill="#2d0336" />
        <rect
          x="6"
          y="14"
          width="14"
          height="41"
          rx="3.5"
          fill="url(#pfEvStationBody)"
        />
        <rect
          x="6"
          y="14"
          width="14"
          height="3.5"
          rx="1.75"
          fill="rgba(255,255,255,0.25)"
        />
        <rect
          x="7"
          y="20"
          width="1.2"
          height="31"
          rx="0.6"
          fill="rgba(255,255,255,0.25)"
        />
        <rect x="8.5" y="20" width="9" height="11.5" rx="1.8" fill="#0a0118" />
        <rect
          x="9"
          y="20.5"
          width="8"
          height="10.5"
          rx="1.3"
          fill="none"
          stroke="rgba(255,127,222,0.4)"
          strokeWidth="0.45"
        />
        <path
          d="M13.5 22.5 L11 26.5 L13.1 26.5 L11.4 29.6 L14.7 25.4 L12.7 25.4 L14.2 22.5 Z"
          fill="#fff5fb"
        />
        <circle cx="13" cy="35" r="1.1" fill="#22ff88">
          <animate
            attributeName="opacity"
            values="1;0.3;1"
            dur="1.6s"
            repeatCount="indefinite"
          />
        </circle>
        <rect
          x="9"
          y="39"
          width="8"
          height="1.5"
          rx="0.75"
          fill="rgba(255,255,255,0.45)"
        />
        <rect
          x="9"
          y="41.5"
          width="5.5"
          height="1"
          rx="0.5"
          fill="rgba(255,255,255,0.28)"
        />
        <rect
          x="19.5"
          y="28.5"
          width="2.5"
          height="4.5"
          rx="0.9"
          fill="#2d0336"
        />
      </g>

      {/* === Charging cable === */}
      <path
        d="M22 30.5 C28 30 33 33 38.5 34"
        stroke="#2d0336"
        strokeWidth="2.8"
        fill="none"
        strokeLinecap="round"
      />
      <path
        d="M22 30.5 C28 30 33 33 38.5 34"
        stroke="#fc019b"
        strokeWidth="1.4"
        fill="none"
        strokeLinecap="round"
        opacity="0.75"
      />
      <path
        className="pf-node-icon__ev-flow-line"
        d="M22 30.5 C28 30 33 33 38.5 34"
      />
      <circle className="pf-node-icon__ev-flow-dot" r="1.4" fill="#ffffff">
        <animateMotion
          dur="1.4s"
          repeatCount="indefinite"
          path="M 22 30.5 C 28 30 33 33 38.5 34"
        />
      </circle>
      <circle
        className="pf-node-icon__ev-flow-dot"
        r="0.9"
        fill="#f9a8ef"
        opacity="0.7"
      >
        <animateMotion
          dur="1.4s"
          begin="0.47s"
          repeatCount="indefinite"
          path="M 22 30.5 C 28 30 33 33 38.5 34"
        />
      </circle>

      {/* === Nissan Leaf silhouette (facing right) === */}
      {/* Body — Leaf characteristic tall cabin, rounded nose, sloping hatch */}
      <path
        d="M32 46
           L32 39
           C32 35 34.5 31 38.5 30
           L41 29.5
           C43.2 29 45 27.5 46 25.5
           L48.4 21
           C49.6 18.8 52 17.5 54.5 17.5
           L73.5 17.5
           C77 17.5 80.4 19.5 82.2 22.8
           L84.6 27.5
           C85.3 28.9 86.4 30 87.8 30.6
           L90.2 31.6
           C91.6 32.2 92.5 33.6 92.5 35.2
           L92.5 46 Z"
        fill="url(#pfEvCarBody)"
      />

      {/* Windows — one clean greenhouse shape */}
      <path
        d="M45.5 25.5
           L48 21.2
           C49.2 19.1 51.5 19.5 54 19.5
           L73.5 19.5
           C76.6 19.5 79.5 21.4 81 24.3
           L83.4 29.5
           L45.5 29.5 Z"
        fill="url(#pfEvGlass)"
      />
      {/* Window glare */}
      <path
        d="M46.5 26 L49 21.5 L57.5 21.5 L54 29 L46.5 29 Z"
        fill="rgba(255,255,255,0.09)"
      />

      {/* B-pillar */}
      <rect
        x="66"
        y="19.5"
        width="1.4"
        height="10"
        rx="0.7"
        fill="rgba(0,0,0,0.55)"
      />

      {/* Body shoulder crease (Leaf character line) */}
      <path
        d="M35 39 L91 39"
        stroke="rgba(0,0,0,0.2)"
        strokeWidth="0.6"
        strokeLinecap="round"
      />

      {/* Rear tail-light strip */}
      <rect
        x="31.8"
        y="35.5"
        width="2"
        height="7"
        rx="0.9"
        fill="#fc019b"
        opacity="0.95"
      />
      <rect
        x="31.8"
        y="35.5"
        width="2"
        height="7"
        rx="0.9"
        fill="rgba(255,180,240,0.4)"
      />

      {/* Front DRL — Leaf "boomerang" daytime running light */}
      <path
        d="M89.5 33 L92.5 36.5 L91.5 40.5"
        stroke="#fffbe0"
        strokeWidth="2"
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
      />

      {/* Charging port inlet (rear quarter) */}
      <rect
        x="37"
        y="32.5"
        width="3.2"
        height="3"
        rx="0.7"
        fill="rgba(255,245,251,0.9)"
      />
      <circle cx="38.6" cy="34" r="0.7" fill="#fc019b" />

      {/* Large 220-km brand on car body centre */}
      <text
        x="62"
        y="40"
        textAnchor="middle"
        fontSize="7"
        fontWeight="900"
        fontFamily="Arial,Helvetica,sans-serif"
        letterSpacing="-0.2"
        fill="#ffffff"
        opacity="0.95"
      >
        220-km
      </text>

      {/* === Wheels === */}
      {/* Rear */}
      <circle cx="43" cy="48" r="6.5" fill="#0d0222" />
      <circle cx="43" cy="48" r="4.4" fill="#1a0830" />
      <circle cx="43" cy="48" r="2.9" fill="#28103e" />
      <g
        stroke="#fc019b"
        strokeWidth="0.55"
        strokeLinecap="round"
        opacity="0.8"
      >
        <line x1="43" y1="45.2" x2="43" y2="50.8" />
        <line x1="40.2" y1="48" x2="45.8" y2="48" />
        <line x1="41.1" y1="46" x2="44.9" y2="50" />
        <line x1="41.1" y1="50" x2="44.9" y2="46" />
      </g>
      <circle cx="43" cy="48" r="0.9" fill="#fc019b" />
      {/* Front */}
      <circle cx="80" cy="48" r="6.5" fill="#0d0222" />
      <circle cx="80" cy="48" r="4.4" fill="#1a0830" />
      <circle cx="80" cy="48" r="2.9" fill="#28103e" />
      <g
        stroke="#fc019b"
        strokeWidth="0.55"
        strokeLinecap="round"
        opacity="0.8"
      >
        <line x1="80" y1="45.2" x2="80" y2="50.8" />
        <line x1="77.2" y1="48" x2="82.8" y2="48" />
        <line x1="78.1" y1="46" x2="81.9" y2="50" />
        <line x1="78.1" y1="50" x2="81.9" y2="46" />
      </g>
      <circle cx="80" cy="48" r="0.9" fill="#fc019b" />
    </svg>
  );
}

/**
 * Ukrainian month forms — `Intl` month: long is nominative only; tariff copy needs accusative (after «за») / instrumental.
 * Index 1 = January … 12 = December.
 */
const UK_MONTH_ACCUSATIVE = Object.freeze([
  "",
  "січень",
  "лютий",
  "березень",
  "квітень",
  "травень",
  "червень",
  "липень",
  "серпень",
  "вересень",
  "жовтень",
  "листопад",
  "грудень",
]);
const UK_MONTH_INSTRUMENTAL = Object.freeze([
  "",
  "січнем",
  "лютим",
  "березнем",
  "квітнем",
  "травнем",
  "червнем",
  "липнем",
  "серпнем",
  "вереснем",
  "жовтнем",
  "листопадом",
  "груднем",
]);
/** Short month labels for arbitrage MoM (after «за»). Index 1 = January … 12 = December. */
const UK_MONTH_SHORT = Object.freeze([
  "",
  "січ.",
  "лют.",
  "бер.",
  "квіт.",
  "трав.",
  "черв.",
  "лип.",
  "серп.",
  "вер.",
  "жовт.",
  "лист.",
  "груд.",
]);

/** UI retail tariff from DAM average: +3.5 UAH/kWh (distribution / rozpodil) then +20% (VAT). */
const LANDING_TARIFF_DISTRIBUTION_UAH_PER_KWH = 3.5;
const LANDING_TARIFF_VAT_MULTIPLIER = 1.2;

/** Landing export block: metric dropdown + counter (fleet or one inverter; default: DAM / RDN tariff). */
const LANDING_EXPORT_METRIC = Object.freeze({
  GRID_BALANCING: "grid_balancing",
  MONTHLY_RATES: "monthly_rates",
  PEAK: "peak",
  MANUAL: "manual",
  TOTAL: "total",
  ARBITRAGE: "arbitrage",
  LOST_SOLAR_7D: "lost_solar_7d",
});

const LANDING_EXPORT_METRIC_VALUES = new Set(
  Object.values(LANDING_EXPORT_METRIC),
);

/** Landing export metric appears in the selector only when its kWh / UAH counter is > 0. */
function landingExportMetricHasPositiveValue(landingTotals, metric) {
  if (!landingTotals?.ok) return false;
  switch (metric) {
    case LANDING_EXPORT_METRIC.PEAK: {
      const v = landingTotals.peakDamLastSession?.exportSessionKwh;
      return Number.isFinite(Number(v)) && Number(v) > 0;
    }
    case LANDING_EXPORT_METRIC.MANUAL: {
      const v = landingTotals.manualDischargeLastSession?.exportSessionKwh;
      return Number.isFinite(Number(v)) && Number(v) > 0;
    }
    case LANDING_EXPORT_METRIC.TOTAL: {
      const v = landingTotals.totalExportKwh;
      return Number.isFinite(Number(v)) && Number(v) > 0;
    }
    case LANDING_EXPORT_METRIC.ARBITRAGE: {
      const v = landingTotals.arbitrageRevenueUah;
      return Number.isFinite(Number(v)) && Number(v) > 0;
    }
    case LANDING_EXPORT_METRIC.LOST_SOLAR_7D: {
      const v = landingTotals.lostSolarKwhTotal;
      return Number.isFinite(Number(v)) && Number(v) > 0;
    }
    case LANDING_EXPORT_METRIC.GRID_BALANCING: {
      const v = landingTotals.gridBalancing?.balancingPctMtd;
      return (
        landingTotals.gridBalancing?.configured !== false &&
        Number.isFinite(Number(v))
      );
    }
    default:
      return true;
  }
}

function preferredLandingExportMetric(_offers) {
  return LANDING_EXPORT_METRIC.MONTHLY_RATES;
}

/** Query keys for landing export metric (values: peak | manual | total | arbitrage | lost_solar_7d). */
const LANDING_EXPORT_METRIC_URL_KEYS = ["exportMetric", "landingExport"];

/**
 * Miner node on power-flow: fleet / main landing only
 * (``/`` or ``?market=oree&zone=ES`` without an ``inverter`` selection).
 * Live data from /api/b2b/miner-power.
 */
function isMinerUrlContext() {
  try {
    const u = new URLSearchParams(window.location.search);
    if ((u.get("inverter") || "").trim()) return false;
    const market = (u.get("market") || "").trim().toLowerCase();
    const zone = (u.get("zone") || "").trim().toUpperCase();
    if (!market && !zone) return true;
    return market === "oree" && zone === "ES";
  } catch {
    return false;
  }
}

function showMinerOnPowerFlow() {
  return isMinerUrlContext();
}

/** One preference for the whole UI session — survives inverter / station changes (still normalized for Huawei / fleet). */
const LANDING_EXPORT_METRIC_STORAGE_GLOBAL =
  "pf-landing-export-metric-v5-global";
const LANDING_EXPORT_METRIC_STORAGE_LEGACY_KEYS = [
  "pf-landing-export-metric-v4-global",
  "pf-landing-export-metric-v3-global",
];

/** Only these metrics are restored from storage; DAM / RDN tariff (monthly_rates) is always the default. */
const PERSISTED_LANDING_EXPORT_METRICS = new Set([
  LANDING_EXPORT_METRIC.PEAK,
  LANDING_EXPORT_METRIC.MANUAL,
  LANDING_EXPORT_METRIC.TOTAL,
  LANDING_EXPORT_METRIC.ARBITRAGE,
  LANDING_EXPORT_METRIC.LOST_SOLAR_7D,
]);

/** DAM / RDN tariff is the product default; do not restore grid_balancing from storage. */
function landingExportMetricFromStoredRaw(raw) {
  if (raw === LANDING_EXPORT_METRIC.GRID_BALANCING)
    return LANDING_EXPORT_METRIC.MONTHLY_RATES;
  return raw;
}

function defaultLandingExportMetric() {
  return LANDING_EXPORT_METRIC.MONTHLY_RATES;
}
function normalizeLandingExportMetricForContext(
  metric,
  inverterSn,
  huaweiStationCode,
  evPortsAcdc,
  ubetterSn = "",
) {
  if (!LANDING_EXPORT_METRIC_VALUES.has(metric))
    return LANDING_EXPORT_METRIC.MONTHLY_RATES;
  const ev =
    evPortsAcdc === "dc" || evPortsAcdc === "ac" || evPortsAcdc === "bb"
      ? evPortsAcdc
      : "";
  if (ev) {
    if (metric !== LANDING_EXPORT_METRIC.MONTHLY_RATES) {
      return LANDING_EXPORT_METRIC.MONTHLY_RATES;
    }
    return metric;
  }
  const h = String(huaweiStationCode || "").trim();
  if (
    h &&
    (metric === LANDING_EXPORT_METRIC.PEAK ||
      metric === LANDING_EXPORT_METRIC.MANUAL ||
      metric === LANDING_EXPORT_METRIC.ARBITRAGE ||
      metric === LANDING_EXPORT_METRIC.LOST_SOLAR_7D)
  ) {
    return LANDING_EXPORT_METRIC.MONTHLY_RATES;
  }
  const s = String(inverterSn || "").trim();
  const ub = String(ubetterSn || "").trim();
  if (!s && !h && !ub && metric === LANDING_EXPORT_METRIC.LOST_SOLAR_7D) {
    return LANDING_EXPORT_METRIC.MONTHLY_RATES;
  }
  return metric;
}

function readLandingExportMetricFromUrl(
  inverterSn,
  huaweiStationCode,
  evPortsAcdc,
  ubetterSn = "",
) {
  try {
    const u = new URLSearchParams(window.location.search);
    let raw = "";
    for (const k of LANDING_EXPORT_METRIC_URL_KEYS) {
      const v = u.get(k);
      if (v != null && String(v).trim()) {
        raw = String(v).trim().toLowerCase();
        break;
      }
    }
    if (!raw || !LANDING_EXPORT_METRIC_VALUES.has(raw)) return null;
    return normalizeLandingExportMetricForContext(
      raw,
      inverterSn,
      huaweiStationCode,
      evPortsAcdc,
      ubetterSn,
    );
  } catch {
    return null;
  }
}

function replaceLandingExportMetricInUrl(metric) {
  try {
    const u = new URL(window.location.href);
    u.searchParams.delete("landingExport");
    if (
      metric === LANDING_EXPORT_METRIC.TOTAL ||
      metric === LANDING_EXPORT_METRIC.MONTHLY_RATES
    ) {
      u.searchParams.delete("exportMetric");
    } else {
      u.searchParams.set("exportMetric", metric);
    }
    window.history.replaceState({}, "", u);
  } catch {
    /* ignore */
  }
}

function readStoredLandingExportMetric(inverterSn, huaweiStationCode) {
  try {
    let raw = localStorage.getItem(LANDING_EXPORT_METRIC_STORAGE_GLOBAL);
    if (!raw) {
      for (const legacyKey of LANDING_EXPORT_METRIC_STORAGE_LEGACY_KEYS) {
        const prev = localStorage.getItem(legacyKey);
        if (prev && LANDING_EXPORT_METRIC_VALUES.has(prev)) {
          raw = prev;
          break;
        }
      }
      const s = String(inverterSn || "").trim();
      const h = String(huaweiStationCode || "").trim();
      const legacyDevice = h
        ? localStorage.getItem(`pf-landing-export-metric-v1-huawei-${h}`)
        : s
          ? localStorage.getItem(`pf-landing-export-metric-v1-${s}`)
          : null;
      const legacyFleet = localStorage.getItem(
        "pf-landing-export-metric-v1-fleet",
      );
      raw = raw || legacyDevice || legacyFleet || "";
    }
    if (raw && LANDING_EXPORT_METRIC_VALUES.has(raw)) {
      const metric = normalizeLandingExportMetricForContext(
        landingExportMetricFromStoredRaw(raw),
        inverterSn,
        huaweiStationCode,
        null,
        "",
      );
      if (PERSISTED_LANDING_EXPORT_METRICS.has(metric)) {
        return metric;
      }
      try {
        localStorage.setItem(
          LANDING_EXPORT_METRIC_STORAGE_GLOBAL,
          defaultLandingExportMetric(),
        );
      } catch {
        /* ignore */
      }
    }
  } catch {
    /* ignore */
  }
  return defaultLandingExportMetric();
}

function writeStoredLandingExportMetric(inverterSn, huaweiStationCode, value) {
  if (!LANDING_EXPORT_METRIC_VALUES.has(value)) return;
  try {
    localStorage.setItem(LANDING_EXPORT_METRIC_STORAGE_GLOBAL, value);
  } catch {
    /* ignore */
  }
}

/** Average known SoC across a merged Deye row (all cluster serials with a finite reading). */
function averageFiniteSocForDeyeRow(row, socBySn) {
  if (!row || !socBySn) return null;
  const rep = String(row.representativeSn || "").trim();
  const sns = Array.isArray(row.clusterSns)
    ? row.clusterSns.map((s) => String(s || "").trim()).filter(Boolean)
    : [];
  const order = [...new Set(rep ? [rep, ...sns] : sns)];
  let sum = 0;
  let n = 0;
  for (const s of order) {
    const v = socBySn[s];
    if (v != null && Number.isFinite(Number(v))) {
      sum += Number(v);
      n += 1;
    }
  }
  return n > 0 ? sum / n : null;
}

/** @deprecated Prefer averageFiniteSocForDeyeRow — kept name used by older call sites. */
function firstFiniteSocForDeyeRow(row, socBySn) {
  return averageFiniteSocForDeyeRow(row, socBySn);
}

/** Append localized unit for landing export counters (skip placeholders). Approximate (~). */
function formatLandingKwhCounterText(displayText, t) {
  const s = displayText == null ? "" : String(displayText).trim();
  if (!s || s === "—" || s === "…") return s || "—";
  if (s.startsWith("~")) return `${s} ${t("powerFlowLandingKwhUnit")}`;
  return `~ ${s} ${t("powerFlowLandingKwhUnit")}`;
}

function pfNodeValueClass(pending, offline = false) {
  const parts = ["pf-node-value"];
  if (pending) parts.push("pf-node-value--pending");
  if (offline) parts.push("pf-node-value--offline");
  return parts.join(" ");
}

/** Two lines on a narrow node: status, then compact age. Dropdown stays one line. */
function InverterOfflineLabel({ collectionTimeSec, t }) {
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    setNowMs(Date.now());
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, [collectionTimeSec]);
  const age = formatInverterOfflineAge(collectionTimeSec, nowMs, t);
  return (
    <>
      {t("inverterOffline")}
      {age ? (
        <>
          <br />
          {age}
        </>
      ) : null}
    </>
  );
}

/** Ticks once a second so "updated N secs ago" stays current without re-rendering the page. */
function InverterUpdatedAgo({ collectionTimeSec, t, variant = "graph" }) {
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    if (collectionTimeSec == null) return undefined;
    setNowMs(Date.now());
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, [collectionTimeSec]);
  if (collectionTimeSec == null) return null;
  const text = formatInverterUpdatedAgo(collectionTimeSec, nowMs, t);
  if (!text) return null;
  if (variant === "popup") {
    return <div className="pf-node-popup-updated">{text}</div>;
  }
  return (
    <div className="pf-graph-updated" id="pf-graph-updated">
      {text}
    </div>
  );
}

/** Unix seconds for the Huawei sample. Falls back to cacheAgeSec measured at response time. */
function huaweiCollectionTimeSec(data) {
  const ct = Number(data?.collectionTime);
  if (Number.isFinite(ct) && ct > 1_000_000_000) return ct;
  const age = Number(data?.cacheAgeSec);
  if (Number.isFinite(age) && age >= 0)
    return Math.floor(Date.now() / 1000 - age);
  return null;
}

/** Huawei node: show the last sample (age is printed separately). Missing watts stay an em dash. */
function formatHuaweiPowerFlowNodeValue(loading, watts, t, bcp47) {
  if (watts != null && Number.isFinite(watts))
    return formatPower(watts, t, bcp47);
  if (loading) return "…";
  return formatPower(null, t, bcp47);
}

/**
 * Total export counter: plain sum from API ``totalExportKwh`` (all 5‑min samples with grid export).
 * Not derived from peak-DAM or manual-discharge session rows.
 */
function formatLandingTotalExportSamplesKwh(totalExportKwh, bcp47) {
  const fmtKwh = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 0,
  });
  if (totalExportKwh != null && Number.isFinite(Number(totalExportKwh))) {
    return fmtKwh.format(Number(totalExportKwh));
  }
  return "—";
}

/** kWh suffix for export metrics; currency values are already formatted via Intl. */
function formatLandingMetricCounterText(displayText, t, valueIsCurrency) {
  if (valueIsCurrency) {
    const s = displayText == null ? "" : String(displayText).trim();
    if (!s || s === "—" || s === "…") return s || "—";
    return s;
  }
  return formatLandingKwhCounterText(displayText, t);
}

function landingRetailUahPerKwh(damAvgUahPerKwh) {
  const x = Number(damAvgUahPerKwh);
  if (!Number.isFinite(x)) return null;
  return (
    (x + LANDING_TARIFF_DISTRIBUTION_UAH_PER_KWH) *
    LANDING_TARIFF_VAT_MULTIPLIER
  );
}

/** Kyiv calendar month label for monthly-rates pill: MM.yy (e.g. 05.26). */
function formatKyivMonthYearMmYy(year, month) {
  const y = Number(year);
  const m = Number(month);
  if (!Number.isFinite(y) || !Number.isFinite(m) || m < 1 || m > 12) return "";
  const yy = ((y % 100) + 100) % 100;
  return `${String(m).padStart(2, "0")}.${String(yy).padStart(2, "0")}`;
}

/** MoM % for displayed retail vs previous calendar month (device import-weighted or fleet DAM). */
function landingMonthlyRatesMom(dam, retailCurrent, bcp47, isDeviceScope) {
  if (retailCurrent == null || !Number.isFinite(retailCurrent)) {
    return null;
  }
  let retailPrev = null;
  if (isDeviceScope) {
    const prevW = dam?.prevMonthDeviceImportWeightedAvgDamUahPerKwh;
    if (prevW != null && Number.isFinite(Number(prevW))) {
      retailPrev = landingRetailUahPerKwh(Number(prevW));
    }
  }
  if (retailPrev == null && dam?.prevAvgUahPerKwh != null) {
    retailPrev = landingRetailUahPerKwh(dam.prevAvgUahPerKwh);
  }
  if (retailPrev == null || retailPrev <= 1e-6) return null;
  const pct = ((retailCurrent - retailPrev) / retailPrev) * 100;
  if (!Number.isFinite(pct)) return null;
  const fmtPct = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  });
  const deltaStr = `${pct > 0 ? "+" : ""}${fmtPct.format(pct)}%`;
  let prevMonthLabel = "";
  const prevStart = dam.prevMonthStart;
  if (prevStart) {
    const [py, pm] = prevStart.split("-").map(Number);
    prevMonthLabel = formatKyivMonthYearMmYy(py, pm);
  }
  return { deltaPct: pct, deltaStr, prevMonthLabel };
}

/** % vs average calendar DAM (device: retail vs DAM+dist+VAT; fleet: retail vs raw DAM UAH/kWh). */
function landingMonthlyRatesVsAvgDam(dam, retailCurrent, bcp47, isDeviceScope) {
  const damAvg = dam?.currentAvgUahPerKwh;
  if (
    damAvg == null ||
    !Number.isFinite(Number(damAvg)) ||
    retailCurrent == null
  )
    return null;
  const baseline = isDeviceScope
    ? landingRetailUahPerKwh(Number(damAvg))
    : Number(damAvg);
  if (baseline == null || !Number.isFinite(baseline) || baseline <= 1e-6)
    return null;
  const pct = ((retailCurrent - baseline) / baseline) * 100;
  if (!Number.isFinite(pct) || Math.abs(pct) < 0.05) return null;
  const fmtPct = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  });
  const deltaStr = `${pct > 0 ? "+" : ""}${fmtPct.format(pct)}`;
  return { deltaPct: pct, deltaStr };
}

function landingTotalsIsDeviceRateScope(landingTotals) {
  const s = landingTotals?.exportScope;
  return (
    s === "device" ||
    s === "huawei" ||
    s === "ubetter" ||
    s === "ev_ports" ||
    s === "gridlab" ||
    s === "plant"
  );
}

/** Retail tariff for landing monthly-rates (device import-weighted or fleet DAM average). */
function landingMonthlyRatesRetailFromTotals(landingTotals) {
  if (!landingTotals?.ok) return null;
  const dam = landingTotals.dam;
  if (!dam?.configured || !dam.currentMonthStart) return null;
  const isDeviceScope = landingTotalsIsDeviceRateScope(landingTotals);
  let damAvg = dam.currentAvgUahPerKwh;
  const personal = dam.currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd;
  if (isDeviceScope && personal != null && Number.isFinite(Number(personal))) {
    damAvg = Number(personal);
  }
  const retail = landingRetailUahPerKwh(damAvg);
  if (retail == null || !Number.isFinite(retail)) return null;
  return { dam, retail, isDeviceScope };
}

/** MoM % for export-weighted DAM UAH/kWh (no retail markup). */
function landingExportRatesMom(dam, rateCurrent, bcp47, isDeviceScope) {
  if (rateCurrent == null || !Number.isFinite(rateCurrent)) return null;
  let ratePrev = null;
  if (isDeviceScope) {
    const prevW = dam?.prevMonthDeviceExportWeightedAvgDamUahPerKwh;
    if (prevW != null && Number.isFinite(Number(prevW))) {
      ratePrev = Number(prevW);
    }
  }
  if (ratePrev == null && dam?.prevAvgUahPerKwh != null) {
    ratePrev = Number(dam.prevAvgUahPerKwh);
  }
  if (ratePrev == null || ratePrev <= 1e-6) return null;
  const pct = ((rateCurrent - ratePrev) / ratePrev) * 100;
  if (!Number.isFinite(pct)) return null;
  const fmtPct = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  });
  const deltaStr = `${pct > 0 ? "+" : ""}${fmtPct.format(pct)}%`;
  let prevMonthLabel = "";
  const prevStart = dam.prevMonthStart;
  if (prevStart) {
    const [py, pm] = prevStart.split("-").map(Number);
    prevMonthLabel = formatKyivMonthYearMmYy(py, pm);
  }
  return { deltaPct: pct, deltaStr, prevMonthLabel };
}

/** One-line Grid Balancing MTD for landing (under metric when an inverter is selected). */
function landingGridBalancingSupplement(landingTotals, bcp47) {
  const gb = landingTotals?.gridBalancing;
  if (!landingTotals?.ok || gb?.configured === false) return null;
  const pct = gb?.balancingPctMtd;
  const n = pct != null ? Number(pct) : null;
  if (n == null || !Number.isFinite(n)) return null;
  const fmtPct = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  });
  return {
    pctStr: `${fmtPct.format(n)}%`,
    tier: landingGridBalancingScoreTier(n),
  };
}

/** Device tariff vs calendar DAM retail (Ukraine average) for landing monthly-rates supplement. */
function landingMonthlyRatesTariffVsUkraineSupplement(landingTotals, bcp47) {
  const ctx = landingMonthlyRatesRetailFromTotals(landingTotals);
  if (!ctx?.isDeviceScope) return null;
  const vs = landingMonthlyRatesVsAvgDam(ctx.dam, ctx.retail, bcp47, true);
  const fmtPct = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  });
  if (vs == null) {
    return { kind: "equal" };
  }
  const deltaStr = fmtPct.format(Math.abs(vs.deltaPct));
  if (vs.deltaPct > 0) {
    return { kind: "more", deltaPct: vs.deltaPct, deltaStr };
  }
  return { kind: "less", deltaPct: vs.deltaPct, deltaStr };
}

function TariffVsUkraineMessage({ supplement, t, className, pctClassName }) {
  if (!supplement) return null;
  const pctModifier =
    supplement.kind === "more"
      ? `${pctClassName}--up`
      : supplement.kind === "less"
        ? `${pctClassName}--down`
        : "";
  return (
    <p className={className}>
      {supplement.kind === "equal" ? (
        t("powerFlowLandingTariffVsUkraineEqual")
      ) : supplement.kind === "more" ? (
        <>
          {t("powerFlowLandingTariffVsUkraineMoreBefore")}
          <span
            className={[pctClassName, pctModifier].filter(Boolean).join(" ")}
          >
            {supplement.deltaStr}%
          </span>
          {t("powerFlowLandingTariffVsUkraineMoreAfter")}
        </>
      ) : (
        <>
          {t("powerFlowLandingTariffVsUkraineLessBefore")}
          <span
            className={[pctClassName, pctModifier].filter(Boolean).join(" ")}
          >
            {supplement.deltaStr}%
          </span>
          {t("powerFlowLandingTariffVsUkraineLessAfter")}
        </>
      )}
    </p>
  );
}

function readGeoForEvPorts() {
  return new Promise((resolve) => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      resolve(null);
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lon: p.coords.longitude }),
      () => resolve(null),
      { maximumAge: 300_000, timeout: 8_000 },
    );
  });
}

/** EV port count + dropdown — sits under the EV node on the power-flow graph. */
function EvPortPicker({
  t,
  evPortsUsedCount,
  stationFilter,
  chargingPortsLoading,
  portSelectOptions,
  onStationChange,
}) {
  return (
    <div
      className="pf-ev-port-picker"
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()}
    >
      <span
        className="pf-ev-ports-used-count"
        aria-label={`${t("stationPlaceholder")}: ${evPortsUsedCount} x`}
      >
        {evPortsUsedCount} x
      </span>
      <select
        id="pf-station"
        className="pf-inverter-select pf-header-select--port pf-ev-port-picker__select"
        aria-label={t("stationLabel")}
        title={t("stationPlaceholder")}
        value={stationFilter}
        onChange={onStationChange}
      >
        <option value="">
          {chargingPortsLoading ? "…" : t("stationPlaceholder")}
        </option>
        {groupPortsByLocation(
          portSelectOptions,
          t("adminPlantEvUnknownLocation"),
        ).map(([location, rows]) => (
          <optgroup key={location} label={location}>
            {rows.map((row) => {
              const num = String(row.number);
              const currentKw = formatPowerKwInteger(Number(row.powerWt)) ?? 0;
              const maxKw = formatPowerKwInteger(Number(row.maxPowerWt));
              const maxStr = maxKw != null && maxKw > 0 ? maxKw : "—";
              return (
                <option key={num} value={num}>
                  {t("evPortSelectOptionShort", {
                    number: num,
                    current: currentKw,
                    max: maxStr,
                  })}
                </option>
              );
            })}
          </optgroup>
        ))}
      </select>
    </div>
  );
}

function EvNodeWithPortPicker({ kioskMode, evNode, picker }) {
  return (
    <div className="pf-node-ev-stack" data-pos="right-bottom">
      {evNode}
      {!kioskMode ? picker : null}
    </div>
  );
}

const LANDING_MONTHLY_RATES_WRAP_CLASS =
  "pf-landing-totals__counter-wrap pf-landing-totals__counter-wrap--monthly-rates";
const LANDING_MONTHLY_RATES_COUNTER_CLASS =
  "pf-landing-totals__counter pf-landing-totals__counter--monthly-rates";

/** Counter model for landing «Monthly rates» — rate+₴ in pill; month, unit, MoM outside. */
function formatLandingMonthlyRatesMetric(landingTotals, bcp47, t) {
  const unitSuffix = t("powerFlowLandingMonthlyRatesUnit");
  const base = {
    monthlyRatesLayout: true,
    unitSuffix,
    wrapClass: LANDING_MONTHLY_RATES_WRAP_CLASS,
    counterClass: LANDING_MONTHLY_RATES_COUNTER_CLASS,
    valueIsCurrency: true,
  };
  if (!landingTotals?.ok) {
    return {
      ...base,
      monthLabel: "",
      rateInBox: "…",
      title: t("powerFlowLandingMonthlyRatesHint"),
      counterAria: t("powerFlowLandingMonthlyRatesHint"),
      monthlyRatesMom: null,
    };
  }
  const dam = landingTotals.dam;
  const fmtRate = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 2,
    minimumFractionDigits: 2,
  });
  if (!dam?.configured || !dam.currentMonthStart) {
    return {
      ...base,
      monthLabel: "",
      rateInBox: "—",
      title: t("powerFlowLandingMonthlyRatesHint"),
      counterAria: t("powerFlowLandingMonthlyRatesHint"),
      monthlyRatesMom: null,
    };
  }
  const [cy, cm] = dam.currentMonthStart.split("-").map(Number);
  const curMonth = formatKyivMonthYearMmYy(cy, cm);
  const isDeviceScope = landingTotalsIsDeviceRateScope(landingTotals);
  let damAvg = dam.currentAvgUahPerKwh;
  const personal = dam.currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd;
  if (isDeviceScope && personal != null && Number.isFinite(Number(personal))) {
    damAvg = Number(personal);
  } else if (landingTotals.exportScope === "ev_ports") {
    return {
      ...base,
      monthLabel: curMonth,
      rateInBox: "—",
      title: t("powerFlowLandingMonthlyRatesHintEvPorts"),
      counterAria: t("powerFlowLandingMonthlyRatesHintEvPorts"),
      monthlyRatesMom: null,
    };
  }
  const retail = landingRetailUahPerKwh(damAvg);
  const rate = retail != null ? fmtRate.format(retail) : "—";
  const monthlyRatesMom =
    retail != null
      ? landingMonthlyRatesMom(dam, retail, bcp47, isDeviceScope)
      : null;
  let hintKey = isDeviceScope
    ? "powerFlowLandingMonthlyRatesHintDevice"
    : "powerFlowLandingMonthlyRatesHint";
  if (landingTotals.exportScope === "ev_ports") {
    hintKey = "powerFlowLandingMonthlyRatesHintEvPorts";
  }
  return {
    ...base,
    monthLabel: curMonth,
    rateInBox: rate,
    title: t(hintKey),
    counterAria: t("powerFlowLandingMonthlyRatesCounterAria", {
      month: curMonth,
      rate,
    }),
    monthlyRatesMom,
  };
}

/** Export metric: MTD export-weighted DAM UAH/kWh (same chrome as Import / monthly rates). */
function formatLandingExportRatesMetric(landingTotals, bcp47, t) {
  const unitSuffix = t("powerFlowLandingMonthlyRatesUnit");
  const base = {
    monthlyRatesLayout: true,
    exportRatesLayout: true,
    unitSuffix,
    wrapClass: LANDING_MONTHLY_RATES_WRAP_CLASS,
    counterClass: LANDING_MONTHLY_RATES_COUNTER_CLASS,
    valueIsCurrency: true,
  };
  const hintFleet = t("powerFlowLandingExportRatesHintFleet");
  const hintDevice = t("powerFlowLandingExportRatesHintDevice");
  if (!landingTotals?.ok) {
    return {
      ...base,
      monthLabel: "",
      rateInBox: "…",
      title: hintDevice,
      counterAria: hintDevice,
      monthlyRatesMom: null,
    };
  }
  const dam = landingTotals.dam;
  const fmtRate = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 2,
    minimumFractionDigits: 2,
  });
  if (!dam?.configured || !dam.currentMonthStart) {
    return {
      ...base,
      monthLabel: "",
      rateInBox: "—",
      title: hintDevice,
      counterAria: hintDevice,
      monthlyRatesMom: null,
    };
  }
  const [cy, cm] = dam.currentMonthStart.split("-").map(Number);
  const curMonth = formatKyivMonthYearMmYy(cy, cm);
  const isDeviceScope = landingTotalsIsDeviceRateScope(landingTotals);
  let rateNum = null;
  if (isDeviceScope) {
    const personal = dam.currentMonthDeviceExportWeightedAvgDamUahPerKwhMtd;
    if (personal != null && Number.isFinite(Number(personal))) {
      rateNum = Number(personal);
    }
  } else if (
    dam.currentAvgUahPerKwh != null &&
    Number.isFinite(Number(dam.currentAvgUahPerKwh))
  ) {
    rateNum = Number(dam.currentAvgUahPerKwh);
  }
  const rate = rateNum != null ? fmtRate.format(rateNum) : "—";
  const monthlyRatesMom =
    rateNum != null
      ? landingExportRatesMom(dam, rateNum, bcp47, isDeviceScope)
      : null;
  const title = isDeviceScope ? hintDevice : hintFleet;
  return {
    ...base,
    monthLabel: curMonth,
    rateInBox: rate,
    title,
    counterAria: t("powerFlowLandingMonthlyRatesCounterAria", {
      month: curMonth,
      rate,
    }),
    monthlyRatesMom,
  };
}

/** Month label + neon pill (rate ₴) + unit suffix + optional MoM outside the pill. */
function LandingMonthlyRatesDisplay({
  display,
  t,
  asButton,
  chartAria,
  onChartOpen,
}) {
  const rateText = t("powerFlowLandingMonthlyRatesCounterInBox", {
    rate: display.rateInBox ?? "—",
  });
  const inBox = (
    <div className="pf-landing-totals__counter-scroll">
      <PfScrollNumber
        direction="up"
        duration={0.32}
        ease={[0.33, 0, 0.2, 1]}
        className={display.counterClass}
        numberStyle={{ letterSpacing: "0.03em" }}
      >
        {formatLandingMetricCounterText(rateText, t, true)}
      </PfScrollNumber>
    </div>
  );
  const wrapClass = asButton
    ? `${display.wrapClass} pf-landing-totals__counter-wrap--export-chart-trigger`
    : display.wrapClass;
  const aria = display.counterAria || display.title || undefined;
  const box = asButton ? (
    <button
      type="button"
      className={wrapClass}
      aria-label={chartAria || aria}
      onClick={onChartOpen}
    >
      {inBox}
    </button>
  ) : (
    <div className={wrapClass} aria-label={aria}>
      {inBox}
    </div>
  );
  function monthlyRatesMomBadge(mom, labelKey, labelParams) {
    if (mom == null) return null;
    return (
      <span
        className={
          mom.deltaPct > 0
            ? "pf-landing-totals__monthly-rates-mom-out pf-landing-totals__monthly-rates-mom-out--up"
            : mom.deltaPct < 0
              ? "pf-landing-totals__monthly-rates-mom-out pf-landing-totals__monthly-rates-mom-out--down"
              : "pf-landing-totals__monthly-rates-mom-out pf-landing-totals__monthly-rates-mom-out--flat"
        }
      >
        {t(labelKey, labelParams)}
      </span>
    );
  }
  const mom = monthlyRatesMomBadge(
    display.monthlyRatesMom,
    "powerFlowLandingMonthlyRatesMom",
    {
      delta: display.monthlyRatesMom?.deltaStr,
      prevMonth: display.monthlyRatesMom?.prevMonthLabel,
    },
  );
  return (
    <>
      {display.monthLabel ? (
        <span className="pf-landing-totals__monthly-rates-month">
          {display.monthLabel}
        </span>
      ) : null}
      {box}
      <span className="pf-landing-totals__monthly-rates-unit">
        {display.unitSuffix}
      </span>
      {mom}
    </>
  );
}

/** MoM percentage points for grid-balancing score (Kyiv MTD vs same span in previous month). */
function landingGridBalancingMom(gb, bcp47) {
  const pp = gb?.kyivMonthMomDeltaPp;
  const amY = gb?.kyivMonthMomYear;
  const amM = gb?.kyivMonthMomMonth;
  if (
    typeof pp !== "number" ||
    !Number.isFinite(pp) ||
    typeof amY !== "number" ||
    typeof amM !== "number"
  ) {
    return null;
  }
  const fmtPp = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  });
  const deltaStr = `${pp > 0 ? "+" : ""}${fmtPp.format(pp)}`;
  const amPct = pp;
  const prevStart = gb?.prevMonthStart;
  let prevMonthLabel = "";
  if (prevStart) {
    const [py, pm] = prevStart.split("-").map(Number);
    prevMonthLabel = formatKyivMonthYearMmYy(py, pm);
  } else if (amM >= 1 && amM <= 12) {
    const pm = amM === 1 ? 12 : amM - 1;
    const py = amM === 1 ? amY - 1 : amY;
    prevMonthLabel = formatKyivMonthYearMmYy(py, pm);
  }
  return { deltaPct: amPct, deltaStr, prevMonthLabel };
}

const LANDING_GRID_BALANCING_WRAP_CLASS =
  "pf-landing-totals__counter-wrap pf-landing-totals__counter-wrap--monthly-rates pf-landing-totals__counter-wrap--grid-balancing";
const LANDING_GRID_BALANCING_COUNTER_CLASS =
  "pf-landing-totals__counter pf-landing-totals__counter--monthly-rates pf-landing-totals__counter--grid-balancing";

function formatLandingGridBalancingPct(pct, bcp47) {
  const n = pct != null ? Number(pct) : null;
  if (n == null || !Number.isFinite(n)) return "—";
  const fmt = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  });
  return `${fmt.format(n)}%`;
}

/** Grid-balancing score color tier: &lt;20 red, &lt;60 yellow, else green (up to 100%). */
function landingGridBalancingScoreTier(pct) {
  const n = pct != null ? Number(pct) : null;
  if (n == null || !Number.isFinite(n)) return null;
  if (n < 20) return "low";
  if (n < 60) return "mid";
  return "high";
}

function landingGridBalancingCounterClass(tier) {
  const base = LANDING_GRID_BALANCING_COUNTER_CLASS;
  if (!tier) return base;
  return `${base} pf-landing-totals__counter--grid-balancing--${tier}`;
}

function formatLandingGridBalancingMetric(landingTotals, bcp47, t) {
  const base = {
    monthlyRatesLayout: true,
    unitSuffix: "",
    wrapClass: LANDING_GRID_BALANCING_WRAP_CLASS,
    counterClass: LANDING_GRID_BALANCING_COUNTER_CLASS,
  };
  const gb = landingTotals?.gridBalancing;
  if (!landingTotals?.ok || gb?.configured === false) {
    return {
      ...base,
      text: "—",
      rateInBox: "—",
      monthLabel: "",
      title: t("powerFlowLandingGridBalancingHint"),
      counterAria: t("powerFlowLandingGridBalancingHint"),
      monthlyRatesMom: null,
    };
  }
  const dam = landingTotals.dam;
  let curMonth = "";
  if (dam?.currentMonthStart) {
    const [cy, cm] = dam.currentMonthStart.split("-").map(Number);
    curMonth = formatKyivMonthYearMmYy(cy, cm);
  } else if (gb?.kyivMonthMomYear != null && gb?.kyivMonthMomMonth != null) {
    curMonth = formatKyivMonthYearMmYy(
      gb.kyivMonthMomYear,
      gb.kyivMonthMomMonth,
    );
  }
  const pctRaw = gb?.balancingPctMtd;
  const pctStr = formatLandingGridBalancingPct(pctRaw, bcp47);
  const scoreTier = landingGridBalancingScoreTier(pctRaw);
  const scopeFleet = landingTotals.exportScope === "fleet";
  const hintKey = scopeFleet
    ? "powerFlowLandingGridBalancingHintFleet"
    : "powerFlowLandingGridBalancingHint";
  const mom = landingGridBalancingMom(
    { ...gb, prevMonthStart: dam?.prevMonthStart },
    bcp47,
  );
  return {
    ...base,
    text: pctStr,
    rateInBox: pctStr,
    monthLabel: curMonth,
    counterClass: landingGridBalancingCounterClass(scoreTier),
    title: t(hintKey),
    counterAria: t("powerFlowLandingGridBalancingCounterAria", {
      month: curMonth,
      pct: pctStr.replace("%", ""),
    }),
    monthlyRatesMom: mom,
  };
}

/** Same layout as monthly rates; % in the pill. */
function LandingGridBalancingDisplay({
  display,
  t,
  asButton,
  chartAria,
  onChartOpen,
}) {
  const pctText = display.rateInBox ?? "—";
  const inBox = (
    <div className="pf-landing-totals__counter-scroll">
      <PfScrollNumber
        direction="up"
        duration={0.32}
        ease={[0.33, 0, 0.2, 1]}
        className={display.counterClass}
        numberStyle={{ letterSpacing: "0.03em" }}
      >
        {formatLandingMetricCounterText(pctText, t, true)}
      </PfScrollNumber>
    </div>
  );
  const wrapClass = asButton
    ? `${display.wrapClass} pf-landing-totals__counter-wrap--export-chart-trigger`
    : display.wrapClass;
  const aria = display.counterAria || display.title || undefined;
  const box = asButton ? (
    <button
      type="button"
      className={wrapClass}
      aria-label={chartAria || aria}
      onClick={onChartOpen}
    >
      {inBox}
    </button>
  ) : (
    <div className={wrapClass} aria-label={aria}>
      {inBox}
    </div>
  );
  const mom =
    display.monthlyRatesMom != null ? (
      <span
        className={
          display.monthlyRatesMom.deltaPct > 0
            ? "pf-landing-totals__monthly-rates-mom-out pf-landing-totals__grid-balancing-mom-out--up"
            : display.monthlyRatesMom.deltaPct < 0
              ? "pf-landing-totals__monthly-rates-mom-out pf-landing-totals__grid-balancing-mom-out--down"
              : "pf-landing-totals__monthly-rates-mom-out pf-landing-totals__monthly-rates-mom-out--flat"
        }
      >
        {t("powerFlowLandingGridBalancingMom", {
          delta: display.monthlyRatesMom.deltaStr,
          prevMonth: display.monthlyRatesMom.prevMonthLabel,
        })}
      </span>
    ) : null;
  return (
    <>
      {display.monthLabel ? (
        <span className="pf-landing-totals__monthly-rates-month">
          {display.monthLabel}
        </span>
      ) : null}
      {box}
      {mom}
    </>
  );
}

/**
 * Power-weighted mean UAH/kWh from active EV sessions (charging-ports items).
 * ``costPerKwt`` is kopecks/kWh (see 220-km ChargingPage: UAH/kWh = costPerKwt/100).
 * Weights by live ``powerWt`` (W); sessions without power fall back to a simple mean.
 */
function volumeWeightedActiveEvSessionTariffUahPerKwh(items) {
  if (!Array.isArray(items) || items.length === 0) return null;
  let wsum = 0;
  let wtot = 0;
  const unweighted = [];
  for (const it of items) {
    const ck = Number(it?.costPerKwt);
    if (!Number.isFinite(ck) || ck <= 0) continue;
    const uah = ck / 100.0;
    const pw = Number(it?.powerWt);
    if (Number.isFinite(pw) && pw > 0) {
      wsum += uah * pw;
      wtot += pw;
    } else {
      unweighted.push(uah);
    }
  }
  if (wtot > 1e-6) return wsum / wtot;
  if (unweighted.length > 0) {
    return unweighted.reduce((a, b) => a + b, 0) / unweighted.length;
  }
  return null;
}

/** UAH/kWh from charging-port row or station-status enrich (``costPerKwt`` = kopecks/kWh). */
function tariffUahPerKwhFromPortRow(row) {
  if (!row || typeof row !== "object") return null;
  const ck = Number(row.costPerKwt);
  if (Number.isFinite(ck) && ck > 0) return ck / 100.0;
  const direct = Number(row.tariffUahPerKwh);
  if (Number.isFinite(direct) && direct > 0) return direct;
  return null;
}

/** Fleet totals block: kWh exported + DAM tariff line (Kyiv current month vs previous month). */
function formatLandingTotalsDisplay(landingTotals, bcp47, t) {
  if (!landingTotals?.ok) return null;
  const fmtKwh = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 0,
  });
  const fmtUah = new Intl.NumberFormat(bcp47, {
    style: "currency",
    currency: "UAH",
    maximumFractionDigits: 3,
    minimumFractionDigits: 3,
  });
  const fmtRate = new Intl.NumberFormat(bcp47, {
    maximumFractionDigits: 3,
    minimumFractionDigits: 3,
  });
  const arbRaw = landingTotals.arbitrageRevenueUah;
  let arbitrage = null;
  if (typeof arbRaw === "number" && Number.isFinite(arbRaw) && arbRaw > 0) {
    const amPct = landingTotals.arbitrageKyivMonthMomPct;
    const amY = landingTotals.arbitrageKyivMonthMomYear;
    const amM = landingTotals.arbitrageKyivMonthMomMonth;
    let mom = null;
    if (
      typeof amPct === "number" &&
      Number.isFinite(amPct) &&
      typeof amY === "number" &&
      typeof amM === "number" &&
      amY >= 2000 &&
      amM >= 1 &&
      amM <= 12
    ) {
      const fmtPct = new Intl.NumberFormat(bcp47, {
        maximumFractionDigits: 1,
        minimumFractionDigits: 1,
      });
      const deltaStr = `${amPct > 0 ? "+" : ""}${fmtPct.format(amPct)}%`;
      const bcp47Lower = String(bcp47 || "").toLowerCase();
      const isUk = bcp47Lower === "uk" || bcp47Lower.startsWith("uk-");
      let monthLabel;
      if (isUk && amM >= 1 && amM <= 12) {
        const sh = UK_MONTH_SHORT[amM];
        monthLabel = sh
          ? sh.charAt(0).toUpperCase() + sh.slice(1)
          : String(amM);
      } else {
        monthLabel = new Intl.DateTimeFormat(bcp47, {
          month: "short",
          timeZone: "Europe/Kyiv",
        }).format(new Date(Date.UTC(amY, amM - 1, 15, 12, 0, 0)));
        if (monthLabel.length > 0) {
          monthLabel = monthLabel.charAt(0).toUpperCase() + monthLabel.slice(1);
        }
      }
      mom = { deltaPct: amPct, deltaStr, monthLabel };
    }
    arbitrage = { revenueText: fmtUah.format(arbRaw), mom };
  }
  const pds = landingTotals.peakDamLastSession;
  let peakDam = null;
  if (
    pds &&
    typeof pds.exportSessionKwh === "number" &&
    Number.isFinite(pds.exportSessionKwh) &&
    pds.exportSessionKwh > 0
  ) {
    peakDam = {
      exportText: fmtKwh.format(pds.exportSessionKwh),
    };
  }
  const mds = landingTotals.manualDischargeLastSession;
  let manualDischarge = null;
  if (
    mds &&
    typeof mds.exportSessionKwh === "number" &&
    Number.isFinite(mds.exportSessionKwh) &&
    mds.exportSessionKwh > 0
  ) {
    manualDischarge = {
      exportText: fmtKwh.format(mds.exportSessionKwh),
    };
  }
  const dam = landingTotals.dam;
  if (
    dam?.configured &&
    dam.currentAvgUahPerKwh != null &&
    dam.currentMonthStart &&
    dam.prevMonthStart
  ) {
    const monthFmt = new Intl.DateTimeFormat(bcp47, { month: "long" });
    const [cy, cm] = dam.currentMonthStart.split("-").map(Number);
    const [py, pm] = dam.prevMonthStart.split("-").map(Number);
    const bcp47Lower = String(bcp47 || "").toLowerCase();
    const isUk = bcp47Lower === "uk" || bcp47Lower.startsWith("uk-");
    let curMonth;
    let prevMonth;
    if (isUk && cm >= 1 && cm <= 12 && pm >= 1 && pm <= 12) {
      const acc = UK_MONTH_ACCUSATIVE[cm];
      const ins = UK_MONTH_INSTRUMENTAL[pm];
      curMonth = acc ? acc.charAt(0).toUpperCase() + acc.slice(1) : acc;
      prevMonth = ins ? ins.charAt(0).toUpperCase() + ins.slice(1) : ins;
    } else {
      curMonth = monthFmt.format(new Date(cy, cm - 1, 15));
      prevMonth = monthFmt.format(new Date(py, pm - 1, 15));
    }
    const retailCurrent = landingRetailUahPerKwh(dam.currentAvgUahPerKwh);
    const retailPrev = landingRetailUahPerKwh(dam.prevAvgUahPerKwh);
    const rate = retailCurrent != null ? fmtRate.format(retailCurrent) : "—";
    const isDeviceScope =
      landingTotals.exportScope === "device" ||
      landingTotals.exportScope === "huawei" ||
      landingTotals.exportScope === "ev_ports" ||
      landingTotals.exportScope === "gridlab";
    const personalDamWavg =
      dam.currentMonthDeviceImportWeightedAvgDamUahPerKwhMtd;
    let damTariffLine = null;
    if (
      isDeviceScope &&
      personalDamWavg != null &&
      Number.isFinite(Number(personalDamWavg))
    ) {
      const retailPersonal = landingRetailUahPerKwh(Number(personalDamWavg));
      if (retailPersonal != null) {
        damTariffLine = t("powerFlowLandingDamTariffLine", {
          month: curMonth,
          rate: fmtRate.format(retailPersonal),
        });
      }
    }
    if (
      dam.prevAvgUahPerKwh != null &&
      retailCurrent != null &&
      retailPrev != null &&
      retailPrev > 0
    ) {
      const pct = ((retailCurrent - retailPrev) / retailPrev) * 100;
      const deltaStr = `${pct > 0 ? "+" : ""}${pct.toFixed(1)}%`;
      return {
        tariffLine: null,
        tariffCompare: {
          lead: t("powerFlowLandingTariffLineLead", { month: curMonth, rate }),
          deltaPct: pct,
          deltaStr,
          tail: t("powerFlowLandingTariffLineTail", { prevMonth }),
        },
        damTariffLine,
        peakDam,
        manualDischarge,
        arbitrage,
      };
    }
    return {
      tariffLine: t("powerFlowLandingTariffPartial", { month: curMonth, rate }),
      tariffCompare: null,
      damTariffLine,
      peakDam,
      manualDischarge,
      arbitrage,
    };
  }
  return {
    tariffLine: t("powerFlowLandingTariffUnavailable"),
    tariffCompare: null,
    damTariffLine: null,
    peakDam,
    manualDischarge,
    arbitrage,
  };
}

/** Target SoC (%) after discharge, descending: 5% steps from 95 to 0, plus 1%. */
const DISCHARGE_TARGET_SOC_OPTIONS = Object.freeze(
  Array.from({ length: 20 }, (_, i) => 95 - i * 5).flatMap((n) =>
    n === 0 ? [1, 0] : [n],
  ),
);

function peakPrefDischargePctForApi(pct) {
  return normalizeDischargeSocDeltaPct(pct);
}

/** SoC drop (percentage points) sent to POST /api/deye/discharge-2pct from current SoC to target floor. */
function effectiveDischargeDeltaForApi(targetSocPct, currentSoc) {
  const c = Number(currentSoc);
  const t = Math.round(Number(targetSocPct));
  if (!Number.isFinite(c) || !Number.isFinite(t)) return 2;
  const d = Math.round(c - t);
  return Math.min(100, Math.max(1, d));
}

function integerKwOptions(ratedPowerW, extraWatts) {
  const rated = Number(ratedPowerW);
  const ratedKw =
    Number.isFinite(rated) && rated >= 500
      ? Math.max(1, Math.round(rated / 1000))
      : 0;
  const extraWattsN = Number(extraWatts);
  const extraKw = Number.isFinite(extraWattsN)
    ? Math.max(0, Math.round(extraWattsN / 1000))
    : 0;
  const cap = Math.min(200, Math.max(ratedKw, 0));
  const options = [];
  for (let kw = 1; kw <= cap; kw += 1) options.push(kw);
  if (extraKw >= 1 && extraKw <= 200 && !options.includes(extraKw)) {
    options.push(extraKw);
    options.sort((a, b) => a - b);
  }
  return options;
}

/** 1 kW steps that become a legal, distinct battery current at this voltage. */
function batteryKwOptions(ratedPowerW, voltageV, extraWatts) {
  const voltage = Number(voltageV);
  const base = integerKwOptions(ratedPowerW, extraWatts);
  if (!Number.isFinite(voltage) || voltage < 40) return [];
  const options = [];
  let prevAmps = null;
  for (const kw of base) {
    const amps = Math.round((kw * 1000) / voltage);
    if (amps < 1 || amps > 1000) continue;
    if (amps === prevAmps) continue;
    prevAmps = amps;
    options.push(kw);
  }
  return options;
}

/** Integer kW of the watts the inverter stored (amps × voltage, or the solar register). */
function storedKwFromWatts(watts) {
  const n = Number(watts);
  if (!Number.isFinite(n) || n <= 0) return "";
  return String(Math.max(1, Math.round(n / 1000)));
}

function withStoredKw(options, kw) {
  const n = Number(kw);
  if (!Number.isFinite(n) || n < 1) return options;
  const rounded = Math.round(n);
  if (options.includes(rounded)) return options;
  return [...options, rounded].sort((a, b) => a - b);
}

function kwInputToAmps(rawKw, voltageV) {
  const kw = Number(
    String(rawKw ?? "")
      .trim()
      .replace(",", "."),
  );
  const voltage = Number(voltageV);
  if (!Number.isFinite(kw) || !Number.isFinite(voltage) || voltage < 40)
    return null;
  return Math.round((kw * 1000) / voltage);
}

/** Show the inverter's stored amps while the kW field still matches the loaded value. */
function toolbarKwChanged(raw, loaded) {
  const text = String(raw ?? "")
    .trim()
    .replace(",", ".");
  const prevText = String(loaded ?? "")
    .trim()
    .replace(",", ".");
  if (text === prevText) return false;
  const n = Number(text);
  const prev = prevText === "" ? null : Number(prevText);
  if (prev == null || !Number.isFinite(prev)) return text !== "";
  if (!Number.isFinite(n)) return true;
  return Math.abs(prev - n) >= 0.05;
}

function limitAmpsToShow(rawKw, loadedKw, loadedAmps, voltageV) {
  const kw = Number(
    String(rawKw ?? "")
      .trim()
      .replace(",", "."),
  );
  const prev = loadedKw == null || loadedKw === "" ? null : Number(loadedKw);
  const amps = Number(loadedAmps);
  if (
    Number.isFinite(kw) &&
    prev != null &&
    Number.isFinite(prev) &&
    Number.isFinite(amps) &&
    Math.abs(prev - kw) < 0.05
  ) {
    return amps;
  }
  return kwInputToAmps(rawKw, voltageV);
}

function normalizeDischargeSocDeltaPct(p) {
  const n = Math.round(Number(p));
  if (!Number.isFinite(n)) return 80;
  if (DISCHARGE_TARGET_SOC_OPTIONS.includes(n)) return n;
  const legacy = { 2: 80, 10: 50, 20: 20, 100: 5 };
  if (legacy[n] != null) return legacy[n];
  return DISCHARGE_TARGET_SOC_OPTIONS.reduce((best, x) =>
    Math.abs(x - n) < Math.abs(best - n) ? x : best,
  );
}

/** Charge rise in percentage points: 5% steps from 5 to 100, plus 2%. */
const CHARGE_SOC_DELTA_OPTIONS = Object.freeze([
  2,
  ...Array.from({ length: 20 }, (_, i) => 5 + i * 5),
]);

function normalizeChargeSocDeltaPct(p) {
  const n = Math.round(Number(p));
  if (!Number.isFinite(n)) return 10;
  if (CHARGE_SOC_DELTA_OPTIONS.includes(n)) return n;
  return CHARGE_SOC_DELTA_OPTIONS.reduce((best, x) =>
    Math.abs(x - n) < Math.abs(best - n) ? x : best,
  );
}

/** Battery SoC row color: &lt;20 red, &lt;70 yellow, else green. */
function essSocBandClassName(pct) {
  const n = Number(pct);
  if (!Number.isFinite(n)) return "";
  if (n < 20) return "pf-ess-soc--low";
  if (n < 70) return "pf-ess-soc--mid";
  return "pf-ess-soc--high";
}

const TOOLBAR_HINT_HOVER_MS = 1000;

/** Hint popup after hover delay (native ``title`` is instant and weak on nested controls). */
function DelayedHintTooltip({ hintText, children }) {
  const tipId = useId();
  const [open, setOpen] = useState(false);
  const [shown, setShown] = useState("");
  const timerRef = useRef(null);
  const hintRef = useRef(hintText);
  hintRef.current = hintText;

  const clearTimer = useCallback(() => {
    if (timerRef.current != null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const onEnter = useCallback(() => {
    clearTimer();
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null;
      setShown(hintRef.current);
      setOpen(true);
    }, TOOLBAR_HINT_HOVER_MS);
  }, [clearTimer]);

  const onLeave = useCallback(() => {
    clearTimer();
    setOpen(false);
  }, [clearTimer]);

  useEffect(() => () => clearTimer(), [clearTimer]);

  return (
    <span
      className="pf-delayed-hint-wrap"
      onMouseEnter={onEnter}
      onMouseLeave={onLeave}
    >
      {open ? (
        <span id={tipId} role="tooltip" className="pf-discharge-go-tooltip">
          {shown}
        </span>
      ) : null}
      {children}
    </span>
  );
}

function MotionDot({ pathD }) {
  return (
    <circle r="5.8" fill="url(#pf-flow-dot-grad)" className="pf-flow-dot">
      <animateMotion
        dur={FLOW_DOT_MOTION_DUR}
        repeatCount="indefinite"
        calcMode="spline"
        keyTimes="0;1"
        keySplines="0.45 0 0.55 1"
        path={pathD}
      />
      <animate
        attributeName="opacity"
        values="0.98;0.98;0"
        keyTimes="0;0.82;1"
        dur={FLOW_DOT_MOTION_DUR}
        repeatCount="indefinite"
      />
    </circle>
  );
}

function formatLandingDropdownUah(value, bcp47) {
  const n = Number(value);
  if (!Number.isFinite(n)) return null;
  try {
    return new Intl.NumberFormat(bcp47, {
      maximumFractionDigits: n >= 100 ? 0 : 1,
      minimumFractionDigits: 0,
    }).format(n);
  } catch {
    return n >= 100 ? String(Math.round(n)) : n.toFixed(1);
  }
}

function LandingExportMetricSelect({
  id,
  value,
  onChange,
  options,
  ariaLabel,
  t,
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);
  const listId = useId();
  const selected = options.find((o) => o.value === value) || options[0];

  useEffect(() => {
    if (!open) return undefined;
    const onDoc = (e) => {
      if (!rootRef.current?.contains(e.target)) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div
      ref={rootRef}
      className={`pf-landing-totals__metric-menu${open ? " pf-landing-totals__metric-menu--open" : ""}`}
    >
      <button
        type="button"
        id={id}
        className="pf-lang-select pf-landing-totals__metric-select pf-landing-totals__metric-select--custom"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="pf-landing-totals__metric-select-label">
          {selected?.label}
        </span>
        {selected?.uahText ? (
          <span
            className={`pf-landing-totals__metric-uah pf-landing-totals__metric-uah--${selected.uahTone || "neutral"}`}
          >
            {selected.uahText} {t("powerFlowPeakHourlyChartYAxisUah")}
          </span>
        ) : null}
      </button>
      {open ? (
        <ul
          id={listId}
          className="pf-landing-totals__metric-menu-list"
          role="listbox"
          aria-labelledby={id}
        >
          {options.map((opt) => {
            const isSelected = opt.value === value;
            return (
              <li key={opt.value} role="presentation">
                <button
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  className={`pf-landing-totals__metric-menu-option${
                    isSelected
                      ? " pf-landing-totals__metric-menu-option--selected"
                      : ""
                  }`}
                  onClick={() => {
                    onChange(opt.value);
                    setOpen(false);
                  }}
                >
                  <span className="pf-landing-totals__metric-menu-option-label">
                    {isSelected ? "✓ " : ""}
                    {opt.label}
                  </span>
                  {opt.uahText ? (
                    <span
                      className={`pf-landing-totals__metric-uah pf-landing-totals__metric-uah--${opt.uahTone || "neutral"}`}
                    >
                      {opt.uahText} {t("powerFlowPeakHourlyChartYAxisUah")}
                    </span>
                  ) : null}
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

function LandingExportMetricCounter({
  display,
  t,
  landingReadOnlyEss,
  showMonthlyRatesChart,
  showMonthlyExportChart,
  showExportHourlyChart,
  landingExportMetric,
  onOpenMonthlyRates,
  onOpenMonthlyExport,
  onOpenExportChart,
}) {
  const { approximateNote } = useKwhCalibration();
  const counterText = formatLandingMetricCounterText(
    display.text,
    t,
    display.valueIsCurrency,
  );
  const showStar =
    !display.valueIsCurrency &&
    counterText &&
    !String(counterText).startsWith("—") &&
    !String(counterText).startsWith("…") &&
    Boolean(approximateNote);

  const counterInner = (
    <div className="pf-landing-totals__counter-scroll">
      <PfScrollNumber
        direction="up"
        duration={0.32}
        ease={[0.33, 0, 0.2, 1]}
        className={display.counterClass}
        numberStyle={{ letterSpacing: "0.05em" }}
      >
        {counterText}
      </PfScrollNumber>
      {showStar ? (
        <sup className="kwh-approx-mark" aria-label={approximateNote}>
          *
        </sup>
      ) : null}
    </div>
  );

  if (
    landingReadOnlyEss &&
    !showMonthlyRatesChart &&
    !showMonthlyExportChart &&
    !showExportHourlyChart
  ) {
    return (
      <div
        className={display.wrapClass}
        aria-label={display.title || undefined}
      >
        {counterInner}
      </div>
    );
  }

  return (
    <button
      type="button"
      className={`${display.wrapClass} pf-landing-totals__counter-wrap--export-chart-trigger`}
      aria-label={
        showMonthlyRatesChart
          ? t("powerFlowMonthlyRatesChartOpenAria")
          : showMonthlyExportChart
            ? t("powerFlowMonthlyExportChartOpenAria")
            : landingExportMetric === LANDING_EXPORT_METRIC.LOST_SOLAR_7D
              ? t("powerFlowLostSolarHourlyChartOpenAria")
              : t("powerFlowPeakHourlyChartOpenAria")
      }
      onClick={() => {
        if (showMonthlyRatesChart) onOpenMonthlyRates();
        else if (showMonthlyExportChart) onOpenMonthlyExport();
        else onOpenExportChart();
      }}
    >
      {counterInner}
    </button>
  );
}

/** Client-side gate: GridLab rows stay out of the source list until this password is entered. */
const GRIDLAB_LIST_PASSWORD = "3759";
/** Ubetter Charge Now / Discharge Now. Same literal as the API gate. */
const UBETTER_COMMAND_PASSWORD = "3759";
/** V2.1 strategies the settings form can write. 2 (test) is not in the contract. */
const UBETTER_STRATEGY_OPTIONS = [0, 1, 3, 4, 5, 6, 7];

function ubetterStrategyWritable(code) {
  return UBETTER_STRATEGY_OPTIONS.includes(Number(code));
}

function ubetterStrategyHasChargePower(code) {
  return [0, 1, 3, 4, 6, 7].includes(Number(code));
}

function ubetterStrategyHasDischargePower(code) {
  return [0, 3, 4, 6, 7].includes(Number(code));
}

function ubetterStrategyChoices(currentCode) {
  const code = Number(currentCode);
  if (!Number.isInteger(code) || UBETTER_STRATEGY_OPTIONS.includes(code)) {
    return UBETTER_STRATEGY_OPTIONS;
  }
  return [...UBETTER_STRATEGY_OPTIONS, code].sort((a, b) => a - b);
}

function ubetterKwText(value, fallback) {
  if (value != null && Number.isFinite(Number(value)))
    return String(Number(value));
  return fallback;
}

function ubetterStrategyOptionLabel(t, code) {
  return `${code} · ${t(`ubetterStrategy${code}`)}`;
}

function ubetterStrategyFormFromLive(live) {
  const view = ubetterStrategyView(live);
  const code =
    view.strategy != null && Number.isFinite(Number(view.strategy))
      ? String(Math.round(Number(view.strategy)))
      : "3";
  return {
    code,
    charge: ubetterKwText(view.chargePower, "50"),
    discharge: ubetterKwText(view.dischargePower, "50"),
    slots: view.slots,
  };
}

function ubetterPowerKwOrNull(raw) {
  const n = Number(
    String(raw ?? "")
      .trim()
      .replace(",", "."),
  );
  if (!Number.isFinite(n) || n <= 0 || n > 500) return null;
  return n;
}

function ubetterPowerPayload(chargeKwRaw, dischargeKwRaw) {
  const payload = {};
  const charge = ubetterPowerKwOrNull(chargeKwRaw);
  const discharge = ubetterPowerKwOrNull(dischargeKwRaw);
  if (charge != null) payload.chargePowerKw = charge;
  if (discharge != null) payload.dischargePowerKw = discharge;
  return payload;
}
const GRIDLAB_LIST_UNLOCK_KEY = "pf-gridlab-list-unlocked";
/** Shown in the field instead of the typed password (iOS reveals the last password character). */
const GRIDLAB_PASSWORD_MASK = "\u2022";

/**
 * The gate input only ever displays mask bullets. Newly typed or pasted characters
 * sit in the edit; map that edit back onto the real password.
 */
function gridlabPasswordFromMaskedEdit(secret, displayed) {
  const previous = GRIDLAB_PASSWORD_MASK.repeat(secret.length);
  let start = 0;
  while (
    start < previous.length &&
    start < displayed.length &&
    previous[start] === displayed[start]
  ) {
    start += 1;
  }
  let endPrev = previous.length;
  let endNext = displayed.length;
  while (
    endPrev > start &&
    endNext > start &&
    previous[endPrev - 1] === displayed[endNext - 1]
  ) {
    endPrev -= 1;
    endNext -= 1;
  }
  const inserted = displayed
    .slice(start, endNext)
    .split(GRIDLAB_PASSWORD_MASK)
    .join("");
  return {
    secret: secret.slice(0, start) + inserted + secret.slice(endPrev),
    caret: start + inserted.length,
  };
}

function readGridlabListUnlocked() {
  try {
    return sessionStorage.getItem(GRIDLAB_LIST_UNLOCK_KEY) === "1";
  } catch {
    return false;
  }
}

export default function PowerFlowPage({
  t,
  getBcp47Locale,
  locale,
  SUPPORTED,
  LOCALE_NAMES,
  onLangSelectChange,
  isDark,
  kioskMode = false,
}) {
  const graphRef = useRef(null);
  const isWideViewport = useMinWidth(KIOSK_WIDE_MIN_PX);
  const [graphWidth, setGraphWidth] = useState(400);
  const [stationFilter, setStationFilter] = useState(() => {
    try {
      return new URLSearchParams(window.location.search).get("station") || "";
    } catch {
      return "";
    }
  });
  const [loadError, setLoadError] = useState("");
  const [realtimePower, setRealtimePower] = useState(null);
  /** Sum of latest /api/deye/ess-power samples across all Deye inverters (no ESS selected). */
  const [fleetDeyeAggregate, setFleetDeyeAggregate] = useState({
    loading: false,
    okResponses: 0,
    pvW: 0,
    gridW: 0,
    batteryW: 0,
    loadW: 0,
  });
  /** Sums from GET /api/huawei/power-flow across all plants (no ESS selected). */
  const [fleetHuaweiAggregate, setFleetHuaweiAggregate] = useState({
    loading: false,
    okResponses: 0,
    pvW: 0,
    loadW: 0,
    batteryW: 0,
  });
  const [minerSnap, setMinerSnap] = useState(null);
  const [minerLoading, setMinerLoading] = useState(true);
  const [inverterRows, setInverterRows] = useState({
    loading: true,
    configured: false,
    items: [],
    error: false,
  });
  const [huaweiRows, setHuaweiRows] = useState({
    loading: true,
    configured: false,
    items: [],
    error: false,
    northboundRateLimited: false,
    authFailed: false,
  });
  const [ubetterRows, setUbetterRows] = useState({
    loading: true,
    configured: false,
    items: [],
    error: false,
    authFailed: false,
  });
  const [gridlabRows, setGridlabRows] = useState({
    loading: true,
    configured: false,
    items: [],
    error: false,
    authFailed: false,
  });
  const [plantRows, setPlantRows] = useState({
    loading: true,
    items: [],
    error: false,
  });
  const [chargingPorts, setChargingPorts] = useState({
    loading: true,
    ok: true,
    items: [],
  });
  const [evPortCatalog, setEvPortCatalog] = useState({
    loading: true,
    items: [],
  });
  /** Charging power (W) from GET /api/b2b/station-status — sum for all inverter-bound ports, else selected port. */
  const [evStationPowerW, setEvStationPowerW] = useState(null);
  const [evStationTariffUahPerKwh, setEvStationTariffUahPerKwh] =
    useState(null);
  const [evStationPowerLoading, setEvStationPowerLoading] = useState(false);
  /** Sum of EV charger power (W) from GET /api/b2b/ev-ports-power when EV DC/AC aggregate source is selected. */
  const [evPortsLive, setEvPortsLive] = useState({
    loading: false,
    powerW: null,
    activeSessions: 0,
    acdc: null,
  });
  /**
   * Fallback: network-wide volume-weighted avg UAH/kWh from GET /api/b2b/charging-network-tariff-avg (past UTC days).
   * EV node prefers live session tariffs from charging-ports when any active job includes costPerKwt.
   */
  const [evChargingNetworkTariff, setEvChargingNetworkTariff] = useState({
    loading: true,
    value: null,
  });
  /** Reference LCOE (UAH/kWh) from GET /api/power-flow/reference-lcoe — illustrative, not site-specific. */
  const [referenceLcoe, setReferenceLcoe] = useState({
    loading: true,
    ok: false,
    solarUahPerKwh: null,
    batteryUahPerKwh: null,
  });
  /** Kyiv-today OREE hourly DAM (UAH/kWh) from GET /api/dam/chart-day — for grid node's current hour. */
  const [damKyivTodayHourly, setDamKyivTodayHourly] = useState({
    loading: true,
    tradeDayIso: null,
    hourlyUahPerKwh: null,
    oreeConfigured: false,
  });
  /** NBU UAH per 1 EUR — Spanish UI converts landing tariffs to EUR. */
  const [eurUahRate, setEurUahRate] = useState(null);
  const [simTick, setSimTick] = useState(0);
  const [deyeMessengerOpen, setDeyeMessengerOpen] = useState(false);

  const closeDeyeMessenger = useCallback(() => {
    setDeyeMessengerOpen(false);
    try {
      if (window.location.hash === "#addInverterToOpenEms") {
        const { pathname, search } = window.location;
        window.history.replaceState(null, "", pathname + (search || ""));
      }
    } catch {
      /* ignore */
    }
  }, []);

  const bcp47 = getBcp47Locale();
  const inverterSocFmt = useMemo(
    () =>
      new Intl.NumberFormat(bcp47, {
        minimumFractionDigits: 0,
        maximumFractionDigits: 1,
      }),
    [bcp47],
  );

  const formatUahPerKwhTariffLine = useCallback(
    (v) => {
      const n = Number(v);
      if (!Number.isFinite(n)) return "";
      const preferEur = locale === "es" && eurUahRate > 0;
      const shown = preferEur ? n / eurUahRate : n;
      return t(preferEur ? "tariffKwhEur" : "tariffKwh", {
        value: new Intl.NumberFormat(bcp47, {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        }).format(Math.max(0, shown)),
      });
    },
    [bcp47, t, locale, eurUahRate],
  );

  /** Dropdown CAPEX: plain amount + space + $ (no locale currency symbol / grouping). */
  const formatInverterCapexUsd = useCallback((n) => {
    const v = Math.round(Number(n));
    if (!Number.isFinite(v)) return "";
    return `${v} $`;
  }, []);

  const geoForPortsRef = useRef(null);
  const geoRequestedRef = useRef(false);
  /** Only the first charging-ports fetch toggles `loading` so the page overlay does not flash on 60s refresh. */
  const chargingPortsInitialFetchRef = useRef(true);
  /** First solar-insolation fetch per inverter sets `loading` (page overlay); hourly refresh does not. */
  const solarInsolationInitialFetchRef = useRef(true);

  const loadChargingPorts = useCallback(async () => {
    if (!geoRequestedRef.current) {
      geoRequestedRef.current = true;
      geoForPortsRef.current = await readGeoForEvPorts();
    }
    const geo = geoForPortsRef.current;
    const params = new URLSearchParams();
    if (geo) {
      params.set("lat", String(geo.lat));
      params.set("lon", String(geo.lon));
    }
    const qs = params.toString();
    const r = await fetch(
      apiUrl(`/api/b2b/charging-ports${qs ? `?${qs}` : ""}`),
      {
        cache: "no-store",
      },
    );
    const data = await r.json();
    const items = Array.isArray(data?.items) ? data.items : [];
    return { ok: data?.ok !== false, items };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      if (chargingPortsInitialFetchRef.current) {
        setChargingPorts((s) => ({ ...s, loading: true }));
      }
      try {
        const { ok, items } = await loadChargingPorts();
        if (cancelled) return;
        setChargingPorts({
          loading: false,
          ok,
          items,
        });
      } catch {
        if (!cancelled) {
          setChargingPorts({ loading: false, ok: false, items: [] });
        }
      } finally {
        chargingPortsInitialFetchRef.current = false;
      }
    };

    load();
    const id = setInterval(load, 60_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [loadChargingPorts]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const r = await fetch(apiUrl("/api/b2b/ev-ports"), {
          cache: "no-store",
        });
        const data = await r.json();
        if (cancelled) return;
        setEvPortCatalog({
          loading: false,
          items: Array.isArray(data?.items) ? data.items : [],
        });
      } catch {
        if (!cancelled) {
          setEvPortCatalog({ loading: false, items: [] });
        }
      }
    };
    load();
    const id = setInterval(load, 60_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const r = await fetch(
          apiUrl("/api/b2b/charging-network-tariff-avg?days=7"),
          { cache: "no-store" },
        );
        const d = await r.json();
        if (cancelled) return;
        const v = d?.avgUahPerKwh;
        if (d?.ok && typeof v === "number" && Number.isFinite(v)) {
          setEvChargingNetworkTariff({ loading: false, value: v });
        } else {
          setEvChargingNetworkTariff({ loading: false, value: null });
        }
      } catch {
        if (!cancelled)
          setEvChargingNetworkTariff({ loading: false, value: null });
      }
    };
    void load();
    const id = setInterval(load, 3_600_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const r = await fetch(apiUrl("/api/power-flow/reference-lcoe"), {
          cache: "no-store",
        });
        const d = await r.json();
        if (cancelled) return;
        const s = Number(d?.solarAmortizedUahPerKwh);
        const b = Number(d?.batteryAmortizedUahPerKwh);
        if (d?.ok && Number.isFinite(s) && Number.isFinite(b)) {
          setReferenceLcoe({
            loading: false,
            ok: true,
            solarUahPerKwh: s,
            batteryUahPerKwh: b,
          });
        } else {
          setReferenceLcoe({
            loading: false,
            ok: false,
            solarUahPerKwh: null,
            batteryUahPerKwh: null,
          });
        }
      } catch {
        if (!cancelled) {
          setReferenceLcoe({
            loading: false,
            ok: false,
            solarUahPerKwh: null,
            batteryUahPerKwh: null,
          });
        }
      }
    };
    void load();
    const id = setInterval(load, 6 * 3_600_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      const day = kyivCalendarIsoForDam();
      try {
        const r = await fetch(
          apiUrl(`/api/dam/chart-day?date=${encodeURIComponent(day)}`),
          { cache: "no-store" },
        );
        const d = await r.json();
        if (cancelled) return;
        const hourly = Array.isArray(d?.hourlyPriceDamUahPerKwh)
          ? d.hourlyPriceDamUahPerKwh
          : null;
        setDamKyivTodayHourly({
          loading: false,
          tradeDayIso: typeof d?.date === "string" ? d.date : day,
          hourlyUahPerKwh: hourly,
          oreeConfigured: Boolean(d?.oreeConfigured),
        });
      } catch {
        if (!cancelled) {
          setDamKyivTodayHourly({
            loading: false,
            tradeDayIso: day,
            hourlyUahPerKwh: null,
            oreeConfigured: false,
          });
        }
      }
    };
    void load();
    const id = setInterval(load, 300_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      const day = kyivCalendarIsoForDam();
      try {
        const r = await fetch(
          apiUrl(`/api/fx/eur-uah?date=${encodeURIComponent(day)}`),
          { cache: "no-store" },
        );
        const d = await r.json();
        if (cancelled) return;
        if (d?.ok && d.rate != null && Number.isFinite(Number(d.rate))) {
          setEurUahRate(Number(d.rate));
        } else {
          setEurUahRate(null);
        }
      } catch {
        if (!cancelled) setEurUahRate(null);
      }
    };
    void load();
    const id = setInterval(load, 6 * 3_600_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  useOpenEmsSeo(t("pageTitle"), locale, t, {
    variant: "default",
    canonicalPath: "/",
  });

  useEffect(() => {
    return () => {};
  }, []);

  useEffect(() => {
    const el = graphRef.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => {
      setGraphWidth(el.offsetWidth || 400);
    });
    ro.observe(el);
    setGraphWidth(el.offsetWidth || 400);
    return () => ro.disconnect();
  }, []);

  const fetchRealtime = useCallback(async () => {
    const q = stationFilter.trim()
      ? `?station=${encodeURIComponent(stationFilter.trim())}`
      : "";
    const r = await fetch(apiUrl(`/api/b2b/realtime-power${q}`), {
      cache: "no-store",
    });
    if (!r.ok) throw new Error((await r.text()) || r.statusText);
    return r.json();
  }, [stationFilter]);

  const fetchMiner = useCallback(async () => {
    const r = await fetch(apiUrl("/api/b2b/miner-power"), {
      cache: "no-store",
    });
    if (!r.ok) throw new Error((await r.text()) || r.statusText);
    return r.json();
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await fetchRealtime();
        if (!cancelled) {
          setRealtimePower(data);
          setLoadError("");
        }
      } catch (e) {
        if (!cancelled)
          setLoadError(e instanceof Error ? e.message : String(e));
      }
    })();
    const id = setInterval(async () => {
      try {
        const data = await fetchRealtime();
        setRealtimePower(data);
        setLoadError("");
      } catch (e) {
        setLoadError(e instanceof Error ? e.message : String(e));
      }
    }, 5000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [fetchRealtime]);

  const loadInverters = useCallback(async () => {
    try {
      const r = await fetch(apiUrl("/api/deye/inverters"), {
        cache: "no-store",
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setInverterRows({
          loading: false,
          configured: false,
          items: [],
          error: true,
        });
      } else {
        setInverterRows({
          loading: false,
          configured: !!data.configured,
          items: data.items || [],
          error: false,
        });
      }
    } catch {
      setInverterRows({
        loading: false,
        configured: false,
        items: [],
        error: true,
      });
    }
  }, []);

  useEffect(() => {
    void loadInverters();
    const id = setInterval(() => void loadInverters(), 60_000);
    return () => clearInterval(id);
  }, [loadInverters]);

  const loadHuaweiStations = useCallback(async () => {
    try {
      const r = await fetch(apiUrl("/api/huawei/stations"), {
        cache: "no-store",
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setHuaweiRows({
          loading: false,
          configured: false,
          items: [],
          error: true,
          northboundRateLimited: false,
          authFailed: false,
        });
      } else {
        setHuaweiRows({
          loading: false,
          configured: !!data.configured,
          items: data.items || [],
          error: false,
          northboundRateLimited: !!data.northboundRateLimited,
          authFailed: !!data.huaweiAuthFailed,
        });
      }
    } catch {
      setHuaweiRows({
        loading: false,
        configured: false,
        items: [],
        error: true,
        northboundRateLimited: false,
        authFailed: false,
      });
    }
  }, []);

  useEffect(() => {
    void loadHuaweiStations();
    const id = setInterval(
      () => void loadHuaweiStations(),
      HUAWEI_NORTHBOUND_POLL_MS,
    );
    return () => clearInterval(id);
  }, [loadHuaweiStations]);

  const loadUbetterDevices = useCallback(async () => {
    try {
      const r = await fetch(apiUrl("/api/ubetter/devices"), {
        cache: "no-store",
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setUbetterRows({
          loading: false,
          configured: false,
          items: [],
          error: true,
          authFailed: false,
        });
      } else {
        setUbetterRows({
          loading: false,
          configured: !!data.configured,
          items: data.items || [],
          error: false,
          authFailed: !!data.ubetterAuthFailed,
        });
      }
    } catch {
      setUbetterRows({
        loading: false,
        configured: false,
        items: [],
        error: true,
        authFailed: false,
      });
    }
  }, []);

  useEffect(() => {
    void loadUbetterDevices();
    const id = setInterval(() => void loadUbetterDevices(), 60_000);
    return () => clearInterval(id);
  }, [loadUbetterDevices]);

  const loadPlants = useCallback(async () => {
    try {
      const r = await fetch(apiUrl("/api/plants"), { cache: "no-store" });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setPlantRows({ loading: false, items: [], error: true });
      } else {
        setPlantRows({
          loading: false,
          items: Array.isArray(data.items) ? data.items : [],
          error: false,
        });
      }
    } catch {
      setPlantRows({ loading: false, items: [], error: true });
    }
  }, []);

  useEffect(() => {
    void loadPlants();
    const id = setInterval(() => void loadPlants(), 60_000);
    return () => clearInterval(id);
  }, [loadPlants]);

  const loadGridlabDevices = useCallback(async () => {
    try {
      const r = await fetch(apiUrl("/api/gridlab/devices"), {
        cache: "no-store",
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setGridlabRows({
          loading: false,
          configured: false,
          items: [],
          error: true,
          authFailed: false,
        });
      } else {
        setGridlabRows({
          loading: false,
          configured: !!data.configured,
          items: data.items || [],
          error: false,
          authFailed: !!data.gridlabAuthFailed,
        });
      }
    } catch {
      setGridlabRows({
        loading: false,
        configured: false,
        items: [],
        error: true,
        authFailed: false,
      });
    }
  }, []);

  useEffect(() => {
    void loadGridlabDevices();
    const id = setInterval(() => void loadGridlabDevices(), 60_000);
    return () => clearInterval(id);
  }, [loadGridlabDevices]);

  const [inverterValue, setInverterValue] = useState("");
  const [askoeEmulator, setAskoeEmulator] = useState(null);
  const deyeCombinedItems = useMemo(() => {
    const byKey = new Map();
    for (const row of inverterRows.items) {
      const sn = String(row?.deviceSn || "").trim();
      if (!sn) continue;
      const shortLabel = inverterSelectShortLabel(row.label, row.deviceSn);
      const key = shortLabel || sn;
      const prev = byKey.get(key);
      if (!prev) {
        byKey.set(key, {
          key,
          shortLabel: key,
          representativeSn: sn,
          clusterSns: [sn],
          sumDistinctClusterPower: row?.deviceRole === "pcs",
          createdAt: Number.isFinite(Number(row?.createdAt))
            ? Number(row.createdAt)
            : null,
          capexUsd: row?.capexUsd ?? null,
          capacityKwh:
            row?.capacityKwh != null &&
            Number.isFinite(Number(row.capacityKwh)) &&
            Number(row.capacityKwh) > 0
              ? Number(row.capacityKwh)
              : null,
          pinRequired: !!row?.pinRequired,
        });
        continue;
      }
      prev.clusterSns.push(sn);
      if (row?.deviceRole === "pcs") prev.sumDistinctClusterPower = true;
      const addedAt = Number(row?.createdAt);
      if (Number.isFinite(addedAt) && addedAt > 0) {
        prev.createdAt =
          prev.createdAt == null ? addedAt : Math.max(prev.createdAt, addedAt);
      }
      // Keep representative stable: smallest serial.
      if (sn < prev.representativeSn) prev.representativeSn = sn;
      if (prev.capexUsd == null && row?.capexUsd != null)
        prev.capexUsd = row.capexUsd;
      if (
        row?.capacityKwh != null &&
        Number.isFinite(Number(row.capacityKwh)) &&
        Number(row.capacityKwh) > 0
      ) {
        prev.capacityKwh = (prev.capacityKwh ?? 0) + Number(row.capacityKwh);
      }
      prev.pinRequired = prev.pinRequired || !!row?.pinRequired;
    }
    return newestThenAlphabetical(Array.from(byKey.values()));
  }, [inverterRows.items]);
  const deyeSnToRepresentative = useMemo(() => {
    const m = new Map();
    for (const it of deyeCombinedItems) {
      m.set(it.representativeSn, it.representativeSn);
      for (const sn of it.clusterSns) m.set(sn, it.representativeSn);
    }
    return m;
  }, [deyeCombinedItems]);

  const [gridlabListUnlocked, setGridlabListUnlocked] = useState(
    readGridlabListUnlocked,
  );
  const [gridlabListPassword, setGridlabListPassword] = useState("");
  const [gridlabListPasswordWrong, setGridlabListPasswordWrong] =
    useState(false);
  const [gridlabPasswordPrompt, setGridlabPasswordPrompt] = useState(false);
  const gridlabPasswordInputRef = useRef(null);
  const gridlabPasswordCaretRef = useRef(null);
  const gridlabListPasswordRef = useRef("");
  useLayoutEffect(() => {
    const input = gridlabPasswordInputRef.current;
    const caret = gridlabPasswordCaretRef.current;
    if (!input || caret == null) return;
    const pos = Math.max(0, Math.min(caret, input.value.length));
    input.setSelectionRange(pos, pos);
    gridlabPasswordCaretRef.current = null;
  }, [gridlabListPassword]);

  useEffect(() => {
    if (
      inverterRows.loading ||
      huaweiRows.loading ||
      ubetterRows.loading ||
      gridlabRows.loading ||
      plantRows.loading
    )
      return;
    let want = "";
    try {
      want = new URLSearchParams(window.location.search).get("inverter") || "";
      if (!want) want = localStorage.getItem(ESS_SELECTION_STORAGE_KEY) || "";
      want = normalizeEssSelectionValue(want);
    } catch {
      /* ignore */
    }
    if (!want) return;
    const parsed = parseEssSelection(want);
    if (
      parsed.provider === "deye" &&
      inverterRows.configured &&
      !inverterRows.error
    ) {
      const rep = deyeSnToRepresentative.get(parsed.id) || parsed.id;
      if (deyeCombinedItems.some((r) => r.representativeSn === rep)) {
        setInverterValue(`${ESS_PREFIX_DEYE}${rep}`);
      }
    } else if (
      parsed.provider === "huawei" &&
      huaweiRows.configured &&
      !huaweiRows.error
    ) {
      if (huaweiRows.items.some((r) => r.stationCode === parsed.id)) {
        setInverterValue(want);
      }
    } else if (
      parsed.provider === "ubetter" &&
      ubetterRows.configured &&
      !ubetterRows.error
    ) {
      if (ubetterRows.items.some((r) => r.sn === parsed.id)) {
        setInverterValue(want);
      }
    } else if (
      parsed.provider === "gridlab" &&
      gridlabListUnlocked &&
      gridlabRows.configured &&
      !gridlabRows.error
    ) {
      if (
        gridlabRows.items.some((r) => String(r.deviceId) === String(parsed.id))
      ) {
        setInverterValue(want);
      }
    } else if (parsed.provider === "plant" && !plantRows.error) {
      if (
        plantRows.items.some((r) => String(r.id) === String(parsed.id).trim())
      ) {
        setInverterValue(want);
      }
    } else if (
      parsed.provider === "dc-ev" &&
      String(parsed.id || "").toLowerCase() === "bb"
    ) {
      setInverterValue("");
      try {
        localStorage.removeItem(ESS_SELECTION_STORAGE_KEY);
      } catch {
        /* ignore */
      }
      try {
        const u = new URL(window.location.href);
        u.searchParams.delete("inverter");
        window.history.replaceState({}, "", u);
      } catch {
        /* ignore */
      }
    } else if (parsed.provider === "dc-ev" || parsed.provider === "ac-ev") {
      setInverterValue(
        `${parsed.provider === "ac-ev" ? ESS_PREFIX_AC_EV : ESS_PREFIX_DC_EV}${parsed.id || "all"}`,
      );
    } else if (parsed.provider === "emulator") {
      setInverterValue(`${ESS_PREFIX_EMULATOR}${parsed.id || "askoe"}`);
    }
  }, [
    inverterRows,
    huaweiRows,
    ubetterRows,
    gridlabRows,
    plantRows,
    deyeCombinedItems,
    deyeSnToRepresentative,
    gridlabListUnlocked,
  ]);

  const onInverterChange = useCallback((e) => {
    const v = normalizeEssSelectionValue(e.target.value);
    setInverterValue(v);
    setStationFilter("");
    try {
      if (v) localStorage.setItem(ESS_SELECTION_STORAGE_KEY, v);
      else localStorage.removeItem(ESS_SELECTION_STORAGE_KEY);
    } catch {
      /* ignore */
    }
    const u = new URL(window.location.href);
    if (v) u.searchParams.set("inverter", v);
    else u.searchParams.delete("inverter");
    u.searchParams.delete("station");
    window.history.replaceState({}, "", u);
  }, []);

  const essSel = useMemo(
    () => parseEssSelection(inverterValue),
    [inverterValue],
  );
  const selInverterSn = essSel.provider === "deye" ? essSel.id.trim() : "";
  const selHuaweiStationCode =
    essSel.provider === "huawei" ? essSel.id.trim() : "";
  const selUbetterSn = essSel.provider === "ubetter" ? essSel.id.trim() : "";
  const selGridlabDeviceId =
    essSel.provider === "gridlab" ? essSel.id.trim() : "";
  const selPlantId = essSel.provider === "plant" ? essSel.id.trim() : "";
  const selEmulator = essSel.provider === "emulator";
  const selEvPortsAcdc = evPortsAcdcFromProvider(essSel.provider, essSel.id);
  const selEvPortsAggregate = selEvPortsAcdc != null;
  const plantSelectedMembers = useMemo(() => {
    if (!selPlantId) return [];
    const row = plantRows.items.find(
      (r) => String(r.id) === String(selPlantId),
    );
    return Array.isArray(row?.members) ? row.members : [];
  }, [selPlantId, plantRows.items]);
  const plantDeyeSns = useMemo(
    () =>
      plantSelectedMembers
        .filter((m) => String(m.provider || "").toLowerCase() === "deye")
        .map((m) => String(m.sourceId || "").trim())
        .filter(Boolean),
    [plantSelectedMembers],
  );
  const plantUbetterSns = useMemo(
    () =>
      plantSelectedMembers
        .filter((m) => String(m.provider || "").toLowerCase() === "ubetter")
        .map((m) => String(m.sourceId || "").trim())
        .filter(Boolean),
    [plantSelectedMembers],
  );
  const plantEvPortNumbers = useMemo(
    () =>
      plantSelectedMembers
        .filter((m) => String(m.provider || "").toLowerCase() === "ev")
        .map((m) => String(m.sourceId || "").trim())
        .filter(Boolean),
    [plantSelectedMembers],
  );
  const plantHasEvPorts = Boolean(selPlantId && plantEvPortNumbers.length);
  const deyeToolbarSns = useMemo(() => {
    if (selPlantId && plantDeyeSns.length) return plantDeyeSns;
    const sn = selInverterSn?.trim();
    return sn ? [sn] : [];
  }, [selPlantId, plantDeyeSns, selInverterSn]);
  const deyeToolbarPrimarySn = deyeToolbarSns[0] || "";
  const ubetterToolbarSns = useMemo(() => {
    if (selPlantId && plantUbetterSns.length) return plantUbetterSns;
    const sn = selUbetterSn?.trim();
    return sn ? [sn] : [];
  }, [selPlantId, plantUbetterSns, selUbetterSn]);
  const plantHasDeyeArbitrage = Boolean(selPlantId && plantDeyeSns.length);
  const plantHasUbetterControls = Boolean(selPlantId && plantUbetterSns.length);
  const readOnlyEssSelected = Boolean(
    selHuaweiStationCode ||
    selUbetterSn ||
    selGridlabDeviceId ||
    (selPlantId && !plantHasDeyeArbitrage) ||
    selEmulator,
  );
  const essAnySelected = Boolean(
    selInverterSn ||
    selHuaweiStationCode ||
    selUbetterSn ||
    selGridlabDeviceId ||
    selPlantId ||
    selEvPortsAggregate ||
    selEmulator,
  );

  useEffect(() => {
    if (!selEmulator) setAskoeEmulator(null);
  }, [selEmulator]);

  const showMinerNode = showMinerOnPowerFlow() && !essAnySelected;

  useEffect(() => {
    if (!showMinerNode) {
      setMinerSnap(null);
      setMinerLoading(false);
      return undefined;
    }
    let cancelled = false;
    setMinerLoading(true);
    (async () => {
      try {
        const data = await fetchMiner();
        if (!cancelled) setMinerSnap(data);
      } catch {
        /* keep previous */
      } finally {
        if (!cancelled) setMinerLoading(false);
      }
    })();
    const id = setInterval(async () => {
      try {
        const data = await fetchMiner();
        if (!cancelled) setMinerSnap(data);
      } catch {
        /* keep */
      }
    }, 30_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [fetchMiner, showMinerNode]);

  const inverterSnsKey = useMemo(
    () =>
      inverterRows.items
        .map((r) => r.deviceSn)
        .filter(Boolean)
        .sort()
        .join(","),
    [inverterRows.items],
  );

  /**
   * One poll target per merged row. PCS clusters (commercial BESS) poll every serial
   * and sum converter watts. Other plants keep a single representative so duplicated
   * plant telemetry is not multiplied.
   */
  const fleetDeyePollKey = useMemo(
    () =>
      deyeCombinedItems
        .map((r) => {
          const sns = r.sumDistinctClusterPower
            ? r.clusterSns
            : [r.representativeSn];
          return sns
            .map((sn) => String(sn || "").trim())
            .filter(Boolean)
            .sort()
            .join("+");
        })
        .filter(Boolean)
        .sort()
        .join(","),
    [deyeCombinedItems],
  );

  useEffect(() => {
    if (essAnySelected || !inverterRows.configured || inverterRows.error) {
      setFleetDeyeAggregate({
        loading: false,
        okResponses: 0,
        pvW: 0,
        gridW: 0,
        batteryW: 0,
        loadW: 0,
      });
      return undefined;
    }
    const plants = deyeCombinedItems.filter((r) => {
      const sns = r.sumDistinctClusterPower
        ? r.clusterSns
        : [r.representativeSn];
      return sns.some((sn) => String(sn || "").trim());
    });
    if (plants.length === 0) {
      setFleetDeyeAggregate({
        loading: false,
        okResponses: 0,
        pvW: 0,
        gridW: 0,
        batteryW: 0,
        loadW: 0,
      });
      return undefined;
    }
    let cancelled = false;
    const poll = async () => {
      setFleetDeyeAggregate((prev) => ({ ...prev, loading: true }));
      let ok = 0;
      let pv = 0;
      let grid = 0;
      let bat = 0;
      let load = 0;
      await Promise.all(
        plants.map(async (item) => {
          const sns = (
            item.sumDistinctClusterPower
              ? item.clusterSns
              : [item.representativeSn]
          )
            .map((sn) => String(sn || "").trim())
            .filter(Boolean);
          try {
            const fetched = await Promise.all(
              sns.map(async (sn) => {
                const q = new URLSearchParams({ deviceSn: sn });
                const r = await fetch(`${apiUrl("/api/deye/ess-power")}?${q}`, {
                  cache: "no-store",
                });
                const data = await r.json().catch(() => ({}));
                if (!r.ok || !data.ok || data.configured === false) return null;
                return data;
              }),
            );
            const agg = aggregateDeyeClusterPower(fetched.filter(Boolean), {
              keepDistinctPower: !!item.sumDistinctClusterPower,
            });
            if (!agg) return;
            ok += 1;
            if (agg.batteryPowerW != null) bat += agg.batteryPowerW;
            if (agg.loadPowerW != null) load += agg.loadPowerW;
            if (agg.pvPowerW != null) pv += agg.pvPowerW;
            if (agg.gridPowerW != null) grid += agg.gridPowerW;
          } catch {
            /* ignore per plant */
          }
        }),
      );
      if (!cancelled) {
        setFleetDeyeAggregate({
          loading: false,
          okResponses: ok,
          pvW: pv,
          gridW: grid,
          batteryW: bat,
          loadW: load,
        });
      }
    };
    void poll();
    const id = setInterval(() => void poll(), 20_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [
    essAnySelected,
    inverterRows.configured,
    inverterRows.error,
    fleetDeyePollKey,
    deyeCombinedItems,
  ]);

  const huaweiStationCodesKey = useMemo(
    () =>
      huaweiRows.items
        .map((r) => String(r.stationCode || "").trim())
        .filter(Boolean)
        .sort()
        .join(","),
    [huaweiRows.items],
  );

  /** Poll all Huawei plants for fleet PV/load when no single ESS is selected (slower interval — Northbound limits). */
  useEffect(() => {
    if (
      essAnySelected ||
      !huaweiRows.configured ||
      huaweiRows.error ||
      huaweiRows.authFailed
    ) {
      setFleetHuaweiAggregate({
        loading: false,
        okResponses: 0,
        pvW: 0,
        loadW: 0,
        batteryW: 0,
      });
      return undefined;
    }
    const codes = huaweiRows.items
      .map((r) => String(r.stationCode || "").trim())
      .filter(Boolean);
    if (codes.length === 0) {
      setFleetHuaweiAggregate({
        loading: false,
        okResponses: 0,
        pvW: 0,
        loadW: 0,
        batteryW: 0,
      });
      return undefined;
    }
    let cancelled = false;
    const poll = async () => {
      setFleetHuaweiAggregate((prev) => ({ ...prev, loading: true }));
      let ok = 0;
      let pv = 0;
      let load = 0;
      let bat = 0;
      await Promise.all(
        codes.map(async (stationCode) => {
          try {
            const q = new URLSearchParams({ stationCodes: stationCode });
            const r = await fetch(`${apiUrl("/api/huawei/power-flow")}?${q}`, {
              cache: "no-store",
            });
            const data = await r.json().catch(() => ({}));
            if (!r.ok || !data.ok || data.configured === false) return;
            ok += 1;
            const pvW = data.pvPowerW;
            if (pvW != null && Number.isFinite(Number(pvW)))
              pv += Math.max(0, Number(pvW));
            const loadW = data.loadPowerW;
            if (loadW != null && Number.isFinite(Number(loadW)))
              load += Math.max(0, Number(loadW));
            const batW = data.batteryPowerW;
            if (batW != null && Number.isFinite(Number(batW)))
              bat += Number(batW);
          } catch {
            /* ignore per plant */
          }
        }),
      );
      if (!cancelled) {
        setFleetHuaweiAggregate({
          loading: false,
          okResponses: ok,
          pvW: pv,
          loadW: load,
          batteryW: bat,
        });
      }
    };
    void poll();
    const id = setInterval(() => void poll(), 60_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [
    essAnySelected,
    huaweiRows.configured,
    huaweiRows.error,
    huaweiRows.authFailed,
    huaweiStationCodesKey,
    huaweiRows.items,
  ]);

  const selInverterPinRequired = useMemo(() => {
    const sn = selInverterSn.trim();
    if (!sn) return false;
    const row = deyeCombinedItems.find((r) => r.representativeSn === sn);
    return Boolean(row?.pinRequired);
  }, [selInverterSn, deyeCombinedItems]);
  /**
   * Some Deye plants expose multiple ESS serials under one station label (e.g. "Холод Склад 1").
   * For realtime graph values we aggregate all serials that share the same select short-label.
   */
  const selDeyeClusterSns = useMemo(() => {
    const sn = selInverterSn.trim();
    if (!sn) return [];
    const grouped = deyeCombinedItems.find((r) => r.representativeSn === sn);
    if (!grouped) return [sn];
    return grouped.clusterSns.length > 0 ? grouped.clusterSns : [sn];
  }, [selInverterSn, deyeCombinedItems]);

  /** EV port binding in Deye name — remote writes allowed without a trailing `` pin`` suffix (server-side). */
  const boundEvPortNumbers = useMemo(() => {
    const sn = selInverterSn.trim();
    if (!sn) return [];
    const row = inverterRows.items.find(
      (r) => String(r.deviceSn || "").trim() === sn,
    );
    return evPortStationNumbersForInverter(
      sn,
      row?.label || "",
      selDeyeClusterSns,
    );
  }, [selInverterSn, inverterRows.items, selDeyeClusterSns]);
  const siteEvPortNumbers = useMemo(() => {
    if (boundEvPortNumbers.length > 0) return boundEvPortNumbers;
    return plantEvPortNumbers;
  }, [boundEvPortNumbers, plantEvPortNumbers]);

  const selInverterEvportBound = useMemo(
    () => boundEvPortNumbers.length > 0,
    [boundEvPortNumbers],
  );

  /** Deye Cloud encodes a PIN **or** label has evport<N> (same as backend assert). */
  const remoteWriteConfigured = useMemo(
    () => selInverterPinRequired || selInverterEvportBound,
    [selInverterPinRequired, selInverterEvportBound],
  );

  /** Bumps when PIN cache mutates (localStorage is outside React). */
  const [pinCacheBust, setPinCacheBust] = useState(0);
  /** Saved PIN for write actions (24h in localStorage); empty if none / expired. */
  const cachedWritePin = useMemo(
    () => readCachedInverterPin(selInverterSn),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- pinCacheBust forces re-read when PIN cache updates
    [selInverterSn, pinCacheBust],
  );

  const [socBySn, setSocBySn] = useState({});
  const [onlineBySn, setOnlineBySn] = useState({});
  const [collectionBySn, setCollectionBySn] = useState({});
  const [inverterMenuOpen, setInverterMenuOpen] = useState(false);
  const [inverterMenuQuery, setInverterMenuQuery] = useState("");
  const [inverterMenuBox, setInverterMenuBox] = useState(null);

  const onGridlabPasswordChange = useCallback(
    (event) => {
      const input = event.target;
      const { secret, caret } = gridlabPasswordFromMaskedEdit(
        gridlabListPasswordRef.current,
        input.value,
      );
      const masked = GRIDLAB_PASSWORD_MASK.repeat(secret.length);
      if (input.value !== masked) input.value = masked;
      gridlabPasswordCaretRef.current = caret;
      gridlabListPasswordRef.current = secret;
      setGridlabListPassword(secret);
      if (gridlabListPasswordWrong) setGridlabListPasswordWrong(false);
    },
    [gridlabListPasswordWrong],
  );

  const onGridlabListUnlock = useCallback(
    (event) => {
      event.preventDefault();
      if (gridlabListPasswordRef.current.trim() !== GRIDLAB_LIST_PASSWORD) {
        setGridlabListPasswordWrong(true);
        return;
      }
      try {
        sessionStorage.setItem(GRIDLAB_LIST_UNLOCK_KEY, "1");
      } catch {
        /* ignore */
      }
      gridlabListPasswordRef.current = "";
      setGridlabListPassword("");
      setGridlabListPasswordWrong(false);
      setGridlabListUnlocked(true);
      setGridlabPasswordPrompt(false);
      const row = gridlabRows.items[0];
      if (row?.deviceId != null && String(row.deviceId).trim()) {
        onInverterChange({
          target: { value: `${ESS_PREFIX_GRIDLAB}${row.deviceId}` },
        });
      }
      setInverterMenuOpen(false);
    },
    [gridlabRows.items, onInverterChange],
  );
  const inverterPickerRef = useRef(null);
  const inverterMenuRef = useRef(null);
  const inverterMenuSearchRef = useRef(null);
  const [socListLoading, setSocListLoading] = useState(false);
  /** Deye live metrics when an inverter is selected: battery, load, PV, grid. */
  const [deyeLive, setDeyeLive] = useState(null);
  const [deyeLiveLoading, setDeyeLiveLoading] = useState(false);
  const [deyeAlerts, setDeyeAlerts] = useState({
    loading: false,
    items: [],
    error: false,
  });
  const [ubetterEventsReload, setUbetterEventsReload] = useState(0);
  /** Matches `selInverterSn` after Deye ess-power has completed for that SN (avoids blur on 20s poll). */
  /** Huawei real power (getDevRealKpi meter + inverter via GET /api/huawei/power-flow). */
  const [huaweiLive, setHuaweiLive] = useState(null);
  const [huaweiLiveLoading, setHuaweiLiveLoading] = useState(false);
  const [ubetterLive, setUbetterLive] = useState(null);
  const [ubetterLiveLoading, setUbetterLiveLoading] = useState(false);
  const [plantLive, setPlantLive] = useState(null);
  const [plantLiveLoading, setPlantLiveLoading] = useState(false);
  const [gridlabLive, setGridlabLive] = useState(null);
  const [gridlabLiveLoading, setGridlabLiveLoading] = useState(false);
  /** Today/tomorrow insolation % + today cloud icon hint (coordinates never exposed to browser). */
  const [solarForecast, setSolarForecast] = useState({
    loading: false,
    todayPct: null,
    todayCloudy: null,
    tomorrowPct: null,
    hintKey: null,
  });
  const [discharge2Feedback, setDischarge2Feedback] = useState("");
  const [remoteWriteNeedsPinOpen, setRemoteWriteNeedsPinOpen] = useState(false);
  const discharge2BusyRef = useRef(false);
  const charge2BusyRef = useRef(false);
  const [dischargeHoverTipOpen, setDischargeHoverTipOpen] = useState(false);
  const [dischargeHoverTipText, setDischargeHoverTipText] = useState("");
  const dischargeHoverTipTimerRef = useRef(null);
  /** After first load, inverter/station changes keep ``landingExportMetric`` unless URL overrides or context forbids it. */
  const landingExportMetricHydratedRef = useRef(false);
  /** Previous Deye ``selInverterSn`` (Huawei mode uses empty SN); used to reset metric to DAM / RDN tariff on inverter change. */
  const prevSelInverterSnForMetricRef = useRef(null);
  const [peakDamDischargeEnabled, setPeakDamDischargeEnabled] = useState(false);
  const [dischargeSocDeltaPct, setDischargeSocDeltaPct] = useState(80);
  const [lowDamChargeEnabled, setLowDamChargeEnabled] = useState(false);
  const [chargeSocDeltaPct, setChargeSocDeltaPct] = useState(10);
  const [selfConsumptionEnabled, setSelfConsumptionEnabled] = useState(false);
  const [nightChargeEnabled, setNightChargeEnabled] = useState(false);
  const [powerLimitSolarKw, setPowerLimitSolarKw] = useState("");
  const [powerLimitChargeKw, setPowerLimitChargeKw] = useState("");
  const [powerLimitDischargeKw, setPowerLimitDischargeKw] = useState("");
  const [powerLimitLoaded, setPowerLimitLoaded] = useState(null);
  const [powerLimitBusy, setPowerLimitBusy] = useState(false);
  const [toolbarBaseline, setToolbarBaseline] = useState({
    dischargeSoc: 80,
    peak: false,
    selfConsumption: false,
    chargeSoc: 10,
    low: false,
    night: false,
    solarKw: "",
    chargeKw: "",
    dischargeKw: "",
  });
  const [toolbarCommand, setToolbarCommand] = useState(null);
  const [toolbarFeedbackError, setToolbarFeedbackError] = useState(false);
  const [toolbarSubmitBusy, setToolbarSubmitBusy] = useState(false);
  const [, setSmartLoadEnabled] = useState(false);
  const [, setGenOnGridAlwaysOn] = useState(false);
  const [, setGenOnGridAlwaysOnLoading] = useState(false);
  const [toolbarPrefsLoading, setToolbarPrefsLoading] = useState(false);
  const [powerLimitsLoading, setPowerLimitsLoading] = useState(false);
  /** Fleet or per-inverter totals from GET /api/power-flow/landing-totals. */
  const [landingTotals, setLandingTotals] = useState(null);
  const [landingTotalsLoading, setLandingTotalsLoading] = useState(false);
  const [landingExportMetric, setLandingExportMetric] = useState(
    LANDING_EXPORT_METRIC.MONTHLY_RATES,
  );

  /** Self-consumption hint / aria: reference LCOE + same till-SoC label as the discharge dropdown. */
  const selfConsumptionHintWithLcoe = useMemo(() => {
    const lcoeStr =
      !referenceLcoe.loading &&
      referenceLcoe.ok &&
      referenceLcoe.batteryUahPerKwh != null &&
      Number.isFinite(Number(referenceLcoe.batteryUahPerKwh))
        ? formatUahPerKwhTariffLine(referenceLcoe.batteryUahPerKwh)
        : "—";
    const tillSocLabel = t("dischargeTillSocOption", {
      pct: Math.round(Number(dischargeSocDeltaPct)),
    });
    return {
      hint: t("selfConsumptionToggleHint", {
        lcoe: lcoeStr,
        tillSoc: tillSocLabel,
      }),
      aria: t("selfConsumptionToggleAria", {
        lcoe: lcoeStr,
        tillSoc: tillSocLabel,
      }),
    };
  }, [
    referenceLcoe.loading,
    referenceLcoe.ok,
    referenceLcoe.batteryUahPerKwh,
    formatUahPerKwhTariffLine,
    dischargeSocDeltaPct,
    t,
  ]);

  /** Peak DAM hint / aria: same till-SoC label as the discharge dropdown. */
  const peakDamHintWithTillSoc = useMemo(() => {
    const tillSocLabel = t("dischargeTillSocOption", {
      pct: Math.round(Number(dischargeSocDeltaPct)),
    });
    return {
      hint: t("peakDamDischargeToggleHint", { tillSoc: tillSocLabel }),
      aria: t("peakDamDischargeToggleAria", { tillSoc: tillSocLabel }),
    };
  }, [t, dischargeSocDeltaPct]);

  useEffect(() => {
    const fromUrl = readLandingExportMetricFromUrl(
      selInverterSn,
      selHuaweiStationCode,
      selEvPortsAcdc,
      selUbetterSn,
    );
    if (fromUrl !== null) {
      setLandingExportMetric(fromUrl);
      writeStoredLandingExportMetric(
        selInverterSn,
        selHuaweiStationCode,
        fromUrl,
      );
      landingExportMetricHydratedRef.current = true;
      return;
    }
    if (!landingExportMetricHydratedRef.current) {
      setLandingExportMetric(
        readStoredLandingExportMetric(selInverterSn, selHuaweiStationCode),
      );
      landingExportMetricHydratedRef.current = true;
      return;
    }
    setLandingExportMetric((prev) =>
      normalizeLandingExportMetricForContext(
        prev,
        selInverterSn,
        selHuaweiStationCode,
        selEvPortsAcdc,
        selUbetterSn,
      ),
    );
  }, [
    selInverterSn,
    selHuaweiStationCode,
    selUbetterSn,
    selGridlabDeviceId,
    selEvPortsAcdc,
  ]);

  /** When user selects another Deye inverter, default the landing counter to total export (unless URL sets ``exportMetric``). */
  useEffect(() => {
    const hw = String(selHuaweiStationCode || "").trim();
    if (hw) {
      prevSelInverterSnForMetricRef.current = "";
      return;
    }
    const cur = String(selInverterSn || "").trim();
    const prev = prevSelInverterSnForMetricRef.current;
    if (prev === null) {
      prevSelInverterSnForMetricRef.current = cur;
      return;
    }
    if (prev === cur) return;
    prevSelInverterSnForMetricRef.current = cur;
    if (
      readLandingExportMetricFromUrl(
        selInverterSn,
        selHuaweiStationCode,
        selEvPortsAcdc,
        selUbetterSn,
      ) != null
    )
      return;
    const gridBalancingConfigured = Boolean(
      landingTotals?.ok && landingTotals?.gridBalancing?.configured !== false,
    );
    const offers = {
      gridBalancing: gridBalancingConfigured,
      peak:
        !readOnlyEssSelected &&
        landingExportMetricHasPositiveValue(
          landingTotals,
          LANDING_EXPORT_METRIC.PEAK,
        ),
      manual:
        !readOnlyEssSelected &&
        landingExportMetricHasPositiveValue(
          landingTotals,
          LANDING_EXPORT_METRIC.MANUAL,
        ),
      total: landingExportMetricHasPositiveValue(
        landingTotals,
        LANDING_EXPORT_METRIC.TOTAL,
      ),
      arbitrage:
        !readOnlyEssSelected &&
        landingExportMetricHasPositiveValue(
          landingTotals,
          LANDING_EXPORT_METRIC.ARBITRAGE,
        ),
      lostSolar:
        (Boolean(selInverterSn?.trim()) &&
          landingExportMetricHasPositiveValue(
            landingTotals,
            LANDING_EXPORT_METRIC.LOST_SOLAR_7D,
          )) ||
        (Boolean(selUbetterSn?.trim()) &&
          Boolean(landingTotals?.ok) &&
          Number.isFinite(Number(landingTotals?.lostSolarKwhTotal))),
    };
    setLandingExportMetric(preferredLandingExportMetric(offers));
    writeStoredLandingExportMetric(
      selInverterSn,
      selHuaweiStationCode,
      preferredLandingExportMetric(offers),
    );
  }, [
    selInverterSn,
    selHuaweiStationCode,
    selUbetterSn,
    landingTotals,
    selEvPortsAcdc,
    readOnlyEssSelected,
  ]);

  useEffect(() => {
    replaceLandingExportMetricInUrl(landingExportMetric);
  }, [landingExportMetric]);

  const landingExportMetricOffers = useMemo(() => {
    if (selEvPortsAcdc) {
      return {
        gridBalancing: false,
        peak: false,
        manual: false,
        total: false,
        arbitrage: false,
        lostSolar: false,
      };
    }
    const gridBalancingConfigured = Boolean(
      landingTotals?.ok && landingTotals?.gridBalancing?.configured !== false,
    );
    return {
      gridBalancing:
        landingTotalsLoading || !landingTotals?.ok
          ? true
          : gridBalancingConfigured,
      peak:
        !readOnlyEssSelected &&
        landingExportMetricHasPositiveValue(
          landingTotals,
          LANDING_EXPORT_METRIC.PEAK,
        ),
      manual:
        !readOnlyEssSelected &&
        landingExportMetricHasPositiveValue(
          landingTotals,
          LANDING_EXPORT_METRIC.MANUAL,
        ),
      total: landingExportMetricHasPositiveValue(
        landingTotals,
        LANDING_EXPORT_METRIC.TOTAL,
      ),
      arbitrage:
        !readOnlyEssSelected &&
        landingExportMetricHasPositiveValue(
          landingTotals,
          LANDING_EXPORT_METRIC.ARBITRAGE,
        ),
      lostSolar:
        (Boolean(selInverterSn?.trim()) &&
          landingExportMetricHasPositiveValue(
            landingTotals,
            LANDING_EXPORT_METRIC.LOST_SOLAR_7D,
          )) ||
        (Boolean(selUbetterSn?.trim()) &&
          (landingTotalsLoading ||
            (Boolean(landingTotals?.ok) &&
              Number.isFinite(Number(landingTotals?.lostSolarKwhTotal))))),
    };
  }, [
    selEvPortsAcdc,
    selInverterSn,
    selUbetterSn,
    landingTotals,
    landingTotalsLoading,
    readOnlyEssSelected,
  ]);

  useEffect(() => {
    if (landingTotalsLoading || !landingTotals?.ok) return;
    const unavailable =
      (landingExportMetric === LANDING_EXPORT_METRIC.GRID_BALANCING &&
        !landingExportMetricOffers.gridBalancing) ||
      (landingExportMetric === LANDING_EXPORT_METRIC.PEAK &&
        !landingExportMetricOffers.peak) ||
      (landingExportMetric === LANDING_EXPORT_METRIC.MANUAL &&
        !landingExportMetricOffers.manual) ||
      (landingExportMetric === LANDING_EXPORT_METRIC.TOTAL &&
        !landingExportMetricOffers.total) ||
      (landingExportMetric === LANDING_EXPORT_METRIC.ARBITRAGE &&
        !landingExportMetricOffers.arbitrage) ||
      (landingExportMetric === LANDING_EXPORT_METRIC.LOST_SOLAR_7D &&
        !landingExportMetricOffers.lostSolar);
    if (unavailable) {
      const next = preferredLandingExportMetric(landingExportMetricOffers);
      setLandingExportMetric(next);
      writeStoredLandingExportMetric(selInverterSn, selHuaweiStationCode, next);
    }
  }, [
    landingExportMetricOffers,
    landingExportMetric,
    selInverterSn,
    selHuaweiStationCode,
    landingTotalsLoading,
    landingTotals,
  ]);

  const [exportHourlyChartOpen, setExportHourlyChartOpen] = useState(false);
  const [monthlyExportChartOpen, setMonthlyExportChartOpen] = useState(false);
  const [monthlyRatesChartOpen, setMonthlyRatesChartOpen] = useState(false);
  const [gridBalancingChartOpen, setGridBalancingChartOpen] = useState(false);
  const exportHourlyScope = useMemo(() => {
    if (landingExportMetric === LANDING_EXPORT_METRIC.PEAK) return "peak";
    if (landingExportMetric === LANDING_EXPORT_METRIC.MANUAL) return "manual";
    if (landingExportMetric === LANDING_EXPORT_METRIC.LOST_SOLAR_7D)
      return "total";
    return "total";
  }, [landingExportMetric]);
  const exportHourlyBarsUrl = useMemo(() => {
    const q = new URLSearchParams({
      days: "7",
      hourlyScope: exportHourlyScope,
    });
    const sn = selInverterSn?.trim();
    const gl = selGridlabDeviceId?.trim();
    if (sn) q.set("deviceSn", sn);
    else if (gl) q.set("gridlabDeviceId", gl);
    return apiUrl(`/api/power-flow/export-hourly-bars?${q}`);
  }, [selInverterSn, selGridlabDeviceId, exportHourlyScope]);
  const lostSolarHourlyBarsUrl = useMemo(() => {
    const q = new URLSearchParams({ days: "7" });
    const sn = selInverterSn?.trim();
    const ub = selUbetterSn?.trim();
    if (sn) q.set("deviceSn", sn);
    else if (ub) q.set("ubetterSn", ub);
    return apiUrl(`/api/power-flow/lost-solar-hourly-bars?${q}`);
  }, [selInverterSn, selUbetterSn]);
  const peakHourlyChartFetchUrl = useMemo(
    () =>
      landingExportMetric === LANDING_EXPORT_METRIC.LOST_SOLAR_7D
        ? lostSolarHourlyBarsUrl
        : exportHourlyBarsUrl,
    [landingExportMetric, lostSolarHourlyBarsUrl, exportHourlyBarsUrl],
  );
  const monthlyRatesChartFetchUrl = useMemo(() => {
    const q = new URLSearchParams({ months: "12" });
    const sn = selInverterSn?.trim();
    const hw = selHuaweiStationCode?.trim();
    const ub = selUbetterSn?.trim();
    const gl = selGridlabDeviceId?.trim();
    const plantId = selPlantId?.trim();
    if (selEvPortsAcdc) q.set("evPortsAcdc", selEvPortsAcdc);
    else if (plantId) q.set("plantId", plantId);
    else if (sn) q.set("deviceSn", sn);
    else if (hw) q.set("huaweiStationCode", hw);
    else if (ub) q.set("ubetterSn", ub);
    else if (gl) q.set("gridlabDeviceId", gl);
    return apiUrl(`/api/power-flow/monthly-retail-tariff-bars?${q}`);
  }, [
    selInverterSn,
    selHuaweiStationCode,
    selUbetterSn,
    selGridlabDeviceId,
    selPlantId,
    selEvPortsAcdc,
  ]);
  const monthlyExportChartFetchUrl = useMemo(() => {
    const q = new URLSearchParams({ months: "12" });
    const sn = selInverterSn?.trim();
    const hw = selHuaweiStationCode?.trim();
    const ub = selUbetterSn?.trim();
    const gl = selGridlabDeviceId?.trim();
    if (sn) q.set("deviceSn", sn);
    else if (hw) q.set("huaweiStationCode", hw);
    else if (ub) q.set("ubetterSn", ub);
    else if (gl) q.set("gridlabDeviceId", gl);
    return apiUrl(`/api/power-flow/monthly-export-bars?${q}`);
  }, [selInverterSn, selHuaweiStationCode, selUbetterSn, selGridlabDeviceId]);
  const gridBalancingChartFetchUrl = useMemo(() => {
    const q = new URLSearchParams({ months: "12" });
    const sn = selInverterSn?.trim();
    const hw = selHuaweiStationCode?.trim();
    const ub = selUbetterSn?.trim();
    if (sn) q.set("deviceSn", sn);
    else if (hw) q.set("huaweiStationCode", hw);
    else if (ub) q.set("ubetterSn", ub);
    return apiUrl(`/api/power-flow/monthly-grid-balancing-bars?${q}`);
  }, [selInverterSn, selHuaweiStationCode, selUbetterSn]);
  const peakHourlyChartKind =
    landingExportMetric === LANDING_EXPORT_METRIC.LOST_SOLAR_7D
      ? "lostSolar"
      : "export";

  /** No serial or prefs still loading — controls stay disabled (no click). Missing PIN in name: enabled, click opens modal. */
  const deyeWritesHardBlocked =
    !deyeToolbarPrimarySn || toolbarPrefsLoading || powerLimitsLoading;
  /** Night charge mode: server forces self-consumption and disables peak / low DAM; UI locks other toolbar controls. */
  const toolbarLockedByNightCharge = nightChargeEnabled;

  const closeRemoteWriteNeedsPinModal = useCallback(() => {
    setRemoteWriteNeedsPinOpen(false);
  }, []);

  const [dischargeConfirmOpen, setDischargeConfirmOpen] = useState(false);
  const [chargeConfirmOpen, setChargeConfirmOpen] = useState(false);
  const [dischargeConfirmPin, setDischargeConfirmPin] = useState("");
  const [chargeConfirmPin, setChargeConfirmPin] = useState("");
  const [ubetterCommandPassword, setUbetterCommandPassword] = useState("");
  const [ubetterCommandPasswordError, setUbetterCommandPasswordError] =
    useState("");
  /** PIN gate for peak/low DAM toggles and depth dropdowns when inverter name encodes a PIN. */
  const [writePinGate, setWritePinGate] = useState(null);
  const [writePinValue, setWritePinValue] = useState("");
  const [writePinError, setWritePinError] = useState("");
  /** Deye charge/discharge: loading spinner then result in a follow-up modal. */
  const [deyeCommandModal, setDeyeCommandModal] = useState(null);
  const [commandResultCopied, setCommandResultCopied] = useState(false);
  const [ubetterStrategyCode, setUbetterStrategyCode] = useState("3");
  const [ubetterChargePowerKw, setUbetterChargePowerKw] = useState("50");
  const [ubetterDischargePowerKw, setUbetterDischargePowerKw] = useState("50");
  const [ubetterStrategySlots, setUbetterStrategySlots] = useState([]);
  const [ubetterStrategyBaseline, setUbetterStrategyBaseline] = useState(null);
  const [ubetterPendingCommand, setUbetterPendingCommand] = useState(null);
  const [ubetterStrategyLoading, setUbetterStrategyLoading] = useState(false);
  const [ubetterStrategyBusy, setUbetterStrategyBusy] = useState(false);
  const [ubetterStrategyConfirmOpen, setUbetterStrategyConfirmOpen] =
    useState(false);
  /** Centered zoom popup for tapped flow nodes. */
  const [nodePopup, setNodePopup] = useState(null);
  const peakPrefSaveTimerRef = useRef(null);
  const chargePrefSaveTimerRef = useRef(null);
  const peakDamEnabledRef = useRef(false);
  const lowDamEnabledRef = useRef(false);

  const closeNodePopup = useCallback(() => {
    setNodePopup(null);
  }, []);

  const openNodePopup = useCallback((event, options = {}) => {
    if (!event?.currentTarget) return;
    event.preventDefault();
    event.stopPropagation();
    const html = String(event.currentTarget.innerHTML || "").replace(
      /\sid="[^"]*"/g,
      "",
    );
    if (!html) return;
    setNodePopup({
      variant: "html",
      html,
      title: options.title ? String(options.title) : "",
      actionHref: options.actionHref ? String(options.actionHref) : "",
      actionLabel: options.actionLabel ? String(options.actionLabel) : "",
    });
  }, []);

  const openSolarNodePopup = useCallback(
    (event) => {
      if (!event?.currentTarget) return;
      event.preventDefault();
      event.stopPropagation();
      setNodePopup({ variant: "solar", title: t("nodeSolar") });
    },
    [t],
  );

  useEffect(() => {
    peakDamEnabledRef.current = peakDamDischargeEnabled;
  }, [peakDamDischargeEnabled]);

  useEffect(() => {
    lowDamEnabledRef.current = lowDamChargeEnabled;
  }, [lowDamChargeEnabled]);

  useEffect(() => {
    if (!nodePopup) return undefined;
    const onKeyDown = (e) => {
      if (e.key === "Escape") closeNodePopup();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [nodePopup, closeNodePopup]);

  const applyNightChargeToolbarSnap = useCallback((snap) => {
    if (!snap || typeof snap !== "object") return;
    if (typeof snap.nightChargeEnabled === "boolean")
      setNightChargeEnabled(snap.nightChargeEnabled);
    if (typeof snap.peakDamDischargeEnabled === "boolean")
      setPeakDamDischargeEnabled(snap.peakDamDischargeEnabled);
    if (typeof snap.lowDamChargeEnabled === "boolean")
      setLowDamChargeEnabled(snap.lowDamChargeEnabled);
    if (typeof snap.selfConsumptionEnabled === "boolean")
      setSelfConsumptionEnabled(snap.selfConsumptionEnabled);
    if (
      snap.chargeSocDeltaPct != null &&
      Number.isFinite(Number(snap.chargeSocDeltaPct))
    ) {
      setChargeSocDeltaPct(normalizeChargeSocDeltaPct(snap.chargeSocDeltaPct));
    }
    if (
      snap.dischargeSocDeltaPct != null &&
      Number.isFinite(Number(snap.dischargeSocDeltaPct))
    ) {
      setDischargeSocDeltaPct(
        normalizeDischargeSocDeltaPct(snap.dischargeSocDeltaPct),
      );
    }
  }, []);

  useEffect(() => {
    setDischarge2Feedback("");
    setToolbarFeedbackError(false);
    setToolbarCommand(null);
    setDeyeCommandModal(null);
  }, [inverterValue]);

  useEffect(() => {
    if (peakPrefSaveTimerRef.current != null) {
      clearTimeout(peakPrefSaveTimerRef.current);
      peakPrefSaveTimerRef.current = null;
    }
    if (chargePrefSaveTimerRef.current != null) {
      clearTimeout(chargePrefSaveTimerRef.current);
      chargePrefSaveTimerRef.current = null;
    }
    const prefsSn = deyeToolbarPrimarySn;
    if (!prefsSn || (selInverterSn && inverterRows.error)) {
      setPeakDamDischargeEnabled(false);
      setDischargeSocDeltaPct(80);
      setLowDamChargeEnabled(false);
      setChargeSocDeltaPct(10);
      setSelfConsumptionEnabled(false);
      setNightChargeEnabled(false);
      setSmartLoadEnabled(false);
      setToolbarPrefsLoading(false);
      return undefined;
    }
    if (selInverterSn && inverterRows.loading) {
      return undefined;
    }
    if (selInverterSn && !inverterRows.configured) {
      setPeakDamDischargeEnabled(false);
      setDischargeSocDeltaPct(80);
      setLowDamChargeEnabled(false);
      setChargeSocDeltaPct(10);
      setSelfConsumptionEnabled(false);
      setNightChargeEnabled(false);
      setSmartLoadEnabled(false);
      setToolbarPrefsLoading(false);
      return undefined;
    }
    let cancelled = false;
    const load = async () => {
      setToolbarPrefsLoading(true);
      try {
        const q = new URLSearchParams({ deviceSn: prefsSn });
        const [rPeak, rLow, rSc, rNight, rSmart] = await Promise.all([
          fetch(`${apiUrl("/api/deye/peak-auto-discharge")}?${q}`, {
            cache: "no-store",
          }),
          fetch(`${apiUrl("/api/deye/low-dam-charge")}?${q}`, {
            cache: "no-store",
          }),
          fetch(`${apiUrl("/api/deye/self-consumption")}?${q}`, {
            cache: "no-store",
          }),
          fetch(`${apiUrl("/api/deye/night-charge")}?${q}`, {
            cache: "no-store",
          }),
          fetch(`${apiUrl("/api/deye/smart-load")}?${q}`, {
            cache: "no-store",
          }),
        ]);
        const dataPeak = await rPeak.json().catch(() => ({}));
        const dataLow = await rLow.json().catch(() => ({}));
        const dataSc = await rSc.json().catch(() => ({}));
        const dataNight = await rNight.json().catch(() => ({}));
        const dataSmart = await rSmart.json().catch(() => ({}));
        if (cancelled) return;
        let nextPeak = false;
        let nextDischargeSoc = 80;
        let nextLow = false;
        let nextChargeSoc = 10;
        let nextSelf = false;
        let nextNight = false;
        if (
          rPeak.ok &&
          dataPeak.ok &&
          dataPeak.configured &&
          typeof dataPeak.enabled === "boolean"
        ) {
          nextPeak = dataPeak.enabled;
        }
        const p = dataPeak.dischargeSocDeltaPct;
        if (p != null && Number.isFinite(Number(p))) {
          nextDischargeSoc = normalizeDischargeSocDeltaPct(p);
        }
        if (
          rLow.ok &&
          dataLow.ok &&
          dataLow.configured &&
          typeof dataLow.enabled === "boolean"
        ) {
          nextLow = dataLow.enabled;
        }
        const pc = dataLow.chargeSocDeltaPct;
        if (pc != null && Number.isFinite(Number(pc))) {
          nextChargeSoc = normalizeChargeSocDeltaPct(pc);
        }
        if (rSc.ok && dataSc.ok && dataSc.configured) {
          const autoDam =
            typeof dataSc.enabled === "boolean"
              ? dataSc.enabled
              : typeof dataSc.autoDamEnabled === "boolean"
                ? dataSc.autoDamEnabled
                : false;
          const manualSc =
            typeof dataSc.selfConsumptionEnabled === "boolean"
              ? dataSc.selfConsumptionEnabled
              : false;
          nextSelf = autoDam || manualSc;
        }
        if (
          rNight.ok &&
          dataNight.ok &&
          dataNight.configured &&
          typeof dataNight.nightChargeEnabled === "boolean"
        ) {
          nextNight = dataNight.nightChargeEnabled;
          if (dataNight.nightChargeEnabled) {
            nextSelf = true;
          }
          if (
            dataNight.nightChargeEnabled &&
            dataNight.chargeSocDeltaPct != null &&
            Number.isFinite(Number(dataNight.chargeSocDeltaPct))
          ) {
            nextChargeSoc = normalizeChargeSocDeltaPct(
              dataNight.chargeSocDeltaPct,
            );
          }
        }
        setPeakDamDischargeEnabled(nextPeak);
        setDischargeSocDeltaPct(nextDischargeSoc);
        setLowDamChargeEnabled(nextLow);
        setChargeSocDeltaPct(nextChargeSoc);
        setSelfConsumptionEnabled(nextSelf);
        setNightChargeEnabled(nextNight);
        setToolbarBaseline((prev) => ({
          ...prev,
          dischargeSoc: nextDischargeSoc,
          peak: nextPeak,
          selfConsumption: nextSelf,
          chargeSoc: nextChargeSoc,
          low: nextLow,
          night: nextNight,
        }));
        setToolbarCommand(null);
        if (
          rSmart.ok &&
          dataSmart.ok &&
          dataSmart.configured &&
          typeof dataSmart.smartLoadEnabled === "boolean"
        ) {
          setSmartLoadEnabled(dataSmart.smartLoadEnabled);
        } else if (
          rSmart.ok &&
          dataSmart.ok &&
          dataSmart.configured &&
          typeof dataSmart.enabled === "boolean"
        ) {
          setSmartLoadEnabled(dataSmart.enabled);
        } else {
          setSmartLoadEnabled(false);
        }
        if (
          rSmart.ok &&
          dataSmart.ok &&
          dataSmart.configured &&
          typeof dataSmart.genOnGridAlwaysOn === "boolean"
        ) {
          setGenOnGridAlwaysOn(dataSmart.genOnGridAlwaysOn);
        } else {
          setGenOnGridAlwaysOn(false);
        }
      } catch {
        if (!cancelled) {
          setPeakDamDischargeEnabled(false);
          setDischargeSocDeltaPct(80);
          setLowDamChargeEnabled(false);
          setChargeSocDeltaPct(10);
          setSelfConsumptionEnabled(false);
          setNightChargeEnabled(false);
          setSmartLoadEnabled(false);
          setGenOnGridAlwaysOn(false);
        }
      } finally {
        if (!cancelled) setToolbarPrefsLoading(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [
    selInverterSn,
    deyeToolbarPrimarySn,
    inverterRows.configured,
    inverterRows.error,
    inverterRows.loading,
  ]);

  const selInverterPcs = useMemo(() => {
    const sn = (selInverterSn || "").trim();
    if (!sn) return false;
    const grouped = deyeCombinedItems.find(
      (row) =>
        row.representativeSn === sn || (row.clusterSns || []).includes(sn),
    );
    return Boolean(grouped?.sumDistinctClusterPower);
  }, [selInverterSn, deyeCombinedItems]);

  useEffect(() => {
    const sn = (selInverterSn || "").trim();
    // PCS plants (BESS 500) have telemetry but no control permission. Skip the
    // limits read so the page does not open an error dialog on every visit.
    if (
      !sn ||
      !inverterRows.configured ||
      inverterRows.loading ||
      selInverterPcs
    ) {
      setPowerLimitsLoading(false);
      if (!inverterRows.loading) {
        setPowerLimitSolarKw("");
        setPowerLimitChargeKw("");
        setPowerLimitDischargeKw("");
        setPowerLimitLoaded(null);
      }
      if (selInverterPcs) {
        setDischarge2Feedback((prev) => {
          if (String(prev).startsWith(t("powerLimitLoadError"))) {
            setToolbarFeedbackError(false);
            return "";
          }
          return prev;
        });
      }
      return undefined;
    }
    let cancelled = false;
    setPowerLimitsLoading(true);
    setPowerLimitSolarKw("");
    setPowerLimitChargeKw("");
    setPowerLimitDischargeKw("");
    setPowerLimitLoaded(null);
    void (async () => {
      try {
        let r;
        let data = {};
        for (let attempt = 0; attempt < 4; attempt += 1) {
          r = await fetch(
            `${apiUrl("/api/deye/power-limits")}?deviceSn=${encodeURIComponent(sn)}`,
            {
              cache: "no-store",
            },
          );
          data = await r.json().catch(() => ({}));
          if (cancelled) return;
          const detail = data.detail != null ? String(data.detail) : "";
          if ((r.ok && data.ok) || !/concurrent/i.test(detail) || attempt === 3)
            break;
          await new Promise((resolve) => {
            window.setTimeout(resolve, 2000 * (attempt + 1));
          });
          if (cancelled) return;
        }
        if (!r.ok || !data.ok) {
          if (cancelled) return;
          const detail =
            data.detail != null ? String(data.detail) : String(r.status);
          if (isDeyeOperationPermissionError(detail)) return;
          setDischarge2Feedback(`${t("powerLimitLoadError")}: ${detail}`);
          setToolbarFeedbackError(true);
          return;
        }
        const solar = storedKwFromWatts(data.maxSolarPowerW);
        const charge = storedKwFromWatts(data.maxChargePowerW);
        const discharge = storedKwFromWatts(data.maxDischargePowerW);
        const dischargeOptions = withStoredKw(
          batteryKwOptions(data.ratedPowerW, data.batteryVoltageV),
          discharge,
        );
        const dischargeStoredKw =
          data.maxDischargePowerW != null &&
          Number.isFinite(Number(data.maxDischargePowerW))
            ? String(Math.round(Number(data.maxDischargePowerW) / 1000))
            : discharge;
        const dischargeMatchesStored = dischargeOptions.includes(
          Number(dischargeStoredKw),
        );
        setPowerLimitSolarKw(solar);
        setPowerLimitChargeKw(charge);
        setPowerLimitDischargeKw(discharge);
        setPowerLimitLoaded({
          solarKw: solar,
          chargeKw: charge,
          dischargeKw: discharge,
          voltageV: data.batteryVoltageV,
          ratedPowerW: data.ratedPowerW,
          chargeA: data.maxChargeCurrentA,
          dischargeA: dischargeMatchesStored
            ? data.maxDischargeCurrentA
            : undefined,
        });
        setToolbarBaseline((prev) => ({
          ...prev,
          solarKw: solar,
          chargeKw: charge,
          dischargeKw: discharge,
        }));
        setDischarge2Feedback((prev) => {
          if (String(prev).startsWith(t("powerLimitLoadError"))) {
            setToolbarFeedbackError(false);
            return "";
          }
          return prev;
        });
      } catch {
        /* inputs stay empty; the user can still type a value */
      } finally {
        if (!cancelled) setPowerLimitsLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [
    selInverterSn,
    inverterRows.configured,
    inverterRows.loading,
    selInverterPcs,
    t,
  ]);

  const postDeyePrefFanOut = useCallback(
    async (path, buildBody, pin) => {
      const sns = deyeToolbarSns;
      if (!sns.length) return null;
      const p = pin != null ? String(pin).trim() : "";
      let lastOk = null;
      for (const sn of sns) {
        const body = buildBody(sn);
        if (p) body.pin = p;
        const r = await fetch(apiUrl(path), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          cache: "no-store",
        });
        const data = await r.json().catch(() => ({}));
        if (!r.ok || !data.ok) {
          if (r.status === 403) {
            clearInverterPinCache(sn);
            setPinCacheBust((x) => x + 1);
          }
          let msg = data.detail ?? r.statusText;
          if (Array.isArray(msg)) {
            msg = msg
              .map((x) =>
                x && typeof x === "object" ? x.msg || JSON.stringify(x) : x,
              )
              .join("; ");
          }
          throw new Error(String(msg || "Save failed"));
        }
        if (p) {
          rememberInverterPin(sn, p);
          setPinCacheBust((x) => x + 1);
        }
        lastOk = data;
      }
      return lastOk;
    },
    [deyeToolbarSns],
  );

  const savePeakAutoPref = useCallback(
    async (nextEnabled, nextPct, pin) =>
      postDeyePrefFanOut(
        "/api/deye/peak-auto-discharge",
        (sn) => ({
          deviceSn: sn,
          enabled: nextEnabled,
          dischargeSocDeltaPct: nextPct,
        }),
        pin,
      ),
    [postDeyePrefFanOut],
  );

  const saveLowDamChargePref = useCallback(
    async (nextEnabled, nextPct, pin) =>
      postDeyePrefFanOut(
        "/api/deye/low-dam-charge",
        (sn) => ({
          deviceSn: sn,
          enabled: nextEnabled,
          chargeSocDeltaPct: nextPct,
        }),
        pin,
      ),
    [postDeyePrefFanOut],
  );

  const saveNightChargePref = useCallback(
    async (nextEnabled, nextPct, pin) =>
      postDeyePrefFanOut(
        "/api/deye/night-charge",
        (sn) => ({
          deviceSn: sn,
          enabled: nextEnabled,
          chargeSocDeltaPct: nextPct,
        }),
        pin,
      ),
    [postDeyePrefFanOut],
  );

  const saveSelfConsumptionPref = useCallback(
    async (nextEnabled, pin) =>
      postDeyePrefFanOut(
        "/api/deye/self-consumption",
        (sn) => ({ deviceSn: sn, enabled: nextEnabled }),
        pin,
      ),
    [postDeyePrefFanOut],
  );

  const savePowerLimits = useCallback(
    async (draft, pin) => {
      const sn = selInverterSn?.trim();
      if (!sn) return null;
      const body = { deviceSn: sn };
      const addIfChanged = (key, raw, loaded) => {
        const text = String(raw ?? "")
          .trim()
          .replace(",", ".");
        if (!text) return;
        const n = Number(text);
        if (!Number.isFinite(n)) return;
        const prev = loaded == null || loaded === "" ? null : Number(loaded);
        if (prev != null && Number.isFinite(prev) && Math.abs(prev - n) < 0.05)
          return;
        body[key] = n;
      };
      addIfChanged("maxSolarPowerKw", draft.solarKw, draft.loadedSolar);
      addIfChanged("maxChargePowerKw", draft.chargeKw, draft.loadedCharge);
      addIfChanged(
        "maxDischargePowerKw",
        draft.dischargeKw,
        draft.loadedDischarge,
      );
      if (
        body.maxSolarPowerKw == null &&
        body.maxChargePowerKw == null &&
        body.maxDischargePowerKw == null
      ) {
        return { ok: true, unchanged: true };
      }
      const p = pin != null ? String(pin).trim() : "";
      if (p) body.pin = p;
      const r = await fetch(apiUrl("/api/deye/power-limits"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        cache: "no-store",
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok || !data.ok) {
        if (r.status === 403) {
          clearInverterPinCache(sn);
          setPinCacheBust((x) => x + 1);
        }
        let msg = data.detail ?? r.statusText;
        if (Array.isArray(msg)) {
          msg = msg
            .map((x) =>
              x && typeof x === "object" ? x.msg || JSON.stringify(x) : x,
            )
            .join("; ");
        }
        throw new Error(String(msg || "Save failed"));
      }
      if (p) {
        rememberInverterPin(sn, p);
        setPinCacheBust((x) => x + 1);
      }
      return data;
    },
    [selInverterSn],
  );

  const applyPowerLimitResult = useCallback(
    (data, draft) => {
      if (!data || data.unchanged) return null;
      const rated = data.ratedPowerW ?? powerLimitLoaded?.ratedPowerW;
      const voltage = data.batteryVoltageV ?? powerLimitLoaded?.voltageV;
      const solar =
        data.maxSolarPowerW != null
          ? storedKwFromWatts(data.maxSolarPowerW)
          : String(draft?.solarKw ?? "");
      const charge =
        data.maxChargePowerW != null
          ? storedKwFromWatts(data.maxChargePowerW)
          : String(draft?.chargeKw ?? "");
      const discharge =
        data.maxDischargePowerW != null
          ? storedKwFromWatts(data.maxDischargePowerW)
          : String(draft?.dischargeKw ?? "");
      const dischargeOptions = withStoredKw(
        batteryKwOptions(rated, voltage),
        discharge,
      );
      const dischargeStoredKw =
        data.maxDischargePowerW != null &&
        Number.isFinite(Number(data.maxDischargePowerW))
          ? String(Math.round(Number(data.maxDischargePowerW) / 1000))
          : discharge;
      const dischargeMatchesStored = dischargeOptions.includes(
        Number(dischargeStoredKw),
      );
      setPowerLimitSolarKw(solar);
      setPowerLimitChargeKw(charge);
      setPowerLimitDischargeKw(discharge);
      setPowerLimitLoaded((prev) => ({
        solarKw: solar,
        chargeKw: charge,
        dischargeKw: discharge,
        voltageV: voltage ?? prev?.voltageV ?? null,
        ratedPowerW: rated ?? prev?.ratedPowerW,
        chargeA: data.maxChargeCurrentA ?? prev?.chargeA,
        dischargeA: dischargeMatchesStored
          ? (data.maxDischargeCurrentA ?? prev?.dischargeA)
          : undefined,
      }));
      setToolbarBaseline((prev) => ({
        ...prev,
        solarKw: solar,
        chargeKw: charge,
        dischargeKw: discharge,
      }));
      return { solarKw: solar, chargeKw: charge, dischargeKw: discharge };
    },
    [powerLimitLoaded],
  );

  const saveSmartLoadPref = useCallback(
    async (nextEnabled, pin) => {
      const sn = selInverterSn?.trim();
      if (!sn) return null;
      const body = { deviceSn: sn, enabled: nextEnabled };
      const p = pin != null ? String(pin).trim() : "";
      if (p) body.pin = p;
      const r = await fetch(apiUrl("/api/deye/smart-load"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        cache: "no-store",
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok || !data.ok) {
        if (r.status === 403) {
          clearInverterPinCache(sn);
          setPinCacheBust((x) => x + 1);
        }
        let msg = data.detail ?? r.statusText;
        if (Array.isArray(msg)) {
          msg = msg
            .map((x) =>
              x && typeof x === "object" ? x.msg || JSON.stringify(x) : x,
            )
            .join("; ");
        }
        throw new Error(String(msg || "Save failed"));
      }
      if (p) {
        rememberInverterPin(sn, p);
        setPinCacheBust((x) => x + 1);
      }
      return data;
    },
    [selInverterSn],
  );

  const saveGenOnGridAlwaysOn = useCallback(
    async (nextEnabled, pin) => {
      const sn = selInverterSn?.trim();
      if (!sn) return null;
      const body = { deviceSn: sn, enabled: nextEnabled };
      const p = pin != null ? String(pin).trim() : "";
      if (p) body.pin = p;
      const r = await fetch(apiUrl("/api/deye/smart-load/gen-port"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        cache: "no-store",
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok || !data.ok) {
        if (r.status === 403) {
          clearInverterPinCache(sn);
          setPinCacheBust((x) => x + 1);
        }
        let msg = data.detail ?? r.statusText;
        if (Array.isArray(msg)) {
          msg = msg
            .map((x) =>
              x && typeof x === "object" ? x.msg || JSON.stringify(x) : x,
            )
            .join("; ");
        }
        let errMsg = String(msg || "Save failed");
        const deyeDbg = formatGenPortDeyeFeedback(data);
        if (deyeDbg) errMsg = `${errMsg} | ${deyeDbg}`;
        throw new Error(errMsg);
      }
      if (p) {
        rememberInverterPin(sn, p);
        setPinCacheBust((x) => x + 1);
      }
      return data;
    },
    [selInverterSn],
  );

  const runGenOnGridAlwaysOnSave = useCallback(
    async (nextEnabled, pin) => {
      setGenOnGridAlwaysOnLoading(true);
      try {
        const data = await saveGenOnGridAlwaysOn(nextEnabled, pin);
        const confirmed = genOnGridAlwaysOnFromApiData(data);
        if (typeof confirmed === "boolean") {
          setGenOnGridAlwaysOn(confirmed);
        }
        const deyeFb = formatGenPortDeyeFeedback(data);
        setDischarge2Feedback(deyeFb || "");
        return data;
      } finally {
        setGenOnGridAlwaysOnLoading(false);
      }
    },
    [saveGenOnGridAlwaysOn],
  );

  useEffect(() => {
    setGenOnGridAlwaysOnLoading(false);
  }, [selInverterSn]);

  useEffect(() => {
    if (!inverterRows.configured || inverterRows.items.length === 0) {
      setSocBySn({});
      setOnlineBySn({});
      setCollectionBySn({});
      setSocListLoading(false);
      return undefined;
    }
    const sns = inverterRows.items.map((r) => r.deviceSn).filter(Boolean);
    if (sns.length === 0) {
      setSocBySn({});
      setOnlineBySn({});
      setCollectionBySn({});
      return undefined;
    }
    let cancelled = false;
    const loadSocs = async (initial) => {
      if (initial) setSocListLoading(true);
      try {
        const r = await fetch(apiUrl("/api/deye/inverter-socs"), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ deviceSns: sns }),
          cache: "no-store",
        });
        const data = await r.json().catch(() => ({}));
        if (cancelled) return;
        const next = {};
        const nextOnline = {};
        const nextCollection = {};
        if (r.ok && data.ok && Array.isArray(data.items)) {
          for (const it of data.items) {
            const sn = it.deviceSn != null ? String(it.deviceSn) : "";
            if (!sn) continue;
            const p = it.socPercent;
            next[sn] =
              p != null && Number.isFinite(Number(p)) ? Number(p) : null;
            if (it.online === true || it.online === false)
              nextOnline[sn] = it.online;
            const ct = Number(it.collectionTime);
            if (Number.isFinite(ct) && ct > 0) nextCollection[sn] = ct;
          }
        }
        setSocBySn(next);
        setOnlineBySn(nextOnline);
        setCollectionBySn(nextCollection);
      } catch {
        if (!cancelled) {
          setSocBySn({});
          setOnlineBySn({});
          setCollectionBySn({});
        }
      } finally {
        if (!cancelled && initial) setSocListLoading(false);
      }
    };
    loadSocs(true);
    const id = setInterval(() => {
      loadSocs(false);
    }, 20_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- inverterSnsKey tracks deviceSn set; avoids interval reset on new [] ref
  }, [inverterRows.configured, inverterSnsKey]);

  useEffect(() => {
    if (!selInverterSn || !inverterRows.configured || inverterRows.error) {
      setDeyeLive(null);
      setDeyeLiveLoading(false);
      return undefined;
    }
    let cancelled = false;
    const loadLive = async () => {
      setDeyeLiveLoading(true);
      try {
        const sns =
          selDeyeClusterSns.length > 0 ? selDeyeClusterSns : [selInverterSn];
        const rows = await Promise.all(
          sns.map(async (sn) => {
            const q = new URLSearchParams({ deviceSn: sn });
            const r = await fetch(`${apiUrl("/api/deye/ess-power")}?${q}`, {
              cache: "no-store",
            });
            const data = await r.json().catch(() => ({}));
            return { ok: r.ok && data?.ok && data?.configured, data };
          }),
        );
        if (cancelled) return;
        const okRows = rows.filter((x) => x.ok).map((x) => x.data);
        if (okRows.length > 0) {
          const grouped = deyeCombinedItems.find(
            (r) => r.representativeSn === selInverterSn.trim(),
          );
          const agg = aggregateDeyeClusterPower(okRows, {
            keepDistinctPower: Boolean(grouped?.sumDistinctClusterPower),
          });
          const uniqRows = agg?.rows || [];
          const liveStatus = pickClusterLiveStatus(uniqRows);
          const offGrid =
            uniqRows.length > 0 &&
            uniqRows.every((row) => row?.offGrid === true);
          setDeyeLive({
            batteryPowerW: agg?.batteryPowerW ?? null,
            loadPowerW: agg?.loadPowerW ?? null,
            pvPowerW: agg?.pvPowerW ?? null,
            gridPowerW: agg?.gridPowerW ?? null,
            socPercent: pickClusterSocPercent(uniqRows),
            collectionTime: liveStatus.collectionTime,
            online: liveStatus.online,
            offGrid,
          });
        } else {
          setDeyeLive(null);
        }
      } catch {
        if (!cancelled) setDeyeLive(null);
      } finally {
        if (!cancelled) setDeyeLiveLoading(false);
      }
    };
    loadLive();
    const id = setInterval(loadLive, 20_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [
    selInverterSn,
    selDeyeClusterSns,
    deyeCombinedItems,
    inverterRows.configured,
    inverterRows.error,
  ]);

  useEffect(() => {
    const plantEventSources = [];
    if (selPlantId) {
      for (const sn of plantDeyeSns) {
        plantEventSources.push({
          provider: "deye",
          sourceId: sn,
          label:
            plantSelectedMembers.find(
              (m) =>
                String(m.provider || "").toLowerCase() === "deye" &&
                String(m.sourceId || "").trim() === sn,
            )?.label || sn,
        });
      }
      for (const sn of plantUbetterSns) {
        plantEventSources.push({
          provider: "ubetter",
          sourceId: sn,
          label:
            plantSelectedMembers.find(
              (m) =>
                String(m.provider || "").toLowerCase() === "ubetter" &&
                String(m.sourceId || "").trim() === sn,
            )?.label || sn,
        });
      }
    }
    const plantEvents = plantEventSources.length > 0;
    const ubetterEvents = Boolean(selUbetterSn) && !plantEvents;
    const deyeEvents = Boolean(selInverterSn) && !ubetterEvents && !plantEvents;
    const ready = plantEvents
      ? true
      : ubetterEvents
        ? ubetterRows.configured &&
          !ubetterRows.error &&
          !ubetterRows.authFailed
        : deyeEvents && inverterRows.configured && !inverterRows.error;
    if (!ready) {
      setDeyeAlerts({ loading: false, items: [], error: false });
      return undefined;
    }
    let cancelled = false;
    const tagItems = (items, source) =>
      (Array.isArray(items) ? items : []).map((item, index) => ({
        ...item,
        memberProvider: source.provider,
        memberSourceId: source.sourceId,
        memberLabel: source.label,
        id:
          item.id ||
          `${source.provider}:${source.sourceId}:${item.name || "evt"}:${item.startTime || index}`,
      }));
    const loadAlerts = async () => {
      try {
        if (plantEvents) {
          const results = await Promise.all(
            plantEventSources.map(async (source) => {
              const path =
                source.provider === "ubetter"
                  ? "/api/ubetter/events"
                  : "/api/deye/alerts";
              const q =
                source.provider === "ubetter"
                  ? new URLSearchParams({
                      sn: source.sourceId,
                      hours: "168",
                    })
                  : new URLSearchParams({
                      deviceSn: source.sourceId,
                      hours: "168",
                    });
              try {
                const r = await fetch(`${apiUrl(path)}?${q}`, {
                  cache: "no-store",
                });
                const data = await r.json().catch(() => ({}));
                if (!r.ok || data?.ok === false) {
                  return {
                    ok: false,
                    items: [
                      {
                        kind: "alarm",
                        active: true,
                        name: "member-events-error",
                        title: `${source.label}: ${t("inverterEventsError")}`,
                        startTime: Math.floor(Date.now() / 1000),
                        memberProvider: source.provider,
                        memberSourceId: source.sourceId,
                        memberLabel: source.label,
                        id: `err:${source.provider}:${source.sourceId}`,
                      },
                    ],
                  };
                }
                return { ok: true, items: tagItems(data.items, source) };
              } catch {
                return {
                  ok: false,
                  items: [
                    {
                      kind: "alarm",
                      active: true,
                      name: "member-events-error",
                      title: `${source.label}: ${t("inverterEventsError")}`,
                      startTime: Math.floor(Date.now() / 1000),
                      memberProvider: source.provider,
                      memberSourceId: source.sourceId,
                      memberLabel: source.label,
                      id: `err:${source.provider}:${source.sourceId}`,
                    },
                  ],
                };
              }
            }),
          );
          if (cancelled) return;
          const merged = results.flatMap((row) => row.items || []);
          merged.sort(
            (a, b) => Number(b.startTime || 0) - Number(a.startTime || 0),
          );
          const anyOk = results.some((row) => row.ok);
          setDeyeAlerts({
            loading: false,
            items: merged,
            error: !anyOk && merged.length === 0,
          });
          return;
        }
        const q = ubetterEvents
          ? new URLSearchParams({ sn: selUbetterSn, hours: "168" })
          : new URLSearchParams({ deviceSn: selInverterSn, hours: "168" });
        const path = ubetterEvents ? "/api/ubetter/events" : "/api/deye/alerts";
        const r = await fetch(`${apiUrl(path)}?${q}`, {
          cache: "no-store",
        });
        const data = await r.json().catch(() => ({}));
        if (cancelled) return;
        if (!r.ok || data?.ok === false) {
          setDeyeAlerts({ loading: false, items: [], error: true });
          return;
        }
        setDeyeAlerts({
          loading: false,
          items: Array.isArray(data.items) ? data.items : [],
          error: false,
        });
      } catch {
        if (!cancelled)
          setDeyeAlerts({ loading: false, items: [], error: true });
      }
    };
    setDeyeAlerts((prev) => ({ ...prev, loading: true, error: false }));
    void loadAlerts();
    const id = setInterval(() => void loadAlerts(), 15_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [
    selInverterSn,
    selUbetterSn,
    selPlantId,
    plantDeyeSns,
    plantUbetterSns,
    plantSelectedMembers,
    inverterRows.configured,
    inverterRows.error,
    ubetterRows.configured,
    ubetterRows.error,
    ubetterRows.authFailed,
    ubetterEventsReload,
    t,
  ]);

  useLayoutEffect(() => {
    if (selInverterSn && inverterRows.configured && !inverterRows.error) {
      setDeyeLiveLoading(true);
    }
  }, [selInverterSn, inverterRows.configured, inverterRows.error]);

  useLayoutEffect(() => {
    setDeyeLive(null);
  }, [selInverterSn]);

  useEffect(() => {
    if (
      !selHuaweiStationCode ||
      !huaweiRows.configured ||
      huaweiRows.error ||
      huaweiRows.authFailed
    ) {
      setHuaweiLive(null);
      setHuaweiLiveLoading(false);
      return undefined;
    }
    let cancelled = false;
    const loadHuawei = async () => {
      setHuaweiLiveLoading(true);
      try {
        const q = new URLSearchParams({ stationCodes: selHuaweiStationCode });
        const r = await fetch(`${apiUrl("/api/huawei/power-flow")}?${q}`, {
          cache: "no-store",
        });
        const data = await r.json().catch(() => ({}));
        if (cancelled) return;
        if (r.ok && data.ok && data.configured) {
          const pvW = data.pvPowerW;
          const gridW = data.gridPowerW;
          const loadW = data.loadPowerW;
          setHuaweiLive({
            ok: true,
            pvPowerW:
              pvW != null && Number.isFinite(Number(pvW))
                ? Math.max(0, Number(pvW))
                : null,
            gridPowerW:
              gridW != null && Number.isFinite(Number(gridW))
                ? Number(gridW)
                : null,
            loadPowerW:
              loadW != null && Number.isFinite(Number(loadW))
                ? Math.max(0, Number(loadW))
                : null,
            collectionTime: huaweiCollectionTimeSec(data),
            northboundRateLimited: !!data.northboundRateLimited,
            online: data.online !== false,
          });
        } else if (!cancelled) {
          setHuaweiLive(null);
        }
      } catch {
        if (!cancelled) setHuaweiLive(null);
      } finally {
        if (!cancelled) setHuaweiLiveLoading(false);
      }
    };
    void loadHuawei();
    const id = setInterval(() => void loadHuawei(), HUAWEI_NORTHBOUND_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [
    selHuaweiStationCode,
    huaweiRows.configured,
    huaweiRows.error,
    huaweiRows.authFailed,
  ]);

  useLayoutEffect(() => {
    if (
      selHuaweiStationCode &&
      huaweiRows.configured &&
      !huaweiRows.error &&
      !huaweiRows.authFailed
    ) {
      setHuaweiLiveLoading(true);
    }
  }, [
    selHuaweiStationCode,
    huaweiRows.configured,
    huaweiRows.error,
    huaweiRows.authFailed,
  ]);

  useLayoutEffect(() => {
    setHuaweiLive(null);
  }, [selHuaweiStationCode]);

  useEffect(() => {
    if (
      !selUbetterSn ||
      !ubetterRows.configured ||
      ubetterRows.error ||
      ubetterRows.authFailed
    ) {
      setUbetterLive(null);
      setUbetterLiveLoading(false);
      return undefined;
    }
    let cancelled = false;
    const loadUbetter = async () => {
      setUbetterLiveLoading(true);
      try {
        const q = new URLSearchParams({ sn: selUbetterSn });
        const r = await fetch(`${apiUrl("/api/ubetter/power-flow")}?${q}`, {
          cache: "no-store",
        });
        const data = await r.json().catch(() => ({}));
        if (cancelled) return;
        if (r.ok && data.ok && data.configured) {
          const pvW = data.pvPowerW;
          const gridW = data.gridPowerW;
          const loadW = data.loadPowerW;
          const batW = data.batteryPowerW;
          const soc = data.socPercent;
          setUbetterLive({
            ok: true,
            pvPowerW:
              pvW != null && Number.isFinite(Number(pvW))
                ? Math.max(0, Number(pvW))
                : null,
            gridPowerW:
              gridW != null && Number.isFinite(Number(gridW))
                ? Number(gridW)
                : null,
            loadPowerW:
              loadW != null && Number.isFinite(Number(loadW))
                ? Math.max(0, Number(loadW))
                : null,
            batteryPowerW:
              batW != null && Number.isFinite(Number(batW))
                ? Number(batW)
                : null,
            socPercent:
              soc != null && Number.isFinite(Number(soc)) ? Number(soc) : null,
            offGrid:
              data.offGrid === true
                ? true
                : data.offGrid === false
                  ? false
                  : null,
          });
        } else if (!data?.ubetterAuthFailed) {
          setUbetterLive(null);
        }
      } catch {
        /* keep last value on transient errors */
      } finally {
        if (!cancelled) setUbetterLiveLoading(false);
      }
    };
    void loadUbetter();
    const id = setInterval(() => void loadUbetter(), UBETTER_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [
    selUbetterSn,
    ubetterRows.configured,
    ubetterRows.error,
    ubetterRows.authFailed,
  ]);

  useLayoutEffect(() => {
    if (
      selUbetterSn &&
      ubetterRows.configured &&
      !ubetterRows.error &&
      !ubetterRows.authFailed
    ) {
      setUbetterLiveLoading(true);
    }
  }, [
    selUbetterSn,
    ubetterRows.configured,
    ubetterRows.error,
    ubetterRows.authFailed,
  ]);

  useEffect(() => {
    if (!selPlantId) {
      setPlantLive(null);
      setPlantLiveLoading(false);
      return undefined;
    }
    let cancelled = false;
    const loadPlant = async () => {
      setPlantLiveLoading(true);
      try {
        const r = await fetch(
          apiUrl(`/api/plants/${encodeURIComponent(selPlantId)}/power-flow`),
          { cache: "no-store" },
        );
        const data = await r.json().catch(() => ({}));
        if (cancelled) return;
        if (r.ok && data.ok) {
          const pvW = data.pvPowerW;
          const gridW = data.gridPowerW;
          const gridMeasuredW =
            data.gridMeasuredPowerW != null
              ? data.gridMeasuredPowerW
              : data.gridPowerW;
          const loadW = data.loadPowerW;
          const batW = data.batteryPowerW;
          const soc = data.socPercent;
          const evW = data.evPowerW;
          setPlantLive({
            ok: true,
            name: data.name || "",
            pvPowerW:
              pvW != null && Number.isFinite(Number(pvW))
                ? Math.max(0, Number(pvW))
                : null,
            gridPowerW:
              gridW != null && Number.isFinite(Number(gridW))
                ? Number(gridW)
                : null,
            gridMeasuredPowerW:
              gridMeasuredW != null && Number.isFinite(Number(gridMeasuredW))
                ? Number(gridMeasuredW)
                : null,
            gridMeterMissing: data.gridMeterMissing === true,
            loadPowerW:
              loadW != null && Number.isFinite(Number(loadW))
                ? Math.max(0, Number(loadW))
                : null,
            batteryPowerW:
              batW != null && Number.isFinite(Number(batW))
                ? Number(batW)
                : null,
            socPercent:
              soc != null && Number.isFinite(Number(soc)) ? Number(soc) : null,
            evPowerW:
              evW != null && Number.isFinite(Number(evW))
                ? Math.max(0, Number(evW))
                : null,
            members: Array.isArray(data.members) ? data.members : [],
          });
        } else {
          setPlantLive(null);
        }
      } catch {
        /* keep last value on transient errors */
      } finally {
        if (!cancelled) setPlantLiveLoading(false);
      }
    };
    void loadPlant();
    const id = setInterval(() => void loadPlant(), UBETTER_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [selPlantId]);

  useLayoutEffect(() => {
    if (selPlantId) setPlantLiveLoading(true);
  }, [selPlantId]);

  useLayoutEffect(() => {
    setPlantLive(null);
  }, [selPlantId]);

  useEffect(() => {
    if (
      !selGridlabDeviceId ||
      !gridlabRows.configured ||
      gridlabRows.error ||
      gridlabRows.authFailed
    ) {
      setGridlabLive(null);
      setGridlabLiveLoading(false);
      return undefined;
    }
    let cancelled = false;
    const loadGridlab = async ({ silent = false } = {}) => {
      if (!silent) setGridlabLiveLoading(true);
      try {
        const q = new URLSearchParams({ deviceId: selGridlabDeviceId });
        const r = await fetch(`${apiUrl("/api/gridlab/power-flow")}?${q}`, {
          cache: "no-store",
        });
        const data = await r.json().catch(() => ({}));
        if (cancelled) return;
        if (r.ok && data.ok && data.configured) {
          const pvW = data.pvPowerW;
          const gridW = data.gridPowerW;
          const loadW = data.loadPowerW;
          const batW = data.batteryPowerW;
          const soc = data.socPercent;
          setGridlabLive({
            ok: true,
            pvPowerW:
              pvW != null && Number.isFinite(Number(pvW))
                ? Math.max(0, Number(pvW))
                : null,
            gridPowerW:
              gridW != null && Number.isFinite(Number(gridW))
                ? Number(gridW)
                : null,
            loadPowerW:
              loadW != null && Number.isFinite(Number(loadW))
                ? Math.max(0, Number(loadW))
                : null,
            batteryPowerW:
              batW != null && Number.isFinite(Number(batW))
                ? Number(batW)
                : null,
            socPercent:
              soc != null && Number.isFinite(Number(soc)) ? Number(soc) : null,
            stale: !!data.stale,
          });
        } else if (
          !data?.gridlabAuthFailed &&
          data?.reason !== "gridlab_login_failed"
        ) {
          setGridlabLive(null);
        }
      } catch {
        /* keep last value on transient errors */
      } finally {
        if (!cancelled && !silent) setGridlabLiveLoading(false);
      }
    };
    void loadGridlab({ silent: false });
    const id = setInterval(
      () => void loadGridlab({ silent: true }),
      GRIDLAB_POLL_MS,
    );
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [
    selGridlabDeviceId,
    gridlabRows.configured,
    gridlabRows.error,
    gridlabRows.authFailed,
  ]);

  useLayoutEffect(() => {
    if (
      selGridlabDeviceId &&
      gridlabRows.configured &&
      !gridlabRows.error &&
      !gridlabRows.authFailed
    ) {
      setGridlabLiveLoading(true);
    }
  }, [
    selGridlabDeviceId,
    gridlabRows.configured,
    gridlabRows.error,
    gridlabRows.authFailed,
  ]);

  useEffect(() => {
    if (!selEvPortsAcdc) {
      setEvPortsLive({
        loading: false,
        powerW: null,
        activeSessions: 0,
        acdc: null,
      });
      return undefined;
    }
    let cancelled = false;
    const acdc = selEvPortsAcdc;
    const load = async () => {
      setEvPortsLive((prev) => ({ ...prev, loading: true, acdc }));
      try {
        const q = new URLSearchParams({ acdc });
        const r = await fetch(`${apiUrl("/api/b2b/ev-ports-power")}?${q}`, {
          cache: "no-store",
        });
        const data = await r.json().catch(() => ({}));
        if (cancelled) return;
        if (
          r.ok &&
          data?.ok &&
          data.powerW != null &&
          Number.isFinite(Number(data.powerW))
        ) {
          setEvPortsLive({
            loading: false,
            powerW: Math.max(0, Number(data.powerW)),
            activeSessions: Number(data.activeSessions) || 0,
            acdc,
          });
        } else {
          setEvPortsLive({
            loading: false,
            powerW: null,
            activeSessions: 0,
            acdc,
          });
        }
      } catch {
        if (!cancelled)
          setEvPortsLive({
            loading: false,
            powerW: null,
            activeSessions: 0,
            acdc,
          });
      }
    };
    void load();
    const id = setInterval(() => void load(), 15_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [selEvPortsAcdc]);

  useEffect(() => {
    if (!selInverterSn || !inverterRows.configured || inverterRows.error) {
      solarInsolationInitialFetchRef.current = true;
      setSolarForecast({
        loading: false,
        todayPct: null,
        todayCloudy: null,
        tomorrowPct: null,
        hintKey: null,
      });
      return undefined;
    }
    solarInsolationInitialFetchRef.current = true;
    let cancelled = false;
    const load = async () => {
      if (solarInsolationInitialFetchRef.current) {
        setSolarForecast({
          loading: true,
          todayPct: null,
          todayCloudy: null,
          tomorrowPct: null,
          hintKey: null,
        });
      }
      try {
        const q = new URLSearchParams({ deviceSn: selInverterSn });
        const r = await fetch(`${apiUrl("/api/deye/solar-insolation")}?${q}`, {
          cache: "no-store",
        });
        const data = await r.json().catch(() => ({}));
        if (cancelled) return;
        if (!r.ok) {
          setSolarForecast({
            loading: false,
            todayPct: null,
            todayCloudy: null,
            tomorrowPct: null,
            hintKey: "solarInsolationUnavailable",
          });
          return;
        }
        if (!data.configured) {
          setSolarForecast({
            loading: false,
            todayPct: null,
            todayCloudy: null,
            tomorrowPct: null,
            hintKey: null,
          });
          return;
        }
        const td = data.today;
        const tm = data.tomorrow;
        const tp = td?.insolationPct;
        const mp = tm?.insolationPct;
        if (
          data.ok &&
          tp != null &&
          mp != null &&
          Number.isFinite(Number(tp)) &&
          Number.isFinite(Number(mp))
        ) {
          const cloudy = td?.cloudy;
          setSolarForecast({
            loading: false,
            todayPct: Math.max(0, Math.min(100, Math.round(Number(tp)))),
            todayCloudy: typeof cloudy === "boolean" ? cloudy : null,
            tomorrowPct: Math.max(0, Math.min(100, Math.round(Number(mp)))),
            hintKey: null,
          });
          return;
        }
        const d = data.detail;
        if (d === "no_station_coordinates") {
          setSolarForecast({
            loading: false,
            todayPct: null,
            todayCloudy: null,
            tomorrowPct: null,
            hintKey: "solarInsolationNoCoords",
          });
        } else {
          setSolarForecast({
            loading: false,
            todayPct: null,
            todayCloudy: null,
            tomorrowPct: null,
            hintKey: "solarInsolationUnavailable",
          });
        }
      } catch {
        if (!cancelled) {
          setSolarForecast({
            loading: false,
            todayPct: null,
            todayCloudy: null,
            tomorrowPct: null,
            hintKey: "solarInsolationUnavailable",
          });
        }
      } finally {
        solarInsolationInitialFetchRef.current = false;
      }
    };
    void load();
    const id = setInterval(load, 3_600_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [selInverterSn, inverterRows.configured, inverterRows.error]);

  const onStationChange = useCallback((e) => {
    const v = e.target.value;
    setStationFilter(v);
    const u = new URL(window.location.href);
    const t = v.trim();
    if (t) u.searchParams.set("station", t);
    else u.searchParams.delete("station");
    window.history.replaceState({}, "", u);
  }, []);

  const openKiosk = useCallback(() => {
    try {
      const next = openEmsUrlWithKiosk(window.location.href);
      window.history.pushState({}, "", next);
      window.dispatchEvent(new PopStateEvent("popstate"));
    } catch {
      /* ignore */
    }
  }, []);

  const exitKiosk = useCallback(() => {
    try {
      const next = openEmsUrlWithoutKiosk(window.location.href);
      window.history.replaceState({}, "", next);
      window.dispatchEvent(new PopStateEvent("popstate"));
    } catch {
      /* ignore */
    }
  }, []);

  useScreenWakeLock(kioskMode);

  useEffect(() => {
    if (!kioskMode) return undefined;
    document.documentElement.classList.add("open-ems-kiosk");
    document.documentElement.setAttribute("data-theme", "light");
    return () => {
      document.documentElement.classList.remove("open-ems-kiosk");
    };
  }, [kioskMode]);

  const pageShareUrl = usePageShareUrl();

  const [shareModalOpen, setShareModalOpen] = useState(false);
  const [shareModalUrl, setShareModalUrl] = useState("");
  const [shareModalCopied, setShareModalCopied] = useState(false);
  const [shareModalCopyFailed, setShareModalCopyFailed] = useState(false);
  const openGraphShareQrModal = useCallback(async (e) => {
    e.preventDefault();
    e.stopPropagation();
    const payload = await buildSharePageModalPayload();
    if (!payload) return;
    setShareModalUrl(payload.url);
    setShareModalCopied(payload.copied);
    setShareModalCopyFailed(payload.copyFailed);
    setShareModalOpen(true);
  }, []);
  const closeShareModal = useCallback(() => {
    setShareModalOpen(false);
  }, []);

  /** When the selected inverter has bound EV port(s), select the first in the header dropdown. */
  useEffect(() => {
    if (inverterRows.loading || inverterRows.error || !inverterRows.configured)
      return;
    if (boundEvPortNumbers.length === 0) return;
    const current = stationFilter.trim();
    const want =
      current && boundEvPortNumbers.includes(current)
        ? current
        : boundEvPortNumbers[0];
    if (!want) return;
    setStationFilter((prev) => {
      if (prev.trim() === want) return prev;
      try {
        const u = new URL(window.location.href);
        u.searchParams.set("station", want);
        window.history.replaceState({}, "", u);
      } catch {
        /* ignore */
      }
      return want;
    });
  }, [
    boundEvPortNumbers,
    stationFilter,
    inverterRows.loading,
    inverterRows.error,
    inverterRows.configured,
  ]);

  const catalogByNumber = useMemo(() => {
    const map = new Map();
    for (const row of evPortCatalog.items) {
      const num = String(row.number || row.sourceId || "").trim();
      if (num) map.set(num, row);
    }
    return map;
  }, [evPortCatalog.items]);
  const portSelectOptions = useMemo(() => {
    const withLocation = (row) => {
      const num = String(row.number || "").trim();
      const cat = catalogByNumber.get(num);
      return {
        ...row,
        number: num,
        address: row.address || cat?.address || "",
        location:
          row.location || row.address || cat?.location || cat?.address || "",
        powerWt: row.powerWt ?? cat?.powerWt ?? null,
        maxPowerWt: row.maxPowerWt ?? cat?.maxPowerWt ?? null,
      };
    };
    let base = chargingPorts.items.map(withLocation);
    if (siteEvPortNumbers.length > 0) {
      const allowed = new Set(siteEvPortNumbers);
      base = base.filter((row) => allowed.has(String(row.number)));
      for (const num of siteEvPortNumbers) {
        if (!base.some((row) => String(row.number) === num)) {
          const cat = catalogByNumber.get(num);
          base = [
            ...base,
            withLocation({
              number: num,
              label: num,
              address: cat?.address || "",
              distanceMeters: null,
              powerWt: cat?.powerWt ?? null,
              maxPowerWt: cat?.maxPowerWt ?? null,
            }),
          ];
        }
      }
      base = [...base].sort((a, b) =>
        String(a.number).localeCompare(String(b.number), undefined, {
          numeric: true,
        }),
      );
    }
    const s = stationFilter.trim();
    if (!s || base.some((x) => String(x.number) === s)) {
      return base;
    }
    const cat = catalogByNumber.get(s);
    return [
      ...base,
      withLocation({
        number: s,
        label: s,
        address: cat?.address || "",
        distanceMeters: null,
        powerWt: cat?.powerWt ?? null,
        maxPowerWt: cat?.maxPowerWt ?? null,
      }),
    ];
  }, [chargingPorts.items, stationFilter, siteEvPortNumbers, catalogByNumber]);
  const evPortsUsedCount =
    siteEvPortNumbers.length > 0
      ? siteEvPortNumbers.length
      : chargingPorts.items.length;
  const evStationOpenHref = useMemo(
    () =>
      evStationOpenUrl({
        station: stationFilter.trim(),
        boundPorts: siteEvPortNumbers,
      }),
    [stationFilter, siteEvPortNumbers],
  );

  /** Poll station-status for all inverter-bound EV ports (sum power on the EV node). */
  useEffect(() => {
    const ports = evStationPowerPortsToPoll({
      stationFilter,
      boundPortNumbers: siteEvPortNumbers,
    });
    const tariffPort = stationFilter.trim() || ports[0] || "";
    if (ports.length === 0) {
      setEvStationPowerW(null);
      setEvStationTariffUahPerKwh(null);
      setEvStationPowerLoading(false);
      return undefined;
    }
    let cancelled = false;
    let first = true;
    const parsePowerFromStationStatus = (data) => {
      if (!data || typeof data !== "object") return null;
      if (data.lastJobPresented === false) return 0;
      const job = data.lastJob;
      if (!job || typeof job !== "object") return 0;
      if (job.deviceOnline === false) return 0;
      const st = String(job.state || "")
        .toUpperCase()
        .replace(/-/g, "_");
      if (st !== "IN_PROGRESS") return 0;
      const p = job.powerWt;
      if (p == null || !Number.isFinite(Number(p))) return 0;
      return Math.max(0, Number(p));
    };
    const tick = async () => {
      if (first) setEvStationPowerLoading(true);
      try {
        const rows = await Promise.all(
          ports.map(async (port) => {
            const q = new URLSearchParams({ station_number: port });
            const r = await fetch(apiUrl(`/api/b2b/station-status?${q}`), {
              cache: "no-store",
            });
            const data = await r.json().catch(() => null);
            if (!r.ok || !data || typeof data !== "object") {
              return { port, data: null, power: null };
            }
            return { port, data, power: parsePowerFromStationStatus(data) };
          }),
        );
        if (!cancelled) {
          if (rows.every((row) => row.power == null)) {
            setEvStationPowerW(null);
            setEvStationTariffUahPerKwh(null);
          } else {
            setEvStationPowerW(
              rows.reduce((sum, row) => sum + (row.power ?? 0), 0),
            );
            const tariffRow =
              rows.find((row) => String(row.port) === tariffPort) ??
              rows.find((row) => row.data) ??
              null;
            setEvStationTariffUahPerKwh(
              tariffRow?.data
                ? tariffUahPerKwhFromPortRow(tariffRow.data)
                : null,
            );
          }
        }
      } catch {
        if (!cancelled) {
          setEvStationPowerW(null);
          setEvStationTariffUahPerKwh(null);
        }
      } finally {
        if (!cancelled) {
          setEvStationPowerLoading(false);
          first = false;
        }
      }
    };
    void tick();
    const id = setInterval(() => void tick(), 15_000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [stationFilter, siteEvPortNumbers]);

  /** Prefer selected port list price; else monthly retail when no port selected; else fleet average. */
  const evDisplayTariffUahPerKwh = useMemo(() => {
    const selectedPort = stationFilter.trim();
    if (selectedPort) {
      const selected = chargingPorts.items.find(
        (x) => String(x?.number) === selectedPort,
      );
      const fromList = tariffUahPerKwhFromPortRow(selected);
      if (fromList != null) return fromList;
      if (
        evStationTariffUahPerKwh != null &&
        Number.isFinite(evStationTariffUahPerKwh)
      ) {
        return evStationTariffUahPerKwh;
      }
    }
    if (
      !selectedPort &&
      landingExportMetric === LANDING_EXPORT_METRIC.MONTHLY_RATES &&
      boundEvPortNumbers.length > 0
    ) {
      const ctx = landingMonthlyRatesRetailFromTotals(landingTotals);
      if (ctx?.retail != null && Number.isFinite(Number(ctx.retail))) {
        return Number(ctx.retail);
      }
    }
    const fromSessions = volumeWeightedActiveEvSessionTariffUahPerKwh(
      chargingPorts.items,
    );
    if (fromSessions != null && Number.isFinite(fromSessions))
      return fromSessions;
    if (
      !evChargingNetworkTariff.loading &&
      evChargingNetworkTariff.value != null &&
      Number.isFinite(evChargingNetworkTariff.value)
    ) {
      return evChargingNetworkTariff.value;
    }
    return null;
  }, [
    chargingPorts.items,
    stationFilter,
    evStationTariffUahPerKwh,
    evChargingNetworkTariff.loading,
    evChargingNetworkTariff.value,
    landingExportMetric,
    boundEvPortNumbers.length,
    landingTotals,
  ]);

  const consumptionMw = realtimePower?.powerMw ?? 0;
  const liveMinerW =
    minerSnap?.configured &&
    minerSnap.powerW != null &&
    Number.isFinite(minerSnap.powerW)
      ? Math.max(0, minerSnap.powerW)
      : null;

  /* simTick triggers a periodic re-render so Kyiv-time simulation updates */
  void simTick;
  const sim = essAnySelected
    ? { solarW: 0, gridW: 0, essW: 0, minerW: 0, consumptionW: 0 }
    : computeSimulatedSources(consumptionMw, liveMinerW);

  const { solarW, gridW, essW } = sim;

  const fleetDeyeAggregateActive =
    !essAnySelected &&
    inverterRows.configured &&
    !inverterRows.error &&
    fleetDeyeAggregate.okResponses > 0;
  const fleetHuaweiTelemetryActive =
    !essAnySelected &&
    huaweiRows.configured &&
    !huaweiRows.error &&
    !huaweiRows.authFailed &&
    fleetHuaweiAggregate.okResponses > 0;
  /** Live fleet PV: sum Deye + Huawei (and future backends — extend fleetSolarPvW). */
  const fleetSolarTelemetryActive =
    fleetDeyeAggregateActive || fleetHuaweiTelemetryActive;
  const fleetSolarPvW =
    (fleetDeyeAggregateActive ? fleetDeyeAggregate.pvW : 0) +
    (fleetHuaweiTelemetryActive ? fleetHuaweiAggregate.pvW : 0);
  /** Live fleet load: sum Deye + Huawei (extend fleetLoadW for new ESS backends). */
  const fleetLoadTelemetryActive =
    fleetDeyeAggregateActive || fleetHuaweiTelemetryActive;
  const fleetLoadW =
    (fleetDeyeAggregateActive ? fleetDeyeAggregate.loadW : 0) +
    (fleetHuaweiTelemetryActive ? fleetHuaweiAggregate.loadW : 0);
  /** Live fleet battery (signed): sum Deye + Huawei batteryPowerW when present on power-flow. */
  const fleetBatteryTelemetryActive =
    fleetDeyeAggregateActive || fleetHuaweiTelemetryActive;
  const fleetBatteryW =
    (fleetDeyeAggregateActive ? fleetDeyeAggregate.batteryW : 0) +
    (fleetHuaweiTelemetryActive ? fleetHuaweiAggregate.batteryW : 0);

  /** B2B aggregate charging power (W) from 220-km when /realtime-power has been received (powerMw in MW). */
  const b2bAggregateEvChargingW =
    realtimePower != null && Number.isFinite(Number(realtimePower.powerMw))
      ? Math.max(0, Number(realtimePower.powerMw) * 1e6)
      : null;
  /** Fleet aggregate EV: 220-km B2B only (no inverter grid emulation). */
  const aggregateEvFlowW = !essAnySelected
    ? b2bAggregateEvChargingW != null
      ? b2bAggregateEvChargingW
      : 0
    : 0;

  const useLivePvDeye =
    Boolean(selInverterSn) &&
    deyeLive?.pvPowerW != null &&
    Number.isFinite(deyeLive.pvPowerW);
  const useLivePvHuawei =
    Boolean(selHuaweiStationCode) &&
    huaweiLive?.pvPowerW != null &&
    Number.isFinite(huaweiLive.pvPowerW);
  const useLivePvUbetter =
    Boolean(selUbetterSn) &&
    ubetterLive?.pvPowerW != null &&
    Number.isFinite(ubetterLive.pvPowerW);
  const useLivePvPlant =
    Boolean(selPlantId) &&
    plantLive?.pvPowerW != null &&
    Number.isFinite(plantLive.pvPowerW);
  const useLivePvGridlab =
    Boolean(selGridlabDeviceId) &&
    gridlabLive?.pvPowerW != null &&
    Number.isFinite(gridlabLive.pvPowerW);
  const useLivePv =
    useLivePvDeye ||
    useLivePvHuawei ||
    useLivePvUbetter ||
    useLivePvPlant ||
    useLivePvGridlab;
  const rawPvW = useLivePvDeye
    ? Math.max(0, deyeLive.pvPowerW)
    : useLivePvHuawei
      ? Math.max(0, huaweiLive.pvPowerW)
      : useLivePvUbetter
        ? Math.max(0, ubetterLive.pvPowerW)
        : useLivePvPlant
          ? Math.max(0, plantLive.pvPowerW)
          : useLivePvGridlab
            ? Math.max(0, gridlabLive.pvPowerW)
            : null;
  const rawDisplaySolarW = essAnySelected
    ? useLivePv
      ? rawPvW
      : null
    : fleetSolarTelemetryActive
      ? fleetSolarPvW
      : solarW;
  const displaySolarW =
    rawDisplaySolarW != null && usesDeyeFlowBalance(selInverterSn)
      ? rawDisplaySolarW * DEYE_FLOW_BALANCE_PV_FACTOR
      : rawDisplaySolarW;
  /** Aggregate EV charging (B2B) is misleading next to a single site — hide when an inverter/plant is selected. */
  const showEvAggregate = !essAnySelected;
  const useLiveGridDeye =
    Boolean(selInverterSn) &&
    deyeLive?.gridPowerW != null &&
    Number.isFinite(deyeLive.gridPowerW);
  const useLiveGridHuawei =
    Boolean(selHuaweiStationCode) &&
    huaweiLive?.gridPowerW != null &&
    Number.isFinite(huaweiLive.gridPowerW);
  const useLiveGridUbetter =
    Boolean(selUbetterSn) &&
    ubetterLive?.gridPowerW != null &&
    Number.isFinite(ubetterLive.gridPowerW);
  const useLiveGridPlant =
    Boolean(selPlantId) &&
    plantLive?.gridPowerW != null &&
    Number.isFinite(plantLive.gridPowerW);
  const useLiveGridGridlab =
    Boolean(selGridlabDeviceId) &&
    gridlabLive?.gridPowerW != null &&
    Number.isFinite(gridlabLive.gridPowerW);
  /** No fleet ESS selected: do not sum inverter grid — hub grid is derived from balance below. */
  const effectiveGridW = essAnySelected
    ? useLiveGridGridlab
      ? gridlabLive.gridPowerW
      : useLiveGridPlant
        ? plantLive.gridPowerW
        : useLiveGridUbetter
          ? ubetterLive.gridPowerW
          : useLiveGridHuawei
            ? huaweiLive.gridPowerW
            : useLiveGridDeye
              ? deyeLive.gridPowerW
              : null
    : gridW;
  const useLiveEssDeye =
    Boolean(selInverterSn) &&
    deyeLive?.batteryPowerW != null &&
    Number.isFinite(deyeLive.batteryPowerW);
  const useLiveEssUbetter =
    Boolean(selUbetterSn) &&
    ubetterLive?.batteryPowerW != null &&
    Number.isFinite(ubetterLive.batteryPowerW);
  const useLiveEssPlant =
    Boolean(selPlantId) &&
    plantLive?.batteryPowerW != null &&
    Number.isFinite(plantLive.batteryPowerW);
  const useLiveEssGridlab =
    Boolean(selGridlabDeviceId) &&
    gridlabLive?.batteryPowerW != null &&
    Number.isFinite(gridlabLive.batteryPowerW);
  const displayEssW = essAnySelected
    ? useLiveEssGridlab
      ? gridlabLive.batteryPowerW
      : useLiveEssPlant
        ? plantLive.batteryPowerW
        : useLiveEssUbetter
          ? ubetterLive.batteryPowerW
          : useLiveEssDeye
            ? deyeLive.batteryPowerW
            : null
    : fleetBatteryTelemetryActive
      ? fleetBatteryW
      : essW;
  /** Miner: B2B /api/b2b/miner-power (220-km) only — no simulated miner in fleet view. */
  const displayMinerW = showMinerNode ? liveMinerW : null;
  const minerFlowW = showMinerNode ? (liveMinerW ?? 0) : 0;
  const plantEvLiveW = plantHasEvPorts
    ? evStationPowerW != null
      ? evStationPowerW
      : plantLive?.evPowerW != null && Number.isFinite(plantLive.evPowerW)
        ? Math.max(0, plantLive.evPowerW)
        : 0
    : 0;
  /** Plant hub: solar + grid + battery = load + EV. */
  const plantBalance = (() => {
    if (!selPlantId || !plantLive) return null;
    // No cabinet meter reading: show "no data" instead of a made-up balance.
    if (plantLive.gridMeterMissing) return null;
    const solarW =
      plantLive.pvPowerW != null && Number.isFinite(plantLive.pvPowerW)
        ? Math.max(0, plantLive.pvPowerW)
        : 0;
    const batteryW =
      plantLive.batteryPowerW != null &&
      Number.isFinite(plantLive.batteryPowerW)
        ? plantLive.batteryPowerW
        : 0;
    const gridMeasuredW =
      plantLive.gridMeasuredPowerW != null &&
      Number.isFinite(plantLive.gridMeasuredPowerW)
        ? plantLive.gridMeasuredPowerW
        : plantLive.gridPowerW != null && Number.isFinite(plantLive.gridPowerW)
          ? plantLive.gridPowerW
          : 0;
    const hasSources =
      plantLive.pvPowerW != null ||
      plantLive.gridMeasuredPowerW != null ||
      plantLive.gridPowerW != null ||
      plantLive.batteryPowerW != null;
    if (!hasSources) {
      return plantLive.loadPowerW != null &&
        Number.isFinite(plantLive.loadPowerW)
        ? {
            loadW: Math.max(0, plantLive.loadPowerW),
            gridW:
              plantLive.gridPowerW != null &&
              Number.isFinite(plantLive.gridPowerW)
                ? plantLive.gridPowerW
                : null,
          }
        : null;
    }
    return plantKirchhoffBalance({
      solarW,
      batteryW,
      gridMeasuredW,
      evW: plantEvLiveW,
    });
  })();
  const plantDerivedLoadW = plantBalance?.loadW ?? null;
  const displayLoadW = fleetLoadTelemetryActive
    ? fleetLoadW
    : Boolean(selGridlabDeviceId) &&
        gridlabLive?.loadPowerW != null &&
        Number.isFinite(gridlabLive.loadPowerW)
      ? Math.max(0, gridlabLive.loadPowerW)
      : Boolean(selPlantId)
        ? plantDerivedLoadW
        : Boolean(selUbetterSn) &&
            ubetterLive?.loadPowerW != null &&
            Number.isFinite(ubetterLive.loadPowerW)
          ? Math.max(0, ubetterLive.loadPowerW)
          : Boolean(selHuaweiStationCode) &&
              huaweiLive?.loadPowerW != null &&
              Number.isFinite(huaweiLive.loadPowerW)
            ? Math.max(0, huaweiLive.loadPowerW)
            : Boolean(selInverterSn) &&
                deyeLive?.loadPowerW != null &&
                Number.isFinite(deyeLive.loadPowerW)
              ? Math.max(0, deyeLive.loadPowerW)
              : null;
  const useSpecialGridBalance =
    usesDeyeFlowBalance(selInverterSn) &&
    displaySolarW != null &&
    displayEssW != null &&
    displayLoadW != null;
  /**
   * Fleet hub: Deye ``batteryPowerW`` signed (+ discharge, − charge). Card uses ``abs(battery)``.
   * Closure: solar + grid + battery = load + EV + miner  ⇔  grid = load + EV + miner − battery − solar.
   */
  const fleetCompensatedGridW =
    !essAnySelected &&
    fleetSolarTelemetryActive &&
    fleetLoadTelemetryActive &&
    fleetBatteryTelemetryActive &&
    displaySolarW != null &&
    Number.isFinite(displaySolarW) &&
    displayLoadW != null &&
    Number.isFinite(displayLoadW) &&
    displayEssW != null &&
    Number.isFinite(displayEssW)
      ? displayLoadW +
        aggregateEvFlowW +
        minerFlowW -
        displayEssW -
        displaySolarW
      : null;
  const displayGridW = useSpecialGridBalance
    ? displayLoadW - displaySolarW - displayEssW
    : fleetCompensatedGridW != null
      ? fleetCompensatedGridW
      : Boolean(selPlantId) && plantBalance?.gridW != null
        ? plantBalance.gridW
        : effectiveGridW;

  /** B2B EV port selected without a site ESS: diagram is virtual grid → EV only (220-km station power). */
  const evPortFocusMode = !essAnySelected && Boolean(stationFilter.trim());
  /** EV DC/AC aggregate selected as ESS source: grid → all active sessions of that type. */
  const evPortsFocusMode = selEvPortsAggregate;
  const evOnlyFocusMode = evPortFocusMode || evPortsFocusMode;
  const evPortsDisplayPowerW = evPortsFocusMode
    ? evPortsLive.loading && evPortsLive.powerW == null
      ? null
      : Math.max(0, Number(evPortsLive.powerW ?? 0))
    : null;
  const evOnlyGraphLoading =
    (evPortFocusMode && evStationPowerLoading && evStationPowerW == null) ||
    (evPortsFocusMode && evPortsLive.loading && evPortsDisplayPowerW == null);
  const deyeInverterOffline =
    Boolean(selInverterSn) && deyeLive?.online === false;
  const huaweiInverterOffline =
    Boolean(selHuaweiStationCode) && huaweiLive?.online === false;
  const graphInverterOffline = deyeInverterOffline || huaweiInverterOffline;
  const deyeOffGrid =
    Boolean(selInverterSn) &&
    deyeLive?.offGrid === true &&
    !deyeInverterOffline;
  const ubetterOffGrid = Boolean(selUbetterSn) && ubetterLive?.offGrid === true;
  const graphOffGrid = deyeOffGrid || ubetterOffGrid;
  const graphDisplaySolarW =
    evOnlyFocusMode || graphInverterOffline ? null : displaySolarW;
  const graphDisplayLoadW =
    evOnlyFocusMode || graphInverterOffline ? null : displayLoadW;
  const graphDisplayEssW =
    evOnlyFocusMode || graphInverterOffline ? null : displayEssW;
  const graphDisplayMinerW = evOnlyFocusMode ? null : displayMinerW;
  const graphMinerFlowW = evOnlyFocusMode ? 0 : minerFlowW;
  const graphDisplayGridW = evPortFocusMode
    ? evStationPowerLoading && evStationPowerW == null
      ? null
      : Math.max(0, Number(evStationPowerW ?? 0))
    : evPortsFocusMode
      ? evPortsDisplayPowerW
      : graphInverterOffline || graphOffGrid
        ? null
        : displayGridW;
  const graphDisplayEssCharging =
    graphDisplayEssW != null && graphDisplayEssW < 0;

  const flowUpdatedAtSec = selHuaweiStationCode
    ? (huaweiLive?.collectionTime ?? null)
    : selInverterSn
      ? (deyeLive?.collectionTime ?? null)
      : null;

  const loadFlowActive = graphDisplayLoadW != null && graphDisplayLoadW > 0;
  const solarFlowActive = graphDisplaySolarW != null && graphDisplaySolarW > 0;
  const solarForecastIconChar =
    selInverterSn &&
    !solarForecast.loading &&
    solarForecast.todayCloudy === true
      ? "🌤️"
      : "☀️";
  const solarForecastIconAria =
    selInverterSn && !solarForecast.loading && solarForecast.todayPct != null
      ? solarForecast.todayCloudy === true
        ? t("solarForecastIconAriaCloudy")
        : t("solarForecastIconAriaClear")
      : undefined;
  const gridFlowActive =
    graphDisplayGridW != null && Math.abs(graphDisplayGridW) > 0;
  const gridSelling = graphDisplayGridW != null && graphDisplayGridW < 0;
  const plantEvDisplayPowerW = plantHasEvPorts
    ? evStationPowerW != null
      ? evStationPowerW
      : plantLive?.evPowerW != null && Number.isFinite(plantLive.evPowerW)
        ? Math.max(0, plantLive.evPowerW)
        : null
    : null;
  const stationEvFlowActive =
    !showEvAggregate &&
    Boolean(stationFilter.trim()) &&
    (evStationPowerW ?? 0) > 0;
  const evFlowActive =
    (evPortFocusMode && (evStationPowerW ?? 0) > 0) ||
    (evPortsFocusMode && (evPortsDisplayPowerW ?? 0) > 0) ||
    (showEvAggregate && !evOnlyFocusMode && aggregateEvFlowW > 0) ||
    stationEvFlowActive ||
    (plantHasEvPorts && (plantEvDisplayPowerW ?? 0) > 0);
  const hasFlow =
    evFlowActive ||
    gridFlowActive ||
    solarFlowActive ||
    loadFlowActive ||
    (graphDisplayEssW != null && Math.abs(graphDisplayEssW) > 0) ||
    (showMinerNode && graphMinerFlowW > 0);
  const geom = useMemo(
    () => computeWideGeometry(graphWidth, { kiosk: kioskMode }),
    [graphWidth, kioskMode],
  );
  const graphAnchorPct = useMemo(
    () =>
      (edgeInsetPx(graphWidth, { kiosk: kioskMode }) /
        Math.max(graphWidth, 1)) *
      100,
    [graphWidth, kioskMode],
  );
  const gridDamMonthAvgUahPerKwh = useMemo(() => {
    const dam = landingTotals?.dam;
    if (!dam?.configured) return null;
    const x = dam.currentAvgUahPerKwh;
    return typeof x === "number" && Number.isFinite(x) ? x : null;
  }, [landingTotals]);

  const gridDamTariffUahPerKwh = useMemo(() => {
    const today = kyivCalendarIsoForDam();
    const h = kyivWallHour0to23();
    const snap = damKyivTodayHourly;
    if (
      !snap.loading &&
      snap.oreeConfigured &&
      snap.tradeDayIso === today &&
      snap.hourlyUahPerKwh &&
      snap.hourlyUahPerKwh.length >= 24 &&
      h != null
    ) {
      const raw = snap.hourlyUahPerKwh[h];
      const n = Number(raw);
      if (Number.isFinite(n)) return n;
    }
    return gridDamMonthAvgUahPerKwh;
  }, [damKyivTodayHourly, gridDamMonthAvgUahPerKwh]);

  const gBuy = geom.gridLine;
  const gSell = geom.gridLineSelling;

  const gridLineCoords = gridSelling
    ? { ...gSell, active: hasFlow && gridFlowActive }
    : { ...gBuy, active: hasFlow && gridFlowActive };

  const gridDotPath = gridSelling
    ? flowMotionPath(gSell.start.x, gSell.start.y, gSell.end.x, gSell.end.y)
    : flowMotionPath(gBuy.start.x, gBuy.start.y, gBuy.end.x, gBuy.end.y);

  const essActive =
    hasFlow && graphDisplayEssW != null && Math.abs(graphDisplayEssW) > 0;
  /** Motion dots that travel *into* the hub (line ends at EMS): solar, grid import, ESS discharge. */
  const hubLogoInboundFlow =
    solarFlowActive ||
    (!gridSelling && gridLineCoords.active) ||
    (essActive && !graphDisplayEssCharging);
  const essCoords = graphDisplayEssCharging
    ? geom.essLineCharging
    : geom.essLine;
  const essPath = graphDisplayEssCharging
    ? flowMotionPath(
        geom.essLineCharging.start.x,
        geom.essLineCharging.start.y,
        geom.essLineCharging.end.x,
        geom.essLineCharging.end.y,
      )
    : flowMotionPath(
        geom.essLine.start.x,
        geom.essLine.start.y,
        geom.essLine.end.x,
        geom.essLine.end.y,
      );

  const tf = minerSnap?.tariffUahPerKwh;
  const minerLabel = t("nodeMiner");

  const fleetDeyePollBusy =
    showEvAggregate &&
    !essAnySelected &&
    inverterRows.configured &&
    !inverterRows.error &&
    inverterRows.items.some((r) => String(r.deviceSn || "").trim()) &&
    fleetDeyeAggregate.loading &&
    fleetDeyeAggregate.okResponses === 0;
  const evBusy = fleetDeyePollBusy;

  const essSocPercent = useMemo(() => {
    const plantId = selPlantId.trim();
    if (plantId) {
      const v = plantLive?.socPercent;
      return v != null && Number.isFinite(Number(v)) ? Number(v) : undefined;
    }
    const glId = selGridlabDeviceId.trim();
    if (glId) {
      const v = gridlabLive?.socPercent;
      return v != null && Number.isFinite(Number(v)) ? Number(v) : undefined;
    }
    const ubSn = selUbetterSn.trim();
    if (ubSn) {
      const v = ubetterLive?.socPercent;
      return v != null && Number.isFinite(Number(v)) ? Number(v) : undefined;
    }
    const sn = selInverterSn.trim();
    if (!sn) return undefined;
    const row = deyeCombinedItems.find((r) => r.representativeSn === sn);
    if (row) {
      const avg = averageFiniteSocForDeyeRow(row, socBySn);
      if (avg != null) return avg;
    }
    const v = socBySn[sn];
    return v != null && Number.isFinite(Number(v)) ? Number(v) : undefined;
  }, [
    selInverterSn,
    selUbetterSn,
    selGridlabDeviceId,
    selPlantId,
    ubetterLive?.socPercent,
    gridlabLive?.socPercent,
    plantLive?.socPercent,
    deyeCombinedItems,
    socBySn,
  ]);
  const essSocHasKey = essSocPercent != null && Number.isFinite(essSocPercent);
  const essSocPending = Boolean(
    (selInverterSn.trim() &&
      essSocPercent == null &&
      (socListLoading || deyeLiveLoading)) ||
    (selUbetterSn.trim() && essSocPercent == null && ubetterLiveLoading) ||
    (selPlantId.trim() && essSocPercent == null && plantLiveLoading) ||
    (selGridlabDeviceId.trim() && essSocPercent == null && gridlabLiveLoading),
  );

  /** Same rule as ``requestDischarge2Pct``: no headroom to discharge toward the selected floor. */
  const dischargeGoDisabledInsufficientSoc = useMemo(() => {
    if (
      !essSocHasKey ||
      essSocPercent == null ||
      !Number.isFinite(Number(essSocPercent))
    ) {
      return false;
    }
    const cur = Number(essSocPercent);
    const targetSoc = Math.round(Number(dischargeSocDeltaPct));
    return cur <= targetSoc + 0.05;
  }, [essSocHasKey, essSocPercent, dischargeSocDeltaPct]);

  const dischargeGoHoverTitle = useMemo(() => {
    const sn = selInverterSn.trim();
    if (sn && !essSocHasKey) {
      return t("dischargeConfirmNoSoc");
    }
    if (dischargeGoDisabledInsufficientSoc && essSocHasKey) {
      return t("dischargeGoDisabledTooltip", {
        target: inverterSocFmt.format(Math.round(Number(dischargeSocDeltaPct))),
      });
    }
    return t("dischargeSoc2Hint");
  }, [
    selInverterSn,
    essSocHasKey,
    dischargeGoDisabledInsufficientSoc,
    dischargeSocDeltaPct,
    inverterSocFmt,
    t,
  ]);

  const clearDischargeHoverTipTimer = useCallback(() => {
    if (dischargeHoverTipTimerRef.current != null) {
      clearTimeout(dischargeHoverTipTimerRef.current);
      dischargeHoverTipTimerRef.current = null;
    }
  }, []);

  const onDischargeGoWrapMouseEnter = useCallback(() => {
    clearDischargeHoverTipTimer();
    dischargeHoverTipTimerRef.current = window.setTimeout(() => {
      dischargeHoverTipTimerRef.current = null;
      setDischargeHoverTipText(dischargeGoHoverTitle);
      setDischargeHoverTipOpen(true);
    }, 1000);
  }, [clearDischargeHoverTipTimer, dischargeGoHoverTitle]);

  const onDischargeGoWrapMouseLeave = useCallback(() => {
    clearDischargeHoverTipTimer();
    setDischargeHoverTipOpen(false);
  }, [clearDischargeHoverTipTimer]);

  useEffect(
    () => () => clearDischargeHoverTipTimer(),
    [clearDischargeHoverTipTimer],
  );

  useEffect(() => {
    clearDischargeHoverTipTimer();
    setDischargeHoverTipOpen(false);
  }, [selInverterSn, clearDischargeHoverTipTimer]);

  const executeDischarge2Pct = useCallback(
    async (commandPin = "") => {
      const deviceSn = selInverterSn?.trim();
      if (!deviceSn || discharge2BusyRef.current) return null;
      discharge2BusyRef.current = true;
      setDischarge2Feedback("");
      try {
        const socDeltaPercent = effectiveDischargeDeltaForApi(
          dischargeSocDeltaPct,
          essSocPercent,
        );
        const body = {
          deviceSn,
          socDeltaPercent,
          respondAfterStart: true,
        };
        const p = String(commandPin ?? "").trim();
        if (p) body.pin = p;
        const r = await fetch(apiUrl("/api/deye/discharge-2pct"), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          cache: "no-store",
        });
        let data = {};
        try {
          data = await r.json();
        } catch {
          /* ignore */
        }
        if (!r.ok) {
          if (r.status === 403) {
            clearInverterPinCache(deviceSn);
            setPinCacheBust((x) => x + 1);
          }
          let msg = data.detail ?? data.msg ?? r.statusText;
          if (Array.isArray(msg)) {
            msg = msg
              .map((x) =>
                x && typeof x === "object" ? x.msg || JSON.stringify(x) : x,
              )
              .join("; ");
          }
          throw new Error(String(msg || "Request failed"));
        }
        if (!data.ok) {
          throw new Error(String(data.detail || "Discharge not started"));
        }
        if (p) {
          rememberInverterPin(deviceSn, p);
          setPinCacheBust((x) => x + 1);
        }
        const from =
          data.startSoc != null && Number.isFinite(Number(data.startSoc))
            ? inverterSocFmt.format(Number(data.startSoc))
            : "—";
        const to =
          data.lastSoc != null && Number.isFinite(Number(data.lastSoc))
            ? inverterSocFmt.format(Number(data.lastSoc))
            : "—";
        const startN = Number(data.startSoc);
        const lastN = Number(data.lastSoc);
        const reportedSocFlat =
          Number.isFinite(startN) &&
          Number.isFinite(lastN) &&
          Math.abs(startN - lastN) < 0.2;
        const detail = data.respondAfterStart
          ? t("deyeCommandContinuesBackground")
          : data.hitTarget
            ? t("dischargeSoc2Ok", { from, to })
            : reportedSocFlat
              ? t("dischargeSoc2PartialFlat", { from, to })
              : t("dischargeSoc2Partial", { from, to });
        const message = `${t("commandSentStatus")}\n\n${detail}`;
        try {
          const rs = await fetch(
            apiUrl(`/api/deye/soc?${new URLSearchParams({ deviceSn })}`),
            { cache: "no-store" },
          );
          const js = await rs.json();
          if (
            rs.ok &&
            js.socPercent != null &&
            Number.isFinite(Number(js.socPercent))
          ) {
            setSocBySn((prev) => ({
              ...prev,
              [deviceSn]: Number(js.socPercent),
            }));
          }
        } catch {
          /* ignore */
        }
        return { ok: true, message };
      } catch (e) {
        const err = e instanceof Error ? e.message : String(e);
        return { ok: false, message: `${t("dischargeSoc2Error")}: ${err}` };
      } finally {
        discharge2BusyRef.current = false;
      }
    },
    [selInverterSn, inverterSocFmt, t, dischargeSocDeltaPct, essSocPercent],
  );

  const executeCharge2Pct = useCallback(
    async (commandPin = "") => {
      const deviceSn = selInverterSn?.trim();
      if (!deviceSn || charge2BusyRef.current) return null;
      charge2BusyRef.current = true;
      setDischarge2Feedback("");
      try {
        const body = {
          deviceSn,
          socDeltaPercent: chargeSocDeltaPct,
          respondAfterStart: true,
        };
        const p = String(commandPin ?? "").trim();
        if (p) body.pin = p;
        const r = await fetch(apiUrl("/api/deye/charge-2pct"), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          cache: "no-store",
        });
        let data = {};
        try {
          data = await r.json();
        } catch {
          /* ignore */
        }
        if (!r.ok) {
          if (r.status === 403) {
            clearInverterPinCache(deviceSn);
            setPinCacheBust((x) => x + 1);
          }
          let msg = data.detail ?? data.msg ?? r.statusText;
          if (Array.isArray(msg)) {
            msg = msg
              .map((x) =>
                x && typeof x === "object" ? x.msg || JSON.stringify(x) : x,
              )
              .join("; ");
          }
          throw new Error(String(msg || "Request failed"));
        }
        if (!data.ok) {
          throw new Error(String(data.detail || "Charge not started"));
        }
        if (p) {
          rememberInverterPin(deviceSn, p);
          setPinCacheBust((x) => x + 1);
        }
        const from =
          data.startSoc != null && Number.isFinite(Number(data.startSoc))
            ? inverterSocFmt.format(Number(data.startSoc))
            : "—";
        const to =
          data.lastSoc != null && Number.isFinite(Number(data.lastSoc))
            ? inverterSocFmt.format(Number(data.lastSoc))
            : "—";
        const startN = Number(data.startSoc);
        const lastN = Number(data.lastSoc);
        const reportedSocFlat =
          Number.isFinite(startN) &&
          Number.isFinite(lastN) &&
          Math.abs(startN - lastN) < 0.2;
        const detail = data.respondAfterStart
          ? t("deyeChargeStarted")
          : data.hitTarget
            ? t("chargeSoc2Ok", { from, to })
            : reportedSocFlat
              ? t("chargeSoc2PartialFlat", { from, to })
              : t("chargeSoc2Partial", { from, to });
        const message = `${t("commandSentStatus")}\n\n${detail}`;
        try {
          const rs = await fetch(
            apiUrl(`/api/deye/soc?${new URLSearchParams({ deviceSn })}`),
            { cache: "no-store" },
          );
          const js = await rs.json();
          if (
            rs.ok &&
            js.socPercent != null &&
            Number.isFinite(Number(js.socPercent))
          ) {
            setSocBySn((prev) => ({
              ...prev,
              [deviceSn]: Number(js.socPercent),
            }));
          }
        } catch {
          /* ignore */
        }
        return { ok: true, message };
      } catch (e) {
        const err = e instanceof Error ? e.message : String(e);
        return { ok: false, message: `${t("chargeSoc2Error")}: ${err}` };
      } finally {
        charge2BusyRef.current = false;
      }
    },
    [selInverterSn, inverterSocFmt, t, chargeSocDeltaPct],
  );

  const executeUbetterDischarge = useCallback(async () => {
    const sns = ubetterToolbarSns;
    if (!sns.length || discharge2BusyRef.current) return null;
    discharge2BusyRef.current = true;
    setDischarge2Feedback("");
    try {
      const targetSoc = Math.round(Number(dischargeSocDeltaPct));
      const power = ubetterPowerPayload(
        ubetterChargePowerKw,
        ubetterDischargePowerKw,
      );
      let lastData = null;
      let lastVerified = null;
      for (const sn of sns) {
        const r = await fetch(apiUrl("/api/ubetter/discharge"), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            sn,
            dischargeSocPercent: targetSoc,
            chargeSocPercent: 95,
            password: UBETTER_COMMAND_PASSWORD,
            ...power,
          }),
          cache: "no-store",
        });
        let data = {};
        try {
          data = await r.json();
        } catch {
          /* ignore */
        }
        if (!r.ok || !data.ok) {
          const msg =
            data.detail ?? data.reason ?? data.message ?? r.statusText;
          return {
            ok: false,
            message: `${t("dischargeSoc2Error")}: ${String(msg || "Request failed")}`,
            cloudOutput: formatUbetterCloudFeedback(data, null),
          };
        }
        lastData = data;
        lastVerified = await fetchUbetterRunStrategy(sn);
      }
      const verifiedLive = lastVerified?.data?.strategy;
      if (verifiedLive && typeof verifiedLive === "object") {
        const form = ubetterStrategyFormFromLive(verifiedLive);
        setUbetterStrategyCode(form.code);
        setUbetterChargePowerKw(form.charge);
        setUbetterDischargePowerKw(form.discharge);
        setUbetterStrategySlots(form.slots);
        setUbetterStrategyBaseline({
          strategy: form.code,
          charge: form.charge,
          discharge: form.discharge,
        });
      }
      const from =
        lastData?.startSoc != null && Number.isFinite(Number(lastData.startSoc))
          ? inverterSocFmt.format(Number(lastData.startSoc))
          : essSocPercent != null
            ? inverterSocFmt.format(Number(essSocPercent))
            : "—";
      const to = inverterSocFmt.format(targetSoc);
      const message = `${t("commandSentStatus")}\n\n${t("ubetterCommandContinuesBackground")}\n${t("ubetterDischargePartial", { from, to })}`;
      return {
        ok: true,
        message,
        cloudOutput: formatUbetterCloudFeedback(
          lastData,
          lastVerified?.data ?? null,
        ),
      };
    } catch (e) {
      const err = e instanceof Error ? e.message : String(e);
      return {
        ok: false,
        message: `${t("dischargeSoc2Error")}: ${err}`,
        cloudOutput: null,
      };
    } finally {
      discharge2BusyRef.current = false;
    }
  }, [
    ubetterToolbarSns,
    dischargeSocDeltaPct,
    essSocPercent,
    inverterSocFmt,
    t,
    ubetterChargePowerKw,
    ubetterDischargePowerKw,
  ]);

  const executeUbetterCharge = useCallback(async () => {
    const sns = ubetterToolbarSns;
    if (!sns.length || charge2BusyRef.current) return null;
    charge2BusyRef.current = true;
    setDischarge2Feedback("");
    try {
      const cur =
        essSocPercent != null && Number.isFinite(Number(essSocPercent))
          ? Number(essSocPercent)
          : null;
      const chargeTarget =
        cur != null
          ? Math.min(100, Math.round(cur + Number(chargeSocDeltaPct)))
          : 95;
      const power = ubetterPowerPayload(
        ubetterChargePowerKw,
        ubetterDischargePowerKw,
      );
      let lastData = null;
      let lastVerified = null;
      for (const sn of sns) {
        const r = await fetch(apiUrl("/api/ubetter/charge"), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            sn,
            chargeSocPercent: chargeTarget,
            dischargeSocPercent: 10,
            password: UBETTER_COMMAND_PASSWORD,
            ...power,
          }),
          cache: "no-store",
        });
        let data = {};
        try {
          data = await r.json();
        } catch {
          /* ignore */
        }
        if (!r.ok || !data.ok) {
          const msg =
            data.detail ?? data.reason ?? data.message ?? r.statusText;
          return {
            ok: false,
            message: `${t("chargeSoc2Error")}: ${String(msg || "Request failed")}`,
            cloudOutput: formatUbetterCloudFeedback(data, null),
          };
        }
        lastData = data;
        lastVerified = await fetchUbetterRunStrategy(sn);
      }
      const verifiedLive = lastVerified?.data?.strategy;
      if (verifiedLive && typeof verifiedLive === "object") {
        const form = ubetterStrategyFormFromLive(verifiedLive);
        setUbetterStrategyCode(form.code);
        setUbetterChargePowerKw(form.charge);
        setUbetterDischargePowerKw(form.discharge);
        setUbetterStrategySlots(form.slots);
        setUbetterStrategyBaseline({
          strategy: form.code,
          charge: form.charge,
          discharge: form.discharge,
        });
      }
      const from =
        lastData?.startSoc != null && Number.isFinite(Number(lastData.startSoc))
          ? inverterSocFmt.format(Number(lastData.startSoc))
          : cur != null
            ? inverterSocFmt.format(cur)
            : "—";
      const to = inverterSocFmt.format(chargeTarget);
      const message = `${t("commandSentStatus")}\n\n${t("ubetterCommandContinuesBackground")}\n${t("ubetterChargePartial", { from, to })}`;
      return {
        ok: true,
        message,
        cloudOutput: formatUbetterCloudFeedback(
          lastData,
          lastVerified?.data ?? null,
        ),
      };
    } catch (e) {
      const err = e instanceof Error ? e.message : String(e);
      return {
        ok: false,
        message: `${t("chargeSoc2Error")}: ${err}`,
        cloudOutput: null,
      };
    } finally {
      charge2BusyRef.current = false;
    }
  }, [
    ubetterToolbarSns,
    chargeSocDeltaPct,
    essSocPercent,
    inverterSocFmt,
    t,
    ubetterChargePowerKw,
    ubetterDischargePowerKw,
  ]);

  const requestDischarge2Pct = useCallback(() => {
    const ubSn = ubetterToolbarSns[0] || "";
    const deviceSn = deyeToolbarPrimarySn;
    if ((!ubSn && !deviceSn) || discharge2BusyRef.current) return;
    if (ubSn && !deyeToolbarPrimarySn) {
      if (
        !essSocHasKey ||
        essSocPercent == null ||
        !Number.isFinite(Number(essSocPercent))
      ) {
        setDischarge2Feedback(t("dischargeConfirmNoSoc"));
        setToolbarFeedbackError(true);
        return;
      }
      const cur = Number(essSocPercent);
      const targetSoc = Math.round(Number(dischargeSocDeltaPct));
      if (cur <= targetSoc + 0.05) {
        setDischarge2Feedback(
          t("dischargeConfirmInsufficientSoc", {
            current: inverterSocFmt.format(cur),
            target: inverterSocFmt.format(targetSoc),
          }),
        );
        return;
      }
      setDischarge2Feedback("");
      if (selUbetterSn) {
        setUbetterPendingCommand((prev) =>
          prev === "discharge" ? null : "discharge",
        );
        return;
      }
      setDischargeConfirmOpen(true);
      return;
    }
    if (!remoteWriteConfigured) {
      setRemoteWriteNeedsPinOpen(true);
      return;
    }
    if (
      !essSocHasKey ||
      essSocPercent == null ||
      !Number.isFinite(Number(essSocPercent))
    ) {
      setDischarge2Feedback(t("dischargeConfirmNoSoc"));
      setToolbarFeedbackError(true);
      return;
    }
    const cur = Number(essSocPercent);
    const targetSoc = Math.round(Number(dischargeSocDeltaPct));
    const deltaNeeded = effectiveDischargeDeltaForApi(targetSoc, cur);
    if (deltaNeeded < 1 || cur <= targetSoc + 0.05) {
      setDischarge2Feedback(
        t("dischargeConfirmInsufficientSoc", {
          current: inverterSocFmt.format(cur),
          target: inverterSocFmt.format(targetSoc),
        }),
      );
      setToolbarFeedbackError(true);
      return;
    }
    setDischarge2Feedback("");
    setToolbarFeedbackError(false);
    setDischargeConfirmPin("");
    setDischargeConfirmOpen(true);
  }, [
    deyeToolbarPrimarySn,
    ubetterToolbarSns,
    remoteWriteConfigured,
    essSocHasKey,
    essSocPercent,
    dischargeSocDeltaPct,
    inverterSocFmt,
    selUbetterSn,
    t,
  ]);

  const requestCharge2Pct = useCallback(() => {
    const ubSn = ubetterToolbarSns[0] || "";
    const deviceSn = deyeToolbarPrimarySn;
    if ((!ubSn && !deviceSn) || charge2BusyRef.current) return;
    if (ubSn && !deyeToolbarPrimarySn) {
      if (
        !essSocHasKey ||
        essSocPercent == null ||
        !Number.isFinite(Number(essSocPercent))
      ) {
        setDischarge2Feedback(t("chargeConfirmNoSoc"));
        setToolbarFeedbackError(true);
        return;
      }
      const cur = Number(essSocPercent);
      const target = Math.min(100, cur + chargeSocDeltaPct);
      if (cur >= target - 0.06) {
        setDischarge2Feedback(t("chargeConfirmNoHeadroom"));
        setToolbarFeedbackError(true);
        return;
      }
      setDischarge2Feedback("");
      if (selUbetterSn) {
        setUbetterPendingCommand((prev) =>
          prev === "charge" ? null : "charge",
        );
        return;
      }
      setChargeConfirmOpen(true);
      return;
    }
    if (!remoteWriteConfigured) {
      setRemoteWriteNeedsPinOpen(true);
      return;
    }
    if (
      !essSocHasKey ||
      essSocPercent == null ||
      !Number.isFinite(Number(essSocPercent))
    ) {
      setDischarge2Feedback(t("chargeConfirmNoSoc"));
      setToolbarFeedbackError(true);
      return;
    }
    const cur = Number(essSocPercent);
    const target = Math.min(100, cur + chargeSocDeltaPct);
    if (cur >= target - 0.06) {
      setDischarge2Feedback(t("chargeConfirmNoHeadroom"));
      setToolbarFeedbackError(true);
      return;
    }
    setDischarge2Feedback("");
    setToolbarFeedbackError(false);
    setChargeConfirmPin("");
    setChargeConfirmOpen(true);
  }, [
    deyeToolbarPrimarySn,
    ubetterToolbarSns,
    remoteWriteConfigured,
    essSocHasKey,
    essSocPercent,
    chargeSocDeltaPct,
    selUbetterSn,
    t,
  ]);

  const toolbarNeedsSubmit = useMemo(() => {
    if (toolbarCommand != null) return true;
    return (
      toolbarBaseline.dischargeSoc !== dischargeSocDeltaPct ||
      toolbarBaseline.peak !== peakDamDischargeEnabled ||
      toolbarBaseline.selfConsumption !== selfConsumptionEnabled ||
      toolbarBaseline.chargeSoc !== chargeSocDeltaPct ||
      toolbarBaseline.low !== lowDamChargeEnabled ||
      toolbarBaseline.night !== nightChargeEnabled ||
      toolbarKwChanged(powerLimitSolarKw, toolbarBaseline.solarKw) ||
      toolbarKwChanged(powerLimitChargeKw, toolbarBaseline.chargeKw) ||
      toolbarKwChanged(powerLimitDischargeKw, toolbarBaseline.dischargeKw)
    );
  }, [
    toolbarCommand,
    toolbarBaseline,
    dischargeSocDeltaPct,
    peakDamDischargeEnabled,
    selfConsumptionEnabled,
    chargeSocDeltaPct,
    lowDamChargeEnabled,
    nightChargeEnabled,
    powerLimitSolarKw,
    powerLimitChargeKw,
    powerLimitDischargeKw,
  ]);

  const solarKwOptions = useMemo(
    () =>
      withStoredKw(
        integerKwOptions(
          powerLimitLoaded?.ratedPowerW,
          Number(powerLimitLoaded?.solarKw) * 1000,
        ),
        powerLimitLoaded?.solarKw,
      ),
    [powerLimitLoaded],
  );
  const chargeKwOptions = useMemo(
    () =>
      withStoredKw(
        batteryKwOptions(
          powerLimitLoaded?.ratedPowerW,
          powerLimitLoaded?.voltageV,
          Number(powerLimitLoaded?.chargeKw) * 1000,
        ),
        powerLimitLoaded?.chargeKw,
      ),
    [powerLimitLoaded],
  );
  const dischargeKwOptions = useMemo(
    () =>
      withStoredKw(
        batteryKwOptions(
          powerLimitLoaded?.ratedPowerW,
          powerLimitLoaded?.voltageV,
        ),
        powerLimitLoaded?.dischargeKw,
      ),
    [powerLimitLoaded],
  );

  const submitDeyeToolbar = useCallback(
    async (pin) => {
      const dischargeChanged =
        toolbarBaseline.dischargeSoc !== dischargeSocDeltaPct ||
        toolbarBaseline.peak !== peakDamDischargeEnabled;
      const chargeChanged =
        toolbarBaseline.chargeSoc !== chargeSocDeltaPct ||
        toolbarBaseline.low !== lowDamChargeEnabled;
      const selfChanged =
        toolbarBaseline.selfConsumption !== selfConsumptionEnabled;
      const nightChanged = toolbarBaseline.night !== nightChargeEnabled;
      const limitsChanged =
        toolbarKwChanged(powerLimitSolarKw, toolbarBaseline.solarKw) ||
        toolbarKwChanged(powerLimitChargeKw, toolbarBaseline.chargeKw) ||
        toolbarKwChanged(powerLimitDischargeKw, toolbarBaseline.dischargeKw);
      const command = toolbarCommand;
      if (
        !dischargeChanged &&
        !chargeChanged &&
        !selfChanged &&
        !nightChanged &&
        !limitsChanged &&
        command == null
      ) {
        setDischarge2Feedback(t("toolbarNothingToSave"));
        setToolbarFeedbackError(false);
        return;
      }
      setToolbarSubmitBusy(true);
      setToolbarFeedbackError(false);
      setDischarge2Feedback("");
      try {
        let nextDischargeSoc = dischargeSocDeltaPct;
        let nextPeak = peakDamDischargeEnabled;
        let nextChargeSoc = chargeSocDeltaPct;
        let nextLow = lowDamChargeEnabled;
        let nextSelf = selfConsumptionEnabled;
        let nextNight = nightChargeEnabled;
        if (nightChanged) {
          const data = await saveNightChargePref(nextNight, nextChargeSoc, pin);
          if (data && typeof data.nightChargeEnabled === "boolean")
            nextNight = data.nightChargeEnabled;
          applyNightChargeToolbarSnap(data);
          if (
            data?.chargeSocDeltaPct != null &&
            Number.isFinite(Number(data.chargeSocDeltaPct))
          ) {
            nextChargeSoc = normalizeChargeSocDeltaPct(data.chargeSocDeltaPct);
          }
          if (
            data?.dischargeSocDeltaPct != null &&
            Number.isFinite(Number(data.dischargeSocDeltaPct))
          ) {
            nextDischargeSoc = normalizeDischargeSocDeltaPct(
              data.dischargeSocDeltaPct,
            );
          }
          if (typeof data?.peakDamDischargeEnabled === "boolean")
            nextPeak = data.peakDamDischargeEnabled;
          if (typeof data?.lowDamChargeEnabled === "boolean")
            nextLow = data.lowDamChargeEnabled;
          if (typeof data?.selfConsumptionEnabled === "boolean")
            nextSelf = data.selfConsumptionEnabled;
        }
        if (
          dischargeChanged ||
          (nightChanged &&
            (nextPeak !== peakDamDischargeEnabled ||
              nextDischargeSoc !== dischargeSocDeltaPct))
        ) {
          const data = await savePeakAutoPref(
            nextPeak,
            peakPrefDischargePctForApi(nextDischargeSoc),
            pin,
          );
          if (data && typeof data.enabled === "boolean")
            nextPeak = data.enabled;
          if (
            data?.dischargeSocDeltaPct != null &&
            Number.isFinite(Number(data.dischargeSocDeltaPct))
          ) {
            nextDischargeSoc = normalizeDischargeSocDeltaPct(
              data.dischargeSocDeltaPct,
            );
          }
          setPeakDamDischargeEnabled(nextPeak);
          setDischargeSocDeltaPct(nextDischargeSoc);
        }
        if (
          chargeChanged ||
          (nightChanged &&
            (nextLow !== lowDamChargeEnabled ||
              nextChargeSoc !== chargeSocDeltaPct))
        ) {
          const data = await saveLowDamChargePref(nextLow, nextChargeSoc, pin);
          if (data && typeof data.enabled === "boolean") nextLow = data.enabled;
          if (
            data?.chargeSocDeltaPct != null &&
            Number.isFinite(Number(data.chargeSocDeltaPct))
          ) {
            nextChargeSoc = normalizeChargeSocDeltaPct(data.chargeSocDeltaPct);
          }
          setLowDamChargeEnabled(nextLow);
          setChargeSocDeltaPct(nextChargeSoc);
        }
        if (
          selfChanged ||
          (nightChanged && nextSelf !== selfConsumptionEnabled)
        ) {
          const data = await saveSelfConsumptionPref(nextSelf, pin);
          if (data && typeof data.selfConsumptionEnabled === "boolean")
            nextSelf = data.selfConsumptionEnabled;
          else if (data && typeof data.enabled === "boolean")
            nextSelf = data.enabled;
          setSelfConsumptionEnabled(nextSelf);
        }
        let nextSolar = powerLimitSolarKw;
        let nextChargeKw = powerLimitChargeKw;
        let nextDischargeKw = powerLimitDischargeKw;
        if (limitsChanged) {
          const draft = {
            solarKw: powerLimitSolarKw,
            chargeKw: powerLimitChargeKw,
            dischargeKw: powerLimitDischargeKw,
            loadedSolar: toolbarBaseline.solarKw,
            loadedCharge: toolbarBaseline.chargeKw,
            loadedDischarge: toolbarBaseline.dischargeKw,
          };
          const data = await savePowerLimits(draft, pin);
          const snapped = applyPowerLimitResult(data, draft);
          if (snapped) {
            nextSolar = snapped.solarKw;
            nextChargeKw = snapped.chargeKw;
            nextDischargeKw = snapped.dischargeKw;
          } else if (data?.unchanged) {
            nextSolar = powerLimitSolarKw;
            nextChargeKw = powerLimitChargeKw;
            nextDischargeKw = powerLimitDischargeKw;
          }
        }
        setNightChargeEnabled(nextNight);
        setToolbarBaseline({
          dischargeSoc: nextDischargeSoc,
          peak: nextPeak,
          selfConsumption: nextSelf,
          chargeSoc: nextChargeSoc,
          low: nextLow,
          night: nextNight,
          solarKw: nextSolar,
          chargeKw: nextChargeKw,
          dischargeKw: nextDischargeKw,
        });
        setToolbarCommand(null);
        if (command == null) {
          setDischarge2Feedback(
            limitsChanged &&
              !dischargeChanged &&
              !chargeChanged &&
              !selfChanged &&
              !nightChanged
              ? t("powerLimitSaved")
              : t("toolbarSaved"),
          );
          setToolbarFeedbackError(false);
          setUbetterEventsReload((n) => n + 1);
          return;
        }
        setDischarge2Feedback("");
        setToolbarFeedbackError(false);
        if (command === "discharge") requestDischarge2Pct();
        else requestCharge2Pct();
      } catch (err) {
        const m = err instanceof Error ? err.message : String(err);
        setDischarge2Feedback(`${t("toolbarSaveError")}: ${m}`);
        setToolbarFeedbackError(true);
      } finally {
        setToolbarSubmitBusy(false);
      }
    },
    [
      toolbarBaseline,
      dischargeSocDeltaPct,
      peakDamDischargeEnabled,
      chargeSocDeltaPct,
      lowDamChargeEnabled,
      selfConsumptionEnabled,
      nightChargeEnabled,
      powerLimitSolarKw,
      powerLimitChargeKw,
      powerLimitDischargeKw,
      toolbarCommand,
      saveNightChargePref,
      applyNightChargeToolbarSnap,
      savePeakAutoPref,
      saveLowDamChargePref,
      saveSelfConsumptionPref,
      savePowerLimits,
      applyPowerLimitResult,
      requestDischarge2Pct,
      requestCharge2Pct,
      t,
    ],
  );

  const clearArbitrageModeChecks = useCallback(() => {
    setPeakDamDischargeEnabled(false);
    setSelfConsumptionEnabled(false);
    setLowDamChargeEnabled(false);
    setNightChargeEnabled(false);
  }, []);

  const requestToolbarSubmit = useCallback(() => {
    if (!remoteWriteConfigured) {
      setRemoteWriteNeedsPinOpen(true);
      return;
    }
    const sn = deyeToolbarPrimarySn;
    if (!sn || toolbarSubmitBusy) return;
    const cached = readCachedInverterPin(sn);
    if (cached || selInverterEvportBound) {
      void submitDeyeToolbar(cached || "");
      return;
    }
    setWritePinGate({ kind: "toolbar" });
  }, [
    remoteWriteConfigured,
    deyeToolbarPrimarySn,
    toolbarSubmitBusy,
    selInverterEvportBound,
    submitDeyeToolbar,
  ]);

  const cancelDischargeConfirm = useCallback(() => {
    setDischargeConfirmOpen(false);
    setDischargeConfirmPin("");
  }, []);

  const confirmDischargeFromModal = useCallback(() => {
    if (ubetterToolbarSns.length && !deyeToolbarPrimarySn) {
      setDischarge2Feedback("");
      setDischargeConfirmOpen(false);
      setDeyeCommandModal({
        phase: "loading",
        kind: "discharge",
        provider: "ubetter",
      });
      void (async () => {
        const out = await executeUbetterDischarge();
        if (out == null) {
          setDeyeCommandModal(null);
          return;
        }
        if (out.ok) setUbetterEventsReload((n) => n + 1);
        setDeyeCommandModal({
          phase: "result",
          kind: "discharge",
          provider: "ubetter",
          ok: out.ok,
          message: out.message,
          cloudOutput: out.cloudOutput ?? null,
        });
      })();
      return;
    }
    const pinForCmd = (cachedWritePin || dischargeConfirmPin).trim();
    if (selInverterPinRequired && !pinForCmd) {
      setDischarge2Feedback(t("deyeWritePinMissing"));
      setToolbarFeedbackError(true);
      return;
    }
    setDischarge2Feedback("");
    setDischargeConfirmOpen(false);
    setDischargeConfirmPin("");
    setDeyeCommandModal({ phase: "loading", kind: "discharge" });
    void (async () => {
      const out = await executeDischarge2Pct(pinForCmd);
      if (out == null) {
        setDeyeCommandModal(null);
        return;
      }
      if (out.ok) setUbetterEventsReload((n) => n + 1);
      setDeyeCommandModal({
        phase: "result",
        kind: "discharge",
        ok: out.ok,
        message: out.message,
      });
    })();
  }, [
    executeDischarge2Pct,
    executeUbetterDischarge,
    ubetterToolbarSns,
    deyeToolbarPrimarySn,
    selInverterPinRequired,
    dischargeConfirmPin,
    cachedWritePin,
    t,
  ]);

  const cancelChargeConfirm = useCallback(() => {
    setChargeConfirmOpen(false);
    setChargeConfirmPin("");
  }, []);

  const confirmChargeFromModal = useCallback(() => {
    if (ubetterToolbarSns.length && !deyeToolbarPrimarySn) {
      setDischarge2Feedback("");
      setChargeConfirmOpen(false);
      setDeyeCommandModal({
        phase: "loading",
        kind: "charge",
        provider: "ubetter",
      });
      void (async () => {
        const out = await executeUbetterCharge();
        if (out == null) {
          setDeyeCommandModal(null);
          return;
        }
        if (out.ok) setUbetterEventsReload((n) => n + 1);
        setDeyeCommandModal({
          phase: "result",
          kind: "charge",
          provider: "ubetter",
          ok: out.ok,
          message: out.message,
          cloudOutput: out.cloudOutput ?? null,
        });
      })();
      return;
    }
    const pinForCmd = (cachedWritePin || chargeConfirmPin).trim();
    if (selInverterPinRequired && !pinForCmd) {
      setDischarge2Feedback(t("deyeWritePinMissing"));
      setToolbarFeedbackError(true);
      return;
    }
    setDischarge2Feedback("");
    setChargeConfirmOpen(false);
    setChargeConfirmPin("");
    setDeyeCommandModal({ phase: "loading", kind: "charge" });
    void (async () => {
      const out = await executeCharge2Pct(pinForCmd);
      if (out == null) {
        setDeyeCommandModal(null);
        return;
      }
      if (out.ok) setUbetterEventsReload((n) => n + 1);
      setDeyeCommandModal({
        phase: "result",
        kind: "charge",
        ok: out.ok,
        message: out.message,
      });
    })();
  }, [
    executeCharge2Pct,
    executeUbetterCharge,
    ubetterToolbarSns,
    deyeToolbarPrimarySn,
    selInverterPinRequired,
    chargeConfirmPin,
    cachedWritePin,
    t,
  ]);

  const cancelWritePinGate = useCallback(() => {
    setWritePinGate(null);
    setWritePinValue("");
    setWritePinError("");
  }, []);

  const submitWritePinGate = useCallback(async () => {
    const pin = writePinValue.trim();
    if (!writePinGate) return;
    const g = writePinGate;
    if (!pin && !selInverterEvportBound) {
      setWritePinError(t("deyeWritePinMissing"));
      return;
    }
    setWritePinError("");
    try {
      if (g.kind === "peak") {
        const data = await savePeakAutoPref(g.nextEnabled, g.nextPct, pin);
        if (data && typeof data.enabled === "boolean") {
          setPeakDamDischargeEnabled(data.enabled);
        }
        const p = data?.dischargeSocDeltaPct;
        if (p != null && Number.isFinite(Number(p))) {
          setDischargeSocDeltaPct(normalizeDischargeSocDeltaPct(p));
        }
      } else if (g.kind === "low") {
        const data = await saveLowDamChargePref(g.nextEnabled, g.nextPct, pin);
        if (data && typeof data.enabled === "boolean") {
          setLowDamChargeEnabled(data.enabled);
        }
        const p = data?.chargeSocDeltaPct;
        if (p != null && Number.isFinite(Number(p))) {
          setChargeSocDeltaPct(normalizeChargeSocDeltaPct(p));
        }
      } else if (g.kind === "peakPct") {
        const data = await savePeakAutoPref(
          peakDamEnabledRef.current,
          g.nextPct,
          pin,
        );
        if (data && typeof data.enabled === "boolean") {
          setPeakDamDischargeEnabled(data.enabled);
        }
        const p = data?.dischargeSocDeltaPct;
        if (p != null && Number.isFinite(Number(p))) {
          setDischargeSocDeltaPct(normalizeDischargeSocDeltaPct(p));
        } else {
          setDischargeSocDeltaPct(normalizeDischargeSocDeltaPct(g.nextPct));
        }
      } else if (g.kind === "lowPct") {
        const data = await saveLowDamChargePref(
          lowDamEnabledRef.current,
          g.nextPct,
          pin,
        );
        if (data && typeof data.enabled === "boolean") {
          setLowDamChargeEnabled(data.enabled);
        }
        const p = data?.chargeSocDeltaPct;
        if (p != null && Number.isFinite(Number(p))) {
          setChargeSocDeltaPct(normalizeChargeSocDeltaPct(p));
        } else {
          setChargeSocDeltaPct(g.nextPct);
        }
      } else if (g.kind === "selfConsumption") {
        const data = await saveSelfConsumptionPref(g.nextEnabled, pin);
        if (data && typeof data.selfConsumptionEnabled === "boolean") {
          setSelfConsumptionEnabled(data.selfConsumptionEnabled);
        } else if (data && typeof data.enabled === "boolean") {
          setSelfConsumptionEnabled(data.enabled);
        }
      } else if (g.kind === "nightCharge") {
        const data = await saveNightChargePref(g.nextEnabled, g.nextPct, pin);
        applyNightChargeToolbarSnap(data);
      } else if (g.kind === "smartLoad") {
        const data = await saveSmartLoadPref(g.nextEnabled, pin);
        if (data && typeof data.smartLoadEnabled === "boolean") {
          setSmartLoadEnabled(data.smartLoadEnabled);
        } else if (data && typeof data.enabled === "boolean") {
          setSmartLoadEnabled(data.enabled);
        }
      } else if (g.kind === "powerLimits") {
        setPowerLimitBusy(true);
        try {
          const data = await savePowerLimits(g.draft, pin);
          applyPowerLimitResult(data, g.draft);
          if (data && !data.unchanged)
            setDischarge2Feedback(t("powerLimitSaved"));
        } finally {
          setPowerLimitBusy(false);
        }
      } else if (g.kind === "toolbar") {
        await submitDeyeToolbar(pin);
      } else if (g.kind === "genOnGrid") {
        try {
          await runGenOnGridAlwaysOnSave(g.nextEnabled, pin);
        } catch (err) {
          const m = err instanceof Error ? err.message : String(err);
          setWritePinError(m);
          return;
        }
      }
      setWritePinGate(null);
      setWritePinValue("");
    } catch (err) {
      const m = err instanceof Error ? err.message : String(err);
      setWritePinError(m);
    }
  }, [
    writePinGate,
    writePinValue,
    t,
    savePeakAutoPref,
    saveLowDamChargePref,
    saveSelfConsumptionPref,
    saveNightChargePref,
    savePowerLimits,
    applyPowerLimitResult,
    saveSmartLoadPref,
    runGenOnGridAlwaysOnSave,
    applyNightChargeToolbarSnap,
    selInverterEvportBound,
    submitDeyeToolbar,
  ]);

  const closeDischargeFeedback = useCallback(() => {
    setDischarge2Feedback("");
    setToolbarFeedbackError(false);
  }, []);

  const closeDeyeCommandModal = useCallback(() => {
    setDeyeCommandModal(null);
    setCommandResultCopied(false);
  }, []);

  const copyCommandResult = useCallback(async () => {
    const text = commandResultCopyText(deyeCommandModal);
    if (!text) return;
    const ok = await copyTextToClipboard(text);
    setCommandResultCopied(ok);
  }, [deyeCommandModal]);

  useEffect(() => {
    setCommandResultCopied(false);
  }, [deyeCommandModal]);

  useEffect(() => {
    const sn = selUbetterSn?.trim();
    setUbetterPendingCommand(null);
    if (!sn) {
      setUbetterStrategyLoading(false);
      setUbetterStrategySlots([]);
      return undefined;
    }
    let cancelled = false;
    setUbetterStrategyLoading(true);
    void (async () => {
      try {
        const res = await fetchUbetterRunStrategy(sn);
        if (cancelled) return;
        const live = res.data?.strategy;
        if (live && typeof live === "object") {
          const form = ubetterStrategyFormFromLive(live);
          setUbetterStrategyCode(form.code);
          setUbetterChargePowerKw(form.charge);
          setUbetterDischargePowerKw(form.discharge);
          setUbetterStrategySlots(form.slots);
          setUbetterStrategyBaseline({
            strategy: form.code,
            charge: form.charge,
            discharge: form.discharge,
          });
        }
      } finally {
        if (!cancelled) setUbetterStrategyLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [selUbetterSn]);

  const ubetterStrategyFormDirty =
    ubetterStrategyBaseline != null &&
    (ubetterStrategyCode !== ubetterStrategyBaseline.strategy ||
      String(ubetterChargePowerKw) !== String(ubetterStrategyBaseline.charge) ||
      String(ubetterDischargePowerKw) !==
        String(ubetterStrategyBaseline.discharge));

  const ubetterStrategyDirty =
    ubetterStrategyFormDirty || ubetterPendingCommand != null;

  const requestUbetterStrategySubmit = useCallback(() => {
    if (ubetterStrategyBusy || ubetterStrategyLoading) return;
    const charge = ubetterPowerKwOrNull(ubetterChargePowerKw);
    const discharge = ubetterPowerKwOrNull(ubetterDischargePowerKw);
    const strategy = Number(ubetterStrategyCode);
    const chargeOk = !ubetterStrategyHasChargePower(strategy) || charge != null;
    const dischargeOk =
      !ubetterStrategyHasDischargePower(strategy) || discharge != null;
    if (!ubetterStrategyWritable(strategy) || !chargeOk || !dischargeOk) {
      setDischarge2Feedback(t("ubetterStrategyInvalidPower"));
      setToolbarFeedbackError(true);
      return;
    }
    setDischarge2Feedback("");
    setToolbarFeedbackError(false);
    setUbetterCommandPassword("");
    setUbetterCommandPasswordError("");
    setUbetterStrategyConfirmOpen(true);
  }, [
    ubetterStrategyBusy,
    ubetterStrategyLoading,
    ubetterChargePowerKw,
    ubetterDischargePowerKw,
    ubetterStrategyCode,
    t,
  ]);

  const cancelUbetterStrategyConfirm = useCallback(() => {
    setUbetterStrategyConfirmOpen(false);
  }, []);

  const executeUbetterStrategySubmit = useCallback(async () => {
    const sn = selUbetterSn?.trim();
    if (!sn) return null;
    const charge = ubetterPowerKwOrNull(ubetterChargePowerKw);
    const discharge = ubetterPowerKwOrNull(ubetterDischargePowerKw);
    const strategy = Number(ubetterStrategyCode);
    const chargeOk = !ubetterStrategyHasChargePower(strategy) || charge != null;
    const dischargeOk =
      !ubetterStrategyHasDischargePower(strategy) || discharge != null;
    if (!chargeOk || !dischargeOk) {
      return {
        ok: false,
        message: t("ubetterStrategyInvalidPower"),
        cloudOutput: null,
      };
    }
    setUbetterStrategyBusy(true);
    try {
      const r = await fetch(apiUrl("/api/ubetter/run-strategy"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sn,
          strategy,
          ...(charge != null ? { chargePowerKw: charge } : {}),
          ...(discharge != null ? { dischargePowerKw: discharge } : {}),
          password: UBETTER_COMMAND_PASSWORD,
        }),
        cache: "no-store",
      });
      let data = {};
      try {
        data = await r.json();
      } catch {
        /* ignore */
      }
      if (!r.ok || !data.ok) {
        const msg = data.detail ?? data.reason ?? data.message ?? r.statusText;
        return {
          ok: false,
          message: `${t("ubetterStrategyError")}: ${String(msg || "Request failed")}`,
          cloudOutput: formatUbetterCloudFeedback(data, null),
        };
      }
      const verified = await fetchUbetterRunStrategy(sn);
      const live = verified.data?.strategy;
      if (live && typeof live === "object") {
        const form = ubetterStrategyFormFromLive(live);
        setUbetterStrategyCode(form.code);
        setUbetterChargePowerKw(form.charge);
        setUbetterDischargePowerKw(form.discharge);
        setUbetterStrategySlots(form.slots);
        setUbetterStrategyBaseline({
          strategy: form.code,
          charge: form.charge,
          discharge: form.discharge,
        });
      }
      return {
        ok: true,
        message: `${t("commandSentStatus")}\n\n${t("ubetterStrategyApplied")}`,
        cloudOutput: formatUbetterCloudFeedback(data, verified.data),
      };
    } catch (e) {
      const err = e instanceof Error ? e.message : String(e);
      return {
        ok: false,
        message: `${t("ubetterStrategyError")}: ${err}`,
        cloudOutput: null,
      };
    } finally {
      setUbetterStrategyBusy(false);
    }
  }, [
    selUbetterSn,
    ubetterChargePowerKw,
    ubetterDischargePowerKw,
    ubetterStrategyCode,
    t,
  ]);

  const confirmUbetterStrategyFromModal = useCallback(() => {
    if (ubetterCommandPassword.trim() !== UBETTER_COMMAND_PASSWORD) {
      setUbetterCommandPasswordError(t("ubetterCommandPasswordWrong"));
      return;
    }
    setUbetterCommandPasswordError("");
    setUbetterStrategyConfirmOpen(false);
    const pending = ubetterPendingCommand;
    const sendStrategy = ubetterStrategyFormDirty || pending == null;
    setDeyeCommandModal({
      phase: "loading",
      kind: pending || "strategy",
      provider: "ubetter",
    });
    void (async () => {
      let out = null;
      if (sendStrategy) {
        out = await executeUbetterStrategySubmit();
        if (out == null) {
          setDeyeCommandModal(null);
          return;
        }
        if (!out.ok) {
          setDeyeCommandModal({
            phase: "result",
            kind: "strategy",
            provider: "ubetter",
            ok: false,
            message: out.message,
            cloudOutput: out.cloudOutput ?? null,
          });
          return;
        }
      }
      if (pending === "discharge") {
        out = await executeUbetterDischarge();
      } else if (pending === "charge") {
        out = await executeUbetterCharge();
      }
      if (out == null) {
        setDeyeCommandModal(null);
        return;
      }
      if (out.ok) {
        setUbetterPendingCommand(null);
        setUbetterEventsReload((n) => n + 1);
      }
      setDeyeCommandModal({
        phase: "result",
        kind: pending || "strategy",
        provider: "ubetter",
        ok: out.ok,
        message: out.message,
        cloudOutput: out.cloudOutput ?? null,
      });
    })();
  }, [
    ubetterCommandPassword,
    executeUbetterStrategySubmit,
    executeUbetterDischarge,
    executeUbetterCharge,
    ubetterPendingCommand,
    ubetterStrategyFormDirty,
    t,
  ]);

  useEffect(() => {
    if (!dischargeConfirmOpen) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") cancelDischargeConfirm();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dischargeConfirmOpen, cancelDischargeConfirm]);

  useEffect(() => {
    if (!chargeConfirmOpen) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") cancelChargeConfirm();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [chargeConfirmOpen, cancelChargeConfirm]);

  useEffect(() => {
    if (!ubetterStrategyConfirmOpen) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") cancelUbetterStrategyConfirm();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [ubetterStrategyConfirmOpen, cancelUbetterStrategyConfirm]);

  useEffect(() => {
    if (!writePinGate) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") cancelWritePinGate();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [writePinGate, cancelWritePinGate]);

  useEffect(() => {
    if (!remoteWriteNeedsPinOpen) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") closeRemoteWriteNeedsPinModal();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [remoteWriteNeedsPinOpen, closeRemoteWriteNeedsPinModal]);

  useEffect(() => {
    if (!deyeCommandModal || deyeCommandModal.phase === "loading")
      return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") setDeyeCommandModal(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [deyeCommandModal]);

  useEffect(() => {
    if (!discharge2Feedback) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") closeDischargeFeedback();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [discharge2Feedback, closeDischargeFeedback]);

  useEffect(() => {
    const id = setInterval(() => setSimTick((n) => n + 1), 60_000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    const syncFromHash = () => {
      if (window.location.hash === "#addInverterToOpenEms") {
        setDeyeMessengerOpen(true);
        requestAnimationFrame(() => {
          document.getElementById("addInverterToOpenEms")?.scrollIntoView({
            behavior: "smooth",
            block: "nearest",
          });
        });
      } else {
        setDeyeMessengerOpen(false);
      }
    };
    syncFromHash();
    window.addEventListener("hashchange", syncFromHash);
    return () => window.removeEventListener("hashchange", syncFromHash);
  }, []);

  const deyeListReady =
    inverterRows.configured && !inverterRows.loading && !inverterRows.error;
  const huaweiListReady =
    huaweiRows.configured &&
    !huaweiRows.loading &&
    !huaweiRows.error &&
    !huaweiRows.authFailed;
  const ubetterListReady =
    ubetterRows.configured &&
    !ubetterRows.loading &&
    !ubetterRows.error &&
    !ubetterRows.authFailed;
  const gridlabListReady =
    gridlabRows.configured &&
    !gridlabRows.loading &&
    !gridlabRows.error &&
    !gridlabRows.authFailed;
  const plantListReady = !plantRows.loading && !plantRows.error;
  const inverterListReady =
    deyeListReady ||
    huaweiListReady ||
    ubetterListReady ||
    gridlabListReady ||
    (plantListReady && plantRows.items.length > 0);

  useEffect(() => {
    setLandingTotals(null);
  }, [
    selInverterSn,
    selHuaweiStationCode,
    selUbetterSn,
    selGridlabDeviceId,
    selPlantId,
    selEvPortsAcdc,
  ]);

  useEffect(() => {
    if (!inverterListReady) {
      setLandingTotalsLoading(false);
      return undefined;
    }
    let cancelled = false;
    const landingTotalsUrl = () => {
      if (selEvPortsAcdc) {
        const q = new URLSearchParams({ evPortsAcdc: selEvPortsAcdc });
        return apiUrl(`/api/power-flow/landing-totals?${q}`);
      }
      const plantId = selPlantId.trim();
      if (plantId) {
        const q = new URLSearchParams({ plantId });
        return apiUrl(`/api/power-flow/landing-totals?${q}`);
      }
      const hw = selHuaweiStationCode.trim();
      if (hw) {
        const q = new URLSearchParams({ huaweiStationCode: hw });
        return apiUrl(`/api/power-flow/landing-totals?${q}`);
      }
      const ub = selUbetterSn.trim();
      if (ub) {
        const q = new URLSearchParams({ ubetterSn: ub });
        return apiUrl(`/api/power-flow/landing-totals?${q}`);
      }
      const gl = selGridlabDeviceId.trim();
      if (gl) {
        const q = new URLSearchParams({ gridlabDeviceId: gl });
        return apiUrl(`/api/power-flow/landing-totals?${q}`);
      }
      const sn = selInverterSn.trim();
      const q = sn ? `?deviceSn=${encodeURIComponent(sn)}` : "";
      return apiUrl(`/api/power-flow/landing-totals${q}`);
    };
    const load = async () => {
      setLandingTotalsLoading(true);
      try {
        const r = await fetch(landingTotalsUrl());
        const data = await r.json();
        if (!cancelled && data.ok) setLandingTotals(data);
        else if (!cancelled) setLandingTotals(null);
      } catch {
        if (!cancelled) setLandingTotals(null);
      } finally {
        if (!cancelled) setLandingTotalsLoading(false);
      }
    };
    const poll = async () => {
      if (cancelled) return;
      try {
        const r = await fetch(landingTotalsUrl());
        const data = await r.json();
        if (!cancelled && data.ok) setLandingTotals(data);
        else if (!cancelled) setLandingTotals(null);
      } catch {
        if (!cancelled) setLandingTotals(null);
      }
    };
    void load();
    const id = setInterval(() => void poll(), 300_000);
    const onBackfillDone = (ev) => {
      const sn = String(ev?.detail?.deviceSn || "").trim();
      const selected = selInverterSn.trim();
      if (sn && selected && sn !== selected) return;
      void poll();
    };
    window.addEventListener("deye-energy-backfill-done", onBackfillDone);
    return () => {
      cancelled = true;
      clearInterval(id);
      window.removeEventListener("deye-energy-backfill-done", onBackfillDone);
    };
  }, [
    selInverterSn,
    selHuaweiStationCode,
    selUbetterSn,
    selGridlabDeviceId,
    selPlantId,
    selEvPortsAcdc,
    inverterListReady,
  ]);

  const flowTariffVsUkraineSupplement = useMemo(
    () => landingMonthlyRatesTariffVsUkraineSupplement(landingTotals, bcp47),
    [landingTotals, bcp47],
  );

  const showPowerFlowSections =
    (!inverterRows.error &&
      (inverterRows.loading || inverterRows.configured)) ||
    (!huaweiRows.error && (huaweiRows.loading || huaweiRows.configured)) ||
    (!ubetterRows.error && (ubetterRows.loading || ubetterRows.configured)) ||
    (!gridlabRows.error && (gridlabRows.loading || gridlabRows.configured));
  const dischargeFeedbackText = discharge2Feedback;
  const solarGridEssValuePending = selHuaweiStationCode
    ? huaweiLiveLoading
    : evOnlyGraphLoading;
  const loadValuePending = !essAnySelected
    ? evOnlyFocusMode
      ? evStationPowerLoading && evStationPowerW == null
      : fleetDeyePollBusy
    : selGridlabDeviceId
      ? gridlabLiveLoading
      : selUbetterSn
        ? ubetterLiveLoading
        : selHuaweiStationCode
          ? huaweiLiveLoading
          : deyeLiveLoading;

  useEffect(() => {
    if (!inverterMenuOpen) {
      setGridlabPasswordPrompt(false);
      setInverterMenuQuery("");
      return undefined;
    }
    const id = window.requestAnimationFrame(() => {
      inverterMenuSearchRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(id);
  }, [inverterMenuOpen]);

  useEffect(() => {
    if (!inverterMenuOpen) return undefined;
    const place = () => {
      const button = inverterPickerRef.current?.querySelector("button");
      if (!button) return;
      const rect = button.getBoundingClientRect();
      setInverterMenuBox({
        top: rect.bottom + 4,
        left: rect.left,
        width: Math.max(rect.width, 260),
      });
    };
    place();
    const onPointer = (event) => {
      const target = event.target;
      if (
        inverterPickerRef.current?.contains(target) ||
        inverterMenuRef.current?.contains(target)
      )
        return;
      setInverterMenuOpen(false);
    };
    const onKey = (event) => {
      if (event.key === "Escape") setInverterMenuOpen(false);
    };
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [inverterMenuOpen]);

  const noEssListYet =
    (inverterRows.loading ||
      huaweiRows.loading ||
      ubetterRows.loading ||
      gridlabRows.loading) &&
    !deyeListReady &&
    !huaweiListReady &&
    !ubetterListReady &&
    !gridlabListReady;

  const inverterMenuGroups = [];
  const menuItem = (value, label, extra = {}) => ({
    value,
    label,
    disabled: Boolean(extra.disabled),
    offline: Boolean(extra.offline),
    askPassword: Boolean(extra.askPassword),
  });
  if (noEssListYet) {
    inverterMenuGroups.push({
      label: null,
      items: [menuItem("", "…", { disabled: true })],
    });
  } else if (
    inverterRows.error &&
    huaweiRows.error &&
    ubetterRows.error &&
    gridlabRows.error &&
    !inverterRows.configured &&
    !huaweiRows.configured &&
    !ubetterRows.configured &&
    !gridlabRows.configured
  ) {
    inverterMenuGroups.push({
      label: null,
      items: [menuItem("", t("inverterLoadError"), { disabled: true })],
    });
  } else {
    inverterMenuGroups.push({
      label: null,
      items: [menuItem("", t("inverterSelectLabel"))],
    });
    inverterMenuGroups.push({
      key: "emulator",
      label: null,
      items: [menuItem(`${ESS_PREFIX_EMULATOR}askoe`, t("essEmulator"))],
    });
    if (plantListReady && plantRows.items.length > 0) {
      const plantItems = [...plantRows.items].sort((a, b) =>
        compareSourceLabels(a.name || "", b.name || ""),
      );
      inverterMenuGroups.push({
        key: "plants",
        label: t("essPlants"),
        items: plantItems.map((row) =>
          menuItem(
            `${ESS_PREFIX_PLANT}${row.id}`,
            `${row.name || `Plant ${row.id}`}${
              row.memberCount != null ? ` · ${row.memberCount}` : ""
            }`,
          ),
        ),
      });
    }
    if (
      gridlabRows.configured &&
      !gridlabRows.loading &&
      !gridlabRows.error &&
      gridlabRows.authFailed
    ) {
      inverterMenuGroups.push({
        key: "gridlab",
        label: t("essGridLab"),
        items: [menuItem("", t("gridlabAuthFailedHint"), { disabled: true })],
      });
    } else if (gridlabListReady && gridlabRows.items.length > 0) {
      const row = gridlabRows.items[0];
      inverterMenuGroups.push({
        key: "gridlab",
        label: null,
        items: [
          menuItem(`${ESS_PREFIX_GRIDLAB}${row.deviceId}`, t("essGridLab"), {
            askPassword: !gridlabListUnlocked,
          }),
        ],
      });
    }
    if (
      ubetterRows.configured &&
      !ubetterRows.loading &&
      !ubetterRows.error &&
      ubetterRows.authFailed
    ) {
      inverterMenuGroups.push({
        label: t("essUbetter"),
        items: [menuItem("", t("ubetterAuthFailedHint"), { disabled: true })],
      });
    } else if (ubetterListReady && ubetterRows.items.length > 0) {
      const ubetterItems = [...ubetterRows.items].sort((a, b) =>
        compareSourceLabels(
          inverterSelectShortLabel(a.name, a.sn),
          inverterSelectShortLabel(b.name, b.sn),
        ),
      );
      inverterMenuGroups.push({
        label: t("essUbetter"),
        items: ubetterItems.map((row) => {
          const shortLabel = inverterSelectShortLabel(row.name, row.sn);
          const offline = row.online === false;
          const onlineSuffix = offline ? ` · ${t("ubetterOffline")}` : "";
          return menuItem(
            `${ESS_PREFIX_UBETTER}${row.sn}`,
            shortLabel + onlineSuffix,
            { offline },
          );
        }),
      });
    }
    if (deyeListReady && deyeCombinedItems.length > 0) {
      inverterMenuGroups.push({
        label: t("essDeyeCloud"),
        items: deyeCombinedItems.map((row) => {
          const clusterLive = pickClusterLiveStatus(
            (row.clusterSns || []).map((sn) => ({
              online: onlineBySn[sn],
              collectionTime: collectionBySn[sn],
            })),
          );
          const offline = clusterLive.online === false;
          const p = firstFiniteSocForDeyeRow(row, socBySn);
          const socSuffix = offline
            ? ` · ${formatInverterOfflineLabel(clusterLive.collectionTime, Date.now(), t)}`
            : p != null && Number.isFinite(p)
              ? ` · ${inverterSocFmt.format(p)}%`
              : "";
          const c = row.capexUsd;
          const capexSuffix =
            c != null && Number.isFinite(Number(c))
              ? ` · ${formatInverterCapexUsd(Number(c))}`
              : "";
          // Label is SoC and CAPEX only; capacity kWh stays off the menu.
          return menuItem(
            `${ESS_PREFIX_DEYE}${row.representativeSn}`,
            row.shortLabel + socSuffix + capexSuffix,
            {
              offline,
            },
          );
        }),
      });
    }
    inverterMenuGroups.push({
      label: t("essEvPorts"),
      items: [
        menuItem(`${ESS_PREFIX_DC_EV}all`, t("essEvPortsDc")),
        menuItem(`${ESS_PREFIX_AC_EV}all`, t("essEvPortsAc")),
      ],
    });
    if (
      huaweiRows.configured &&
      !huaweiRows.loading &&
      !huaweiRows.error &&
      huaweiRows.authFailed
    ) {
      inverterMenuGroups.push({
        label: t("essHuaweiFusionSolar"),
        items: [menuItem("", t("huaweiAuthFailedHint"), { disabled: true })],
      });
    } else if (
      huaweiListReady &&
      huaweiRows.northboundRateLimited &&
      huaweiRows.items.length === 0
    ) {
      inverterMenuGroups.push({
        label: t("essHuaweiFusionSolar"),
        items: [
          menuItem("", t("huaweiNorthboundRateLimited"), { disabled: true }),
        ],
      });
    } else if (huaweiListReady && huaweiRows.items.length > 0) {
      const huaweiItems = [...huaweiRows.items].sort((a, b) =>
        compareSourceLabels(
          inverterSelectShortLabel(a.stationName, a.stationCode),
          inverterSelectShortLabel(b.stationName, b.stationCode),
        ),
      );
      inverterMenuGroups.push({
        label: t("essHuaweiFusionSolar"),
        items: huaweiItems.map((row) => {
          const offline =
            row.stationCode === selHuaweiStationCode &&
            huaweiLive?.online === false;
          const offlineSuffix = offline
            ? ` · ${formatInverterOfflineLabel(huaweiLive?.collectionTime, Date.now(), t)}`
            : "";
          return menuItem(
            `${ESS_PREFIX_HUAWEI}${row.stationCode}`,
            inverterSelectShortLabel(row.stationName, row.stationCode) +
              offlineSuffix,
            { offline },
          );
        }),
      });
    }
  }
  const inverterMenuGroupsVisible = inverterMenuQuery.trim()
    ? inverterMenuGroups
        .map((group) => ({
          ...group,
          items: group.items.filter((item) => {
            if (!item.value) return false;
            return (
              sourceMenuTextMatches(item.label, inverterMenuQuery) ||
              sourceMenuTextMatches(group.label, inverterMenuQuery)
            );
          }),
        }))
        .filter((group) => group.items.length > 0)
    : inverterMenuGroups;
  const selectedInverterItem = inverterMenuGroups
    .flatMap((group) => group.items)
    .find(
      (item) =>
        !item.disabled && item.value === (noEssListYet ? "" : inverterValue),
    );
  const selectedInverterLabel =
    selectedInverterItem?.label ||
    (noEssListYet ? "…" : t("inverterSelectLabel"));
  const selectedInverterOffline =
    Boolean(selectedInverterItem?.offline) ||
    deyeInverterOffline ||
    huaweiInverterOffline;

  const evPortPicker = (
    <EvPortPicker
      t={t}
      evPortsUsedCount={evPortsUsedCount}
      stationFilter={stationFilter}
      chargingPortsLoading={chargingPorts.loading}
      portSelectOptions={portSelectOptions}
      onStationChange={onStationChange}
    />
  );

  return (
    <KwhCalibrationProvider inverterSn={selInverterSn} t={t}>
      <div
        className={`pf-body${kioskMode ? " pf-body--kiosk" : ""}`}
        data-ems-rev={_POWER_FLOW_PAGE_REV}
      >
        {kioskMode ? (
          <button
            type="button"
            className="open-ems-kiosk-close"
            onClick={exitKiosk}
          >
            ← {t("openEmsKioskClose")}
          </button>
        ) : null}
        <div className={`pf-root${kioskMode ? " pf-root--kiosk" : ""}`}>
          <div className="pf-top-bar">
            <header className="pf-header">
              <div className="pf-header-primary">
                <div className="pf-station-field pf-inverter-field">
                  <div className="pf-inverter-picker" ref={inverterPickerRef}>
                    <button
                      type="button"
                      id="pf-inverter"
                      className={`pf-inverter-select pf-header-select--inverter${selectedInverterOffline ? " pf-inverter-select--offline" : ""}`}
                      aria-label={t("inverterSelectLabel")}
                      aria-haspopup="listbox"
                      aria-expanded={inverterMenuOpen}
                      onClick={() => setInverterMenuOpen((open) => !open)}
                    >
                      <span className="pf-inverter-picker__label">
                        {selectedInverterLabel}
                      </span>
                      <span
                        className="pf-inverter-picker__caret"
                        aria-hidden="true"
                      />
                    </button>
                    {inverterMenuOpen && inverterMenuBox
                      ? createPortal(
                          <div
                            className="pf-inverter-menu"
                            role="listbox"
                            aria-label={t("inverterSelectLabel")}
                            ref={inverterMenuRef}
                            style={{
                              top: inverterMenuBox.top,
                              left: inverterMenuBox.left,
                              width: inverterMenuBox.width,
                            }}
                          >
                            <div className="pf-inverter-menu__search">
                              <input
                                ref={inverterMenuSearchRef}
                                type="search"
                                className="pf-inverter-menu__search-input"
                                value={inverterMenuQuery}
                                placeholder={t("inverterMenuSearch")}
                                aria-label={t("inverterMenuSearch")}
                                autoComplete="off"
                                autoCorrect="off"
                                spellCheck={false}
                                onChange={(event) =>
                                  setInverterMenuQuery(event.target.value)
                                }
                                onKeyDown={(event) => {
                                  if (event.key !== "Escape") return;
                                  if (!inverterMenuQuery) return;
                                  event.preventDefault();
                                  event.stopPropagation();
                                  setInverterMenuQuery("");
                                }}
                              />
                            </div>
                            {inverterMenuGroupsVisible.length === 0 ? (
                              <div className="pf-inverter-menu__empty">
                                {t("inverterMenuSearchEmpty")}
                              </div>
                            ) : null}
                            {inverterMenuGroupsVisible.map((group) => (
                              <div
                                key={group.key || group.label || "sources"}
                                className="pf-inverter-menu__group"
                              >
                                {group.label ? (
                                  <div className="pf-inverter-menu__label">
                                    {group.label}
                                  </div>
                                ) : null}
                                {group.items.map((item) => (
                                  <div
                                    key={`${group.key || group.label || "sources"}:${item.value}:${item.label}`}
                                  >
                                    <button
                                      type="button"
                                      role="option"
                                      className={`pf-inverter-menu__option${item.offline ? " pf-inverter-menu__option--offline" : ""}`}
                                      aria-selected={
                                        !item.disabled &&
                                        item.value === inverterValue
                                      }
                                      disabled={item.disabled}
                                      onClick={() => {
                                        if (item.disabled) return;
                                        if (item.askPassword) {
                                          setGridlabPasswordPrompt(true);
                                          return;
                                        }
                                        onInverterChange({
                                          target: { value: item.value },
                                        });
                                        setInverterMenuOpen(false);
                                      }}
                                    >
                                      {item.label}
                                    </button>
                                    {item.askPassword &&
                                    gridlabPasswordPrompt ? (
                                      <form
                                        className="pf-inverter-menu__unlock"
                                        autoComplete="off"
                                        onSubmit={onGridlabListUnlock}
                                      >
                                        <input
                                          ref={gridlabPasswordInputRef}
                                          type="text"
                                          className="pf-inverter-menu__unlock-input"
                                          value={GRIDLAB_PASSWORD_MASK.repeat(
                                            gridlabListPassword.length,
                                          )}
                                          autoFocus
                                          onChange={onGridlabPasswordChange}
                                          onKeyDown={(event) => {
                                            if (event.key !== "Enter") return;
                                            event.preventDefault();
                                            onGridlabListUnlock(event);
                                          }}
                                          placeholder={t(
                                            "gridlabListPasswordPlaceholder",
                                          )}
                                          aria-label={t(
                                            "gridlabListPasswordPlaceholder",
                                          )}
                                          autoComplete="off"
                                          autoCorrect="off"
                                          autoCapitalize="off"
                                          spellCheck={false}
                                          name="pf-gridlab-list-gate"
                                        />
                                        <button
                                          type="submit"
                                          className="pf-inverter-menu__unlock-submit"
                                        >
                                          {t("gridlabListPasswordSubmit")}
                                        </button>
                                        {gridlabListPasswordWrong ? (
                                          <p className="pf-inverter-menu__unlock-error">
                                            {t("gridlabListPasswordWrong")}
                                          </p>
                                        ) : null}
                                      </form>
                                    ) : null}
                                  </div>
                                ))}
                              </div>
                            ))}
                          </div>,
                          document.body,
                        )
                      : null}
                  </div>
                  <button
                    type="button"
                    id="addInverterToOpenEms"
                    className="pf-add-deye-btn"
                    aria-label={t("addDeyeInverterAria")}
                    title={t("addDeyeInverterAria")}
                    onClick={() => setDeyeMessengerOpen(true)}
                  >
                    {t("addDeyeInverterButton")}
                  </button>
                </div>
              </div>
            </header>
          </div>

          <div className="pf-page-main">
            {isWideViewport && !kioskMode ? (
              <div className="pf-kiosk-wide-actions">
                <button
                  type="button"
                  className="pf-kiosk-expand-btn"
                  onClick={openKiosk}
                >
                  {t("openEmsKioskOpen")}
                </button>
              </div>
            ) : null}

            <div
              className={
                kioskMode ? "pf-kiosk-layout" : "pf-kiosk-layout-passthrough"
              }
            >
              <div
                className={
                  kioskMode
                    ? "pf-kiosk-layout__graph"
                    : "pf-kiosk-layout-passthrough"
                }
              >
                <div
                  className={`pf-graph-wrap${kioskMode ? " pf-graph-wrap--kiosk" : ""}`}
                >
                  {selEmulator ? (
                    <AskoeEmulatorUpload
                      t={t}
                      parsed={askoeEmulator}
                      onParsed={setAskoeEmulator}
                      onClear={() => setAskoeEmulator(null)}
                    />
                  ) : null}
                  <div
                    id="pf-graph"
                    ref={graphRef}
                    className={`pf-graph${kioskMode ? " pf-graph--kiosk" : ""}${
                      selEmulator ? " pf-graph--emulator-hidden" : ""
                    }`}
                    style={{ "--pf-graph-anchor-pct": `${graphAnchorPct}%` }}
                    aria-label={t("graphAriaLabel")}
                    hidden={selEmulator}
                  >
                    <div className="pf-graph-sizer" aria-hidden="true" />
                    <svg
                      id="pf-svg"
                      className="pf-flow-svg"
                      viewBox="0 0 400 400"
                      preserveAspectRatio="xMidYMid meet"
                    >
                      <defs>
                        <radialGradient
                          id="pf-flow-dot-grad"
                          cx="40%"
                          cy="40%"
                          r="65%"
                          gradientUnits="objectBoundingBox"
                        >
                          <stop offset="0%" stopColor="#fdf4ff" />
                          <stop offset="60%" stopColor="#e879f9" />
                          <stop offset="100%" stopColor="#a855f7" />
                        </radialGradient>
                      </defs>
                      <g id="pf-lines">
                        <line
                          id="pf-line-solar"
                          className="pf-line"
                          data-active={solarFlowActive ? "true" : "false"}
                          x1={geom.solarLine.start.x}
                          y1={geom.solarLine.start.y}
                          x2={geom.solarLine.end.x}
                          y2={geom.solarLine.end.y}
                        />
                        <line
                          id="pf-line-grid"
                          className="pf-line"
                          data-active={gridLineCoords.active ? "true" : "false"}
                          x1={gridLineCoords.start.x}
                          y1={gridLineCoords.start.y}
                          x2={gridLineCoords.end.x}
                          y2={gridLineCoords.end.y}
                        />
                        <line
                          id="pf-line-load"
                          className="pf-line"
                          data-active={loadFlowActive ? "true" : "false"}
                          x1={geom.loadLine.start.x}
                          y1={geom.loadLine.start.y}
                          x2={geom.loadLine.end.x}
                          y2={geom.loadLine.end.y}
                        />
                        <line
                          id="pf-line-ess"
                          className="pf-line"
                          data-active={essActive ? "true" : "false"}
                          x1={essCoords.start.x}
                          y1={essCoords.start.y}
                          x2={essCoords.end.x}
                          y2={essCoords.end.y}
                        />
                        <line
                          id="pf-line-miner"
                          className="pf-line"
                          data-active={
                            showMinerNode && hasFlow && graphMinerFlowW > 0
                              ? "true"
                              : "false"
                          }
                          x1={geom.minerLine.start.x}
                          y1={geom.minerLine.start.y}
                          x2={geom.minerLine.end.x}
                          y2={geom.minerLine.end.y}
                          style={
                            showMinerNode ? undefined : { display: "none" }
                          }
                        />
                        <line
                          id="pf-line-cons"
                          className="pf-line"
                          data-active={evFlowActive ? "true" : "false"}
                          x1={geom.consumptionLine.start.x}
                          y1={geom.consumptionLine.start.y}
                          x2={geom.consumptionLine.end.x}
                          y2={geom.consumptionLine.end.y}
                        />
                      </g>
                      <g id="pf-dots">
                        <g
                          id="pf-dot-solar"
                          style={{
                            display: solarFlowActive ? undefined : "none",
                          }}
                        >
                          <MotionDot
                            pathD={flowMotionPath(
                              geom.solarLine.start.x,
                              geom.solarLine.start.y,
                              geom.solarLine.end.x,
                              geom.solarLine.end.y,
                            )}
                          />
                        </g>
                        <g
                          id="pf-dot-grid"
                          style={{
                            display: gridLineCoords.active ? undefined : "none",
                          }}
                        >
                          <MotionDot pathD={gridDotPath} />
                        </g>
                        <g
                          id="pf-dot-load"
                          style={{
                            display: loadFlowActive ? undefined : "none",
                          }}
                        >
                          <MotionDot
                            pathD={flowMotionPath(
                              geom.loadLine.start.x,
                              geom.loadLine.start.y,
                              geom.loadLine.end.x,
                              geom.loadLine.end.y,
                            )}
                          />
                        </g>
                        <g
                          id="pf-dot-ess"
                          style={{ display: essActive ? undefined : "none" }}
                        >
                          <MotionDot pathD={essPath} />
                        </g>
                        <g
                          id="pf-dot-miner"
                          style={{
                            display:
                              showMinerNode && hasFlow && graphMinerFlowW > 0
                                ? undefined
                                : "none",
                          }}
                        >
                          <MotionDot
                            pathD={flowMotionPath(
                              geom.minerLine.start.x,
                              geom.minerLine.start.y,
                              geom.minerLine.end.x,
                              geom.minerLine.end.y,
                            )}
                          />
                        </g>
                        <g
                          id="pf-dot-cons"
                          style={{ display: evFlowActive ? undefined : "none" }}
                        >
                          <MotionDot
                            pathD={flowMotionPath(
                              geom.consumptionLine.start.x,
                              geom.consumptionLine.start.y,
                              geom.consumptionLine.end.x,
                              geom.consumptionLine.end.y,
                            )}
                          />
                        </g>
                      </g>
                    </svg>

                    <div id="pf-nodes">
                      <div
                        className="pf-node"
                        data-pos="left-top"
                        id="pf-node-solar"
                        data-active={solarFlowActive ? "true" : "false"}
                        role="button"
                        tabIndex={0}
                        onClick={openSolarNodePopup}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ")
                            openSolarNodePopup(e);
                        }}
                      >
                        <div className="pf-solar-header">
                          <span
                            className="pf-node-icon"
                            aria-hidden={!solarForecastIconAria}
                            aria-label={solarForecastIconAria}
                            title={solarForecastIconAria}
                          >
                            {solarForecastIconChar}
                          </span>
                          {selInverterSn &&
                          (solarForecast.loading ||
                            solarForecast.todayPct != null) ? (
                            <span
                              className={
                                solarForecast.loading
                                  ? "pf-solar-today-near-icon pf-node-value--pending"
                                  : "pf-solar-today-near-icon"
                              }
                              id="pf-solar-insolation-today"
                            >
                              {solarForecast.loading
                                ? "…"
                                : t("solarInsolationToday", {
                                    pct: solarForecast.todayPct,
                                  })}
                            </span>
                          ) : null}
                        </div>
                        <span className="pf-node-label">{t("nodeSolar")}</span>
                        <span
                          className={pfNodeValueClass(
                            solarGridEssValuePending,
                            graphInverterOffline,
                          )}
                          id="pf-val-solar"
                        >
                          {graphInverterOffline ? (
                            <InverterOfflineLabel
                              collectionTimeSec={flowUpdatedAtSec}
                              t={t}
                            />
                          ) : selHuaweiStationCode ? (
                            formatHuaweiPowerFlowNodeValue(
                              huaweiLiveLoading,
                              graphDisplaySolarW,
                              t,
                              bcp47,
                            )
                          ) : evOnlyGraphLoading ? (
                            "…"
                          ) : (
                            formatPower(graphDisplaySolarW, t, bcp47)
                          )}
                        </span>
                        {selInverterSn ? (
                          <span
                            className="pf-node-sub pf-node-solar-forecast"
                            id="pf-solar-insolation-forecast"
                          >
                            {solarForecast.loading ? (
                              ""
                            ) : solarForecast.tomorrowPct != null ? (
                              <span className="pf-solar-insolation-line">
                                {t("solarInsolationTomorrow", {
                                  pct: solarForecast.tomorrowPct,
                                })}
                              </span>
                            ) : solarForecast.hintKey ? (
                              t(solarForecast.hintKey)
                            ) : (
                              ""
                            )}
                          </span>
                        ) : null}
                        <div
                          className="pf-node-meta"
                          id="pf-solar-lcoe"
                          title={t("lcoeSolarMetaTitle")}
                        >
                          {!referenceLcoe.loading && referenceLcoe.ok
                            ? formatUahPerKwhTariffLine(
                                referenceLcoe.solarUahPerKwh,
                              )
                            : ""}
                        </div>
                      </div>
                      <div
                        className="pf-graph-refresh-wrap"
                        data-pos="top-center"
                      >
                        <InverterUpdatedAgo
                          collectionTimeSec={flowUpdatedAtSec}
                          t={t}
                        />
                        <button
                          type="button"
                          className="pf-graph-refresh"
                          onClick={() => window.location.reload()}
                          aria-label={t("hubRefreshAria")}
                          title={t("hubRefreshAria")}
                        >
                          <span className="pf-graph-refresh-icon" aria-hidden>
                            ↻
                          </span>
                        </button>
                      </div>
                      <div className="pf-node-stack" data-pos="left-center">
                        <button
                          type="button"
                          className="pf-node"
                          id="pf-node-grid"
                          data-active={
                            hasFlow && gridFlowActive ? "true" : "false"
                          }
                          onClick={(e) =>
                            openNodePopup(e, { title: t("nodeGrid") })
                          }
                        >
                          <span className="pf-node-icon" aria-hidden>
                            ⚡
                          </span>
                          <span className="pf-node-label">{t("nodeGrid")}</span>
                          <span
                            className={pfNodeValueClass(
                              solarGridEssValuePending,
                              graphInverterOffline || graphOffGrid,
                            )}
                            id="pf-val-grid"
                          >
                            {graphInverterOffline ? (
                              <InverterOfflineLabel
                                collectionTimeSec={flowUpdatedAtSec}
                                t={t}
                              />
                            ) : graphOffGrid ? (
                              t("gridOffGrid")
                            ) : selHuaweiStationCode ? (
                              formatHuaweiPowerFlowNodeValue(
                                huaweiLiveLoading,
                                graphDisplayGridW != null
                                  ? Math.abs(graphDisplayGridW)
                                  : null,
                                t,
                                bcp47,
                              )
                            ) : evOnlyGraphLoading ? (
                              "…"
                            ) : gridSelling ? (
                              `↓ ${formatPower(Math.abs(graphDisplayGridW), t, bcp47)}`
                            ) : (
                              formatPower(graphDisplayGridW, t, bcp47)
                            )}
                          </span>
                          <span
                            className="pf-ess-status"
                            id="pf-grid-selling"
                            hidden={!gridSelling}
                          >
                            {t("gridSelling")}
                          </span>
                          <div
                            className="pf-node-meta"
                            id="pf-grid-tariff"
                            title={t("gridDamTariffNodeTitle")}
                          >
                            {formatUahPerKwhTariffLine(gridDamTariffUahPerKwh)}
                          </div>
                        </button>
                      </div>
                      <div
                        className="pf-node"
                        data-pos="left-bottom"
                        id="pf-node-load"
                        data-active={loadFlowActive ? "true" : "false"}
                        role="button"
                        tabIndex={0}
                        onClick={(e) =>
                          openNodePopup(e, { title: t("nodeLoad") })
                        }
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ")
                            openNodePopup(e, { title: t("nodeLoad") });
                        }}
                      >
                        <span className="pf-node-icon" aria-hidden>
                          🏠
                        </span>
                        <span className="pf-node-label">{t("nodeLoad")}</span>
                        <span
                          className={pfNodeValueClass(
                            loadValuePending,
                            graphInverterOffline,
                          )}
                          id="pf-val-load"
                        >
                          {graphInverterOffline ? (
                            <InverterOfflineLabel
                              collectionTimeSec={flowUpdatedAtSec}
                              t={t}
                            />
                          ) : !essAnySelected ? (
                            evOnlyFocusMode ? (
                              evStationPowerLoading &&
                              evStationPowerW == null ? (
                                "…"
                              ) : (
                                formatPower(graphDisplayLoadW, t, bcp47)
                              )
                            ) : fleetDeyePollBusy ? (
                              "…"
                            ) : fleetLoadTelemetryActive ? (
                              formatPower(displayLoadW, t, bcp47)
                            ) : (
                              formatPower(null, t, bcp47)
                            )
                          ) : selPlantId ? (
                            plantLiveLoading && displayLoadW == null ? (
                              "…"
                            ) : displayLoadW != null ? (
                              formatPower(displayLoadW, t, bcp47)
                            ) : (
                              formatPower(null, t, bcp47)
                            )
                          ) : selGridlabDeviceId ? (
                            gridlabLiveLoading ? (
                              "…"
                            ) : displayLoadW != null ? (
                              formatPower(displayLoadW, t, bcp47)
                            ) : (
                              formatPower(null, t, bcp47)
                            )
                          ) : selUbetterSn ? (
                            ubetterLiveLoading ? (
                              "…"
                            ) : displayLoadW != null ? (
                              formatPower(displayLoadW, t, bcp47)
                            ) : (
                              formatPower(null, t, bcp47)
                            )
                          ) : selHuaweiStationCode ? (
                            formatHuaweiPowerFlowNodeValue(
                              huaweiLiveLoading,
                              displayLoadW,
                              t,
                              bcp47,
                            )
                          ) : deyeLiveLoading ? (
                            "…"
                          ) : displayLoadW != null ? (
                            formatPower(displayLoadW, t, bcp47)
                          ) : (
                            formatPower(null, t, bcp47)
                          )}
                        </span>
                      </div>
                      <div className="pf-hub" id="pf-hub">
                        <PartnerHubLogo
                          t={t}
                          flowEndsHere={hubLogoInboundFlow}
                        />
                      </div>
                      <button
                        type="button"
                        className="pf-node"
                        data-pos="right-top"
                        id="pf-node-ess"
                        data-active={essActive ? "true" : "false"}
                        onClick={(e) =>
                          openNodePopup(e, { title: t("nodeEss") })
                        }
                      >
                        <span
                          className="pf-node-icon"
                          id="pf-ess-icon"
                          aria-hidden
                        >
                          {graphDisplayEssCharging ? (
                            <span className="pf-ess-icon-charging">
                              <span className="pf-ess-icon-charging-bat">
                                🔋
                              </span>
                              <span className="pf-ess-icon-charging-bolt">
                                ⚡
                              </span>
                            </span>
                          ) : (
                            "🔋"
                          )}
                        </span>
                        <span className="pf-node-label">{t("nodeEss")}</span>
                        <span
                          className={pfNodeValueClass(
                            solarGridEssValuePending,
                            graphInverterOffline,
                          )}
                          id="pf-val-ess"
                        >
                          {graphInverterOffline ? (
                            <InverterOfflineLabel
                              collectionTimeSec={flowUpdatedAtSec}
                              t={t}
                            />
                          ) : selHuaweiStationCode ? (
                            formatHuaweiPowerFlowNodeValue(
                              huaweiLiveLoading,
                              graphDisplayEssW != null
                                ? Math.abs(graphDisplayEssW)
                                : null,
                              t,
                              bcp47,
                            )
                          ) : evOnlyGraphLoading ? (
                            "…"
                          ) : (
                            formatPower(
                              graphDisplayEssW != null
                                ? Math.abs(graphDisplayEssW)
                                : null,
                              t,
                              bcp47,
                            )
                          )}
                        </span>
                        {(selInverterSn ||
                          selUbetterSn ||
                          selPlantId ||
                          selGridlabDeviceId) &&
                        essSocPercent != null &&
                        Number.isFinite(essSocPercent) ? (
                          <span
                            className={`pf-node-sub pf-ess-soc ${essSocBandClassName(essSocPercent)}`.trim()}
                            id="pf-ess-soc"
                          >
                            {t("essSoc", {
                              value: inverterSocFmt.format(essSocPercent),
                            })}
                          </span>
                        ) : null}
                        {essSocPending ? (
                          <span
                            className="pf-node-sub pf-ess-soc pf-ess-soc-loading"
                            id="pf-ess-soc-loading"
                          >
                            {t("essSocLoading")}
                          </span>
                        ) : null}
                        <div
                          className="pf-node-meta"
                          id="pf-ess-lcoe"
                          title={t("lcoeBatteryMetaTitle")}
                        >
                          {!referenceLcoe.loading && referenceLcoe.ok
                            ? formatUahPerKwhTariffLine(
                                referenceLcoe.batteryUahPerKwh,
                              )
                            : ""}
                        </div>
                      </button>
                      {showMinerNode ? (
                        <a
                          className="pf-node"
                          data-pos="right-center"
                          id="pf-node-miner"
                          href={BINANCE_MINER_URL}
                          target="_blank"
                          rel="noopener noreferrer"
                          data-active={
                            hasFlow && graphMinerFlowW > 0 ? "true" : "false"
                          }
                          onClick={(e) =>
                            openNodePopup(e, {
                              title: t("nodeMiner"),
                              actionHref: BINANCE_MINER_URL,
                              actionLabel: "Open Binance",
                            })
                          }
                        >
                          <span className="pf-node-icon" aria-hidden>
                            💠
                          </span>
                          <span className="pf-node-label" id="pf-miner-label">
                            {minerLabel}
                          </span>
                          <span
                            className={pfNodeValueClass(
                              evOnlyGraphLoading || minerLoading,
                            )}
                            id="pf-val-miner"
                          >
                            {evOnlyGraphLoading
                              ? "…"
                              : formatPower(graphDisplayMinerW, t, bcp47)}
                          </span>
                          <div
                            className={
                              minerLoading
                                ? "pf-node-meta pf-node-value--pending"
                                : "pf-node-meta"
                            }
                            id="pf-miner-tariff"
                          >
                            {formatUahPerKwhTariffLine(tf)}
                          </div>
                        </a>
                      ) : null}
                      <EvNodeWithPortPicker
                        kioskMode={kioskMode}
                        picker={evPortPicker}
                        evNode={
                          stationFilter.trim() ? (
                            <a
                              className="pf-node"
                              id="pf-node-ev"
                              href={evStationOpenHref}
                              target="_blank"
                              rel="noopener noreferrer"
                              data-active={evFlowActive ? "true" : "false"}
                              title={t("stationLabel")}
                              onClick={(e) =>
                                openNodePopup(e, {
                                  title: t("nodeEv"),
                                  actionHref: evStationOpenHref,
                                  actionLabel: "Open EV station",
                                })
                              }
                            >
                              <span
                                className="pf-node-icon pf-node-icon--inline-count"
                                aria-hidden
                              >
                                <EvCarMark className="pf-node-icon__tesla" />
                              </span>
                              <span className="pf-node-label">
                                {t("nodeEv")}
                              </span>
                              <span
                                className={pfNodeValueClass(
                                  evStationPowerLoading &&
                                    evStationPowerW == null,
                                )}
                                id="pf-val-ev"
                              >
                                {evStationPowerLoading &&
                                evStationPowerW == null
                                  ? "…"
                                  : formatPower(evStationPowerW, t, bcp47)}
                              </span>
                              <div className="pf-node-meta" id="pf-ev-tariff">
                                {evDisplayTariffUahPerKwh != null
                                  ? formatUahPerKwhTariffLine(
                                      evDisplayTariffUahPerKwh,
                                    )
                                  : ""}
                              </div>
                            </a>
                          ) : selEvPortsAggregate ? (
                            <a
                              className="pf-node"
                              id="pf-node-ev"
                              href={SITE_220KM_HOME}
                              target="_blank"
                              rel="noopener noreferrer"
                              data-active={evFlowActive ? "true" : "false"}
                              title={
                                selEvPortsAcdc === "ac"
                                  ? t("essEvPortsAc")
                                  : selEvPortsAcdc === "bb"
                                    ? t("essEvPortsBlockbaster")
                                    : t("essEvPortsDc")
                              }
                              onClick={(e) =>
                                openNodePopup(e, {
                                  title: t("nodeEv"),
                                  actionHref: SITE_220KM_HOME,
                                  actionLabel: "Open EV station",
                                })
                              }
                            >
                              <span
                                className="pf-node-icon pf-node-icon--inline-count"
                                aria-hidden
                              >
                                <EvCarMark className="pf-node-icon__tesla" />
                              </span>
                              <span className="pf-node-label">
                                {t("nodeEv")}
                              </span>
                              <span
                                className={pfNodeValueClass(
                                  evPortsLive.loading &&
                                    evPortsDisplayPowerW == null,
                                )}
                                id="pf-val-ev"
                              >
                                {evPortsLive.loading &&
                                evPortsDisplayPowerW == null
                                  ? "…"
                                  : formatPower(evPortsDisplayPowerW, t, bcp47)}
                              </span>
                              <div className="pf-node-meta" id="pf-ev-tariff">
                                {evPortsLive.activeSessions > 0
                                  ? t("essEvPortsActiveCount", {
                                      count: evPortsLive.activeSessions,
                                    })
                                  : ""}
                              </div>
                            </a>
                          ) : plantHasEvPorts ? (
                            <a
                              className="pf-node"
                              id="pf-node-ev"
                              href={evStationOpenHref}
                              target="_blank"
                              rel="noopener noreferrer"
                              data-active={evFlowActive ? "true" : "false"}
                              title={t("adminPlantEvPorts")}
                              onClick={(e) =>
                                openNodePopup(e, {
                                  title: t("nodeEv"),
                                  actionHref: evStationOpenHref,
                                  actionLabel: "Open EV station",
                                })
                              }
                            >
                              <span
                                className="pf-node-icon pf-node-icon--inline-count"
                                aria-hidden
                              >
                                <EvCarMark className="pf-node-icon__tesla" />
                              </span>
                              <span className="pf-node-label">
                                {t("nodeEv")}
                              </span>
                              <span
                                className={pfNodeValueClass(
                                  evStationPowerLoading &&
                                    plantEvDisplayPowerW == null,
                                )}
                                id="pf-val-ev"
                              >
                                {evStationPowerLoading &&
                                plantEvDisplayPowerW == null
                                  ? "…"
                                  : formatPower(plantEvDisplayPowerW, t, bcp47)}
                              </span>
                              <div className="pf-node-meta" id="pf-ev-tariff">
                                {evDisplayTariffUahPerKwh != null
                                  ? formatUahPerKwhTariffLine(
                                      evDisplayTariffUahPerKwh,
                                    )
                                  : ""}
                              </div>
                            </a>
                          ) : showEvAggregate ? (
                            <a
                              className="pf-node"
                              id="pf-node-ev"
                              href={SITE_220KM_HOME}
                              target="_blank"
                              rel="noopener noreferrer"
                              data-active={evFlowActive ? "true" : "false"}
                              onClick={(e) =>
                                openNodePopup(e, {
                                  title: t("nodeEv"),
                                  actionHref: SITE_220KM_HOME,
                                  actionLabel: "Open EV station",
                                })
                              }
                            >
                              <span
                                className="pf-node-icon pf-node-icon--inline-count"
                                aria-hidden
                              >
                                <EvCarMark className="pf-node-icon__tesla" />
                              </span>
                              <span className="pf-node-label">
                                {t("nodeEv")}
                              </span>
                              <span
                                className={pfNodeValueClass(evBusy)}
                                id="pf-val-ev"
                              >
                                {evBusy
                                  ? "…"
                                  : formatPower(aggregateEvFlowW, t, bcp47)}
                              </span>
                              <div className="pf-node-meta" id="pf-ev-tariff">
                                {evDisplayTariffUahPerKwh != null
                                  ? formatUahPerKwhTariffLine(
                                      evDisplayTariffUahPerKwh,
                                    )
                                  : ""}
                              </div>
                            </a>
                          ) : (
                            <div
                              className="pf-node pf-node-ev-disabled"
                              id="pf-node-ev"
                              data-active="false"
                              title={t("evHiddenByInverter")}
                              role="button"
                              tabIndex={0}
                              onClick={(e) =>
                                openNodePopup(e, { title: t("nodeEv") })
                              }
                              onKeyDown={(e) => {
                                if (e.key === "Enter" || e.key === " ")
                                  openNodePopup(e, { title: t("nodeEv") });
                              }}
                            >
                              <span
                                className="pf-node-icon pf-node-icon--inline-count"
                                aria-hidden
                              >
                                <EvCarMark className="pf-node-icon__tesla" />
                              </span>
                              <span className="pf-node-label">
                                {t("nodeEv")}
                              </span>
                              <span className="pf-node-value" id="pf-val-ev">
                                {formatPower(null, t, bcp47)}
                              </span>
                              <div className="pf-node-meta" id="pf-ev-tariff">
                                {evDisplayTariffUahPerKwh != null
                                  ? formatUahPerKwhTariffLine(
                                      evDisplayTariffUahPerKwh,
                                    )
                                  : ""}
                              </div>
                            </div>
                          )
                        }
                      />
                      {pageShareUrl ? (
                        <button
                          type="button"
                          className={`pf-node pf-node--graph-share-qr${kioskMode ? " pf-node--kiosk-qr" : ""}`}
                          data-pos="bottom-center"
                          onClick={(e) => void openGraphShareQrModal(e)}
                          aria-label={t("sharePageAria")}
                        >
                          <RoundedQrImage
                            url={pageShareUrl}
                            size={kioskMode ? 200 : 112}
                            alt={t("sharePageQrAlt")}
                          />
                        </button>
                      ) : null}
                    </div>
                  </div>
                  <div id="pf-error" className="pf-error" hidden={!loadError}>
                    {loadError}
                  </div>
                </div>
                {flowTariffVsUkraineSupplement &&
                showPowerFlowSections &&
                !landingTotalsLoading ? (
                  <TariffVsUkraineMessage
                    supplement={flowTariffVsUkraineSupplement}
                    t={t}
                    className="pf-flow-tariff-vs-ukraine"
                    pctClassName="pf-flow-tariff-vs-ukraine-pct"
                  />
                ) : null}
              </div>
              {kioskMode ? (
                <KioskFleetGenConsChart
                  deyeItems={deyeCombinedItems}
                  huaweiItems={huaweiListReady ? huaweiRows.items : []}
                  t={t}
                  getBcp47Locale={getBcp47Locale}
                />
              ) : null}
            </div>

            {showPowerFlowSections
              ? (() => {
                  const ltd = inverterListReady
                    ? formatLandingTotalsDisplay(landingTotals, bcp47, t)
                    : null;
                  const landingTotalsScopeFleet =
                    landingTotals?.exportScope === "fleet";
                  const listPending = !inverterListReady;
                  const landingEvPortsEss = Boolean(selEvPortsAcdc);
                  const landingExportMetricUi = (() => {
                    const m = landingExportMetric;
                    const offers = landingExportMetricOffers;
                    const lostSolarAllowedOnReadOnly =
                      Boolean(selUbetterSn?.trim()) &&
                      m === LANDING_EXPORT_METRIC.LOST_SOLAR_7D;
                    if (
                      (readOnlyEssSelected || landingEvPortsEss) &&
                      (m === LANDING_EXPORT_METRIC.PEAK ||
                        m === LANDING_EXPORT_METRIC.MANUAL ||
                        m === LANDING_EXPORT_METRIC.ARBITRAGE ||
                        (m === LANDING_EXPORT_METRIC.LOST_SOLAR_7D &&
                          !lostSolarAllowedOnReadOnly))
                    ) {
                      return preferredLandingExportMetric(offers);
                    }
                    if (
                      landingEvPortsEss &&
                      m === LANDING_EXPORT_METRIC.GRID_BALANCING
                    ) {
                      return LANDING_EXPORT_METRIC.MONTHLY_RATES;
                    }
                    if (
                      landingTotals?.ok &&
                      m === LANDING_EXPORT_METRIC.GRID_BALANCING &&
                      !offers.gridBalancing
                    ) {
                      return LANDING_EXPORT_METRIC.MONTHLY_RATES;
                    }
                    if (m === LANDING_EXPORT_METRIC.PEAK && !offers.peak) {
                      return preferredLandingExportMetric(offers);
                    }
                    if (m === LANDING_EXPORT_METRIC.MANUAL && !offers.manual) {
                      return preferredLandingExportMetric(offers);
                    }
                    if (m === LANDING_EXPORT_METRIC.TOTAL && !offers.total) {
                      return preferredLandingExportMetric(offers);
                    }
                    if (
                      m === LANDING_EXPORT_METRIC.ARBITRAGE &&
                      !offers.arbitrage
                    ) {
                      return preferredLandingExportMetric(offers);
                    }
                    if (
                      m === LANDING_EXPORT_METRIC.LOST_SOLAR_7D &&
                      !offers.lostSolar
                    ) {
                      return preferredLandingExportMetric(offers);
                    }
                    return m;
                  })();

                  const showGridBalancingChart =
                    landingExportMetricUi ===
                    LANDING_EXPORT_METRIC.GRID_BALANCING;
                  const showMonthlyRatesChart =
                    landingExportMetricUi ===
                    LANDING_EXPORT_METRIC.MONTHLY_RATES;
                  const showMonthlyExportChart =
                    !showGridBalancingChart &&
                    !showMonthlyRatesChart &&
                    landingExportMetricUi === LANDING_EXPORT_METRIC.TOTAL &&
                    !landingEvPortsEss &&
                    (Boolean(selInverterSn) ||
                      Boolean(selHuaweiStationCode) ||
                      Boolean(selUbetterSn) ||
                      Boolean(selGridlabDeviceId) ||
                      !readOnlyEssSelected);
                  const showExportHourlyChart =
                    !showGridBalancingChart &&
                    !showMonthlyRatesChart &&
                    !showMonthlyExportChart &&
                    ((landingExportMetricUi ===
                      LANDING_EXPORT_METRIC.LOST_SOLAR_7D &&
                      (Boolean(selInverterSn?.trim()) ||
                        Boolean(selUbetterSn?.trim()))) ||
                      (!readOnlyEssSelected &&
                        (landingExportMetricUi === LANDING_EXPORT_METRIC.PEAK ||
                          landingExportMetricUi ===
                            LANDING_EXPORT_METRIC.MANUAL ||
                          landingExportMetricUi ===
                            LANDING_EXPORT_METRIC.ARBITRAGE)));

                  const sourceSelected = Boolean(
                    selInverterSn ||
                    selHuaweiStationCode ||
                    selUbetterSn ||
                    selGridlabDeviceId ||
                    selEvPortsAcdc,
                  );
                  const showMonthlyRatesInverterSupplements =
                    sourceSelected &&
                    inverterListReady &&
                    landingExportMetricUi ===
                      LANDING_EXPORT_METRIC.MONTHLY_RATES;
                  const showGridBalancingSupplement =
                    sourceSelected &&
                    !landingEvPortsEss &&
                    inverterListReady &&
                    (showMonthlyRatesInverterSupplements ||
                      landingExportMetricUi !==
                        LANDING_EXPORT_METRIC.GRID_BALANCING);
                  const gridBalancingSupplement = showGridBalancingSupplement
                    ? landingGridBalancingSupplement(landingTotals, bcp47)
                    : null;
                  const inverterMetricDisplay =
                    landingExportMetricUi ===
                    LANDING_EXPORT_METRIC.GRID_BALANCING
                      ? formatLandingGridBalancingMetric(
                          landingTotals,
                          bcp47,
                          t,
                        )
                      : landingExportMetricUi ===
                          LANDING_EXPORT_METRIC.MONTHLY_RATES
                        ? formatLandingMonthlyRatesMetric(
                            landingTotals,
                            bcp47,
                            t,
                          )
                        : landingExportMetricUi === LANDING_EXPORT_METRIC.TOTAL
                          ? formatLandingExportRatesMetric(
                              landingTotals,
                              bcp47,
                              t,
                            )
                          : ltd
                            ? (() => {
                                if (
                                  landingExportMetricUi ===
                                  LANDING_EXPORT_METRIC.PEAK
                                ) {
                                  const p = ltd.peakDam;
                                  return {
                                    text: p ? p.exportText : "—",
                                    title: landingTotalsScopeFleet
                                      ? t(
                                          "powerFlowLandingPeakDamSessionHintFleet",
                                        )
                                      : t("powerFlowLandingPeakDamSessionHint"),
                                    wrapClass: `pf-landing-totals__counter-wrap${p ? " pf-landing-totals__counter-wrap--peak-dam" : ""}`,
                                    counterClass: `pf-landing-totals__counter${p ? " pf-landing-totals__counter--peak-dam" : ""}`,
                                    valueIsCurrency: false,
                                  };
                                }
                                if (
                                  landingExportMetricUi ===
                                  LANDING_EXPORT_METRIC.MANUAL
                                ) {
                                  const m = ltd.manualDischarge;
                                  return {
                                    text: m ? m.exportText : "—",
                                    title: landingTotalsScopeFleet
                                      ? t(
                                          "powerFlowLandingManualDischargeHintFleet",
                                        )
                                      : t(
                                          "powerFlowLandingManualDischargeHint",
                                        ),
                                    wrapClass: `pf-landing-totals__counter-wrap${m ? " pf-landing-totals__counter-wrap--manual-discharge" : ""}`,
                                    counterClass: `pf-landing-totals__counter${m ? " pf-landing-totals__counter--manual-discharge" : ""}`,
                                    valueIsCurrency: false,
                                  };
                                }
                                if (
                                  landingExportMetricUi ===
                                  LANDING_EXPORT_METRIC.ARBITRAGE
                                ) {
                                  const a = ltd.arbitrage;
                                  return {
                                    text: a ? a.revenueText : "—",
                                    title: landingTotalsScopeFleet
                                      ? t("powerFlowLandingArbitrageHintFleet")
                                      : t("powerFlowLandingArbitrageHint"),
                                    wrapClass: `pf-landing-totals__counter-wrap${a ? " pf-landing-totals__counter-wrap--arbitrage" : ""}`,
                                    counterClass: `pf-landing-totals__counter${a ? " pf-landing-totals__counter--arbitrage" : ""}`,
                                    valueIsCurrency: true,
                                    arbitrageMom: a?.mom ?? null,
                                  };
                                }
                                if (
                                  landingExportMetricUi ===
                                  LANDING_EXPORT_METRIC.LOST_SOLAR_7D
                                ) {
                                  const ls = landingTotals?.lostSolarKwhTotal;
                                  const lsNum = ls != null ? Number(ls) : null;
                                  const fmtLs = new Intl.NumberFormat(bcp47, {
                                    maximumFractionDigits: 1,
                                    minimumFractionDigits: 0,
                                  });
                                  return {
                                    text:
                                      lsNum != null &&
                                      Number.isFinite(lsNum) &&
                                      lsNum > 0
                                        ? fmtLs.format(lsNum)
                                        : "—",
                                    title: landingTotalsScopeFleet
                                      ? t(
                                          "powerFlowLandingExportMetricLostSolar7dHintFleet",
                                        )
                                      : t(
                                          "powerFlowLandingExportMetricLostSolar7dHint",
                                        ),
                                    wrapClass:
                                      "pf-landing-totals__counter-wrap pf-landing-totals__counter-wrap--lost-solar",
                                    counterClass:
                                      "pf-landing-totals__counter pf-landing-totals__counter--lost-solar",
                                    valueIsCurrency: false,
                                  };
                                }
                                return {
                                  text: formatLandingTotalExportSamplesKwh(
                                    landingTotals.totalExportKwh,
                                    bcp47,
                                  ),
                                  title: landingTotalsScopeFleet
                                    ? t("powerFlowLandingExportTotalHintFleet")
                                    : t("powerFlowLandingExportTotalHint"),
                                  wrapClass: "pf-landing-totals__counter-wrap",
                                  counterClass: "pf-landing-totals__counter",
                                  valueIsCurrency: false,
                                };
                              })()
                            : null;

                  if (listPending) {
                    return (
                      <div className="pf-landing-totals-slot pf-landing-totals-slot--after-flow">
                        <div
                          className="pf-landing-totals pf-landing-totals--skeleton"
                          aria-busy="true"
                          aria-label={t("powerFlowLandingTotalsAria")}
                        >
                          <div className="pf-landing-totals__export">
                            <div className="pf-landing-totals__metric-row">
                              <div className="pf-skeleton-line pf-skeleton-line--metric-select" />
                              <div className="pf-landing-totals__counter-wrap pf-landing-totals__counter-wrap--loading">
                                <span className="pf-landing-totals__counter">
                                  …
                                </span>
                              </div>
                            </div>
                          </div>
                          <div className="pf-skeleton-line pf-skeleton-line--center pf-skeleton-line--tariff" />
                        </div>
                      </div>
                    );
                  }

                  return (
                    <div className="pf-landing-totals-slot pf-landing-totals-slot--after-flow">
                      <div
                        className="pf-landing-totals"
                        aria-label={t("powerFlowLandingTotalsAria")}
                      >
                        <div className="pf-landing-totals__export pf-landing-totals__export--inverter-metric">
                          <div
                            className="pf-landing-totals__metric-row"
                            title={inverterMetricDisplay?.title ?? undefined}
                          >
                            <LandingExportMetricSelect
                              id="pf-landing-export-metric"
                              ariaLabel={t("powerFlowLandingExportMetricAria")}
                              value={landingExportMetricUi}
                              t={t}
                              onChange={(v) => {
                                setLandingExportMetric(v);
                                writeStoredLandingExportMetric(
                                  selInverterSn,
                                  selHuaweiStationCode,
                                  v,
                                );
                              }}
                              options={[
                                {
                                  value: LANDING_EXPORT_METRIC.MONTHLY_RATES,
                                  label: t(
                                    "powerFlowLandingExportMetricMonthlyRates",
                                  ),
                                  uahText: formatLandingDropdownUah(
                                    landingTotals?.totalImportCostUah,
                                    bcp47,
                                  ),
                                  uahTone: "import",
                                },
                                ...(landingExportMetricOffers.total
                                  ? [
                                      {
                                        value: LANDING_EXPORT_METRIC.TOTAL,
                                        label: t(
                                          "powerFlowLandingExportMetricTotal",
                                        ),
                                        uahText: formatLandingDropdownUah(
                                          landingTotals?.totalExportRevenueUah,
                                          bcp47,
                                        ),
                                        uahTone: "export",
                                      },
                                    ]
                                  : []),
                                ...(!(
                                  landingEvPortsEss ||
                                  !landingExportMetricOffers.lostSolar ||
                                  (readOnlyEssSelected && !selUbetterSn?.trim())
                                )
                                  ? [
                                      {
                                        value:
                                          LANDING_EXPORT_METRIC.LOST_SOLAR_7D,
                                        label: t(
                                          "powerFlowLandingExportMetricLostSolar7d",
                                        ),
                                      },
                                    ]
                                  : []),
                                ...(landingExportMetricOffers.gridBalancing
                                  ? [
                                      {
                                        value:
                                          LANDING_EXPORT_METRIC.GRID_BALANCING,
                                        label: t(
                                          "powerFlowLandingExportMetricGridBalancing",
                                        ),
                                      },
                                    ]
                                  : []),
                                ...(!(
                                  readOnlyEssSelected ||
                                  landingEvPortsEss ||
                                  !landingExportMetricOffers.peak
                                )
                                  ? [
                                      {
                                        value: LANDING_EXPORT_METRIC.PEAK,
                                        label: t(
                                          "powerFlowLandingExportMetricPeak",
                                        ),
                                      },
                                    ]
                                  : []),
                                ...(!(
                                  readOnlyEssSelected ||
                                  landingEvPortsEss ||
                                  !landingExportMetricOffers.manual
                                )
                                  ? [
                                      {
                                        value: LANDING_EXPORT_METRIC.MANUAL,
                                        label: t(
                                          "powerFlowLandingExportMetricManual",
                                        ),
                                      },
                                    ]
                                  : []),
                                ...(!(
                                  readOnlyEssSelected ||
                                  landingEvPortsEss ||
                                  !landingExportMetricOffers.arbitrage
                                )
                                  ? [
                                      {
                                        value: LANDING_EXPORT_METRIC.ARBITRAGE,
                                        label: t(
                                          "powerFlowLandingExportMetricArbitrage",
                                        ),
                                      },
                                    ]
                                  : []),
                              ]}
                            />
                            {inverterMetricDisplay ? (
                              <div
                                className={
                                  inverterMetricDisplay.monthlyRatesLayout
                                    ? inverterMetricDisplay.monthlyRatesMom
                                      ? "pf-landing-totals__export-value pf-landing-totals__export-value--monthly-rates pf-landing-totals__export-value--with-monthly-rates-mom"
                                      : "pf-landing-totals__export-value pf-landing-totals__export-value--monthly-rates"
                                    : inverterMetricDisplay.arbitrageMom
                                      ? "pf-landing-totals__export-value pf-landing-totals__export-value--with-arbitrage-mom"
                                      : "pf-landing-totals__export-value"
                                }
                              >
                                {landingExportMetricUi ===
                                LANDING_EXPORT_METRIC.GRID_BALANCING ? (
                                  <LandingGridBalancingDisplay
                                    display={inverterMetricDisplay}
                                    t={t}
                                    asButton={
                                      !(
                                        readOnlyEssSelected || landingEvPortsEss
                                      ) ||
                                      showGridBalancingChart ||
                                      showMonthlyExportChart ||
                                      showExportHourlyChart
                                    }
                                    chartAria={t(
                                      "powerFlowGridBalancingChartOpenAria",
                                    )}
                                    onChartOpen={() =>
                                      setGridBalancingChartOpen(true)
                                    }
                                  />
                                ) : inverterMetricDisplay.monthlyRatesLayout ? (
                                  <LandingMonthlyRatesDisplay
                                    display={inverterMetricDisplay}
                                    t={t}
                                    asButton={
                                      !(
                                        readOnlyEssSelected || landingEvPortsEss
                                      ) ||
                                      showMonthlyRatesChart ||
                                      showMonthlyExportChart ||
                                      showExportHourlyChart
                                    }
                                    chartAria={
                                      inverterMetricDisplay.exportRatesLayout
                                        ? t(
                                            "powerFlowMonthlyExportChartOpenAria",
                                          )
                                        : t(
                                            "powerFlowMonthlyRatesChartOpenAria",
                                          )
                                    }
                                    onChartOpen={() => {
                                      if (
                                        inverterMetricDisplay.exportRatesLayout
                                      ) {
                                        setMonthlyExportChartOpen(true);
                                      } else {
                                        setMonthlyRatesChartOpen(true);
                                      }
                                    }}
                                  />
                                ) : (
                                  <LandingExportMetricCounter
                                    display={inverterMetricDisplay}
                                    t={t}
                                    landingReadOnlyEss={readOnlyEssSelected}
                                    showMonthlyRatesChart={
                                      showMonthlyRatesChart
                                    }
                                    showMonthlyExportChart={
                                      showMonthlyExportChart
                                    }
                                    showExportHourlyChart={
                                      showExportHourlyChart
                                    }
                                    landingExportMetric={landingExportMetric}
                                    onOpenMonthlyRates={() =>
                                      setMonthlyRatesChartOpen(true)
                                    }
                                    onOpenMonthlyExport={() =>
                                      setMonthlyExportChartOpen(true)
                                    }
                                    onOpenExportChart={() =>
                                      setExportHourlyChartOpen(true)
                                    }
                                  />
                                )}
                                {inverterMetricDisplay.arbitrageMom ? (
                                  <span
                                    className={
                                      inverterMetricDisplay.arbitrageMom
                                        .deltaPct > 0
                                        ? "pf-landing-totals__arbitrage-mom-out pf-landing-totals__arbitrage-mom-out--up"
                                        : inverterMetricDisplay.arbitrageMom
                                              .deltaPct < 0
                                          ? "pf-landing-totals__arbitrage-mom-out pf-landing-totals__arbitrage-mom-out--down"
                                          : "pf-landing-totals__arbitrage-mom-out pf-landing-totals__arbitrage-mom-out--flat"
                                    }
                                  >
                                    {t("powerFlowLandingArbitrageMomDelta", {
                                      delta:
                                        inverterMetricDisplay.arbitrageMom
                                          .deltaStr,
                                      month:
                                        inverterMetricDisplay.arbitrageMom
                                          .monthLabel,
                                    })}
                                  </span>
                                ) : null}
                              </div>
                            ) : (
                              <div className="pf-landing-totals__counter-wrap pf-landing-totals__counter-wrap--loading">
                                <span className="pf-landing-totals__counter">
                                  …
                                </span>
                              </div>
                            )}
                          </div>
                        </div>
                        {sourceSelected ? (
                          <>
                            {landingExportMetricUi ===
                            LANDING_EXPORT_METRIC.GRID_BALANCING ? (
                              <p className="pf-landing-totals__tariff pf-landing-totals__tariff--monthly-rates-hint">
                                {t("powerFlowLandingGridBalancingClickHint")}
                              </p>
                            ) : null}
                            {gridBalancingSupplement ? (
                              <p className="pf-landing-totals__tariff pf-landing-totals__tariff--grid-balancing-supplement">
                                {t(
                                  "powerFlowLandingGridBalancingSupplementBefore",
                                )}
                                <span
                                  className={
                                    gridBalancingSupplement.tier
                                      ? `pf-landing-totals__grid-balancing-supplement-pct pf-landing-totals__grid-balancing-supplement-pct--${gridBalancingSupplement.tier}`
                                      : "pf-landing-totals__grid-balancing-supplement-pct"
                                  }
                                >
                                  {gridBalancingSupplement.pctStr}
                                </span>
                              </p>
                            ) : null}
                          </>
                        ) : landingExportMetricUi ===
                          LANDING_EXPORT_METRIC.GRID_BALANCING ? (
                          <p className="pf-landing-totals__tariff pf-landing-totals__tariff--monthly-rates-hint">
                            {t("powerFlowLandingGridBalancingClickHint")}
                          </p>
                        ) : landingExportMetricUi ===
                          LANDING_EXPORT_METRIC.MONTHLY_RATES ? null : (
                          <>
                            <p className="pf-landing-totals__tariff">
                              {ltd?.tariffCompare ? (
                                <>
                                  {ltd.tariffCompare.lead}
                                  <span
                                    className={
                                      ltd.tariffCompare.deltaPct > 0
                                        ? "pf-landing-totals__delta pf-landing-totals__delta--up"
                                        : ltd.tariffCompare.deltaPct < 0
                                          ? "pf-landing-totals__delta pf-landing-totals__delta--down"
                                          : "pf-landing-totals__delta pf-landing-totals__delta--flat"
                                    }
                                  >
                                    {ltd.tariffCompare.deltaStr}
                                  </span>
                                  {ltd.tariffCompare.tail}
                                </>
                              ) : ltd?.tariffLine != null ? (
                                ltd.tariffLine
                              ) : (
                                t("powerFlowLandingTariffLoading")
                              )}
                            </p>
                            {ltd?.damTariffLine ? (
                              <p className="pf-landing-totals__tariff pf-landing-totals__tariff--dam">
                                {ltd.damTariffLine}
                              </p>
                            ) : null}
                          </>
                        )}
                      </div>
                    </div>
                  );
                })()
              : null}

            <div className="pf-page-rest-pending-host">
              <section
                className="pf-dam-section"
                aria-label={t("damChartHeading")}
              >
                <DamChartPanel
                  variant="embedded"
                  liveSocPercent={
                    essSocPercent != null &&
                    Number.isFinite(Number(essSocPercent))
                      ? Number(essSocPercent)
                      : undefined
                  }
                  inverterSn={
                    essSel.provider === "deye"
                      ? selInverterSn || undefined
                      : undefined
                  }
                  huaweiStationCode={
                    essSel.provider === "huawei" &&
                    huaweiListReady &&
                    !huaweiRows.error
                      ? selHuaweiStationCode || undefined
                      : undefined
                  }
                  ubetterDeviceSn={
                    essSel.provider === "ubetter" &&
                    ubetterListReady &&
                    !ubetterRows.error
                      ? selUbetterSn || undefined
                      : undefined
                  }
                  gridlabDeviceId={
                    essSel.provider === "gridlab" &&
                    gridlabListReady &&
                    !gridlabRows.error
                      ? selGridlabDeviceId || undefined
                      : undefined
                  }
                  plantId={
                    essSel.provider === "plant" && plantListReady
                      ? selPlantId || undefined
                      : undefined
                  }
                  evPortsAcdc={selEvPortsAcdc || undefined}
                  liveEvPortsPowerW={
                    selEvPortsAcdc && evPortsLive.powerW != null
                      ? Number(evPortsLive.powerW)
                      : undefined
                  }
                  commandEventsReload={ubetterEventsReload}
                  emulatorAskoe={
                    selEmulator && askoeEmulator?.days?.length
                      ? askoeEmulator
                      : undefined
                  }
                  t={t}
                  getBcp47Locale={getBcp47Locale}
                  locale={locale}
                  chartHeight={320}
                />
              </section>

              <div className="pf-post-charts-bar">
                {showPowerFlowSections ? (
                  !inverterListReady && !selEvPortsAggregate ? (
                    <div
                      className="pf-header-discharge-row pf-header-discharge-row--skeleton"
                      aria-busy="true"
                    >
                      <div className="pf-discharge-toolbar pf-discharge-toolbar--combined pf-discharge-toolbar--skeleton">
                        <div className="pf-discharge-skeleton-rows" aria-hidden>
                          <div className="pf-discharge-skeleton-row" />
                          <div className="pf-discharge-skeleton-row" />
                        </div>
                      </div>
                    </div>
                  ) : (
                    <>
                      {selPlantId && plantListReady ? (
                        <div className="pf-header-discharge-row">
                          <div className="pf-discharge-toolbar pf-discharge-toolbar--combined">
                            <div className="pf-deye-command-stack">
                              <p className="pf-deye-command-hint">
                                {t("plantMembersTitle")}
                                {plantLiveLoading ? " …" : ""}
                              </p>
                              <ul className="pf-plant-members">
                                {(plantLive?.members || []).map((m) => {
                                  const vendorLabel =
                                    m.provider === "huawei"
                                      ? t("essHuaweiFusionSolar")
                                      : m.provider === "ubetter"
                                        ? t("essUbetter")
                                        : m.provider === "deye"
                                          ? t("essDeyeCloud")
                                          : m.provider === "gridlab"
                                            ? t("essGridLab")
                                            : m.provider === "ev"
                                              ? t("adminPlantEvPorts")
                                              : m.provider || "";
                                  return (
                                    <li
                                      key={`${m.provider}:${m.sourceId}`}
                                      className={
                                        m.ok
                                          ? "pf-plant-member pf-plant-member--ok"
                                          : "pf-plant-member pf-plant-member--err"
                                      }
                                    >
                                      <span>
                                        {vendorLabel ? `${vendorLabel} · ` : ""}
                                        {m.label || m.sourceId}
                                        {m.socPercent != null &&
                                        Number.isFinite(Number(m.socPercent))
                                          ? ` · ${inverterSocFmt.format(Number(m.socPercent))}%`
                                          : ""}
                                      </span>
                                      <span>
                                        {m.ok
                                          ? t("plantMemberOk")
                                          : m.error || t("plantMemberError")}
                                      </span>
                                    </li>
                                  );
                                })}
                              </ul>
                            </div>
                          </div>
                        </div>
                      ) : null}
                      {!selHuaweiStationCode &&
                      !selEvPortsAggregate &&
                      !selGridlabDeviceId &&
                      ((selUbetterSn &&
                        ubetterListReady &&
                        !ubetterRows.error &&
                        !ubetterRows.authFailed) ||
                        plantHasUbetterControls) ? (
                        <div className="pf-header-discharge-row">
                          <div className="pf-discharge-toolbar pf-discharge-toolbar--combined">
                            <div className="pf-deye-command-stack">
                              {plantHasUbetterControls ? (
                                <p className="pf-deye-command-hint">
                                  {t("arbitrageSettings")}
                                  {plantUbetterSns.length > 1
                                    ? ` · ${plantUbetterSns.length}`
                                    : ""}
                                </p>
                              ) : null}
                              <div className="pf-grid-discharge-actions pf-grid-discharge-actions--header pf-deye-command-line">
                                <div className="pf-discharge-delta-controls">
                                  <button
                                    type="button"
                                    className="pf-discharge-btn pf-discharge-go-btn"
                                    onClick={requestDischarge2Pct}
                                    aria-pressed={
                                      ubetterPendingCommand === "discharge"
                                    }
                                    disabled={
                                      dischargeGoDisabledInsufficientSoc ||
                                      (Boolean(selUbetterSn) &&
                                        ubetterLiveLoading) ||
                                      !essSocHasKey
                                    }
                                    aria-label={t("dischargeGoAria")}
                                  >
                                    {t("dischargeGoButton")}
                                  </button>
                                  <select
                                    id="pf-ubetter-discharge-delta-select"
                                    className="pf-discharge-delta-select pf-discharge-delta-select--header"
                                    value={String(dischargeSocDeltaPct)}
                                    aria-label={t("dischargeSocDeltaAria")}
                                    onChange={(e) =>
                                      setDischargeSocDeltaPct(
                                        normalizeDischargeSocDeltaPct(
                                          e.target.value,
                                        ),
                                      )
                                    }
                                  >
                                    {DISCHARGE_TARGET_SOC_OPTIONS.map((o) => (
                                      <option key={o} value={o}>
                                        {t("dischargeTillSocOption", {
                                          pct: o,
                                        })}
                                      </option>
                                    ))}
                                  </select>
                                </div>
                              </div>
                              <div className="pf-grid-discharge-actions pf-grid-discharge-actions--header pf-deye-command-line pf-deye-command-line--charge">
                                <div className="pf-discharge-delta-controls">
                                  <button
                                    type="button"
                                    className="pf-discharge-btn pf-discharge-go-btn pf-charge-go-btn"
                                    onClick={requestCharge2Pct}
                                    aria-pressed={
                                      ubetterPendingCommand === "charge"
                                    }
                                    disabled={
                                      ubetterLiveLoading || !essSocHasKey
                                    }
                                    title={t("chargeSoc2Hint")}
                                    aria-label={t("chargeGoAria")}
                                  >
                                    {t("chargeGoButton")}
                                  </button>
                                  <select
                                    id="pf-ubetter-charge-delta-select"
                                    className="pf-discharge-delta-select pf-discharge-delta-select--header"
                                    value={chargeSocDeltaPct}
                                    aria-label={t("chargeSocDeltaAria")}
                                    onChange={(e) =>
                                      setChargeSocDeltaPct(
                                        normalizeChargeSocDeltaPct(
                                          e.target.value,
                                        ),
                                      )
                                    }
                                  >
                                    {CHARGE_SOC_DELTA_OPTIONS.map((o) => (
                                      <option key={o} value={o}>
                                        +{o}%
                                      </option>
                                    ))}
                                  </select>
                                </div>
                              </div>
                              {plantHasUbetterControls && !selUbetterSn ? (
                                <div className="pf-grid-discharge-actions pf-grid-discharge-actions--header pf-deye-command-line pf-deye-command-line--limits">
                                  <div className="pf-power-limit-row">
                                    <label className="pf-power-limit-field">
                                      <span>{t("ubetterChargePower")}</span>
                                      <input
                                        id="pf-plant-ubetter-charge-power"
                                        className="pf-power-limit-input"
                                        type="number"
                                        inputMode="decimal"
                                        min="1"
                                        max="500"
                                        step="1"
                                        value={ubetterChargePowerKw}
                                        aria-label={t("ubetterChargePowerAria")}
                                        onChange={(e) =>
                                          setUbetterChargePowerKw(
                                            e.target.value,
                                          )
                                        }
                                      />
                                      <span>{t("powerLimitUnit")}</span>
                                    </label>
                                    <label className="pf-power-limit-field">
                                      <span>{t("ubetterDischargePower")}</span>
                                      <input
                                        id="pf-plant-ubetter-discharge-power"
                                        className="pf-power-limit-input"
                                        type="number"
                                        inputMode="decimal"
                                        min="1"
                                        max="500"
                                        step="1"
                                        value={ubetterDischargePowerKw}
                                        aria-label={t(
                                          "ubetterDischargePowerAria",
                                        )}
                                        onChange={(e) =>
                                          setUbetterDischargePowerKw(
                                            e.target.value,
                                          )
                                        }
                                      />
                                      <span>{t("powerLimitUnit")}</span>
                                    </label>
                                  </div>
                                </div>
                              ) : (
                                <div className="pf-grid-discharge-actions pf-grid-discharge-actions--header pf-deye-command-line pf-deye-command-line--limits">
                                  <div className="pf-power-limit-row">
                                    <label className="pf-power-limit-field">
                                      <span>{t("ubetterStrategyLabel")}</span>
                                      <select
                                        id="pf-ubetter-strategy-select"
                                        className="pf-power-limit-input pf-power-limit-select pf-ubetter-strategy-select"
                                        value={ubetterStrategyCode}
                                        disabled={
                                          ubetterStrategyLoading ||
                                          ubetterStrategyBusy ||
                                          ubetterLiveLoading
                                        }
                                        aria-label={t("ubetterStrategyAria")}
                                        onChange={(e) =>
                                          setUbetterStrategyCode(e.target.value)
                                        }
                                      >
                                        {ubetterStrategyChoices(
                                          ubetterStrategyCode,
                                        ).map((code) => (
                                          <option
                                            key={code}
                                            value={String(code)}
                                          >
                                            {ubetterStrategyOptionLabel(
                                              t,
                                              code,
                                            )}
                                          </option>
                                        ))}
                                      </select>
                                    </label>
                                    <label className="pf-power-limit-field">
                                      <span>{t("ubetterChargePower")}</span>
                                      <input
                                        id="pf-ubetter-charge-power"
                                        className="pf-power-limit-input"
                                        type="number"
                                        inputMode="decimal"
                                        min="1"
                                        max="500"
                                        step="1"
                                        value={ubetterChargePowerKw}
                                        disabled={
                                          ubetterStrategyLoading ||
                                          ubetterStrategyBusy
                                        }
                                        aria-label={t("ubetterChargePowerAria")}
                                        onChange={(e) =>
                                          setUbetterChargePowerKw(
                                            e.target.value,
                                          )
                                        }
                                      />
                                      <span>{t("powerLimitUnit")}</span>
                                    </label>
                                    <label className="pf-power-limit-field">
                                      <span>{t("ubetterDischargePower")}</span>
                                      <input
                                        id="pf-ubetter-discharge-power"
                                        className="pf-power-limit-input"
                                        type="number"
                                        inputMode="decimal"
                                        min="1"
                                        max="500"
                                        step="1"
                                        value={ubetterDischargePowerKw}
                                        disabled={
                                          ubetterStrategyLoading ||
                                          ubetterStrategyBusy
                                        }
                                        aria-label={t(
                                          "ubetterDischargePowerAria",
                                        )}
                                        onChange={(e) =>
                                          setUbetterDischargePowerKw(
                                            e.target.value,
                                          )
                                        }
                                      />
                                      <span>{t("powerLimitUnit")}</span>
                                    </label>
                                    <button
                                      type="button"
                                      className={`pf-discharge-btn pf-discharge-go-btn pf-ubetter-strategy-submit${
                                        ubetterStrategyDirty
                                          ? " pf-ubetter-strategy-submit--dirty"
                                          : ""
                                      }`}
                                      disabled={
                                        ubetterStrategyLoading ||
                                        ubetterStrategyBusy ||
                                        ubetterLiveLoading ||
                                        !ubetterStrategyWritable(
                                          ubetterStrategyCode,
                                        )
                                      }
                                      onClick={requestUbetterStrategySubmit}
                                    >
                                      {ubetterStrategyBusy
                                        ? t("ubetterStrategySubmitting")
                                        : t("ubetterStrategySubmit")}
                                    </button>
                                  </div>
                                  {ubetterStrategySlots.length ? (
                                    <p className="pf-ubetter-slots">
                                      {t("ubetterSlotsLabel")}:{" "}
                                      {ubetterStrategySlots
                                        .map((slot) => {
                                          const mode = Number(slot.mode);
                                          const label =
                                            mode === 1
                                              ? t("ubetterChargePower")
                                              : mode === 2
                                                ? t("ubetterDischargePower")
                                                : t("ubetterSlotIdle");
                                          const power =
                                            slot.power != null &&
                                            Number(slot.power) > 0
                                              ? ` ${Number(slot.power)} ${t("powerLimitUnit")}`
                                              : "";
                                          return `${slot.startTime || "?"}–${slot.endTime || "?"} ${label}${power}`;
                                        })
                                        .join(" · ")}
                                    </p>
                                  ) : null}
                                </div>
                              )}
                            </div>
                          </div>
                        </div>
                      ) : null}
                      {(selInverterSn || plantHasDeyeArbitrage) &&
                      !selHuaweiStationCode &&
                      !selUbetterSn &&
                      !selGridlabDeviceId &&
                      !selEvPortsAggregate ? (
                        <div className="pf-header-discharge-row">
                          <details className="pf-arbitrage-details pf-roi-details">
                            <summary className="pf-arbitrage-details-summary pf-roi-details-summary">
                              <span className="pf-arbitrage-details-summary-label pf-roi-details-summary-label">
                                {t("arbitrageSettings")}
                                {plantHasDeyeArbitrage &&
                                plantDeyeSns.length > 1
                                  ? ` · ${plantDeyeSns.length}`
                                  : ""}
                              </span>
                            </summary>
                            <div className="pf-arbitrage-details-body">
                              <fieldset
                                className="pf-arbitrage-fieldset"
                                disabled={toolbarSubmitBusy || powerLimitBusy}
                                aria-busy={
                                  toolbarSubmitBusy || powerLimitBusy
                                    ? "true"
                                    : "false"
                                }
                              >
                                <div className="pf-discharge-toolbar pf-discharge-toolbar--combined">
                                  <div
                                    className={`pf-deye-command-stack${
                                      toolbarPrefsLoading || powerLimitsLoading
                                        ? " pf-deye-command-stack--loading"
                                        : ""
                                    }`}
                                    aria-busy={
                                      toolbarPrefsLoading || powerLimitsLoading
                                        ? "true"
                                        : "false"
                                    }
                                  >
                                    <div className="pf-grid-discharge-actions pf-grid-discharge-actions--header pf-deye-command-line">
                                      <div className="pf-discharge-delta-controls">
                                        <span
                                          className="pf-discharge-go-hover-wrap"
                                          onMouseEnter={
                                            onDischargeGoWrapMouseEnter
                                          }
                                          onMouseLeave={
                                            onDischargeGoWrapMouseLeave
                                          }
                                        >
                                          {dischargeHoverTipOpen ? (
                                            <span
                                              id="pf-discharge-go-tooltip"
                                              role="tooltip"
                                              className="pf-discharge-go-tooltip"
                                            >
                                              {dischargeHoverTipText}
                                            </span>
                                          ) : null}
                                          <button
                                            type="button"
                                            className={`pf-discharge-btn pf-discharge-go-btn${
                                              toolbarCommand === "discharge"
                                                ? " pf-discharge-go-btn--armed"
                                                : ""
                                            }`}
                                            onClick={() => {
                                              setToolbarCommand((prev) =>
                                                prev === "discharge"
                                                  ? null
                                                  : "discharge",
                                              );
                                              clearArbitrageModeChecks();
                                            }}
                                            disabled={
                                              deyeWritesHardBlocked ||
                                              toolbarLockedByNightCharge ||
                                              dischargeGoDisabledInsufficientSoc ||
                                              (Boolean(deyeToolbarPrimarySn) &&
                                                !essSocHasKey)
                                            }
                                            aria-pressed={
                                              toolbarCommand === "discharge"
                                            }
                                            aria-label={t("dischargeGoAria")}
                                            aria-describedby={
                                              dischargeHoverTipOpen
                                                ? "pf-discharge-go-tooltip"
                                                : undefined
                                            }
                                          >
                                            {t("dischargeGoButton")}
                                          </button>
                                        </span>
                                        <select
                                          id="pf-discharge-delta-select"
                                          className="pf-discharge-delta-select pf-discharge-delta-select--header"
                                          value={String(dischargeSocDeltaPct)}
                                          disabled={
                                            deyeWritesHardBlocked ||
                                            toolbarLockedByNightCharge
                                          }
                                          aria-label={t(
                                            "dischargeSocDeltaAria",
                                          )}
                                          onChange={(e) =>
                                            setDischargeSocDeltaPct(
                                              normalizeDischargeSocDeltaPct(
                                                e.target.value,
                                              ),
                                            )
                                          }
                                        >
                                          {DISCHARGE_TARGET_SOC_OPTIONS.map(
                                            (o) => (
                                              <option key={o} value={o}>
                                                {t("dischargeTillSocOption", {
                                                  pct: o,
                                                })}
                                              </option>
                                            ),
                                          )}
                                        </select>
                                      </div>
                                      <DelayedHintTooltip
                                        hintText={peakDamHintWithTillSoc.hint}
                                      >
                                        <label className="pf-peak-dam-toggle pf-peak-dam-toggle--header">
                                          <input
                                            type="checkbox"
                                            checked={peakDamDischargeEnabled}
                                            disabled={
                                              deyeWritesHardBlocked ||
                                              toolbarLockedByNightCharge
                                            }
                                            onChange={(e) =>
                                              setPeakDamDischargeEnabled(
                                                e.target.checked,
                                              )
                                            }
                                            aria-label={
                                              peakDamHintWithTillSoc.aria
                                            }
                                          />
                                          <span className="pf-peak-dam-toggle-label">
                                            {t("peakDamDischargeToggle")}
                                          </span>
                                        </label>
                                      </DelayedHintTooltip>
                                      <DelayedHintTooltip
                                        hintText={
                                          selfConsumptionHintWithLcoe.hint
                                        }
                                      >
                                        <label className="pf-peak-dam-toggle pf-peak-dam-toggle--header">
                                          <input
                                            type="checkbox"
                                            checked={
                                              nightChargeEnabled ||
                                              selfConsumptionEnabled
                                            }
                                            disabled={
                                              deyeWritesHardBlocked ||
                                              toolbarLockedByNightCharge
                                            }
                                            onChange={(e) =>
                                              setSelfConsumptionEnabled(
                                                e.target.checked,
                                              )
                                            }
                                            aria-label={
                                              selfConsumptionHintWithLcoe.aria
                                            }
                                          />
                                          <span className="pf-peak-dam-toggle-label">
                                            {t("selfConsumptionToggle")}
                                          </span>
                                        </label>
                                      </DelayedHintTooltip>
                                    </div>
                                    <div className="pf-grid-discharge-actions pf-grid-discharge-actions--header pf-deye-command-line pf-deye-command-line--charge">
                                      <div className="pf-discharge-delta-controls">
                                        <button
                                          type="button"
                                          className={`pf-discharge-btn pf-discharge-go-btn pf-charge-go-btn${
                                            toolbarCommand === "charge"
                                              ? " pf-discharge-go-btn--armed"
                                              : ""
                                          }`}
                                          onClick={() => {
                                            setToolbarCommand((prev) =>
                                              prev === "charge"
                                                ? null
                                                : "charge",
                                            );
                                            clearArbitrageModeChecks();
                                          }}
                                          disabled={
                                            deyeWritesHardBlocked ||
                                            toolbarLockedByNightCharge
                                          }
                                          title={t("chargeSoc2Hint")}
                                          aria-pressed={
                                            toolbarCommand === "charge"
                                          }
                                          aria-label={t("chargeGoAria")}
                                        >
                                          {t("chargeGoButton")}
                                        </button>
                                        <select
                                          id="pf-charge-delta-select"
                                          className="pf-discharge-delta-select pf-discharge-delta-select--header"
                                          value={chargeSocDeltaPct}
                                          disabled={
                                            deyeWritesHardBlocked ||
                                            toolbarLockedByNightCharge
                                          }
                                          aria-label={t("chargeSocDeltaAria")}
                                          onChange={(e) =>
                                            setChargeSocDeltaPct(
                                              normalizeChargeSocDeltaPct(
                                                e.target.value,
                                              ),
                                            )
                                          }
                                        >
                                          {CHARGE_SOC_DELTA_OPTIONS.map((o) => (
                                            <option key={o} value={o}>
                                              {t("chargeSocDeltaValue", {
                                                pct: o,
                                              })}
                                            </option>
                                          ))}
                                        </select>
                                      </div>
                                      <label className="pf-peak-dam-toggle pf-peak-dam-toggle--header">
                                        <input
                                          type="checkbox"
                                          checked={lowDamChargeEnabled}
                                          disabled={
                                            deyeWritesHardBlocked ||
                                            toolbarLockedByNightCharge
                                          }
                                          onChange={(e) =>
                                            setLowDamChargeEnabled(
                                              e.target.checked,
                                            )
                                          }
                                          aria-label={t(
                                            "lowDamChargeToggleAria",
                                          )}
                                        />
                                        <span
                                          className="pf-peak-dam-toggle-label"
                                          title={t("lowDamChargeToggleHint")}
                                        >
                                          {t("lowDamChargeToggle")}
                                        </span>
                                      </label>
                                      <label className="pf-peak-dam-toggle pf-peak-dam-toggle--header">
                                        <input
                                          type="checkbox"
                                          checked={nightChargeEnabled}
                                          disabled={deyeWritesHardBlocked}
                                          onChange={(e) => {
                                            const v = e.target.checked;
                                            setNightChargeEnabled(v);
                                            if (v) {
                                              setPeakDamDischargeEnabled(false);
                                              setLowDamChargeEnabled(false);
                                              setSelfConsumptionEnabled(true);
                                            }
                                          }}
                                          aria-label={t(
                                            "nightChargeToggleAria",
                                          )}
                                        />
                                        <span
                                          className="pf-peak-dam-toggle-label"
                                          title={t("nightChargeToggleHint")}
                                        >
                                          {t("nightChargeToggle")}
                                        </span>
                                      </label>
                                    </div>
                                    <div className="pf-deye-command-line pf-deye-command-line--limits">
                                      <div className="pf-power-limit-row">
                                        <label className="pf-power-limit-field">
                                          <span>{t("powerLimitSolar")}</span>
                                          <select
                                            className="pf-power-limit-input pf-power-limit-select"
                                            value={
                                              powerLimitsLoading
                                                ? ""
                                                : solarKwOptions.includes(
                                                      Number(powerLimitSolarKw),
                                                    )
                                                  ? String(powerLimitSolarKw)
                                                  : ""
                                            }
                                            disabled={
                                              deyeWritesHardBlocked ||
                                              powerLimitBusy ||
                                              toolbarSubmitBusy ||
                                              powerLimitsLoading
                                            }
                                            aria-label={t(
                                              "powerLimitSolarAria",
                                            )}
                                            onChange={(e) =>
                                              setPowerLimitSolarKw(
                                                e.target.value,
                                              )
                                            }
                                          >
                                            {powerLimitsLoading ? (
                                              <option value="">…</option>
                                            ) : null}
                                            {solarKwOptions.map((kw) => (
                                              <option key={kw} value={kw}>
                                                {kw}
                                              </option>
                                            ))}
                                          </select>
                                          <span>{t("powerLimitUnit")}</span>
                                        </label>
                                        <label className="pf-power-limit-field">
                                          <span>{t("powerLimitCharge")}</span>
                                          <select
                                            className="pf-power-limit-input pf-power-limit-select"
                                            value={
                                              powerLimitsLoading
                                                ? ""
                                                : chargeKwOptions.includes(
                                                      Number(
                                                        powerLimitChargeKw,
                                                      ),
                                                    )
                                                  ? String(powerLimitChargeKw)
                                                  : ""
                                            }
                                            disabled={
                                              deyeWritesHardBlocked ||
                                              powerLimitBusy ||
                                              toolbarSubmitBusy ||
                                              powerLimitsLoading ||
                                              (powerLimitLoaded != null &&
                                                !(
                                                  Number(
                                                    powerLimitLoaded.voltageV,
                                                  ) >= 40
                                                ))
                                            }
                                            aria-label={t(
                                              "powerLimitChargeAria",
                                            )}
                                            onChange={(e) =>
                                              setPowerLimitChargeKw(
                                                e.target.value,
                                              )
                                            }
                                          >
                                            {powerLimitsLoading ? (
                                              <option value="">…</option>
                                            ) : null}
                                            {chargeKwOptions.map((kw) => (
                                              <option key={kw} value={kw}>
                                                {kw}
                                              </option>
                                            ))}
                                          </select>
                                          <span>{t("powerLimitUnit")}</span>
                                          {limitAmpsToShow(
                                            powerLimitChargeKw,
                                            powerLimitLoaded?.chargeKw,
                                            powerLimitLoaded?.chargeA,
                                            powerLimitLoaded?.voltageV,
                                          ) != null && !powerLimitsLoading ? (
                                            <span className="pf-power-limit-amps">
                                              {limitAmpsToShow(
                                                powerLimitChargeKw,
                                                powerLimitLoaded?.chargeKw,
                                                powerLimitLoaded?.chargeA,
                                                powerLimitLoaded?.voltageV,
                                              )}{" "}
                                              A
                                            </span>
                                          ) : null}
                                        </label>
                                        <label className="pf-power-limit-field">
                                          <span>
                                            {t("powerLimitDischarge")}
                                          </span>
                                          <select
                                            className="pf-power-limit-input pf-power-limit-select"
                                            value={
                                              powerLimitsLoading
                                                ? ""
                                                : dischargeKwOptions.includes(
                                                      Number(
                                                        powerLimitDischargeKw,
                                                      ),
                                                    )
                                                  ? String(
                                                      powerLimitDischargeKw,
                                                    )
                                                  : ""
                                            }
                                            disabled={
                                              deyeWritesHardBlocked ||
                                              powerLimitBusy ||
                                              toolbarSubmitBusy ||
                                              powerLimitsLoading ||
                                              (powerLimitLoaded != null &&
                                                !(
                                                  Number(
                                                    powerLimitLoaded.voltageV,
                                                  ) >= 40
                                                ))
                                            }
                                            aria-label={t(
                                              "powerLimitDischargeAria",
                                            )}
                                            onChange={(e) =>
                                              setPowerLimitDischargeKw(
                                                e.target.value,
                                              )
                                            }
                                          >
                                            {powerLimitsLoading ? (
                                              <option value="">…</option>
                                            ) : null}
                                            {dischargeKwOptions.map((kw) => (
                                              <option key={kw} value={kw}>
                                                {kw}
                                              </option>
                                            ))}
                                          </select>
                                          <span>{t("powerLimitUnit")}</span>
                                          {limitAmpsToShow(
                                            powerLimitDischargeKw,
                                            powerLimitLoaded?.dischargeKw,
                                            powerLimitLoaded?.dischargeA,
                                            powerLimitLoaded?.voltageV,
                                          ) != null && !powerLimitsLoading ? (
                                            <span className="pf-power-limit-amps">
                                              {limitAmpsToShow(
                                                powerLimitDischargeKw,
                                                powerLimitLoaded?.dischargeKw,
                                                powerLimitLoaded?.dischargeA,
                                                powerLimitLoaded?.voltageV,
                                              )}{" "}
                                              A
                                            </span>
                                          ) : null}
                                        </label>
                                        {toolbarPrefsLoading ||
                                        powerLimitsLoading ? (
                                          <span
                                            className="pf-toolbar-loader"
                                            role="status"
                                            aria-label="…"
                                          />
                                        ) : null}
                                      </div>
                                    </div>
                                  </div>
                                </div>
                                <button
                                  type="button"
                                  className={`pf-discharge-btn pf-discharge-go-btn pf-toolbar-submit${
                                    toolbarNeedsSubmit
                                      ? " pf-toolbar-submit--dirty"
                                      : ""
                                  }`}
                                  disabled={
                                    deyeWritesHardBlocked ||
                                    toolbarSubmitBusy ||
                                    powerLimitBusy ||
                                    !deyeToolbarPrimarySn ||
                                    !toolbarNeedsSubmit
                                  }
                                  onClick={requestToolbarSubmit}
                                >
                                  {toolbarSubmitBusy || powerLimitBusy
                                    ? t("powerLimitSaving")
                                    : t("powerLimitSet")}
                                </button>
                              </fieldset>
                            </div>
                          </details>
                        </div>
                      ) : null}
                    </>
                  )
                ) : null}
                {(selInverterSn ||
                  selUbetterSn ||
                  (selPlantId &&
                    (plantDeyeSns.length > 0 || plantUbetterSns.length > 0))) &&
                !selHuaweiStationCode &&
                !selGridlabDeviceId &&
                !selEvPortsAggregate ? (
                  <details className="pf-inverter-events pf-roi-details">
                    <summary className="pf-roi-details-summary">
                      <span className="pf-roi-details-summary-label">
                        {t("inverterEventsTitle")}
                      </span>
                    </summary>
                    <div className="pf-roi-details-body" aria-live="polite">
                      <p className="pf-inverter-events__live">
                        {t("inverterEventsLive")}
                      </p>
                      {deyeAlerts.error ? (
                        <p className="pf-inverter-events__empty">
                          {t("inverterEventsError")}
                        </p>
                      ) : deyeAlerts.items.length === 0 ? (
                        <p className="pf-inverter-events__empty">
                          {deyeAlerts.loading ? "…" : t("inverterEventsEmpty")}
                        </p>
                      ) : (
                        <ul className="pf-inverter-events__list">
                          {deyeAlerts.items.slice(0, 24).map((item) => {
                            const start = Number(item.startTime);
                            const when =
                              Number.isFinite(start) && start > 0
                                ? new Date(start * 1000).toLocaleString(bcp47, {
                                    day: "2-digit",
                                    month: "2-digit",
                                    hour: "2-digit",
                                    minute: "2-digit",
                                  })
                                : "";
                            const memberTag = String(
                              item.memberLabel || item.memberSourceId || "",
                            ).trim();
                            const baseTitle = item.title || item.name;
                            const title = memberTag
                              ? `${memberTag} · ${baseTitle}`
                              : baseTitle;
                            const kindLabel =
                              item.kind === "command"
                                ? t("inverterEventSent")
                                : item.active
                                  ? t("inverterEventActive")
                                  : t("inverterEventCleared");
                            const providerTag =
                              item.memberProvider === "ubetter"
                                ? t("essUbetter")
                                : item.memberProvider === "deye"
                                  ? t("essDeyeCloud")
                                  : "";
                            const meta = [when, providerTag, kindLabel]
                              .filter(Boolean)
                              .join(" · ");
                            if (item.kind === "command") {
                              return (
                                <li
                                  key={
                                    item.id || `${item.name}-${item.startTime}`
                                  }
                                  className="pf-inverter-events__item pf-inverter-events__item--command"
                                >
                                  <details className="pf-inverter-events__command">
                                    <summary>
                                      <span className="pf-inverter-events__name">
                                        {title}
                                      </span>
                                      <span className="pf-inverter-events__meta">
                                        {meta}
                                      </span>
                                    </summary>
                                    {item.detail ? (
                                      <pre className="pf-inverter-events__detail">
                                        {item.detail}
                                      </pre>
                                    ) : null}
                                  </details>
                                </li>
                              );
                            }
                            return (
                              <li
                                key={
                                  item.id || `${item.name}-${item.startTime}`
                                }
                                className={`pf-inverter-events__item${
                                  item.active
                                    ? " pf-inverter-events__item--active"
                                    : ""
                                }`}
                              >
                                <span className="pf-inverter-events__name">
                                  {title}
                                </span>
                                <span className="pf-inverter-events__meta">
                                  {meta}
                                </span>
                              </li>
                            );
                          })}
                        </ul>
                      )}
                    </div>
                  </details>
                ) : null}
                <div className="pf-roi-bar">
                  <RoiStackStatistics
                    t={t}
                    bcp47={bcp47}
                    selInverterSn={selInverterSn}
                    inverterHeaderOk={inverterListReady}
                    inverterListPending={
                      inverterRows.loading && !inverterRows.error
                    }
                    pinRequired={remoteWriteConfigured}
                    cachedPin={cachedWritePin}
                    pinCacheBust={pinCacheBust}
                    onPinRemembered={() => setPinCacheBust((x) => x + 1)}
                    onRoiCapexSaved={loadInverters}
                  />
                </div>
              </div>
            </div>

            <section
              className="pf-rdn-callback-section pf-rdn-callback-section--page-end"
              aria-label={t("rdnCallbackSectionAria")}
            >
              <RdnConsultationCallback t={t} getBcp47Locale={getBcp47Locale} />
            </section>
            <div id="pf-dam-download-slot" className="pf-dam-download-slot" />
          </div>

          <SharePageModal
            open={shareModalOpen}
            url={shareModalUrl}
            copied={shareModalCopied}
            copyFailed={shareModalCopyFailed}
            onClose={closeShareModal}
            t={t}
          />

          {nodePopup ? (
            <div
              className="pf-modal-backdrop pf-node-popup-backdrop"
              role="presentation"
              onClick={closeNodePopup}
            >
              <div
                className="pf-modal pf-node-popup-modal"
                role="dialog"
                aria-modal="true"
                aria-label={nodePopup.title || "Node details"}
                onClick={(e) => e.stopPropagation()}
              >
                <InverterUpdatedAgo
                  collectionTimeSec={flowUpdatedAtSec}
                  t={t}
                  variant="popup"
                />
                {nodePopup.variant === "solar" ? (
                  <SolarNodePopupContent
                    deviceSn={selInverterSn}
                    solarForecast={solarForecast}
                    solarPowerW={graphDisplaySolarW}
                    solarForecastIconChar={solarForecastIconChar}
                    solarForecastIconAria={solarForecastIconAria}
                    lcoeLine={
                      !referenceLcoe.loading && referenceLcoe.ok
                        ? formatUahPerKwhTariffLine(
                            referenceLcoe.solarUahPerKwh,
                          )
                        : ""
                    }
                    bcp47={bcp47}
                    evOnlyGraphLoading={evOnlyGraphLoading}
                    t={t}
                  />
                ) : (
                  <div
                    className="pf-node pf-node-popup-tile"
                    dangerouslySetInnerHTML={{ __html: nodePopup.html }}
                  />
                )}
                {nodePopup.actionHref ? (
                  <a
                    className="pf-modal-btn pf-modal-btn--primary pf-node-popup-link"
                    href={nodePopup.actionHref}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {nodePopup.actionLabel || nodePopup.actionHref}
                  </a>
                ) : null}
              </div>
            </div>
          ) : null}

          {dischargeConfirmOpen &&
          essSocPercent != null &&
          Number.isFinite(Number(essSocPercent)) ? (
            <div
              className="pf-modal-backdrop"
              role="presentation"
              onClick={cancelDischargeConfirm}
            >
              <div
                className="pf-modal"
                role="dialog"
                aria-modal="true"
                aria-labelledby="pf-discharge-confirm-title"
                onClick={(e) => e.stopPropagation()}
              >
                <p id="pf-discharge-confirm-title" className="pf-modal-message">
                  {t("dischargeConfirmMessage", {
                    from: inverterSocFmt.format(Number(essSocPercent)),
                    to: inverterSocFmt.format(
                      Math.round(Number(dischargeSocDeltaPct)),
                    ),
                  })}
                </p>
                {selInverterPinRequired && !cachedWritePin ? (
                  <div className="pf-modal-pin-row">
                    <label
                      htmlFor="pf-discharge-confirm-pin"
                      className="pf-modal-pin-label"
                    >
                      {t("deyeWritePinLabel")}
                    </label>
                    <input
                      id="pf-discharge-confirm-pin"
                      type="password"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      className="pf-modal-pin-input"
                      value={dischargeConfirmPin}
                      onChange={(e) => setDischargeConfirmPin(e.target.value)}
                      aria-label={t("deyeWritePinLabel")}
                    />
                  </div>
                ) : null}
                <div className="pf-modal-actions">
                  <button
                    type="button"
                    className="pf-modal-btn pf-modal-btn--secondary"
                    onClick={cancelDischargeConfirm}
                  >
                    {t("dischargeConfirmCancel")}
                  </button>
                  <button
                    type="button"
                    className="pf-modal-btn pf-modal-btn--primary"
                    onClick={confirmDischargeFromModal}
                  >
                    {t("dischargeConfirmOk")}
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          {chargeConfirmOpen &&
          essSocPercent != null &&
          Number.isFinite(Number(essSocPercent)) ? (
            <div
              className="pf-modal-backdrop"
              role="presentation"
              onClick={cancelChargeConfirm}
            >
              <div
                className="pf-modal"
                role="dialog"
                aria-modal="true"
                aria-labelledby="pf-charge-confirm-title"
                onClick={(e) => e.stopPropagation()}
              >
                <p id="pf-charge-confirm-title" className="pf-modal-message">
                  {t("chargeConfirmMessage", {
                    from: inverterSocFmt.format(Number(essSocPercent)),
                    to: inverterSocFmt.format(
                      Math.min(100, Number(essSocPercent) + chargeSocDeltaPct),
                    ),
                  })}
                </p>
                {selInverterPinRequired && !cachedWritePin ? (
                  <div className="pf-modal-pin-row">
                    <label
                      htmlFor="pf-charge-confirm-pin"
                      className="pf-modal-pin-label"
                    >
                      {t("deyeWritePinLabel")}
                    </label>
                    <input
                      id="pf-charge-confirm-pin"
                      type="password"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      className="pf-modal-pin-input"
                      value={chargeConfirmPin}
                      onChange={(e) => setChargeConfirmPin(e.target.value)}
                      aria-label={t("deyeWritePinLabel")}
                    />
                  </div>
                ) : null}
                <div className="pf-modal-actions">
                  <button
                    type="button"
                    className="pf-modal-btn pf-modal-btn--secondary"
                    onClick={cancelChargeConfirm}
                  >
                    {t("chargeConfirmCancel")}
                  </button>
                  <button
                    type="button"
                    className="pf-modal-btn pf-modal-btn--primary pf-modal-btn--charge"
                    onClick={confirmChargeFromModal}
                  >
                    {t("chargeConfirmOk")}
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          {ubetterStrategyConfirmOpen ? (
            <div
              className="pf-modal-backdrop"
              role="presentation"
              onClick={cancelUbetterStrategyConfirm}
            >
              <div
                className="pf-modal"
                role="dialog"
                aria-modal="true"
                aria-labelledby="pf-ubetter-strategy-confirm-title"
                onClick={(e) => e.stopPropagation()}
              >
                <p
                  id="pf-ubetter-strategy-confirm-title"
                  className="pf-modal-message"
                >
                  {ubetterPendingCommand === "discharge"
                    ? t("ubetterStrategyConfirmDischarge", {
                        to: inverterSocFmt.format(
                          Math.round(Number(dischargeSocDeltaPct)),
                        ),
                        strategy: ubetterStrategyOptionLabel(
                          t,
                          ubetterStrategyCode,
                        ),
                        charge: ubetterChargePowerKw,
                        discharge: ubetterDischargePowerKw,
                      })
                    : ubetterPendingCommand === "charge"
                      ? t("ubetterStrategyConfirmCharge", {
                          to: inverterSocFmt.format(
                            Math.min(
                              100,
                              Number(essSocPercent) + Number(chargeSocDeltaPct),
                            ),
                          ),
                          strategy: ubetterStrategyOptionLabel(
                            t,
                            ubetterStrategyCode,
                          ),
                          charge: ubetterChargePowerKw,
                          discharge: ubetterDischargePowerKw,
                        })
                      : t("ubetterStrategyConfirm", {
                          strategy: ubetterStrategyOptionLabel(
                            t,
                            ubetterStrategyCode,
                          ),
                          charge: ubetterChargePowerKw,
                          discharge: ubetterDischargePowerKw,
                        })}
                </p>
                <div className="pf-modal-pin-row">
                  <label
                    htmlFor="pf-ubetter-strategy-password"
                    className="pf-modal-pin-label"
                  >
                    {t("ubetterCommandPasswordLabel")}
                  </label>
                  <input
                    id="pf-ubetter-strategy-password"
                    type="password"
                    autoComplete="new-password"
                    className="pf-modal-pin-input"
                    value={ubetterCommandPassword}
                    onChange={(e) => {
                      setUbetterCommandPassword(e.target.value);
                      if (ubetterCommandPasswordError)
                        setUbetterCommandPasswordError("");
                    }}
                    aria-label={t("ubetterCommandPasswordLabel")}
                  />
                  {ubetterCommandPasswordError ? (
                    <p className="pf-modal-pin-error" role="alert">
                      {ubetterCommandPasswordError}
                    </p>
                  ) : null}
                </div>
                <div className="pf-modal-actions">
                  <button
                    type="button"
                    className="pf-modal-btn pf-modal-btn--secondary"
                    onClick={cancelUbetterStrategyConfirm}
                  >
                    {t("chargeConfirmCancel")}
                  </button>
                  <button
                    type="button"
                    className="pf-modal-btn pf-modal-btn--primary"
                    onClick={confirmUbetterStrategyFromModal}
                    disabled={!ubetterCommandPassword.trim()}
                  >
                    {t("ubetterStrategySubmit")}
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          {remoteWriteNeedsPinOpen ? (
            <div
              className="pf-modal-backdrop"
              role="presentation"
              onClick={closeRemoteWriteNeedsPinModal}
            >
              <div
                className="pf-modal pf-modal--remote-write-needs-pin"
                role="alertdialog"
                aria-modal="true"
                aria-labelledby="pf-remote-write-needs-pin-title"
                onClick={(e) => e.stopPropagation()}
              >
                <p
                  id="pf-remote-write-needs-pin-title"
                  className="pf-modal-message pf-modal-message--multiline"
                >
                  {t("deyeRemoteWriteNeedsPin")}
                </p>
                <div className="pf-modal-actions">
                  <button
                    type="button"
                    className="pf-modal-btn pf-modal-btn--primary"
                    onClick={closeRemoteWriteNeedsPinModal}
                  >
                    {t("deyeRemoteWriteNeedsPinOk")}
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          {writePinGate ? (
            <div
              className="pf-modal-backdrop"
              role="presentation"
              onClick={cancelWritePinGate}
            >
              <div
                className="pf-modal"
                role="dialog"
                aria-modal="true"
                aria-labelledby="pf-write-pin-title"
                onClick={(e) => e.stopPropagation()}
              >
                <p id="pf-write-pin-title" className="pf-modal-message">
                  {writePinGate.kind === "peak"
                    ? t("deyeWritePinTitlePeak")
                    : writePinGate.kind === "low"
                      ? t("deyeWritePinTitleLow")
                      : writePinGate.kind === "peakPct"
                        ? t("deyeWritePinTitlePeakPct")
                        : writePinGate.kind === "lowPct"
                          ? t("deyeWritePinTitleLowPct")
                          : writePinGate.kind === "selfConsumption"
                            ? t("deyeWritePinTitleSelfConsumption")
                            : writePinGate.kind === "nightCharge"
                              ? t("deyeWritePinTitleNightCharge")
                              : writePinGate.kind === "smartLoad"
                                ? t("deyeWritePinTitleSmartLoad")
                                : writePinGate.kind === "genOnGrid"
                                  ? t("deyeWritePinTitleGenOnGrid")
                                  : writePinGate.kind === "powerLimits"
                                    ? t("deyeWritePinTitlePowerLimits")
                                    : writePinGate.kind === "toolbar"
                                      ? t("deyeWritePinTitleToolbar")
                                      : t("deyeWritePinTitleLowPct")}
                </p>
                <div className="pf-modal-pin-row">
                  <label
                    htmlFor="pf-write-pin-input"
                    className="pf-modal-pin-label"
                  >
                    {t("deyeWritePinLabel")}
                  </label>
                  <input
                    id="pf-write-pin-input"
                    type="password"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    className="pf-modal-pin-input"
                    value={writePinValue}
                    onChange={(e) => setWritePinValue(e.target.value)}
                    aria-label={t("deyeWritePinLabel")}
                  />
                </div>
                {writePinError ? (
                  <p className="pf-modal-pin-error" role="alert">
                    {writePinError}
                  </p>
                ) : null}
                <div className="pf-modal-actions">
                  <button
                    type="button"
                    className="pf-modal-btn pf-modal-btn--secondary"
                    onClick={cancelWritePinGate}
                  >
                    {t("dischargeConfirmCancel")}
                  </button>
                  <button
                    type="button"
                    className="pf-modal-btn pf-modal-btn--primary"
                    onClick={() => void submitWritePinGate()}
                  >
                    {t("deyeWritePinConfirm")}
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          {dischargeFeedbackText ? (
            <div
              className="pf-modal-backdrop pf-modal-backdrop--feedback"
              role="presentation"
              onClick={closeDischargeFeedback}
            >
              <div
                className={`pf-modal pf-modal--toolbar-feedback${
                  toolbarFeedbackError
                    ? " pf-modal--toolbar-feedback-error"
                    : ""
                }`}
                role="alertdialog"
                aria-modal="true"
                aria-labelledby="pf-toolbar-feedback-title"
                onClick={(e) => e.stopPropagation()}
              >
                <p
                  id="pf-toolbar-feedback-title"
                  className={`pf-modal-message pf-modal-message--multiline pf-toolbar-feedback-message${
                    toolbarFeedbackError ? " pf-modal-message--error" : ""
                  }`}
                >
                  {dischargeFeedbackText}
                </p>
                <div className="pf-modal-actions pf-toolbar-feedback-actions">
                  <button
                    type="button"
                    className="pf-modal-btn pf-modal-btn--primary"
                    onClick={closeDischargeFeedback}
                  >
                    {t("deyeCommandResultClose")}
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          {deyeCommandModal ? (
            <div
              className="pf-modal-backdrop"
              role="presentation"
              onClick={
                deyeCommandModal.phase === "result"
                  ? closeDeyeCommandModal
                  : undefined
              }
            >
              <div
                className={`pf-modal pf-modal--deye-command${
                  deyeCommandModal.cloudOutput ? " pf-modal--ubetter-cloud" : ""
                }`}
                role="dialog"
                aria-modal="true"
                aria-busy={
                  deyeCommandModal.phase === "loading" ? "true" : "false"
                }
                aria-labelledby={
                  deyeCommandModal.phase === "loading"
                    ? "pf-deye-command-loading-title"
                    : "pf-deye-command-result-title"
                }
                onClick={(e) => e.stopPropagation()}
              >
                {deyeCommandModal.phase === "loading" ? (
                  <>
                    <div className="pf-modal-loading" aria-live="polite">
                      <img
                        className="pf-modal-loader-logo"
                        src={VYRII_EMS_LOGO_SRC}
                        alt=""
                        width={38}
                        height={38}
                        decoding="async"
                      />
                      <p
                        id="pf-deye-command-loading-title"
                        className="pf-modal-message"
                      >
                        {deyeCommandModal.provider === "ubetter"
                          ? t("ubetterCommandWaiting")
                          : t("deyeCommandWaiting")}
                      </p>
                    </div>
                  </>
                ) : (
                  <>
                    <p
                      id="pf-deye-command-result-title"
                      className={`pf-modal-message pf-modal-message--multiline${
                        deyeCommandModal.ok ? "" : " pf-modal-message--error"
                      }`}
                    >
                      {deyeCommandModal.message}
                    </p>
                    {deyeCommandModal.cloudOutput ? (
                      <pre
                        className="pf-modal-cloud-output"
                        aria-label="Ubetter cloud response"
                      >
                        {deyeCommandModal.cloudOutput}
                      </pre>
                    ) : null}
                    <div className="pf-modal-actions">
                      {commandResultCopyText(deyeCommandModal) ? (
                        <button
                          type="button"
                          className="pf-modal-btn pf-modal-btn--secondary"
                          onClick={() => void copyCommandResult()}
                        >
                          {commandResultCopied
                            ? t("ubetterCommandResultCopied")
                            : t("ubetterCommandResultCopy")}
                        </button>
                      ) : null}
                      <button
                        type="button"
                        className="pf-modal-btn pf-modal-btn--primary"
                        onClick={closeDeyeCommandModal}
                      >
                        {t("deyeCommandResultClose")}
                      </button>
                    </div>
                  </>
                )}
              </div>
            </div>
          ) : null}
        </div>
        <DeyeInverterMessengerModal
          open={deyeMessengerOpen}
          onClose={closeDeyeMessenger}
          t={t}
        />
        <PeakExportHourlyChartModal
          open={exportHourlyChartOpen}
          onClose={() => setExportHourlyChartOpen(false)}
          fetchUrl={peakHourlyChartFetchUrl}
          chartKind={peakHourlyChartKind}
          hourlyScope={exportHourlyScope}
          exportRevenueUah={
            landingExportMetricOffers.arbitrage &&
            landingExportMetric === LANDING_EXPORT_METRIC.ARBITRAGE
          }
          t={t}
        />
        <MonthlyExportChartModal
          open={monthlyExportChartOpen}
          onClose={() => setMonthlyExportChartOpen(false)}
          fetchUrl={monthlyExportChartFetchUrl}
          bcp47={bcp47}
          t={t}
          isDark={isDark}
        />
        <MonthlyRetailTariffChartModal
          open={monthlyRatesChartOpen}
          onClose={() => setMonthlyRatesChartOpen(false)}
          fetchUrl={monthlyRatesChartFetchUrl}
          bcp47={bcp47}
          t={t}
          isDark={isDark}
        />
        <GridBalancingChartModal
          open={gridBalancingChartOpen}
          onClose={() => setGridBalancingChartOpen(false)}
          fetchUrl={gridBalancingChartFetchUrl}
          bcp47={bcp47}
          t={t}
          isDark={isDark}
        />
      </div>
    </KwhCalibrationProvider>
  );
}

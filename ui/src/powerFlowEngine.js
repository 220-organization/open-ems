/** Simulation + geometry for Power flow (no React). */

export const FLOW_DOT_MOTION_DUR = "2.2s";
export const LINE_EDGE_INSET = 44;

export const UA_GREEN_WIND_URL = "https://uagreen.co/";
/** Illustrative LCOE shown on the wind-emulation node, UAH per kWh. */
export const WIND_EMULATION_LCOE_UAH_PER_KWH = 2.58;
export const WIND_EMULATION_MIN_KW = 2;
export const WIND_EMULATION_MAX_KW = 7.5;

/**
 * Landing wind power, watts. Stays inside 2–7.5 kW and drifts slowly
 * so the node does not sit on one frozen figure.
 */
export function emulatedWindPowerW(nowMs = Date.now()) {
  const t = Number(nowMs) / 1000;
  if (!Number.isFinite(t)) return WIND_EMULATION_MIN_KW * 1000;
  const wave = 0.5 + 0.34 * Math.sin(t / 53) + 0.16 * Math.sin(t / 17);
  const unit = Math.min(1, Math.max(0, wave));
  const kw =
    WIND_EMULATION_MIN_KW +
    unit * (WIND_EMULATION_MAX_KW - WIND_EMULATION_MIN_KW);
  return Math.round(kw * 100) * 10;
}
export const SITE_220KM_HOME = "https://220-km.com/";
/** Deep link to start flow for a selected charging station (query `station` = port number). */
export const EV_START_URL = "https://220-km.com/start";
/** Deep link to start flow for all ports on one device (query `ports` = comma-separated numbers). */
export const EV_START_MANY_URL = "https://220-km.com/startMany";

/** Station numbers to poll for aggregate EV node power (all inverter-bound ports, else selected port). */
export function evStationPowerPortsToPoll({ stationFilter, boundPortNumbers }) {
  const bound = (boundPortNumbers ?? []).map(String).filter(Boolean);
  if (bound.length > 0) return bound;
  const sn = String(stationFilter ?? "").trim();
  return sn ? [sn] : [];
}

/**
 * Plant hub Kirchhoff: solar + grid + battery = load + EV.
 * Load is site consumption excluding EV when EV is already inside the hub,
 * otherwise the hub itself (EV ports outside the ESS meters).
 * Grid is the residual so the displayed nodes close.
 */
export function plantKirchhoffBalance({
  solarW,
  batteryW,
  gridMeasuredW,
  evW,
} = {}) {
  const solar = Number.isFinite(Number(solarW))
    ? Math.max(0, Number(solarW))
    : 0;
  const battery = Number.isFinite(Number(batteryW)) ? Number(batteryW) : 0;
  const gridMeasured = Number.isFinite(Number(gridMeasuredW))
    ? Number(gridMeasuredW)
    : 0;
  const ev = Number.isFinite(Number(evW)) ? Math.max(0, Number(evW)) : 0;
  const hub = Math.max(0, solar + gridMeasured + battery);
  const loadW = ev > hub ? hub : Math.max(0, hub - ev);
  const gridW = loadW + ev - solar - battery;
  return { loadW, gridW, hubW: hub, evW: ev };
}

/** Sum live charging power (W) from charging-ports rows for bound EV port numbers. */
export function sumBoundEvPortsPowerW(boundPortNumbers, chargingPortItems) {
  if (!Array.isArray(boundPortNumbers) || boundPortNumbers.length === 0)
    return null;
  const byNumber = new Map(
    (chargingPortItems ?? []).map((row) => [String(row?.number), row]),
  );
  let sum = 0;
  let any = false;
  for (const num of boundPortNumbers) {
    const pw = Number(byNumber.get(String(num))?.powerWt);
    if (Number.isFinite(pw) && pw > 0) {
      sum += pw;
      any = true;
    }
  }
  return any ? sum : 0;
}

/** 220-km charging page URL for a selected port or a multi-port site binding. */
export function evStationOpenUrl({ station, boundPorts }) {
  const ports = (boundPorts ?? []).map(String).filter(Boolean);
  if (ports.length > 1) {
    return `${EV_START_MANY_URL}?ports=${ports.join(",")}`;
  }
  const sn = String(station ?? ports[0] ?? "").trim();
  if (!sn) return SITE_220KM_HOME;
  return `${EV_START_URL}?station=${encodeURIComponent(sn)}`;
}

const KYIV_PV_START_HOUR = [8, 7.5, 7, 6, 5.5, 5, 5, 5.5, 6, 6.5, 7.5, 8];
const KYIV_PV_END_HOUR = [
  16, 17, 18.5, 19.5, 20.5, 21.5, 21, 20, 18.5, 17, 16, 15.5,
];

export function getKyivWallClock(date) {
  const dtf = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Europe/Kiev",
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
    second: "numeric",
    hour12: false,
  });
  const parts = dtf.formatToParts(date);
  const map = {};
  for (const p of parts) {
    if (p.type !== "literal") map[p.type] = p.value;
  }
  const month = Number(map.month) - 1;
  const hour = Number(map.hour);
  const minute = Number(map.minute);
  const second = Number(map.second);
  const hourFloat = hour + minute / 60 + second / 3600;
  return { month, hour, hourFloat };
}

export function isKyivPvHours(month, hourFloat) {
  const start = KYIV_PV_START_HOUR[month] ?? 7;
  const end = KYIV_PV_END_HOUR[month] ?? 18;
  return hourFloat >= start && hourFloat < end;
}

export function formatPower(watts, t, bcp47) {
  if (watts == null || !Number.isFinite(watts)) return "—";
  const nf = new Intl.NumberFormat(bcp47, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  if (watts >= 1_000_000)
    return `${nf.format(watts / 1_000_000)}\u00a0${t("unitMW")}`;
  return `${nf.format(watts / 1000)}\u00a0${t("unitKW")}`;
}

/**
 * Relative age of inverter telemetry for the label above the graph refresh button.
 * ``collectionTimeSec`` is Unix seconds (Deye ``collectionTime``).
 */
export function formatInverterUpdatedAgo(collectionTimeSec, nowMs, t) {
  const ct = Number(collectionTimeSec);
  const now = Number(nowMs);
  if (!Number.isFinite(ct) || ct <= 0 || !Number.isFinite(now)) return "";
  const ageSec = Math.max(0, Math.floor(now / 1000 - ct));
  if (ageSec < 60) {
    return ageSec === 1
      ? t("inverterUpdatedSec", { n: ageSec })
      : t("inverterUpdatedSecs", { n: ageSec });
  }
  const ageMin = Math.floor(ageSec / 60);
  if (ageMin < 60) {
    return ageMin === 1
      ? t("inverterUpdatedMin", { n: ageMin })
      : t("inverterUpdatedMins", { n: ageMin });
  }
  const ageHour = Math.floor(ageMin / 60);
  if (ageHour < 24) {
    return ageHour === 1
      ? t("inverterUpdatedHour", { n: ageHour })
      : t("inverterUpdatedHours", { n: ageHour });
  }
  const ageDay = Math.floor(ageHour / 24);
  return ageDay === 1
    ? t("inverterUpdatedDay", { n: ageDay })
    : t("inverterUpdatedDays", { n: ageDay });
}

/**
 * Compact age for an offline inverter: minutes, hours, or days (seconds only under one minute).
 * Returns "" when collectionTime is missing.
 */
export function formatInverterOfflineAge(collectionTimeSec, nowMs, t) {
  const ct = Number(collectionTimeSec);
  const now = Number(nowMs);
  if (!Number.isFinite(ct) || ct <= 0 || !Number.isFinite(now)) return "";
  const ageSec = Math.max(0, Math.floor(now / 1000 - ct));
  if (ageSec < 60) {
    const n = Math.max(1, ageSec);
    return n === 1
      ? t("inverterOfflineSec", { n })
      : t("inverterOfflineSecs", { n });
  }
  const ageMin = Math.floor(ageSec / 60);
  if (ageMin < 60) {
    return ageMin === 1
      ? t("inverterOfflineMin", { n: ageMin })
      : t("inverterOfflineMins", { n: ageMin });
  }
  const ageHour = Math.floor(ageMin / 60);
  if (ageHour < 24) {
    return ageHour === 1
      ? t("inverterOfflineHour", { n: ageHour })
      : t("inverterOfflineHours", { n: ageHour });
  }
  const ageDay = Math.floor(ageHour / 24);
  return ageDay === 1
    ? t("inverterOfflineDay", { n: ageDay })
    : t("inverterOfflineDays", { n: ageDay });
}

/** "не в мережі 23 год" — status plus compact age when the sample time is known. */
export function formatInverterOfflineLabel(collectionTimeSec, nowMs, t) {
  const status = t("inverterOffline");
  const age = formatInverterOfflineAge(collectionTimeSec, nowMs, t);
  return age ? `${status} ${age}` : status;
}

/** Newest collectionTime and online flag across a Deye cluster (online if any member is online). */
export function pickClusterLiveStatus(rows) {
  const times = [];
  const onlineFlags = [];
  for (const row of rows || []) {
    const ct = Number(row?.collectionTime);
    if (Number.isFinite(ct) && ct > 0) times.push(ct);
    if (row?.online === true || row?.online === false)
      onlineFlags.push(row.online);
  }
  return {
    collectionTime: times.length ? Math.max(...times) : null,
    online: onlineFlags.length === 0 ? null : onlineFlags.some(Boolean),
  };
}

function _sumEssPowerField(rows, key, floorZero) {
  let has = false;
  let sum = 0;
  for (const row of rows) {
    const v = row?.[key];
    if (v != null && Number.isFinite(Number(v))) {
      has = true;
      sum += Number(v);
    }
  }
  if (!has) return null;
  return floorZero ? Math.max(0, sum) : sum;
}

/**
 * Combine /api/deye/ess-power rows for one plant.
 * Station-fallback rows (same plant total on every serial) count once.
 * Identical power tuples count once, unless ``keepDistinctPower`` (PCS cluster:
 * each converter is its own watts, even when two readings match).
 */
export function aggregateDeyeClusterPower(
  rows,
  { keepDistinctPower = false } = {},
) {
  const uniqRows = [];
  const seenStationFallback = new Set();
  const seenTuple = new Set();
  for (const row of rows || []) {
    const stId = row?.stationId == null ? "" : String(row.stationId).trim();
    if (row?.stationFallback === true && stId) {
      if (seenStationFallback.has(stId)) continue;
      seenStationFallback.add(stId);
      uniqRows.push(row);
      continue;
    }
    if (!keepDistinctPower) {
      const tupleKey = [
        row?.batteryPowerW ?? "n",
        row?.loadPowerW ?? "n",
        row?.pvPowerW ?? "n",
        row?.gridPowerW ?? "n",
        row?.gridFrequencyHz ?? "n",
      ].join("|");
      if (seenTuple.has(tupleKey)) continue;
      seenTuple.add(tupleKey);
    }
    uniqRows.push(row);
  }
  if (uniqRows.length === 0) return null;
  return {
    rows: uniqRows,
    batteryPowerW: _sumEssPowerField(uniqRows, "batteryPowerW", false),
    loadPowerW: _sumEssPowerField(uniqRows, "loadPowerW", true),
    pvPowerW: _sumEssPowerField(uniqRows, "pvPowerW", true),
    gridPowerW: _sumEssPowerField(uniqRows, "gridPowerW", false),
  };
}

/** Same scaling as formatPower but digits only (no MW/kW suffix) — compact header / EV hints. */
export function formatPowerValueOnly(watts, bcp47) {
  if (watts == null || !Number.isFinite(watts)) return "—";
  const nf = new Intl.NumberFormat(bcp47, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  if (watts >= 1_000_000) return nf.format(watts / 1_000_000);
  return nf.format(watts / 1000);
}

/** Integer kW from watts (no decimals) — EV port dropdown labels. */
export function formatPowerKwInteger(watts) {
  if (watts == null || !Number.isFinite(watts)) return null;
  return Math.round(watts / 1000);
}

export function formatUsdt(value, bcp47) {
  if (value == null || !Number.isFinite(value)) return null;
  const nf = new Intl.NumberFormat(bcp47, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return `+${nf.format(Math.max(0, value))}`;
}

export function lineEndInset(x1, y1, x2, y2, inset) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const len = Math.hypot(dx, dy) || 1;
  const clamped = Math.min(inset, len * 0.42);
  const ux = dx / len;
  const uy = dy / len;
  return { x: x2 - ux * clamped, y: y2 - uy * clamped };
}

export function lineCenteredBetween(
  nodeX,
  nodeY,
  hubX,
  hubY,
  inset = LINE_EDGE_INSET,
) {
  const dx = hubX - nodeX;
  const dy = hubY - nodeY;
  const len = Math.hypot(dx, dy) || 1;
  const ux = dx / len;
  const uy = dy / len;
  const midX = (nodeX + hubX) / 2;
  const midY = (nodeY + hubY) / 2;
  const halfLen = Math.min(inset, len * 0.45) / 2;
  return {
    start: { x: midX - ux * halfLen, y: midY - uy * halfLen },
    end: { x: midX + ux * halfLen, y: midY + uy * halfLen },
  };
}

export function flowMotionPath(x1, y1, x2, y2) {
  const { x, y } = lineEndInset(x1, y1, x2, y2, 0);
  return `M ${x1} ${y1} L ${x} ${y}`;
}

/**
 * Distance from graph edge to outer node center (px). Wider on narrow containers so
 * tiles stay inside the square; must match CSS --pf-graph-anchor-pct on .pf-graph.
 * On wide desktop tiles (~140px) need a larger inset so half-width does not spill past the graph.
 */
export function edgeInsetPx(containerW, options = {}) {
  const { kiosk = false } = options;
  const w = Math.max(containerW, 1);
  if (w >= 560) {
    const base = Math.min(90, Math.max(48, Math.round(0.074 * w + 19)));
    if (kiosk) {
      const narrow = w < 860;
      const mult = narrow ? 0.15 : 0.128;
      const cap = narrow ? 188 : 172;
      return Math.min(cap, Math.max(base, Math.round(mult * w + 28)));
    }
    return base;
  }
  const t = Math.max(0, Math.min(1, (560 - w) / 220));
  const base = 34 + t * 44;
  if (kiosk) {
    return Math.min(120, base + 18);
  }
  return base;
}

export function computeWideGeometry(containerW, options = {}) {
  const w = Math.max(containerW, 1);
  const insetPx = edgeInsetPx(w, options);
  const toVB = (px) => (400 * px) / w;
  const cx = 200;
  const cy = 200;
  const nwWide = toVB(insetPx);

  const solar = { x: nwWide, y: nwWide };
  const grid = { x: nwWide, y: cy };
  const load = { x: nwWide, y: 400 - nwWide };
  const ess = { x: 400 - nwWide, y: nwWide };
  const miner = { x: 400 - nwWide, y: cy };
  const consumption = { x: 400 - nwWide, y: 400 - nwWide };

  const solarLine = lineCenteredBetween(solar.x, solar.y, cx, cy);
  const gridLineRaw = lineCenteredBetween(grid.x, grid.y, cx, cy);
  const gridLineSellingRaw = lineCenteredBetween(cx, cy, grid.x, grid.y);
  const gridLine = {
    start: { x: gridLineRaw.start.x, y: cy },
    end: { x: gridLineRaw.end.x, y: cy },
  };
  const gridLineSelling = {
    start: { x: gridLineSellingRaw.start.x, y: cy },
    end: { x: gridLineSellingRaw.end.x, y: cy },
  };
  const loadLine = lineCenteredBetween(cx, cy, load.x, load.y);
  const essLine = lineCenteredBetween(ess.x, ess.y, cx, cy);
  const essLineCharging = lineCenteredBetween(cx, cy, ess.x, ess.y);
  const minerLine = lineCenteredBetween(miner.x, miner.y, cx, cy);
  const consumptionLine = lineCenteredBetween(
    cx,
    cy,
    consumption.x,
    consumption.y,
  );

  return {
    solarLine,
    gridLine,
    gridLineSelling,
    loadLine,
    essLine,
    essLineCharging,
    minerLine,
    consumptionLine,
  };
}

export function computeSimulatedSources(consumptionMw, liveMinerW) {
  const now = new Date();
  const { month, hour, hourFloat } = getKyivWallClock(now);
  const consumptionW =
    consumptionMw != null && Number.isFinite(consumptionMw)
      ? consumptionMw * 1e6
      : 0;
  const useLiveMiner =
    liveMinerW != null && Number.isFinite(liveMinerW) && liveMinerW >= 0
      ? liveMinerW
      : null;

  const isPvHours = isKyivPvHours(month, hourFloat);
  const essDischarging = hour >= 18 && hour <= 21;

  let solarW = 0;
  let essW = 0;
  let gridW = 0;
  let minerW = 0;

  const MAX_ESS_POWER_W = 100000;
  const MAX_SOLAR_POWER_W = 20000;
  const MIN_SOLAR_TO_ESS_PCT = 0.07;
  const MIN_SOLAR_TO_MINER_PCT = 0.04;
  const NIGHT_GRID_TO_ESS_W = 200000;
  const MIN_GRID_TO_EV_PCT = 0.3;

  const nightGridCharge = hour >= 1 && hour < 3;

  if (nightGridCharge) {
    essW = -NIGHT_GRID_TO_ESS_W;
    gridW = NIGHT_GRID_TO_ESS_W + Math.max(0, consumptionW);
  } else if (consumptionW > 0 || isPvHours) {
    if (isPvHours) {
      const solarPeak = Math.min(
        (consumptionW || 50000) * 1.3,
        MAX_SOLAR_POWER_W,
      );
      const h = hourFloat;
      const noon = 13;
      const spread = 5;
      solarW = Math.min(
        MAX_SOLAR_POWER_W,
        Math.max(0, solarPeak * Math.exp(-(((h - noon) / spread) ** 2))),
      );
      minerW = solarW * MIN_SOLAR_TO_MINER_PCT;
    }
    if (useLiveMiner != null) minerW = useLiveMiner;

    const solarAfterMiner = solarW - minerW;

    if (consumptionW > 0) {
      if (essDischarging) {
        const essSupply = Math.min(consumptionW * 0.3, MAX_ESS_POWER_W);
        essW = essSupply;
        gridW = Math.max(0, consumptionW - solarAfterMiner - essSupply);
      } else if (isPvHours && solarW > 0) {
        const minEssCharge = Math.min(
          solarW * MIN_SOLAR_TO_ESS_PCT,
          MAX_ESS_POWER_W,
        );
        const solarForEvAndEss = solarAfterMiner - minEssCharge;

        if (solarForEvAndEss >= consumptionW) {
          const excess = solarForEvAndEss - consumptionW;
          const additionalToEss = Math.min(
            excess,
            MAX_ESS_POWER_W - minEssCharge,
          );
          essW = -(minEssCharge + additionalToEss);
          gridW = -Math.max(0, excess - additionalToEss);
        } else {
          essW = -minEssCharge;
          gridW = consumptionW - solarForEvAndEss;
        }
      } else {
        gridW = consumptionW - solarAfterMiner;
      }
    }

    if (consumptionW > 0) {
      const minGridToEvW = consumptionW * MIN_GRID_TO_EV_PCT;
      if (gridW < minGridToEvW) {
        const diff = minGridToEvW - gridW;
        gridW = minGridToEvW;
        solarW = Math.max(0, solarW - diff);
        if (useLiveMiner == null) minerW = solarW * MIN_SOLAR_TO_MINER_PCT;
      }
    }
  }

  if (useLiveMiner != null) minerW = useLiveMiner;

  return {
    solarW,
    gridW,
    essW,
    minerW,
    essCharging: essW < 0,
    essDischarging: essW > 0,
    consumptionW,
  };
}

/**
 * Plant SoC from /api/deye/ess-power rows. Do not sum — the cluster-mean inverter SoC is the
 * same on every serial. If values differ, average the finite readings.
 */
export function pickClusterSocPercent(rows) {
  const socs = [];
  for (const row of rows || []) {
    const v = row?.socPercent;
    if (v != null && Number.isFinite(Number(v))) socs.push(Number(v));
  }
  if (socs.length === 0) return null;
  const first = socs[0];
  if (socs.every((s) => Math.abs(s - first) < 0.05)) return first;
  return socs.reduce((a, b) => a + b, 0) / socs.length;
}

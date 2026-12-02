/** Brand pink used on the 220 EMS mark. Command dots on the DAM x-axis. */
export const COMMAND_DOT_COLOR = "#fc019b";

const KYIV_TZ = "Europe/Kyiv";

/**
 * Kyiv wall clock for a unix-second timestamp.
 * Chart x is the clock hour as a fraction: 07:23:11 → 7.386…, and hour 9 sits on the "09:00" tick.
 */
export function kyivClockFromUnix(unixSeconds) {
  const n = Number(unixSeconds);
  if (!Number.isFinite(n) || n <= 0) return null;
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: KYIV_TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(n * 1000));
  const pick = (type) => parts.find((part) => part.type === type)?.value;
  const year = pick("year");
  const month = pick("month");
  const day = pick("day");
  let hour = Number(pick("hour"));
  const minute = Number(pick("minute"));
  const second = Number(pick("second"));
  if (
    !year ||
    !month ||
    !day ||
    !Number.isFinite(hour) ||
    !Number.isFinite(minute) ||
    !Number.isFinite(second)
  ) {
    return null;
  }
  if (hour === 24) hour = 0;
  const pad = (value) => String(value).padStart(2, "0");
  return {
    iso: `${year}-${month}-${day}`,
    xHour: hour + minute / 60 + second / 3600,
    clock: `${pad(hour)}:${pad(minute)}:${pad(second)}`,
  };
}

function parseDetail(detail) {
  if (detail && typeof detail === "object") return detail;
  if (typeof detail !== "string" || !detail.trim()) return null;
  try {
    const parsed = JSON.parse(detail);
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

function strategySlots(strategy) {
  if (!strategy || typeof strategy !== "object") return [];
  return Array.isArray(strategy.slots)
    ? strategy.slots.filter((slot) => slot && typeof slot === "object")
    : [];
}

/** Prefer the schedule that was sent. Fall back to the schedule read back after the write. */
function strategyForMarker(detail) {
  const parsed = parseDetail(detail);
  if (!parsed) return null;
  const command = parsed.command?.strategy;
  const verified = parsed.verified?.strategy;
  if (strategySlots(command).length) return command;
  if (strategySlots(verified).length) return verified;
  return command || verified || null;
}

function formatSlot(slot, labels) {
  const mode = Number(slot.mode);
  const label =
    mode === 1
      ? labels.charge
      : mode === 2
        ? labels.discharge
        : labels.idle;
  const power = Number(slot.power);
  const powerText =
    Number.isFinite(power) && power > 0 ? ` ${power} ${labels.unit}` : "";
  return `${slot.startTime || "?"}–${slot.endTime || "?"} ${label}${powerText}`;
}

/**
 * Hover text for one stored command.
 * Ubetter slots match the strategy row: "Розклад: 07:23:11–09:49:00 Заряд 100 кВт · …".
 * Other commands use their stored title.
 */
export function formatCommandMarkerText(item, labels) {
  const slots = strategySlots(strategyForMarker(item?.detail));
  if (slots.length) {
    return `${labels.schedule}: ${slots.map((slot) => formatSlot(slot, labels)).join(" · ")}`;
  }
  const title = String(item?.title || item?.name || "").trim();
  return title || "";
}

/** Commands whose Kyiv calendar day is `tradeDayIso`, placed on the DAM hour axis. */
export function commandMarkersForTradeDay(items, tradeDayIso, labels) {
  if (!Array.isArray(items) || !tradeDayIso) return [];
  const markers = [];
  items.forEach((item, index) => {
    if (item?.kind !== "command") return;
    const when = kyivClockFromUnix(item.startTime);
    if (!when || when.iso !== tradeDayIso) return;
    const text = formatCommandMarkerText(item, labels);
    if (!text) return;
    markers.push({
      id: String(item.id || `${item.startTime}-${index}`),
      xHour: when.xHour,
      clock: when.clock,
      text,
    });
  });
  return markers;
}

/**
 * Remove " pin<digits>" tokens from Deye plant/device names for UI (any position, not only trailing).
 * Server-side PIN verification still uses the raw name from Deye; this is display-only.
 */
const PIN_TOKEN_RE = /\bpin\d{1,12}\b/gi;

export function stripInverterPinForDisplay(text) {
  const s = String(text ?? '').trim();
  if (!s) return s;
  return s
    .replace(PIN_TOKEN_RE, ' ')
    .replace(/\s{2,}/g, ' ')
    .trim();
}

/** Last ``pin<digits>`` token in the label (for write PIN when not yet cached). */
export function extractInverterPinFromLabel(text) {
  const s = String(text ?? '').trim();
  if (!s) return '';
  const re = /\bpin(\d{1,12})\b/gi;
  let last = '';
  let m;
  while ((m = re.exec(s)) !== null) {
    last = m[1];
  }
  return last;
}

/** Match ``evport<station>`` in plant/device names (same as backend EV port binding). */
const EVPORT_RE = /evport\s*(\d+)/gi;
/** Optional CSV list: ``evports634,635`` */
const EVPORTS_CSV_RE = /evports\s*([\d,\s]+)/i;

/** Deye device SN → EV port numbers when the cloud label has no ``evport`` token yet. */
const DEVICE_EV_PORTS = Object.freeze({
  '2503291038': ['634', '635'],
  // BESS 500 Solar City (representative + the other PCS on station 61942715).
  // https://220-km.com/startMany?ports=683,684
  '2509280309': ['683', '684'],
  '2510100262': ['683', '684'],
  '2512011265': ['683', '684'],
  '2604071809': ['683', '684'],
});

/** Station number from label, e.g. ``"738"``, or null if no ``evport`` token. */
export function parseEvPortStationNumber(text) {
  const nums = parseEvPortStationNumbers(text);
  return nums.length > 0 ? nums[0] : null;
}

/** All EV port station numbers from label tokens and optional device SN map. */
export function parseEvPortStationNumbers(text) {
  const s = String(text ?? '').trim();
  if (!s) return [];
  const numbers = new Set();
  const csv = EVPORTS_CSV_RE.exec(s);
  if (csv) {
    for (const part of csv[1].split(/[,\s]+/)) {
      const n = part.trim();
      if (n) numbers.add(n);
    }
  }
  let m;
  const re = new RegExp(EVPORT_RE.source, EVPORT_RE.flags);
  while ((m = re.exec(s)) !== null) {
    const n = String(m[1] || '').trim();
    if (n) numbers.add(n);
  }
  return [...numbers].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
}

/** Label ``evport`` / ``evports`` tokens, else per-device map (e.g. Ярмаркова 11-З). */
export function evPortStationNumbersForInverter(deviceSn, label, clusterSns) {
  const fromLabel = parseEvPortStationNumbers(label);
  if (fromLabel.length > 0) return fromLabel;
  const candidates = [deviceSn, ...(Array.isArray(clusterSns) ? clusterSns : [])];
  for (const raw of candidates) {
    const mapped = DEVICE_EV_PORTS[String(raw ?? '').trim()];
    if (mapped) return [...mapped];
  }
  return [];
}

/** Case-insensitive, numeric-aware label order for the source menu (uk locale). */
export function compareSourceLabels(a, b) {
  return String(a || '').localeCompare(String(b || ''), 'uk', {
    numeric: true,
    sensitivity: 'base',
  });
}

function sourceCreatedAt(row) {
  const n = Number(row?.createdAt);
  return Number.isFinite(n) && n > 0 ? n : null;
}

/**
 * Up to ``newestCount`` dated plants first (newest at the top), then the rest A–Z.
 * Undated plants stay in the alphabetical block. Each plant appears once.
 */
export function newestThenAlphabetical(rows, newestCount = 3) {
  const list = Array.isArray(rows) ? [...rows] : [];
  const dated = list
    .filter((row) => sourceCreatedAt(row) != null)
    .sort((a, b) => {
      const byTime = sourceCreatedAt(b) - sourceCreatedAt(a);
      if (byTime !== 0) return byTime;
      return compareSourceLabels(a?.shortLabel, b?.shortLabel);
    });
  const top = dated.slice(0, Math.max(0, Number(newestCount) || 0));
  const topKeys = new Set(top.map((row) => row));
  const rest = list
    .filter((row) => !topKeys.has(row))
    .sort((a, b) => compareSourceLabels(a?.shortLabel, b?.shortLabel));
  return [...top, ...rest];
}

/** Case-insensitive substring match for the source menu search box. */
export function sourceMenuTextMatches(text, query) {
  const q = String(query || '').trim().toLowerCase();
  if (!q) return true;
  return String(text || '').toLowerCase().includes(q);
}

/** Short label for inverter <select>: first segment of "Plant — Device", PIN-free. */
export function inverterSelectShortLabel(rawLabel, deviceSnFallback) {
  const raw = String(rawLabel || '').trim();
  if (!raw) return String(deviceSnFallback || '').trim();
  const parts = raw.split(' — ').map(p => stripInverterPinForDisplay(p.trim()));
  const first = parts.find(Boolean);
  return first || stripInverterPinForDisplay(raw) || String(deviceSnFallback || '').trim();
}

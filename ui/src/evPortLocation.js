/** Group EV ports by street address / location for aggregated dropdowns. */

export function evPortLocationLabel(row, fallback = "—") {
  const loc = String(row?.address || row?.location || "").trim();
  return loc || fallback;
}

export function groupPortsByLocation(ports, fallbackLocation = "—") {
  const groups = new Map();
  for (const row of ports || []) {
    const loc = evPortLocationLabel(row, fallbackLocation);
    const list = groups.get(loc) || [];
    list.push(row);
    groups.set(loc, list);
  }
  const entries = [...groups.entries()];
  entries.sort((a, b) =>
    a[0].localeCompare(b[0], undefined, { sensitivity: "base" }),
  );
  for (const [, list] of entries) {
    list.sort((a, b) =>
      String(a?.number ?? a?.sourceId ?? "").localeCompare(
        String(b?.number ?? b?.sourceId ?? ""),
        undefined,
        { numeric: true },
      ),
    );
  }
  return entries;
}

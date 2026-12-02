import {
  commandMarkersForTradeDay,
  formatCommandMarkerText,
  kyivClockFromUnix,
} from "./commandChartMarkers";

const LABELS = {
  schedule: "Розклад",
  charge: "Заряд",
  discharge: "Розряд",
  idle: "простій",
  unit: "кВт",
};

/** 2026-12-02 07:23:11 Europe/Kyiv (UTC+2) → 05:23:11 UTC. */
const SENT_AT = Date.UTC(2026, 11, 2, 5, 23, 11) / 1000;

function ubetterDetail(slots, { onCommand = true } = {}) {
  const strategy = {
    strategy: 3,
    peakValley: { chargePower: 100, dischargePower: 50 },
    slots,
  };
  return JSON.stringify({
    command: { ok: true, strategy: onCommand ? strategy : { strategy: 3 } },
    verified: { ok: true, strategy },
  });
}

describe("kyivClockFromUnix", () => {
  test("maps a Kyiv timestamp onto the DAM hour axis", () => {
    const when = kyivClockFromUnix(SENT_AT);
    expect(when.iso).toBe("2026-12-02");
    expect(when.clock).toBe("07:23:11");
    expect(when.xHour).toBeCloseTo(7 + 23 / 60 + 11 / 3600, 6);
  });
});

describe("formatCommandMarkerText", () => {
  test("formats every sent slot like the strategy row", () => {
    const text = formatCommandMarkerText(
      {
        kind: "command",
        detail: ubetterDetail([
          {
            startTime: "07:23:11",
            endTime: "09:49:00",
            mode: 1,
            power: 100,
          },
          {
            startTime: "09:49:00",
            endTime: "23:59:00",
            mode: 1,
            power: 110,
          },
        ]),
      },
      LABELS,
    );
    expect(text).toBe(
      "Розклад: 07:23:11–09:49:00 Заряд 100 кВт · 09:49:00–23:59:00 Заряд 110 кВт",
    );
  });

  test("uses the schedule read back when the write omitted slots", () => {
    const text = formatCommandMarkerText(
      {
        kind: "command",
        title: "PUT run-strategy",
        detail: ubetterDetail(
          [
            {
              startTime: "22:00:00",
              endTime: "00:00:00",
              mode: 2,
              power: 80,
            },
          ],
          { onCommand: false },
        ),
      },
      LABELS,
    );
    expect(text).toBe("Розклад: 22:00:00–00:00:00 Розряд 80 кВт");
  });

  test("falls back to the stored title when there is no schedule", () => {
    expect(
      formatCommandMarkerText(
        { kind: "command", title: "Charge now · SoC 81% → 95%", detail: "{}" },
        LABELS,
      ),
    ).toBe("Charge now · SoC 81% → 95%");
  });
});

describe("commandMarkersForTradeDay", () => {
  test("keeps commands from the selected Kyiv day and drops alarms", () => {
    const markers = commandMarkersForTradeDay(
      [
        {
          id: "cmd-1",
          kind: "command",
          startTime: SENT_AT,
          detail: ubetterDetail([
            {
              startTime: "07:23:11",
              endTime: "09:49:00",
              mode: 1,
              power: 100,
            },
          ]),
        },
        {
          id: "alarm-1",
          kind: "alarm",
          startTime: SENT_AT,
          title: "PCS",
        },
        {
          id: "cmd-yesterday",
          kind: "command",
          startTime: SENT_AT - 86400,
          title: "Charge now",
        },
      ],
      "2026-12-02",
      LABELS,
    );
    expect(markers).toHaveLength(1);
    expect(markers[0].id).toBe("cmd-1");
    expect(markers[0].clock).toBe("07:23:11");
    expect(markers[0].text).toBe("Розклад: 07:23:11–09:49:00 Заряд 100 кВт");
  });
});

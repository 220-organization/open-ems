import {
  compareSourceLabels,
  evPortStationNumbersForInverter,
  newestThenAlphabetical,
  sourceMenuTextMatches,
} from "./deyeInverterDisplay";

describe("newestThenAlphabetical", () => {
  it("puts the 3 newest plants first, then the rest A–Z", () => {
    const rows = [
      { shortLabel: "Old", createdAt: 100 },
      { shortLabel: "New", createdAt: 500 },
      { shortLabel: "Mid", createdAt: 300 },
      { shortLabel: "Beta", createdAt: 200 },
      { shortLabel: "Alpha", createdAt: 400 },
    ];
    expect(newestThenAlphabetical(rows).map((r) => r.shortLabel)).toEqual([
      "New",
      "Alpha",
      "Mid",
      "Beta",
      "Old",
    ]);
  });

  it("places undated plants by name after the newest block", () => {
    const rows = [
      { shortLabel: "Zebra", createdAt: null },
      { shortLabel: "New", createdAt: 30 },
      { shortLabel: "Alpha", createdAt: null },
      { shortLabel: "Mid", createdAt: 20 },
      { shortLabel: "Old", createdAt: 10 },
    ];
    expect(newestThenAlphabetical(rows).map((r) => r.shortLabel)).toEqual([
      "New",
      "Mid",
      "Old",
      "Alpha",
      "Zebra",
    ]);
  });

  it("puts fewer than 3 dated plants on top when that is all there is", () => {
    const rows = [
      { shortLabel: "Zebra", createdAt: null },
      { shortLabel: "Only", createdAt: 10 },
      { shortLabel: "Alpha", createdAt: null },
    ];
    expect(newestThenAlphabetical(rows).map((r) => r.shortLabel)).toEqual([
      "Only",
      "Alpha",
      "Zebra",
    ]);
  });

  it("sorts Cyrillic and Latin names with numeric order", () => {
    expect(compareSourceLabels("Цех 2", "Цех 10")).toBeLessThan(0);
    expect(compareSourceLabels("Alpha", "Zebra")).toBeLessThan(0);
    const rows = [
      { shortLabel: "Цех 10", createdAt: null },
      { shortLabel: "Цех 2", createdAt: null },
      { shortLabel: "As2", createdAt: null },
    ];
    // uk localeCompare puts Cyrillic before Latin; numeric keeps 2 before 10.
    expect(newestThenAlphabetical(rows).map((r) => r.shortLabel)).toEqual([
      "Цех 2",
      "Цех 10",
      "As2",
    ]);
  });
});

describe("evPortStationNumbersForInverter", () => {
  it("binds BESS 500 Solar City to startMany ports 683 and 684", () => {
    expect(
      evPortStationNumbersForInverter(
        "2509280309",
        "BESS 500 Solar City — 2509280309",
      ),
    ).toEqual(["683", "684"]);
    expect(
      evPortStationNumbersForInverter(
        "2512011265",
        "BESS 500 Solar City — 2512011265",
        ["2509280309", "2512011265"],
      ),
    ).toEqual(["683", "684"]);
  });
});

describe("sourceMenuTextMatches", () => {
  it("matches a case-insensitive substring", () => {
    expect(sourceMenuTextMatches("BESS 500 Solar City · 37%", "bess")).toBe(
      true,
    );
    expect(sourceMenuTextMatches("BESS 500 Solar City", "odesa")).toBe(false);
    expect(sourceMenuTextMatches("anything", "  ")).toBe(true);
  });
});

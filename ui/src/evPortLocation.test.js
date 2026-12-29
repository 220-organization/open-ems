import { evPortLocationLabel, groupPortsByLocation } from "./evPortLocation";

describe("groupPortsByLocation", () => {
  it("groups ports under the same address and sorts locations", () => {
    const grouped = groupPortsByLocation([
      { number: "12", address: "Kyiv" },
      { number: "3", address: "Lviv" },
      { number: "11", address: "Kyiv" },
    ]);
    expect(grouped.map(([loc]) => loc)).toEqual(["Kyiv", "Lviv"]);
    expect(grouped[0][1].map((r) => r.number)).toEqual(["11", "12"]);
  });

  it("uses the fallback label when address is missing", () => {
    expect(evPortLocationLabel({}, "Unknown")).toBe("Unknown");
    const grouped = groupPortsByLocation([{ number: "1" }], "Unknown");
    expect(grouped).toEqual([["Unknown", [{ number: "1" }]]]);
  });
});

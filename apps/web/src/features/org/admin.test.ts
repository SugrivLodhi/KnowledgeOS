import { describe, expect, it } from "vitest";
import { fillDays } from "./admin";

describe("fillDays", () => {
  it("returns a continuous UTC day series with zeros for missing days", () => {
    const rows = [{ day: "2026-03-02", tokens: 100, requests: 2, cost_usd: 0.01 }];
    const out = fillDays(rows, 3, new Date("2026-03-03T18:00:00Z"));
    expect(out.map((d) => d.day)).toEqual(["2026-03-01", "2026-03-02", "2026-03-03"]);
    expect(out.map((d) => d.tokens)).toEqual([0, 100, 0]);
  });
  it("crosses month boundaries", () => {
    expect(fillDays([], 2, new Date("2026-03-01T00:30:00Z")).map((d) => d.day)).toEqual([
      "2026-02-28",
      "2026-03-01",
    ]);
  });
});

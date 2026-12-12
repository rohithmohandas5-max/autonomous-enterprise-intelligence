import { describe, expect, it } from "vitest";
import { fmtMoney, fmtPct, fmtPts, fmtSignedPct, fmtUnit, num } from "../lib/format";
import { colorFor, OTHER, SERIES } from "../lib/palette";
import { qs, filterParams } from "../api/client";
import { EMPTY_FILTERS } from "../lib/filters";

describe("formatters", () => {
  it("formats money, percentages and missing values", () => {
    expect(fmtMoney(1234567.8)).toBe("$1,234,568");
    expect(fmtMoney(-50)).toBe("-$50");
    expect(fmtMoney(2500000, { compact: true })).toBe("$2.5M");
    expect(fmtMoney(null)).toBe("—");
    expect(fmtPct(0.1234)).toBe("12.3%");
    expect(fmtSignedPct(0.05)).toBe("+5.0%");
    expect(fmtSignedPct(-0.05)).toBe("-5.0%");
    expect(fmtPts(-0.024)).toBe("-2.4 pts");
    expect(fmtUnit(0.5, "percent")).toBe("50.0%");
    expect(fmtUnit("12", "count")).toBe("12");
  });
  it("parses numeric strings and rejects garbage", () => {
    expect(num("3.5")).toBe(3.5);
    expect(num("abc")).toBeNull();
    expect(num(undefined)).toBeNull();
  });
});

describe("palette", () => {
  it("assigns colour by entity, not by rank or filtered position", () => {
    const all = ["Europe", "Asia Pacific", "North America", "Latin America"];
    const c = colorFor("Europe", all);
    expect(colorFor("Europe", [...all].reverse())).toBe(c);
    expect(SERIES).toContain(c);
  });
  it("folds members beyond the palette into Other", () => {
    const many = Array.from({ length: 12 }, (_, i) => `m${String(i).padStart(2, "0")}`);
    expect(colorFor("m11", many)).toBe(OTHER);
  });
});

describe("query strings", () => {
  it("repeats list params and drops empty values", () => {
    const s = qs({ ...filterParams({ ...EMPTY_FILTERS, regions: ["Europe", "Asia Pacific"], startDate: "2025-01-01" }), metric: "net_sales" });
    expect(s).toBe("?start_date=2025-01-01&regions=Europe&regions=Asia+Pacific&metric=net_sales");
    expect(qs({ a: undefined, b: "" })).toBe("");
  });
});

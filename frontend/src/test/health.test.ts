import { describe, expect, it } from "vitest";
import { healthBanner, type Health } from "../components/Layout";

const base: Health = { status: "ok", reasons: [], database: "up", warehouse_ready: true, ai_analyst_configured: false };

describe("health banner", () => {
  it("says nothing when healthy, even without an AI key", () => {
    expect(healthBanner(base, false)).toBeNull();
  });
  it("distinguishes an unreachable database from an unbuilt warehouse", () => {
    const down = healthBanner({ ...base, status: "unavailable", database: "down", warehouse_ready: false, reasons: ["database_unreachable"] }, false);
    expect(down).toMatch(/cannot reach PostgreSQL/);
    expect(down).not.toMatch(/has not been built/);
    expect(healthBanner({ ...base, status: "degraded", warehouse_ready: false, reasons: ["warehouse_not_built"] }, false)).toMatch(/has not been built/);
  });
  it("reports a failed last run and an unreachable API", () => {
    expect(healthBanner({ ...base, status: "degraded", reasons: ["last_pipeline_run_failed"] }, false)).toMatch(/last pipeline run failed/);
    expect(healthBanner(undefined, true)).toMatch(/API cannot be reached/);
  });
});

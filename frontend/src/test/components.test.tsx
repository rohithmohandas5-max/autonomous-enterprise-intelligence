import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { KpiTile, type Kpi } from "../components/KpiTile";
import { DataTable } from "../components/DataTable";
import { Badge } from "../components/Badge";
import { ErrorState } from "../components/States";
import { ApiError } from "../api/client";

const base: Kpi = {
  id: "net_sales", name: "Net sales", domain: "financial", unit: "currency", value: 1200, previous_value: 1000,
  change: 0.2, year_ago_value: 1000, higher_is_better: true, note: null,
  definition: { formula: "sum(net)", meaning: "Revenue", limitations: "" },
};

describe("KpiTile", () => {
  it("shows value, change and YoY", () => {
    render(<KpiTile kpi={base} />);
    expect(screen.getByText("$1,200")).toBeInTheDocument();
    expect(screen.getByText("▲ +20.0%")).toHaveClass("text-good-text");
    expect(screen.getByText(/YoY \+20\.0%/)).toBeInTheDocument();
  });
  it("marks an increase as bad when lower is better, and uses points for rates", () => {
    render(<KpiTile kpi={{ ...base, name: "Churn", unit: "percent", value: 0.3, previous_value: 0.25, change: 0.05, higher_is_better: false }} />);
    expect(screen.getByText(/\+5\.0 pts/)).toHaveClass("text-critical");
  });
  it("shows the note instead of a value when a filter is unsupported", () => {
    render(<KpiTile kpi={{ ...base, value: null, change: null, note: "Not available with filter(s): categories" }} />);
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByText(/Not available with filter/)).toBeInTheDocument();
  });
});

describe("DataTable", () => {
  const rows = [{ name: "b", v: 2 }, { name: "a", v: 10 }, { name: "c", v: null }];
  it("sorts numerically and keeps nulls last", async () => {
    render(<DataTable rows={rows} columns={[{ key: "name", label: "Name" }, { key: "v", label: "Value", align: "right" }]} />);
    await userEvent.click(screen.getByRole("button", { name: /Value/ }));
    const cells = screen.getAllByRole("row").slice(1).map((r) => within(r).getAllByRole("cell")[0].textContent);
    expect(cells).toEqual(["a", "b", "c"]);
    await userEvent.click(screen.getByRole("button", { name: /Value/ }));
    const asc = screen.getAllByRole("row").slice(1).map((r) => within(r).getAllByRole("cell")[0].textContent);
    expect(asc).toEqual(["b", "a", "c"]);
  });
  it("renders an empty message", () => {
    render(<DataTable rows={[]} columns={[{ key: "x", label: "X" }]} />);
    expect(screen.getByText("No rows.")).toBeInTheDocument();
  });
});

describe("status cues", () => {
  it("badges always carry a text label and icon", () => {
    render(<Badge value="critical" />);
    expect(screen.getByText("critical")).toBeInTheDocument();
    expect(screen.getByText("■")).toBeInTheDocument();
  });
  it("error state shows the API message and retries", async () => {
    const retry = vi.fn();
    render(<ErrorState error={new ApiError(503, "The database is unavailable.")} onRetry={retry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("HTTP 503");
    expect(screen.getByRole("alert")).toHaveTextContent("The database is unavailable.");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalled();
  });
});
